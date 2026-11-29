"""Task C (2026-11-18): a "Server only" tick for mods. Chunky sat in Foundry's player pack and silently broke
Distant Horizons for every client until it was set server-only by hand (2026-11-09)."""
import io
import json
import zipfile

from conftest import wait_job
from mudhut import packcheck
from test_custom_pack import MC, env_of, pack_server, ver, mr  # noqa: F401  (mr is a fixture)
from test_packcheck import mod


def with_chunky(mr, client="optional", server="required"):
    mr.projects["DDDDDD"] = {"id": "DDDDDD", "slug": "chunky", "title": "Chunky", "project_type": "mod",
                             "client_side": client, "server_side": server}
    mr.versions["DDDDDD"] = [ver("DDDDDD", 1)]


def pack_of(admin, sid):
    return admin.c.get(f"/api/servers/{sid}/pack").json()


def side_of(admin, sid, pid):
    return next(m for m in pack_of(admin, sid)["mods"] if m["project_id"] == pid)


def test_a_new_server_tool_defaults_to_server_only(admin, mr):
    with_chunky(mr)                                   # Modrinth says client "optional": it would have gone to players
    sid = pack_server(admin)
    assert admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "chunky"}).status_code == 200
    m = side_of(admin, sid, "DDDDDD")
    assert m["client"] == "unsupported" and m["server"] == "required"


def test_other_mods_keep_modrinths_sides(admin, mr):
    sid = pack_server(admin)
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"})
    assert side_of(admin, sid, "BBBBBB")["client"] == "optional"


def test_server_only_can_be_ticked_and_unticked_and_never_with_players_only(admin, mr):
    sid = pack_server(admin)
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"})
    url = f"/api/servers/{sid}/pack/mods/BBBBBB/side"
    assert admin.c.post(url, json={"server_only": True}).status_code == 200
    assert side_of(admin, sid, "BBBBBB")["client"] == "unsupported"
    r = admin.c.post(url, json={"client_only": True})
    assert r.status_code == 409 and "server-only" in r.json()["detail"]
    assert admin.c.post(url, json={"server_only": False}).status_code == 200
    assert side_of(admin, sid, "BBBBBB")["client"] == "required"
    assert admin.c.post(url, json={"client_only": True}).status_code == 200
    r = admin.c.post(url, json={"server_only": True})
    assert r.status_code == 409 and "players-only" in r.json()["detail"]
    assert side_of(admin, sid, "BBBBBB")["server"] == "unsupported"          # the failed attempt changed nothing
    assert admin.c.post(url, json={"client_only": False}).status_code == 200
    assert side_of(admin, sid, "BBBBBB")["server"] == "required"


def test_both_flags_or_neither_is_refused(admin, mr):
    sid = pack_server(admin)
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"})
    url = f"/api/servers/{sid}/pack/mods/BBBBBB/side"
    assert admin.c.post(url, json={"client_only": True, "server_only": True}).status_code == 422
    assert admin.c.post(url, json={}).status_code == 422
    assert admin.c.post(f"/api/servers/{sid}/pack/mods/ZZZZZZ/side", json={"server_only": True}).status_code == 404


def test_server_only_stays_on_the_server_and_out_of_the_player_pack(admin, mr):
    admin.c.put("/api/meta", json={"domain": "mc.example.com", "public_url": "https://play.example.com"})
    with_chunky(mr)
    sid = pack_server(admin)
    for p in ("fabric-api", "lithium", "chunky"):
        admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": p})
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    assert "DDDDDD" in env_of(admin, sid)["MODRINTH_PROJECTS"]                # the server has it
    snap = admin.c.get(f"/api/servers/{sid}").json()["settings"]["pack_snapshot"]
    index = json.loads(zipfile.ZipFile(io.BytesIO(admin.c.get(f"/api/play/packs/{snap}/Our-Pack.mrpack").content)).read("modrinth.index.json"))
    paths = [f["path"] for f in index["files"]]
    assert any("bbbbbb" in p.lower() for p in paths) and not any("dddddd" in p.lower() for p in paths)   # players don't


def test_the_check_warns_when_a_server_tool_is_in_the_player_pack():
    chunky = mod("chunky", "optional", "required", title="Chunky")
    found = packcheck.check([chunky, mod("create")], "FORGE")
    c = next(x for x in found if x["id"] == "server-only")
    assert c["level"] == "info" and c["fix"] == {"kind": "server-only", "mods": [{"project_id": chunky.project_id, "title": "Chunky"}]}
    assert "Distant Horizons" not in c["detail"]


def test_the_check_is_loud_when_it_can_break_distant_horizons():
    found = packcheck.check([mod("chunky", "optional", "required", title="Chunky"),
                             mod("distanthorizons", "required", "optional", title="Distant Horizons")], "FORGE")
    c = next(x for x in found if x["id"] == "server-only")
    assert c["level"] == "warn" and "Distant Horizons" in c["detail"] and "stop it working" in c["detail"]


def test_the_check_is_quiet_once_it_is_server_only_or_players_only_or_absent():
    assert "server-only" not in [x["id"] for x in packcheck.check([mod("chunky", "unsupported", "required")], "FORGE")]
    assert "server-only" not in [x["id"] for x in packcheck.check([mod("create"), mod("lithium")], "FORGE")]


def test_packwiz_and_mrpack_leave_server_only_mods_out_and_the_version_id_ignores_them():
    from mudhut import custom_pack
    from mudhut.models import ServerSettings
    chunky = mod("chunky", "unsupported", "required", title="Chunky")
    lith = mod("lithium", "required", "required")
    base = dict(name="F", subdomain="f", data_path="/x", version="1.20.1", type="FORGE", loader_version="47.4.0", pack_source="custom")
    with_it = ServerSettings(**base, custom_mods=[lith, chunky])
    without = ServerSettings(**base, custom_mods=[lith])
    index = lambda s: json.loads(zipfile.ZipFile(io.BytesIO(custom_pack.mrpack(s))).read("modrinth.index.json"))
    assert [f["path"] for f in index(with_it)["files"]] == ["mods/lithium.jar"]
    assert index(with_it)["versionId"] == index(without)["versionId"]       # players' pack is unchanged: no new link needed
    assert [n for n in custom_pack.packwiz(with_it) if n.endswith(".pw.toml")] == ["mods/lithium.pw.toml"]


def test_ticking_server_only_on_a_running_server_needs_a_rebuild_not_an_apply(admin, mr):
    admin.c.put("/api/meta", json={"domain": "mc.example.com", "public_url": "https://play.example.com"})
    sid = pack_server(admin)
    for p in ("fabric-api", "lithium"):
        admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": p})
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    before = admin.c.get(f"/api/servers/{sid}").json()["settings"]["pack_snapshot"]
    assert admin.c.post(f"/api/servers/{sid}/pack/mods/BBBBBB/side", json={"server_only": True}).status_code == 200
    r = admin.c.post(f"/api/servers/{sid}/pack/rebuild")
    assert r.status_code == 200, r.text                                  # the server's mod list did not change: no Apply needed
    d = admin.c.get(f"/api/servers/{sid}").json()
    assert d["pending"] == [] and d["settings"]["pack_snapshot"] != before
    index = json.loads(zipfile.ZipFile(io.BytesIO(admin.c.get(f"/api/play/packs/{d['settings']['pack_snapshot']}/Our-Pack.mrpack").content)).read("modrinth.index.json"))
    assert not any("bbbbbb" in f["path"].lower() for f in index["files"])
