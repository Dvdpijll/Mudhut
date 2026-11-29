"""Staff roles: admins do everything; moderators only what staff.py allows, on the servers they were given,
with the permissions an admin ticked for them."""
import re

import pytest
from fastapi.testclient import TestClient

from conftest import wait_job
from mudhut import staff
from mudhut.models import ServerSettings
from test_api import create

PW = "moderator pass 1"


def make_staff(env, name, role="moderator", servers=(), all_servers=False, **extra):
    r = env.c.post("/api/admins", json={"username": name, "role": role, "servers": list(servers), "all_servers": all_servers, **extra})
    assert r.status_code == 200, r.text
    token = r.json()["link_path"].rsplit("/", 1)[1]
    c = TestClient(env.app, headers={"X-Mudhut": "1"})
    assert c.post("/api/admin-invite", json={"token": token, "password": PW}).status_code == 200
    assert c.get("/api/state").json()["user"] == name
    return c


def grant(t, **kw):
    """Change sam's access as the admin (keeps his servers unless told otherwise)."""
    body = {"role": "moderator", "servers": [t.a], **kw}
    r = t.admin.put("/api/admins/sam/access", json=body)
    assert r.status_code == 200, r.text


def settings_body(client, sid, **change):
    cur = client.get(f"/api/servers/{sid}").json()
    raw = cur.get("settings") or cur
    body = {k: raw[k] for k in raw if k in ServerSettings.model_fields}
    body.update(change)
    return body


@pytest.fixture
def two(admin):
    a, b = create(admin, "alpha"), create(admin, "bravo")
    mod = make_staff(admin, "sam", servers=[a])
    return type("T", (), {"env": admin, "admin": admin.c, "mod": mod, "a": a, "b": b})


# ---- servers and the basics -----------------------------------------------------------
def test_moderator_sees_only_their_servers(two):
    assert [s["id"] for s in two.mod.get("/api/servers").json()] == [two.a]
    assert {s["id"] for s in two.admin.get("/api/servers").json()} == {two.a, two.b}
    st = two.mod.get("/api/state").json()
    assert st["role"] == "moderator" and st["perms"] == staff.DEFAULT_PERMS


def test_all_servers_includes_ones_made_later(admin):
    mod = make_staff(admin, "ally", all_servers=True)
    first, later = create(admin, "one"), create(admin, "two")
    assert {s["id"] for s in mod.get("/api/servers").json()} == {first, later}
    assert mod.get(f"/api/servers/{later}").status_code == 200


def test_moderator_can_run_their_server(two):
    m, a = two.mod, two.a
    assert m.get(f"/api/servers/{a}").status_code == 200
    assert m.get(f"/api/servers/{a}/logs").status_code == 200
    assert m.get(f"/api/servers/{a}/logs/live").status_code == 200
    assert m.post(f"/api/servers/{a}/power/restart").status_code in (200, 409)
    assert m.post(f"/api/servers/{a}/console", json={"command": "say hi"}).status_code == 200
    assert m.post(f"/api/servers/{a}/backups").status_code == 200
    assert m.get(f"/api/servers/{a}/history").status_code == 200


def test_moderator_cannot_touch_other_servers(two):
    m, b = two.mod, two.b
    for method, path in [("get", f"/api/servers/{b}"), ("get", f"/api/servers/{b}/logs"), ("get", f"/api/servers/{b}/logs/live"),
                         ("post", f"/api/servers/{b}/power/stop"), ("post", f"/api/servers/{b}/console"),
                         ("post", f"/api/servers/{b}/backups"), ("get", f"/api/servers/{b}/history")]:
        assert getattr(m, method)(path).status_code == 403, path


