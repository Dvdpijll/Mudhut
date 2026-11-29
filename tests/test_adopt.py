"""'Use the mods already on this server': jars in <data>/mods are recognised by hash and become a pinned
build-your-own pack. Modrinth and CurseForge are faked; a jar's content is its Modrinth file name, so
its SHA-1 is the one the fake lists (see ver() in test_custom_pack)."""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from mudhut import adopt, cfmods, mods, packs
from mudhut.models import ServerSettings
from test_api import create
from test_custom_pack import MC, FakeModrinth, pack_server, ver


class AdoptModrinth(FakeModrinth):
    """FakeModrinth plus the two calls adopting makes: GET /projects and POST /version_files."""
    def __init__(self):
        super().__init__()
        self.projects["AAAAAA"]["categories"] = ["library", "fabric"]
        self.down = False
        self.posts = 0
        self.gets = []

    def __call__(self, path, params=None):
        self.gets.append(path)
        if self.down:
            raise mods.ModError("couldn't reach Modrinth: timed out")
        if path == "/projects":
            return [p for p in self.projects.values() if p["id"] in json.loads(params["ids"])]
        if path.startswith("/version/"):
            for pid, vs in self.versions.items():
                for v in vs:
                    if v["id"] == path.rsplit("/", 1)[1]:
                        return {**v, "project_id": pid}
            raise mods.ModError("not found on Modrinth")
        return super().__call__(path, params)

    def post(self, path, body):
        assert path == "/version_files" and body["algorithm"] == "sha1"
        self.posts += 1
        if self.down:
            raise mods.ModError("couldn't reach Modrinth: timed out")
        out = {}
        for pid, vs in self.versions.items():
            for v in vs:
                for f in v["files"]:
                    if f["hashes"]["sha1"] in body["hashes"]:
                        out[f["hashes"]["sha1"]] = {**v, "project_id": pid, "date_published": f"2026-01-{v['version_number'][0]:0>2}"}
        return out


@pytest.fixture
def mr(monkeypatch):
    fake = AdoptModrinth()
    monkeypatch.setattr(mods, "_get", fake)
    monkeypatch.setattr(adopt, "_modrinth_post", fake.post)
    return fake


def put(folder, name, data=None):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(name.encode() if data is None else data)


def settings_for(tmp_path, **kw):
    return ServerSettings(name="t", subdomain="t", data_path=str(tmp_path), type="FABRIC", version=MC, loader_version="0.17.2",
                          pack_source="custom", **kw)


def by_title(plan):
    return {a["mod"].title: a for a in plan["adopted"]}


def test_recognised_jars_become_pinned_mods_and_dependencies_are_flagged(tmp_path, mr):
    mods_dir = tmp_path / "mods"
    for n in ("aaaaaa-2.jar", "cccccc-1.jar", "bbbbbb-1.jar", "handmade.jar"):
        put(mods_dir, n)
    plan = adopt.scan(settings_for(tmp_path), get=mr, post=mr.post)
    got = by_title(plan)
    assert set(got) == {"Fabric API", "Minimap", "Lithium"}
    assert all(a["mod"].pinned for a in plan["adopted"])
    fabric = got["Fabric API"]["mod"]
    assert fabric.auto and fabric.required_by == ["CCCCCC"] and got["Fabric API"]["needed_by"] == ["Minimap"]
    assert got["Fabric API"]["library"] is True
    assert not got["Minimap"]["mod"].auto and not got["Lithium"]["mod"].auto
    assert got["Minimap"]["mod"].server == "required" and got["Minimap"]["client_only"]       # it is on the server today, so it stays installed there
    # pinned to exactly the file on disk
    for a in plan["adopted"]:
        assert a["mod"].sha1 == hashlib.sha1((mods_dir / a["item"]["name"]).read_bytes()).hexdigest()
    assert [(x["name"], x["status"]) for x in plan["left"]] == [("handmade.jar", "unmatched")]
    assert plan["left"][0]["reason"] == "Not recognised, will be left alone"
    assert mr.posts == 1                                         # one lookup for every jar
    v = adopt.view(plan)
    assert (v["found"], v["recognised"], v["unrecognised"]) == (4, 3, 1)
    assert [m["role"] for m in v["mods"]] == ["mod", "mod", "dependency"]      # chosen mods first, dependencies last


def test_nothing_is_fetched_per_jar(tmp_path, mr):
    for n in ("aaaaaa-2.jar", "bbbbbb-1.jar", "cccccc-1.jar"):
        put(tmp_path / "mods", n)
    adopt.scan(settings_for(tmp_path), get=mr, post=mr.post)
    assert [g for g in mr.gets if g.startswith(("/project/", "/version/"))] == []


