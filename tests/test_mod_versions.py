"""Choosing an exact version of a mod (betas and alphas too), keeping it there across
updates, and what that does to dependencies. Mirrors the Biomes O' Plenty case: the release
is 18, the world needs the beta 19, and the beta also needs GlitchCore."""
import pytest

from mudhut import cfmods, dependencies, mods, updates
from mudhut.models import ServerSettings
from test_cfmods import FakeCF, file as cf_file
from test_custom_pack import MC, FakeModrinth, pack_server, ver


class BopModrinth(FakeModrinth):
    def __init__(self):
        super().__init__()
        for pid, slug, title in [("DDDDDD", "biomesoplenty", "Biomes O' Plenty"), ("EEEEEE", "glitchcore", "GlitchCore"),
                                 ("FFFFFF", "terrablender", "TerraBlender"), ("HHHHHH", "oldlib", "Old Lib")]:
            self.projects[pid] = {"id": pid, "slug": slug, "title": title, "project_type": "mod",
                                  "client_side": "required", "server_side": "required"}
        self.versions["DDDDDD"] = [ver("DDDDDD", 19, channel="beta", deps=["FFFFFF", "EEEEEE"]),
                                   ver("DDDDDD", 18, deps=["FFFFFF", "HHHHHH"])]
        self.versions["EEEEEE"] = [ver("EEEEEE", 1)]
        self.versions["FFFFFF"] = [ver("FFFFFF", 7, channel="beta")]          # a beta-only dependency
        self.versions["HHHHHH"] = [ver("HHHHHH", 1)]

    def __call__(self, path, params=None):
        if path.startswith("/version/"):
            for pid, vs in self.versions.items():
                for v in vs:
                    if v["id"] == path.rsplit("/", 1)[1]:
                        return {**v, "project_id": pid}
            raise mods.ModError("not found on Modrinth")
        out = super().__call__(path, params)
        if path == "/search":
            for h in out["hits"]:
                h.update({k: self.projects[h["project_id"]][k] for k in ("author", "downloads") if k in self.projects[h["project_id"]]})
        return out


@pytest.fixture
def mr(monkeypatch):
    fake = BopModrinth()
    monkeypatch.setattr(mods, "_get", fake)
    return fake


BETA, RELEASE = "DDDDV019x", "DDDDV018x"


def by_slug(items):
    return {m.slug: m for m in items}


def test_a_chosen_beta_is_pinned_and_brings_its_dependencies(mr):
    new, added = mods.add([], "biomesoplenty", MC, "FABRIC", version_id=BETA)
    assert added == ["Biomes O' Plenty", "TerraBlender", "GlitchCore"]
    m = by_slug(new)
    assert m["biomesoplenty"].version_number == "19.0" and m["biomesoplenty"].channel == "beta"
    assert m["biomesoplenty"].pinned and not m["glitchcore"].pinned
    assert m["glitchcore"].auto and m["glitchcore"].required_by == ["DDDDDD"]
    assert m["terrablender"].channel == "beta"          # nothing else exists, so the beta is used


def test_the_default_add_is_not_pinned_and_picks_the_release(mr):
    new, _ = mods.add([], "biomesoplenty", MC, "FABRIC")
    bop = by_slug(new)["biomesoplenty"]
    assert bop.version_number == "18.0" and not bop.pinned


def test_a_version_of_another_mod_or_another_game_version_is_refused(mr):
    with pytest.raises(mods.ModError, match="different mod"):
        mods.add([], "biomesoplenty", MC, "FABRIC", version_id="EEEEV001x")
    mr.versions["DDDDDD"].append(ver("DDDDDD", 20, mc="1.0"))
    with pytest.raises(mods.ModError, match="not for Minecraft"):
        mods.add([], "biomesoplenty", MC, "FABRIC", version_id="DDDDV020x")


def test_versions_are_listed_with_channels(mr):
    listed = mods.versions_of("biomesoplenty", MC, "FABRIC")
    assert [(v["version_number"], v["channel"]) for v in listed] == [("19.0", "beta"), ("18.0", "release")]
    assert all(v["game_versions"] == [MC] for v in listed)


def test_update_all_does_not_move_a_pinned_mod(mr):
    new, _ = mods.add([], "biomesoplenty", MC, "FABRIC", version_id=BETA)
    mr.versions["EEEEEE"].insert(0, ver("EEEEEE", 2))
    out, report = mods.update_all(new, MC, "FABRIC")
    m = by_slug(out)
    assert m["biomesoplenty"].version_id == BETA and m["biomesoplenty"].pinned
    assert m["glitchcore"].version_number == "2.0"                      # unpinned neighbours still update
    assert [r["title"] for r in report] == ["GlitchCore"]


