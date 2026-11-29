"""Build-your-own packs: adding mods with their dependencies, removing, client-only
mods, version changes, Apply, and the files players get."""
import hashlib
import io
import json
import tomllib
import zipfile

import pytest
import yaml

from conftest import wait_job
from mudhut import mods
from test_api import create

MC = "26.1.2"


def ver(pid, n, mc=MC, loaders=("fabric",), deps=(), channel="release"):
    name = f"{pid.lower()}-{n}.jar"
    return {"id": f"{pid[:4]}V{n:03d}x", "version_number": f"{n}.0", "version_type": channel, "game_versions": [mc],
            "loaders": list(loaders), "files": [{"primary": True, "filename": name, "size": 1000 + n,
                                                 "url": f"https://cdn.modrinth.com/data/{pid}/{name}",
                                                 "hashes": {"sha1": hashlib.sha1(name.encode()).hexdigest(),
                                                            "sha512": hashlib.sha512(name.encode()).hexdigest()}}],
            "dependencies": [{"project_id": d, "dependency_type": "required"} for d in deps]}


class FakeModrinth:
    def __init__(self):
        self.projects = {
            "AAAAAA": {"id": "AAAAAA", "slug": "fabric-api", "title": "Fabric API", "project_type": "mod",
                       "client_side": "optional", "server_side": "optional"},
            "BBBBBB": {"id": "BBBBBB", "slug": "lithium", "title": "Lithium", "project_type": "mod",
                       "client_side": "optional", "server_side": "optional"},
            "CCCCCC": {"id": "CCCCCC", "slug": "minimap", "title": "Minimap", "project_type": "mod",
                       "client_side": "required", "server_side": "unsupported"},
            "PPPPPP": {"id": "PPPPPP", "slug": "somepack", "title": "Some Pack", "project_type": "modpack"},
        }
        self.versions = {"AAAAAA": [ver("AAAAAA", 2), ver("AAAAAA", 1)], "BBBBBB": [ver("BBBBBB", 1, channel="beta")],
                         "CCCCCC": [ver("CCCCCC", 1, deps=["AAAAAA"])]}

    def __call__(self, path, params=None):
        if path == "/search":
            return {"hits": [{"project_id": p["id"], "slug": p["slug"], "title": p["title"], "client_side": p.get("client_side"),
                              "server_side": p.get("server_side")} for p in self.projects.values() if p["project_type"] == "mod"]}
        parts = path.strip("/").split("/")
        p = next((x for x in self.projects.values() if parts[1] in (x["id"], x["slug"])), None)
        if p is None:
            raise mods.ModError("not found on Modrinth")
        if len(parts) == 2:
            return p
        mc = json.loads(params["game_versions"])[0]
        loaders = set(json.loads(params["loaders"]))
        return [v for v in self.versions.get(p["id"], []) if mc in v["game_versions"] and loaders & set(v["loaders"])]


@pytest.fixture
def mr(monkeypatch):
    fake = FakeModrinth()
    monkeypatch.setattr(mods, "_get", fake)
    return fake


def pack_server(admin, **kw):
    sid = create(admin, type="FABRIC", version=MC, loader_version="0.17.2", **kw)
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert admin.c.put(f"/api/servers/{sid}", json={**s, "pack_source": "custom", "pack_label": "Our Pack"}).status_code == 200
    return sid


def env_of(admin, sid):
    return yaml.safe_load((admin.cfg.stacks_dir / f"{sid}.yml").read_text())["services"]["server"]["environment"]


def test_a_pack_needs_a_loader_and_a_real_version(admin, mr):
    sid = create(admin, type="VANILLA")
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    r = admin.c.put(f"/api/servers/{sid}", json={**s, "pack_source": "custom"})
    assert r.status_code == 422 and "mod loader" in r.text
    sid2 = create(admin, "modded", type="FABRIC", version="LATEST")
    s = admin.c.get(f"/api/servers/{sid2}").json()["settings"]
    admin.c.put(f"/api/servers/{sid2}", json={**s, "pack_source": "custom"})
    r = admin.c.post(f"/api/servers/{sid2}/pack/mods", json={"project": "lithium"})
    assert r.status_code == 409 and "Minecraft version" in r.json()["detail"]