# ---- settings, history and the per-permission fields ---------------------------------
def test_moderator_changes_settings_and_it_is_in_history(two):
    m, a = two.mod, two.a
    cur = settings_body(m, a)
    r = m.put(f"/api/servers/{a}", json={**cur, "motd": "Run by a moderator", "pvp": not cur["pvp"]})
    assert r.status_code == 200, r.text
    assert set(r.json()["changes"]) == {"motd", "pvp"}
    mine = [h for h in two.admin.get(f"/api/servers/{a}/history").json() if h["action"] == "settings changed"]
    assert mine and mine[0]["actor"] == "sam" and mine[0]["detail"]["motd"]["to"] == "Run by a moderator"


def test_fields_need_their_permission(two):
    m, a = two.mod, two.a
    for field, value in [("extra_env", {"FOO": "bar"}), ("version", "1.20.4"), ("data_path", "/elsewhere")]:
        r = m.put(f"/api/servers/{a}", json={**settings_body(m, a), field: value})
        assert r.status_code == 403 and field in r.json()["detail"], (field, r.text)
    assert m.get("/api/state").json()["blocked_settings"] == staff.locked_fields(staff.DEFAULT_PERMS)


def test_versions_and_packs_can_be_granted(two):
    grant(two, perms=staff.DEFAULT_PERMS + ["versions_packs"])
    r = two.mod.put(f"/api/servers/{two.a}", json={**settings_body(two.mod, two.a), "version": "1.20.4"})
    assert r.status_code == 200, r.text
    # still not the host-level fields
    r = two.mod.put(f"/api/servers/{two.a}", json={**settings_body(two.mod, two.a), "extra_env": {"X": "1"}})
    assert r.status_code == 403
    assert "version" not in two.mod.get("/api/state").json()["blocked_settings"]


def test_host_level_settings_can_be_granted_too(two):
    grant(two, perms=list(staff.PERMS))
    r = two.mod.put(f"/api/servers/{two.a}", json={**settings_body(two.mod, two.a), "extra_env": {"X": "1"}})
    assert r.status_code == 200, r.text
    assert two.mod.get(f"/api/servers/{two.a}/compose").status_code == 200


def test_ram_cap(two):
    grant(two, max_memory_gb=4)
    m, a = two.mod, two.a
    r = m.put(f"/api/servers/{a}", json={**settings_body(m, a), "memory_gb": 6})
    assert r.status_code == 403 and "4 GB" in r.json()["detail"]
    assert m.put(f"/api/servers/{a}", json={**settings_body(m, a), "memory_gb": 4}).status_code == 200
    assert m.put(f"/api/servers/{a}", json={**settings_body(m, a), "memory_gb": 2}).status_code == 200
    assert m.get("/api/state").json()["max_memory_gb"] == 4
    # an admin may set more; the moderator can still change other things while it's above their cap
    two.admin.put(f"/api/servers/{a}", json={**settings_body(two.admin, a), "memory_gb": 8})
    assert m.put(f"/api/servers/{a}", json={**settings_body(m, a), "motd": "still fine"}).status_code == 200
    assert m.put(f"/api/servers/{a}", json={**settings_body(m, a), "memory_gb": 12}).status_code == 403
    grant(two, max_memory_gb=0)                                           # 0 = no cap
    assert m.put(f"/api/servers/{a}", json={**settings_body(m, a), "memory_gb": 12}).status_code == 200


# ---- permissions on the other routes --------------------------------------------------
def test_files_need_the_permission_and_only_on_their_server(two):
    m = two.mod
    assert m.get(f"/api/servers/{two.a}/files").status_code == 403
    grant(two, perms=staff.DEFAULT_PERMS + ["files"])
    assert m.get(f"/api/servers/{two.a}/files").status_code == 200
    assert m.get(f"/api/servers/{two.b}/files").status_code == 403


def test_backup_management_follows_the_servers_backup(two):
    for sid in (two.a, two.b):
        assert wait_job(two.admin, two.admin.post(f"/api/servers/{sid}/backups").json()["id"])["state"] == "ok"
    mine = two.admin.get(f"/api/servers/{two.a}/backups").json()["backups"][0]["id"]
    theirs = two.admin.get(f"/api/servers/{two.b}/backups").json()["backups"][0]["id"]
    assert two.mod.get(f"/api/backups/{mine}/download").status_code == 403          # no permission yet
    grant(two, perms=staff.DEFAULT_PERMS + ["backups_manage"])
    assert two.mod.get(f"/api/backups/{mine}/download").status_code == 200
    assert two.mod.get(f"/api/backups/{theirs}/download").status_code == 403         # someone else's server
    assert two.mod.delete(f"/api/backups/{theirs}").status_code == 403
    assert two.mod.delete(f"/api/backups/{mine}").status_code == 200


