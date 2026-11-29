"""Live maps: which way each server gets its map, the mod's env and config, the
renderer schedule, and the viewer only ever serving map data from a world."""
import gzip
import json

import yaml
from fastapi.testclient import TestClient

from conftest import wait_job
from mudhut import maps
from mudhut.models import ServerSettings
from test_access import new_player
from test_api import create


def settings(**kw):
    return ServerSettings(**{"name": "S", "subdomain": "s", "data_path": "/srv/s", **kw})


def applied(admin, sub="survival", **kw):
    sid = create(admin, sub, **kw)
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    return sid


def env_of(admin, sid):
    doc = yaml.safe_load((admin.cfg.stacks_dir / f"{sid}.yml").read_text())
    return doc["services"]["server"]["environment"]


def fake_cli(admin, monkeypatch):
    """The renderer jar 'download': checked against its pinned hash like the real one."""
    import hashlib
    jar = b"PK fake bluemap cli"
    monkeypatch.setattr(maps, "CLI_SHA256", hashlib.sha256(jar).hexdigest())
    got = []
    admin.app.state.download = lambda url: got.append(url) or jar
    # Rendering tests use an empty server. Scheduling tests override this probe.
    original = type(admin.rcon).__call__
    monkeypatch.setattr(type(admin.rcon), '__call__', lambda self, host, port, password, cmd, **kw:
        'There are 0 of a max of 10 players online: ' if cmd == 'list'
        else original(self, host, port, password, cmd, **kw))
    return got


def fake_webapp(admin):
    root = admin.cfg.data_dir / "bluemap-webapp" / maps.BLUEMAP_VERSION
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<html><title>BlueMap</title><script src='./assets/index.js'></script></html>")
    (root / "assets" / "index.js").write_text("console.log(1)")
    (root / "assets" / "page.html").write_text("<script>bad()</script>")
    return root


def fake_map(world, scripts=("https://evil.example/x.js",)):
    web = world / "bluemap" / "web"
    tile = web / "maps" / "overworld" / "tiles" / "0" / "x-1" / "0"
    tile.mkdir(parents=True)
    (tile / "z-1.prbm.gz").write_bytes(gzip.compress(b"tile"))
    (web / "maps" / "overworld" / "settings.json").write_text('{"name":"Overworld"}')
    (web / "maps" / "overworld" / "live").mkdir()
    (web / "maps" / "overworld" / "live" / "players.json").write_text('{"players":[]}')
    (web / "maps" / "overworld" / "evil.js").write_text("bad()")
    (web / "settings.json").write_text(json.dumps({"version": "5.29", "maps": ["overworld", "../x"],
                                                   "scripts": list(scripts), "styles": ["x.css"],
                                                   "mapDataRoot": "https://evil.example", "hiresSliderMax": 500}))


def test_mode_picks_the_mod_only_where_the_pinned_build_runs():
    assert maps.mode(settings(type="FABRIC", version="26.1.2")) == "mod"
    assert maps.mode(settings(type="NEOFORGE", version="26.3")) == "mod"
    assert maps.mode(settings(type="PAPER", version="26.1")) == "render"     # Paper build starts at 26.1.1
    assert maps.mode(settings(type="FABRIC", version="1.21.10")) == "render"
    assert maps.mode(settings(type="VANILLA", version="26.1.2")) == "render"
    assert maps.mode(settings(type="FABRIC", version="26.1.2", pack_source="modrinth",
                              modrinth_project="x", modrinth_version="y")) == "render"


def test_mod_env_merges_projects_and_respects_a_hand_placed_fabric_api(tmp_path):
    s = settings(type="FABRIC", version="26.1.2", data_path=str(tmp_path).replace("\\", "/"),
                 extra_env={"MODRINTH_PROJECTS": "lithium, bluemap:old"})
    assert maps.mod_env(s)["MODRINTH_PROJECTS"] == "lithium,bluemap?:SX74rxzP,fabric-api?"
    (tmp_path / "mods").mkdir()
    (tmp_path / "mods" / "fabric-api-0.130.jar").write_bytes(b"x")
    assert maps.mod_env(s)["MODRINTH_PROJECTS"] == "lithium,bluemap?:SX74rxzP"
    # ...but one the image downloaded itself stays on its list, or the image would delete it
    (tmp_path / ".modrinth-manifest.json").write_text('{"files":["mods/fabric-api-0.130.jar"]}')
    assert maps.mod_env(s)["MODRINTH_PROJECTS"].endswith(",fabric-api?")
    assert maps.mod_env(settings(type="NEOFORGE", version="26.1"))["MODRINTH_PROJECTS"] == "bluemap?:kknWg6rw"


