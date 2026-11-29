"""Phone alerts: a webhook that gets the same alerts as the email, and never leaks its own address."""
import pytest
import requests

from mudhut import push
from mudhut.models import ServerSettings
from test_api import create

TOKEN = "s3cr3t-token-123"
URL = f"https://ntfy.example.org/mudhut-{TOKEN}"


class Resp:
    def __init__(self, status):
        self.status_code = status


@pytest.mark.parametrize("url", ["https://ntfy.sh/mytopic", "https://discord.com/api/webhooks/1/abc"])
def test_good_addresses_pass(url):
    assert push.valid("  " + url + " ") == url


@pytest.mark.parametrize("url", ["", "ntfy.sh/topic", "ftp://x.example/t", "javascript:alert(1)", "https://", "https://user:pw@x.example/t",
                                 "https://x.example/a b", "https://x.example/" + "a" * 500, "file:///etc/passwd"])
def test_bad_addresses_are_refused(url):
    with pytest.raises(push.PushError):
        push.valid(url)


def test_each_format_is_shaped_for_its_service():
    d = push.build("discord", "Foundry: crashed", "text @everyone " + "x" * 3000, "bad")
    assert d["json"]["content"].startswith("**Foundry: crashed**") and len(d["json"]["content"]) <= 1900
    assert d["json"]["allowed_mentions"] == {"parse": []}                       # a server named @everyone cannot ping everyone
    n = push.build("ntfy", "Fœundry crashed ✓", "body", "bad")
    assert n["data"] == b"body" and n["headers"]["Priority"] == "high" and n["headers"]["Title"] == "Fundry crashed"
    n.pop("data"); assert all(v.isascii() for v in n["headers"].values())      # headers must be plain ASCII
    assert push.build("ntfy", "t", "b", "warn")["headers"]["Priority"] == "default"
    assert push.build("json", "t", "b", "warn")["json"] == {"title": "t", "message": "b", "level": "warn"}


def test_sending_checks_the_reply_and_never_repeats_the_address():
    seen = {}
    def post(url, **kw):
        seen.update(url=url, **kw); return Resp(200)
    push.send(URL, "ntfy", "t", "b", "warn", post=post)
    assert seen["url"] == URL and seen["allow_redirects"] is False and seen["timeout"] == push.TIMEOUT
    for status, word in ((404, "404"), (500, "500")):
        with pytest.raises(push.PushError) as e:
            push.send(URL, "ntfy", "t", "b", post=lambda u, **k: Resp(status))
        assert word in str(e.value) and TOKEN not in str(e.value) and "ntfy.example.org" in str(e.value)
    with pytest.raises(push.PushError) as e:
        push.send(URL, "ntfy", "t", "b", post=lambda u, **k: Resp(302))
    assert TOKEN not in str(e.value)
    def boom(u, **k):
        raise requests.ConnectionError(f"failed to reach {u}")                   # the library's own message holds the address
    with pytest.raises(push.PushError) as e:
        push.send(URL, "ntfy", "t", "b", post=boom)
    assert TOKEN not in str(e.value) and "ConnectionError" in str(e.value)
    with pytest.raises(push.PushError):
        push.send(URL, "carrier-pigeon", "t", "b", post=lambda u, **k: Resp(200))
    with pytest.raises(push.PushError):
        push.send("ftp://x/y", "ntfy", "t", "b", post=lambda u, **k: Resp(200))


def settings_body(admin, **extra):
    return {"smtp_host": "", "smtp_port": 587, "smtp_security": "starttls", "smtp_username": "", "smtp_from": "", "email_to": "",
            "alerts": True, "report_every": "off", "report_hour": 8, "access_emails": True, **extra}


def test_saving_shows_only_the_host_and_none_keeps_it(admin):
    assert admin.c.get("/api/notify").json()["has_push"] is False
    r = admin.c.put("/api/notify", json=settings_body(admin, push_url=URL, push_format="discord"))
    assert r.status_code == 200 and r.json()["has_push"] is True and r.json()["push_host"] == "ntfy.example.org" and r.json()["push_format"] == "discord"
    assert TOKEN not in r.text and TOKEN not in admin.c.get("/api/notify").text
    admin.c.put("/api/notify", json=settings_body(admin))                                    # a save with no push_url: untouched
    assert admin.c.get("/api/notify").json()["has_push"] is True
    admin.c.put("/api/notify", json=settings_body(admin, push_url="  "))                     # blank clears it
    assert admin.c.get("/api/notify").json()["has_push"] is False
    assert admin.c.put("/api/notify", json=settings_body(admin, push_url="ftp://x.example/t")).status_code == 400
    assert admin.c.put("/api/notify", json=settings_body(admin, push_url=URL, push_format="pigeon")).status_code == 422


