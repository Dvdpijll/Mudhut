"""Task B (2026-11-18): import from a .zip that sits in a server folder (the GTNH pack was unzipped by hand)."""
import os
import time
import zipfile

import pytest

from conftest import wait_job
from test_api import create


def make_pack(path, *, wrapper="", extra=None, evil=None):
    """A GTNH-shaped server pack zip: launcher patches jar, Forge jar, java9args, a start script, mods, and Mudhut-owned files."""
    files = {"lwjgl3ify-forgePatches.jar": b"jar", "forge-1.7.10-10.13.4.1614-1.7.10-universal.jar": b"jar",
             "java9args.txt": b"-Xmx6G", "startserver-java9.sh": b"#!/bin/sh\njava @java9args.txt -jar lwjgl3ify-forgePatches.jar nogui\n",
             "eula.txt": b"eula=false\n", "ops.json": b"[]", "whitelist.json": b"[]",
             "server.properties": b"level-name=World\nmotd=pack\n",
             "mods/lwjgl3ify-3.0.42.jar": b"mod", "config/lwjgl3ify.cfg": b"x", **(extra or {})}
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(wrapper + name)
            info.external_attr = (0o755 if name.endswith(".sh") else 0o644) << 16
            z.writestr(info, data)
        for name, data in (evil or {}).items():
            z.writestr(name, data)


def folder(admin, name="gtnh"):
    f = admin.root / name
    f.mkdir()
    return f


def body(admin, f, name="pack.zip", **kw):
    return {"data_path": f.as_posix(), "name": name, **kw}


def test_folder_list_offers_the_zips_in_a_folder(admin):
    f = folder(admin)
    make_pack(f / "GT_New_Horizons_2.9.0_Server.zip")
    (f / "eula.txt").write_text("eula=true\n")
    listing = admin.c.get("/api/import/folders").json()["folders"]
    row = next(x for x in listing if x["name"] == "gtnh")
    assert [z["name"] for z in row["zips"]] == ["GT_New_Horizons_2.9.0_Server.zip"] and row["zips"][0]["size"] > 0


def test_preview_recognises_a_launcher_pack_and_says_what_stays(admin):
    f = folder(admin)
    make_pack(f / "pack.zip", wrapper="GTNH/")                 # one wrapping folder is looked through
    (f / "eula.txt").write_text("eula=true\n")
    (f / "mods").mkdir()
    before = sorted(os.listdir(f))
    r = admin.c.post("/api/import/zip/preview", json=body(admin, f))
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["kind"] == "launcher-pack" and p["files"] == 10
    assert p["settings"]["type"] == "CUSTOM" and p["settings"]["custom_jar"] == "lwjgl3ify-forgePatches.jar"
    assert p["settings"]["jvm_args"] == "-Dfml.readTimeout=180 @java9args.txt" and p["settings"]["version"] == "1.7.10"
    assert p["keeps"] == ["eula.txt"] and p["sets_aside"] == ["mods"]
    assert sorted(os.listdir(f)) == before                     # a preview writes nothing


def test_unpack_keeps_owners_files_and_hands_the_import_page_a_custom_server(admin):
    f = folder(admin)
    make_pack(f / "pack.zip")
    (f / "eula.txt").write_text("eula=true\n")
    (f / "ops.json").write_text('[{"uuid":"00000000-0000-0000-0000-000000000001","name":"me","level":4}]')
    (f / "whitelist.json").write_text('[{"uuid":"00000000-0000-0000-0000-000000000002","name":"friend"}]')
    job = admin.c.post("/api/import/zip/unpack", json=body(admin, f)).json()
    assert job["server_id"] == "import:gtnh"
    done = wait_job(admin.c, job["id"])
    assert done["state"] == "ok", done
    assert (f / "eula.txt").read_text() == "eula=true\n"                 # never overwritten
    assert "me" in (f / "ops.json").read_text() and "friend" in (f / "whitelist.json").read_text() and "pack" not in (f / "ops.json").read_text()
    assert (f / "lwjgl3ify-forgePatches.jar").is_file() and (f / "java9args.txt").is_file()
    assert (f / "mods" / "lwjgl3ify-3.0.42.jar").is_file() and (f / "pack.zip").is_file()    # the zip itself stays
    if os.name == "posix":
        assert os.stat(f / "startserver-java9.sh").st_mode & 0o111
    found = admin.c.post("/api/import/inspect", json={"data_path": f.as_posix()}).json()
    assert found["settings"]["type"] == "CUSTOM" and "@java9args.txt" in found["settings"]["jvm_args"]
    assert [p["name"] for p in found["whitelist"]] == ["friend"] and [p["name"] for p in found["ops"]] == ["me"]
    assert not admin.c.get("/api/servers").json()                           # nothing was created or applied


def test_a_zip_with_an_unsafe_path_is_refused_and_nothing_is_written(admin):
    f = folder(admin)
    make_pack(f / "pack.zip", evil={"../outside.txt": b"x"})
    assert admin.c.post("/api/import/zip/preview", json=body(admin, f)).status_code == 400
    job = admin.c.post("/api/import/zip/unpack", json=body(admin, f)).json()
    assert wait_job(admin.c, job["id"])["state"] == "failed"
    assert not (admin.root / "outside.txt").exists() and sorted(os.listdir(f)) == ["pack.zip"]


def test_not_a_zip_and_wrong_names_are_refused(admin):
    f = folder(admin)
    (f / "fake.zip").write_bytes(b"not a zip")
    assert admin.c.post("/api/import/zip/preview", json=body(admin, f, "fake.zip")).status_code == 400
    assert admin.c.post("/api/import/zip/preview", json=body(admin, f, "../x.zip")).status_code == 404
    assert admin.c.post("/api/import/zip/preview", json=body(admin, f, "missing.zip")).status_code == 404
    outside = {"data_path": (admin.root.parent).as_posix(), "name": "x.zip"}
    assert admin.c.post("/api/import/zip/preview", json=outside).status_code == 400


def test_a_folder_that_is_already_a_server_is_pointed_at_its_own_tab(admin):
    sid = create(admin, "survival")
    f = admin.root / "survival"
    make_pack(f / "pack.zip")
    r = admin.c.post("/api/import/zip/preview", json=body(admin, f))
    assert r.status_code == 409 and "Server pack" in r.json()["detail"]


def test_a_running_container_on_the_folder_blocks_unpacking(admin):
    f = folder(admin)
    make_pack(f / "pack.zip")
    admin.dk.others.append({"name": "old-gtnh", "role": "server", "state": "running", "data_path": f.as_posix(), "managed_by": None})
    r = admin.c.post("/api/import/zip/unpack", json=body(admin, f))
    assert r.status_code == 409 and "old-gtnh" in r.json()["detail"]
    assert sorted(os.listdir(f)) == ["pack.zip"]


def test_describe_other_kinds():
    from mudhut import importer
    assert importer.describe_zip({"server.properties", "world"}, lambda n: False)["kind"] == "world"
    assert importer.describe_zip({"mods", "libraries", "run.sh"}, lambda n: False)["kind"] == "modded-server"
    assert importer.describe_zip({"readme.txt"}, lambda n: False)["kind"] == "unknown"
    assert importer.describe_zip({"java9args.txt", "x.jar"}, lambda n: True)["kind"] != "launcher-pack"   # args alone name no launcher
