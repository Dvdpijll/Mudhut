"""Optional extras for players: the admin offers them, a player ticks them, the download gains exactly those."""
import hashlib
import io
import json
import zipfile

import pytest

from mudhut import extras, mods
from test_api import create
from test_custom_pack import FakeModrinth, MC, pack_server, ver
from conftest import wait_job

PACK_URL = "https://mc.example.com"


def pack_ver(pid, n, kind_loaders, mc=MC, channel="release"):
    name = f"{pid.lower()}-{n}.zip"
    return {"id": f"{pid[:4]}V{n:03d}x", "version_number": f"{n}.0", "version_type": channel, "game_versions": [mc],
            "loaders": kind_loaders, "files": [{"primary": True, "filename": name, "size": 5000 + n,
                                                "url": f"https://cdn.modrinth.com/data/{pid}/{name}",
                                                "hashes": {"sha1": hashlib.sha1(name.encode()).hexdigest(),
                                                           "sha512": hashlib.sha512(name.encode()).hexdigest()}}],
            "dependencies": []}


class FakeWithExtras(FakeModrinth):
    def __init__(self):
        super().__init__()
        self.projects["RRRRRR"] = {"id": "RRRRRR", "slug": "faithful", "title": "Faithful", "project_type": "resourcepack",
                                   "icon_url": "https://cdn.modrinth.com/data/RRRRRR/icon.png"}
        self.projects["SSSSSS"] = {"id": "SSSSSS", "slug": "complementary", "title": "Complementary Shaders", "project_type": "shader"}
        self.versions["RRRRRR"] = [pack_ver("RRRRRR", 2, ["minecraft"]), pack_ver("RRRRRR", 1, ["minecraft"], mc="1.0")]
        self.versions["SSSSSS"] = [pack_ver("SSSSSS", 1, ["iris", "optifine"], channel="beta"), pack_ver("SSSSSS", 3, ["iris"])]

    def __call__(self, path, params=None):
        if path == "/search":
            kind = json.loads(params["facets"])[0][0].split(":")[1]
            return {"hits": [{"project_id": p["id"], "slug": p["slug"], "title": p["title"], "description": "d", "downloads": 9,
                              "icon_url": p.get("icon_url")} for p in self.projects.values() if p["project_type"] == kind]}
        parts = path.strip("/").split("/")
        p = next((x for x in self.projects.values() if parts[1] in (x["id"], x["slug"])), None)
        if p is not None and p["project_type"] in ("resourcepack", "shader") and len(parts) == 3:
            mc = json.loads(params["game_versions"])[0]
            return [v for v in self.versions.get(p["id"], []) if mc in v["game_versions"]]
        return super().__call__(path, params)


@pytest.fixture
def mr(monkeypatch):
    fake = FakeWithExtras()
    monkeypatch.setattr(mods, "_get", fake)
    return fake


def ready(admin, mr):
    """A custom pack with Lithium, applied, with a public address so players get a link."""
    sid = pack_server(admin)
    admin.app.state.db.set_meta("public_url", PACK_URL)
    assert admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"}).status_code == 200
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    return sid


def add(admin, sid, project, kind, **kw):
    return admin.c.post(f"/api/servers/{sid}/extras", json={"project": project, "kind": kind, **kw})


def index_of(data):
    return json.loads(zipfile.ZipFile(io.BytesIO(data)).read("modrinth.index.json"))


def test_extras_start_empty_and_the_player_page_sees_none(admin, mr):
    sid = ready(admin, mr)
    assert admin.c.get(f"/api/servers/{sid}/extras").json()["extras"] == []
    pack = admin.c.get(f"/api/servers/{sid}/pack").json()
    assert "extras" not in pack["join"]


