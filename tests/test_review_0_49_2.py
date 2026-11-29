"""0.49.2: fixes from the 2026-11-04 review of 0.49.1."""
import shutil
import subprocess
from pathlib import Path

import pytest

from test_api import create
from test_community import player

JPG_BIG = b"\xff\xd8\xff\xe0" + b"\0" * 300_000         # a normal phone screenshot after the page shrinks it


# ---- screenshots: the 64 KB player-page cap no longer stops real pictures -------------------------------
def test_a_normal_size_screenshot_uploads(admin):
    sid = create(admin)
    _, josh = player(admin, sid)
    r = josh.post(f"/api/play/{sid}/shots", content=JPG_BIG)
    assert r.status_code == 200, r.text
    shot = r.json()
    assert josh.put(f"/api/play/{sid}/shots/{shot['id']}/thumb", content=b"\xff\xd8\xff\xe0" + b"\0" * 100_000).status_code == 200
    # the handlers' own caps still hold, and other player-page bodies stay small
    assert josh.post(f"/api/play/{sid}/shots", content=b"\xff\xd8\xff\xe0" + b"\0" * (5 * 1024 * 1024)).status_code == 413
    assert josh.put(f"/api/play/{sid}/shots/{shot['id']}/thumb", content=b"\xff\xd8\xff\xe0" + b"\0" * 500_000).status_code == 413
    assert josh.post(f"/api/play/{sid}/places", content=b"{" + b" " * 70_000 + b"}",
                     headers={"Content-Type": "application/json"}).status_code == 413


def test_a_reused_screenshot_id_gets_a_new_address(admin):
    sid = create(admin)
    _, josh = player(admin, sid)
    first = josh.post(f"/api/play/{sid}/shots", content=JPG_BIG).json()
    assert josh.delete(f"/api/play/{sid}/shots/{first['id']}").status_code == 200
    second = josh.post(f"/api/play/{sid}/shots", content=JPG_BIG + b"x").json()
    assert second["id"] == first["id"]                         # SQLite reused it: the case being guarded
    assert second["full"] != first["full"] and second["thumb"] != first["thumb"]
    assert josh.get(second["full"]).content == JPG_BIG + b"x"


# ---- the admin page never shows one server while its buttons act on another ------------------------------
def test_switching_servers_mid_load_keeps_page_and_buttons_on_one_server():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/detail_race_smoke.cjs"), str(root / "mudhut/static/app.js")],
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr


# ---- one paused server can't hold up every other server's timed tasks ----------------------------------
def test_a_paused_server_does_not_block_other_servers_tasks(admin):
    import time
    from mudhut.db import DB
    alpha, bravo = create(admin, "alpha"), create(admin, "bravo")
    admin.dk.state[alpha], admin.dk.state[bravo] = "paused", "running"
    store = DB(admin.cfg.data_dir / "mudhut.db")
    body = {"days": 127, "at": "04:00"}
    warned = admin.c.post(f"/api/servers/{alpha}/tasks", json={**body, "name": "Restart", "kind": "restart", "warn": [5]}).json()
    msg = admin.c.post(f"/api/servers/{bravo}/tasks", json={**body, "name": "Hello", "kind": "message", "arg": "hi all", "warn": []}).json()
    store.x("UPDATE scheduled_tasks SET next_run=? WHERE id=?", (time.time() + 200, warned["id"]))   # Alpha's warning is due
    store.x("UPDATE scheduled_tasks SET next_run=? WHERE id=?", (time.time() - 5, msg["id"]))        # Bravo's message is due
    admin.app.state.tasks_tick(time.time())                    # used to raise 409 from Alpha before reaching Bravo
    assert "say hi all" in admin.rcon.sent
    assert store.one("SELECT last_result FROM scheduled_tasks WHERE id=?", (msg["id"],))["last_result"] == "sent"
    assert not [c for c in admin.rcon.sent if "restarting" in c]                # nobody on a paused server to warn


# ---- moderators get no admin powers through the player page -------------------------------------------
def _sam_no_perms(admin):
    import test_staff
    a, b = create(admin, "alpha"), create(admin, "bravo")
    sam = test_staff.make_staff(admin, "sam", servers=[a], perms=[])
    return a, b, sam


def test_a_moderator_cannot_use_player_page_admin_powers(admin):
    a, b, sam = _sam_no_perms(admin)
    admin.dk.state[b] = "running"
    assert sam.post(f"/api/servers/{b}/power/stop").status_code == 403           # the admin route said no...
    assert sam.get("/api/play/state").status_code == 401                         # ...and the player page did not say yes
    r = sam.post(f"/api/play/{b}/manage/power/stop", json={"confirm": True})
    assert r.status_code == 401 and admin.dk.state[b] == "running"
    assert admin.c.get("/api/play/state").json()["me"]["admin"] is True          # a full admin still previews