def test_a_required_dependency_that_is_not_on_the_server_is_reported(tmp_path, mr):
    put(tmp_path / "mods", "cccccc-1.jar")                       # minimap needs Fabric API, which is not here
    plan = adopt.scan(settings_for(tmp_path), get=mr, post=mr.post)
    assert [m["project_id"] for m in plan["missing"]] == ["AAAAAA"]
    assert plan["missing"][0]["title"] == "Fabric API" and plan["missing"][0]["needed_by"] == ["Minimap"]


def test_nothing_recognised(tmp_path, mr):
    put(tmp_path / "mods", "a.jar")
    put(tmp_path / "mods", "b.jar")
    plan = adopt.scan(settings_for(tmp_path), get=mr, post=mr.post)
    assert plan["adopted"] == [] and len(plan["left"]) == 2
    v = adopt.view(plan)
    assert (v["found"], v["recognised"], v["unrecognised"]) == (2, 0, 2)


def test_an_empty_or_missing_mods_folder(tmp_path, mr):
    assert adopt.view(adopt.scan(settings_for(tmp_path), get=mr, post=mr.post))["found"] == 0
    (tmp_path / "mods").mkdir()
    assert adopt.view(adopt.scan(settings_for(tmp_path), get=mr, post=mr.post))["found"] == 0
    assert mr.posts == 0                                         # no jars, so Modrinth is not even asked


def test_modrinth_being_unreachable_is_a_clear_error_not_a_guess(tmp_path, mr):
    put(tmp_path / "mods", "aaaaaa-2.jar")
    mr.down = True
    with pytest.raises(adopt.AdoptError, match="couldn't reach Modrinth"):
        adopt.scan(settings_for(tmp_path), get=mr, post=mr.post)


def test_identical_files_under_two_names_are_adopted_once(tmp_path, mr):
    put(tmp_path / "mods", "aaaaaa-2.jar")
    put(tmp_path / "mods", "aaaaaa-2 (copy).jar", b"aaaaaa-2.jar")
    plan = adopt.scan(settings_for(tmp_path), get=mr, post=mr.post)
    assert [a["item"]["name"] for a in plan["adopted"]] == ["aaaaaa-2 (copy).jar"] or [a["item"]["name"] for a in plan["adopted"]] == ["aaaaaa-2.jar"]
    assert [x["status"] for x in plan["left"]] == ["duplicate"] and "exact copy" in plan["left"][0]["reason"]


def test_two_versions_of_one_mod_adopt_the_newer_and_leave_the_other(tmp_path, mr):
    put(tmp_path / "mods", "aaaaaa-1.jar")
    put(tmp_path / "mods", "aaaaaa-2.jar")
    plan = adopt.scan(settings_for(tmp_path), get=mr, post=mr.post)
    assert [(a["item"]["name"], a["mod"].version_number) for a in plan["adopted"]] == [("aaaaaa-2.jar", "2.0")]
    assert [(x["name"], x["status"]) for x in plan["left"]] == [("aaaaaa-1.jar", "extra_version")]
    assert "newer" in plan["left"][0]["reason"]


def test_a_jar_that_is_only_an_extra_file_of_a_version_is_not_adopted(tmp_path, mr):
    extra = {"primary": False, "filename": "aaaaaa-2-sources.jar", "size": 5, "url": "https://cdn.modrinth.com/data/x/s.jar",
             "hashes": {"sha1": hashlib.sha1(b"aaaaaa-2-sources.jar").hexdigest(), "sha512": "0" * 128}}
    mr.versions["AAAAAA"][0]["files"].append(extra)
    put(tmp_path / "mods", "aaaaaa-2-sources.jar")
    plan = adopt.scan(settings_for(tmp_path), get=mr, post=mr.post)
    assert plan["adopted"] == [] and plan["left"][0]["status"] == "unmatched" and "extra file" in plan["left"][0]["reason"]


def test_a_recognised_jar_for_another_minecraft_version_is_left_alone_with_the_reason(tmp_path, mr):
    mr.versions["BBBBBB"] = [ver("BBBBBB", 1, mc="1.19.2", channel="beta")]
    put(tmp_path / "mods", "bbbbbb-1.jar")
    plan = adopt.scan(settings_for(tmp_path), get=mr, post=mr.post)
    assert plan["adopted"] == []
    x = plan["left"][0]
    assert x["status"] == "incompatible" and x["title"] == "Lithium" and f"not for Minecraft {MC}" in x["reason"]


