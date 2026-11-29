"""Persistent job history, backup read-back checks, test boots, and removing a server."""
import time
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from conftest import FakeDocker, FakeMail, FakeRcon, fake_lookup, wait_job
from test_api import create
from mudhut import main
from mudhut.main import create_app


def applied(admin, sub="survival"):
    sid = create(admin, sub)
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    return sid


def backed_up(admin, sid):
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/backups").json()["id"])["state"] == "ok"
    return admin.c.get(f"/api/servers/{sid}/backups").json()["backups"][0]


def restarted(admin):
    """The same data folder opened by a fresh Mudhut, signed in again."""
    app = create_app(admin.cfg, docker=admin.dk, lookup=fake_lookup, rcon_cmd=FakeRcon(), send_mail=FakeMail())
    c = TestClient(app, headers={"X-Mudhut": "1"})
    assert c.post("/api/login", json={"username": "admin", "password": "correct horse 1"}).status_code == 200
    return app, c


# ---- job history survives a restart ------------------------------------------------------
def test_finished_jobs_survive_a_restart(admin):
    sid = applied(admin)
    job = admin.c.post(f"/api/servers/{sid}/backups").json()
    wait_job(admin.c, job["id"])
    _, c = restarted(admin)
    j = c.get(f"/api/jobs/{job['id']}").json()
    assert j["state"] == "ok" and j["kind"] == "backup"
    assert any(x["id"] == job["id"] for x in c.get("/api/jobs").json())
    # New ids carry on after the old ones instead of reusing them.
    new = c.post(f"/api/servers/{sid}/backups").json()
    assert new["id"] > job["id"]


def test_a_job_cut_off_by_a_restart_is_reported_with_what_to_do(admin):
    sid = applied(admin)
    db = admin.app.state.db
    jid = db.insert("INSERT INTO jobs(server_id, kind, actor, state, message, started) VALUES(?,?,?,?,?,?)",
                    (sid, "restore", "admin", "running", "swapping folders…", time.time()))
    _, c = restarted(admin)
    d = c.get(f"/api/servers/{sid}").json()
    [cut] = d["interrupted"]
    assert cut["id"] == jid and "before-restore" in cut["recovery"] and "swapping folders" in cut["recovery"]
    assert c.get(f"/api/jobs/{jid}").json()["state"] == "interrupted"
    assert any(h["action"] == "restore interrupted" for h in c.get(f"/api/servers/{sid}/history").json())
    assert c.post(f"/api/jobs/{jid}/dismiss").status_code == 200
    assert c.get(f"/api/servers/{sid}").json()["interrupted"] == []


# ---- backups are read back ------------------------------------------------------------------
def test_check_reads_the_whole_backup(admin):
    sid = applied(admin)
    b = backed_up(admin, sid)
    assert b["checked_at"] is None
    j = wait_job(admin.c, admin.c.post(f"/api/backups/{b['id']}/check").json()["id"])
    assert j["state"] == "ok", j
    b = admin.c.get(f"/api/servers/{sid}/backups").json()["backups"][0]
    assert b["check_ok"] == 1 and "world 'world'" in b["check_note"]