def test_no_player_page_route_answers_a_moderator_session(admin):
    import re
    a, b, sam = _sam_no_perms(admin)
    open_ok = re.compile(r"^/api/play/(login|invite|forgot|logout|setup)$")       # signed-out routes, by design
    seen = 0
    for route in admin.app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/play/") or open_ok.match(path):
            continue
        for method in getattr(route, "methods", set()) - {"HEAD", "OPTIONS"}:
            concrete = re.sub(r"\{server_id\}", b, path)
            concrete = re.sub(r"\{[^}:]+(:[^}]+)?\}", "1", concrete)
            r = sam.request(method, concrete, json={})
            seen += 1
            assert r.status_code in (401, 403, 404, 405, 422), (method, path, r.status_code)
    assert seen > 40


# ---- moderators read only their own servers' jobs ------------------------------------------------------
def test_a_moderator_reads_only_their_own_servers_jobs(admin):
    import test_staff
    from conftest import wait_job
    a, b = create(admin, "alpha"), create(admin, "bravo")
    sam = test_staff.make_staff(admin, "sam", servers=[a])
    theirs = admin.c.post(f"/api/servers/{a}/backups").json()["id"]
    other = admin.c.post(f"/api/servers/{b}/backups").json()["id"]
    wait_job(admin.c, theirs); wait_job(admin.c, other)
    assert sam.get(f"/api/jobs/{theirs}").status_code == 200
    assert sam.get(f"/api/jobs/{other}").status_code == 403
    assert sam.get("/api/jobs/99999").status_code == 404
    assert admin.c.get(f"/api/jobs/{other}").status_code == 200


# ---- a removed admin's browser stays signed out, even if the name is used again ------------------------
def test_a_removed_admins_cookie_does_not_come_back_with_the_name(admin):
    from fastapi.testclient import TestClient

    def invite(name, pw):
        token = admin.c.post("/api/admins", json={"username": name}).json()["link_path"].rsplit("/", 1)[1]
        c = TestClient(admin.app, headers={"X-Mudhut": "1"})
        assert c.post("/api/admin-invite", json={"token": token, "password": pw}).status_code == 200
        return c

    old = invite("sam", "first password 1")
    assert old.get("/api/servers").status_code == 200
    assert admin.c.delete("/api/admins/sam").status_code == 200
    assert old.get("/api/servers").status_code == 401
    invite("sam", "another password 2")                                  # a new Sam, same name
    assert old.get("/api/servers").status_code == 401                    # used to be 200 again
    assert admin.c.get("/api/servers").status_code == 200


def test_an_admin_invite_works_once_even_when_two_clicks_race(admin, monkeypatch):
    import threading
    from fastapi.testclient import TestClient
    from mudhut import auth
    token = admin.c.post("/api/admins", json={"username": "sam"}).json()["link_path"].rsplit("/", 1)[1]
    real, gate = auth.hash_password, threading.Barrier(2, timeout=10)

    def slow_hash(pw):                       # both requests are inside the hashing at the same time
        gate.wait()
        return real(pw)
    monkeypatch.setattr(auth, "hash_password", slow_hash)
    codes = {}

    def click(pw):
        c = TestClient(admin.app, headers={"X-Mudhut": "1"})
        codes[pw] = c.post("/api/admin-invite", json={"token": token, "password": pw}).status_code
    ts = [threading.Thread(target=click, args=(pw,)) for pw in ("password one 1", "password two 2")]
    for t in ts: t.start()
    for t in ts: t.join()
    assert sorted(codes.values()) == [200, 404], codes
    winner = next(pw for pw, code in codes.items() if code == 200)
    monkeypatch.setattr(auth, "hash_password", real)
    anon = TestClient(admin.app, headers={"X-Mudhut": "1"})
    assert anon.post("/api/login", json={"username": "sam", "password": winner}).status_code == 200


# ---- People never says which server someone is on when I can't see that server -----------------------
def test_people_only_shows_servers_we_share(admin):
    alpha, secret = create(admin, "alpha"), create(admin, "secret")
    _, josh = player(admin, alpha)
    sam_id, _ = player(admin, alpha, name="Sam", mc="SamMC", username="sam")
    assert admin.c.post(f"/api/players/{sam_id}/access", json={"server_id": secret, "kind": "whitelist", "on": True}).status_code == 200
    mon = admin.app.state.monitor
    mon._online = {secret: ["SamMC"]}                         # Sam is only on Secret, which Josh can't use
    sam = next(p for p in josh.get("/api/play/people").json() if p["name"] == "Sam")
    assert sam["online_on"] == [] and "Secret" not in str(sam)
    assert "Secret" not in josh.get(f"/api/play/people/{sam_id}").text
    mon._online = {secret: ["SamMC"], alpha: ["SamMC"]}
    sam = next(p for p in josh.get("/api/play/people").json() if p["name"] == "Sam")
    assert [n.lower() for n in sam["online_on"]] == ["alpha"]


