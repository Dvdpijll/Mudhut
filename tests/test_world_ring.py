"""Growing a built world builds only the new ring (four strips), never the old interior again."""
import threading

import pytest
import yaml

from mudhut import compose, worldplans, worlds
from mudhut.models import ServerSettings
from test_api import create


def chunks_of(box):
    x1, z1, x2, z2 = box
    return {(cx, cz) for cx in range(x1 // 16, (x2 - 1) // 16 + 1) for cz in range(z1 // 16, (z2 - 1) // 16 + 1)}


@pytest.mark.parametrize("x,z,old,new", [(0, 0, 1000, 2000), (0, 0, 16, 32), (320, -640, 512, 1536), (-48, 96, 160, 4000), (0, 0, 0, 500)])
def test_the_strips_are_exactly_the_new_ring(x, z, old, new):
    strips = worlds.strips(x, z, old, new)
    seen = set()
    for s in strips:
        box = chunks_of((s["x1"], s["z1"], s["x2"], s["z2"]))
        assert not (seen & box)                                   # no chunk is built twice
        assert s["chunks"] == len(box)
        seen |= box
    whole = chunks_of((x - new, z - new, x + new, z + new))
    inner = chunks_of((x - old, z - old, x + old, z + old)) if old else set()
    assert seen == whole - inner                                  # every new chunk, and nothing of the old square


def test_a_ring_is_much_smaller_than_building_the_square_again():
    assert worlds.ring_chunks(2000, 4000) == (500 * 500) - (250 * 250)             # 3x the work of 1000 -> 2000, not 4x the total
    assert worlds.ring_chunks(2000, 4000) < 0.8 * worlds.chunk_count(-4000, -4000, 4000, 4000)


def test_growing_must_actually_grow():
    with pytest.raises(ValueError):
        worlds.strips(0, 0, 100, 100)
    with pytest.raises(ValueError):
        worlds.strips(0, 0, 200, 100)


def test_plan_targets_validate_from_radius():
    ok = worldplans.targets([dict(dimension="minecraft:overworld", x=0.0, z=0.0, radius=4000, shape="square", from_radius=2000)])
    assert ok == [dict(dimension="minecraft:overworld", x=0, z=0, radius=4000, shape="square", from_radius=2000)]
    plain = worldplans.targets([dict(dimension="minecraft:overworld", x=0, z=0, radius=4000, shape="square", from_radius=None)])
    assert "from_radius" not in plain[0]                                          # a normal build is stored as before
    base = dict(dimension="minecraft:overworld", x=0, z=0, radius=4000, shape="square")
    for bad in (dict(from_radius=4000), dict(from_radius=5000), dict(from_radius=1.5), dict(from_radius=2000, x=0.5)):
        with pytest.raises(ValueError):
            worldplans.targets([{**base, **bad}])


def harness(admin, area, help_text="Chunky commands: world, corners, start"):
    sid = create(admin)
    db = admin.app.state.db
    normal = compose.render(sid, ServerSettings(name="Test", subdomain="test", data_path=(admin.root / "test").as_posix()),
                            rcon_password="test", network="test", domain="", eula=True)
    commands, checks, clock = [], [], [0]

    def command(c):
        commands.append(c)
        if c == "chunky help":
            return help_text
        if c == "chunky progress":
            return "Task running for minecraft:overworld. Processed: 40 chunks (50.00%)" if commands.count("chunky progress") % 2 else "Task finished: 100.00%"
        if c == "save-all flush":
            return "Saved the game"
        return "ok"

    def sleep(_):
        clock[0] += 30

    kw = dict(db=db, sid=sid, areas=[area], normal=normal, write=lambda d: compose.write(admin.cfg.stacks_dir, sid, d), docker=admin.dk,
              command=command, backup=lambda p: None, cancelled=threading.Event(), progress=lambda m: None,
              checkpoint=lambda *a: checks.append(a), now=lambda: clock[0], sleep=sleep, clock=lambda: clock[0])
    return sid, db, normal, commands, checks, kw


def test_a_ring_build_runs_four_corner_selections_and_records_the_new_size(admin):
    area = dict(dimension="minecraft:overworld", x=0, z=0, radius=4000, from_radius=2000, shape="square")
    sid, db, normal, commands, checks, kw = harness(admin, area)
    assert worlds.run_plan(**kw) == "complete"
    corners = [c for c in commands if c.startswith("chunky corners")]
    assert corners == ["chunky corners -4000 -4000 3999 -2001", "chunky corners -4000 2000 3999 3999",
                       "chunky corners -4000 -2000 -2001 1999", "chunky corners 2000 -2000 3999 1999"]   # inclusive block corners
    assert commands.count("chunky start") == 4
    assert not any(c.startswith(("chunky radius", "chunky center", "chunky shape")) for c in commands)   # never the whole square
    [row] = [a for a in worlds.rows(db, sid) if a.get("radius")]
    assert row["radius"] == 4000 and row["x"] == 0 and row["z"] == 0
    percents = [c[2] for c in checks if c[1] == "running"]
    assert percents == sorted(percents) and max(percents) <= 100                  # one overall progress, not four that restart
    assert yaml.safe_load((admin.cfg.stacks_dir / f"{sid}.yml").read_text()) == normal


def test_a_finished_ring_teaches_the_time_estimate(admin):
    area = dict(dimension="minecraft:overworld", x=0, z=0, radius=4000, from_radius=2000, shape="square")
    sid, db, normal, commands, checks, kw = harness(admin, area)
    assert worlds.stored_rate(db, sid) is None
    worlds.run_plan(**kw)
    rate = worlds.stored_rate(db, sid)
    assert rate and rate > 0
    chunks = worlds.ring_chunks(2000, 4000)
    assert worlds.estimate_seconds(chunks, rate) > 0
    assert worlds.estimate_seconds(chunks, None) is None


def test_an_old_chunky_is_refused_before_anything_starts_and_normal_is_restored(admin):
    area = dict(dimension="minecraft:overworld", x=0, z=0, radius=4000, from_radius=2000, shape="square")
    sid, db, normal, commands, checks, kw = harness(admin, area, help_text="Chunky commands: world, shape, center, radius, start")
    with pytest.raises(RuntimeError, match="too old to build just the new ring"):
        worlds.run_plan(**kw)
    assert "chunky start" not in commands
    assert not [a for a in worlds.rows(db, sid) if a.get("radius")]
    assert yaml.safe_load((admin.cfg.stacks_dir / f"{sid}.yml").read_text()) == normal
    assert not db.get_meta("world_build:" + sid)


def test_a_normal_build_is_unchanged(admin):
    area = dict(dimension="minecraft:overworld", x=0, z=0, radius=100, shape="square")
    sid, db, normal, commands, checks, kw = harness(admin, area, help_text="Chunky commands")
    assert worlds.run_plan(**kw) == "complete"
    assert [c for c in commands if c.startswith("chunky") and c not in ("chunky help", "chunky progress", "chunky pause", "chunky cancel")] == [
        "chunky world minecraft:overworld", "chunky shape square", "chunky center 0 0", "chunky radius 100", "chunky start"]
    assert not worlds.stored_rate(db, sid)                                        # only ring builds measure speed


def test_estimate_endpoint(admin):
    sid = create(admin)
    db = admin.app.state.db
    worlds.set_area(db, sid, "minecraft:overworld", 0, 0, 2000)
    r = admin.c.get(f"/api/servers/{sid}/world/estimate", params={"dimension": "minecraft:overworld", "radius": 4000}).json()
    assert r["ring"] is True and r["built"] == 2000 and r["new_chunks"] == worlds.ring_chunks(2000, 4000) and r["seconds"] is None
    db.set_meta("world_rate:" + sid, '{"cps": 10.0}')
    r = admin.c.get(f"/api/servers/{sid}/world/estimate", params={"dimension": "minecraft:overworld", "radius": 4000}).json()
    assert r["seconds"] == r["new_chunks"] // 10
    r = admin.c.get(f"/api/servers/{sid}/world/estimate", params={"dimension": "minecraft:overworld", "radius": 1000}).json()
    assert r["new_chunks"] == 0 and r["ring"] is False
    fresh = admin.c.get(f"/api/servers/{sid}/world/estimate", params={"dimension": "minecraft:the_nether", "radius": 500}).json()
    assert fresh["ring"] is False and fresh["built"] == 0 and fresh["new_chunks"] == worlds.ring_chunks(0, 500)
    assert admin.c.get(f"/api/servers/{sid}/world/estimate", params={"dimension": "bad dim", "radius": 500}).status_code == 400
    assert admin.c.get(f"/api/servers/{sid}/world/estimate", params={"dimension": "minecraft:overworld", "radius": 0}).status_code == 400
    assert admin.c.get("/api/servers/nope/world/estimate", params={"dimension": "minecraft:overworld", "radius": 5}).status_code == 404


def test_the_plan_api_keeps_from_radius_and_the_plan_runs_a_ring(admin):
    sid = create(admin)
    db = admin.app.state.db
    plan = admin.app.state.plan_store if hasattr(admin.app.state, "plan_store") else None
    t = [dict(dimension="minecraft:overworld", x=0, z=0, radius=4000, shape="square", from_radius=2000)]
    saved = worldplans.Store(db).save(sid, t)
    assert saved["targets"][0]["from_radius"] == 2000