def test_jars_already_in_the_pack_are_not_offered_again(tmp_path, mr):
    put(tmp_path / "mods", "aaaaaa-2.jar")
    put(tmp_path / "mods", "bbbbbb-1.jar")
    s = settings_for(tmp_path)
    first = adopt.scan(s, get=mr, post=mr.post)
    s2, _ = adopt.build_settings(s, first)
    again = adopt.scan(s2, get=mr, post=mr.post)
    assert again["adopted"] == [] and again["left"] == [] and again["already"] == 2


def test_a_same_named_jar_with_different_contents_is_looked_at_not_assumed_to_be_the_pack_file(tmp_path, mr):
    s = settings_for(tmp_path)
    mod, _ = mods.resolve("AAAAAA", MC, "FABRIC", mr, "AAAAV002x")
    s = s.model_copy(update={"custom_mods": [mod]})
    put(tmp_path / "mods", "aaaaaa-2.jar", b"someone replaced this file by hand")
    plan = adopt.scan(s, get=mr, post=mr.post)
    assert plan["already"] == 0 and [x["name"] for x in plan["left"]] == ["aaaaaa-2.jar"]
    put(tmp_path / "mods", "aaaaaa-2.jar")                          # the real file again: now it IS the pack's
    assert adopt.scan(s, get=mr, post=mr.post)["already"] == 1


def test_a_project_already_in_the_pack_at_another_file_is_not_replaced(tmp_path, mr):
    s = settings_for(tmp_path)
    mod, _ = mods.resolve("AAAAAA", MC, "FABRIC", mr, "AAAAV001x")
    s = s.model_copy(update={"custom_mods": [mod]})
    put(tmp_path / "mods", "aaaaaa-2.jar")
    plan = adopt.scan(s, get=mr, post=mr.post)
    assert plan["adopted"] == [] and plan["left"][0]["status"] == "other_version"
    assert "already in the pack" in plan["left"][0]["reason"]


def test_only_plain_jar_files_are_read(tmp_path, mr):
    mods_dir = tmp_path / "mods"
    put(mods_dir, "aaaaaa-2.jar")
    put(mods_dir, "notes.txt")
    put(mods_dir, "disabled.jar.disabled")
    (mods_dir / "folder.jar").mkdir()
    put(mods_dir, "bluemap-5.jar")                                # Mudhut's own
    outside = tmp_path / "outside.jar"
    outside.write_bytes(b"bbbbbb-1.jar")
    try:
        (mods_dir / "link.jar").symlink_to(outside)
    except (OSError, NotImplementedError):
        pass
    plan = adopt.scan(settings_for(tmp_path), get=mr, post=mr.post)
    assert [a["item"]["name"] for a in plan["adopted"]] == ["aaaaaa-2.jar"] and plan["left"] == []


