"""0.53 personal extras: a player searches Modrinth for their own mods, shaders and resource packs, keeps them on their
account, and gets them in their own download. The routes, the limits, the keeping-current rules and what staff can see."""
import io
import json
import time
import zipfile

import pytest

from conftest import wait_job
from mudhut import mods
from personal_helpers import PersonalFake, add_own, pm, switch, world, anon     # noqa: F401  (pm is a fixture)
from test_community import player
from test_custom_pack import MC, ver
from test_extras import add as admin_offers, ready


def index_of(data):
    return json.loads(zipfile.ZipFile(io.BytesIO(data)).read("modrinth.index.json"))


def paths(data):
    return sorted(f["path"] for f in index_of(data)["files"])


def mine(josh, sid):
    r = josh.get(f"/api/play/{sid}/mine")
    assert r.status_code == 200, r.text
    return r.json()


def age(admin, pid, sid, project=None, hours=48):
    q = "UPDATE player_extras SET checked_at=? WHERE player_id=? AND server_id=?"
    args = [time.time() - hours * 3600, pid, sid]
    if project:
        q += " AND project_id=?"
        args.append(project)
    admin.app.state.db.x(q, tuple(args))


def history(admin, sid):
    return [(r["actor"], r["action"], json.loads(r["detail"])) for r in admin.app.state.db.q(
        "SELECT actor, action, detail FROM history WHERE server_id=? ORDER BY id", (sid,))]


# ---- the switch and its limits are per world --------------------------------------------------------------
def test_the_switch_is_off_by_default_with_limits_of_20_and_250_mb(admin, pm):
    sid = ready(admin, pm)
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert (s["player_extras"], s["player_extras_max"], s["player_extras_mb"]) == (False, 20, 250)


def test_with_the_switch_off_nothing_works_and_the_page_says_so(admin, pm):
    sid, pid, josh = world(admin, pm, on=False)
    for call in (lambda: josh.get(f"/api/play/{sid}/mine"), lambda: josh.get(f"/api/play/{sid}/mine/search", params={"q": "map"}),
                 lambda: add_own(josh, sid, "minimap"), lambda: josh.post(f"/api/play/{sid}/mine/link"),
                 lambda: josh.get(f"/api/play/{sid}/mine.mrpack"), lambda: josh.put(f"/api/play/{sid}/mine/ticks", json={"ids": []})):
        assert call().status_code == 403
    state = josh.get("/api/play/state").json()["servers"][0]
    assert state["personal_extras"] is False


def test_the_state_tells_the_setup_page_when_the_world_offers_it(admin, pm):
    sid, pid, josh = world(admin, pm)
    st = josh.get("/api/play/state").json()["servers"][0]
    assert st["personal_extras"] is True


def test_the_switch_and_limits_are_mudhut_only_settings_that_need_no_apply(admin, pm):
    sid = ready(admin, pm)
    switch(admin, sid, True, player_extras_max=5, player_extras_mb=100)
    assert not [x for x in admin.c.get(f"/api/servers/{sid}").json().get("pending", []) if x.startswith("player_extras")]
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert (s["player_extras"], s["player_extras_max"], s["player_extras_mb"]) == (True, 5, 100)
    for bad in ({"player_extras_max": 0}, {"player_extras_max": 101}, {"player_extras_mb": 0}, {"player_extras_mb": 5001}):
        assert admin.c.put(f"/api/servers/{sid}", json={**s, **bad}).status_code == 422


def test_a_world_without_a_custom_pack_offers_client_extras_when_switched_on(admin, pm):
    from test_api import create
    sid = create(admin, "plain")
    pid, josh = player(admin, sid)
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    admin.c.put(f"/api/servers/{sid}", json={**s, "player_extras": True})
    result = josh.get(f"/api/play/{sid}/mine")
    assert result.status_code == 200
    assert result.json()['client']['download'] == 'zip'


