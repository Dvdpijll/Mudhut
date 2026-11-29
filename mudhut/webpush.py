"""Browser push notifications for staff alerts and individual player watches.

No app and no account anywhere: the browser hands Mudhut a subscription (an address at the browser maker's
push service), and Mudhut signs each message with its own VAPID key. Browsers only allow this on HTTPS pages.

Mudhut will only ever POST to the push services of the main browsers (PUSH_HOSTS): the subscription comes
from the browser, so without that list a signed-in user could make this server call any address.
"""
import base64
import json
import re
import threading
import time
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

from . import private_state, outbound

# Where subscriptions may point. Chrome/Edge/Brave/Opera/Samsung -> Google or Microsoft; Firefox -> Mozilla; Safari -> Apple.
PUSH_HOSTS = (".googleapis.com", ".push.services.mozilla.com", ".notify.windows.com", ".push.apple.com", ".web.push.apple.com")
MAX_PER_USER = 10
MAX_FAILURES = 5

# key -> label. Which of these a person is offered depends on what they may see (main.py decides).
EVENTS = {
    "server_problem": "A server has a problem (crash, out of memory, freezing)",
    "mudhut_warning": "Backup trouble or a nearly full disk",
    "task_failed": "A timed task failed or was missed",
    "update": "A new version of Mudhut is out",
}

_B64 = re.compile(r"^[A-Za-z0-9_-]{8,200}={0,2}$")


class PushGone(Exception):
    """The push service says this subscription no longer exists (the user cleared it or uninstalled)."""


def check_endpoint(url: str) -> str:
    u = urlparse(url or "")
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not host or u.port not in (None, 443) or u.username or u.password:
        raise ValueError("That isn't a push address")
    if not any(host == h.lstrip(".") or host.endswith(h) for h in PUSH_HOSTS):
        raise ValueError("Mudhut only sends to the main browsers' push services")
    return url


