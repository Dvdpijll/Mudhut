"""Browser push notifications: who may be sent to, who sees what, the SSRF guard, dead devices."""
import base64
import json
import time

import pytest
from fastapi.testclient import TestClient

from conftest import FakeDocker, FakeMail, FakeRcon, fake_lookup, fake_names
from mudhut import webpush as pushlib
from mudhut.config import Config
from mudhut.db import DB
from mudhut.main import create_app
from mudhut.models import ServerSettings
from test_api import create
from test_staff import make_staff

GOOD = "https://fcm.googleapis.com/fcm/send/abc123"
KEY = base64.urlsafe_b64encode(b"k" * 65).decode().rstrip("=")
AUTH = base64.urlsafe_b64encode(b"a" * 16).decode().rstrip("=")


class Sender:
    def __init__(self):
        self.sent, self.gone, self.broken = [], set(), set()

    def __call__(self, sub, payload, contact, ttl):
        if sub["endpoint"] in self.gone:
            raise pushlib.PushGone()
        if sub["endpoint"] in self.broken:
            raise OSError("push service down")
        self.sent.append((sub["endpoint"], json.loads(payload), contact))

    def titles(self, endpoint=None):
        return [p["title"] for e, p, _ in self.sent if endpoint in (None, e)]


@pytest.fixture
def pushed(tmp_path):
    root = tmp_path / "servers"
    root.mkdir()
    cfg = Config(data_dir=tmp_path / "data", stacks_dir=tmp_path / "stacks", servers_root=str(root).replace("\\", "/"),
                 backups_dir=tmp_path / "backups", network="mudhut", docker_enabled=True, secure_cookies=False, scheduler=False)
    sender = Sender()
    app = create_app(cfg, docker=FakeDocker(), lookup=fake_lookup, rcon_cmd=FakeRcon(), send_mail=FakeMail(),
                     name_lookup=fake_names, push_send=sender)
    c = TestClient(app, headers={"X-Mudhut": "1"})
    assert c.post("/api/setup", json={"code": app.state.setup_code, "username": "admin", "password": "correct horse 1",
                                      "domain": "mc.example.com", "eula": True}).status_code == 200
    env = type("E", (), {"c": c, "app": app, "root": root, "cfg": cfg, "dk": app.state.__dict__.get("dk")})
    env.root = root
    return type("P", (), {"env": env, "c": c, "app": app, "sender": sender})


def sub(c, endpoint=GOOD, **extra):
    r = c.post("/api/push/subscribe", json={"endpoint": endpoint, "p256dh": KEY, "auth": AUTH, **extra})
    assert r.status_code == 200, r.text
    return r.json()


# ---- the module -----------------------------------------------------------------------
@pytest.mark.parametrize("url", [
    "https://fcm.googleapis.com/fcm/send/x", "https://updates.push.services.mozilla.com/wpush/v2/x",
    "https://wns2-par02p.notify.windows.com/w/?token=x", "https://web.push.apple.com/Qx", "https://android.googleapis.com/gcm/send/x"])
def test_real_push_services_are_accepted(url):
    assert pushlib.check_endpoint(url) == url


@pytest.mark.parametrize("url", [
    "http://fcm.googleapis.com/x", "https://evil.example/x", "https://fcm.googleapis.com.evil.example/x",
    "https://evilgoogleapis.com/x", "https://localhost/x", "https://127.0.0.1/x", "https://169.254.169.254/latest/meta-data",
    "https://192.168.1.10:8098/x", "https://fcm.googleapis.com:8443/x", "https://user:pw@fcm.googleapis.com/x",
    "ftp://fcm.googleapis.com/x", "", "not a url"])
def test_anything_else_is_refused(url):
    with pytest.raises(ValueError):
        pushlib.check_endpoint(url)


def test_the_signing_key_is_made_once_and_kept(tmp_path):
    db = DB(tmp_path / "d.db")
    a = pushlib.Push(tmp_path, db, contact=lambda: "mailto:x@y.z")
    k1 = a.public_key()
    assert len(base64.urlsafe_b64decode(k1 + "==")) == 65                       # an uncompressed P-256 point
    assert (tmp_path / "vapid-private.pem").is_file()
    assert pushlib.Push(tmp_path, db, contact=lambda: "x").public_key() == k1   # same key after a restart


# ---- subscribing ----------------------------------------------------------------------
def test_subscribe_list_and_unsubscribe(pushed):
    sub(pushed.c)
    info = pushed.c.get("/api/push").json()
    assert len(info["public_key"]) > 80 and [d["endpoint"] for d in info["devices"]] == [GOOD]
    assert {e["key"] for e in info["events"]} == set(pushlib.EVENTS)            # an admin is offered everything
    assert pushed.c.post("/api/push/unsubscribe", json={"endpoint": GOOD}).status_code == 200
    assert pushed.c.get("/api/push").json()["devices"] == []


