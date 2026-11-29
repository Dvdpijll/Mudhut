"""0.47: web chat, places (+ map pins), screenshots, 'will it fit?' and the mod finder."""
import gzip
import json
import os
import struct
import time
from pathlib import Path

from mudhut import capacity, chat, findmod, places
from test_api import create
from test_community import player

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\0" * 64


# ---- chat -------------------------------------------------------------------------------------------------
LOG = (
    "2026-11-01T09:00:00.1Z [09:00:00] [Server thread/INFO]: Steve joined the game\n"
    "2026-11-01T09:00:01.123456789Z \x1b[m>....\r\x1b[K\x1b[32m[09:00:01] [Server thread/INFO] [minecraft/MinecraftServer]: <Steve> hello there\n"
    "2026-11-01T09:00:02Z [09:00:02] [Server thread/INFO]: [Not Secure] <[Admin] Alex> §ahi §rSteve\n"
    "2026-11-01T09:00:03Z [09:00:03] [Server thread/INFO]: * Steve waves\n"
    "2026-11-01T09:00:04Z [09:00:04] [Server thread/INFO]: [Server] Veinminer Loaded!\n"
    "2026-11-01T09:00:05Z [09:00:05] [Server thread/INFO]: <Steve> Bob joined the game\n"
    "2026-11-01T09:00:06Z [09:00:06] [Server thread/INFO]: Steve left the game\n"
)


def test_chat_parse_all_loaders_and_cursor():
    got, cur = chat.parse(LOG)
    assert [(m["kind"], m["name"], m["body"]) for m in got] == [
        ("join", "Steve", ""), ("game", "Steve", "hello there"), ("game", "Alex", "hi Steve"),
        ("emote", "Steve", "waves"), ("game", "Steve", "Bob joined the game"), ("leave", "Steve", "")]
    again, cur2 = chat.parse(LOG, cur)
    assert again == [] and cur2 == cur
    # Docker fractions differ in length but still sort in time order
    assert chat.stamp_key("2026-11-01T09:00:01", "5") > chat.stamp_key("2026-11-01T09:00:01", "123456789")


def test_tellraw_is_plain_json_and_clean_strips_codes():
    cmd = chat.tellraw("Steve", 'say "hi" \\ there')
    assert cmd.startswith("tellraw @a ")
    comp = json.loads(cmd[len("tellraw @a "):])
    assert comp["extra"][2]["text"] == ': say "hi" \\ there'
    assert chat.clean("§4red\x07  text\n") == "red text"


def test_chat_members_only_send_and_moderate(admin):
    sid = create(admin)
    admin.dk.state[sid] = "running"
    admin.dk.chat_text[sid] = LOG
    _, josh = player(admin, sid)
    _, outsider = player(admin, None, name="Out", mc="OutMC", username="out")
    assert outsider.get(f"/api/play/{sid}/chat").status_code == 404
    r = josh.get(f"/api/play/{sid}/chat").json()
    assert [m["body"] for m in r["messages"] if m["kind"] == "game"] == ["hello there", "hi Steve", "Bob joined the game"]
    assert r["can_send"] and not r["moderator"]
    # a second look doesn't read the same lines twice
    admin.app.state.db.x("DELETE FROM meta WHERE key='x'")
    assert len(josh.get(f"/api/play/{sid}/chat").json()["messages"]) == 6
    assert josh.post(f"/api/play/{sid}/chat", json={"body": "  from the web  "}).status_code == 200
    assert admin.rcon.sent[-1].startswith("tellraw @a ") and "from the web" in admin.rcon.sent[-1]
    last = josh.get(f"/api/play/{sid}/chat").json()["messages"][-1]
    assert (last["kind"], last["name"], last["body"], last["you"]) == ("web", "JoshMC", "from the web", True)
    after = josh.get(f"/api/play/{sid}/chat", params={"after": last["id"]}).json()["messages"]
    assert after == []
    assert josh.delete(f"/api/play/{sid}/chat/{last['id']}").status_code == 403
    assert admin.c.delete(f"/api/play/{sid}/chat/{last['id']}").status_code == 200
    assert all(m["id"] != last["id"] for m in josh.get(f"/api/play/{sid}/chat").json()["messages"])
    # rate limit, asleep, switched off
    for _ in range(4):
        josh.post(f"/api/play/{sid}/chat", json={"body": "spam"})
    assert josh.post(f"/api/play/{sid}/chat", json={"body": "spam"}).status_code == 429
    admin.dk.state[sid] = "exited"
    assert admin.c.post(f"/api/play/{sid}/chat", json={"body": "hi"}).status_code == 409
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert admin.c.put(f"/api/servers/{sid}", json={**s, "web_chat": False}).status_code == 200
    assert josh.get(f"/api/play/{sid}/chat").status_code == 403
    st = josh.get("/api/play/state").json()["servers"][0]
    assert st["chat"] is False and st["places"] is True and st["shots"] is True
    assert "web_chat" not in admin.c.get(f"/api/servers/{sid}").json().get("pending", [])