# ---- who can reach it ----------------------------------------------------------------------------------------
def test_a_player_not_given_the_world_gets_the_same_answer_as_for_a_world_that_does_not_exist(admin, pm):
    sid, pid, josh = world(admin, pm)
    _, other = player(admin, None, name="Out", mc="OutMC", username="out")
    real = [other.get(f"/api/play/{sid}/mine"), other.get(f"/api/play/{sid}/mine/search", params={"q": "mi"}),
            add_own(other, sid, "minimap"), other.post(f"/api/play/{sid}/mine/link"), other.get(f"/api/play/{sid}/mine.mrpack")]
    ghost = [other.get("/api/play/nowhere/mine"), other.get("/api/play/nowhere/mine/search", params={"q": "mi"}),
             add_own(other, "nowhere", "minimap"), other.post("/api/play/nowhere/mine/link"), other.get("/api/play/nowhere/mine.mrpack")]
    assert [(r.status_code, r.json()) for r in real] == [(r.status_code, r.json()) for r in ghost]
    assert all(r.status_code == 404 for r in real)


def test_nobody_signed_out_can_use_any_of_it(admin, pm):
    sid, pid, josh = world(admin, pm)
    nobody = anon(admin)
    for r in (nobody.get(f"/api/play/{sid}/mine"), nobody.get(f"/api/play/{sid}/mine.mrpack"), nobody.post(f"/api/play/{sid}/mine/link"),
              add_own(nobody, sid, "minimap")):
        assert r.status_code == 401


def test_the_admin_preview_has_no_account_to_keep_extras_on(admin, pm):
    sid, pid, josh = world(admin, pm)
    assert admin.c.get(f"/api/play/{sid}/mine").status_code == 400


# ---- searching -------------------------------------------------------------------------------------------------
def test_search_marks_what_is_in_the_pack_and_what_is_refused_or_unclear(admin, pm):
    sid, pid, josh = world(admin, pm)
    hits = {h["slug"]: h for h in josh.get(f"/api/play/{sid}/mine/search", params={"q": "mi", "kind": "mod"}).json()["results"]}
    assert hits["lithium"]["in_pack"] is True and hits["lithium"]["verdict"] == "ok"      # the pack has it already
    assert hits["minimap"]["verdict"] == "ok" and hits["minimap"]["in_pack"] is False
    assert hits["bigcontent"]["verdict"] == "refuse" and "server" in hits["bigcontent"]["why"]
    assert hits["mystery"]["verdict"] == "unclear" and "stop you joining" in hits["mystery"]["why"]
    assert hits["weird"]["verdict"] == "unclear"


def test_search_covers_shader_packs_and_resource_packs_too(admin, pm):
    sid, pid, josh = world(admin, pm)
    shaders = josh.get(f"/api/play/{sid}/mine/search", params={"q": "co", "kind": "shader"}).json()["results"]
    packs = josh.get(f"/api/play/{sid}/mine/search", params={"q": "fa", "kind": "resourcepack"}).json()["results"]
    assert [h["slug"] for h in shaders] == ["complementary"] and [h["slug"] for h in packs] == ["faithful"]
    assert shaders[0]["verdict"] == "ok" and packs[0]["verdict"] == "ok"


def test_search_asks_modrinth_for_the_worlds_version_and_loader_only(admin, pm, monkeypatch):
    sid, pid, josh = world(admin, pm)
    seen = []

    def spy(path, params=None):
        seen.append((path, params))
        return pm(path, params)
    monkeypatch.setattr(mods, "_get", spy)
    josh.get(f"/api/play/{sid}/mine/search", params={"q": "mini", "kind": "mod"})
    call = next(p for path, p in seen if path == "/search")
    facets = json.loads(call["facets"])
    assert [f"versions:{MC}"] in facets and ["categories:fabric"] in facets
    assert "josh" not in json.dumps(call).lower()                                # nothing about the player goes out