def test_the_updates_plan_leaves_a_pinned_mod_alone(mr):
    new, _ = mods.add([], "biomesoplenty", MC, "FABRIC", version_id=BETA)
    s = ServerSettings(name="t", subdomain="t", data_path="/tmp/t", type="FABRIC", version=MC, pack_source="custom", custom_mods=new)
    plan = updates.compute(s, loaders=lambda t, mc: [], update_mods=lambda ms, mc, t: mods.update_all(ms, mc, t),
                           want_loader=False)
    assert plan["mods"] == [] and not plan["has_changes"]


def test_a_pin_that_no_longer_fits_the_new_minecraft_version_is_replaced(mr):
    new, _ = mods.add([], "biomesoplenty", MC, "FABRIC", version_id=BETA)
    mr.versions["DDDDDD"].insert(0, ver("DDDDDD", 30, mc="27.1"))
    out, report = mods.update_all(new, "27.1", "FABRIC")
    bop = by_slug(out)["biomesoplenty"]
    assert bop.version_number == "30.0" and not bop.pinned


def test_changing_version_adds_new_dependencies_and_drops_the_ones_nothing_needs(mr):
    start, _ = mods.add([], "biomesoplenty", MC, "FABRIC")
    assert set(by_slug(start)) == {"biomesoplenty", "terrablender", "oldlib"}
    new, added = mods.change_version(start, "DDDDDD", BETA, MC, "FABRIC")
    m = by_slug(new)
    assert added == ["GlitchCore"] and set(m) == {"biomesoplenty", "terrablender", "glitchcore"}
    assert m["biomesoplenty"].pinned and m["biomesoplenty"].version_number == "19.0" and not m["biomesoplenty"].auto
    assert m["terrablender"].required_by == ["DDDDDD"]
    back, added = mods.change_version(new, "biomesoplenty", RELEASE, MC, "FABRIC")      # by slug, and back again
    assert set(by_slug(back)) == {"biomesoplenty", "terrablender", "oldlib"} and added == ["Old Lib"]


def test_a_mod_someone_else_needs_is_kept_when_the_owner_changes_version(mr):
    start, _ = mods.add([], "biomesoplenty", MC, "FABRIC")
    start, _ = mods.add(start, "minimap", MC, "FABRIC")                    # needs fabric-api, unrelated
    mr.versions["CCCCCC"][0]["dependencies"].append({"project_id": "HHHHHH", "dependency_type": "required"})
    start, _ = mods.add([m for m in start if m.slug != "minimap"], "minimap", MC, "FABRIC")
    new, _ = mods.change_version(start, "DDDDDD", BETA, MC, "FABRIC")
    old = by_slug(new)["oldlib"]
    assert sorted(old.required_by) == ["CCCCCC"]


def test_unpinning_lets_updates_move_it_again(mr):
    new, _ = mods.add([], "biomesoplenty", MC, "FABRIC", version_id=RELEASE)
    mr.versions["DDDDDD"].insert(0, ver("DDDDDD", 21))
    assert by_slug(mods.update_all(new, MC, "FABRIC")[0])["biomesoplenty"].version_number == "18.0"
    loose = mods.set_pinned(new, "DDDDDD", False)
    assert by_slug(mods.update_all(loose, MC, "FABRIC")[0])["biomesoplenty"].version_number == "21.0"
    with pytest.raises(mods.ModError):
        mods.set_pinned(new, "nope", True)


def test_a_beta_terrablender_with_glitchcore_has_no_problems(mr):
    new, _ = mods.add([], "biomesoplenty", MC, "FABRIC", version_id=BETA)
    assert mods.problems(new, MC, "FABRIC", "0.17.2") == []
    # a dependency that names an exact file is satisfied by that file even when it is a beta
    pinned = [m.model_copy(update={"dependencies": [{**d, "version_id": "FFFFV007x"} if d["project_id"] == "FFFFFF" else d for d in m.dependencies]})
              if m.slug == "biomesoplenty" else m for m in new]
    assert dependencies.problems(pinned, MC, "FABRIC") == []