def test_add_with_dependencies_then_remove(admin, mr):
    sid = pack_server(admin)
    r = admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "minimap"})
    assert r.status_code == 200, r.text
    assert r.json()["added"] == ["Minimap", "Fabric API"]
    by = {m["slug"]: m for m in r.json()["mods"]}
    assert by["fabric-api"]["auto"] and by["fabric-api"]["required_by"] == ["CCCCCC"]
    assert by["fabric-api"]["version_number"] == "2.0"                    # newest release
    assert by["minimap"]["server"] == "unsupported"
    assert admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "minimap"}).status_code == 409
    assert admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "somepack"}).status_code == 400
    r = admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"})
    assert r.json()["added"] == ["Lithium"]                                 # beta used when there's no release
    r = admin.c.delete(f"/api/servers/{sid}/pack/mods/AAAAAA")
    assert r.status_code == 409 and "needed by Minimap" in r.json()["detail"]
    r = admin.c.delete(f"/api/servers/{sid}/pack/mods/CCCCCC")
    assert r.json()["removed"] == ["Minimap", "Fabric API"] or set(r.json()["removed"]) == {"Minimap", "Fabric API"}
    assert [m["slug"] for m in r.json()["mods"]] == ["lithium"]
    hist = [h["action"] for h in admin.c.get(f"/api/servers/{sid}/history").json()]
    assert "mods added" in hist and "mods removed" in hist


def test_apply_installs_server_mods_and_builds_player_files(admin, mr):
    admin.c.put("/api/meta", json={"domain": "mc.example.com", "public_url": "https://play.example.com"})
    sid = pack_server(admin, live_map=True)
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "minimap"})
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"})
    assert admin.c.get(f"/api/servers/{sid}").json()["pending"]
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    assert j["state"] == "ok", j
    env = env_of(admin, sid)
    projects = env["MODRINTH_PROJECTS"].split(",")
    # server gets Fabric API + Lithium pinned, never the players-only minimap; BlueMap rides along
    assert "AAAAAA:AAAAV002x" in projects and "BBBBBB:BBBBV001x" in projects
    assert not any(p.startswith("CCCCCC") for p in projects)
    assert projects[-1] == "bluemap?:SX74rxzP" and "fabric-api?" not in projects   # pack already has Fabric API
    assert env["TYPE"] == "FABRIC" and env["FABRIC_LOADER_VERSION"] == "0.17.2"
    s = admin.c.get(f"/api/servers/{sid}").json()
    assert s["pending"] == []
    snap = s["settings"]["pack_snapshot"]
    card = admin.c.get("/api/play/state").json()["servers"][0]
    assert card["join"]["kind"] == "modrinth"
    assert card["join"]["download"] == f"https://play.example.com/api/play/packs/{snap}/Our-Pack.mrpack"
    # the .mrpack is public (Prism fetches it without signing in), and has every file
    raw = admin.c.get(f"/api/play/packs/{snap}/Our-Pack.mrpack").content
    index = json.loads(zipfile.ZipFile(io.BytesIO(raw)).read("modrinth.index.json"))
    assert index["dependencies"] == {"minecraft": MC, "fabric-loader": "0.17.2"}
    files = {f["path"]: f for f in index["files"]}
    assert files["mods/cccccc-1.jar"]["env"] == {"client": "required", "server": "unsupported"}
    assert len(files) == 3 and all(f["downloads"][0].startswith("https://cdn.modrinth.com/") for f in files.values())
    # and the packwiz copy hangs together: pack.toml -> index.toml -> each .pw.toml, by hash
    pack = tomllib.loads(admin.c.get(f"/api/play/packs/{snap}/pack.toml").text)
    assert pack["versions"] == {"minecraft": MC, "fabric": "0.17.2"}
    index_text = admin.c.get(f"/api/play/packs/{snap}/index.toml").content
    assert hashlib.sha256(index_text).hexdigest() == pack["index"]["hash"]
    for f in tomllib.loads(index_text.decode())["files"]:
        assert hashlib.sha256(admin.c.get(f"/api/play/packs/{snap}/{f['file']}").content).hexdigest() == f["hash"]
    pw = tomllib.loads(admin.c.get(f"/api/play/packs/{snap}/mods/minimap.pw.toml").text)
    assert pw["side"] == "client" and pw["update"]["modrinth"]["mod-id"] == "CCCCCC"
    # same pack = same snapshot; a change = a new one
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    assert admin.c.get(f"/api/servers/{sid}").json()["settings"]["pack_snapshot"] == snap
    admin.c.post(f"/api/servers/{sid}/pack/mods/BBBBBB/side", json={"client_only": True})
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    assert admin.c.get(f"/api/servers/{sid}").json()["settings"]["pack_snapshot"] != snap
    assert not any(p.startswith("BBBBBB") for p in env_of(admin, sid)["MODRINTH_PROJECTS"].split(","))


