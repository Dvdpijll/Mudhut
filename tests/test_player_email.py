"""Player management: emails, emailed invites/resets, "Forgot password?", per-server access."""
import re
import time

from fastapi.testclient import TestClient

from conftest import wait_job
from test_api import create
from test_players import player_client, signed_in

PUBLIC = "https://play.example.com"


def mail_on(admin, public_url=PUBLIC):
    admin.c.put("/api/notify", json={"smtp_host": "smtp.example.com", "smtp_from": "mudhut@example.com"})
    if public_url:
        admin.c.put("/api/meta", json={"domain": "mc.example.com", "public_url": public_url})


def wait_mail(admin, n, timeout=3):
    """Forgot-password and password-changed emails go out on a background thread."""
    end = time.time() + timeout
    while time.time() < end and len(admin.mail.sent) < n:
        time.sleep(0.02)
    time.sleep(0.05)   # and nothing extra arrives
    return admin.mail.sent


def link_in(mail) -> str:
    m = re.search(re.escape(PUBLIC) + r"(/join/[A-Za-z0-9_-]+)", mail["text"])
    assert m, mail["text"]
    return m.group(1)


def add(admin, name="Josh", mc="JoshMC", email="josh@example.com", send=False):
    r = admin.c.post("/api/players", json={"name": name, "mc_name": mc, "email": email, "send_email": send})
    assert r.status_code == 200, r.text
    return r.json()


def test_invite_is_emailed_and_the_emailed_link_works(admin):
    mail_on(admin)
    assert admin.c.get("/api/state").json()["mail_ready"] is True
    r = add(admin, send=True)
    assert r["emailed"] == "josh@example.com" and r["email_error"] is None
    mail = admin.mail.sent[-1]
    assert mail["to"] == ["josh@example.com"] and "invited" in mail["subject"]
    assert link_in(mail) == r["link_path"]            # same link the admin sees
    assert PUBLIC in mail["html"] and "<script" not in mail["html"]
    player_client(admin, link_in(mail))                # and it sets the account up


def test_email_failure_still_hands_out_the_link(admin):
    mail_on(admin, public_url="")
    r = add(admin, send=True)
    assert r["emailed"] is None and "Player page address" in r["email_error"]
    assert r["link_path"].startswith("/join/")
    admin.mail.fail = "connection refused"
    admin.c.put("/api/meta", json={"domain": "mc.example.com", "public_url": PUBLIC})
    r = admin.c.post(f"/api/players/{r['player']['id']}/link", json={"send_email": True}).json()
    assert r["emailed"] is None and "connection refused" in r["email_error"]


def test_bad_email_is_refused_and_edit_keeps_email_when_not_sent(admin):
    assert admin.c.post("/api/players", json={"name": "A", "email": "not-an-email"}).status_code == 400
    pid = add(admin)["player"]["id"]
    r = admin.c.put(f"/api/players/{pid}", json={"name": "Joshua", "mc_name": "JoshMC"})
    assert r.json()["email"] == "josh@example.com" and r.json()["name"] == "Joshua"
    assert admin.c.put(f"/api/players/{pid}", json={"name": "Joshua", "mc_name": "JoshMC", "email": ""}).json()["email"] == ""


def test_admin_reset_link_by_email(admin):
    mail_on(admin)
    p = add(admin)
    player_client(admin, p["link_path"])
    r = admin.c.post(f"/api/players/{p['player']['id']}/link", json={"send_email": True}).json()
    assert r["kind"] == "reset" and r["emailed"] == "josh@example.com"
    assert "new Mudhut password" in admin.mail.sent[-1]["subject"] and "josh" in admin.mail.sent[-1]["text"]
    # an older client sending no body still gets a plain link
    assert admin.c.post(f"/api/players/{p['player']['id']}/link").json()["link_path"]