def test_search_is_limited_per_player(admin, pm):
    sid, pid, josh = world(admin, pm)
    admin.app.state.personal_search_limit.n = 3
    codes = [josh.get(f"/api/play/{sid}/mine/search", params={"q": "mi"}).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]
    _, sam = player(admin, sid, name="Sam", mc="SamMC", username="sam")
    assert sam.get(f"/api/play/{sid}/mine/search", params={"q": "mi"}).status_code == 200      # one player's searches never block another


def test_search_words_are_not_stored_anywhere(admin, pm):
    sid, pid, josh = world(admin, pm)
    josh.get(f"/api/play/{sid}/mine/search", params={"q": "secretwordzzz"})
    db = admin.app.state.db
    for table in ("history", "meta", "player_extras", "jobs"):
        assert "secretwordzzz" not in json.dumps([dict(r) for r in db.q(f"SELECT * FROM {table}")], default=str)


# ---- adding ----------------------------------------------------------------------------------------------------
def test_adding_a_mod_brings_what_it_needs_and_lists_it_under_yours(admin, pm):
    sid, pid, josh = world(admin, pm)
    r = add_own(josh, sid, "minimap")
    assert r.status_code == 200, r.text
    assert r.json()["added"] == "Minimap" and r.json()["needs"] == ["Fabric API"] and r.json()["warn"] == ""
    m = mine(josh, sid)
    assert [(i["title"], i["kind"], i["source"], i["state"]) for i in m["items"]] == [("Minimap", "mod", "own", "ready")]
    assert m["items"][0]["needs"] == ["Fabric API"] and m["used"] == 1 and m["bytes"] > 0
    assert (m["max"], m["mb"]) == (20, 250)


def test_adding_a_shader_pack_and_a_resource_pack(admin, pm):
    sid, pid, josh = world(admin, pm)
    assert add_own(josh, sid, "complementary", "shader").status_code == 200
    assert add_own(josh, sid, "faithful", "resourcepack").status_code == 200
    got = {(i["title"], i["kind"]) for i in mine(josh, sid)["items"]}
    assert got == {("Complementary Shaders", "shader"), ("Faithful", "resourcepack")}
    assert add_own(josh, sid, "minimap", "shader").status_code == 400                    # a mod is not a shader pack


def test_the_same_extra_cannot_be_added_twice_and_what_the_pack_has_is_refused(admin, pm):
    sid, pid, josh = world(admin, pm)
    assert add_own(josh, sid, "minimap").status_code == 200
    again = add_own(josh, sid, "minimap")
    assert again.status_code == 409 and "already" in again.json()["detail"]
    inpack = add_own(josh, sid, "lithium")
    assert inpack.status_code == 409 and "already in the pack" in inpack.json()["detail"]


@pytest.mark.parametrize("slug,words", [("bigcontent", "needed on the server"), ("servertool", "only works on the server"),
                                        ("needsbig", "Big Content")])
def test_a_mod_the_server_needs_is_refused_in_plain_words_and_nothing_is_saved(admin, pm, slug, words):
    sid, pid, josh = world(admin, pm)
    r = add_own(josh, sid, slug)
    assert r.status_code == 400 and words in r.json()["detail"]
    assert mine(josh, sid)["items"] == []


@pytest.mark.parametrize("slug", ["mystery", "weird", "oldmod", "halfmod", "needsmystery"])
def test_an_unclear_mod_is_allowed_with_the_plain_warning(admin, pm, slug):
    sid, pid, josh = world(admin, pm)
    r = add_own(josh, sid, slug)
    assert r.status_code == 200, r.text
    assert "stop you joining" in r.json()["warn"]
    item = mine(josh, sid)["items"][0]
    assert "stop you joining" in item["warn"]


def test_a_clean_mod_gets_no_warning_and_a_missing_side_is_never_read_as_client_only(admin, pm):
    sid, pid, josh = world(admin, pm)
    assert add_own(josh, sid, "bothoptional").json()["warn"] == ""
    assert add_own(josh, sid, "halfmod").json()["warn"] != ""


def test_a_mod_that_is_not_on_modrinths_cdn_is_refused_before_anything_is_stored(admin, pm):
    sid, pid, josh = world(admin, pm)
    r = add_own(josh, sid, "sketchy")
    assert r.status_code == 400
    assert admin.app.state.db.q("SELECT * FROM player_extras") == []