def test_a_mods_folder_that_is_a_link_out_of_the_server_is_not_followed(tmp_path, mr):
    server = tmp_path / "srv"
    server.mkdir()
    elsewhere = tmp_path / "elsewhere"
    put(elsewhere, "aaaaaa-2.jar")
    try:
        (server / "mods").symlink_to(elsewhere, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available here")
    plan = adopt.scan(settings_for(server), get=mr, post=mr.post)
    assert plan["adopted"] == [] and plan["left"] == []


def test_caps_on_jar_count_and_size(tmp_path, mr, monkeypatch):
    monkeypatch.setattr(adopt, "MAX_JARS", 3)
    monkeypatch.setattr(adopt, "MAX_JAR_BYTES", 40)
    for i in range(5):
        put(tmp_path / "mods", f"x{i}.jar")
    put(tmp_path / "mods", "big.jar", b"z" * 100)
    plan = adopt.scan(settings_for(tmp_path), get=mr, post=mr.post)
    assert len(plan["adopted"]) + len(plan["left"]) <= 3 and any("first 3 jars" in n for n in plan["notes"])
    (tmp_path / "mods" / "x0.jar").unlink()
    monkeypatch.setattr(adopt, "MAX_JARS", 50)
    plan = adopt.scan(settings_for(tmp_path), get=mr, post=mr.post)
    assert next(x for x in plan["left"] if x["name"] == "big.jar")["status"] == "too_large"


def test_a_slow_folder_stops_hashing_and_says_so(tmp_path, mr):
    for i in range(3):
        put(tmp_path / "mods", f"x{i}.jar")
    ticks = iter([0, 0, 1000, 1000, 1000, 1000, 1000, 1000])
    plan = adopt.scan(settings_for(tmp_path), get=mr, post=mr.post, clock=lambda: next(ticks))
    assert plan["truncated"] and any(x["status"] == "unchecked" for x in plan["left"])


def test_once_the_budget_is_spent_every_later_jar_is_unchecked(tmp_path, mr, monkeypatch):
    monkeypatch.setattr(adopt, "MAX_TOTAL_BYTES", 30)
    put(tmp_path / "mods", "a-big.jar", b"x" * 25)
    put(tmp_path / "mods", "b-too-much.jar", b"y" * 25)
    put(tmp_path / "mods", "c-small.jar", b"z")                      # would fit, but must not be checked out of order
    plan = adopt.scan(settings_for(tmp_path), get=mr, post=mr.post)
    assert plan["truncated"]
    assert {x["name"]: x["status"] for x in plan["left"]} == {"a-big.jar": "unmatched", "b-too-much.jar": "unchecked", "c-small.jar": "unchecked"}


def test_unmanaged_jars_are_merged_with_earlier_choices_and_copies_are_not_hidden(tmp_path, mr):
    mods_dir = tmp_path / "mods"
    for n in ("aaaaaa-1.jar", "aaaaaa-2.jar", "handmade.jar", "earlier.jar"):
        put(mods_dir, n)
    put(mods_dir, "zz-copy.jar", b"aaaaaa-2.jar")
    s = settings_for(tmp_path, unmanaged_jars=["earlier.jar", "gone.jar", "zz-copy.jar"])
    plan = adopt.scan(s, get=mr, post=mr.post)
    assert [a["item"]["name"] for a in plan["adopted"]] == ["aaaaaa-2.jar"]
    out, _ = adopt.build_settings(s, plan)
    # kept: the old decision whose file is still there, and the new unrecognised jar. Not hidden: the older version and the
    # identical copy (real conflicts, even though the copy was once marked), and a file that has vanished.
    assert out.unmanaged_jars == ["earlier.jar", "handmade.jar"]
    from mudhut import custom_pack
    assert [p.name for p in custom_pack.stale_mods(out)] == ["aaaaaa-1.jar", "zz-copy.jar"]


def test_an_earlier_decision_survives_a_scan_that_never_reached_the_file(tmp_path, mr, monkeypatch):
    for n in ("a.jar", "b.jar", "c.jar"):
        put(tmp_path / "mods", n)
    s = settings_for(tmp_path, unmanaged_jars=["c.jar"])
    monkeypatch.setattr(adopt, "MAX_JARS", 2)                      # c.jar is past the cap and never looked at
    plan = adopt.scan(s, get=mr, post=mr.post)
    assert adopt.build_settings(s, plan)[0].unmanaged_jars == ["a.jar", "b.jar", "c.jar"]


def test_changed_since_notices_a_file_replaced_after_the_scan(tmp_path, mr):
    put(tmp_path / "mods", "aaaaaa-2.jar")
    plan = adopt.scan(settings_for(tmp_path), get=mr, post=mr.post)
    assert adopt.changed_since(plan) == []
    (tmp_path / "mods" / "aaaaaa-2.jar").write_bytes(b"a different, longer file")
    assert adopt.changed_since(plan) == ["aaaaaa-2.jar"]
    (tmp_path / "mods" / "aaaaaa-2.jar").unlink()
    assert adopt.changed_since(plan) == ["aaaaaa-2.jar"]


def test_a_curseforge_dependency_between_two_found_jars_is_flagged(tmp_path, mr):
    put(tmp_path / "mods", "main.jar", b"main-file-bytes")
    put(tmp_path / "mods", "lib.jar", b"lib-file-bytes")
    main, lib = FakeCurse(b"main-file-bytes"), FakeCurse(b"lib-file-bytes")
    lib.file.update(id=2001, modId=222222, fileName="lib-1.jar", fileFingerprint=lib.fp)
    lib.project = {"id": 222222, "slug": "lib-mod", "name": "Lib Mod", "classId": 6, "gameId": 432, "allowModDistribution": True}
    main.file["dependencies"] = [{"modId": 222222, "relationType": 3}]

    def post(path, key, body):
        if path == "/fingerprints":
            hits = [{"id": c.project["id"], "file": c.file} for c in (main, lib) if c.fp in body["fingerprints"]]
            return {"data": {"exactMatches": hits}}
        return {"data": [main.project, lib.project]}
    s = ServerSettings(name="t", subdomain="t", data_path=str(tmp_path), type="FORGE", version="1.21.1", loader_version="52.0.0", pack_source="custom")
    plan = adopt.scan(s, get=mr, post=mr.post, cf_key="k", cf_get=main.get, cf_post=post)
    got = {a["mod"].title: a["mod"] for a in plan["adopted"]}
    assert got["Lib Mod"].auto and got["Lib Mod"].required_by == ["cf-111111"] and not got["CF Mod"].auto and plan["missing"] == []


def test_the_digest_changes_when_the_folder_does(tmp_path, mr):
    put(tmp_path / "mods", "aaaaaa-2.jar")
    s = settings_for(tmp_path)
    one = adopt.digest(adopt.scan(s, get=mr, post=mr.post))
    assert one == adopt.digest(adopt.scan(s, get=mr, post=mr.post))
    put(tmp_path / "mods", "other.jar")
    assert one != adopt.digest(adopt.scan(s, get=mr, post=mr.post))


@pytest.mark.parametrize("change,word", [
    ({"type": "CUSTOM", "pack_source": "none", "java": "17", "custom_jar": "x.jar", "version": "1.7.10"}, "server pack you unzipped"),
    ({"pack_source": "modrinth", "modrinth_project": "abc", "modrinth_version": "def"}, "published modpack"),
    ({"pack_source": "packwiz", "pack_url": "https://x.example/pack.toml"}, "published modpack"),
    ({"type": "VANILLA", "pack_source": "none"}, "Fabric, Quilt, NeoForge or Forge"),
    ({"version": "LATEST"}, "Minecraft version"),
])
def test_a_server_adopting_does_not_apply_to_gets_a_plain_reason(tmp_path, mr, change, word):
    base = dict(name="t", subdomain="t", data_path=str(tmp_path), type="FABRIC", version=MC, pack_source="none")
    s = ServerSettings(**{**base, **change})
    put(tmp_path / "mods", "aaaaaa-2.jar")
    plan = adopt.scan(s, get=mr, post=mr.post)
    assert plan["available"] is False and word in plan["reason"] and mr.posts == 0
    assert adopt.view(plan)["available"] is False


# ---- CurseForge ----------------------------------------------------------------------------
def test_murmur2_ignores_whitespace_and_is_32_bit():
    a = adopt.murmur2(b"PK\x03\x04 some jar \r\n bytes\t")
    assert a == adopt.murmur2(b"PK\x03\x04somejarbytes") and 0 <= a < 2**32
    assert adopt.murmur2(b"") == adopt.murmur2(b" \n\r\t") and adopt.murmur2(b"ab") != adopt.murmur2(b"ba")
    assert len({adopt.murmur2(bytes([i]) * n) for i in (1, 2, 3) for n in (1, 2, 3, 4, 5)}) == 15      # every tail length is mixed in


class FakeCurse:
    def __init__(self, data: bytes, mc="1.21.1"):
        self.fp = adopt.murmur2(data)
        self.sha = hashlib.sha1(data).hexdigest()
        self.mc = mc
        self.down = False
        self.fingerprint_calls = 0
        self.file = {"id": 1001, "modId": 111111, "fileName": "cfmod-1.0.jar", "displayName": "CF Mod 1.0", "fileFingerprint": self.fp,
                     "gameVersions": [mc, "Forge"], "releaseType": 1, "isAvailable": True, "fileLength": len(data),
                     "downloadUrl": "https://edge.forgecdn.net/files/1/1001/cfmod-1.0.jar", "hashes": [{"algo": 1, "value": self.sha}],
                     "dependencies": []}
        self.project = {"id": 111111, "slug": "cf-mod", "name": "CF Mod", "classId": 6, "gameId": 432, "allowModDistribution": True}

    def post(self, path, key, body):
        if self.down:
            raise packs.PackError("couldn't reach api.curseforge.com: timed out")
        if path == "/fingerprints":
            self.fingerprint_calls += 1
            return {"data": {"exactMatches": [{"id": 111111, "file": self.file}] if self.fp in body["fingerprints"] else []}}
        if path == "/mods":
            return {"data": [self.project]}
        raise AssertionError(path)

    def get(self, path, key, params=None):
        raise AssertionError("everything was already in the batch answers: " + path)


FORGE_KW = dict(version="1.21.1")


def test_curseforge_recognises_what_modrinth_does_not_but_only_with_a_key(tmp_path, mr):
    put(tmp_path / "mods", "mystery.jar", b"curse-file-bytes")
    s = ServerSettings(name="t", subdomain="t", data_path=str(tmp_path), type="FORGE", version="1.21.1", loader_version="52.0.0", pack_source="custom")
    cf = FakeCurse(b"curse-file-bytes")
    quiet = adopt.scan(s, get=mr, post=mr.post, cf_key="", cf_get=cf.get, cf_post=cf.post)
    assert quiet["adopted"] == [] and cf.fingerprint_calls == 0               # no key: skipped quietly, no note
    assert quiet["notes"] == []
    plan = adopt.scan(s, get=mr, post=mr.post, cf_key="k", cf_get=cf.get, cf_post=cf.post)
    (a,) = plan["adopted"]
    assert a["mod"].source == "curseforge" and a["mod"].project_id == "cf-111111" and a["mod"].pinned
    assert a["mod"].cf_file_id == 1001 and a["mod"].sha1 == cf.sha and plan["left"] == []


def test_curseforge_only_sees_what_modrinth_did_not_recognise(tmp_path, mr):
    put(tmp_path / "mods", "aaaaaa-2.jar")
    s = ServerSettings(name="t", subdomain="t", data_path=str(tmp_path), type="FABRIC", version=MC, loader_version="0.17.2", pack_source="custom")
    cf = FakeCurse(b"aaaaaa-2.jar")
    plan = adopt.scan(s, get=mr, post=mr.post, cf_key="k", cf_get=cf.get, cf_post=cf.post)
    assert [a["mod"].source for a in plan["adopted"]] == ["modrinth"] and cf.fingerprint_calls == 0


def test_a_curseforge_outage_leaves_those_jars_unrecognised_with_a_note(tmp_path, mr):
    put(tmp_path / "mods", "mystery.jar", b"curse-file-bytes")
    put(tmp_path / "mods", "aaaaaa-2.jar")
    s = settings_for(tmp_path)
    cf = FakeCurse(b"curse-file-bytes")
    cf.down = True
    plan = adopt.scan(s, get=mr, post=mr.post, cf_key="k", cf_get=cf.get, cf_post=cf.post)
    assert [a["item"]["name"] for a in plan["adopted"]] == ["aaaaaa-2.jar"]
    assert [x["name"] for x in plan["left"]] == ["mystery.jar"] and any("CurseForge couldn't be checked" in n for n in plan["notes"])


def test_a_curseforge_file_whose_sha1_differs_is_not_trusted(tmp_path, mr):
    put(tmp_path / "mods", "mystery.jar", b"curse-file-bytes")
    cf = FakeCurse(b"curse-file-bytes")
    cf.file["hashes"] = [{"algo": 1, "value": "0" * 40}]
    s = ServerSettings(name="t", subdomain="t", data_path=str(tmp_path), type="FORGE", version="1.21.1", loader_version="52.0.0", pack_source="custom")
    plan = adopt.scan(s, get=mr, post=mr.post, cf_key="k", cf_get=cf.get, cf_post=cf.post)
    assert plan["adopted"] == [] and plan["left"][0]["status"] == "unmatched"


# ---- routes (admin) ----------------------------------------------------------------------------
def jars(admin, sid):
    return Path(admin.c.get(f"/api/servers/{sid}").json()["settings"]["data_path"]) / "mods"


def test_preview_then_adopt_moves_nothing_and_needs_no_restart(admin, mr):
    sid = pack_server(admin)
    folder = jars(admin, sid)
    for n in ("aaaaaa-2.jar", "cccccc-1.jar", "handmade.jar"):
        put(folder, n)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    pv = admin.c.get(f"/api/servers/{sid}/pack/adopt/preview").json()
    assert (pv["found"], pv["recognised"], pv["unrecognised"]) == (3, 2, 1) and pv["checked"]
    assert [m["title"] for m in pv["mods"]] == ["Minimap", "Fabric API"] and pv["mods"][1]["role"] == "dependency"
    assert pv["left_alone"][0]["name"] == "handmade.jar"
    assert admin.c.get(f"/api/servers/{sid}/pack").json()["mods"] == []             # a preview saves nothing
    calls = len(admin.dk.calls)
    r = admin.c.post(f"/api/servers/{sid}/pack/adopt", json={"digest": pv["digest"]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert sorted(out["adopted"]) == ["Fabric API", "Minimap"] and out["left_alone"] == ["handmade.jar"]
    by = {m["slug"]: m for m in out["mods"]}
    assert by["fabric-api"]["pinned"] and by["fabric-api"]["auto"] and by["minimap"]["pinned"] and not by["minimap"]["auto"]
    assert out["unmanaged"] == ["handmade.jar"] and out["stale"] == [] and out["changed"] is True
    assert len(admin.dk.calls) == calls                                                # nothing restarted or applied
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before               # every file still where it was
    hist = admin.c.get(f"/api/servers/{sid}/history").json()
    assert hist[0]["action"] == "mods adopted" and hist[0]["detail"]["left_alone"] == ["handmade.jar"]
    assert admin.c.get(f"/api/servers/{sid}").json()["pending"]                      # waits for Apply like any other pack edit
    assert admin.c.get(f"/api/servers/{sid}/pack/adopt/preview").json()["found"] == 1   # only the left-alone jar is still undecided


def test_adopt_refuses_when_the_folder_changed_since_the_preview(admin, mr):
    sid = pack_server(admin)
    put(jars(admin, sid), "aaaaaa-2.jar")
    digest = admin.c.get(f"/api/servers/{sid}/pack/adopt/preview").json()["digest"]
    put(jars(admin, sid), "new-arrival.jar")
    r = admin.c.post(f"/api/servers/{sid}/pack/adopt", json={"digest": digest})
    assert r.status_code == 409 and "changed since you looked" in r.text
    assert admin.c.get(f"/api/servers/{sid}/pack").json()["mods"] == []
    assert admin.c.post(f"/api/servers/{sid}/pack/adopt", json={"digest": "nope"}).status_code == 422


def test_adopt_with_nothing_recognised_is_refused_and_changes_nothing(admin, mr):
    sid = pack_server(admin)
    put(jars(admin, sid), "handmade.jar")
    digest = admin.c.get(f"/api/servers/{sid}/pack/adopt/preview").json()["digest"]
    r = admin.c.post(f"/api/servers/{sid}/pack/adopt", json={"digest": digest})
    assert r.status_code == 409 and "nothing to adopt" in r.text
    assert admin.c.get(f"/api/servers/{sid}/pack").json()["unmanaged"] == []


def test_a_server_with_no_pack_becomes_a_build_your_own_pack(admin, mr):
    sid = create(admin, type="FABRIC", version=MC, loader_version="0.17.2")
    assert admin.c.get(f"/api/servers/{sid}").json()["settings"]["pack_source"] == "none"
    put(jars(admin, sid), "aaaaaa-2.jar")
    pv = admin.c.get(f"/api/servers/{sid}/pack/adopt/preview").json()
    assert pv["available"] and pv["recognised"] == 1
    assert admin.c.post(f"/api/servers/{sid}/pack/adopt", json={"digest": pv["digest"]}).status_code == 200
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert s["pack_source"] == "custom" and s["pack_label"] and [m["slug"] for m in s["custom_mods"]] == ["fabric-api"]


def test_unsupported_servers_get_a_reason_not_a_failure(admin, mr):
    vanilla = create(admin, "plain", type="VANILLA")
    pv = admin.c.get(f"/api/servers/{vanilla}/pack/adopt/preview")
    assert pv.status_code == 200 and pv.json()["available"] is False and "Fabric, Quilt, NeoForge or Forge" in pv.json()["reason"]
    assert admin.c.post(f"/api/servers/{vanilla}/pack/adopt", json={"digest": "a" * 32}).status_code == 409
    follows = pack_server(admin, sub="follows")
    db = admin.app.state.db
    row = json.loads(db.one("SELECT settings FROM servers WHERE id=?", (follows,))["settings"])
    row.update(pack_source="modrinth", modrinth_project="abc", modrinth_version="def")
    db.x("UPDATE servers SET settings=? WHERE id=?", (json.dumps(row), follows))
    pv = admin.c.get(f"/api/servers/{follows}/pack/adopt/preview").json()
    assert pv["available"] is False and "published modpack" in pv["reason"]
    r = admin.c.post(f"/api/servers/{follows}/pack/adopt", json={"digest": "a" * 32})
    assert r.status_code == 409 and "published modpack" in r.text
    assert admin.c.get(f"/api/servers/{follows}/pack").json()["adopt"]["available"] is False


def test_modrinth_down_is_cant_check_right_now(admin, mr):
    sid = pack_server(admin)
    put(jars(admin, sid), "aaaaaa-2.jar")
    mr.down = True
    pv = admin.c.get(f"/api/servers/{sid}/pack/adopt/preview")
    assert pv.status_code == 200
    body = pv.json()
    assert body["checked"] is False and "Can't check these right now" in body["error"] and body["found"] == 1 and body["digest"] == ""
    r = admin.c.post(f"/api/servers/{sid}/pack/adopt", json={"digest": "a" * 32})
    assert r.status_code == 502 and "Nothing was changed" in r.text
    assert admin.c.get(f"/api/servers/{sid}/pack").json()["mods"] == []


def test_the_pack_view_offers_the_flow_while_unmanaged_jars_still_count_as_stale_only_until_decided(admin, mr):
    sid = pack_server(admin)
    put(jars(admin, sid), "aaaaaa-2.jar")
    put(jars(admin, sid), "handmade.jar")
    view = admin.c.get(f"/api/servers/{sid}/pack").json()
    assert view["adopt"] == {"available": True, "reason": "", "jars": 2} and sorted(view["stale"]) == ["aaaaaa-2.jar", "handmade.jar"]
    digest = admin.c.get(f"/api/servers/{sid}/pack/adopt/preview").json()["digest"]
    admin.c.post(f"/api/servers/{sid}/pack/adopt", json={"digest": digest})
    view = admin.c.get(f"/api/servers/{sid}/pack").json()
    assert view["stale"] == [] and view["unmanaged"] == ["handmade.jar"]
    put(jars(admin, sid), "another.jar")
    assert admin.c.get(f"/api/servers/{sid}/pack").json()["stale"] == ["another.jar"]          # a NEW stray still warns


def test_an_identical_copy_keeps_showing_as_an_old_mod_file_after_adopting(admin, mr):
    sid = pack_server(admin)
    put(jars(admin, sid), "aaaaaa-2.jar")
    put(jars(admin, sid), "zz-copy.jar", b"aaaaaa-2.jar")
    digest = admin.c.get(f"/api/servers/{sid}/pack/adopt/preview").json()["digest"]
    out = admin.c.post(f"/api/servers/{sid}/pack/adopt", json={"digest": digest}).json()
    assert out["unmanaged"] == [] and out["stale"] == ["zz-copy.jar"]


def test_a_pack_edit_in_the_middle_makes_adopt_ask_again(admin, mr, monkeypatch):
    sid = pack_server(admin)
    put(jars(admin, sid), "aaaaaa-2.jar")
    digest = admin.c.get(f"/api/servers/{sid}/pack/adopt/preview").json()["digest"]
    real = adopt.scan

    def scan_then_edit(s, **kw):
        plan = real(s, **kw)
        assert admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"}).status_code == 200      # someone else edits the pack
        return plan
    monkeypatch.setattr(adopt, "scan", scan_then_edit)
    r = admin.c.post(f"/api/servers/{sid}/pack/adopt", json={"digest": digest})
    assert r.status_code == 409 and "changed while checking" in r.text
    assert [m["slug"] for m in admin.c.get(f"/api/servers/{sid}/pack").json()["mods"]] == ["lithium"]


def test_the_routes_need_an_admin_session(admin, mr):
    sid = pack_server(admin)
    admin.c.post("/api/logout")
    assert admin.c.get(f"/api/servers/{sid}/pack/adopt/preview").status_code == 401
    assert admin.c.post(f"/api/servers/{sid}/pack/adopt", json={"digest": "a" * 32}).status_code == 401


# ---- routes (managers) -------------------------------------------------------------------------
def test_a_manager_can_preview_and_adopt_but_a_player_cannot(admin, mr):
    from test_access import new_player, prove
    from test_join_proof import assign
    from test_managers import make_manager
    sid = pack_server(admin)
    put(jars(admin, sid), "aaaaaa-2.jar")
    put(jars(admin, sid), "handmade.jar")
    pid, pc = new_player(admin, mc="JoshMC")
    assign(admin, pid, sid)
    prove(admin, sid, pid)
    p = f"/api/play/{sid}/manage/pack/adopt"
    assert pc.get(f"{p}/preview").status_code == 403 and pc.post(p, json={"digest": "a" * 32}).status_code == 403
    assert make_manager(admin, pid, sid).status_code == 200
    pv = pc.get(f"{p}/preview")
    assert pv.status_code == 200 and pv.json()["recognised"] == 1
    r = pc.post(p, json={"digest": pv.json()["digest"]})
    assert r.status_code == 200 and r.json()["adopted"] == ["Fabric API"]
    assert admin.c.get(f"/api/servers/{sid}/history").json()[0]["actor"].endswith("(manager)")
    assert pc.post(p, json={"digest": "bad"}).status_code == 422
    assert pc.get(f"/api/play/{sid}/manage").json()["settings"]["adopt"] == {"available": True, "reason": ""}


def test_a_manager_of_an_unsupported_server_is_told_why(admin, mr):
    from test_access import new_player, prove
    from test_join_proof import assign
    from test_managers import make_manager
    sid = create(admin, type="VANILLA")
    pid, pc = new_player(admin, mc="JoshMC")
    assign(admin, pid, sid)
    prove(admin, sid, pid)
    make_manager(admin, pid, sid)
    pv = pc.get(f"/api/play/{sid}/manage/pack/adopt/preview").json()
    assert pv["available"] is False and pv["reason"]
    assert pc.post(f"/api/play/{sid}/manage/pack/adopt", json={"digest": "a" * 32}).status_code == 409
    assert pc.get(f"/api/play/{sid}/manage").json()["settings"]["adopt"]["available"] is False


# ---- the pages -----------------------------------------------------------------------------------
@pytest.mark.parametrize("script", ["adopt_ui_smoke.cjs"])
def test_adopt_ui_smoke(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parents[1]
    r = subprocess.run([node, str(root / "tests" / script), str(root / "mudhut/static/app.js"), str(root / "mudhut/static/play.js")],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stdout + r.stderr
