"""One-click suggestions: extras for players and mining helpers for the server."""
import re

import pytest

from mudhut import suggestions
from test_custom_pack import MC, pack_server
from test_extras import add, mr, ready          # noqa: F401  (mr is a fixture)


def test_every_entry_is_well_formed():
    for x in suggestions.EXTRAS + suggestions.MINING:
        assert re.fullmatch(r"[a-z0-9._-]{2,100}", x["slug"]), x
        assert x["title"] and x["why"] and len(x["why"]) <= 160, x          # the why becomes the note, which is capped at 160
        assert x["loaders"] and set(x["loaders"]) <= set(suggestions.ALL), x
    assert {x["kind"] for x in suggestions.EXTRAS} <= {"mod", "resourcepack", "shader"}
    assert {x["side"] for x in suggestions.MINING} <= {"server", "everyone"}
    slugs = [x["slug"] for x in suggestions.EXTRAS] + [x["slug"] for x in suggestions.MINING]
    assert len(slugs) == len(set(slugs))


@pytest.mark.parametrize("loader,has,hasnt", [
    ("FORGE", {"embeddium", "oculus", "fusion-connected-textures", "xaeros-minimap", "complementary-reimagined", "faithful-32x"}, {"sodium", "iris"}),
    ("NEOFORGE", {"embeddium", "oculus"}, {"sodium", "iris"}),
    ("FABRIC", {"sodium", "iris", "fusion-connected-textures"}, {"embeddium", "oculus"}),
    ("QUILT", {"sodium", "iris"}, {"embeddium", "oculus"}),
])
def test_extras_follow_the_loader(loader, has, hasnt):
    got = {x["slug"] for x in suggestions.for_loader(loader)["extras"]}
    assert has <= got and not (hasnt & got)


@pytest.mark.parametrize("loader,expected", [
    ("FORGE", {"ultimine-rewind", "server-side-vein-miner", "liteminer"}),
    ("NEOFORGE", {"ultimine-rewind", "liteminer"}),
    ("FABRIC", {"liteminer"}), ("QUILT", {"liteminer"}),
])
def test_mining_helpers_follow_the_loader(loader, expected):
    assert {x["slug"] for x in suggestions.for_loader(loader)["mining"]} == expected


def test_an_unknown_loader_gets_nothing_and_the_catalogue_is_not_shared():
    assert suggestions.for_loader("VANILLA") == {"extras": [], "mining": []}
    a = suggestions.for_loader("FORGE"); a["extras"][0]["why"] = "changed"
    assert suggestions.for_loader("FORGE")["extras"][0]["why"] != "changed"


def test_the_route_marks_what_is_already_in_or_offered(admin, mr, monkeypatch):
    monkeypatch.setattr(suggestions, "EXTRAS", suggestions.EXTRAS + [
        {"slug": "minimap", "kind": "mod", "title": "Minimap", "loaders": suggestions.ALL, "why": "A map."},
        {"slug": "lithium", "kind": "mod", "title": "Lithium", "loaders": suggestions.ALL, "why": "Faster."}])
    sid = ready(admin, mr)
    r = admin.c.get(f"/api/servers/{sid}/suggestions")
    assert r.status_code == 200, r.text
    got = r.json()
    assert {x["slug"] for x in got["extras"]} >= {"sodium", "iris"}      # the test pack is Fabric
    assert [x["slug"] for x in got["mining"]] == ["liteminer"]
    # a mod already in the pack counts as added, and so does one already offered
    assert add(admin, sid, "minimap", "mod").status_code == 200                                    # a slug works as well as an id
    sug = {x["slug"]: x["added"] for x in admin.c.get(f"/api/servers/{sid}/suggestions").json()["extras"]}
    assert sug["minimap"] is True and sug["lithium"] is True and sug["sodium"] is False             # offered / already in the pack / neither


def test_adding_by_slug_works_and_a_bad_slug_is_refused(admin, mr):
    sid = ready(admin, mr)
    r = add(admin, sid, "minimap", "mod", note="Press M")
    assert r.status_code == 200 and r.json()["added"] == "Minimap"
    assert r.json()["extras"][0]["id"] == "CCCCCC"                                                   # stored under the real project id
    assert add(admin, sid, "no way", "mod").status_code == 422
    assert add(admin, sid, "x", "mod").status_code == 422                                           # too short for a slug


def test_the_suggestion_route_needs_a_custom_pack(admin, mr):
    from test_api import create
    assert admin.c.get(f"/api/servers/{create(admin)}/suggestions").status_code == 409
    assert admin.c.get("/api/servers/nope/suggestions").status_code == 404