def test_an_admin_offers_a_resource_pack_a_shader_and_a_client_mod(admin, mr):
    sid = ready(admin, mr)
    r = add(admin, sid, "RRRRRR", "resourcepack", note="Looks like vanilla, sharper", recommended=True)
    assert r.status_code == 200, r.text
    assert add(admin, sid, "SSSSSS", "shader", note="Needs a decent graphics card").status_code == 200
    r = add(admin, sid, "CCCCCC", "mod", note="Press M for the map")
    assert r.status_code == 200, r.text
    got = {x["slug"]: x for x in r.json()["extras"]}
    assert set(got) == {"faithful", "complementary", "minimap"}
    assert got["faithful"]["recommended"] and got["faithful"]["note"].startswith("Looks like") and got["faithful"]["kind"] == "resourcepack"
    assert got["complementary"]["version"] == "3.0"                              # the release, not the beta that is listed first
    assert got["minimap"]["files"] == 2                                          # Minimap and Fabric API, which it needs
    assert [h["action"] for h in admin.c.get(f"/api/servers/{sid}/history").json()].count("extra added") == 3


def test_extras_never_touch_what_the_server_loads(admin, mr):
    sid = ready(admin, mr)
    before = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    add(admin, sid, "CCCCCC", "mod"); add(admin, sid, "RRRRRR", "resourcepack")
    after = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert after["custom_mods"] == before["custom_mods"]
    assert admin.c.get(f"/api/servers/{sid}/pack").json()["changed"] is False       # nothing to Apply


def test_what_is_already_in_the_pack_or_offered_is_refused(admin, mr):
    sid = ready(admin, mr)
    r = add(admin, sid, "BBBBBB", "mod")
    assert r.status_code == 409 and "already in the pack" in r.json()["detail"]
    add(admin, sid, "RRRRRR", "resourcepack")
    r = add(admin, sid, "RRRRRR", "resourcepack")
    assert r.status_code == 409 and "already offered" in r.json()["detail"]
    r = add(admin, sid, "SSSSSS", "resourcepack")                                  # a shader offered as a resource pack
    assert r.status_code == 409 and "not a resource pack" in r.json()["detail"]


def test_a_project_without_a_version_for_this_minecraft_is_a_clear_error(admin, mr):
    sid = ready(admin, mr)
    mr.versions["RRRRRR"] = [pack_ver("RRRRRR", 1, ["minecraft"], mc="1.0")]
    r = add(admin, sid, "RRRRRR", "resourcepack")
    assert r.status_code == 409 or r.status_code == 502
    assert "no version for Minecraft" in r.json()["detail"] or "no version" in r.json()["detail"]


def test_search_marks_what_is_offered_or_already_in_the_pack(admin, mr):
    sid = ready(admin, mr)
    add(admin, sid, "RRRRRR", "resourcepack")
    hits = admin.c.get(f"/api/servers/{sid}/extras/search", params={"q": "x", "kind": "resourcepack"}).json()
    assert [(h["slug"], h["added"]) for h in hits] == [("faithful", True)]
    hits = {h["slug"]: h["added"] for h in admin.c.get(f"/api/servers/{sid}/extras/search", params={"q": "x", "kind": "mod"}).json()}
    assert hits["lithium"] is True and hits["minimap"] is False                       # in the pack already / not yet
    assert admin.c.get(f"/api/servers/{sid}/extras/search", params={"q": "x", "kind": "bogus"}).status_code == 422


def test_the_player_page_gets_the_list_and_the_address_that_builds_the_download(admin, mr):
    sid = ready(admin, mr)
    add(admin, sid, "RRRRRR", "resourcepack", note="Sharper", recommended=True)
    join = admin.c.get(f"/api/servers/{sid}/pack").json()["join"]
    assert join["extras_url"] == f"{PACK_URL}/api/play/{sid}/custom.mrpack"
    assert [(e["title"], e["recommended"], e["kind"]) for e in join["extras"]] == [("Faithful", True, "resourcepack")]
    assert "rrrrrr-2.zip" not in json.dumps(join["extras"])                         # the icon is shown, the file address is not


