import json
import time

import yaml

from conftest import wait_job


def server_body(env, sub="survival", **kw):
    path = env.root / sub
    path.mkdir(exist_ok=True)
    (path / "world").mkdir(exist_ok=True)
    (path / "world" / "level.dat").write_bytes(b"level")
    s = {"name": sub.title(), "subdomain": sub, "data_path": str(path).replace("\\", "/"),
         "version": "1.21.1", "memory_gb": 2, **kw}
    return {"settings": s}


def create(env, sub="survival", **kw):
    r = env.c.post("/api/servers", json=server_body(env, sub, **kw))
    assert r.status_code == 200, r.text
    return r.json()["id"]


# ---- auth ---------------------------------------------------------------------
def test_setup_requires_eula(env):
    r = env.c.post("/api/setup", json={"code": env.app.state.setup_code, "username": "admin",
                                       "password": "correct horse 1", "eula": False})
    assert r.status_code == 400


def test_setup_once_then_login(admin):
    c = admin.c
    assert c.get("/api/state").json()["user"] == "admin"
    assert c.post("/api/setup", json={"username": "xx", "password": "y" * 12, "eula": True}).status_code == 409
    c.post("/api/logout")
    assert c.get("/api/servers").status_code == 401
    assert c.post("/api/login", json={"username": "admin", "password": "nope"}).status_code == 401
    assert c.post("/api/login", json={"username": "ADMIN", "password": "correct horse 1"}).status_code == 200
    assert c.get("/api/servers").status_code == 200


def test_login_throttled(admin):
    admin.c.post("/api/logout")
    for _ in range(8):
        admin.c.post("/api/login", json={"username": "admin", "password": "bad"})
    r = admin.c.post("/api/login", json={"username": "admin", "password": "correct horse 1"})
    assert r.status_code == 429


def test_mutations_need_csrf_header(admin):
    from fastapi.testclient import TestClient
    bare = TestClient(admin.app)
    bare.cookies = admin.c.cookies
    assert bare.post("/api/logout").status_code == 403


# ---- servers --------------------------------------------------------------------
def test_create_and_list(admin):
    sid = create(admin)
    servers = admin.c.get("/api/servers").json()
    assert servers[0]["id"] == sid and servers[0]["address"] == "survival.mc.example.com"
    assert servers[0]["pending"] == ["(never applied)"]
    assert servers[0]["status"]["state"] == "missing"


def test_folder_must_be_inside_root(admin):
    body = server_body(admin)
    body["settings"]["data_path"] = "/etc"
    assert admin.c.post("/api/servers", json=body).status_code == 400


def test_duplicate_address_and_folder(admin):
    create(admin)
    assert admin.c.post("/api/servers", json=server_body(admin)).status_code == 409
    body = server_body(admin, "other")
    body["settings"]["data_path"] = server_body(admin)["settings"]["data_path"]
    assert admin.c.post("/api/servers", json=body).status_code == 409


def test_apply_writes_compose_and_people_files(admin):
    sid = create(admin)
    admin.c.post(f"/api/servers/{sid}/people", json={"kind": "whitelist", "name": "Steve"})
    admin.c.post(f"/api/servers/{sid}/people", json={"kind": "op", "name": "Admin"})
    job = admin.c.post(f"/api/servers/{sid}/apply").json()
    assert wait_job(admin.c, job["id"])["state"] == "ok"
    compose_file = admin.cfg.stacks_dir / f"{sid}.yml"
    doc = yaml.safe_load(compose_file.read_text())
    assert doc["services"]["server"]["labels"]["mc-router.host"] == "survival.mc.example.com"
    data = admin.root / "survival"
    assert [p["name"] for p in json.loads((data / "whitelist.json").read_text())] == ["Steve"]
    assert json.loads((data / "ops.json").read_text())[0]["level"] == 4
    assert admin.c.get(f"/api/servers/{sid}").json()["pending"] == []
    # the first apply of an existing world is backed up too (it may be an import)
    assert [b["kind"] for b in admin.c.get(f"/api/servers/{sid}/backups").json()["backups"]] == ["pre-apply"]