# ---- places -----------------------------------------------------------------------------------------------
def _nbt_player(pos, dim) -> bytes:
    def s(t):
        b = t.encode()
        return struct.pack(">H", len(b)) + b
    body = b"\x09" + s("Pos") + b"\x06" + struct.pack(">i", 3) + b"".join(struct.pack(">d", v) for v in pos)
    body += (b"\x08" + s("Dimension") + s(dim)) if isinstance(dim, str) else (b"\x03" + s("Dimension") + struct.pack(">i", dim))
    body += b"\x0b" + s("UUID") + struct.pack(">i", 4) + b"\0" * 16
    return gzip.compress(b"\x0a" + s("") + body + b"\x00")


def test_nbt_positions_old_and_new(tmp_path):
    for layout, dim, want in ((("playerdata",), -1, "minecraft:the_nether"), (("players", "data"), "minecraft:the_end", "minecraft:the_end")):
        world = tmp_path / str(len(layout)) / "world"
        folder = world.joinpath(*layout)
        folder.mkdir(parents=True)
        (folder / "0123abcd-0000-0000-0000-000000000001.dat").write_bytes(_nbt_player((10.7, 64.0, -3.2), dim))
        f = places.save_file(str(world.parent), "0123abcd000000000000000000000001")
        got = places.position_from_file(f)
        assert (round(got["x"], 1), got["y"], got["dim"]) == (10.7, 64.0, want)
    assert places.check_coords(10.7, 64, -3.2) == (10, 64, -4)


def test_places_here_by_command_and_by_save_file(admin, monkeypatch):
    from conftest import FakeRcon
    sid = create(admin)
    admin.dk.state[sid] = "running"
    _, josh = player(admin, sid)
    replies = {"list": "There are 1 of a max of 10 players online: JoshMC",
               "data get entity JoshMC Pos": "JoshMC has the following entity data: [100.5d, 70.0d, -40.2d]",
               "data get entity JoshMC Dimension": 'JoshMC has the following entity data: "minecraft:the_nether"'}
    data = Path(admin.c.get(f"/api/servers/{sid}").json()["settings"]["data_path"])
    f = data / "world" / "playerdata" / "0123abcd-0000-0000-0000-000000000009.dat"

    def answer(self, host, port, pw, cmd, timeout=5):
        self.sent.append(cmd)
        if cmd == "save-all" and f.parent.is_dir():
            f.write_bytes(_nbt_player((-5.5, 12.0, 7.9), 0))
        return replies.get(cmd, "")
    monkeypatch.setattr(FakeRcon, "__call__", answer)
    p = josh.post(f"/api/play/{sid}/places", json={"name": "Hub", "here": True}).json()
    assert (p["x"], p["y"], p["z"], p["dim"]) == (100, 70, -41, "minecraft:the_nether")
    assert p["other"] == {"label": "Overworld", "x": 800, "z": -328}
    # an old server: no data command, so Mudhut saves the world and reads the player's own file
    replies.pop("data get entity JoshMC Pos")
    f.parent.mkdir(parents=True)
    (data / "usercache.json").write_text(json.dumps([{"name": "JoshMC", "uuid": "0123abcd-0000-0000-0000-000000000009"}]))
    f.write_bytes(_nbt_player((1.0, 5.0, 2.0), 0))
    os.utime(f, (time.time() - 100, time.time() - 100))
    p = josh.post(f"/api/play/{sid}/places", json={"name": "Old base", "here": True, "shared": False}).json()
    assert (p["x"], p["y"], p["z"], p["dim"]) == (-6, 12, 7, "minecraft:overworld")
    # not on the server
    replies["list"] = "There are 0 of a max of 10 players online:"
    assert josh.post(f"/api/play/{sid}/places", json={"name": "x", "here": True}).status_code == 409