def test_changing_minecraft_version_blocks_apply_until_updated(admin, mr):
    sid = pack_server(admin)
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"})
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    admin.c.put(f"/api/servers/{sid}", json={**s, "version": "26.2", "loader_version": "0.17.2"})
    p = admin.c.get(f"/api/servers/{sid}/pack").json()
    assert p["problems"][0]["title"] == "Lithium"
    r = admin.c.post(f"/api/servers/{sid}/apply")
    assert r.status_code == 409 and "Lithium" in r.json()["detail"]
    r = admin.c.post(f"/api/servers/{sid}/pack/update").json()
    assert r["report"][0]["error"] and r["problems"]                        # nothing for 26.2 yet
    mr.versions["BBBBBB"].insert(0, ver("BBBBBB", 2, mc="26.2"))
    r = admin.c.post(f"/api/servers/{sid}/pack/update").json()
    assert r["report"] == [{"title": "Lithium", "from": "1.0", "to": "2.0", "error": None}] and r["problems"] == []
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"


def test_empty_pack_cannot_apply(admin, mr):
    sid = pack_server(admin)
    r = admin.c.post(f"/api/servers/{sid}/apply")
    assert r.status_code == 400 and "no mods" in r.json()["detail"]


def test_search_marks_what_is_already_in(admin, mr):
    sid = pack_server(admin)
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"})
    hits = {h["slug"]: h for h in admin.c.get(f"/api/servers/{sid}/pack/search?q=x").json()}
    assert hits["lithium"]["added"] is True and hits["minimap"]["added"] is False


def test_a_mod_needing_a_newer_loader_gets_the_fix_offered():
    from mudhut import health
    from mudhut.models import ServerSettings
    s = ServerSettings(name="P", subdomain="p", data_path="/x", type="FABRIC", version=MC, loader_version="0.17.2")
    line = ("- Mod 'Placeholder API' (placeholder-api) 3.0.0+26.1 requires version 0.18.4 or later of mod "
            "'Fabric Loader' (fabricloader), but only the wrong version is present: 0.17.2!")
    [r] = health.recommend(s, [{"kind": "deps", "severity": "bad", "detail": {"lines": [line]}}], mem_pct=None, mods=[])
    assert r["id"] == "loader" and r["patch"] == {"loader_version": ""}
    [r] = health.recommend(s, [{"kind": "deps", "severity": "bad", "detail": {"lines": ["Mod x requires y which is missing"]}}],
                           mem_pct=None, mods=[])
    assert r["id"] == "deps"


# ---- jars the pack no longer lists -------------------------------------------------------
def jars(admin, sid):
    folder = admin.root / "survival" / "mods"
    return sorted(p.name for p in folder.glob("*.jar")) if folder.is_dir() else []