def test_first_apply_of_empty_folder_takes_no_backup(admin):
    folder = admin.root / "fresh"
    body = {"settings": {"name": "Fresh", "subdomain": "fresh", "data_path": str(folder).replace("\\", "/"),
                         "version": "1.21.1", "memory_gb": 2}}
    sid = admin.c.post("/api/servers", json=body).json()["id"]
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    # sync_files created whitelist.json/ops.json in the new folder AFTER the backup check
    assert admin.c.get(f"/api/servers/{sid}/backups").json()["backups"] == []


def test_settings_change_is_pending_and_logged(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    r = admin.c.put(f"/api/servers/{sid}", json={**s, "memory_gb": 4, "backup_keep_last": 3})
    assert set(r.json()["changes"]) == {"memory_gb", "backup_keep_last"}
    # backup settings don't need the container recreated
    assert admin.c.get(f"/api/servers/{sid}").json()["pending"] == ["memory_gb"]
    hist = admin.c.get(f"/api/servers/{sid}/history").json()
    assert hist[0]["action"] == "settings changed"
    assert hist[0]["detail"]["memory_gb"] == {"from": 2.0, "to": 4.0}


def test_reapply_backs_up_first(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    assert j["state"] == "ok", j
    kinds = [b["kind"] for b in admin.c.get(f"/api/servers/{sid}/backups").json()["backups"]]
    assert kinds == ["pre-apply", "pre-apply"]
    assert "save-off" in admin.rcon.sent and "save-on" in admin.rcon.sent


def test_apply_blocked_when_world_in_use(admin):
    sid = create(admin)
    admin.dk.others.append({"name": "minecraft-ml-1", "role": "server", "state": "running",
                            "data_path": str(admin.root / "survival").replace("\\", "/")})
    r = admin.c.post(f"/api/servers/{sid}/apply")
    assert r.status_code == 409 and "minecraft-ml-1" in r.json()["detail"]


def test_one_job_per_server(admin):
    sid = create(admin)
    import threading
    gate = threading.Event()
    admin.app.state.jobs.start(sid, "backup", lambda p: gate.wait(5) and "x")
    try:
        assert admin.c.post(f"/api/servers/{sid}/backups").status_code == 409
    finally:
        gate.set()


def test_address_change_keeps_the_id(admin):
    # more in test_address_change.py
    sid = create(admin)
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert admin.c.put(f"/api/servers/{sid}", json={**s, "subdomain": "other"}).status_code == 200
    assert admin.c.get(f"/api/servers/{sid}").json()["settings"]["old_addresses"] == ["survival"]


# ---- people / console --------------------------------------------------------------
def test_people_live_and_duplicates(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    r = admin.c.post(f"/api/servers/{sid}/people", json={"kind": "whitelist", "name": "Steve"})
    assert r.json()["live"] is True and "whitelist reload" in admin.rcon.sent
    assert admin.c.post(f"/api/servers/{sid}/people", json={"kind": "whitelist", "name": "steve"}).status_code in (200, 409)
    assert admin.c.post(f"/api/servers/{sid}/people", json={"kind": "whitelist", "name": "nobody"}).status_code == 400
    uuid = r.json()["person"]["uuid"]
    assert admin.c.delete(f"/api/servers/{sid}/people/whitelist/{uuid}").status_code == 200
    assert json.loads((admin.root / "survival" / "whitelist.json").read_text()) == []


def test_people_when_server_down(admin):
    sid = create(admin)
    admin.rcon.up = False
    r = admin.c.post(f"/api/servers/{sid}/people", json={"kind": "op", "name": "Alex"})
    assert r.status_code == 200 and r.json()["live"] is False


def test_console_and_detail_players(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    d = admin.c.get(f"/api/servers/{sid}").json()
    assert d["players"] == {"online": 1, "max": 10, "players": ["Steve"]}
    assert d["memory"]["used_mb"] == 1500
    assert admin.c.post(f"/api/servers/{sid}/console", json={"command": "/say hi"}).status_code == 200
    assert "say hi" in admin.rcon.sent


def test_power(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    assert admin.c.post(f"/api/servers/{sid}/power/stop").status_code == 200
    assert ("stop", sid) in admin.dk.calls
    assert admin.c.post(f"/api/servers/{sid}/power/explode").status_code == 404


# ---- backups -------------------------------------------------------------------------
def test_backup_list_download_delete(admin):
    sid = create(admin)
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/backups").json()["id"])
    assert j["state"] == "ok", j
    lst = admin.c.get(f"/api/servers/{sid}/backups").json()
    b = lst["backups"][0]
    assert b["kind"] == "manual" and lst["total_size"] > 0
    dl = admin.c.get(f"/api/backups/{b['id']}/download")
    assert dl.status_code == 200 and dl.content[:2] == b"\x1f\x8b"
    assert admin.c.delete(f"/api/backups/{b['id']}").status_code == 200
    assert admin.c.get(f"/api/servers/{sid}/backups").json()["backups"] == []


def test_scheduled_backups_prune_by_record(admin):
    sid = create(admin)
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    admin.c.put(f"/api/servers/{sid}", json={**s, "backup_keep_last": 2, "backup_keep_daily": 0,
                                              "backup_keep_weekly": 0})
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    db = admin.app.state.db
    for _ in range(4):
        db.x("UPDATE backups SET created_at = created_at - 86400")
        admin.app.state.scheduler_tick()
        time.sleep(0.05)
        active = admin.app.state.jobs.active(sid)
        if active:
            wait_job(admin.c, active["id"])
    ok = [b for b in admin.c.get(f"/api/servers/{sid}/backups").json()["backups"]]
    assert len(ok) == 2 and all(b["kind"] == "scheduled" for b in ok)
    files = list((admin.cfg.backups_dir / sid).glob("*.tar.gz"))
    assert len(files) == 2


def test_failed_backup_backs_off(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    db = admin.app.state.db
    db.x("DELETE FROM backups")
    db.x("INSERT INTO backups(server_id, file, kind, state, created_at) VALUES(?,?,?,?,?)",
         (sid, "", "scheduled", "failed", time.time() - 60))
    admin.app.state.scheduler_tick()
    assert admin.app.state.jobs.active(sid) is None      # waits, doesn't retry every minute
    db.x("UPDATE backups SET created_at = created_at - 7200")
    admin.app.state.scheduler_tick()
    j = admin.app.state.jobs.active(sid)
    assert j is not None
    wait_job(admin.c, j["id"])


def test_restore_of_old_backup_survives_tighter_retention(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    for _ in range(3):
        wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/backups").json()["id"])
    db = admin.app.state.db
    db.x("UPDATE backups SET kind='scheduled'")
    oldest = db.one("SELECT id FROM backups WHERE state='ok' AND runtime IS NOT NULL ORDER BY created_at, id LIMIT 1")["id"]
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    admin.c.put(f"/api/servers/{sid}", json={**s, "backup_keep_last": 1, "backup_keep_daily": 0, "backup_keep_weekly": 0})
    j = wait_job(admin.c, admin.c.post(f"/api/backups/{oldest}/restore").json()["id"])
    assert j["state"] == "ok", j


def test_restore_failure_brings_server_back(admin, monkeypatch):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/backups").json()["id"])
    bid = admin.c.get(f"/api/servers/{sid}/backups").json()["backups"][0]["id"]
    from mudhut import backups as bk
    def boom(*a, **k):
        raise OSError("disk exploded")
    monkeypatch.setattr(bk, "restore", boom)
    j = wait_job(admin.c, admin.c.post(f"/api/backups/{bid}/restore").json()["id"])
    assert j["state"] == "failed"
    assert admin.dk.state[sid] == "running"   # recreated in the finally block


def test_scheduler_skips_sleeping_server_without_changes(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/backups").json()["id"])
    db = admin.app.state.db
    db.x("UPDATE backups SET created_at = created_at - 30*86400")
    # stopped 31 days ago, i.e. before that backup: nothing changed since
    admin.dk.state[sid] = "exited"
    admin.dk.finished[sid] = "2020-01-01T00:00:00.000000000Z"
    admin.app.state.scheduler_tick()
    busy = admin.app.state.jobs.active(sid)
    assert busy is None or busy["kind"] == "check"   # reading the newest backup back is fine
    if busy:
        wait_job(admin.c, busy["id"])
    kinds = [b["kind"] for b in admin.c.get(f"/api/servers/{sid}/backups").json()["backups"]]
    assert "scheduled" not in kinds  # only the pre-apply + manual ones exist


def test_restore_flow(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    bid = None
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/backups").json()["id"])
    assert j["state"] == "ok"
    bid = admin.c.get(f"/api/servers/{sid}/backups").json()["backups"][0]["id"]
    level = admin.root / "survival" / "world" / "level.dat"
    level.write_bytes(b"broken")
    j = wait_job(admin.c, admin.c.post(f"/api/backups/{bid}/restore").json()["id"])
    assert j["state"] == "ok", j
    assert level.read_bytes() == b"level"
    # removed (so mc-router can't wake it mid-restore), then recreated
    assert ("remove", sid) in admin.dk.calls
    assert admin.dk.calls[-1][0] == "apply" and admin.dk.state[sid] == "running"
    kinds = {b["kind"] for b in admin.c.get(f"/api/servers/{sid}/backups").json()["backups"]}
    assert kinds == {"pre-apply", "manual", "pre-restore"}
    assert list(admin.root.glob("survival.before-restore-*"))


# ---- monitoring / import ----------------------------------------------------------------
def test_containers_overview(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    admin.dk.others.append({"name": "minecraft-ml-1", "role": "server", "state": "running",
                            "data_path": "/mnt/minecraft/Server/ML"})
    r = admin.c.get("/api/containers").json()
    names = {c["name"] for c in r["containers"]}
    assert {"mudhut-survival", "minecraft-ml-1"} <= names
    assert r["running_memory_mb"] == 2000


def test_import_inspect(admin):
    folder = admin.root / "old"
    folder.mkdir()
    (folder / "server.properties").write_text("gamemode=creative\n")
    r = admin.c.post("/api/import/inspect", json={"data_path": str(folder).replace("\\", "/")})
    assert r.status_code == 200 and r.json()["settings"]["gamemode"] == "creative"
    assert admin.c.post("/api/import/inspect", json={"data_path": "/etc"}).status_code == 400


def test_import_keeps_whitelist(admin):
    body = server_body(admin, "creative")
    body["whitelist"] = [{"uuid": "u-1", "name": "Admin"}]
    body["ops"] = [{"uuid": "u-1", "name": "Admin"}]
    sid = admin.c.post("/api/servers", json=body).json()["id"]
    d = admin.c.get(f"/api/servers/{sid}").json()
    assert [p["name"] for p in d["whitelist"]] == ["Admin"] and len(d["ops"]) == 1


def test_compose_preview_masks_secrets(admin):
    sid = create(admin)
    admin.c.put("/api/meta", json={"domain": "mc.example.com", "cf_api_key": "$2a$secret"})
    text = admin.c.get(f"/api/servers/{sid}/compose").text
    assert "secret" not in text and "********" in text


def test_static_page(admin):
    r = admin.c.get("/")
    assert r.status_code == 200 and "Mudhut" in r.text


# ---- ports / versions -------------------------------------------------------------
def test_port_suggestions_skip_used(admin):
    sid = create(admin, publish_port=25566)
    r = admin.c.get(f"/api/ports?server_id={sid}").json()
    used = {u["port"]: u for u in r["used"]}
    assert used[25592]["by"] == "minecraft-ml-1" and used[25566]["mine"] is True
    assert 25565 in used                     # the router's player port
    assert 25566 not in r["suggested"] and 25592 not in r["suggested"]
    assert r["suggested"][0] == 25567


def test_apply_refuses_port_in_use(admin):
    sid = create(admin, publish_port=25592)
    r = admin.c.post(f"/api/servers/{sid}/apply")
    assert r.status_code == 409 and "minecraft-ml-1" in r.json()["detail"]


def test_version_endpoints(admin, monkeypatch):
    from mudhut import versions
    monkeypatch.setattr(versions, "minecraft_versions", lambda t: ["1.21.1", "1.20.1"])
    monkeypatch.setattr(versions, "loader_versions", lambda t, mc: [{"id": "21.1.1", "label": "21.1.1", "recommended": True}])
    assert admin.c.get("/api/versions?type=neoforge").json()["minecraft"] == ["1.21.1", "1.20.1"]
    assert admin.c.get("/api/versions/loaders?type=NEOFORGE&mc=1.21.1").json()[0]["id"] == "21.1.1"
    assert admin.c.get("/api/versions/loaders?type=NEOFORGE&mc=../etc").status_code == 400


def test_backup_cut_off_by_a_restart_is_marked_failed(admin):
    from fastapi.testclient import TestClient
    from mudhut.main import create_app
    sid = create(admin)
    db = admin.app.state.db
    bid = db.insert("INSERT INTO backups(server_id, file, size, kind, state, created_at) VALUES(?,?,?,?,?,?)",
                    (sid, "", None, "scheduled", "running", time.time()))
    partial = admin.cfg.backups_dir / sid / "x.tar.gz.partial"
    partial.parent.mkdir(parents=True)
    partial.write_bytes(b"half")
    c2 = TestClient(create_app(admin.cfg, docker=admin.dk, rcon_cmd=admin.rcon), headers={"X-Mudhut": "1"})
    c2.post("/api/login", json={"username": "admin", "password": "correct horse 1"})
    rows = c2.get(f"/api/servers/{sid}/backups").json()["backups"]
    assert [(r["id"], r["state"]) for r in rows] == [(bid, "failed")]
    assert not partial.exists()
    assert c2.delete(f"/api/backups/{bid}").status_code == 200


# ---- setup code, admin password, settings ---------------------------------------------
def test_setup_needs_the_code_from_the_logs(env):
    code_file = env.cfg.data_dir / "setup-code"
    assert code_file.read_text() == env.app.state.setup_code
    body = {"username": "admin", "password": "correct horse 1", "eula": True}
    assert env.c.post("/api/setup", json={**body, "code": "guess"}).status_code == 403
    assert env.c.post("/api/setup", json=body).status_code == 403
    assert env.c.post("/api/setup", json={**body, "code": env.app.state.setup_code}).status_code == 200
    assert not code_file.exists()


def test_setup_code_survives_a_restart_until_used(env):
    from mudhut.main import create_app
    again = create_app(env.cfg, docker=env.dk, rcon_cmd=env.rcon)
    assert again.state.setup_code == env.app.state.setup_code


def test_admin_password_change_signs_out_other_sessions(admin):
    from fastapi.testclient import TestClient
    other = TestClient(admin.app, headers={"X-Mudhut": "1"})
    assert other.post("/api/login", json={"username": "admin", "password": "correct horse 1"}).status_code == 200
    assert admin.c.post("/api/account/password", json={"current": "wrong", "new": "new password 22"}).status_code == 400
    assert admin.c.post("/api/account/password", json={"current": "correct horse 1", "new": "new password 22"}).status_code == 200
    assert admin.c.get("/api/servers").status_code == 200       # this session stays in
    assert other.get("/api/servers").status_code == 401         # the other is out
    assert other.post("/api/login", json={"username": "admin", "password": "new password 22"}).status_code == 200


def test_cli_reset_password(admin, monkeypatch, capsys):
    from mudhut.__main__ import reset_password
    monkeypatch.setenv("MUDHUT_DATA_DIR", str(admin.cfg.data_dir))
    assert reset_password("ADMIN") == 0
    new = capsys.readouterr().out.split("New password for admin: ")[1].split()[0]
    assert admin.c.get("/api/servers").status_code == 401       # old session ended
    assert admin.c.post("/api/login", json={"username": "admin", "password": new}).status_code == 200
    assert reset_password("nobody") == 1


def test_public_url_setting(admin):
    put = lambda u: admin.c.put("/api/meta", json={"domain": "mc.example.com", "public_url": u})
    assert put("play.example.com").status_code == 400
    assert put("https://play.example.com/play").status_code == 400
    assert put("https://play.example.com/").status_code == 200
    assert admin.c.get("/api/state").json()["public_url"] == "https://play.example.com"
    assert admin.c.put("/api/meta", json={"domain": "mc.example.com"}).status_code == 200   # left unchanged
    assert admin.c.get("/api/state").json()["public_url"] == "https://play.example.com"
    assert put("").status_code == 200 and admin.c.get("/api/state").json()["public_url"] == ""


# ---- busy servers, kept folders ---------------------------------------------------------
def test_power_refused_while_a_job_runs(admin):
    import threading
    sid = create(admin)
    gate = threading.Event()
    admin.app.state.jobs.start(sid, "restore", lambda p: gate.wait(5) and "done")
    try:
        r = admin.c.post(f"/api/servers/{sid}/power/start")
        assert r.status_code == 409 and "restore" in r.json()["detail"]
    finally:
        gate.set()


def test_kept_folders_listed_and_deleted(admin):
    sid = create(admin)
    live = admin.root / "survival"
    kept = admin.root / "survival.before-restore-20261013-210000"
    (kept / "world").mkdir(parents=True)
    (kept / "world" / "level.dat").write_bytes(b"x" * 2048)
    (admin.root / "survival-other.before-restore-20261013-210000").mkdir()   # another server's: not listed
    (admin.root / "survival.before-restore-junk").mkdir()                     # wrong pattern: not listed
    items = admin.c.get(f"/api/servers/{sid}/kept").json()
    assert [(k["name"], k["size"]) for k in items] == [(kept.name, 2048)]
    assert admin.c.delete(f"/api/servers/{sid}/kept/survival.before-restore-junk").status_code == 404
    assert admin.c.delete(f"/api/servers/{sid}/kept/..%2F..%2Fdata").status_code == 404
    job = admin.c.delete(f"/api/servers/{sid}/kept/{kept.name}").json()
    assert wait_job(admin.c, job["id"])["state"] == "ok"
    assert not kept.exists() and (admin.root / "survival.before-restore-junk").exists()
    assert admin.c.get(f"/api/servers/{sid}/kept").json() == []


def test_setup_saves_time_zone_and_player_address(env):
    body = {"code": env.app.state.setup_code, "username": "admin", "password": "correct horse 1", "eula": True,
            "domain": "mc.example.com", "timezone": "Mars/Olympus", "public_url": "https://play.example.com"}
    assert env.c.post("/api/setup", json=body).status_code == 400
    assert env.c.get("/api/state").json()["setup_needed"] is True       # nothing half-created
    assert env.c.post("/api/setup", json={**body, "timezone": "Europe/London"}).status_code == 200
    st = env.c.get("/api/state").json()
    assert (st["timezone"], st["timezone_now"], st["public_url"]) == ("Europe/London", "Europe/London",
                                                                      "https://play.example.com")


def test_time_zone_in_settings_drives_report_times(admin):
    import datetime as dt
    mon = admin.app.state.monitor
    assert admin.c.get("/api/state").json()["timezone_now"] == "UTC"    # not chosen: falls back to TZ env
    bad = admin.c.put("/api/meta", json={"domain": "other.example.com", "timezone": "Nowhere/Land"})
    assert bad.status_code == 400
    assert admin.c.get("/api/state").json()["domain"] == "mc.example.com"   # the domain wasn't half-saved
    assert admin.c.put("/api/meta", json={"domain": "mc.example.com", "timezone": "America/Chicago"}).status_code == 200
    admin.c.put("/api/notify", json={"email_to": "x@y.z", "report_every": "daily", "report_hour": 8})
    assert admin.c.get("/api/notify").json()["tz"] == "America/Chicago"
    noon_utc = dt.datetime(2026, 10, 14, 17, 0, tzinfo=dt.timezone.utc).timestamp()   # 12:00 in Chicago (CDT)
    slot = dt.datetime.fromtimestamp(mon.last_slot(noon_utc), dt.timezone.utc)
    assert (slot.hour, slot.day) == (13, 14)     # 08:00 Chicago = 13:00 UTC


def test_apply_locks_in_the_loader_version(admin, monkeypatch):
    # Blank = the image picks the newest loader on every start, so a wake-up could upgrade it.
    from mudhut import versions
    asked = []
    monkeypatch.setattr(versions, "loader_versions", lambda t, mc: asked.append((t, mc)) or [
        {"id": "0.17.0", "label": "0.17.0", "recommended": False},
        {"id": "0.16.9", "label": "0.16.9", "recommended": True}])
    sid = create(admin, type="FABRIC")
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    assert asked == [("FABRIC", "1.21.1")]
    d = admin.c.get(f"/api/servers/{sid}").json()
    assert d["settings"]["loader_version"] == "0.16.9" and d["pending"] == []
    applied = yaml.safe_load(admin.dk.calls[-1][2])
    assert applied["services"]["server"]["environment"]["FABRIC_LOADER_VERSION"] == "0.16.9"
    # Already pinned: never looked up again.
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    assert len(asked) == 1


def test_apply_refuses_when_the_loader_cant_be_looked_up(admin, monkeypatch):
    from mudhut import versions

    def down(t, mc):
        raise versions.VersionError("meta.fabricmc.net is down")
    monkeypatch.setattr(versions, "loader_versions", down)
    sid = create(admin, type="FABRIC")
    r = admin.c.post(f"/api/servers/{sid}/apply")
    assert r.status_code == 502 and "pick one in Settings" in r.json()["detail"]
    assert not admin.dk.calls  # nothing started on a floating loader


def test_vanilla_and_packs_need_no_loader_lookup(admin, monkeypatch):
    from mudhut import versions
    monkeypatch.setattr(versions, "loader_versions", lambda t, mc: (_ for _ in ()).throw(AssertionError("looked up")))
    sid = create(admin)
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"


def test_player_port_serves_only_the_player_page(admin):
    from fastapi.testclient import TestClient

    from mudhut.main import player_only
    pub = TestClient(player_only(admin.app), headers={"X-Mudhut": "1"})
    for path in ("/play", "/static/play.js", "/static/scene.js", "/static/play.css", "/static/style.css", "/static/icon.svg"):
        assert pub.get(path).status_code == 200, path
    assert pub.get("/api/play/state").status_code == 401           # reachable, needs a player
    assert pub.get("/join/not-a-token").status_code == 404           # invite page answers (bad link)
    r = pub.get("/", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/play"
    # Nothing of the admin side exists here - not even with an admin cookie.
    pub.cookies = admin.c.cookies
    for method, path in (("GET", "/api/state"), ("GET", "/api/servers"), ("GET", "/api/players"),
                         ("POST", "/api/login"), ("POST", "/api/setup"), ("GET", "/static/app.js"),
                         ("GET", "/static/index.html"), ("GET", "/api/play"), ("GET", "/api/playerz"),
                         ("GET", "/static/../api/servers"), ("GET", "/docs")):
        assert pub.request(method, path).status_code == 404, path


def test_import_folder_picker_lists_folders_and_who_uses_them(admin):
    create(admin)                                            # 'survival' is in Mudhut
    (admin.root / "ML" / "world").mkdir(parents=True)        # an old server, running elsewhere
    (admin.root / "ML" / "server.properties").write_text("motd=Mudhut Lands\n")
    (admin.root / "notes").mkdir()                           # not a server
    (admin.root / "survival.before-restore-20261014-010101").mkdir()   # never offered
    admin.dk.others.append({"name": "minecraft-ml-1", "role": "server", "state": "running",
                            "data_path": str(admin.root / "ML").replace("\\", "/")})
    assert admin.c.get("/api/state").json()["servers_root"] == admin.cfg.servers_root
    data = admin.c.get("/api/import/folders").json()
    by = {f["name"]: f for f in data["folders"]}
    assert set(by) == {"ML", "notes", "survival"}
    assert by["ML"]["is_server"] and by["ML"]["motd"] == "Mudhut Lands"
    assert by["ML"]["container"] == "minecraft-ml-1" and by["ML"]["container_running"]
    assert by["survival"]["in_mudhut"] == "Survival"
    assert not by["notes"]["is_server"]


def test_pages_link_versioned_files_so_updates_load_at_once(admin):
    from fastapi.testclient import TestClient

    from mudhut.main import STATIC_VERSION, player_only
    for path in ("/", "/play"):
        html = admin.c.get(path).text
        assert f"?v={STATIC_VERSION}" in html and 'src="/static/' in html and '.js"' not in html
    assert admin.c.get(f"/static/app.js?v={STATIC_VERSION}").status_code == 200
    pub = TestClient(player_only(admin.app))
    assert f"/static/play.js?v={STATIC_VERSION}" in pub.get("/play").text
    assert pub.get(f"/static/play.js?v={STATIC_VERSION}").status_code == 200


def test_scheduled_backup_waits_for_a_freshly_started_server(admin):
    """Backups taken while a server is still loading failed with 'saves could not be re-enabled'."""
    import datetime as dt
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    db = admin.app.state.db
    db.x("DELETE FROM backups")
    seconds_ago = [60]
    original = admin.dk.status
    def status(x):
        st = dict(original(x))
        when = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=seconds_ago[0])
        st["started_at"] = when.strftime("%Y-%m-%dT%H:%M:%S.000000000Z")
        return st
    admin.dk.status = status
    admin.app.state.scheduler_tick()
    assert admin.app.state.jobs.active(sid) is None          # started a minute ago: leave it alone
    seconds_ago[0] = 900
    admin.app.state.scheduler_tick()
    j = admin.app.state.jobs.active(sid)
    assert j is not None                                      # settled: the due backup now runs
    wait_job(admin.c, j["id"])