def test_bad_subscriptions_are_refused(pushed):
    for body in ({"endpoint": "https://evil.example/x", "p256dh": KEY, "auth": AUTH},
                 {"endpoint": GOOD, "p256dh": "not base64!!", "auth": AUTH},
                 {"endpoint": GOOD, "p256dh": KEY, "auth": ""}):
        assert pushed.c.post("/api/push/subscribe", json=body).status_code in (400, 422), body


def test_a_limit_of_ten_devices(pushed):
    for i in range(pushlib.MAX_PER_USER):
        sub(pushed.c, f"https://fcm.googleapis.com/fcm/send/{i}")
    r = pushed.c.post("/api/push/subscribe", json={"endpoint": "https://fcm.googleapis.com/fcm/send/one-more", "p256dh": KEY, "auth": AUTH})
    assert r.status_code == 400
    sub(pushed.c, "https://fcm.googleapis.com/fcm/send/3")                      # re-subscribing an existing one is fine


def test_events_can_be_chosen_per_device(pushed):
    sub(pushed.c, events=["update"])
    assert pushed.c.get("/api/push").json()["devices"][0]["events"] == ["update"]
    pushed.app.state.push_event("server_problem", "x", "y")
    assert pushed.sender.sent == []
    assert pushed.c.put("/api/push/events", json={"endpoint": GOOD, "events": ["server_problem", "bogus"]}).status_code == 200
    pushed.app.state.push_event("server_problem", "Alpha needs a look", "crashed")
    assert pushed.sender.titles() == ["Alpha needs a look"]
    assert pushed.c.put("/api/push/events", json={"endpoint": "https://fcm.googleapis.com/fcm/send/nope", "events": []}).status_code == 404


def test_test_button(pushed):
    assert pushed.c.post("/api/push/test").status_code == 409                   # nothing signed up yet
    sub(pushed.c)
    assert pushed.c.post("/api/push/test").json() == {"reached": 1} and pushed.sender.titles() == ["Mudhut"]


def test_dead_devices_are_dropped(pushed):
    sub(pushed.c)
    pushed.sender.gone.add(GOOD)                                                # the browser says it's gone: removed at once
    pushed.app.state.push_event("update", "x", "y")
    assert pushed.c.get("/api/push").json()["devices"] == []
    sub(pushed.c)
    pushed.sender.gone.clear(); pushed.sender.broken.add(GOOD)                  # flaky: kept for a few tries, then dropped
    for _ in range(pushlib.MAX_FAILURES - 1):
        pushed.app.state.push_event("update", "x", "y")
    assert len(pushed.c.get("/api/push").json()["devices"]) == 1
    pushed.app.state.push_event("update", "x", "y")
    assert pushed.c.get("/api/push").json()["devices"] == []


def test_one_dead_device_does_not_stop_the_rest(pushed):
    other = "https://fcm.googleapis.com/fcm/send/other"
    sub(pushed.c); sub(pushed.c, other)
    pushed.sender.broken.add(GOOD)
    pushed.app.state.push_event("update", "Mudhut 9 is out", "x")
    assert pushed.sender.titles(other) == ["Mudhut 9 is out"]


def test_the_message_carries_the_title_body_and_a_sender_address(pushed):
    sub(pushed.c)
    pushed.app.state.push_event("server_problem", "Alpha needs a look", "Out of memory", server_id=None)
    endpoint, payload, contact = pushed.sender.sent[0]
    assert payload["title"] == "Alpha needs a look" and payload["body"] == "Out of memory" and payload["url"] == "/"
    assert contact.startswith(("https://", "mailto:"))


# ---- who gets what ----------------------------------------------------------------------
def make_two(pushed):
    a, b = create(pushed.env, "alpha"), create(pushed.env, "bravo")
    mod = make_staff(pushed.env, "sam", servers=[a])
    sub(mod, "https://fcm.googleapis.com/fcm/send/sam")
    sub(pushed.c, "https://fcm.googleapis.com/fcm/send/admin")
    return a, b, mod


SAM, DAVE = "https://fcm.googleapis.com/fcm/send/sam", "https://fcm.googleapis.com/fcm/send/admin"


def test_a_moderator_hears_only_about_their_servers(pushed):
    a, b, mod = make_two(pushed)
    pushed.app.state.push_event("server_problem", "A is down", "x", server_id=a)
    pushed.app.state.push_event("server_problem", "B is down", "x", server_id=b)
    assert pushed.sender.titles(SAM) == ["A is down"]
    assert sorted(pushed.sender.titles(DAVE)) == ["A is down", "B is down"]


def test_host_news_and_updates_are_for_admins_only(pushed):
    a, b, mod = make_two(pushed)
    pushed.app.state.push_event("mudhut_warning", "Disk nearly full", "x")                 # no server: the host
    pushed.app.state.push_event("update", "Mudhut 9 is out", "x")
    assert pushed.sender.titles(SAM) == [] and len(pushed.sender.titles(DAVE)) == 2
    offered = {e["key"] for e in mod.get("/api/push").json()["events"]}
    assert "update" not in offered and "access_request" not in offered