def test_apply_sets_old_mod_files_aside_but_keeps_the_pack_bluemap_and_manual_files(admin, mr):
    sid = pack_server(admin, live_map=True)
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"})
    mods_dir = admin.root / "survival" / "mods"
    mods_dir.mkdir(parents=True, exist_ok=True)
    for name in ("bbbbbb-1.jar", "bbbbbb-0.jar", "OldThing-1.2.jar", "bluemap-5.9-forge.jar"):
        (mods_dir / name).write_bytes(b"x")
    pack = admin.c.get(f"/api/servers/{sid}/pack").json()
    assert set(pack["stale"]) == {"OldThing-1.2.jar", "bbbbbb-0.jar"}
    refused = admin.c.post(f"/api/servers/{sid}/apply")           # leftovers are never moved without a yes
    assert refused.status_code == 409 and "NEWER" in refused.json()["detail"]
    assert "OldThing-1.2.jar" in jars(admin, sid)
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply?set_aside_old=true").json()["id"])
    assert j["state"] == "ok", j
    left = jars(admin, sid)
    assert "OldThing-1.2.jar" not in left and "bbbbbb-0.jar" not in left
    assert "bbbbbb-1.jar" in left and "bluemap-5.9-forge.jar" in left
    moved = list((admin.root / "survival" / ".mudhut" / "old-mods").glob("*/*.jar"))
    assert sorted(p.name for p in moved) == ["OldThing-1.2.jar", "bbbbbb-0.jar"]
    assert admin.c.get(f"/api/servers/{sid}/pack").json()["stale"] == []


def test_an_update_refuses_while_leftover_mod_files_exist(admin, mr, monkeypatch):
    from mudhut import versions
    monkeypatch.setattr(versions, "loader_versions", lambda kind, mc: [
        {"id": "0.17.3", "label": "0.17.3", "recommended": True}])
    monkeypatch.setattr(versions, "minecraft_versions", lambda kind: [MC])
    def no_network(*args, **kwargs):
        raise AssertionError("This regression must not request version metadata")
    monkeypatch.setattr(versions, "_get", no_network)
    sid = pack_server(admin)
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"})
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    (admin.root / "survival" / "mods" / "stray-1.jar").write_bytes(b"x")
    r = admin.c.post(f"/api/servers/{sid}/updates/check", json={})
    assert r.status_code == 200
    r = admin.c.post(f"/api/servers/{sid}/updates/apply", json={"digest": r.json().get("digest", "x")})
    assert r.status_code == 409 and "does not list" in r.json()["detail"]


def test_a_mass_mismatch_is_left_alone(admin, mr):
    sid = pack_server(admin)
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"})
    mods_dir = admin.root / "survival" / "mods"
    mods_dir.mkdir(parents=True, exist_ok=True)
    for i in range(14):
        (mods_dir / f"other-{i}.jar").write_bytes(b"x")
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply?set_aside_old=true").json()["id"])
    assert j["state"] == "ok", j
    assert len(jars(admin, sid)) == 14
    assert not (admin.root / "survival" / ".mudhut" / "old-mods").exists()


def test_mrpack_never_marks_a_pack_mod_optional_for_the_client():
    """Launchers skip files flagged optional; libraries like Create/Balm must reach the player."""
    from mudhut import custom_pack
    from mudhut.models import CustomMod, ServerSettings
    def mod(slug, client, server="required"):
        return CustomMod(slug=slug, title=slug, project_id=slug.ljust(8, "x"), version_id="ABCDEF123", filename=f"{slug}.jar", url="https://cdn.modrinth.com/x.jar",
                         sha1="a" * 40, sha512="b" * 128, size=1, client=client, server=server)
    s = ServerSettings(name="F", subdomain="f", data_path="/x", version="1.20.1", type="FORGE", loader_version="47.4.0", pack_source="custom",
                       custom_mods=[mod("balm", "optional", "optional"), mod("jei", "optional"), mod("map", "required", "unsupported"), mod("shader", "unsupported")])
    got = {f["path"]: f["env"] for f in json.loads(zipfile.ZipFile(io.BytesIO(custom_pack.mrpack(s))).read("modrinth.index.json"))["files"]}
    assert got["mods/balm.jar"] == {"client": "required", "server": "optional"}
    assert got["mods/jei.jar"]["client"] == "required"
    assert got["mods/map.jar"] == {"client": "required", "server": "unsupported"}
    assert "mods/shader.jar" not in got                 # server only: not in the player download at all (0.52.4)