def test_places_typed_private_shared_and_map_pins(admin):
    sid = create(admin)
    pid, josh = player(admin, sid)
    _, sam = player(admin, sid, name="Sam", mc="SamMC", username="sam")
    assert josh.post(f"/api/play/{sid}/places", json={"name": "Base <b>", "dim": "overworld", "x": 1, "y": 64, "z": 2}).status_code == 200
    assert josh.post(f"/api/play/{sid}/places", json={"name": "Secret", "dim": "nether", "x": 1, "y": 64, "z": 2, "shared": False}).status_code == 200
    assert josh.post(f"/api/play/{sid}/places", json={"name": "Far", "x": 99_000_000, "y": 1, "z": 1}).status_code == 422
    assert josh.post(f"/api/play/{sid}/places", json={"name": "No coords"}).status_code == 422
    assert [p["name"] for p in sam.get(f"/api/play/{sid}/places").json()] == ["Base <b>"]
    mine = josh.get(f"/api/play/{sid}/places").json()
    assert {p["name"] for p in mine} == {"Base <b>", "Secret"}
    assert sam.delete(f"/api/play/{sid}/places/{mine[0]['id']}").status_code == 404
    # map pins: only shared, only that dimension, escaped
    body = places.merge_markers(b'{"other":{"markers":{}}}', [dict(r) for r in admin.app.state.db.q("SELECT * FROM places WHERE shared=1")],
                                "minecraft:overworld")
    doc = json.loads(body)
    assert "other" in doc and len(doc["mudhut-places"]["markers"]) == 1
    marker = next(iter(doc["mudhut-places"]["markers"].values()))
    assert "&lt;b&gt;" in marker["detail"] and marker["position"]["x"] == 1.5
    assert places.map_dimension("nether") == "minecraft:the_nether"
    assert places.map_dimension("world_the_end") == "minecraft:the_end"
    assert places.map_dimension("custom", 'dimension: "minecraft:the_nether"') == "minecraft:the_nether"


# ---- screenshots ------------------------------------------------------------------------------------------
def test_screenshots_upload_view_delete(admin):
    sid = create(admin)
    _, josh = player(admin, sid)
    _, sam = player(admin, sid, name="Sam", mc="SamMC", username="sam")
    _, outsider = player(admin, None, name="Out", mc="OutMC", username="out")
    assert josh.post(f"/api/play/{sid}/shots", content=b"not a picture").status_code == 400
    r = josh.post(f"/api/play/{sid}/shots", params={"caption": "Our  castle\x07"}, content=JPG)
    assert r.status_code == 200, r.text
    shot = r.json()
    assert shot["caption"] == "Our castle" and "/full?v=" in shot["thumb"]
    assert josh.put(f"/api/play/{sid}/shots/{shot['id']}/thumb", content=PNG).status_code == 400   # type must match
    assert josh.put(f"/api/play/{sid}/shots/{shot['id']}/thumb", content=JPG).status_code == 200
    assert sam.put(f"/api/play/{sid}/shots/{shot['id']}/thumb", content=JPG).status_code == 404
    lst = sam.get(f"/api/play/{sid}/shots").json()["shots"]
    assert "/thumb?v=" in lst[0]["thumb"] and not lst[0]["can_delete"]
    got = sam.get(lst[0]["full"])
    assert got.status_code == 200 and got.content == JPG and "sandbox" in got.headers["content-security-policy"]
    assert outsider.get(lst[0]["full"]).status_code == 404
    assert sam.delete(f"/api/play/{sid}/shots/{shot['id']}").status_code == 404
    assert josh.delete(f"/api/play/{sid}/shots/{shot['id']}").status_code == 200
    assert not list((admin.cfg.data_dir / "screenshots" / sid).glob("*"))


# ---- will it fit ------------------------------------------------------------------------------------------
def test_capacity_counts_sleepers_at_their_peak():
    servers = [{"id": "a", "name": "A", "cap_mb": 5120, "peak_mb": 3000, "running": False, "used_mb": 0},
               {"id": "b", "name": "B", "cap_mb": 4096, "peak_mb": 0, "running": True, "used_mb": 2500}]
    p = capacity.plan(32768, 12000, servers, memory_gb=4)
    assert p["change_mb"] == 5120 and p["asleep_mb"] == 3000
    assert p["now_left_mb"] == 12000 - 5120 - 1024 and p["all_left_mb"] == p["now_left_mb"] - 3000 and p["verdict"] == "ok"
    assert capacity.plan(32768, 8000, servers, memory_gb=4)["verdict"] == "tight"
    assert capacity.plan(32768, 5000, servers, memory_gb=4)["verdict"] == "no"
    grow = capacity.plan(32768, 12000, servers, memory_gb=6, server_id="b")        # a running server grows from what it uses
    assert grow["change_mb"] == capacity.need_mb(6) - 2500
    room = capacity.plan(32768, 12000, servers)
    assert capacity.need_mb(room["room_gb"]) <= room["all_left_mb"] < capacity.need_mb(room["room_gb"] + 0.5)
    assert capacity.plan(None, None, servers) == {"known": False}