def test_reconcile_never_moves_a_pinned_mod(mr):
    new, _ = mods.add([], "biomesoplenty", MC, "FABRIC", version_id=BETA)
    # BoP asks for GlitchCore file 1 exactly, but the pack has the pinned GlitchCore 2: the conflict stays visible
    mr.versions["EEEEEE"].insert(0, ver("EEEEEE", 2))
    new = [m.model_copy(update={"dependencies": [{**d, "version_id": "EEEEV001x"} if d["project_id"] == "EEEEEE" else d
                                                 for d in m.dependencies]}) if m.slug == "biomesoplenty" else m for m in new]
    glitch = next(m for m in new if m.slug == "glitchcore")
    moved, _ = mods.resolve("EEEEEE", MC, "FABRIC", version_id="EEEEV002x")
    new = [moved.model_copy(update={"auto": True, "required_by": glitch.required_by, "pinned": True}) if m is glitch else m for m in new]

    def get(path, params=None):
        return mr(path, params)

    class Cache:
        def metadata(self, mod):
            return {}
    done = dependencies.reconcile(new, MC, "FABRIC", cache=Cache(), get=get, resolve=mods.resolve, add=mods.add)
    assert by_slug(done)["glitchcore"].version_number == "2.0"


# ---- through the HTTP routes ------------------------------------------------------------
def test_routes_choose_a_beta_preview_it_and_updates_keep_it(admin, mr):
    sid = pack_server(admin)
    r = admin.c.get(f"/api/servers/{sid}/pack/mods/biomesoplenty/versions")
    assert r.status_code == 200 and not r.json()["in_pack"]
    assert [(v["version_number"], v["channel"]) for v in r.json()["versions"]] == [("19.0", "beta"), ("18.0", "release")]
    r = admin.c.get(f"/api/servers/{sid}/pack/mods/biomesoplenty/preview", params={"version": BETA})
    assert r.status_code == 200 and r.json()["channel"] == "beta" and r.json()["added"] == ["TerraBlender", "GlitchCore"]
    assert admin.c.get(f"/api/servers/{sid}").json()["settings"]["custom_mods"] == []        # a preview saves nothing

    r = admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "biomesoplenty", "version_id": BETA})
    assert r.status_code == 200, r.text
    assert r.json()["added"] == ["Biomes O' Plenty", "TerraBlender", "GlitchCore"]
    by = {m["slug"]: m for m in r.json()["mods"]}
    assert by["biomesoplenty"]["pinned"] and by["biomesoplenty"]["version_number"] == "19.0"
    assert by["glitchcore"]["auto"]

    mr.versions["DDDDDD"].insert(0, ver("DDDDDD", 20))
    r = admin.c.post(f"/api/servers/{sid}/pack/update")
    assert r.status_code == 200 and r.json()["kept"] == ["Biomes O' Plenty"]
    assert {m["slug"]: m for m in r.json()["mods"]}["biomesoplenty"]["version_number"] == "19.0"
    versions = admin.c.get(f"/api/servers/{sid}/pack/mods/DDDDDD/versions").json()
    assert versions["in_pack"] and versions["pinned"] and versions["current"] == BETA
    assert [v["current"] for v in versions["versions"]] == [False, True, False]

    r = admin.c.post(f"/api/servers/{sid}/pack/mods/DDDDDD/pin", json={"pinned": False})
    assert r.status_code == 200 and not {m["slug"]: m for m in r.json()["mods"]}["biomesoplenty"]["pinned"]
    r = admin.c.post(f"/api/servers/{sid}/pack/update")
    assert {m["slug"]: m for m in r.json()["mods"]}["biomesoplenty"]["version_number"] == "20.0"
    hist = [h["action"] for h in admin.c.get(f"/api/servers/{sid}/history").json()]
    assert "mod pin changed" in hist


def test_routes_change_the_version_of_a_mod_already_in_the_pack(admin, mr):
    sid = pack_server(admin)
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "biomesoplenty"})
    r = admin.c.get(f"/api/servers/{sid}/pack/mods/DDDDDD/preview", params={"version": BETA})
    assert r.json()["added"] == ["GlitchCore"] and r.json()["removed"] == ["Old Lib"]
    r = admin.c.post(f"/api/servers/{sid}/pack/mods/DDDDDD/version", json={"version_id": BETA})
    assert r.status_code == 200, r.text
    by = {m["slug"]: m for m in r.json()["mods"]}
    assert by["biomesoplenty"]["version_number"] == "19.0" and by["biomesoplenty"]["pinned"] and "oldlib" not in by
    assert r.json()["added"] == ["GlitchCore"] and r.json()["removed"] == ["Old Lib"]
    assert admin.c.post(f"/api/servers/{sid}/pack/mods/ZZZZZZ/version", json={"version_id": BETA}).status_code == 404
    assert admin.c.post(f"/api/servers/{sid}/pack/mods/DDDDDD/version", json={"version_id": "EEEEV001x"}).status_code == 400
    assert admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "biomesoplenty", "version_id": "no!"}).status_code == 422
    hist = [h["action"] for h in admin.c.get(f"/api/servers/{sid}/history").json()]
    assert "mod version changed" in hist