def test_apply_adds_the_mod_and_accepts_the_download(admin):
    sid = applied(admin, type="FABRIC", version="26.1.2", loader_version="0.17.2", live_map=True)
    assert "bluemap?:SX74rxzP" in env_of(admin, sid)["MODRINTH_PROJECTS"]
    core = admin.root / "survival" / "config" / "bluemap" / "core.conf"
    assert "accept-download: true" in core.read_text()
    core.write_text("accept-download: false\nrender-thread-count: 4\n")
    admin.c.put(f"/api/servers/{sid}", json={**admin.c.get(f"/api/servers/{sid}").json()["settings"], "motd": "hi"})
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    assert core.read_text() == "accept-download: true\nrender-thread-count: 4\n"     # their other settings stay
    st = admin.c.get(f"/api/servers/{sid}/map").json()
    assert st["mode"] == "mod" and st["applied"] and not st["ready"]
    # switched off: the mod leaves the list (the image then removes the jar)
    admin.c.put(f"/api/servers/{sid}", json={**admin.c.get(f"/api/servers/{sid}").json()["settings"], "live_map": False})
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    assert "MODRINTH_PROJECTS" not in env_of(admin, sid)


def test_vanilla_map_is_rendered_then_only_when_the_world_changes(admin, monkeypatch):
    got = fake_cli(admin, monkeypatch)
    sid = applied(admin, type="VANILLA", version="1.21.10", live_map=True)
    assert "MODRINTH_PROJECTS" not in env_of(admin, sid)
    run = admin.app.state.map_pass
    run()
    assert got == [maps.CLI_URL]
    assert (admin.root / "survival" / "bluemap" / maps.CLI_NAME).read_bytes() == b"PK fake bluemap cli"
    name, cmd, binds, user = admin.dk.renders[-1]
    assert name == f"mudhut-{sid}_map" and binds == {admin.c.get(f"/api/servers/{sid}").json()["settings"]["data_path"]: "/data"}
    assert cmd[cmd.index("-v") + 1] == "1.21.10" and "-f" not in cmd and "-n" not in cmd
    conf = admin.root / "survival" / "bluemap" / "config"
    assert 'world: "/data/world"' in (conf / "maps" / "overworld.conf").read_text()
    assert "accept-download: true" in (conf / "core.conf").read_text()
    info = admin.c.get(f"/api/servers/{sid}/map").json()["last"]
    assert info["ok"] is True and info["error"] == ""
    run()
    assert len(admin.dk.renders) == 1                         # nothing changed, too soon anyway
    r = admin.c.post(f"/api/servers/{sid}/map/render", json={"full": True})
    assert r.status_code == 200 and r.json()["queued"]
    run()
    assert len(admin.dk.renders) == 2 and "-f" in admin.dk.renders[-1][1]
    assert got == [maps.CLI_URL]                              # downloaded once, kept


def test_failed_render_is_reported(admin, monkeypatch):
    fake_cli(admin, monkeypatch)
    sid = applied(admin, type="VANILLA", live_map=True)
    admin.dk.render_result = (1, "[WARNING] There is a problem with your BlueMap setup!\nFailed to load map-config")
    admin.app.state.map_pass()
    info = admin.c.get(f"/api/servers/{sid}/map").json()["last"]
    assert info["ok"] is False and "Failed to load map-config" in info["error"]


def test_render_asks_are_refused_when_they_cant_help(admin):
    sid = applied(admin, type="VANILLA")
    assert admin.c.post(f"/api/servers/{sid}/map/render", json={}).status_code == 409   # map is off
    sid2 = applied(admin, "modded", type="FABRIC", version="26.1.2", loader_version="0.17.2", live_map=True)
    r = admin.c.post(f"/api/servers/{sid2}/map/render", json={})
    assert r.status_code == 409 and "draws its own map" in r.json()["detail"]


def test_viewer_serves_only_map_data_and_cleans_settings(admin):
    fake_webapp(admin)
    sid = applied(admin, type="VANILLA", live_map=True)
    fake_map(admin.root / "survival")
    c = admin.c
    r = c.get(f"/map/{sid}/")
    assert r.status_code == 200 and "<title>Survival - map</title>" in r.text
    assert "script-src 'self'" in r.headers["content-security-policy"]
    s = c.get(f"/map/{sid}/settings.json").json()
    assert s["scripts"] == [] and s["styles"] == [] and s["maps"] == ["overworld"] and s["mapDataRoot"] == "maps"
    t = c.get(f"/map/{sid}/maps/overworld/tiles/0/x-1/0/z-1.prbm")
    assert t.status_code == 200 and t.content == b"tile" and t.headers["content-encoding"] == "gzip"
    assert t.headers["x-content-type-options"] == "nosniff"
    assert c.get(f"/map/{sid}/maps/overworld/tiles/0/x9/0/z9.prbm").status_code == 204      # not drawn yet
    assert c.get(f"/map/{sid}/maps/overworld/evil.js").status_code == 404
    assert c.get(f"/map/{sid}/maps/overworld/../../../server.properties").status_code == 404
    assert c.get(f"/map/{sid}/maps/overworld/live/sse").status_code == 204
    assert c.get(f"/map/{sid}/maps/overworld/live/players.json").json() == {"players": []}
    assert c.get(f"/map/{sid}/assets/index.js").headers["content-type"].startswith("text/javascript")
    assert c.get(f"/map/{sid}/assets/page.html").status_code == 404
    assert c.get(f"/map/{sid}/assets/../index.html").status_code == 404
    assert c.get(f"/api/play/state").json()["servers"][0]["map"] == f"/map/{sid}/"


