"""Regression tests for the 2026-10-15 review: world ownership, pack files, password race,
Docker inspection, LATEST pinning, and what players are told."""
import time

import pytest
import yaml
from fastapi.testclient import TestClient

from conftest import wait_job
from test_api import create, server_body
from test_players import add_player, player_client, signed_in
from mudhut import auth, versions
from mudhut.config import Config
from mudhut.docker_ctl import DockerCtl, DockerUnavailable


def applied(admin, sub="survival", **kw):
    sid = create(admin, sub, **kw)
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    return sid


def kept_folder(admin, sid="survival"):
    p = admin.root / f"{sid}.before-restore-20261015-010101"
    (p / "world").mkdir(parents=True)
    (p / "world" / "level.dat").write_bytes(b"old")
    return p


# ---- 1. cleanup never deletes a folder something now uses ----------------------------
def test_cleanup_refuses_a_kept_folder_adopted_as_another_server(admin):
    sid = applied(admin)
    kept = kept_folder(admin)
    body = server_body(admin, "adopted")
    body["settings"]["data_path"] = str(kept).replace("\\", "/")
    assert admin.c.post("/api/servers", json=body).status_code == 200
    r = admin.c.delete(f"/api/servers/{sid}/kept/{kept.name}")
    assert r.status_code == 409 and "Adopted" in r.json()["detail"]
    assert (kept / "world" / "level.dat").is_file()


def test_cleanup_refuses_a_kept_folder_a_container_uses(admin):
    sid = applied(admin)
    kept = kept_folder(admin)
    admin.dk.others.append({"name": "old-ml", "role": "server", "state": "exited",
                            "data_path": str(kept / "world")})
    assert admin.c.delete(f"/api/servers/{sid}/kept/{kept.name}").status_code == 409
    assert kept.is_dir()
    admin.dk.others.clear()
    j = wait_job(admin.c, admin.c.delete(f"/api/servers/{sid}/kept/{kept.name}").json()["id"])
    assert j["state"] == "ok" and not kept.exists()


# ---- 2. start / restart / wake check who else is on the world --------------------------
def test_start_and_wake_refuse_when_another_container_runs_the_world(admin):
    sid = applied(admin)
    admin.dk.state[sid] = "exited"
    path = admin.c.get(f"/api/servers/{sid}").json()["settings"]["data_path"]
    admin.dk.others.append({"name": "old-ml", "role": "server", "state": "running", "data_path": path})
    admin.dk.calls.clear()
    for action in ("start", "restart"):
        r = admin.c.post(f"/api/servers/{sid}/power/{action}")
        assert r.status_code == 409 and "old-ml" in r.json()["detail"]
    assert admin.c.post(f"/api/play/{sid}/wake").status_code == 409
    assert admin.c.post(f"/api/servers/{sid}/power/stop").status_code == 200   # stopping is always allowed
    assert not [c for c in admin.dk.calls if c[0] in ("start", "restart")]


# ---- 3. pack files can't run as pages ---------------------------------------------------
def test_pack_files_are_inert(admin):
    snap = admin.cfg.data_dir / "pack-snapshots" / ("a" * 64)
    snap.mkdir(parents=True)
    (snap / "evil.html").write_text("<script>fetch('/api/players')</script>")
    (snap / "pack.toml").write_text('name = "x"')
    r = admin.c.get(f"/api/play/packs/{'a' * 64}/evil.html")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["content-disposition"].startswith("attachment")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in r.headers["content-security-policy"]
    r = admin.c.get(f"/api/play/packs/{'a' * 64}/pack.toml")
    assert r.headers["content-type"].startswith("text/plain") and r.text == 'name = "x"'


# ---- 4. a password change can't land on a different account ------------------------------
def test_password_change_cannot_hit_a_reused_account_id(admin, monkeypatch):
    p = add_player(admin)
    pc = player_client(admin, p["link_path"])
    pid = p["player"]["id"]
    db = admin.app.state.db
    original = auth.hash_password

    def racing(pw):
        # While the old password is hashing: the player is deleted and a new one gets their id.
        db.x("DELETE FROM players WHERE id=?", (pid,))
        db.x("INSERT INTO players(id, name, username, pw_hash, created_at) VALUES(?,?,?,?,?)",
             (pid, "Eve", "eve", original("evepass123"), time.time() + 1))
        return original(pw)
    monkeypatch.setattr(auth, "hash_password", racing)
    r = pc.post("/api/play/password", json={"current": "diamonds123", "new": "takeover99"})
    monkeypatch.setattr(auth, "hash_password", original)
    assert r.status_code in (401, 409)
    assert pc.get("/api/play/state").status_code == 401              # not signed in as Eve
    signed_in(admin, "eve", "evepass123")                              # Eve's password untouched


