"""Two-factor sign-in for admins (authenticator app + recovery codes)."""
import time

from mudhut import totp

PW = "correct horse 1"


def now_code(secret, offset=0):
    return totp._code_at(secret, int(time.time() // totp.STEP) + offset)


def turn_on(env):
    c = env.c
    secret = c.post("/api/account/2fa/start").json()["secret"]
    r = c.post("/api/account/2fa/enable", json={"code": now_code(secret)})
    assert r.status_code == 200, r.text
    return secret, r.json()["recovery_codes"]


def test_rfc6238_vector():
    # RFC 6238 appendix B, SHA-1, T=59 -> 94287082 (we use 6 digits: the last six).
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert totp._code_at(secret, 59 // 30) == "287082"


def test_verify_window_and_replay():
    s = totp.new_secret()
    t = 1_700_000_000
    step = int(t // 30)
    code = totp._code_at(s, step)
    assert totp.verify(s, code, now=t) == step
    assert totp.verify(s, code, now=t + 30) == step           # one step of drift is fine
    assert totp.verify(s, code, now=t + 90) is None            # too old
    assert totp.verify(s, code, last_step=step, now=t) is None  # already used
    assert totp.verify(s, "12345", now=t) is None and totp.verify(s, "abcdef", now=t) is None


def test_login_needs_code_once_on(admin):
    c = admin.c
    secret, _ = turn_on(admin)
    c.post("/api/logout")
    r = c.post("/api/login", json={"username": "admin", "password": PW})
    assert r.status_code == 200 and r.json() == {"ok": False, "need_code": True}
    assert c.get("/api/servers").status_code == 401            # password alone is not enough
    assert c.post("/api/login", json={"username": "admin", "password": PW, "code": "000000"}).status_code == 401
    # enabling used this step, so the app's next code is the first one that can sign in
    assert c.post("/api/login", json={"username": "admin", "password": PW, "code": now_code(secret, 1)}).json()["ok"]
    assert c.get("/api/servers").status_code == 200


def test_wrong_password_never_hints_at_2fa(admin):
    turn_on(admin)
    admin.c.post("/api/logout")
    r = admin.c.post("/api/login", json={"username": "admin", "password": "nope"})
    assert r.status_code == 401 and "need_code" not in r.text


def test_code_cannot_be_replayed(admin):
    c = admin.c
    secret, _ = turn_on(admin)       # enabling used the current step
    c.post("/api/logout")
    code = now_code(secret)
    assert c.post("/api/login", json={"username": "admin", "password": PW, "code": code}).status_code == 401
    nxt = now_code(secret, 1)
    assert c.post("/api/login", json={"username": "admin", "password": PW, "code": nxt}).json()["ok"]
    c.post("/api/logout")
    assert c.post("/api/login", json={"username": "admin", "password": PW, "code": nxt}).status_code == 401


def test_recovery_code_works_once(admin):
    c = admin.c
    _, codes = turn_on(admin)
    assert len(codes) == 8
    c.post("/api/logout")
    assert c.post("/api/login", json={"username": "admin", "password": PW, "code": codes[0]}).json()["ok"]
    c.post("/api/logout")
    assert c.post("/api/login", json={"username": "admin", "password": PW, "code": codes[0]}).status_code == 401
    assert c.post("/api/login", json={"username": "admin", "password": PW, "code": codes[1]}).json()["ok"]


def test_wrong_codes_are_throttled(admin):
    turn_on(admin)
    admin.c.post("/api/logout")
    for _ in range(8):
        admin.c.post("/api/login", json={"username": "admin", "password": PW, "code": "000000"})
    assert admin.c.post("/api/login", json={"username": "admin", "password": PW, "code": "000000"}).status_code == 429


def test_enable_needs_a_working_code_and_start(admin):
    c = admin.c
    assert c.post("/api/account/2fa/enable", json={"code": "123456"}).status_code == 409   # no start yet
    c.post("/api/account/2fa/start")
    assert c.post("/api/account/2fa/enable", json={"code": "000000"}).status_code == 400
    assert c.post("/api/logout") and True
    assert c.post("/api/login", json={"username": "admin", "password": PW}).json() == {"ok": True}  # still off


def test_disable_needs_password_and_code(admin):
    c = admin.c
    secret, codes = turn_on(admin)
    assert c.post("/api/account/2fa/disable", json={"password": "wrong", "code": codes[0]}).status_code == 400
    assert c.post("/api/account/2fa/disable", json={"password": PW, "code": codes[0]}).status_code == 200
    c.post("/api/logout")
    assert c.post("/api/login", json={"username": "admin", "password": PW}).json() == {"ok": True}


def test_other_admin_can_reset_lost_phone(admin):
    c = admin.c
    # a second admin, created through the invite flow
    link = c.post("/api/admins", json={"username": "sam"}).json()["link_path"]
    token = link.rsplit("/", 1)[1]
    c.post("/api/logout")
    assert c.post("/api/admin-invite", json={"token": token, "password": "sam password 1"}).status_code == 200
    secret = c.post("/api/account/2fa/start").json()["secret"]
    c.post("/api/account/2fa/enable", json={"code": now_code(secret)})
    c.post("/api/logout")
    c.post("/api/login", json={"username": "admin", "password": PW})
    assert c.post("/api/admins/admin/2fa-reset").status_code == 400            # not on yourself
    assert c.get("/api/admins").json()[1]["two_factor"] is True
    assert c.post("/api/admins/sam/2fa-reset").status_code == 200
    assert c.get("/api/admins").json()[1]["two_factor"] is False


def test_reset_link_does_not_skip_the_second_factor(admin):
    c = admin.c
    turn_on(admin)
    token = c.post("/api/admins/admin/link").json()["link_path"].rsplit("/", 1)[1]
    c.post("/api/logout")
    r = c.post("/api/admin-invite", json={"token": token, "password": "brand new pass 1"})
    assert r.status_code == 200 and r.json().get("sign_in") is True
    assert c.get("/api/servers").status_code == 401                              # not signed in by the link


def test_host_reset_password_also_clears_two_factor(admin):
    from mudhut import __main__ as cli
    turn_on(admin)
    import os
    os.environ["MUDHUT_DATA_DIR"] = str(admin.cfg.data_dir)
    try:
        assert cli.reset_password("admin") == 0
    finally:
        os.environ.pop("MUDHUT_DATA_DIR", None)
    # the new random password isn't known to the test, so check through the DB the CLI wrote
    from mudhut.db import DB
    r = DB(admin.cfg.data_dir / "mudhut.db").one("SELECT totp_enabled, totp_secret, recovery_codes FROM users WHERE username='admin'")
    assert (r["totp_enabled"], r["totp_secret"], r["recovery_codes"]) == (0, "", "[]")


def test_setup_gives_a_qr_code_drawn_locally(admin):
    r = admin.c.post("/api/account/2fa/start").json()
    assert r["qr_svg"].startswith("<svg") and "</svg>" in r["qr_svg"]
    assert "<script" not in r["qr_svg"] and "http" not in r["qr_svg"].replace("http://www.w3.org/2000/svg", "")
    assert r["uri"].startswith("otpauth://totp/") and r["secret"] in r["uri"]