def test_rebuild_player_pack_without_a_restart(admin, mr):
    admin.c.put("/api/meta", json={"domain": "mc.example.com", "public_url": "https://play.example.com"})
    sid = pack_server(admin, live_map=True)
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "minimap"})
    # nothing applied yet: refused with a plain reason
    assert admin.c.post(f"/api/servers/{sid}/pack/rebuild").status_code == 409
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    before = admin.c.get(f"/api/servers/{sid}").json()["settings"]["pack_snapshot"]
    starts = len(admin.dk.calls) if hasattr(admin, "dk") and hasattr(admin.dk, "calls") else None
    r = admin.c.post(f"/api/servers/{sid}/pack/rebuild")
    assert r.status_code == 200 and r.json()["join"]["download"].endswith(".mrpack")
    d = admin.c.get(f"/api/servers/{sid}").json()
    assert d["settings"]["pack_snapshot"] == before and d["pending"] == []       # same pack contents: same link, nothing waiting
    if starts is not None:
        assert len(admin.dk.calls) == starts                                     # no container call
    assert "player pack rebuilt" in [h["action"] for h in admin.c.get(f"/api/servers/{sid}/history").json()]
    # changes waiting: told to Apply instead
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"})
    r = admin.c.post(f"/api/servers/{sid}/pack/rebuild")
    assert r.status_code == 409 and "Apply" in r.json()["detail"]


def test_players_only_mod_joins_the_download_without_an_apply(admin, mr):
    admin.c.put("/api/meta", json={"domain": "mc.example.com", "public_url": "https://play.example.com"})
    sid = pack_server(admin, live_map=True)
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"})
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "fabric-api"})        # Minimap needs it: already on the server
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    before = admin.c.get(f"/api/servers/{sid}").json()["settings"]["pack_snapshot"]
    # a players-only mod (the fake Minimap is client-only) is added: the server's mods do not change
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "minimap"})
    assert admin.c.get(f"/api/servers/{sid}").json()["pending"]
    r = admin.c.post(f"/api/servers/{sid}/pack/rebuild")
    assert r.status_code == 200, r.text
    d = admin.c.get(f"/api/servers/{sid}").json()
    after = d["settings"]["pack_snapshot"]
    assert d["pending"] == [] and after != before                       # nothing waiting for Apply, and a new download link
    raw = admin.c.get(f"/api/play/packs/{after}/Our-Pack.mrpack").content
    index = json.loads(zipfile.ZipFile(io.BytesIO(raw)).read("modrinth.index.json"))
    assert any("cccccc" in f["path"] for f in index["files"])           # players get the new mod
    # the server's own mod list (what Apply would install) is untouched, and an old link keeps working
    assert admin.c.get(f"/api/play/packs/{before}/Our-Pack.mrpack").status_code == 200
    # a mod the server needs is still refused: that one must go through Apply
    assert admin.c.delete(f"/api/servers/{sid}/pack/mods/BBBBBB").status_code == 200       # Lithium is a server mod
    r = admin.c.post(f"/api/servers/{sid}/pack/rebuild")
    assert r.status_code == 409 and "Apply" in r.json()["detail"]