def test_viewer_needs_sign_in_and_follows_visibility(admin):
    fake_webapp(admin)
    sid = applied(admin, type="VANILLA", live_map=True, show_to_players=False)
    fake_map(admin.root / "survival")
    anon = TestClient(admin.app)
    r = anon.get(f"/map/{sid}/", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/play"
    assert anon.get(f"/map/{sid}/settings.json").status_code == 401
    _, pc = new_player(admin)
    assert pc.get(f"/map/{sid}/").status_code == 404                     # hidden, not assigned
    assert pc.get(f"/map/{sid}/maps/overworld/tiles/0/x-1/0/z-1.prbm").status_code == 404
    other = applied(admin, "creative", type="VANILLA")                   # no map switched on
    assert pc.get(f"/map/{other}/").status_code == 404


def test_player_port_reaches_the_map(admin):
    from mudhut.main import player_only
    fake_webapp(admin)
    sid = applied(admin, type="VANILLA", live_map=True)
    fake_map(admin.root / "survival")
    pub = TestClient(player_only(admin.app))
    pub.cookies = admin.c.cookies
    assert pub.get(f"/map/{sid}/").status_code == 200
    assert pub.get(f"/api/servers/{sid}/map").status_code == 404           # admin API stays off this port


def test_live_players_come_from_the_mod_while_running(admin):
    fake_webapp(admin)
    sid = applied(admin, type="FABRIC", version="26.1.2", loader_version="0.17.2", live_map=True)
    fake_map(admin.root / "survival")
    asked = []

    def fetch(url):
        asked.append(url)
        return b'{"players":[{"name":"Steve"}]}'
    admin.app.state.live_fetch = fetch
    r = admin.c.get(f"/map/{sid}/maps/overworld/live/players.json")
    assert r.json() == {"players": [{"name": "Steve"}]} and r.headers["cache-control"] == "no-store"
    assert asked == [f"http://mudhut-{sid}:8100/maps/overworld/live/players.json"]
    admin.c.get(f"/map/{sid}/maps/overworld/live/players.json")
    assert len(asked) == 1                                                  # shared for a second
    admin.app.state.live_fetch = lambda url: b"<html>not json"
    admin.dk.state[sid] = "exited"
    assert admin.c.get(f"/map/{sid}/maps/overworld/live/markers.json").json() == {}


def test_restore_and_remove_stop_a_running_render(admin):
    sid = applied(admin, type="VANILLA", live_map=True)
    r = admin.c.post(f"/api/servers/{sid}/remove", json={})
    assert wait_job(admin.c, r.json()["id"])["state"] == "ok"
    assert f"mudhut-{sid}_map" in admin.dk.killed


def test_render_config_finds_paper_style_dimension_folders(tmp_path):
    (tmp_path / "server.properties").write_text("level-name=big world\n")
    (tmp_path / "big world_nether").mkdir()
    files = maps.render_files(settings(data_path=str(tmp_path).replace("\\", "/")))
    assert 'world: "/data/big world"' in files["maps/overworld.conf"]
    assert 'world: "/data/big world_nether"' in files["maps/nether.conf"]
    assert 'world: "/data/big world"' in files["maps/end.conf"]
    (tmp_path / "server.properties").write_text("level-name=../../etc\n")
    assert maps.level_name(str(tmp_path)) == "world"


def test_a_bad_renderer_download_never_runs(admin, monkeypatch):
    fake_cli(admin, monkeypatch)
    sid = applied(admin, type="VANILLA", live_map=True)
    admin.app.state.download = lambda url: b"not the real jar"
    admin.app.state.map_pass()
    assert admin.dk.renders == []
    assert "checksum" in admin.c.get(f"/api/servers/{sid}/map").json()["last"]["error"]


def test_webapp_download_is_checked_and_unpacked_safely(tmp_path):
    import io
    import zipfile
    import pytest
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("index.html", "<html></html>")
    with pytest.raises(RuntimeError, match="checksum"):
        maps.webapp_dir(tmp_path, fetch=lambda url: buf.getvalue())
    assert not (tmp_path / "bluemap-webapp" / maps.BLUEMAP_VERSION).exists()
