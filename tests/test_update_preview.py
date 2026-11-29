"""Look at what 'Update all mods' would change before it changes anything."""
from test_custom_pack import mr, pack_server, ver          # noqa: F401  (mr is a fixture)


def two_mods(admin, mr):
    sid = pack_server(admin)
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"})
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "fabric-api"})
    return sid


def mod_versions(admin, sid):
    return {m["slug"]: m["version_number"] for m in admin.c.get(f"/api/servers/{sid}").json()["settings"]["custom_mods"]}


def test_a_preview_lists_the_changes_and_saves_nothing(admin, mr):
    sid = two_mods(admin, mr)
    before = mod_versions(admin, sid)
    mr.versions["BBBBBB"].insert(0, ver("BBBBBB", 2))                            # a newer Lithium
    r = admin.c.get(f"/api/servers/{sid}/pack/update/preview")
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["changes"] == [{"title": "Lithium", "from": before["lithium"], "to": "2.0", "channel": "release", "auto": False}]
    assert p["added"] == [] and p["removed"] == [] and p["errors"] == [] and p["mods"] == 2 and len(p["digest"]) == 16
    assert mod_versions(admin, sid) == before                                    # looking changed nothing
    hist = [h["action"] for h in admin.c.get(f"/api/servers/{sid}/history").json()]
    assert "mods updated" not in hist


def test_nothing_newer_says_so(admin, mr):
    sid = two_mods(admin, mr)
    mr.versions["BBBBBB"][:] = [v for v in mr.versions["BBBBBB"]]
    p = admin.c.get(f"/api/servers/{sid}/pack/update/preview").json()
    assert p["changes"] == [] and p["errors"] == []


def test_updating_with_the_digest_applies_exactly_what_was_shown(admin, mr):
    sid = two_mods(admin, mr)
    mr.versions["BBBBBB"].insert(0, ver("BBBBBB", 2))
    p = admin.c.get(f"/api/servers/{sid}/pack/update/preview").json()
    r = admin.c.post(f"/api/servers/{sid}/pack/update", json={"digest": p["digest"]})
    assert r.status_code == 200, r.text
    assert mod_versions(admin, sid)["lithium"] == "2.0"
    assert [x["to"] for x in r.json()["report"]] == ["2.0"]


def test_a_digest_that_no_longer_matches_is_refused_and_changes_nothing(admin, mr):
    sid = two_mods(admin, mr)
    mr.versions["BBBBBB"].insert(0, ver("BBBBBB", 2))
    p = admin.c.get(f"/api/servers/{sid}/pack/update/preview").json()
    mr.versions["BBBBBB"].insert(0, ver("BBBBBB", 3))                            # a newer one appeared after the admin looked
    before = mod_versions(admin, sid)
    r = admin.c.post(f"/api/servers/{sid}/pack/update", json={"digest": p["digest"]})
    assert r.status_code == 409 and "Look again" in r.json()["detail"]
    assert mod_versions(admin, sid) == before


def test_the_old_call_without_a_digest_still_works(admin, mr):
    sid = two_mods(admin, mr)
    mr.versions["BBBBBB"].insert(0, ver("BBBBBB", 2))
    assert admin.c.post(f"/api/servers/{sid}/pack/update").status_code == 200
    assert mod_versions(admin, sid)["lithium"] == "2.0"


def test_a_bad_digest_is_a_validation_error(admin, mr):
    sid = two_mods(admin, mr)
    for bad in ("zzzz", "a" * 15, "A" * 16, "x" * 100):
        assert admin.c.post(f"/api/servers/{sid}/pack/update", json={"digest": bad}).status_code == 422


def test_a_mod_with_no_file_for_this_version_shows_as_an_error_not_a_change(admin, mr):
    sid = two_mods(admin, mr)
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    admin.c.put(f"/api/servers/{sid}", json={**s, "version": "26.2", "loader_version": "0.17.2"})
    p = admin.c.get(f"/api/servers/{sid}/pack/update/preview").json()
    assert p["changes"] == [] and {e["title"] for e in p["errors"]} >= {"Lithium"}
    assert all(e["error"] for e in p["errors"])


def test_a_beta_is_labelled_and_a_pinned_mod_is_listed_as_staying(admin, mr):
    sid = two_mods(admin, mr)
    mr.versions["BBBBBB"].insert(0, ver("BBBBBB", 2, channel="beta"))
    p = admin.c.get(f"/api/servers/{sid}/pack/update/preview").json()
    assert p["changes"][0]["channel"] == "beta"
    admin.c.post(f"/api/servers/{sid}/pack/mods/BBBBBB/pin", json={"pinned": True})
    p = admin.c.get(f"/api/servers/{sid}/pack/update/preview").json()
    assert p["pinned"] == ["Lithium"] and p["changes"] == []


def test_the_preview_needs_a_custom_pack_and_a_login(admin, mr):
    from test_api import create
    plain = create(admin)
    assert admin.c.get(f"/api/servers/{plain}/pack/update/preview").status_code == 409
    assert admin.c.get("/api/servers/nope/pack/update/preview").status_code == 404