def test_player_accounts_need_the_players_permission(two):
    assert two.mod.get("/api/players").status_code == 403
    grant(two, perms=staff.DEFAULT_PERMS + ["players"])
    assert two.mod.get("/api/players").status_code == 200


def test_changing_perms_takes_effect_at_once(two):
    m = two.mod
    assert m.post(f"/api/servers/{two.a}/console", json={"command": "list"}).status_code == 200
    grant(two, perms=["people"])
    assert m.post(f"/api/servers/{two.a}/console", json={"command": "list"}).status_code == 403
    assert m.get(f"/api/servers/{two.a}").status_code == 200                          # viewing is always allowed


def test_unknown_permission_is_refused_and_leaves_no_account(admin):
    create(admin, "alpha")
    r = admin.c.post("/api/admins", json={"username": "x1", "role": "moderator", "all_servers": True, "perms": ["fly"]})
    assert r.status_code == 400
    assert "x1" not in [a["username"] for a in admin.c.get("/api/admins").json()]


def test_demoting_to_admin_or_back_resets_perms(two):
    grant(two, perms=list(staff.PERMS), max_memory_gb=8)
    two.admin.put("/api/admins/sam/access", json={"role": "admin"})
    row = {a["username"]: a for a in two.admin.get("/api/admins").json()}["sam"]
    assert row["perms"] == [] and row["max_memory_gb"] == 0
    two.admin.put("/api/admins/sam/access", json={"role": "moderator", "servers": [two.a]})
    row = {a["username"]: a for a in two.admin.get("/api/admins").json()}["sam"]
    assert row["perms"] == staff.DEFAULT_PERMS                                       # back to the basic preset


# ---- admin-only things stay admin-only ------------------------------------------------
def test_admin_only_things_are_refused(two):
    grant(two, perms=list(staff.PERMS), all_servers=True, servers=[])                # even with every permission
    m = two.mod
    for method, path in [("get", "/api/admins"), ("post", "/api/admins"), ("post", "/api/servers"),
                         ("put", "/api/meta"), ("get", "/api/home"), ("post", f"/api/servers/{two.a}/remove"),
                         ("get", "/api/proxy-auth"), ("get", "/api/notify"), ("get", "/api/containers")]:
        assert getattr(m, method)(path).status_code == 403, path


def _sweep(t, client, own_ok):
    """Every admin API route, fired at a server the moderator was NOT given, then at their own.
    Anything staff.py doesn't allow (for the permissions they hold) must come back 403."""
    skip = re.compile(r"^/api/(play/|login$|setup$|state$|admin-invite$)")
    seen = 0
    for target, theirs in ((t.b, False), (t.a, True)):
        for route in t.env.app.routes:
            path = getattr(route, "path", "")
            if not path.startswith("/api/") or skip.match(path):
                continue
            for method in getattr(route, "methods", set()) - {"HEAD", "OPTIONS"}:
                concrete = re.sub(r"\{server_id\}", target, path)
                concrete = re.sub(r"\{[^}:]+(:[^}]+)?\}", "1", concrete)
                verdict = staff.decide(method, concrete)
                if verdict and verdict[0] == "any" and verdict[2] is None:
                    continue                      # logout, own password...: allowed for every staff member
                if theirs and verdict and verdict[0] == "server" and (verdict[2] is None or verdict[2] in own_ok):
                    continue                      # on purpose: their own server, a permission they hold
                if verdict and verdict[0] == "any" and verdict[2] in own_ok:
                    continue                      # global permission they hold (players)
                if verdict and verdict[0] == "backup" and verdict[2] in own_ok:
                    continue                      # follows the backup's server; covered by its own test
                if verdict and verdict[0] == "job":
                    continue                      # follows the job's server; tests/test_review_0_49_2.py
                r = client.request(method, concrete, json={})
                seen += 1
                assert r.status_code == 403, (theirs, method, path, r.status_code)
    return seen