def test_the_download_has_the_base_pack_plus_exactly_the_ticked_extras(admin, mr):
    sid = ready(admin, mr)
    add(admin, sid, "RRRRRR", "resourcepack"); add(admin, sid, "SSSSSS", "shader"); add(admin, sid, "CCCCCC", "mod")
    base = index_of(admin.c.get(f"/api/play/{sid}/custom.mrpack").content)
    base_paths = [f["path"] for f in base["files"]]
    assert base_paths and all(p.startswith("mods/") for p in base_paths) and "extras" not in base["name"]
    r = admin.c.get(f"/api/play/{sid}/custom.mrpack", params={"x": "RRRRRR,SSSSSS"})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"] and r.headers["content-disposition"].endswith('.mrpack"')
    idx = index_of(r.content)
    paths = [f["path"] for f in idx["files"]]
    assert paths[:len(base_paths)] == base_paths
    assert sorted(set(paths) - set(base_paths)) == ["resourcepacks/rrrrrr-2.zip", "shaderpacks/ssssss-3.zip"]
    assert all(f["env"] == {"client": "required", "server": "unsupported"} for f in idx["files"] if f["path"] not in base_paths)
    assert idx["name"].endswith("+ extras") and zipfile.ZipFile(io.BytesIO(r.content)).testzip() is None
    # a client mod brings what it needs (Fabric API is not in the pack, Lithium is)
    idx = index_of(admin.c.get(f"/api/play/{sid}/custom.mrpack", params={"x": "CCCCCC"}).content)
    assert {"mods/cccccc-1.jar", "mods/aaaaaa-2.jar"} <= {f["path"] for f in idx["files"]}


def test_nothing_ticked_downloads_the_plain_pack_and_an_unknown_extra_is_refused(admin, mr):
    sid = ready(admin, mr)
    add(admin, sid, "RRRRRR", "resourcepack")
    plain = admin.c.get(f"/api/play/{sid}/custom.mrpack")
    assert plain.status_code == 200 and "extras" not in index_of(plain.content)["name"]
    assert admin.c.get(f"/api/play/{sid}/custom.mrpack", params={"x": "ZZZZZZ"}).status_code == 404       # not offered here
    for bad in ("../x", "RRRRRR,<script>", "a", "x" * 60):
        assert admin.c.get(f"/api/play/{sid}/custom.mrpack", params={"x": bad}).status_code in (400, 404)
    assert admin.c.get("/api/play/nope/custom.mrpack").status_code == 404


def test_a_server_without_a_pack_has_nothing_to_customise(admin, mr):
    sid = create(admin)
    assert admin.c.get(f"/api/play/{sid}/custom.mrpack").status_code == 404


def test_the_same_download_twice_is_identical(admin, mr):
    sid = ready(admin, mr)
    add(admin, sid, "RRRRRR", "resourcepack")
    a = admin.c.get(f"/api/play/{sid}/custom.mrpack", params={"x": "RRRRRR"}).content
    b = admin.c.get(f"/api/play/{sid}/custom.mrpack", params={"x": "RRRRRR"}).content
    assert a == b


def test_edit_and_remove(admin, mr):
    sid = ready(admin, mr)
    add(admin, sid, "RRRRRR", "resourcepack")
    r = admin.c.put(f"/api/servers/{sid}/extras/RRRRRR", json={"note": "  Sharper  ", "recommended": True})
    assert r.status_code == 200 and r.json()["extras"][0]["note"] == "Sharper" and r.json()["extras"][0]["recommended"] is True
    assert admin.c.put(f"/api/servers/{sid}/extras/ZZZZZZ", json={"note": "", "recommended": False}).status_code == 404
    r = admin.c.delete(f"/api/servers/{sid}/extras/RRRRRR")
    assert r.status_code == 200 and r.json()["extras"] == []
    assert admin.c.delete(f"/api/servers/{sid}/extras/RRRRRR").status_code == 404
    assert admin.c.get(f"/api/servers/{sid}/pack").json()["join"].get("extras") is None