def test_losing_access_stops_the_notifications(pushed):
    a, b, mod = make_two(pushed)
    pushed.c.put("/api/admins/sam/access", json={"role": "moderator", "servers": [b]})
    pushed.app.state.push_event("server_problem", "A is down", "x", server_id=a)
    assert pushed.sender.titles(SAM) == []


def test_removing_a_staff_member_removes_their_devices(pushed):
    make_two(pushed)
    pushed.c.delete("/api/admins/sam")
    pushed.app.state.push_event("server_problem", "x", "y")
    assert SAM not in {e for e, _, _ in pushed.sender.sent}


def test_one_browser_belongs_to_one_person(pushed):
    a, b, mod = make_two(pushed)
    sub(mod, DAVE)                                                              # sam's browser now holds admin's old address
    devices = {d["endpoint"] for d in pushed.c.get("/api/push").json()["devices"]}
    assert DAVE not in devices


# ---- the things that raise them -----------------------------------------------------------
def test_a_server_problem_pushes_once_per_cooldown(pushed):
    sid = create(pushed.env, "alpha")
    sub(pushed.c)
    s = ServerSettings.model_validate(pushed.c.get(f"/api/servers/{sid}").json()["settings"])
    bad = [{"kind": "crash", "title": "The server crashed", "severity": "bad"}]
    now = time.time()
    pushed.app.state.monitor.alert(sid, s, bad, now)
    assert pushed.sender.titles() == ["Alpha needs a look"] and pushed.sender.sent[0][1]["body"] == "The server crashed"
    pushed.app.state.monitor.alert(sid, s, bad, now + 60)
    assert len(pushed.sender.sent) == 1                                          # not again for hours
    pushed.app.state.monitor.alert(sid, s, bad, now + 7 * 3600)
    assert len(pushed.sender.sent) == 2


def test_failed_backup_notice_goes_to_that_servers_staff(pushed):
    a, b, mod = make_two(pushed)
    pushed.app.state.monitor.notice("backup:" + a, "Backup failed: Alpha", "disk full")
    pushed.app.state.monitor.notice("backup:" + b, "Backup failed: Bravo", "disk full")
    pushed.app.state.monitor.notice("disk:servers", "Disk nearly full", "95%")
    assert pushed.sender.titles(SAM) == ["Backup failed: Alpha"]
    assert sorted(pushed.sender.titles(DAVE)) == ["Backup failed: Alpha", "Backup failed: Bravo", "Disk nearly full"]


def test_a_failed_timed_task_pushes(pushed):
    sid = create(pushed.env, "alpha")
    sub(pushed.c)
    pushed.env.c.post(f"/api/servers/{sid}/tasks", json={"name": "Nightly", "kind": "restart"})
    from mudhut.db import DB as _DB
    store = _DB(pushed.env.cfg.data_dir / "mudhut.db")
    store.x("UPDATE scheduled_tasks SET next_run=?", (time.time() - 3 * 3600,))
    pushed.app.state.tasks_tick(time.time())                                      # too late: marked missed
    assert pushed.sender.titles() == ["Alpha: Nightly"] and pushed.sender.sent[0][1]["body"].startswith("missed")


def test_a_new_release_pushes_once(tmp_path):
    from test_updatecheck import REPO, Spy, release
    root = tmp_path / "servers"; root.mkdir()
    cfg = Config(data_dir=tmp_path / "data", stacks_dir=tmp_path / "stacks", servers_root=str(root).replace("\\", "/"),
                 backups_dir=tmp_path / "backups", network="mudhut", docker_enabled=True, secure_cookies=False,
                 scheduler=False, update_repo=REPO)
    sender = Sender()
    app = create_app(cfg, docker=FakeDocker(), lookup=fake_lookup, rcon_cmd=FakeRcon(), send_mail=FakeMail(),
                     name_lookup=fake_names, update_fetch=Spy(release("v9.9.9")), push_send=sender)
    c = TestClient(app, headers={"X-Mudhut": "1"})
    c.post("/api/setup", json={"code": app.state.setup_code, "username": "admin", "password": "correct horse 1",
                               "domain": "mc.example.com", "eula": True})
    sub(c)
    c.post("/api/update-info/check")
    c.post("/api/update-info/check")
    assert sender.titles() == ["Mudhut 9.9.9 is out"]


# ---- the page's pieces ---------------------------------------------------------------------
def test_service_worker_is_served_from_the_root(pushed):
    r = pushed.c.get("/sw.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]
    assert r.headers["service-worker-allowed"] == "/" and "no-cache" in r.headers["cache-control"]
    assert b"showNotification" in r.content


def test_login_is_needed(pushed):
    pushed.c.post("/api/logout")
    assert pushed.c.get("/api/push").status_code == 401
    assert pushed.c.post("/api/push/test").status_code == 401
