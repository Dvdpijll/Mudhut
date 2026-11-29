"""Admin accounts and login throttling."""
import secrets
import base64
import hashlib
import threading
import time
from pathlib import Path

import bcrypt

from . import private_state


def load_secret(data_dir: Path) -> str:
    """Session-signing secret, created on first start and kept in the data dir."""
    return private_state.load_or_create(data_dir / "session.key",
                                        lambda: secrets.token_urlsafe(48).encode()).decode().strip()


def hash_password(pw: str) -> str:
    # Versioned prehash supports Unicode and long passwords without truncation.
    digest = base64.b64encode(hashlib.sha256(pw.encode("utf-8")).digest())
    return "sha256-bcrypt:" + bcrypt.hashpw(digest, bcrypt.gensalt()).decode("ascii")


def check_password(pw: str, pw_hash: str) -> bool:
    try:
        if pw_hash.startswith("sha256-bcrypt:"):
            pw = base64.b64encode(hashlib.sha256(pw.encode("utf-8")).digest()).decode("ascii")
            pw_hash = pw_hash.removeprefix("sha256-bcrypt:")
        return bcrypt.checkpw(pw.encode("utf-8"), pw_hash.encode("ascii"))
    except ValueError:
        return False


class Throttle:
    """At most `limit` failed logins per username per `window` seconds.
    Keyed on username, not IP: behind Docker NAT every client can share one IP."""

    def __init__(self, limit: int = 8, window: float = 600, max_keys: int = 4096):
        self.limit, self.window = limit, window
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()
        self.max_keys = max_keys
        self._global: list[float] = []

    def _expire(self, now: float) -> None:
        self._global = [t for t in self._global if now - t < self.window]
        self._fails = {k: recent for k, ts in self._fails.items()
                       if (recent := [t for t in ts if now - t < self.window])}

    def blocked(self, key: str) -> bool:
        now = time.time()
        with self._lock:
            self._expire(now)
            return len(self._fails.get(key, [])) >= self.limit or len(self._global) >= 256

    def fail(self, key: str) -> None:
        with self._lock:
            now = time.time()
            self._expire(now)
            if key in self._fails or len(self._fails) < self.max_keys:
                self._fails.setdefault(key, []).append(now)
            self._global = (self._global + [now])[-256:]

    def clear(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)