def test_password_change_still_works(admin):
    p = add_player(admin)
    pc = player_client(admin, p["link_path"])
    assert pc.post("/api/play/password", json={"current": "diamonds123", "new": "emeralds456"}).status_code == 200
    assert pc.get("/api/play/state").status_code == 200                # this device stays signed in
    signed_in(admin, "josh", "emeralds456")


# ---- 5. one failed inspect fails the whole listing --------------------------------------
class _Containers:
    def __init__(self, error):
        self.error = error

    def get(self, name):
        raise self.error


class _Api:
    def containers(self, all=True):
        return [{"Id": "abc", "Image": "itzg/minecraft-server", "Labels": {}}]


def _ctl(tmp_path, error):
    ctl = DockerCtl(Config(data_dir=tmp_path, stacks_dir=tmp_path, servers_root=str(tmp_path), backups_dir=tmp_path,
                           network="mudhut", secure_cookies=False, docker_enabled=True))
    ctl._client = type("Client", (), {"api": _Api(), "containers": _Containers(error)})()
    return ctl


def test_inspect_timeout_is_not_read_as_no_container(tmp_path):
    import requests
    with pytest.raises(DockerUnavailable):
        _ctl(tmp_path, requests.exceptions.ReadTimeout("timed out")).all_minecraft()


def test_container_removed_between_calls_is_skipped(tmp_path):
    import docker.errors
    assert _ctl(tmp_path, docker.errors.NotFound("gone")).all_minecraft() == []


# ---- 6. LATEST on a loader server is locked on Apply --------------------------------------
def test_latest_loader_server_locks_minecraft_then_loader(admin, monkeypatch):
    monkeypatch.setattr(versions, "minecraft_versions", lambda t: ["1.21.4", "1.21.1"])
    asked = []
    monkeypatch.setattr(versions, "loader_versions", lambda t, mc: asked.append(mc) or [
        {"id": "0.16.9", "label": "0.16.9", "recommended": True}])
    sid = applied(admin, type="FABRIC", version="LATEST")
    d = admin.c.get(f"/api/servers/{sid}").json()
    assert (d["settings"]["version"], d["settings"]["loader_version"]) == ("1.21.4", "0.16.9")
    assert asked == ["1.21.4"] and d["pending"] == []
    env = yaml.safe_load(admin.dk.calls[-1][2])["services"]["server"]["environment"]
    assert env["VERSION"] == "1.21.4" and env["FABRIC_LOADER_VERSION"] == "0.16.9"


def test_latest_loader_server_refuses_when_versions_cant_be_looked_up(admin, monkeypatch):
    def down(t):
        raise versions.VersionError("down")
    monkeypatch.setattr(versions, "minecraft_versions", down)
    sid = create(admin, type="FABRIC", version="LATEST")
    assert admin.c.post(f"/api/servers/{sid}/apply").status_code == 502
    assert not admin.dk.calls


# ---- 7. players see what is running, not pending edits ------------------------------------
def test_players_see_applied_settings_until_apply(admin):
    sid = applied(admin)
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert admin.c.put(f"/api/servers/{sid}", json={**s, "version": "1.21.4", "type": "FABRIC",
                                                     "players_can_wake": False}).status_code == 200
    srv = admin.c.get("/api/play/state").json()["servers"][0]
    assert (srv["version"], srv["type"], srv["join"]["kind"]) == ("1.21.1", "VANILLA", "vanilla")


# ---- what's new ---------------------------------------------------------------------------
def test_whats_new_matches_the_app_version_and_is_loaded(admin):
    import re
    from pathlib import Path
    from mudhut import __version__
    js = (Path(__file__).parent.parent / "mudhut" / "static" / "changelog.js").read_text(encoding="utf-8")
    assert re.search(r'version: "([^"]+)"', js).group(1) == __version__   # bump both together
    dockerfile = (Path(__file__).parent.parent / 'Dockerfile').read_text(encoding='utf-8')
    assert re.search(r'ARG VERSION="([^"]+)"', dockerfile).group(1) == __version__
    page = admin.c.get("/").text
    assert "/static/changelog.js?v=" in page and page.index("changelog.js") < page.index("app.js")
    assert admin.c.get("/static/changelog.js").status_code == 200


def test_changing_the_domain_asks_for_apply(admin):
    sid = applied(admin)
    assert admin.c.get(f"/api/servers/{sid}").json()["pending"] == []
    assert admin.c.put("/api/meta", json={"domain": "games.example.com"}).status_code == 200
    d = admin.c.get(f"/api/servers/{sid}").json()
    assert d["pending"] == ["address"] and d["address"] == "survival.games.example.com"
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    assert admin.c.get(f"/api/servers/{sid}").json()["pending"] == []