def test_the_test_button_sends_and_reports_without_the_address(admin):
    sent = []
    admin.app.state.monitor.send_push = lambda *a: sent.append(a)
    assert admin.c.post("/api/notify/push-test").status_code == 400                          # nothing set yet
    admin.c.put("/api/notify", json=settings_body(admin, push_url=URL, push_format="ntfy"))
    r = admin.c.post("/api/notify/push-test")
    assert r.status_code == 200 and r.json() == {"ok": True, "host": "ntfy.example.org"} and sent[0][:3] == (URL, "ntfy", "Mudhut test")
    def fail(*a):
        raise push.PushError("ntfy.example.org answered 403")
    admin.app.state.monitor.send_push = fail
    r = admin.c.post("/api/notify/push-test")
    assert r.status_code == 400 and "403" in r.json()["detail"] and TOKEN not in r.text


def settings_of(admin, sid):
    return ServerSettings.model_validate(admin.c.get(f"/api/servers/{sid}").json()["settings"])


def monitor_with(admin, push_url=URL, email=""):
    mon = admin.app.state.monitor
    sent = []
    mon.send_push = lambda *a: sent.append(a)
    mails = []
    mon.send_mail = lambda cfg, to, subject, text, html="": mails.append((to, subject))
    admin.c.put("/api/notify", json=settings_body(admin, push_url=push_url, push_format="ntfy", email_to=email, smtp_host="smtp.example.org", smtp_from="Mudhut <m@example.org>"))
    return mon, sent, mails


BAD = [{"kind": "crash", "title": "Foundry crashed", "severity": "bad"}]


def test_a_health_alert_goes_to_the_phone_once_per_problem(admin):
    sid = create(admin)
    s = settings_of(admin, sid)
    mon, sent, mails = monitor_with(admin)
    mon.alert(sid, s, BAD, 1_000_000)
    assert len(sent) == 1 and not mails                                                      # no email address: phone only
    url, fmt, title, text, level = sent[0]
    assert url == URL and fmt == "ntfy" and "Foundry crashed" in title and level == "bad" and "Foundry crashed" in text
    mon.alert(sid, s, BAD, 1_000_100)
    assert len(sent) == 1                                                                    # same problem, inside the cooldown
    mon.alert(sid, s, BAD, 1_000_000 + 7 * 3600)
    assert len(sent) == 2


def test_email_and_phone_both_get_it_and_a_broken_webhook_never_stops_the_email(admin):
    sid = create(admin)
    s = settings_of(admin, sid)
    mon, sent, mails = monitor_with(admin, email="me@example.org")
    def broken(*a):
        raise push.PushError("down")
    mon.send_push = broken
    mon.alert(sid, s, BAD, 2_000_000)                                                        # must not raise
    assert len(mails) == 1 and mails[0][0] == ["me@example.org"]
    mon.send_push = lambda *a: sent.append(a)
    mon.notice("disk:1", "Worlds disk is nearly full", "Only 5% free", now=2_000_000)
    assert len(sent) == 1 and sent[0][2] == "Worlds disk is nearly full" and len(mails) == 2
    assert mon.notice("disk:1", "Worlds disk is nearly full", "Only 5% free", now=2_000_050) is False and len(sent) == 1   # cooldown still applies


def test_alerts_off_or_nothing_set_sends_nothing(admin):
    sid = create(admin)
    s = settings_of(admin, sid)
    mon, sent, mails = monitor_with(admin, push_url="")
    mon.alert(sid, s, BAD, 3_000_000); assert not sent and not mails
    admin.c.put("/api/notify", json=settings_body(admin, push_url=URL, alerts=False))
    mon.alert(sid, s, BAD, 3_100_000); assert not sent
    assert mon.notice("x", "t", "t", now=3_100_000) is False and not sent