def test_capacity_endpoint(admin, monkeypatch, tmp_path):
    import mudhut.main as m
    f = tmp_path / "meminfo"
    f.write_text("MemTotal:       33554432 kB\nMemFree: 1 kB\nMemAvailable:   16777216 kB\n")
    monkeypatch.setattr(m, "MEMINFO", f)
    create(admin)
    r = admin.c.get("/api/capacity", params={"memory_gb": 4}).json()
    assert r["known"] and r["total_mb"] == 32768 and r["available_mb"] == 16384 and r["verdict"] == "ok"
    assert admin.c.get("/api/capacity", params={"memory_gb": 9999}).status_code == 422


# ---- the mod finder ---------------------------------------------------------------------------------------
def test_findmod_plan_finds_a_library_culprit_with_its_dependents():
    g = {"lib.jar": {"provides": {"lib"}, "needs": set()}, "a.jar": {"provides": {"a"}, "needs": {"lib"}},
         "c.jar": {"provides": {"c"}, "needs": set()}, "d.jar": {"provides": {"d"}, "needs": set()},
         "e.jar": {"provides": {"e"}, "needs": {"lib"}}}
    for bad in g:
        st = findmod.start(g)
        while (off := findmod.next_off(st, g)) is not None:
            findmod.record(st, off, "starts" if bad in off else "fails")
        res = findmod.finish(st, g)
        assert res["kind"] == "found" and res["culprit"] == bad, (bad, res)
    lib = findmod.start(g)
    while (off := findmod.next_off(lib, g)) is not None:
        findmod.record(lib, off, "starts" if "lib.jar" in off else "fails")
    assert findmod.finish(lib, g)["with"] == ["a.jar", "e.jar"]


def test_findmod_early_answers():
    g = {"a.jar": {"provides": {"a"}, "needs": set()}, "b.jar": {"provides": {"b"}, "needs": set()}}
    st = findmod.start(g)
    findmod.record(st, findmod.next_off(st, g), "starts")
    assert findmod.next_off(st, g) is None and findmod.finish(st, g)["kind"] == "starts"
    st = findmod.start(g)
    findmod.record(st, findmod.next_off(st, g), "fails")
    findmod.record(st, findmod.next_off(st, g), "fails")
    assert findmod.finish(st, g)["kind"] == "not-mods"


def test_findmod_job_boots_copies_until_it_finds_the_mod(admin, monkeypatch):
    import zipfile
    import mudhut.main as m
    from conftest import wait_job
    monkeypatch.setattr(m, "TESTBOOT_POLL", 0)
    monkeypatch.setattr(m, "FINDMOD_STAY", 0)
    sid = create(admin, type="FABRIC", version="1.21.1")
    data = Path(admin.c.get(f"/api/servers/{sid}").json()["settings"]["data_path"])
    (data / "mods").mkdir(parents=True, exist_ok=True)
    (data / "world").mkdir(exist_ok=True)
    (data / "world" / "level.dat").write_bytes(b"x")
    for mid, deps in (("lib", {}), ("good", {"lib": "*"}), ("bad", {}), ("other", {})):
        with zipfile.ZipFile(data / "mods" / f"{mid}.jar", "w") as z:
            z.writestr("fabric.mod.json", json.dumps({"id": mid, "version": "1.0", "depends": deps}))
    assert admin.c.get(f"/api/servers/{sid}/findmod").json()["supported"] is True
    stage = admin.cfg.backups_dir / ".testboot" / f"{sid}_findmod"
    seen = []
    real_state = admin.dk.state_of

    def state_of(name):
        if not name.endswith("_findmod"):
            return real_state(name)
        jars = sorted(p.name for p in (stage / "mods").glob("*.jar"))
        assert not (stage / "world").exists()           # the real world is never copied
        if not seen or seen[-1] != jars:
            seen.append(jars)
        return "exited" if "bad.jar" in jars else "running"
    admin.dk.state_of = state_of
    job = admin.c.post(f"/api/servers/{sid}/findmod").json()
    j = wait_job(admin.c, job["id"], timeout=60)
    assert j["state"] == "ok", j
    last = admin.c.get(f"/api/servers/{sid}/findmod").json()["last"]
    assert last["state"] == "done" and last["result"]["culprit"] == "bad.jar", last
    assert seen[0] == ["bad.jar", "good.jar", "lib.jar", "other.jar"] and seen[1] == []
    assert not stage.exists() and not (admin.cfg.stacks_dir / f"{sid}_findmod.yml").exists()


def test_findmod_refuses_downloaded_packs(admin):
    sid = create(admin)
    r = admin.c.get(f"/api/servers/{sid}/findmod").json()
    assert r["supported"] is False and "no mods" in r["why"]
    assert admin.c.post(f"/api/servers/{sid}/findmod").status_code == 409