def test_a_stored_row_pointing_elsewhere_is_ignored_in_every_download(admin, pm):
    sid, pid, josh = world(admin, pm)
    assert add_own(josh, sid, "minimap").status_code == 200
    db = admin.app.state.db
    row = db.one("SELECT resolved FROM player_extras WHERE project_id='CCCCCC'")
    forged = json.loads(row["resolved"])
    forged["files"][0]["url"] = "https://evil.example/minimap.jar"
    db.x("UPDATE player_extras SET resolved=? WHERE project_id='CCCCCC'", (json.dumps(forged),))
    got = josh.get(f"/api/play/{sid}/mine.mrpack")
    assert got.status_code == 200
    assert "evil.example" not in got.text and not any("cccccc" in p for p in paths(got.content))
    assert [i["state"] for i in mine(josh, sid)["items"]] == ["unusable"]


# ---- limits ---------------------------------------------------------------------------------------------------
def test_the_count_limit_is_the_worlds_setting(admin, pm):
    sid, pid, josh = world(admin, pm, player_extras_max=2)
    assert add_own(josh, sid, "minimap").status_code == 200
    assert add_own(josh, sid, "bothoptional").status_code == 200
    r = add_own(josh, sid, "faithful", "resourcepack")
    assert r.status_code == 409 and "2" in r.json()["detail"] and "extras" in r.json()["detail"]
    assert mine(josh, sid)["max"] == 2


def test_the_size_limit_is_the_worlds_setting_in_megabytes(admin, pm):
    sid, pid, josh = world(admin, pm)
    r = add_own(josh, sid, "hugemod")                                       # 300 MB, over the default 250
    assert r.status_code == 409 and "250 MB" in r.json()["detail"]
    switch(admin, sid, True, player_extras_mb=400)
    assert add_own(josh, sid, "hugemod").status_code == 200
    assert mine(josh, sid)["mb"] == 400


def test_limits_are_per_player(admin, pm):
    sid, pid, josh = world(admin, pm, player_extras_max=1)
    _, sam = player(admin, sid, name="Sam", mc="SamMC", username="sam")
    assert add_own(josh, sid, "minimap").status_code == 200
    assert add_own(sam, sid, "minimap").status_code == 200


