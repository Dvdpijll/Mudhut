"""Pack checks: what the mod list alone says is wrong, in plain words, with a one-press fix where there is one."""
from mudhut import packcheck
from test_custom_pack import mr, pack_server  # noqa: F401  (mr is a fixture)
from mudhut.models import CustomMod


def mod(slug, client="required", server="required", blocked=False, title=None):
    base = dict(slug=slug, title=title or slug.title(), filename=f"{slug}.jar", sha1="a" * 40, size=1, client=client, server=server)
    if blocked:                    # a CurseForge file whose author blocks automatic downloads
        return CustomMod(**base, source="curseforge", project_id="cf-123", version_id="cf-456", cf_project_id=123, cf_file_id=456, url="",
                         download_blocked=True, manual_url=f"https://www.curseforge.com/minecraft/mc-mods/{slug}/files/456")
    return CustomMod(**base, project_id=slug.replace("-", "")[:8].ljust(8, "x"), version_id="ABCDEF123", url="https://cdn.modrinth.com/x.jar", sha512="b" * 128)


def ids(checks):
    return [c["id"] for c in checks]


def test_a_pack_with_nothing_wrong_is_quiet():
    assert packcheck.check([mod("oculus", server="unsupported"), mod("jei", "optional", "optional"), mod("create")], "FORGE") == []


def test_shaders_are_offered_for_the_loader_and_only_when_missing():
    forge = packcheck.check([mod("embeddium", server="unsupported")], "FORGE")
    assert forge[0]["id"] == "shaders" and forge[0]["fix"] == {"kind": "shaders", "slug": "oculus", "name": "Oculus"}
    assert packcheck.check([mod("sodium", server="unsupported")], "FABRIC")[0]["fix"]["slug"] == "iris"
    assert packcheck.check([mod("x1")], "NEOFORGE")[0]["fix"]["slug"] == "oculus"
    for have in ("oculus", "iris", "optifine"):
        assert "shaders" not in ids(packcheck.check([mod(have, server="unsupported"), mod("create")], "FORGE")), have
    assert packcheck.check([], "FORGE") == []                                   # an empty pack has nothing to add shaders to
    assert "shaders" not in ids(packcheck.check([mod("x1")], "VANILLA")) and "shaders" not in ids(packcheck.check([mod("x1")], "CUSTOM"))


def test_two_renderers_clash():
    c = [x for x in packcheck.check([mod("sodium", server="unsupported"), mod("embeddium", server="unsupported")], "FORGE") if x["id"] == "renderers"][0]
    assert c["level"] == "warn" and "Sodium" in c["detail"] and "Embeddium" in c["detail"]
    assert "renderers" not in ids(packcheck.check([mod("embeddium", server="unsupported")], "FORGE"))


def test_screen_only_mods_on_the_server_are_flagged_with_a_fix_that_lists_them():
    c = [x for x in packcheck.check([mod("embeddium"), mod("mouse-tweaks", server="unsupported"), mod("immediatelyfast")], "FORGE") if x["id"] == "client-only"][0]
    assert c["level"] == "warn" and c["fix"]["kind"] == "players-only"
    assert [m["title"] for m in c["fix"]["mods"]] == ["Embeddium", "Immediatelyfast"]          # the one already players-only is left out
    assert "client-only" not in ids(packcheck.check([mod("embeddium", server="unsupported")], "FORGE"))


def test_overlapping_kinds_and_manual_downloads_are_information():
    got = packcheck.check([mod("jei", "optional", "optional"), mod("emi", "optional", "optional"), mod("journeymap", "optional", "optional"),
                           mod("xaeros-minimap", "optional", "optional"), mod("balm", blocked=True), mod("shaderonly", "unsupported", "required", blocked=True)], "FORGE")
    by = {c["id"]: c for c in got}
    assert by["overlap-recipe"]["level"] == "info" and "Jei" in by["overlap-recipe"]["detail"] and "Emi" in by["overlap-recipe"]["detail"]
    assert "overlap-minimaps" in by and by["manual"]["title"].startswith("1 mod players must download")      # the players-never-need one is not counted
    assert "Balm" in by["manual"]["detail"] and "Shaderonly" not in by["manual"]["detail"]
    assert ids(got).index("manual") > ids(got).index("overlap-recipe")


def test_the_checks_reach_the_pack_view(admin, mr):
    sid = pack_server(admin, live_map=True)
    assert admin.c.get(f"/api/servers/{sid}/pack").json()["checks"] == []                    # no mods yet: nothing to say
    admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "minimap"})
    got = admin.c.get(f"/api/servers/{sid}/pack").json()["checks"]
    assert [c["id"] for c in got] == ["shaders"] and got[0]["fix"]["slug"] == "iris"        # a Fabric pack
