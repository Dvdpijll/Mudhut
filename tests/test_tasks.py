"""Timed tasks: validation, when-next maths, running them, warnings, and who may schedule what."""
import json
import time

import pytest

from mudhut import staff, tasks
from mudhut.db import DB
from test_api import create
from test_staff import make_staff

T0 = 1_700_000_000        # Tue 2023-11-14 22:13:20 UTC


# ---- the pure bits --------------------------------------------------------------------
def spec(**kw):
    base = dict(name="Nightly", kind="restart", arg="", days=127, at="04:00", warn=[5, 1])
    base.update(kw)
    return tasks.clean(**base)


def test_validation():
    assert spec().warn == [5, 1]
    assert spec(name="  A   b ").name == "A b"
    for bad in (dict(name=""), dict(kind="reboot"), dict(days=0), dict(days=200), dict(at="4:00"), dict(at="25:00"),
                dict(warn=[7]), dict(kind="backup", warn=[5]), dict(kind="message", arg=""), dict(kind="command", arg="  "),
                dict(kind="message", arg="a\nb")):
        with pytest.raises(tasks.TaskError):
            spec(**bad)
    assert spec(kind="command", arg="/say hi", warn=[]).arg == "say hi"          # the leading slash is dropped
    assert spec(kind="backup", arg="ignored", warn=[]).arg == ""


def test_next_run_picks_the_next_matching_day_in_the_zone():
    # Tue 22:13 UTC; 04:00 every day in UTC -> Wed 04:00
    assert tasks.next_run(127, "04:00", "UTC", T0) == T0 + (5 * 3600 + 46 * 60 + 40)
    # only Fridays -> three days further on
    fri = tasks.next_run(1 << 4, "04:00", "UTC", T0)
    assert fri - tasks.next_run(127, "04:00", "UTC", T0) == 2 * 86400
    # in London (UTC+0 in November) vs New York (UTC-5): 04:00 local is 5 hours apart
    assert tasks.next_run(127, "04:00", "America/New_York", T0) - tasks.next_run(127, "04:00", "Europe/London", T0) == 5 * 3600
    # strictly after: exactly at the time rolls to the next day
    at = tasks.next_run(127, "04:00", "UTC", T0)
    assert tasks.next_run(127, "04:00", "UTC", at) == at + 86400


def test_next_run_survives_the_clocks_changing():
    # UK clocks go forward 2024-03-31 01:00 -> 02:00; a 01:30 task that night doesn't crash and stays on that day
    before = 1_711_846_800                                                       # 2024-03-31 01:00 UTC-ish, just before
    nxt = tasks.next_run(127, "01:30", "Europe/London", before - 86400 * 2)
    assert nxt > before - 86400 * 2
    # a 04:00 task keeps firing at 04:00 local on both sides of the change
    import datetime as dt
    import zoneinfo
    z = zoneinfo.ZoneInfo("Europe/London")
    a = tasks.next_run(127, "04:00", "Europe/London", 1_711_700_000)
    b = tasks.next_run(127, "04:00", "Europe/London", a)
    assert dt.datetime.fromtimestamp(a, z).hour == 4 and dt.datetime.fromtimestamp(b, z).hour == 4


def test_describe():
    assert tasks.describe(127, "04:00") == "Every day at 04:00"
    assert tasks.describe(tasks.WEEKDAYS, "18:30") == "Weekdays at 18:30"
    assert tasks.describe(tasks.WEEKENDS, "09:00") == "Weekends at 09:00"
    assert tasks.describe(0b0000101, "12:00") == "Mon, Wed at 12:00"


def test_warnings_come_once_each_and_never_in_a_burst():
    due = T0 + 600
    assert tasks.warnings_due([10, 5, 1], due, [], T0 - 1) == []                 # 10 minutes and a second away: too early
    assert tasks.warnings_due([10, 5, 1], due, [], T0) == [10]
    assert tasks.warnings_due([10, 5, 1], due, [10], T0 + 300) == [5]
    assert tasks.warnings_due([10, 5, 1], due, [10, 5], T0 + 300) == []
    assert tasks.warnings_due([10, 5, 1], due, [], due - 59) == [1]             # late tick: only the latest, not 3 messages
    assert tasks.warnings_due([10, 5, 1], due, [], due) == []                    # at the time itself: the task runs, no warning
    assert tasks.warned_state(json.dumps({"for": due, "sent": [10]}), due) == [10]
    assert tasks.warned_state(json.dumps({"for": due - 5, "sent": [10]}), due) == []   # belonged to an earlier run


