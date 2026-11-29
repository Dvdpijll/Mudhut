"""Adding a mod the pack already has from the other download site (Foundry, 2026-11-09: Create, Create Crafts &
Additions and Kotlin for Forge were added from CurseForge while the same files were in the pack from Modrinth)."""
import pytest

from mudhut import cfmods, mods
from mudhut.models import CustomMod
from test_api import create
from test_cfmods import FakeCF, SHA


def modrinth(title, filename="other.jar", sha1="b" * 40, pid="AAAAAAAA"):
    return CustomMod(source="modrinth", project_id=pid, version_id="BBBBBBBB", slug=title.lower().replace(" ", "-"),
                     title=title, version_number="1.0", filename=filename, sha1=sha1, sha512="c" * 128,
                     url=f"https://cdn.modrinth.com/data/{pid}/versions/BBBBBBBB/{filename}",
                     game_versions=["1.21.1"], loaders=["forge"])


def curseforge(title, filename="cf.jar", sha1="d" * 40, pid=111111, fid=1001):
    return CustomMod(source="curseforge", project_id=f"cf-{pid}", version_id=f"cf-{fid}", cf_project_id=pid, cf_file_id=fid,
                     slug="x", title=title, filename=filename, sha1=sha1, url=f"https://edge.forgecdn.net/files/1/{fid}/{filename}",
                     manual_url=f"https://www.curseforge.com/minecraft/mc-mods/x/files/{fid}", game_versions=["1.21.1"], loaders=["forge"])


def test_same_mod_from_the_other_site_is_found_by_file_then_name():
    have = [modrinth("Create", filename="create-1.20.1-6.0.8.jar", sha1="a" * 40)]
    by_file = mods.cross_site_duplicates(have, have + [curseforge("Create", filename="x.jar", sha1="a" * 40)])
    assert by_file[0]["why"] == "the same file" and by_file[0]["existing_source"] == "Modrinth" and by_file[0]["source"] == "CurseForge"
    assert mods.cross_site_duplicates(have, have + [curseforge("Other", filename="create-1.20.1-6.0.8.jar")])[0]["why"] == "the same file name"
    assert mods.cross_site_duplicates(have, have + [curseforge("create")])[0]["why"] == "the same name"      # case and spacing don't matter
    assert mods.cross_site_duplicates([modrinth("Kotlin for Forge")], [curseforge("Kotlin  For Forge!")])[0]["why"] == "the same name"
    # different mods, the same site (its own id check covers that), or a mod already in the pack: no warning
    assert mods.cross_site_duplicates(have, have + [curseforge("Create: Octo Arms")]) == []
    assert mods.cross_site_duplicates(have, have + [modrinth("Create", pid="CCCCCCCC")]) == []
    assert mods.cross_site_duplicates(have, have) == []


def test_message_says_which_copy_is_in_the_pack_and_why_it_matters():
    dup = mods.cross_site_duplicates([modrinth("Create")], [curseforge("Create")])
    text = mods.duplicate_message(dup, "Create")
    assert text.startswith("Create is already in the pack from Modrinth") and "two copies" in text.lower()
    pulled = mods.duplicate_message(dup, "Create Crafts & Additions")
    assert pulled.startswith("Adding Create Crafts & Additions would also add Create from CurseForge") and "other site" in pulled


@pytest.fixture
def cf(monkeypatch):
    fake = FakeCF(); monkeypatch.setattr(cfmods, "_get", fake)
    return fake


def test_adding_asks_first_and_saves_nothing_until_told_to(admin, cf):
    sid = create(admin, pack_source="custom", type="FORGE", loader_version="52.0.1", custom_mods=[modrinth("Main mod").model_dump()])
    c = admin.c
    hit = c.get(f"/api/servers/{sid}/pack/search", params={"q": "main", "source": "curseforge"}).json()
    assert next(h for h in hit if h["title"] == "Main mod")["in_pack_as"] == "Main mod from Modrinth"
    assert next(h for h in hit if h["title"] == "Required mod")["in_pack_as"] == ""

    r = c.post(f"/api/servers/{sid}/pack/mods", json={"source": "curseforge", "project": "111111", "file_id": "1001"})
    assert r.status_code == 409, r.text
    d = r.json()["detail"]
    assert d["kind"] == "duplicate" and d["duplicates"][0]["existing_source"] == "Modrinth"
    assert d["message"].startswith("Main mod is already in the pack from Modrinth")
    assert len(c.get(f"/api/servers/{sid}/pack").json()["mods"]) == 1                     # nothing was saved

    r = c.post(f"/api/servers/{sid}/pack/mods", json={"source": "curseforge", "project": "111111", "file_id": "1001", "allow_duplicates": True})
    assert r.status_code == 200, r.text
    assert len(r.json()["mods"]) == 2
    h = [x for x in c.get(f"/api/servers/{sid}/history").json() if x["action"] == "mods added"][0]
    assert h["detail"]["added_despite_duplicate"][0]["title"] == "Main mod"


def test_a_dependency_that_is_already_there_from_the_other_site_is_caught_too(admin, cf):
    sid = create(admin, pack_source="custom", type="FORGE", loader_version="52.0.1",
                 custom_mods=[modrinth("Required mod", pid="RRRRRRRR").model_dump()])
    r = admin.c.post(f"/api/servers/{sid}/pack/mods", json={"source": "curseforge", "project": "111111", "file_id": "1002"})
    assert r.status_code == 409, r.text
    d = r.json()["detail"]
    assert d["duplicates"][0]["title"] == "Required mod" and d["duplicates"][0]["auto"]
    assert d["message"].startswith("Adding Main mod would also add Required mod from CurseForge")

    prev = admin.c.get(f"/api/servers/{sid}/pack/mods/111111/preview", params={"version": "1002", "source": "curseforge"}).json()
    assert prev["duplicates"] and "would also add Required mod" in prev["duplicate_message"]


def test_a_new_mod_with_no_twin_adds_as_before(admin, cf):
    sid = create(admin, pack_source="custom", type="FORGE", loader_version="52.0.1", custom_mods=[modrinth("Something else").model_dump()])
    r = admin.c.post(f"/api/servers/{sid}/pack/mods", json={"source": "curseforge", "project": "111111", "file_id": "1001"})
    assert r.status_code == 200, r.text
    assert SHA                                                                                   # (fixture file hash, unused)


def test_duplicate_ui_smoke():
    import shutil, subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/duplicate_ui_smoke.cjs"), str(root / "mudhut/static/app.js")], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr
