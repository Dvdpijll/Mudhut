"""A livelier player page: a message from the admin, when a server is busy, and what happened lately."""
import datetime as dt
import time

from test_api import create
from test_activity import NOW, look, rig


def db_history(admin):
    return [dict(r) for r in admin.app.state.db.q("SELECT action FROM history WHERE server_id=''")]


def state(admin):
    r = admin.c.get("/api/play/state")           # the admin previews the player page with the same data
    assert r.status_code == 200, r.text
    return r.json()


def test_the_page_state_carries_the_new_fields(admin):
    create(admin, name="Survival")
    st = state(admin)
    assert st["notice"] == "" and st["lately"] == [] and st["tz"] and abs(st["now"] - time.time()) < 5
    assert st["servers"][0]["busy"] is None                                       # no samples yet


def test_the_admin_message_is_tidied_limited_and_shown(admin):
    assert admin.c.get("/api/play-notice").json() == {"text": ""}
    r = admin.c.put("/api/play-notice", json={"text": "  Restart   on\nSunday\t at 4am  "})
    assert r.status_code == 200 and r.json()["text"] == "Restart on Sunday at 4am"
    assert state(admin)["notice"] == "Restart on Sunday at 4am"
    assert admin.c.put("/api/play-notice", json={"text": "x" * 281}).status_code == 422
    assert admin.c.put("/api/play-notice", json={"text": "x" * 280}).status_code == 200
    assert admin.c.put("/api/play-notice", json={"text": ""}).json() == {"text": ""}
    assert state(admin)["notice"] == ""
    assert "player notice changed" in [h["action"] for h in db_history(admin)]


def test_the_message_routes_need_an_admin_login(admin):
    from fastapi.testclient import TestClient
    anon = TestClient(admin.app, headers={"X-Mudhut": "1"})
    assert anon.get("/api/play-notice").status_code in (401, 403)
    assert anon.put("/api/play-notice", json={"text": "hi"}).status_code in (401, 403)


def test_joins_and_leaves_are_kept_for_the_page_even_with_no_channel(admin):
    sid, mon, sent, who = rig(admin)
    admin.app.state.db.set_meta("activity_url", "")                               # nothing is posted anywhere
    look(mon, sid, NOW)
    who["names"] = ["Josh"]; look(mon, sid, NOW + 60)
    who["names"] = []; look(mon, sid, NOW + 60 + 30 * 60); look(mon, sid, NOW + 60 + 30 * 60 + 120)
    assert sent == []
    rows = [dict(r) for r in admin.app.state.db.q("SELECT kind, name, seconds FROM activity_log ORDER BY at")]
    assert rows == [{"kind": "join", "name": "Josh", "seconds": None}, {"kind": "leave", "name": "Josh", "seconds": 30 * 60}]


def test_a_dropped_connection_and_hidden_players_are_not_kept(admin):
    sid, mon, sent, who = rig(admin)
    db = admin.app.state.db
    p = admin.c.post("/api/players", json={"name": "Quiet", "mc_name": "QuietMC", "email": "q@example.com"}).json()
    db.x("UPDATE players SET proven_at=1, stats_hidden=1 WHERE id=?", (p["player"]["id"],))
    look(mon, sid, NOW)
    who["names"] = ["Josh", "QuietMC"]; look(mon, sid, NOW + 60)
    who["names"] = ["QuietMC"]; look(mon, sid, NOW + 120)
    who["names"] = ["Josh", "QuietMC"]; look(mon, sid, NOW + 180)                 # Josh came straight back
    assert [(r["kind"], r["name"]) for r in db.q("SELECT kind, name FROM activity_log")] == [("join", "Josh")]


def test_lately_is_newest_first_capped_and_names_the_server(admin):
    sid, mon, sent, who = rig(admin)
    look(mon, sid, NOW)
    for i in range(14):
        who["names"] = [f"P{i}"]; look(mon, sid, NOW + 60 * (i + 1))
    items = state(admin)["lately"]
    assert len(items) == 10 and all(x["server"] == "Survival" for x in items)
    assert [x["at"] for x in items] == sorted((x["at"] for x in items), reverse=True)
    assert {"server", "kind", "name", "at", "seconds"} == set(items[0])