def test_every_route_outside_the_allowlist_is_denied_basic(two):
    assert _sweep(two, two.mod, staff.DEFAULT_PERMS) > 150


def test_every_route_outside_the_allowlist_is_denied_even_with_every_permission(two):
    grant(two, perms=list(staff.PERMS))
    assert _sweep(two, two.mod, list(staff.PERMS)) > 100


def test_own_account_endpoints_work_for_moderators(two):
    m = two.mod
    assert m.post("/api/account/2fa/start").status_code == 200
    assert m.post("/api/account/password", json={"current": PW, "new": "another long pass 2"}).status_code == 200


# ---- managing staff -------------------------------------------------------------------
def test_changing_servers_takes_effect_at_once(two):
    grant(two, servers=[two.b])
    assert two.mod.get(f"/api/servers/{two.a}").status_code == 403
    assert two.mod.get(f"/api/servers/{two.b}").status_code == 200
    two.admin.put("/api/admins/sam/access", json={"role": "moderator", "all_servers": True})
    assert two.mod.get(f"/api/servers/{two.a}").status_code == 200
    two.admin.put("/api/admins/sam/access", json={"role": "admin"})
    assert two.mod.get("/api/admins").status_code == 200


def test_cannot_lock_everyone_out_of_admin(two):
    assert two.admin.put("/api/admins/admin/access", json={"role": "moderator", "all_servers": True}).status_code == 400
    two.admin.put("/api/admins/sam/access", json={"role": "admin"})
    assert two.mod.put("/api/admins/admin/access", json={"role": "moderator", "all_servers": True}).status_code == 200
    assert two.mod.put("/api/admins/admin/access", json={"role": "admin"}).status_code == 200


def test_last_admin_cannot_be_removed(admin):
    mod = make_staff(admin, "sam", all_servers=True)
    assert admin.c.delete("/api/admins/sam").status_code == 200
    mod2 = make_staff(admin, "pat", all_servers=True)
    assert mod2.delete("/api/admins/admin").status_code == 403
    assert admin.c.delete("/api/admins/admin").status_code == 400                      # yourself


def test_moderator_needs_servers_or_all(admin):
    create(admin, "alpha")
    assert admin.c.post("/api/admins", json={"username": "nobody", "role": "moderator"}).status_code == 400
    assert admin.c.post("/api/admins", json={"username": "ghost", "role": "moderator", "servers": ["nope"]}).status_code == 400
    names = [a["username"] for a in admin.c.get("/api/admins").json()]
    assert "ghost" not in names and "nobody" not in names


def test_removing_a_staff_member_clears_their_servers(two):
    two.admin.delete("/api/admins/sam")
    again = make_staff(two.env, "sam", servers=[two.b])
    assert [s["id"] for s in again.get("/api/servers").json()] == [two.b]


def test_admin_list_shows_roles_and_perms(two):
    rows = {a["username"]: a for a in two.admin.get("/api/admins").json()}
    assert rows["admin"]["role"] == "admin" and rows["sam"]["role"] == "moderator" and rows["sam"]["servers"] == [two.a]
    assert rows["sam"]["perms"] == staff.DEFAULT_PERMS and rows["sam"]["max_memory_gb"] == 0


def test_permission_catalogue_for_the_picker(two):
    c = two.admin.get("/api/staff/permissions").json()
    assert [p["key"] for p in c["perms"]] == list(staff.PERMS) and c["presets"]["basic"] == staff.DEFAULT_PERMS
    assert "advanced" not in c["presets"]["trusted"] and "files" in c["presets"]["trusted"]
    assert two.mod.get("/api/staff/permissions").status_code == 403