class Push:
    def __init__(self, data_dir: Path, db, *, contact: Callable[[], str], send: Optional[Callable[[dict, str, str, str], None]] = None):
        self.dir, self.db, self.contact = Path(data_dir), db, contact
        self._send = send or self._webpush
        self.inline = send is not None            # tests give a fake sender and want the result before they look
        self._key_path = self.dir / "vapid-private.pem"
        self._lock = threading.Lock()

    # ---- the signing key ------------------------------------------------------------
    def _vapid(self):
        from py_vapid import Vapid
        with self._lock:
            def generate():
                v = Vapid()
                v.generate_keys()
                return v.private_pem()
            private_state.load_or_create(self._key_path, generate)
            return Vapid.from_file(str(self._key_path))

    def public_key(self) -> str:
        """What the browser needs to subscribe: the key's public half, URL-safe base64."""
        from cryptography.hazmat.primitives import serialization
        raw = self._vapid().public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    def _webpush(self, sub: dict, payload: str, contact: str, ttl: str) -> None:
        from pywebpush import WebPushException, webpush
        self._vapid()
        try:
            webpush(subscription_info=sub, data=payload, vapid_private_key=str(self._key_path),
                    vapid_claims={"sub": contact}, ttl=int(ttl), timeout=10,
                    requests_session=outbound)
        except WebPushException as e:
            if e.response is not None and e.response.status_code in (404, 410):
                raise PushGone() from e
            raise

    # ---- subscriptions --------------------------------------------------------------
    def subscribe(self, username: str, endpoint: str, p256dh: str, auth: str, events: list[str], agent: str = "") -> None:
        check_endpoint(endpoint)
        if not _B64.match(p256dh or "") or not _B64.match(auth or ""):
            raise ValueError("That subscription looks wrong")
        events = [e for e in events if e in EVENTS]
        now = time.time()
        mine = self.db.q("SELECT endpoint FROM push_subscriptions WHERE username=?", (username,))
        if len(mine) >= MAX_PER_USER and endpoint not in {r["endpoint"] for r in mine}:
            raise ValueError(f"That's {MAX_PER_USER} devices already - turn one off first")
        # The same browser can re-subscribe; if it was someone else's, it's theirs no longer.
        self.db.x("INSERT INTO push_subscriptions(username,endpoint,p256dh,auth,events,agent,created_at) VALUES(?,?,?,?,?,?,?) "
                  "ON CONFLICT(endpoint) DO UPDATE SET username=excluded.username, p256dh=excluded.p256dh, auth=excluded.auth, "
                  "events=excluded.events, agent=excluded.agent, fails=0",
                  (username, endpoint, p256dh, auth, json.dumps(events), agent[:200], now))

    def unsubscribe(self, username: str, endpoint: str) -> None:
        self.db.x("DELETE FROM push_subscriptions WHERE username=? AND endpoint=?", (username, endpoint))

    def set_events(self, username: str, endpoint: str, events: list[str]) -> bool:
        events = [e for e in events if e in EVENTS]
        return bool(self.db.x("UPDATE push_subscriptions SET events=? WHERE username=? AND endpoint=?",
                              (json.dumps(events), username, endpoint)))

    def mine(self, username: str) -> list[dict]:
        return [{"endpoint": r["endpoint"], "events": json.loads(r["events"] or "[]"), "agent": r["agent"],
                 "created_at": r["created_at"], "last_ok": r["last_ok"]}
                for r in self.db.q("SELECT * FROM push_subscriptions WHERE username=? ORDER BY created_at", (username,))]

    def forget_user(self, username: str) -> None:
        self.db.x("DELETE FROM push_subscriptions WHERE username=?", (username,))

    # ---- sending --------------------------------------------------------------------
    def notify(self, kind: str, title: str, body: str, *, url: str = "/", tag: str = "",
               may_receive: Callable[[str], bool] = lambda user: True) -> None:
        """Tell everyone subscribed to `kind` who `may_receive` it. Runs in the background."""
        if kind not in EVENTS:
            return
        # Player recipients use reserved player:<id> keys, never staff broadcasts.
        # Join current staff as well: orphaned subscriptions are not administrators.
        rows = [dict(r) for r in self.db.q(
            "SELECT p.* FROM push_subscriptions p JOIN users u ON u.username=p.username "
            "WHERE p.username NOT LIKE 'player:%'")]
        targets = [r for r in rows if kind in json.loads(r["events"] or "[]") and may_receive(r["username"])]
        if not targets:
            return
        payload = json.dumps({"title": title[:120], "body": body[:240], "url": url, "tag": tag or kind})
        if self.inline:
            self._deliver(targets, payload)
        else:
            threading.Thread(target=self._deliver, args=(targets, payload), name="push", daemon=True).start()

    def send_to(self, username: str, title: str, body: str, *, url: str = "/") -> int:
        """A test message to one person's devices; returns how many were reached."""
        rows = [dict(r) for r in self.db.q("SELECT * FROM push_subscriptions WHERE username=?", (username,))]
        return self._deliver(rows, json.dumps({"title": title, "body": body, "url": url, "tag": "test"}))

    def send(self, username: str, title: str, body: str, *, url: str = "/", tag: str = "") -> int:
        """One message to one person's devices (a player's 'your friend just joined'). Background unless a test sender is set."""
        rows = [dict(r) for r in self.db.q("SELECT * FROM push_subscriptions WHERE username=?", (username,))]
        if not rows:
            return 0
        payload = json.dumps({"title": title[:120], "body": body[:240], "url": url, "tag": tag or "mudhut"})
        if self.inline:
            return self._deliver(rows, payload)
        threading.Thread(target=self._deliver, args=(rows, payload), name="push", daemon=True).start()
        return len(rows)

    def _deliver(self, rows: list[dict], payload: str) -> int:
        ok = 0
        contact = self.contact()
        for r in rows:
            sub = {"endpoint": r["endpoint"], "keys": {"p256dh": r["p256dh"], "auth": r["auth"]}}
            try:
                self._send(sub, payload, contact, "3600")
                ok += 1
                self.db.x("UPDATE push_subscriptions SET last_ok=?, fails=0 WHERE endpoint=?", (time.time(), r["endpoint"]))
            except PushGone:
                self.db.x("DELETE FROM push_subscriptions WHERE endpoint=?", (r["endpoint"],))
            except Exception:  # noqa: BLE001 - one dead device must not stop the rest; drop it after a run of failures
                self.db.x("UPDATE push_subscriptions SET fails=fails+1 WHERE endpoint=?", (r["endpoint"],))
                self.db.x("DELETE FROM push_subscriptions WHERE endpoint=? AND fails>=?", (r["endpoint"], MAX_FAILURES))
        return ok