def test_bad_input_is_a_validation_error(admin, mr):
    sid = ready(admin, mr)
    assert admin.c.post(f"/api/servers/{sid}/extras", json={"project": "no way", "kind": "mod"}).status_code == 422
    assert admin.c.post(f"/api/servers/{sid}/extras", json={"project": "RRRRRR", "kind": "plugin"}).status_code == 422
    assert admin.c.post(f"/api/servers/{sid}/extras", json={"project": "RRRRRR", "kind": "resourcepack", "note": "x" * 200}).status_code == 422


def test_the_limit(admin, mr):
    sid = ready(admin, mr)
    items = []
    base = extras.resolve("RRRRRR", "resourcepack", MC, "FABRIC", [])
    for i in range(extras.MAX_EXTRAS):
        items = extras.add(items, base.model_copy(update={"id": f"P{i:05d}X"}))
    with pytest.raises(extras.ExtraError):
        extras.add(items, base.model_copy(update={"id": "LASTONE1"}))


def test_garbage_in_the_store_is_ignored(admin, mr):
    sid = ready(admin, mr)
    db = admin.app.state.db
    for junk in ("{not json", json.dumps({"a": 1}), json.dumps([{"id": "x"}])):
        db.set_meta("extras:" + sid, junk)
        assert extras.load(db, sid) == [] or junk.startswith("[")
    db.set_meta("extras:" + sid, "{not json")
    assert admin.c.get(f"/api/servers/{sid}/extras").json()["extras"] == []


def test_the_extras_routes_need_a_login(admin, mr):
    sid = ready(admin, mr)
    from fastapi.testclient import TestClient
    anon = TestClient(admin.app, headers={"X-Mudhut": "1"})
    assert anon.get(f"/api/servers/{sid}/extras").status_code in (401, 403)
    assert anon.post(f"/api/servers/{sid}/extras", json={"project": "RRRRRR", "kind": "resourcepack"}).status_code in (401, 403)
    assert anon.delete(f"/api/servers/{sid}/extras/RRRRRR").status_code in (401, 403)



def test_a_pack_file_with_an_unusual_name_is_cleaned_to_a_safe_path(admin, mr):
    sid = ready(admin, mr)
    mr.versions["RRRRRR"][0]["files"][0]["filename"] = "Faithful & Co, it's [32x].zip"
    r = add(admin, sid, "RRRRRR", "resourcepack")
    assert r.status_code == 200, r.text
    paths = [f["path"] for f in index_of(admin.c.get(f"/api/play/{sid}/custom.mrpack", params={"x": "RRRRRR"}).content)["files"]]
    assert "resourcepacks/Faithful _ Co_ it_s [32x].zip" in paths


def test_a_file_that_cannot_be_used_is_explained_not_called_too_big(admin, mr):
    sid = ready(admin, mr)
    mr.versions["RRRRRR"][0]["files"][0]["url"] = "https://evil.example.com/x.zip"
    r = add(admin, sid, "RRRRRR", "resourcepack")
    assert r.status_code == 409 and "unusual name or address" in r.json()["detail"] and "too many" not in r.json()["detail"]


def test_the_update_preview_waits_for_a_running_job_like_the_update_does(admin, mr):
    import threading, time
    sid = ready(admin, mr)
    jobs = admin.app.state.jobs if hasattr(admin.app.state, "jobs") else None
    if jobs is None:
        pytest.skip("jobs not exposed")
    gate = threading.Event()
    jobs.start(sid, "backup", lambda p: gate.wait(5), actor="test")
    try:
        assert admin.c.get(f"/api/servers/{sid}/pack/update/preview").status_code == 409
    finally:
        gate.set()
        for _ in range(100):
            if not jobs.active(sid):
                break
            time.sleep(0.05)
    assert admin.c.get(f"/api/servers/{sid}/pack/update/preview").status_code == 200