# ---- CurseForge ---------------------------------------------------------------------------
@pytest.fixture
def cf(monkeypatch):
    fake = FakeCF()
    monkeypatch.setattr(cfmods, "_get", fake)
    return fake


def test_a_curseforge_file_pin_survives_updates(cf):
    items, _ = cfmods.add([], "111111", "1.21.1", "FORGE", "fake", "1001")
    main = next(m for m in items if m.cf_project_id == 111111)
    assert main.pinned and main.cf_file_id == 1001
    cf.fs[111111].append(cf_file(111111, 1005))
    updated, report = cfmods.update_all(items, "1.21.1", "FORGE", "fake")
    assert next(m for m in updated if m.cf_project_id == 111111).cf_file_id == 1001 and report == []
    loose = [m.model_copy(update={"pinned": False}) for m in items]
    updated, report = cfmods.update_all(loose, "1.21.1", "FORGE", "fake")
    assert updated[0].cf_file_id == 1005 and report[0]["to"] == "1005"


def test_a_pinned_curseforge_dependency_keeps_its_place_in_the_tree(cf):
    items, _ = cfmods.add([], "111111", "1.21.1", "FORGE", "fake")
    cf.fs[222222].append(cf_file(222222, 2002, blocked=True))
    items, _ = cfmods.change_file(items, "cf-222222", "2001", "1.21.1", "FORGE", "fake")
    dep = next(m for m in items if m.cf_project_id == 222222)
    assert dep.pinned and dep.auto and dep.required_by == ["cf-111111"]
    updated, _ = cfmods.update_all(items, "1.21.1", "FORGE", "fake")
    dep = next(m for m in updated if m.cf_project_id == 222222)
    assert dep.cf_file_id == 2001 and dep.auto and dep.required_by == ["cf-111111"]


def test_changing_a_curseforge_file_keeps_the_admins_choices(cf):
    items, _ = cfmods.add([], "111111", "1.21.1", "FORGE", "fake")
    items = [m.model_copy(update={"server": "unsupported"}) if m.cf_project_id == 111111 else m for m in items]
    new, added = cfmods.change_file(items, "cf-111111", "1001", "1.21.1", "FORGE", "fake")
    main = next(m for m in new if m.cf_project_id == 111111)
    assert main.cf_file_id == 1001 and main.pinned and main.server == "unsupported"
    assert [m.cf_project_id for m in new] == [111111]          # file 1001 needs nothing, so the old dependency goes
    assert [v["channel"] for v in cfmods.versions_of("111111", "1.21.1", "FORGE", "fake")] == ["alpha"[:0] or "beta", "release", "release"]
    with pytest.raises(mods.ModError):
        cfmods.change_file(items, "cf-999999", "1001", "1.21.1", "FORGE", "fake")


def test_a_manager_can_choose_a_version_through_the_manager_routes(admin, mr):
    from test_access import new_player, prove
    from test_join_proof import assign
    from test_managers import make_manager
    sid = pack_server(admin)
    pid, pc = new_player(admin, mc='JoshMC')
    assign(admin, pid, sid)
    prove(admin, sid, pid)
    p = f'/api/play/{sid}/manage/pack'
    assert pc.get(f'{p}/mods/biomesoplenty/versions').status_code == 403            # not a manager yet
    assert pc.post(f'{p}/mods/DDDDDD/pin', json={'pinned': True}).status_code == 403
    assert make_manager(admin, pid, sid).status_code == 200
    assert [v['channel'] for v in pc.get(f'{p}/mods/biomesoplenty/versions').json()['versions']] == ['beta', 'release']
    assert pc.get(f'{p}/mods/biomesoplenty/preview', params={'version': BETA}).json()['added'] == ['TerraBlender', 'GlitchCore']
    r = pc.post(f'{p}/mods', json={'project': 'biomesoplenty', 'version_id': RELEASE})
    assert r.status_code == 200, r.text
    r = pc.post(f'{p}/mods/DDDDDD/version', json={'version_id': BETA})
    assert r.status_code == 200 and {m['slug']: m for m in r.json()['mods']}['biomesoplenty']['channel'] == 'beta'
    r = pc.post(f'{p}/mods/DDDDDD/pin', json={'pinned': False})
    assert r.status_code == 200 and not {m['slug']: m for m in r.json()['mods']}['biomesoplenty']['pinned']
    assert pc.post(f'{p}/mods/DDDDDD/version', json={'version_id': 'x'}).status_code == 422