def test_forgot_password_by_username_or_email(admin):
    mail_on(admin)
    p = add(admin)
    player_client(admin, p["link_path"])
    anon = TestClient(admin.app, headers={"X-Mudhut": "1"})
    assert anon.post("/api/play/forgot", json={"who": "JOSH"}).json() == {"ok": True}
    sent = wait_mail(admin, 1)
    assert len(sent) == 1 and "asked to reset" in sent[0]["text"] and "60 minutes" in sent[0]["text"]
    link = link_in(sent[0])
    token = link.rsplit("/", 1)[1]
    assert anon.post("/api/play/invite", json={"token": token}).json()["reset"] is True
    # the reset link expires in an hour, not a week
    expires = admin.c.get("/api/players").json()[0]["invite_expires"]
    assert expires - time.time() < 3700
    assert anon.post("/api/play/setup", json={"token": token, "password": "newpassword9"}).status_code == 200
    signed_in(admin, password="newpassword9")
    assert "was changed" in wait_mail(admin, 2)[1]["subject"]      # heads-up email after a reset

    # by email address too - after the 10 minute cooldown
    admin.app.state.db.x("UPDATE players SET reset_mailed_at=0")
    anon.post("/api/play/forgot", json={"who": "Josh@Example.com"})
    assert len(wait_mail(admin, 3)) == 3


def test_forgot_password_gives_nothing_away(admin):
    mail_on(admin)
    anon = TestClient(admin.app, headers={"X-Mudhut": "1"})
    p = add(admin)                                    # invited, but no account yet
    q = add(admin, name="Sam", mc="SamMC", email="")  # account without email
    player_client(admin, q["link_path"], username="sam")
    for who in ("nobody-here", "josh@example.com", "sam"):
        assert anon.post("/api/play/forgot", json={"who": who}).json() == {"ok": True}
    assert wait_mail(admin, 1, timeout=0.3) == []
    # switched-off accounts get nothing either
    player_client(admin, p["link_path"])
    admin.c.post(f"/api/players/{p['player']['id']}/revoke")
    anon.post("/api/play/forgot", json={"who": "josh"})
    assert wait_mail(admin, 1, timeout=0.3) == []


def test_forgot_password_cooldown_throttle_and_host_header(admin):
    mail_on(admin)
    p = add(admin)
    player_client(admin, p["link_path"])
    # a forged Host can't redirect the link to someone else's site
    evil = TestClient(admin.app, base_url="http://evil.example", headers={"X-Mudhut": "1"})
    evil.post("/api/play/forgot", json={"who": "josh"})
    sent = wait_mail(admin, 1)
    assert "evil" not in sent[0]["text"] and link_in(sent[0])
    for _ in range(4):                                         # 5 tries per 10 minutes...
        assert evil.post("/api/play/forgot", json={"who": "josh"}).status_code == 200
    assert len(wait_mail(admin, 2, timeout=0.3)) == 1          # ...but one email per 10 minutes
    assert evil.post("/api/play/forgot", json={"who": "josh"}).status_code == 429
    # it's on the public player port
    from mudhut.main import player_only
    pub = TestClient(player_only(admin.app), headers={"X-Mudhut": "1"})
    assert pub.post("/api/play/forgot", json={"who": "someone"}).status_code == 200


def test_player_sets_own_email_with_password(admin):
    p = add(admin, email="")
    pc = player_client(admin, p["link_path"])
    assert pc.post("/api/play/email", json={"email": "j@example.com", "password": "wrong"}).status_code == 400
    assert pc.post("/api/play/email", json={"email": "bad", "password": "diamonds123"}).status_code == 400
    assert pc.post("/api/play/email", json={"email": "j@example.com", "password": "diamonds123"}).json()["email"] == "j@example.com"
    assert pc.get("/api/play/state").json()["me"]["email"] == "j@example.com"
    assert admin.c.get("/api/players").json()[0]["email"] == "j@example.com"
    # changing the password emails a heads-up
    mail_on(admin)
    assert pc.post("/api/play/password", json={"current": "diamonds123", "new": "emeralds456"}).status_code == 200
    assert "was changed" in wait_mail(admin, 1)[0]["subject"]
    # the admin preview has no account to put an email on
    assert admin.c.post("/api/play/email", json={"email": "x@y.zz", "password": "correct horse 1"}).status_code == 400


