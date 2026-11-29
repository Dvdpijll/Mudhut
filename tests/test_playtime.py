"""Playtime: minutes counted from the monitor's samples, all-time from the world's
own stats files, merged per player, and shown to admins and players."""
import json
import time

from mudhut import playtime
from test_access import new_player
from test_api import create
from test_health import _row, running_server

STEVE = "00000000-0000-0000-0000-000000000001"
ALEX = "00000000-0000-0000-0000-000000000002"


def stats(world, uuid, ticks, key="minecraft:play_time", folder=("players", "stats")):
    d = world.joinpath(*folder)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{uuid}.json").write_text(json.dumps({"stats": {"minecraft:custom": {key: ticks}}, "DataVersion": 4556}))


def test_all_time_reads_new_and_old_layouts(tmp_path):
    world = tmp_path / "world"
    stats(world, STEVE, 20 * 3600)                                           # 26.x
    stats(world, ALEX, 20 * 60, key="minecraft:play_one_minute", folder=("stats",))   # before 1.17
    (world / "stats" / "not-a-uuid.json").write_text("{}")
    (world / "stats" / f"{'0' * 8}-0000-0000-0000-00000000000x.json").write_text("garbage")
    assert playtime._read_all_time(str(tmp_path), 100) == {STEVE: 3600.0, ALEX: 60.0}


def test_minutes_are_credited_per_day_and_gaps_are_not(admin):
    sid = running_server(admin)
    mon = admin.app.state.monitor
    t0 = time.time() - 3600
    for i in range(5):
        playtime.credit(mon.db, sid, ["Steve", "Alex"] if i < 3 else ["Steve"], t0 + i * 60, t0 + (i - 1) * 60 if i else None, mon.tz)
    playtime.credit(mon.db, sid, ["Steve"], t0 + 2000, t0 + 240, mon.tz)       # Mudhut was down: not counted
    rows = {r["name"]: r for r in playtime.summary(mon.db, sid, "/nowhere", time.time(), mon.tz, [])}
    assert rows["Steve"]["week"] == 300 and rows["Alex"]["week"] == 180
    assert rows["Steve"]["last_seen"] == t0 + 2000
    assert [r["name"] for r in playtime.summary(mon.db, sid, "/nowhere", time.time(), mon.tz, [])] == ["Steve", "Alex"]


def test_monitor_counts_who_is_online(admin):
    sid = running_server(admin)
    mon = admin.app.state.monitor
    now = time.time()
    admin.dk.counters[sid] = {"cpu_ns": 0, "mem_mb": 1, "mem_limit_mb": 2, "net_rx": 0, "net_tx": 0}
    mon.sample(sid, *_row(admin, sid), now)
    mon.sample(sid, *_row(admin, sid), now + 60)
    admin.app.state.monitor.db.x("DELETE FROM metrics")
    r = admin.c.get(f"/api/servers/{sid}/playtime").json()
    steve = next(p for p in r["players"] if p["name"] == "Steve")     # FakeRcon: Steve is online
    assert steve["week"] >= 60 and steve["today"] >= 60


def test_admin_view_merges_stats_files_by_uuid(admin):
    sid = create(admin)
    world = admin.root / "survival" / "world"
    stats(world, STEVE, 20 * 7200)
    stats(world, ALEX, 20 * 600)
    (admin.root / "survival" / "usercache.json").write_text(json.dumps([{"uuid": STEVE, "name": "Steve", "expiresOn": "x"}]))
    mon = admin.app.state.monitor
    playtime.credit(mon.db, sid, ["Steve"], time.time(), None, mon.tz)
    rows = admin.c.get(f"/api/servers/{sid}/playtime").json()["players"]
    steve = next(p for p in rows if p["name"] == "Steve")
    assert steve["uuid"] == STEVE and steve["all_time"] == 7200 and steve["week"] == 60
    other = next(p for p in rows if p["uuid"] == ALEX)
    assert other["name"] == ALEX[:8] and other["all_time"] == 600 and other["last_seen"] is None


def test_player_page_shows_the_weekly_board_and_your_numbers(admin):
    sid = create(admin, whitelist_enabled=False)
    mon = admin.app.state.monitor
    t = time.time()
    for i in range(3):
        playtime.credit(mon.db, sid, ["JoshMC", "Steve"], t + i * 60, t + (i - 1) * 60 if i else None, mon.tz)
    playtime.credit(mon.db, sid, ["Steve"], t + 180, t + 120, mon.tz)
    pid, pc = new_player(admin, mc="JoshMC")
    from test_join_proof import assign
    from test_access import prove
    assign(admin,pid,sid);prove(admin,sid,pid)
    card = next(s for s in pc.get("/api/play/state").json()["servers"] if s["id"] == sid)
    assert card["playtime"]["top_week"] == [{"name": "Steve", "seconds": 240}, {"name": "JoshMC", "seconds": 180}]
    assert card["playtime"]["you"] == {"week": 180, "all_time": 180}