def test_version_panel_ui_smoke():
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which('node')
    if not node:
        pytest.skip('Optional Node UI smoke runner is not installed')
    root = Path(__file__).resolve().parents[1]
    r = subprocess.run([node, str(root / 'tests/mod_version_ui_smoke.cjs'), str(root / 'mudhut/static/app.js')],
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_pinned_curseforge_dependency_beats_the_copy_pulled_in_by_its_owner(cf):
    # the owner is pinned too and is re-added first: its dependency arrives at the newest file, then the pin must win
    cf.fs[222222] = [cf_file(222222, 2001), cf_file(222222, 2002)]
    items, _ = cfmods.add([], "111111", "1.21.1", "FORGE", "fake", "1002")
    items, _ = cfmods.change_file(items, "cf-222222", "2001", "1.21.1", "FORGE", "fake")
    assert next(m for m in items if m.cf_project_id == 222222).cf_file_id == 2001
    updated, report = cfmods.update_all(items, "1.21.1", "FORGE", "fake")
    dep = next(m for m in updated if m.cf_project_id == 222222)
    assert dep.cf_file_id == 2001 and dep.pinned and dep.auto and dep.required_by == ["cf-111111"] and report == []


def test_a_pinned_curseforge_file_that_cannot_be_resolved_is_reported_not_fatal(cf, monkeypatch):
    from mudhut import packs
    items, _ = cfmods.add([], "111111", "1.21.1", "FORGE", "fake", "1001")
    cf.fs[111111].append(cf_file(111111, 1005))

    def gone(path, key="k", params=None):
        if path.endswith("/files/1001"):
            raise packs.PackError("CurseForge said HTTP 404")             # the author removed the file
        return cf(path, key, params)
    monkeypatch.setattr(cfmods, "_get", gone)
    updated, report = cfmods.update_all(items, "1.21.1", "FORGE", "fake")
    assert [m.cf_file_id for m in updated] == [1001]
    assert report and report[0]["error"] and report[0]["to"] is None


def test_the_chosen_minecraft_version_is_always_kept_in_the_stored_list(mr):
    mr.versions["DDDDDD"][0]["game_versions"] = [f"1.19.{i}" for i in range(60)] + [MC]
    new, _ = mods.add([], "biomesoplenty", MC, "FABRIC", version_id=BETA)
    bop = by_slug(new)["biomesoplenty"]
    assert bop.game_versions[0] == MC and len(bop.game_versions) == 40
    assert mods.keeps_pin(bop, MC, "FABRIC")


# ---- search results: author, downloads, exact title first ---------------------------------
def test_modrinth_search_shows_author_and_downloads_and_puts_exact_titles_first(monkeypatch):
    hits = [{"project_id": "AAAAAA", "slug": "clumps-extra", "title": "Clumps Extra", "author": "someone", "downloads": 10},
            {"project_id": "BBBBBB", "slug": "clumps", "title": "Clumps", "author": "jaredlll08", "downloads": 43000000},
            {"project_id": "CCCCCC", "slug": "clumps-fork", "title": " clumps ", "author": "fork-author", "downloads": 5},
            {"project_id": "DDDDDD", "slug": "other", "title": "Other"}]
    out = mods.search("Clumps", MC, "FABRIC", get=lambda path, params=None: {"hits": hits})
    assert [h["id"] for h in out] == ["BBBBBB", "CCCCCC", "AAAAAA", "DDDDDD"]      # exact titles first, then the site's order
    assert (out[0]["author"], out[0]["downloads"]) == ("jaredlll08", 43000000)
    assert (out[3]["author"], out[3]["downloads"]) == ("", 0)                        # missing fields are harmless


def test_curseforge_search_shows_authors_and_downloads_and_exact_titles_first(cf):
    cf.ps[333333] = {"id": 333333, "slug": "clumps", "name": "Clumps", "allowModDistribution": True, "downloadCount": 2500000,
                     "authors": [{"name": "jaredlll08"}, {"name": "second"}, {"name": "third"}]}
    out = cfmods.search("clumps", "1.21.1", "FORGE", "fake")
    assert out[0]["title"] == "Clumps" and out[0]["author"] == "jaredlll08, second" and out[0]["downloads"] == 2500000
    assert out[1]["author"] == "" and out[1]["downloads"] == 0


def test_the_search_route_passes_author_and_downloads_through(admin, mr):
    mr.projects["BBBBBB"].update(author="jaredlll08", downloads=43000000)
    sid = pack_server(admin)
    hits = admin.c.get(f"/api/servers/{sid}/pack/search", params={"q": "lithium"}).json()
    assert [(h["author"], h["downloads"]) for h in hits if h["slug"] == "lithium"] == [("jaredlll08", 43000000)]
