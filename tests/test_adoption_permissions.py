"""An imported folder's owner must reach the game image, not be replaced by its default UID."""
import os
import stat

import pytest
import yaml
from conftest import wait_job
from test_api import create


@pytest.mark.skipif(os.name != "posix" or not hasattr(os, "geteuid") or os.geteuid() != 0,
                    reason="Needs a disposable Linux root environment to seed a different owner")
def test_apply_preserves_existing_world_owner_and_mode(admin):
    sid = create(admin, "existing")
    folder = admin.root / sid
    for path in (folder, folder / "world", folder / "world" / "level.dat"):
        os.chown(path, 1001, 1002)
    (folder / "world" / "level.dat").chmod(0o640)
    paths = [folder, folder / "world", folder / "world" / "level.dat"]
    before = [(p.stat().st_uid, p.stat().st_gid, stat.S_IMODE(p.stat().st_mode)) for p in paths]
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    doc = yaml.safe_load((admin.cfg.stacks_dir / f"{sid}.yml").read_text())
    env = doc["services"]["server"]["environment"]
    assert env.get("UID") == "1001" and env.get("GID") == "1002"
    assert env.get("SKIP_CHOWN_DATA") == "true"
    assert [(p.stat().st_uid, p.stat().st_gid, stat.S_IMODE(p.stat().st_mode)) for p in paths] == before


@pytest.mark.skipif(os.name != "posix" or not hasattr(os, "geteuid") or os.geteuid() != 0,
                    reason="Linux root creates the new folder for the game user")
def test_new_world_defaults_to_an_unprivileged_owner(admin):
    folder = admin.root / "brand-new"
    assert not folder.exists()
    response = admin.c.post("/api/servers", json={"settings": {
        "name": "New", "subdomain": "brand-new", "data_path": str(folder), "version": "1.21.1"}})
    assert response.status_code == 200
    sid = response.json()["id"]
    job = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    assert job["state"] == "ok", job
    env = yaml.safe_load((admin.cfg.stacks_dir / f"{sid}.yml").read_text())["services"]["server"]["environment"]
    assert (folder.stat().st_uid, folder.stat().st_gid) == (1000, 1000)
    assert (env["UID"], env["GID"]) == ("1000", "1000")