def test_sign_out_everywhere_and_cancel_link(admin):
    p = add(admin)
    pid = p["player"]["id"]
    pc = player_client(admin, p["link_path"])
    assert pc.get("/api/play/state").status_code == 200
    assert admin.c.post(f"/api/players/{pid}/signout").json() == {"ok": True}
    assert pc.get("/api/play/state").status_code == 401
    signed_in(admin)                                  # password still works
    link = admin.c.post(f"/api/players/{pid}/link").json()["link_path"]
    admin.c.post(f"/api/players/{pid}/cancel-link")
    anon = TestClient(admin.app, headers={"X-Mudhut": "1"})
    assert anon.post("/api/play/invite", json={"token": link.rsplit("/", 1)[1]}).status_code == 404
    admin.c.post(f"/api/players/{pid}/revoke")
    assert admin.c.post(f"/api/players/{pid}/link").status_code == 409


def test_per_server_access_and_who_is_playing(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    pid = add(admin, name="Steve", mc="Steve")["player"]["id"]     # FakeRcon says Steve is online
    me = admin.c.get("/api/players").json()[0]
    assert me["online_on"] == [sid] and me["whitelisted_on"] == [] and me["op_on"] == []
    for kind in ("whitelist", "op"):
        r = admin.c.post(f"/api/players/{pid}/access", json={"server_id": sid, "kind": kind, "on": True}).json()
        assert r["changed"] is True
        if kind == 'whitelist':
            from test_access import prove
            assert prove(admin,sid,pid)==[pid]
    me = admin.c.get("/api/players").json()[0]
    assert me["whitelisted_on"] == [sid] and me["op_on"] == [sid]
    assert any(c.startswith("op Steve") for c in admin.rcon.sent)
    assert admin.c.post(f"/api/players/{pid}/access", json={"server_id": sid, "kind": "op", "on": True}).json()["changed"] is False
    admin.c.post(f"/api/players/{pid}/access", json={"server_id": sid, "kind": "op", "on": False})
    assert admin.c.get("/api/players").json()[0]["op_on"] == []
    assert "deop Steve" in admin.rcon.sent
    assert admin.c.post(f"/api/players/{pid}/access", json={"server_id": "nope", "kind": "op", "on": True}).status_code == 404
    nomc = add(admin, name="Kid", mc="")["player"]["id"]
    assert admin.c.post(f"/api/players/{nomc}/access", json={"server_id": sid, "kind": "op", "on": True}).status_code == 409
    assert admin.c.get("/api/servers").json()[0]["whitelist_enabled"] in (True, False)


def test_from_without_an_address_is_refused(admin):
    r = admin.c.put("/api/notify", json={"smtp_host": "smtp.example.com", "smtp_from": "Mudhut"})
    assert r.status_code == 400 and "email address" in r.json()["detail"]
    assert admin.c.put("/api/notify", json={"smtp_host": "smtp.example.com", "smtp_from": "Mudhut <m@example.com>"}).status_code == 200


def test_email_styles_survive_parsing():
    """Every style sits inside style='...': a stray ' (e.g. 'Segoe UI' in a font list)
    cuts the attribute short and the button turns into a plain blue link."""
    from html.parser import HTMLParser
    from mudhut import emails

    class Links(HTMLParser):
        styles = []
        def handle_starttag(self, tag, attrs):
            if tag == "a":
                self.styles.append(dict(attrs).get("style", ""))

    html = emails.layout(title="T", body=emails.button("https://x.example/join/abc", "Go") + emails.fallback_link("https://x.example"))
    parser = Links(); parser.feed(html)
    assert "color:#ffffff" in parser.styles[0] and "font-family" in parser.styles[0]
    assert "<script" not in emails.layout(title="<script>", body="")