# ---- removing -----------------------------------------------------------------------------------------------------
def test_removing_takes_away_what_it_needed(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    assert josh.delete(f"/api/play/{sid}/mine/CCCCCC").status_code == 200
    assert mine(josh, sid)["items"] == []
    assert josh.delete(f"/api/play/{sid}/mine/CCCCCC").status_code == 404


# ---- ticks of the admin's and suggested extras are saved to the account ------------------------------------------
def test_ticks_of_offered_extras_are_saved_on_the_account(admin, pm):
    sid, pid, josh = world(admin, pm)
    assert admin_offers(admin, sid, "RRRRRR", "resourcepack").status_code == 200
    assert admin_offers(admin, sid, "SSSSSS", "shader").status_code == 200
    r = josh.put(f"/api/play/{sid}/mine/ticks", json={"ids": ["RRRRRR"]})
    assert r.status_code == 200 and r.json()["ticks"] == ["RRRRRR"]
    from test_players import signed_in
    again = signed_in(admin)                                                  # a different device, a fresh sign-in
    assert again.get(f"/api/play/{sid}/mine").json()["ticks"] == ["RRRRRR"]
    josh.put(f"/api/play/{sid}/mine/ticks", json={"ids": []})
    assert mine(josh, sid)["ticks"] == []


def test_only_extras_that_are_offered_can_be_ticked(admin, pm):
    sid, pid, josh = world(admin, pm)
    assert josh.put(f"/api/play/{sid}/mine/ticks", json={"ids": ["RRRRRR"]}).status_code == 400    # nobody offered it
    assert josh.put(f"/api/play/{sid}/mine/ticks", json={"ids": ["not valid!"]}).status_code in (400, 422)


def test_ticks_count_towards_the_limits(admin, pm):
    sid, pid, josh = world(admin, pm, player_extras_max=1)
    admin_offers(admin, sid, "RRRRRR", "resourcepack")
    assert add_own(josh, sid, "minimap").status_code == 200
    assert josh.put(f"/api/play/{sid}/mine/ticks", json={"ids": ["RRRRRR"]}).status_code == 409


def test_an_extra_the_admin_stops_offering_drops_out_of_the_ticks(admin, pm):
    sid, pid, josh = world(admin, pm)
    admin_offers(admin, sid, "RRRRRR", "resourcepack")
    josh.put(f"/api/play/{sid}/mine/ticks", json={"ids": ["RRRRRR"]})
    assert admin.c.delete(f"/api/servers/{sid}/extras/RRRRRR").status_code == 200
    assert mine(josh, sid)["ticks"] == []


# ---- the signed-in download ------------------------------------------------------------------------------------------
def test_the_download_is_the_pack_plus_their_own_and_their_ticked_extras(admin, pm):
    sid, pid, josh = world(admin, pm)
    admin_offers(admin, sid, "RRRRRR", "resourcepack")
    add_own(josh, sid, "minimap")
    add_own(josh, sid, "complementary", "shader")
    josh.put(f"/api/play/{sid}/mine/ticks", json={"ids": ["RRRRRR"]})
    r = josh.get(f"/api/play/{sid}/mine.mrpack")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    got = paths(r.content)
    assert any(p.startswith("mods/bbbbbb") for p in got)                      # the pack's own mods are still there
    assert any(p.startswith("mods/cccccc") for p in got) and any(p.startswith("mods/aaaaaa") for p in got)
    assert any(p.startswith("shaderpacks/") for p in got) and any(p.startswith("resourcepacks/") for p in got)


def test_the_download_never_includes_another_players_extras(admin, pm):
    sid, pid, josh = world(admin, pm)
    _, sam = player(admin, sid, name="Sam", mc="SamMC", username="sam")
    add_own(josh, sid, "minimap")
    add_own(sam, sid, "bothoptional")
    mine_of = lambda c: paths(c.get(f"/api/play/{sid}/mine.mrpack").content)
    assert not any("optopt" in p for p in mine_of(josh)) and not any("cccccc" in p for p in mine_of(sam))
    assert [i["title"] for i in mine(sam, sid)["items"]] == ["Both Optional"]


def test_with_no_extras_the_download_is_just_the_pack(admin, pm):
    sid, pid, josh = world(admin, pm)
    assert not any(p.startswith(("shaderpacks/", "resourcepacks/")) for p in paths(josh.get(f"/api/play/{sid}/mine.mrpack").content))


def test_turning_the_switch_off_stops_the_download_and_keeps_the_rows(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    switch(admin, sid, False)
    assert josh.get(f"/api/play/{sid}/mine.mrpack").status_code == 403
    switch(admin, sid, True)
    assert [i["title"] for i in mine(josh, sid)["items"]] == ["Minimap"]


# ---- keeping current --------------------------------------------------------------------------------------------------
def test_a_row_older_than_a_day_moves_to_the_newest_build(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    assert mine(josh, sid)["items"][0]["version"] == "1.0"
    pm.versions["CCCCCC"].insert(0, ver("CCCCCC", 2, deps=["AAAAAA"]))
    assert mine(josh, sid)["items"][0]["version"] == "1.0"                    # not due yet
    age(admin, pid, sid)
    assert mine(josh, sid)["items"][0]["version"] == "2.0"


def test_a_changed_minecraft_version_is_resolved_again_even_if_the_row_is_fresh(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    db = admin.app.state.db
    db.x("UPDATE player_extras SET for_minecraft='1.19' WHERE player_id=?", (pid,))
    pm.versions["CCCCCC"].insert(0, ver("CCCCCC", 2, deps=["AAAAAA"]))
    assert mine(josh, sid)["items"][0]["version"] == "2.0"
    assert db.one("SELECT for_minecraft FROM player_extras")["for_minecraft"] == MC


def test_an_extra_with_no_build_waits_and_comes_back_by_itself(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    saved = pm.versions["CCCCCC"]
    pm.versions["CCCCCC"] = []
    age(admin, pid, sid)
    item = mine(josh, sid)["items"][0]
    assert item["state"] == "waiting"                                           # never thrown away
    assert not any("cccccc" in p for p in paths(josh.get(f"/api/play/{sid}/mine.mrpack").content))
    pm.versions["CCCCCC"] = saved
    age(admin, pid, sid)
    assert mine(josh, sid)["items"][0]["state"] == "ready"
    assert any("cccccc" in p for p in paths(josh.get(f"/api/play/{sid}/mine.mrpack").content))


def test_when_modrinth_cannot_be_reached_the_last_good_answer_is_used(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    pm.down = True
    age(admin, pid, sid)
    item = mine(josh, sid)["items"][0]
    assert (item["state"], item["version"]) == ("ready", "1.0")
    assert any("cccccc" in p for p in paths(josh.get(f"/api/play/{sid}/mine.mrpack").content))
    r = add_own(josh, sid, "bothoptional")                                      # but a new add says what happened
    assert r.status_code == 502 and "Modrinth" in r.json()["detail"]


def test_something_the_pack_now_contains_is_not_doubled(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    assert admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "minimap"}).status_code == 200
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    item = mine(josh, sid)["items"][0]
    assert item["state"] == "in_pack"
    files = paths(josh.get(f"/api/play/{sid}/mine.mrpack").content)
    assert sum("cccccc" in p for p in files) == 1                              # once, from the pack


# ---- staff ---------------------------------------------------------------------------------------------------------------
def test_staff_see_each_players_extras_and_link_but_never_the_link_itself(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    url = josh.post(f"/api/play/{sid}/mine/link").json()["url"]
    token = url.split("/api/play/pl/")[1].split("/")[0]
    r = admin.c.get(f"/api/servers/{sid}/player-extras")
    assert r.status_code == 200
    row = r.json()["players"][0]
    assert row["name"] == "Josh" and [(x["title"], x["kind"], x["state"]) for x in row["extras"]] == [("Minimap", "mod", "ready")]
    assert row["link"]["exists"] is True and row["link"]["last_used"] is None
    assert token not in r.text and "token" not in json.dumps(row).lower()


def test_staff_can_remove_one_item_and_it_is_in_the_history_with_who(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    r = admin.c.delete(f"/api/servers/{sid}/player-extras/{pid}/CCCCCC")
    assert r.status_code == 200
    assert mine(josh, sid)["items"] == []
    assert ("admin", "personal extra removed by staff", {"player": "Josh", "extra": "Minimap"}) in history(admin, sid)
    assert admin.c.delete(f"/api/servers/{sid}/player-extras/{pid}/CCCCCC").status_code == 404


def test_the_players_own_adds_and_removes_are_in_the_history(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    josh.delete(f"/api/play/{sid}/mine/CCCCCC")
    h = history(admin, sid)
    assert ("Josh", "personal extra added", {"extra": "Minimap"}) in h
    assert ("Josh", "personal extra removed", {"extra": "Minimap"}) in h


def test_a_moderator_sees_only_the_worlds_they_were_given_and_needs_the_players_permission(admin, pm):
    from test_staff import make_staff
    sid, pid, josh = world(admin, pm)
    from test_api import create
    b = create(admin, "bravo")
    with_perm = make_staff(admin, "sam", servers=[sid], perms=["players"])
    without = make_staff(admin, "kim", servers=[sid], perms=["run"])
    assert with_perm.get(f"/api/servers/{sid}/player-extras").status_code == 200
    assert with_perm.get(f"/api/servers/{b}/player-extras").status_code == 403
    assert without.get(f"/api/servers/{sid}/player-extras").status_code == 403
    add_own(josh, sid, "minimap")
    assert with_perm.delete(f"/api/servers/{sid}/player-extras/{pid}/CCCCCC").status_code == 200


def test_nothing_is_emailed_or_pushed_when_a_player_adds_or_removes(admin, pm):
    sid, pid, josh = world(admin, pm)
    before = len(admin.mail.sent)
    add_own(josh, sid, "minimap")
    josh.post(f"/api/play/{sid}/mine/link")
    josh.delete(f"/api/play/{sid}/mine/CCCCCC")
    assert len(admin.mail.sent) == before


# ---- when accounts and worlds go -------------------------------------------------------------------------------------
def test_deleting_a_player_deletes_their_rows(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    josh.post(f"/api/play/{sid}/mine/link")
    assert admin.c.delete(f"/api/players/{pid}").status_code == 200
    db = admin.app.state.db
    assert db.q("SELECT 1 FROM player_extras") == [] and db.q("SELECT 1 FROM player_pack_links") == []


def test_a_world_deleted_for_good_takes_the_rows_and_links_with_it_but_removing_it_keeps_them(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    josh.post(f"/api/play/{sid}/mine/link")
    db = admin.app.state.db
    r = admin.c.post(f"/api/servers/{sid}/remove", json={})
    assert r.status_code == 200, r.text
    wait_job(admin.c, r.json()["id"])
    assert db.one("SELECT count(*) AS n FROM player_extras")["n"] == 1             # removed, not deleted: kept for when it is brought back
    assert db.one("SELECT count(*) AS n FROM player_pack_links")["n"] == 1
    assert admin.c.delete(f"/api/removed/{sid}").status_code == 200
    assert db.one("SELECT count(*) AS n FROM player_extras")["n"] == 0
    assert db.one("SELECT count(*) AS n FROM player_pack_links")["n"] == 0


def test_an_empty_choice_is_remembered_as_a_choice_and_never_shows_as_an_extra(admin, pm):
    sid, pid, josh = world(admin, pm)
    assert mine(josh, sid)["ticks_saved"] is False                     # never chosen: the page may start with the admin's suggestions
    josh.put(f"/api/play/{sid}/mine/ticks", json={"ids": []})
    m = mine(josh, sid)
    assert m["ticks_saved"] is True and m["ticks"] == [] and m["used"] == 0
    staff = admin.c.get(f"/api/servers/{sid}/player-extras").json()["players"]
    assert staff == [] or all(x["extras"] == [] for x in staff)      # the marker is bookkeeping, not an extra


def test_the_players_page_lists_what_one_player_keeps_in_each_world_staff_may_see(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    josh.post(f"/api/play/{sid}/mine/link")
    r = admin.c.get(f"/api/players/{pid}/personal-extras")
    assert r.status_code == 200
    worlds = r.json()["worlds"]
    assert [w["server_id"] for w in worlds] == [sid] and worlds[0]["name"]
    assert [e["title"] for e in worlds[0]["extras"]] == ["Minimap"] and worlds[0]["link"]["exists"] is True
    assert "token" not in json.dumps(worlds).lower()
    assert admin.c.get("/api/players/9999/personal-extras").status_code == 404


def test_a_moderator_sees_on_the_players_page_only_their_own_worlds(admin, pm):
    from test_api import create
    from test_staff import make_staff
    sid, pid, josh = world(admin, pm)
    other = create(admin, "bravo")
    add_own(josh, sid, "minimap")
    mine_ = make_staff(admin, "sam", servers=[sid], perms=["players"])
    elsewhere = make_staff(admin, "kim", servers=[other], perms=["players"])
    nothing = make_staff(admin, "lee", servers=[sid], perms=["run"])
    assert [w["server_id"] for w in mine_.get(f"/api/players/{pid}/personal-extras").json()["worlds"]] == [sid]
    assert elsewhere.get(f"/api/players/{pid}/personal-extras").json()["worlds"] == []
    assert nothing.get(f"/api/players/{pid}/personal-extras").status_code == 403
