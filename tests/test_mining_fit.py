"""Mining helpers are only offered when they fit this server: a file for its Minecraft version and loader, no new pack
problems, and never two vein miners at once."""
import pytest

from mudhut import mods, suggestions
from mudhut.models import ServerSettings
from test_custom_pack import MC, FakeModrinth, ver


def settings(mods_=(), loader="FABRIC"):
    return ServerSettings(name="T", subdomain="t", data_path="/x", type=loader, version=MC, pack_source="custom",
                          custom_mods=list(mods_))


@pytest.fixture(autouse=True)
def fresh_cache():
    suggestions._fit_cache.clear()


def fake_with(slug, **kw):
    mr = FakeModrinth()
    mr.projects["VVVVVV"] = {"id": "VVVVVV", "slug": slug, "title": slug, "project_type": "mod",
                             "client_side": "optional", "server_side": "required"}
    mr.versions["VVVVVV"] = [ver("VVVVVV", 1, **kw)]
    return mr


def test_a_helper_with_a_file_for_this_version_fits():
    out = suggestions.fit(settings(), "liteminer", fake_with("liteminer"))
    assert out == {"fits": True, "reason": ""}


def test_no_file_for_this_version_or_loader_says_so():
    out = suggestions.fit(settings(), "liteminer", fake_with("liteminer", mc="1.7.10"))
    assert out["fits"] is False and "No file for Fabric" in out["reason"]
    out = suggestions.fit(settings(), "liteminer", fake_with("liteminer", loaders=("forge",)))
    assert out["fits"] is False


def test_a_second_vein_miner_is_refused():
    mr = fake_with("ultimine-rewind")
    have, _ = mods.add([], "ultimine-rewind", MC, "FABRIC", mr)
    out = suggestions.fit(settings(have), "liteminer", fake_with("liteminer"))
    assert out["fits"] is False and "FTB Ultimine Rewind" in out["reason"]


def test_with_fit_marks_each_and_skips_ones_already_in_the_pack():
    items = [{"slug": "liteminer", "added": False}, {"slug": "ultimine-rewind", "added": True}]
    mr = fake_with("liteminer")
    out = suggestions.with_fit(settings(), items, mr)
    assert out[0]["fits"] is True and out[1]["fits"] is True


def test_a_lookup_that_blows_up_leaves_the_card_in_place():
    def boom(path, params=None):
        raise RuntimeError("down")
    out = suggestions.with_fit(settings(), [{"slug": "liteminer", "added": False}], boom)
    assert out[0]["fits"] is True