# ---- a 2FA code (recovery or app) works once, even when two sign-ins race -----------------------------
def _race_two_logins(admin, monkeypatch, code):
    import threading
    from fastapi.testclient import TestClient
    from mudhut import auth
    real, gate = auth.check_password, threading.Barrier(2, timeout=10)

    def slow_check(pw, h):                   # both sign-ins pass the password check together, then race the code
        ok = real(pw, h)
        gate.wait()
        return ok
    monkeypatch.setattr(auth, "check_password", slow_check)
    codes = []

    def go():
        c = TestClient(admin.app, headers={"X-Mudhut": "1"})
        codes.append(c.post("/api/login", json={"username": "admin", "password": "correct horse 1", "code": code}).status_code)
    ts = [threading.Thread(target=go) for _ in range(2)]
    for t in ts: t.start()
    for t in ts: t.join()
    monkeypatch.setattr(auth, "check_password", real)
    return sorted(codes)


def test_a_recovery_code_works_once_even_when_two_sign_ins_race(admin, monkeypatch):
    from test_totp import turn_on
    _, codes = turn_on(admin)
    assert _race_two_logins(admin, monkeypatch, codes[0]) == [200, 401]
    left = admin.app.state.db.one("SELECT recovery_codes FROM users WHERE username='admin'")["recovery_codes"]
    import json
    assert len(json.loads(left)) == 7                          # spent once, the other seven untouched


def test_an_app_code_works_once_even_when_two_sign_ins_race(admin, monkeypatch):
    from test_totp import turn_on, now_code
    secret, _ = turn_on(admin)                                 # enabling used this step; the next one is fresh
    assert _race_two_logins(admin, monkeypatch, now_code(secret, 1)) == [200, 401]


# ---- the DNS check gives up on time, even when the resolver hangs -------------------------------------
def test_the_dns_check_returns_within_its_time_limit():
    import time
    from mudhut import getstarted
    getstarted._dns_cache.clear()
    started = time.monotonic()
    out = getstarted.check_dns("slow.example", lambda host: time.sleep(1.5) or ["1.2.3.4"], fresh=True, timeout=0.2)
    assert time.monotonic() - started < 0.8                    # used to wait the full 1.5 s for the stuck lookup
    assert out["state"] != "done"


# ---- signing out (or the session running out) leaves nothing private on screen -------------------------
def test_losing_the_session_clears_the_player_page():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/play_signout_smoke.cjs"), str(root / "mudhut/static/play.js")],
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr


# ---- an event that can't be emailed isn't posted half-way ---------------------------------------------
def test_an_event_that_cannot_be_emailed_is_not_posted(admin):
    sid = create(admin)
    ev = {"title": "Survival reset", "body": "Saturday", "server_id": sid, "email": True}
    for _ in range(2):                                         # pressing Publish again after the error...
        r = admin.c.post("/api/events", json=ev)
        assert r.status_code == 400 and "nothing was posted" in r.json()["detail"]
    assert admin.c.get("/api/events").json() == []             # ...used to leave two copies of the post
    r = admin.c.post("/api/events", json={**ev, "email": False})
    assert r.status_code == 200 and len(admin.c.get("/api/events").json()) == 1


def test_editing_an_already_emailed_event_does_not_need_email(admin):
    from test_player_email import mail_on
    sid = create(admin)
    mail_on(admin)
    e = admin.c.post("/api/events", json={"title": "Party", "server_id": sid, "email": True}).json()["id"]
    admin.c.put("/api/notify", json={"smtp_host": "", "smtp_from": ""})     # email switched off afterwards
    r = admin.c.put(f"/api/events/{e}", json={"title": "Party!", "server_id": sid, "email": True})
    assert r.status_code == 200, r.text                         # it was emailed once already; nothing to send


# ---- two different files never share an edit history --------------------------------------------------
def test_look_alike_file_names_keep_separate_histories(tmp_path):
    from mudhut import fileedit
    (tmp_path / "a").mkdir(); (tmp_path / "a_").mkdir()
    for rel in ("a/b.txt", "a__b.txt", "a_/b.txt", "a/_b.txt"):
        (tmp_path / rel).write_text("original " + rel)
    keys = {rel: fileedit._history_key(rel) for rel in ("a/b.txt", "a__b.txt", "a_/b.txt", "a/_b.txt")}
    assert len(set(keys.values())) == 4, keys
    assert keys["a/b.txt"] == "a__b.txt"                       # ordinary paths keep their existing history folder
    for rel in ("a__b.txt", "a/b.txt"):
        f = fileedit.read_text(str(tmp_path), rel)
        fileedit.save(str(tmp_path), rel, "changed " + rel, f["etag"])
    for rel in ("a__b.txt", "a/b.txt"):
        hist = fileedit.history(str(tmp_path), rel)
        assert len(hist) == 1
        assert fileedit.history_text(str(tmp_path), rel, hist[0]["id"]) == "original " + rel
