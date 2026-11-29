"""Pack-aware extras suggestions: what fits, what the pack already has, what needs what, and the tip."""
import pytest

from mudhut.suggest import CATALOGUE, CLASHES, PROVIDES, needs, offer, tip

OCULUS_ID, EMBEDDIUM_ID, IRIS_ID = "GchcoXML", "sk9rgfiA", "YL57xq9U"


def by_title(title):
    return next(e for e in CATALOGUE if e.title == title)


@pytest.mark.parametrize("mc,loader,want", [
    ("1.20.1", "forge", "Oculus"), ("1.19.2", "forge", "Oculus"), ("1.16.5", "forge", "Oculus"),
    ("1.21.1", "neoforge", "Iris Shaders"), ("1.21.10", "fabric", "Iris Shaders"), ("1.20.1", "fabric", "Iris Shaders"),
])
def test_shader_support_fits_loader_and_version(mc, loader, want):
    assert [e.title for e in offer(mc, loader, set(), set()) if e.role == "shader_support"] == [want]


def test_no_shader_support_on_1_12_2():
    got = offer("1.12.2", "forge", set(), set())
    assert not [e for e in got if e.role == "shader_support"]
    assert not [e for e in got if e.role == "shader_pack"]          # a shader pack with nothing to run it is no use


def test_neoforge_before_1_21_has_no_iris():
    assert not [e for e in offer("1.20.4", "neoforge", set(), set()) if e.role == "shader_support"]


def test_versions_compare_as_numbers_not_text():
    assert [e.title for e in offer("1.9.4", "fabric", set(), set())] == []        # "1.9.4" is older than 1.16
    assert by_title("Iris Shaders") in offer("1.21.10", "fabric", set(), set())   # "1.21.10" is newer than "1.21.2"
    assert by_title("Iris Shaders") in offer("26.1", "fabric", set(), set())


def test_pack_with_oculus_gets_no_support_and_no_renderer_clash():
    have = {OCULUS_ID, EMBEDDIUM_ID}
    got = offer("1.20.1", "forge", have, set())
    assert not [e for e in got if e.role in ("shader_support", "renderer")]
    assert [e for e in got if e.role == "shader_pack"]


def test_pack_with_optifine_gets_no_renderer():
    assert "optifine" in PROVIDES and "renderer" in CLASHES["optifine"]
    assert not [e for e in offer("1.20.1", "forge", {"optifine"}, set()) if e.role == "renderer"]


def test_optifine_is_never_offered():
    assert not [e for e in CATALOGUE if "optifine" in e.title.lower()]


def test_admin_offered_items_are_not_repeated():
    comp = by_title("Complementary Reimagined")
    assert comp not in offer("1.20.1", "forge", {OCULUS_ID}, {comp.id})


def test_pack_items_are_not_offered_again():
    assert by_title("Sound Physics Remastered") not in offer("1.20.1", "forge", {by_title("Sound Physics Remastered").id}, set())


def test_tip_when_pack_has_shader_support():
    t = tip("Foundry", "1.20.1", "forge", {OCULUS_ID}, offer("1.20.1", "forge", {OCULUS_ID}, set()))
    assert t["text"].startswith("Shaders are ready to go.") and "Oculus" in t["text"] and t["label"] == "Add Complementary"
    assert t["add"] == [by_title("Complementary Reimagined").id]


def test_tip_when_support_missing_adds_both():
    t = tip("TheBoys", "1.21.10", "fabric", set(), offer("1.21.10", "fabric", set(), set()))
    assert t["text"].startswith("Want shaders while you're here?") and "Iris" in t["text"] and len(t["add"]) == 2
    assert t["add"][0] == IRIS_ID


def test_no_tip_without_shader_packs_on_offer():
    assert tip("Old", "1.12.2", "forge", set(), offer("1.12.2", "forge", set(), set())) is None
    comp, bsl = by_title("Complementary Reimagined"), by_title("BSL Shaders")
    assert tip("Foundry", "1.20.1", "forge", {OCULUS_ID}, offer("1.20.1", "forge", {OCULUS_ID}, {comp.id, bsl.id})) is None


def test_shader_pack_needs_support_only_when_missing():
    comp = by_title("Complementary Reimagined")
    assert needs(comp, "1.20.1", "forge", {OCULUS_ID}) == []
    assert [e.title for e in CATALOGUE if e.id in needs(comp, "1.20.1", "forge", set())] == ["Oculus"]
    assert [e.title for e in CATALOGUE if e.id in needs(comp, "1.21.10", "fabric", set())] == ["Iris Shaders"]


def test_fresh_animations_needs_its_two_helper_mods():
    fresh = by_title("Fresh Animations")
    assert sorted(e.title for e in CATALOGUE if e.id in needs(fresh, "1.20.1", "forge", set())) == [
        "Entity Model Features", "Entity Texture Features"]
    emf = by_title("Entity Model Features")
    assert needs(fresh, "1.20.1", "forge", {emf.id}) == [by_title("Entity Texture Features").id]


def test_everything_offered_fits_and_ids_are_unique():
    assert len({e.id for e in CATALOGUE}) == len(CATALOGUE)
    for mc, loader in (("1.20.1", "forge"), ("1.21.10", "fabric"), ("1.21.1", "neoforge"), ("1.16.5", "forge")):
        for e in offer(mc, loader, set(), set()):
            assert loader in e.loaders
