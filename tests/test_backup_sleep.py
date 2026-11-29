"""Task 5 (2026-11-18): Foundry's backups kept failing with "World saves could not be re-enabled" and "Server power state
changed during backup". Both are the same event: a long backup of a running server, which the router puts to sleep
partway. The first message hid the real cause and left a recovery marker for nothing; the retry came an hour later."""
import time

from conftest import wait_job
from mudhut import backups
from test_job_history_and_checks import applied


def fall_asleep_during_backup(admin, sid, monkeypatch, console_dies=True, stop=True):
    real = backups.create

    def create(*a, **kw):
        out = real(*a, **kw)
        if stop:
            admin.dk.state[sid] = "exited"             # the router put it to sleep while the archive was being written
            admin.dk.finished[sid] = "2026-11-18T12:00:00.000000000Z"
        if console_dies:
            admin.rcon.up = False
        return out
    monkeypatch.setattr(backups, "create", create)


def run(admin, sid):
    return wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/backups").json()["id"])


def test_a_server_that_slept_mid_backup_is_reported_as_that_and_leaves_no_marker(admin, monkeypatch):
    sid = applied(admin)
    admin.dk.state[sid] = "running"
    fall_asleep_during_backup(admin, sid, monkeypatch)
    job = run(admin, sid)
    db = admin.app.state.db
    assert job["state"] == "failed" and "power state changed" in job["message"]
    assert not db.get_meta("save_pause:" + sid)                         # nothing left to switch back on
    assert "world saving recovery needed" not in [r["action"] for r in db.q("SELECT action FROM history WHERE server_id=?", (sid,))]
    assert db.one("SELECT state FROM backups ORDER BY id DESC LIMIT 1")["state"] == "failed"


def test_a_running_server_whose_console_dies_still_keeps_its_recovery_marker(admin, monkeypatch):
    sid = applied(admin)
    admin.dk.state[sid] = "running"
    fall_asleep_during_backup(admin, sid, monkeypatch, console_dies=True, stop=False)
    job = run(admin, sid)
    db = admin.app.state.db
    assert job["state"] == "failed" and "could not be re-enabled" in job["message"]
    assert db.get_meta("save_pause:" + sid)                             # it is still running with saving off: keep trying
    assert "world saving recovery needed" in [r["action"] for r in db.q("SELECT action FROM history WHERE server_id=?", (sid,))]


def test_a_scheduled_backup_that_lost_its_server_to_sleep_is_taken_again_at_once(admin, monkeypatch):
    sid = applied(admin)
    admin.dk.state[sid] = "running"
    db = admin.app.state.db
    db.x("DELETE FROM backups")
    db.x("INSERT INTO backups(server_id, file, kind, state, created_at) VALUES(?,?,?,?,?)",
         (sid, "", "scheduled", "ok", time.time() - 7 * 3600))
    fall_asleep_during_backup(admin, sid, monkeypatch, console_dies=False)
    admin.app.state.scheduler_tick()
    j = admin.app.state.jobs.active(sid)
    assert j is not None
    done = wait_job(admin.c, j["id"])
    assert done["state"] == "ok", done                                  # the second try ran on the stopped server
    rows = [dict(r) for r in db.q("SELECT state FROM backups WHERE server_id=? AND kind='scheduled' ORDER BY id", (sid,))]
    assert [r["state"] for r in rows][-2:] == ["failed", "ok"]


def test_a_server_woken_mid_backup_is_not_retried_straight_away(admin, monkeypatch):
    sid = applied(admin)
    admin.dk.state[sid] = "exited"
    db = admin.app.state.db
    db.x("DELETE FROM backups")
    db.x("INSERT INTO backups(server_id, file, kind, state, created_at) VALUES(?,?,?,?,?)",
         (sid, "", "scheduled", "ok", time.time() - 7 * 3600))
    real = backups.create

    def create(*a, **kw):
        out = real(*a, **kw)
        admin.dk.state[sid] = "running"                                 # a player woke it while the archive was written
        return out
    monkeypatch.setattr(backups, "create", create)
    admin.app.state.scheduler_tick()
    j = admin.app.state.jobs.active(sid)
    assert j is not None
    done = wait_job(admin.c, j["id"])
    assert done["state"] == "failed" and "power state changed" in done["message"]
    scheduled = db.one("SELECT count(*) AS n FROM backups WHERE server_id=? AND kind='scheduled' AND created_at > ?", (sid, time.time() - 600))["n"]
    assert scheduled == 1                                               # one attempt, the hourly rhythm takes over