def test_check_catches_a_damaged_backup(admin):
    sid = applied(admin)
    b = backed_up(admin, sid)
    # The server may also have a pre-apply archive. Damage the backup being checked.
    f = Path(admin.app.state.db.one("SELECT file FROM backups WHERE id=?", (b["id"],))["file"])
    data = f.read_bytes()
    f.write_bytes(data[: len(data) // 2])
    j = wait_job(admin.c, admin.c.post(f"/api/backups/{b['id']}/check").json()["id"])
    assert j["state"] == "failed" and "damaged" in j["message"]
    b = admin.c.get(f"/api/servers/{sid}/backups").json()["backups"][0]
    assert b["check_ok"] == 0 and b["checked_at"]


def test_scheduler_checks_the_newest_backup_once(admin, monkeypatch):
    monkeypatch.setattr(main, "CHECK_AFTER", 0)
    sid = applied(admin)
    b = backed_up(admin, sid)
    admin.app.state.scheduler_tick()
    end = time.time() + 10
    while time.time() < end:
        row = admin.c.get(f"/api/servers/{sid}/backups").json()["backups"][0]
        if row["checked_at"] and not admin.c.get(f"/api/servers/{sid}").json()["job"]:
            break
        time.sleep(0.05)
    assert row["id"] == b["id"] and row["check_ok"] == 1


# ---- test boot ------------------------------------------------------------------------------
def test_test_boot_runs_an_isolated_copy_and_cleans_up(admin, monkeypatch):
    monkeypatch.setattr(main, "TESTBOOT_POLL", 0.01)
    sid = applied(admin)
    b = backed_up(admin, sid)
    j = wait_job(admin.c, admin.c.post(f"/api/backups/{b['id']}/test-boot").json()["id"])
    assert j["state"] == "ok", j
    [boot] = [c for c in admin.dk.calls if c[0] == "apply" and c[1] == f"{sid}_testboot"]
    doc = yaml.safe_load(boot[2])
    svc = doc["services"]["server"]
    assert svc["container_name"] == f"mudhut-{sid}_testboot" and "ports" not in svc
    assert svc["labels"] == {"mudhut.testboot": sid}          # no mc-router labels: unreachable for players
    assert ".testboot" in svc["volumes"][0]["source"]          # a copy, never the live world
    assert ("remove", f"{sid}_testboot") in admin.dk.calls
    assert not (admin.cfg.stacks_dir / f"{sid}_testboot.yml").exists()
    assert not (admin.cfg.backups_dir / ".testboot" / sid).exists()
    assert admin.dk.state[sid] == "running"                    # the real server was never touched
    b = admin.c.get(f"/api/servers/{sid}/backups").json()["backups"][0]
    assert b["boot_ok"] == 1 and b["boot_note"].startswith("started in")


def test_test_boot_reports_a_crash(admin, monkeypatch):
    monkeypatch.setattr(main, "TESTBOOT_POLL", 0.01)
    sid = applied(admin)
    b = backed_up(admin, sid)
    name = f"mudhut-{sid}_testboot"
    admin.dk.named_logs[name] = "Loading mods\nException in server tick loop\nMod foo needs bar"
    real_apply = admin.dk.apply

    def crashes(path):
        out = real_apply(path)
        admin.dk.state[path.stem] = "exited"
        return out
    admin.dk.apply = crashes
    j = wait_job(admin.c, admin.c.post(f"/api/backups/{b['id']}/test-boot").json()["id"])
    assert j["state"] == "failed" and "Mod foo needs bar" in j["message"]
    b = admin.c.get(f"/api/servers/{sid}/backups").json()["backups"][0]
    assert b["boot_ok"] == 0 and "Mod foo needs bar" in b["boot_note"]
    assert not (admin.cfg.backups_dir / ".testboot" / sid).exists()


# ---- remove from Mudhut, keep the files -----------------------------------------------------
def test_remove_keeps_world_and_backups_and_can_come_back(admin):
    sid = applied(admin)
    world = Path(admin.c.get(f"/api/servers/{sid}").json()["settings"]["data_path"])
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/remove", json={"backup_first": True}).json()["id"])
    assert j["state"] == "ok", j
    assert ("remove", sid) in admin.dk.calls
    assert admin.c.get(f"/api/servers/{sid}").status_code == 404
    assert admin.c.get("/api/servers").json() == []
    assert (world / "world" / "level.dat").is_file()
    assert not (admin.cfg.stacks_dir / f"{sid}.yml").exists()
    # Only the final backup is kept as the restore file; the first Apply's pre-apply is deleted.
    create(admin)
    kinds = [b["kind"] for b in admin.c.get(f"/api/servers/{sid}/backups").json()["backups"]]
    assert kinds == ["final"]
    files = list((admin.cfg.backups_dir / sid).glob("*.tar.gz"))
    assert len(files) == 1


def test_remove_never_applied_still_takes_the_final_backup(admin):
    sid = create(admin)
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/remove", json={"backup_first": False}).json()["id"])
    assert j["state"] == "ok" and ("remove", sid) not in admin.dk.calls     # no container to remove
    assert admin.c.get("/api/removed").json()["removed"][0]["backups"] == 1  # backup_first=False is ignored now


# ---- removed servers are remembered ----------------------------------------------------------
def removed(admin, sid, backup_first=False):
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/remove", json={"backup_first": backup_first}).json()["id"])
    assert j["state"] == "ok", j


def test_removed_server_is_listed_and_comes_back_as_it_was(admin):
    sid = applied(admin)
    admin.c.post(f"/api/servers/{sid}/people", json={"kind": "whitelist", "name": "Steve"})
    removed(admin, sid, backup_first=True)
    r = admin.c.get("/api/removed").json()["removed"]
    assert len(r) == 1 and r[0]["id"] == sid and r[0]["blocked"] is None
    assert r[0]["backups"] == 1 and r[0]["restore_file"] and r[0]["people"] == 1 and r[0]["world_found"] and r[0]["removed_by"] == "admin"
    assert admin.c.post(f"/api/removed/{sid}/restore").json() == {"id": sid, "job": None}
    d = admin.c.get(f"/api/servers/{sid}").json()
    assert d["pending"] == ["(never applied)"]                    # nothing starts until Apply
    assert [p["name"] for p in d["whitelist"]] == ["Steve"]
    assert admin.c.get("/api/removed").json()["removed"] == []
    assert len(admin.c.get(f"/api/servers/{sid}/backups").json()["backups"]) == 1
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"


def test_removed_server_cant_come_back_over_a_reused_address(admin):
    sid = create(admin)
    removed(admin, sid)
    other = admin.root / "elsewhere"
    create(admin, "survival", data_path=str(other).replace("\\", "/"))   # same address, different world
    r = admin.c.get("/api/removed").json()["removed"][0]
    assert "used again" in r["blocked"]
    assert admin.c.post(f"/api/removed/{sid}/restore").status_code == 409


def test_importing_the_same_folder_clears_the_removed_entry(admin):
    sid = create(admin)
    removed(admin, sid)
    assert admin.c.get("/api/import/folders").json()["folders"]
    assert any(f["removed"] == sid for f in admin.c.get("/api/import/folders").json()["folders"])
    create(admin)
    assert admin.c.get("/api/removed").json()["removed"] == []


def test_forget_removed_server_leaves_files(admin):
    sid = create(admin)
    world = Path(admin.c.get(f"/api/servers/{sid}").json()["settings"]["data_path"])
    removed(admin, sid)
    assert admin.c.delete(f"/api/removed/{sid}").json() == {"ok": True}
    assert admin.c.get("/api/removed").json()["removed"] == []
    assert (world / "world" / "level.dat").is_file()
    assert admin.c.delete(f"/api/removed/{sid}").status_code == 404


def test_missing_world_is_rebuilt_from_the_restore_file(admin):
    import shutil
    sid = applied(admin)
    world = Path(admin.c.get(f"/api/servers/{sid}").json()["settings"]["data_path"])
    removed(admin, sid)
    shutil.rmtree(world)
    r = admin.c.get("/api/removed").json()["removed"][0]
    assert r["blocked"] is None and not r["world_found"] and r["restore_file"]
    out = admin.c.post(f"/api/removed/{sid}/restore").json()
    assert out["id"] == sid and wait_job(admin.c, out["job"]["id"])["state"] == "ok"
    assert (world / "world" / "level.dat").read_bytes() == b"level"
    assert admin.c.get(f"/api/servers/{sid}").json()["pending"] == ["(never applied)"]


def test_missing_world_and_no_backup_blocks_bring_back(admin):
    import shutil
    sid = create(admin)
    world = Path(admin.c.get(f"/api/servers/{sid}").json()["settings"]["data_path"])
    shutil.rmtree(world / "world")          # empty folder: nothing to back up on remove
    removed(admin, sid)
    shutil.rmtree(world)
    assert "no backup" in admin.c.get("/api/removed").json()["removed"][0]["blocked"]
    assert admin.c.post(f"/api/removed/{sid}/restore").status_code == 409


def test_failed_final_backup_stops_the_remove(admin, monkeypatch):
    sid = applied(admin)
    def boom(*a, **k): raise OSError("disk full")
    monkeypatch.setattr(main.backups, "create", boom)
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/remove", json={}).json()["id"])
    assert j["state"] == "failed"
    assert admin.c.get(f"/api/servers/{sid}").status_code == 200
    assert admin.c.get("/api/removed").json()["removed"] == []


# ---- home dashboard --------------------------------------------------------------------------
def test_home_summarises_servers_and_attention(admin):
    a = applied(admin)
    b = create(admin, "creative")
    h = admin.c.get("/api/home").json()
    assert [s["id"] for s in h["servers"]] == [a, b]
    assert any(x["server_id"] == b and x["kind"] == "pending" and "hasn't been applied" in x["text"] for x in h["attention"])
    assert not any(x["server_id"] == a and x["kind"] == "pending" for x in h["attention"])
    assert any(x["server"] == "Survival" for x in h["activity"])
    removed(admin, b)
    h = admin.c.get("/api/home").json()
    assert h["removed"] == 1 and [s["id"] for s in h["servers"]] == [a]
    assert h["activity"][0]["action"] == "removed from Mudhut" and h["activity"][0]["server"] == "Creative"
