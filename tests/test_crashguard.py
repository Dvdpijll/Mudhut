"""A server that crashes again and again is stopped, not restarted for ever."""
import json

import pytest

from mudhut import crashguard
from test_api import create

NOW = 5_000_000


def arm(admin):
    """Alerts on, a webhook that records what it is sent."""
    db = admin.app.state.db
    db.set_meta("alerts", "1")
    db.set_meta("push_url", "https://ntfy.example.com/mudhut")
    sent = []
    admin.app.state.monitor.send_push = lambda *a: sent.append(a)
    return sent


def running(admin):
    sid = create(admin)
    admin.dk.state[sid] = "running"
    return sid


def test_a_loop_of_crashes_stops_the_server_and_tells_the_admin(admin):
    sid = running(admin); sent = arm(admin)
    tick = admin.app.state.guard_tick
    admin.dk.calls.clear()
    tick(NOW)                                                          # the first look only learns the starting count
    for i, n in enumerate((1, 2), start=1):
        admin.dk.restart_counts[sid] = n
        tick(NOW + 60 * i)
    assert ("stop", sid) not in admin.dk.calls and not sent             # two crashes: Docker's restart is doing its job
    admin.dk.restart_counts[sid] = 3
    tick(NOW + 180)
    assert admin.dk.calls.count(("stop", sid)) == 1 and admin.dk.state[sid] == "exited"
    assert len(sent) == 1 and "kept crashing" in sent[0][2] and "3 times" in sent[0][3]
    h = admin.c.get(f"/api/servers/{sid}/history").json()
    assert [x for x in h if x["action"] == "stopped after repeated crashes"][0]["actor"] == "mudhut"
    g = admin.c.get(f"/api/servers/{sid}/crash-guard").json()
    assert g["enabled"] and g["tripped_at"] == NOW + 180 and g["tripped_count"] == 3
    tick(NOW + 240)
    assert admin.dk.calls.count(("stop", sid)) == 1                     # a stopped server is left alone


def test_slow_crashes_do_not_add_up(admin):
    sid = running(admin); sent = arm(admin)
    tick = admin.app.state.guard_tick
    tick(NOW)
    for i in range(1, 6):
        admin.dk.restart_counts[sid] = i
        tick(NOW + 3600 * i)                                            # one an hour: a flaky server, not a loop
    assert ("stop", sid) not in admin.dk.calls and not sent


def test_a_new_container_resets_the_count(admin):
    sid = running(admin)
    tick = admin.app.state.guard_tick
    admin.dk.restart_counts[sid] = 40; tick(NOW)
    admin.dk.restart_counts[sid] = 0; tick(NOW + 60)                    # Apply made the container again
    admin.dk.restart_counts[sid] = 1; tick(NOW + 120)
    assert ("stop", sid) not in admin.dk.calls
    assert crashguard.observe(admin.app.state.db, sid, 1, NOW + 130) == 1


def test_switched_off_it_never_stops_anything(admin):
    sid = running(admin)
    assert admin.c.put(f"/api/servers/{sid}/crash-guard", json={"enabled": False}).json()["enabled"] is False
    tick = admin.app.state.guard_tick
    tick(NOW)
    admin.dk.restart_counts[sid] = 10; tick(NOW + 60)
    assert ("stop", sid) not in admin.dk.calls
    assert "crash guard changed" in [h["action"] for h in admin.c.get(f"/api/servers/{sid}/history").json()]


def test_on_by_default_and_a_stopped_server_is_not_touched(admin):
    sid = create(admin)
    assert admin.c.get(f"/api/servers/{sid}/crash-guard").json()["enabled"] is True
    admin.dk.state[sid] = "exited"
    tick = admin.app.state.guard_tick
    tick(NOW); admin.dk.restart_counts[sid] = 9; tick(NOW + 60)
    assert ("stop", sid) not in admin.dk.calls                          # already stopped: nothing to stop


def test_a_busy_server_is_left_to_its_job(admin):
    import threading, time
    sid = running(admin)
    jobs = admin.app.state.jobs if hasattr(admin.app.state, "jobs") else None
    if jobs is None:
        pytest.skip("jobs not exposed")
    gate = threading.Event()
    tick = admin.app.state.guard_tick
    tick(NOW)
    jobs.start(sid, "backup", lambda p: gate.wait(5), actor="test")
    try:
        admin.dk.restart_counts[sid] = 5; tick(NOW + 60)
        assert ("stop", sid) not in admin.dk.calls
    finally:
        gate.set()
        for _ in range(100):
            if not jobs.active(sid):
                break
            time.sleep(0.05)


def test_unknown_server_and_bad_body(admin):
    assert admin.c.get("/api/servers/nope/crash-guard").status_code == 404
    sid = create(admin)
    assert admin.c.put(f"/api/servers/{sid}/crash-guard", json={"enabled": "maybe"}).status_code == 422
    assert admin.c.put(f"/api/servers/{sid}/crash-guard", json={}).status_code == 422


def test_garbage_in_the_record_does_not_break_it(admin):
    sid = create(admin)
    admin.app.state.db.set_meta("crashguard:" + sid, "{not json")
    assert crashguard.get(admin.app.state.db, sid)["enabled"] is True
    admin.app.state.db.set_meta("crashguard:" + sid, json.dumps([1, 2]))
    assert crashguard.observe(admin.app.state.db, sid, 3, NOW) == 0



def test_the_stop_does_not_depend_on_an_alert_and_shows_in_health(admin):
    sid = running(admin)                                               # no alerts, no email, no phone address set up
    import time
    tick = admin.app.state.guard_tick
    t0 = time.time() - 61                                              # both ticks precede the health API's snapshot clock
    tick(t0)
    admin.dk.restart_counts[sid] = 3; tick(t0 + 60)
    assert admin.dk.state[sid] == "exited"
    events = admin.c.get(f"/api/servers/{sid}/health").json()["events"]
    assert any(e["kind"] == "stopped" and e["severity"] == "bad" and "crash guard" in e["title"] for e in events)
