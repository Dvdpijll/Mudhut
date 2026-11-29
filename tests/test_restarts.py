"""A daily restart, with a warning to the players first - off until switched on."""
import datetime as dt
import json

import pytest

from mudhut import restarts
from test_api import create

TZ = dt.timezone.utc


def at(h, m, day=26):
    return dt.datetime(2026, 10, day, h, m, 0, tzinfo=TZ)


def rec(time="04:00", enabled=True, done=None):
    return {"enabled": enabled, "time": time, "done": done or {}}


@pytest.mark.parametrize("h,m,step", [(3, 54, None), (3, 55, "warn5"), (3, 58, "warn5"), (3, 59, "warn1"), (4, 0, "go"), (4, 4, "go"), (4, 5, None), (12, 0, None), (23, 0, None)])
def test_each_step_has_its_own_window(h, m, step):
    got = restarts.stage(rec(), at(h, m))
    assert (got[0] if got else None) == step
    if got:
        assert got[1] == "2026-10-26"


def test_a_step_happens_once_a_day():
    assert restarts.stage(rec(done={"warn5": "2026-10-26"}), at(3, 56)) is None
    assert restarts.stage(rec(done={"go": "2026-10-25"}), at(4, 1)) == ("go", "2026-10-26")      # yesterday's run does not count
    assert restarts.stage(rec(enabled=False), at(4, 0)) is None


def test_a_restart_just_after_midnight_warns_before_midnight():
    r = rec("00:02")
    assert restarts.stage(r, at(23, 58)) == ("warn5", "2026-10-27")                              # the restart belongs to the next day
    assert restarts.stage(r, at(0, 1, day=27)) == ("warn1", "2026-10-27")
    assert restarts.stage(r, at(0, 2, day=27)) == ("go", "2026-10-27")
    assert restarts.stage(rec("23:58"), at(0, 1, day=27)) == ("go", "2026-10-26")                # a late tick still belongs to the day it was for


@pytest.mark.parametrize("bad", ["", "4:00", "24:00", "04:60", "04:00:00", "noon", "04-00"])
def test_times_must_be_hh_mm(admin, bad):
    sid = create(admin)
    assert admin.c.put(f"/api/servers/{sid}/restart-schedule", json={"enabled": True, "time": bad}).status_code == 422


def test_schedule_is_off_by_default_saved_logged_and_a_new_time_starts_fresh(admin):
    sid = create(admin)
    r = admin.c.get(f"/api/servers/{sid}/restart-schedule").json()
    assert r["enabled"] is False and r["time"] == "04:00" and r["tz"]
    assert admin.c.put(f"/api/servers/{sid}/restart-schedule", json={"enabled": True, "time": "05:30"}).json()["time"] == "05:30"
    assert admin.c.get(f"/api/servers/{sid}/restart-schedule").json() == {"enabled": True, "time": "05:30", "tz": r["tz"]}
    assert "restart schedule changed" in [h["action"] for h in admin.c.get(f"/api/servers/{sid}/history").json()]


def local_ts(admin, h, m, day=26):
    return dt.datetime(2026, 10, day, h, m, tzinfo=admin.app.state.monitor.tz).timestamp()


def turn_on(admin, sid, time="04:00"):
    admin.dk.state[sid] = "running"
    assert admin.c.put(f"/api/servers/{sid}/restart-schedule", json={"enabled": True, "time": time}).status_code == 200
    # the API judges "now" by the real clock; these tests use a fixed day, so clear anything that marked
    admin.app.state.db.set_meta("restart:" + sid, json.dumps({"enabled": True, "time": time, "done": {}}))


def says(admin):
    return [c for c in admin.rcon.sent if c.startswith("say ")]


def test_the_tick_warns_twice_then_restarts_once(admin):
    sid = create(admin)
    turn_on(admin, sid)
    admin.dk.calls.clear(); admin.rcon.sent.clear()
    tick = admin.app.state.restarts_tick
    tick(local_ts(admin, 3, 40))
    assert not says(admin) and ("restart", sid) not in admin.dk.calls                        # too early: nothing
    tick(local_ts(admin, 3, 55)); tick(local_ts(admin, 3, 56))
    assert says(admin) == ["say Server restarting in 5 minutes"]                              # once, not once per tick
    tick(local_ts(admin, 3, 59))
    assert len(says(admin)) == 2 and "1 minute" in says(admin)[1] and ("restart", sid) not in admin.dk.calls
    tick(local_ts(admin, 4, 0)); tick(local_ts(admin, 4, 1))
    assert admin.dk.calls.count(("restart", sid)) == 1
    h = admin.c.get(f"/api/servers/{sid}/history").json()
    assert [x for x in h if x["action"] == "scheduled restart"][0]["actor"] == "scheduler"
    tick(local_ts(admin, 3, 55, day=27)); assert len(says(admin)) == 3                        # and again the next day


def test_nothing_happens_when_it_is_off_or_the_server_is_not_running(admin):
    sid = create(admin)
    admin.dk.state[sid] = "running"
    admin.dk.calls.clear(); admin.rcon.sent.clear()
    tick = admin.app.state.restarts_tick
    for h, m in ((3, 55), (3, 59), (4, 0)):
        tick(local_ts(admin, h, m))                                                           # never switched on
    assert not says(admin) and ("restart", sid) not in admin.dk.calls
    turn_on(admin, sid)
    admin.dk.state[sid] = "exited"                                                            # asleep: not woken up just to be restarted
    for h, m in ((3, 55), (3, 59), (4, 0)):
        tick(local_ts(admin, h, m, day=27))
    assert not says(admin) and ("restart", sid) not in admin.dk.calls


def test_a_busy_server_is_tried_again_inside_the_window(admin):
    sid = create(admin)
    turn_on(admin, sid)
    admin.dk.calls.clear()
    tick = admin.app.state.restarts_tick
    import threading
    gate = threading.Event()
    jobs = admin.app.state.jobs if hasattr(admin.app.state, "jobs") else None
    if jobs is None:
        pytest.skip("jobs not exposed")
    jobs.start(sid, "backup", lambda p: gate.wait(5), actor="test")
    try:
        tick(local_ts(admin, 4, 0))
        assert ("restart", sid) not in admin.dk.calls                                         # a backup is running: wait
    finally:
        gate.set()
    import time
    for _ in range(100):
        if not jobs.active(sid):
            break
        time.sleep(0.05)
    tick(local_ts(admin, 4, 2))
    assert admin.dk.calls.count(("restart", sid)) == 1


def test_a_restart_that_fails_is_logged_and_reported(admin):
    sid = create(admin)
    turn_on(admin, sid)
    def boom(_sid):
        raise RuntimeError("docker said no")
    admin.dk.restart = boom
    admin.app.state.restarts_tick(local_ts(admin, 4, 0))
    h = admin.c.get(f"/api/servers/{sid}/history").json()
    failed = [x for x in h if x["action"] == "scheduled restart failed"]
    assert failed and "docker said no" in failed[0]["detail"]["error"]