def test_stale_means_missed():
    assert not tasks.stale(T0, T0 + 599) and tasks.stale(T0, T0 + 601)


# ---- through the app ------------------------------------------------------------------
@pytest.fixture
def srv(admin):
    sid = create(admin, "tasked")
    admin.dk.state[sid] = "running"
    store = DB(admin.cfg.data_dir / "mudhut.db")
    return type("S", (), {"env": admin, "c": admin.c, "id": sid, "db": store})


def add(s, **kw):
    body = {"name": "Nightly restart", "kind": "restart", "days": 127, "at": "04:00", "warn": [], **kw}
    r = s.c.post(f"/api/servers/{s.id}/tasks", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def due_now(s, tid, seconds_ago=5):
    s.db.x("UPDATE scheduled_tasks SET next_run=? WHERE id=?", (time.time() - seconds_ago, tid))


def tick(s):
    s.env.app.state.tasks_tick(time.time())


def row(s, tid):
    return dict(s.db.one("SELECT * FROM scheduled_tasks WHERE id=?", (tid,)))


def test_create_list_edit_delete(srv):
    t = add(srv, warn=[5, 1])
    assert t["when"] == "Every day at 04:00" and t["warn"] == [5, 1] and t["next_run"] > time.time()
    lst = srv.c.get(f"/api/servers/{srv.id}/tasks").json()
    assert [x["id"] for x in lst["tasks"]] == [t["id"]] and lst["timezone"]
    r = srv.c.put(f"/api/servers/{srv.id}/tasks/{t['id']}", json={"name": "Weekly", "kind": "backup", "days": 1, "at": "03:15", "warn": []})
    assert r.status_code == 200 and r.json()["when"] == "Mon at 03:15" and r.json()["kind"] == "backup"
    assert srv.c.delete(f"/api/servers/{srv.id}/tasks/{t['id']}").status_code == 200
    assert srv.c.get(f"/api/servers/{srv.id}/tasks").json()["tasks"] == []
    actions = [h["action"] for h in srv.c.get(f"/api/servers/{srv.id}/history").json()]
    assert {"timed task added", "timed task changed", "timed task removed"} <= set(actions)


def test_bad_input_is_a_400(srv):
    for body in ({"name": "", "kind": "restart"}, {"name": "x", "kind": "nope"}, {"name": "x", "kind": "message"},
                 {"name": "x", "kind": "restart", "at": "99:99"}, {"name": "x", "kind": "restart", "days": 0},
                 {"name": "x", "kind": "backup", "warn": [5]}):
        assert srv.c.post(f"/api/servers/{srv.id}/tasks", json=body).status_code in (400, 422), body


def test_limit_per_server(srv):
    for i in range(tasks.MAX_PER_SERVER):
        add(srv, name=f"t{i}")
    r = srv.c.post(f"/api/servers/{srv.id}/tasks", json={"name": "one more", "kind": "restart"})
    assert r.status_code == 400


def test_restart_runs_when_due_and_moves_on(srv):
    t = add(srv)
    due_now(srv, t["id"])
    tick(srv)
    assert ("restart", srv.id) in srv.env.dk.calls
    r = row(srv, t["id"])
    assert r["last_result"] == "restarted" and r["next_run"] > time.time() and r["last_run"]
    tick(srv)
    assert srv.env.dk.calls.count(("restart", srv.id)) == 1                      # not again until tomorrow
    hist = srv.c.get(f"/api/servers/{srv.id}/history").json()
    assert any(h["action"] == "timed task" and h["detail"]["result"] == "restarted" for h in hist)


def test_message_and_command(srv):
    m = add(srv, name="Reminder", kind="message", arg="Join the Discord!")
    c = add(srv, name="Save", kind="command", arg="/save-all")
    due_now(srv, m["id"]); due_now(srv, c["id"])
    tick(srv)
    assert "say Join the Discord!" in srv.env.rcon.sent and "save-all" in srv.env.rcon.sent
    assert row(srv, m["id"])["last_result"] == "sent" and row(srv, c["id"])["last_result"] == "ran"


def test_stop_and_start(srv):
    s1 = add(srv, name="Night off", kind="stop")
    due_now(srv, s1["id"])
    tick(srv)
    assert srv.env.dk.state[srv.id] == "exited" and row(srv, s1["id"])["last_result"] == "stopped"
    s2 = add(srv, name="Morning on", kind="start")
    due_now(srv, s2["id"])
    tick(srv)
    assert srv.env.dk.state[srv.id] == "running" and row(srv, s2["id"])["last_result"] == "started"


def test_skips_when_the_server_is_not_running(srv):
    srv.env.dk.state[srv.id] = "exited"
    t = add(srv)
    due_now(srv, t["id"])
    tick(srv)
    assert ("restart", srv.id) not in srv.env.dk.calls
    assert row(srv, t["id"])["last_result"].startswith("skipped")
    assert row(srv, t["id"])["next_run"] > time.time()


def test_a_run_missed_while_mudhut_was_down_is_skipped_not_replayed(srv):
    t = add(srv)
    due_now(srv, t["id"], seconds_ago=3 * 3600)
    tick(srv)
    assert ("restart", srv.id) not in srv.env.dk.calls
    assert row(srv, t["id"])["last_result"].startswith("missed")


def test_disabled_tasks_do_not_run(srv):
    t = add(srv, enabled=False)
    due_now(srv, t["id"])
    tick(srv)
    assert ("restart", srv.id) not in srv.env.dk.calls


def test_warnings_before_a_restart(srv):
    t = add(srv, warn=[10, 5, 1])
    srv.db.x("UPDATE scheduled_tasks SET next_run=? WHERE id=?", (time.time() + 280, t["id"]))
    tick(srv)
    assert [c for c in srv.env.rcon.sent if c.startswith("say")] == ["say Server restarting in 5 minutes"]
    tick(srv)
    assert len([c for c in srv.env.rcon.sent if c.startswith("say")]) == 1       # said once
    srv.db.x("UPDATE scheduled_tasks SET next_run=? WHERE id=?", (time.time() + 50, t["id"]))
    tick(srv)
    assert srv.env.rcon.sent[-1] == "say Server restarting in 1 minute"
    assert ("restart", srv.id) not in srv.env.dk.calls                           # still waiting for the time itself
    due_now(srv, t["id"])
    tick(srv)
    assert ("restart", srv.id) in srv.env.dk.calls


def test_no_warning_to_a_server_that_is_off(srv):
    srv.env.dk.state[srv.id] = "exited"
    t = add(srv, warn=[5])
    srv.db.x("UPDATE scheduled_tasks SET next_run=? WHERE id=?", (time.time() + 200, t["id"]))
    tick(srv)
    assert not [c for c in srv.env.rcon.sent if c.startswith("say")]


def test_changing_the_time_zone_reworks_the_time(srv):
    t = add(srv)
    srv.db.x("UPDATE scheduled_tasks SET tz='Pacific/Auckland', next_run=? WHERE id=?", (time.time() + 99999, t["id"]))
    tick(srv)                                    # stored zone differs from Mudhut's: worked out again, nothing runs
    r = row(srv, t["id"])
    assert r["tz"] != "Pacific/Auckland" and ("restart", srv.id) not in srv.env.dk.calls


def test_run_now(srv):
    t = add(srv, name="Save", kind="command", arg="save-all")
    r = srv.c.post(f"/api/servers/{srv.id}/tasks/{t['id']}/run")
    assert r.status_code == 200 and r.json()["result"] == "ran" and "save-all" in srv.env.rcon.sent
    assert srv.c.post(f"/api/servers/{srv.id}/tasks/999/run").status_code == 404


def test_other_servers_tasks_are_not_reachable_through_this_one(srv):
    other = create(srv.env, "other")
    t = add(srv)
    assert srv.c.put(f"/api/servers/{other}/tasks/{t['id']}", json={"name": "x", "kind": "restart"}).status_code == 404
    assert srv.c.delete(f"/api/servers/{other}/tasks/{t['id']}").status_code == 404


# ---- permissions ----------------------------------------------------------------------
def test_scheduling_needs_the_permission_and_the_matching_one(srv):
    env = srv.env
    mod = make_staff(env, "sam", servers=[srv.id])                               # basic preset: no "schedule"
    body = {"name": "x", "kind": "restart"}
    assert mod.post(f"/api/servers/{srv.id}/tasks", json=body).status_code == 403
    assert mod.get(f"/api/servers/{srv.id}/tasks").status_code == 200            # looking is fine

    def grant(*perms):
        r = env.c.put("/api/admins/sam/access", json={"role": "moderator", "servers": [srv.id], "perms": list(perms)})
        assert r.status_code == 200, r.text

    grant("schedule")                                                            # may schedule, but can't run things by hand
    assert mod.post(f"/api/servers/{srv.id}/tasks", json=body).status_code == 403
    assert mod.post(f"/api/servers/{srv.id}/tasks", json={"name": "c", "kind": "command", "arg": "op sam"}).status_code == 403
    assert mod.post(f"/api/servers/{srv.id}/tasks", json={"name": "b", "kind": "backup"}).status_code == 403
    grant("schedule", "run")
    ok = mod.post(f"/api/servers/{srv.id}/tasks", json=body)
    assert ok.status_code == 200
    assert mod.post(f"/api/servers/{srv.id}/tasks", json={"name": "b", "kind": "backup"}).status_code == 403   # needs backups_create
    grant("schedule", "run", "backups_create")
    assert mod.post(f"/api/servers/{srv.id}/tasks", json={"name": "b", "kind": "backup"}).status_code == 200
    # taking "run" away also stops them editing or deleting the restart they made
    grant("schedule", "backups_create")
    assert mod.delete(f"/api/servers/{srv.id}/tasks/{ok.json()['id']}").status_code == 403


def test_moderators_only_schedule_on_their_own_servers(srv):
    other = create(srv.env, "elsewhere")
    mod = make_staff(srv.env, "sam", servers=[srv.id])
    srv.env.c.put("/api/admins/sam/access", json={"role": "moderator", "servers": [srv.id], "perms": ["schedule", "run"]})
    assert mod.post(f"/api/servers/{other}/tasks", json={"name": "x", "kind": "restart"}).status_code == 403
    assert mod.get(f"/api/servers/{other}/tasks").status_code == 403


def test_trusted_preset_includes_scheduling_and_basic_does_not():
    assert "schedule" in staff.PRESETS["trusted"] and "schedule" not in staff.PRESETS["basic"]


def test_an_old_daily_restart_moves_to_the_schedule_once(srv):
    """0.48 replaced the Settings tab's Daily restart with timed tasks; a restart that was on must keep happening, once."""
    from conftest import FakeMail, fake_lookup, fake_names
    from mudhut.main import create_app
    env = srv.env
    r = env.c.put(f"/api/servers/{srv.id}/restart-schedule", json={"enabled": True, "time": "05:30"})
    assert r.status_code == 200, r.text

    def restart_mudhut():
        return create_app(env.cfg, docker=env.dk, lookup=fake_lookup, rcon_cmd=env.rcon, send_mail=FakeMail(), name_lookup=fake_names)

    restart_mudhut()
    restart_mudhut()                                                             # a second start moves nothing again
    moved = [dict(x) for x in srv.db.q("SELECT * FROM scheduled_tasks WHERE server_id=?", (srv.id,))]
    assert len(moved) == 1
    t = moved[0]
    assert (t["name"], t["kind"], t["at_time"], t["days"], json.loads(t["warn"]), t["enabled"]) == ("Daily restart", "restart", "05:30", 127, [5, 1], 1)
    assert t["next_run"] == 0                                                    # worked out on the first tick, never fired at start-up
    assert env.c.get(f"/api/servers/{srv.id}/restart-schedule").json()["enabled"] is False