def test_lately_and_busy_leave_out_servers_the_player_cannot_see(admin):
    from test_access import new_player, server
    one = server(admin, "survival", name="Survival")
    two = server(admin, "secret", name="Secret")
    pid, pc = new_player(admin)
    admin.c.post(f"/api/players/{pid}/access", json={"server_id": one, "kind": "whitelist", "on": True})
    db = admin.app.state.db
    now = time.time()
    for sid, who in ((one, "Visible"), (two, "Hidden")):
        db.x("INSERT INTO activity_log(server_id, at, kind, name, seconds) VALUES(?,?,?,?,NULL)", (sid, now - 60, "join", who))
    st = pc.get("/api/play/state").json()
    assert [x["name"] for x in st["lately"]] == ["Visible"] and [x["server"] for x in st["lately"]] == ["Survival"]
    assert [s["id"] for s in st["servers"]] == [one]
    assert {x["name"] for x in state(admin)["lately"]} == {"Visible", "Hidden"}            # the admin preview sees all


def test_old_activity_is_pruned(admin):
    sid, mon, sent, who = rig(admin)
    db = admin.app.state.db
    now = time.time()
    db.x("INSERT INTO activity_log(server_id, at, kind, name, seconds) VALUES(?,?,?,?,NULL)", (sid, now - 20 * 86400, "join", "Old"))
    db.x("INSERT INTO activity_log(server_id, at, kind, name, seconds) VALUES(?,?,?,?,NULL)", (sid, now - 3600, "join", "New"))
    mon._last_prune = 0
    mon.tick(now)
    assert [r["name"] for r in db.q("SELECT name FROM activity_log")] == ["New"]


def fill_metrics(admin, sid, days, busy_hour, tz):
    db = admin.app.state.db
    now = time.time()
    start = now - days * 86400
    t = start
    while t < now:
        hour = dt.datetime.fromtimestamp(t, tz).hour
        db.x("INSERT INTO metrics(server_id, at, running, players) VALUES(?,?,1,?)", (sid, t, 4 if hour == busy_hour else (1 if hour == (busy_hour + 1) % 24 else 0)))
        t += 300                                                                   # every five minutes is plenty for the test


def test_busy_hours_show_when_the_server_is_busiest(admin):
    sid = create(admin, name="Survival")
    mon = admin.app.state.monitor
    fill_metrics(admin, sid, 3, 20, mon.tz)
    b = state(admin)["servers"][0]["busy"]
    assert b["peak"] == 20 and len(b["hours"]) == 24 and b["hours"][20] == 4 and b["hours"][21] == 1 and b["hours"][3] == 0
    assert set(b) == {"hours", "peak"}                                             # counts only, no names


def test_too_little_history_shows_no_busy_bars(admin):
    sid = create(admin, name="Survival")
    fill_metrics(admin, sid, 1, 20, admin.app.state.monitor.tz)                    # one day is not enough to call a pattern
    assert state(admin)["servers"][0]["busy"] is None


def test_a_server_nobody_ever_joined_shows_no_busy_bars(admin):
    sid = create(admin, name="Survival")
    db = admin.app.state.db
    now = time.time()
    t = now - 3 * 86400
    while t < now:
        db.x("INSERT INTO metrics(server_id, at, running, players) VALUES(?,?,1,0)", (sid, t)); t += 300
    assert state(admin)["servers"][0]["busy"] is None


def test_someone_who_hides_their_stats_later_leaves_the_lately_list(admin):
    sid, mon, sent, who = rig(admin)
    db = admin.app.state.db
    db.x("INSERT INTO activity_log(server_id, at, kind, name, seconds) VALUES(?,?,?,?,NULL)", (sid, time.time() - 60, "join", "LaterQuiet"))
    assert [x["name"] for x in state(admin)["lately"]] == ["LaterQuiet"]
    p = admin.c.post("/api/players", json={"name": "Q", "mc_name": "LaterQuiet", "email": "q2@example.com"}).json()
    db.x("UPDATE players SET proven_at=1, stats_hidden=1 WHERE id=?", (p["player"]["id"],))
    assert state(admin)["lately"] == []


def test_an_extra_cannot_start_with_a_dot(admin):
    sid = create(admin, name="Survival")
    assert admin.c.post(f"/api/servers/{sid}/extras", json={"project": ".."}).status_code == 422


def test_join_steps_never_offer_a_missing_download(admin):
    sid = create(admin, name="Survival")
    admin.c.put("/api/play-notice", json={"text": ""})
    import re
    setup = open("mudhut/static/play-setup.js", encoding="utf-8").read()
    world = open("mudhut/static/play-world.js", encoding="utf-8").read()
    assert "The pack file is still being made" in setup and "j.download ?" in world       # a missing file shows a note and a disabled button, never a dead link