def test_apply_adds_the_missing_dependency_itself_and_says_so(admin, mr, monkeypatch):
    """No manual 'Check for updates': pressing Apply brings in what a mod needs, and the history records it."""
    admin.c.put('/api/meta', json={'domain': 'mc.example.com', 'public_url': 'https://play.example.com'})
    sid = pack_server(admin)
    admin.c.post(f'/api/servers/{sid}/pack/mods', json={'project': 'lithium'})
    state = {'fixed': False}
    from mudhut import mods as m
    real = m.reconcile

    def reconcile(items, *a, **k):
        out = real(items, *a, **k)
        state['fixed'] = True
        return [*out, out[0].model_copy(update={'project_id': 'FTBULTIM', 'title': 'FTB Ultimine', 'slug': 'ftbultimine', 'filename': 'ftbultimine.jar', 'version_id': 'FTBV0001', 'auto': True})]
    monkeypatch.setattr(m, 'reconcile', reconcile)
    monkeypatch.setattr(m, 'problems', lambda *a, **k: [] if state['fixed'] else
                        [{'kind': 'dependency', 'title': 'Ultimine Rewind', 'problem': 'needs ftbultimine, but it is not in the pack'}])
    r = admin.c.post(f'/api/servers/{sid}/apply')
    assert r.status_code == 200, r.text                                   # no longer refused up front
    job = wait_job(admin.c, r.json()['id'])
    assert job['state'] == 'ok', job['message']
    added = [h for h in admin.c.get(f'/api/servers/{sid}/history').json() if h['action'] == 'dependencies added on apply']
    assert added and 'FTB Ultimine' in json.dumps(added[0])


def test_real_mod_file_names_with_punctuation_are_accepted_but_paths_are_not():
    """Arda's Sculks ships as "Arda's Sculks 1.4.3.5_1 [FORGE] [1.20.1].jar" and could not be added (2026-11-07)."""
    import pydantic
    from mudhut import custom_pack
    from mudhut.models import CustomMod, ServerSettings
    def mod(name):
        return CustomMod(slug="ardas-sculks", title="Arda's Sculks", project_id="ArdaSclk", version_id="ABCDEF123", filename=name,
                         url="https://cdn.modrinth.com/x.jar", sha1="a" * 40, sha512="b" * 128, size=1)
    good = mod("Arda's Sculks 1.4.3.5_1 [FORGE] [1.20.1].jar")
    for name in ("Tom & Jerry's!.jar", "a,b#c~d@e=f.jar"):
        mod(name)
    for bad in ("../evil.jar", "a/b.jar", "a\b.jar", 'q"uote.jar', "a;b.jar", "a$b.jar", "a`b.jar", "a<b>.jar", "a\nb.jar", "nojar.zip"):
        with pytest.raises(pydantic.ValidationError):
            mod(bad)
    s = ServerSettings(name="F", subdomain="f", data_path="/x", version="1.20.1", type="FORGE", loader_version="47.4.0",
                       pack_source="custom", custom_mods=[good])
    paths = [f["path"] for f in json.loads(zipfile.ZipFile(io.BytesIO(custom_pack.mrpack(s))).read("modrinth.index.json"))["files"]]
    assert paths == ["mods/Arda's Sculks 1.4.3.5_1 [FORGE] [1.20.1].jar"]
    toml = custom_pack.packwiz(s)
    assert any(b"Arda's Sculks 1.4.3.5_1" in data for data in toml.values())


def test_a_jar_with_an_apostrophe_and_brackets_is_matched_by_the_stale_jar_check(tmp_path):
    """Task D: the real name must survive the set-aside check too, or Apply would move the pack's own jar away."""
    from mudhut import custom_pack
    from mudhut.models import CustomMod, ServerSettings
    name = "Arda's Sculks 1.4.3.5_1 [FORGE] [1.20.1].jar"
    mods_dir = tmp_path / "mods"
    mods_dir.mkdir()
    (mods_dir / name).write_bytes(b"x")
    (mods_dir / "Old Mod's 1.0.jar").write_bytes(b"x")
    mod = CustomMod(slug="ardas-sculks", title="Arda's Sculks", project_id="ArdaSclk", version_id="ABCDEF123", filename=name,
                    url="https://cdn.modrinth.com/x.jar", sha1="a" * 40, sha512="b" * 128, size=1)
    s = ServerSettings(name="F", subdomain="f", data_path=str(tmp_path), version="1.20.1", type="FORGE", loader_version="47.4.0",
                       pack_source="custom", custom_mods=[mod])
    assert [p.name for p in custom_pack.stale_mods(s)] == ["Old Mod's 1.0.jar"]
    moved, why = custom_pack.set_aside_stale(s, "20261118-000000")
    assert moved == ["Old Mod's 1.0.jar"] and (mods_dir / name).is_file()
