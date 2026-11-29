from fastapi.testclient import TestClient

from conftest import wait_job
from test_api import create


def add_player(admin, name="Josh", mc="JoshMC"):
    r = admin.c.post("/api/players", json={"name": name, "mc_name": mc})
    assert r.status_code == 200, r.text
    return r.json()


def give_access(admin, player, *server_ids):
    """Access without a whitelist entry: the server just becomes visible to that player."""
    for sid in server_ids:
        admin.app.state.db.x("INSERT OR IGNORE INTO player_servers(player_id, server_id, assigned_at) VALUES(?,?,?)",
                             (player["player"]["id"], sid, 1.0))


def token_of(link_path):
    return link_path.rsplit("/", 1)[1]


def player_client(admin, link_path, username="josh", password="diamonds123"):
    """Open the invite link and create the account, like a new player would."""
    c = TestClient(admin.app, headers={"X-Mudhut": "1"})
    r = c.get(link_path, follow_redirects=False)
    token = token_of(link_path)
    assert r.status_code == 303 and r.headers["location"] == f"/play#invite={token}"
    assert c.post("/api/play/invite", json={"token": token}).json()["reset"] is False
    r = c.post("/api/play/setup", json={"token": token, "username": username, "password": password})
    assert r.status_code == 200, r.text
    return c


def signed_in(admin, username="josh", password="diamonds123"):
    c = TestClient(admin.app, headers={"X-Mudhut": "1"})
    r = c.post("/api/play/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return c


def test_player_link_logs_in_and_sees_servers(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    p = add_player(admin)
    assert p["link_path"].startswith("/join/") and p["player"]["mc_name"] == "JoshMC"
    give_access(admin, p, sid)
    pc = player_client(admin, p["link_path"])
    data = pc.get("/api/play/state").json()
    assert data["me"]["name"] == "Josh" and data["me"]["admin"] is False
    srv = data["servers"][0]
    assert srv["address"] == "survival.mc.example.com" and srv["state"] == "running"
    assert srv["players"]["players"] == ["Steve"]
    assert srv["you_whitelisted"] is False            # not on the list yet
    assert srv["join"]["kind"] == "vanilla"
    # the player can't touch admin endpoints
    assert pc.get("/api/servers").status_code == 401
    assert pc.post(f"/api/servers/{sid}/power/stop").status_code == 401


def test_without_link_player_page_is_locked(env):
    c = TestClient(env.app, headers={"X-Mudhut": "1"})
    assert c.get("/api/play/state").status_code == 401
    assert c.get("/join/not-a-real-token", follow_redirects=False).status_code == 404
    assert c.get("/play").status_code == 200       # the page itself loads and explains


def test_invite_is_one_time_then_sign_in_anywhere(admin):
    p = add_player(admin)
    first = player_client(admin, p["link_path"])
    assert first.get("/api/play/state").json()["me"]["username"] == "josh"
    # the invite can't be used twice
    c = TestClient(admin.app, headers={"X-Mudhut": "1"})
    assert c.get(p["link_path"], follow_redirects=False).status_code == 404
    assert c.post("/api/play/setup", json={"token": token_of(p["link_path"]), "username": "x" * 5,
                                           "password": "hijacked1"}).status_code == 404
    # second device signs in with the account (username is case-insensitive)
    second = signed_in(admin, "JOSH")
    assert second.get("/api/play/state").status_code == 200
    assert TestClient(admin.app, headers={"X-Mudhut": "1"}).post(
        "/api/play/login", json={"username": "josh", "password": "wrong-one"}).status_code == 401
    listed = admin.c.get("/api/players").json()[0]
    assert listed["has_account"] and listed["username"] == "josh" and not listed["invite_open"]


def test_password_change_signs_out_other_devices(admin):
    p = add_player(admin)
    a = player_client(admin, p["link_path"])
    b = signed_in(admin)
    assert a.post("/api/play/password", json={"current": "nope", "new": "emeralds456"}).status_code == 400
    assert a.post("/api/play/password", json={"current": "diamonds123", "new": "emeralds456"}).status_code == 200
    assert a.get("/api/play/state").status_code == 200      # this device stays in
    assert b.get("/api/play/state").status_code == 401      # the other is signed out
    signed_in(admin, password="emeralds456")


def test_reset_link_keeps_username_and_signs_out_everywhere(admin):
    p = add_player(admin)
    old = player_client(admin, p["link_path"])
    r = admin.c.post(f"/api/players/{p['player']['id']}/link").json()
    assert r["kind"] == "reset"
    c = TestClient(admin.app, headers={"X-Mudhut": "1"})
    tok = token_of(r["link_path"])
    assert c.post("/api/play/invite", json={"token": tok}).json() == {"name": "Josh", "username": "josh", "reset": True}
    c.post("/api/play/setup", json={"token": tok, "username": "ignored", "password": "newpass999"})
    assert old.get("/api/play/state").status_code == 401
    assert c.get("/api/play/state").json()["me"]["username"] == "josh"
    signed_in(admin, password="newpass999")


def test_switch_off_and_on(admin):
    p = add_player(admin)
    pc = player_client(admin, p["link_path"])
    pid = p["player"]["id"]
    admin.c.post(f"/api/players/{pid}/revoke")
    assert pc.get("/api/play/state").status_code == 401
    r = TestClient(admin.app, headers={"X-Mudhut": "1"}).post(
        "/api/play/login", json={"username": "josh", "password": "diamonds123"})
    assert r.status_code == 403
    admin.c.post(f"/api/players/{pid}/enable")
    signed_in(admin)


def test_usernames_are_unique_and_validated(admin):
    a, b = add_player(admin, "Josh", ""), add_player(admin, "Sam", "")
    player_client(admin, a["link_path"], username="josh")
    c = TestClient(admin.app, headers={"X-Mudhut": "1"})
    tok = token_of(b["link_path"])
    assert c.post("/api/play/setup", json={"token": tok, "username": "Josh", "password": "abcdefgh"}).status_code == 409
    assert c.post("/api/play/setup", json={"token": tok, "username": "a b", "password": "abcdefgh"}).status_code == 400
    assert c.post("/api/play/setup", json={"token": tok, "username": "sam", "password": "short"}).status_code == 422
    assert c.post("/api/play/setup", json={"token": tok, "username": "sam", "password": "abcdefgh"}).status_code == 200


def test_expired_invite(admin):
    p = add_player(admin)
    admin.app.state.db.x("UPDATE players SET token_expires=1")
    c = TestClient(admin.app, headers={"X-Mudhut": "1"})
    assert c.get(p["link_path"], follow_redirects=False).status_code == 404
    assert c.post("/api/play/invite", json={"token": token_of(p["link_path"])}).status_code == 404
    assert not admin.c.get("/api/players").json()[0]["invite_open"]


def test_hidden_servers_and_wake_rules(admin):
    a = create(admin, "survival")
    b = create(admin, "secret", show_to_players=False)
    for sid in (a, b):
        wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    p = add_player(admin)
    pc = player_client(admin, p["link_path"])
    assert pc.get("/api/play/state").json()["servers"] == []           # no access to anything: nothing is shown
    give_access(admin, p, a)
    assert [s["id"] for s in pc.get("/api/play/state").json()["servers"]] == ["survival"]
    # the admin's preview shows every server
    prev = admin.c.get("/api/play/state").json()
    assert prev["me"]["admin"] and {s["id"] for s in prev["servers"]} == {"survival", "secret"}

    admin.dk.state[a] = "exited"
    assert pc.get("/api/play/state").json()["servers"][0]["can_wake"] is True
    r = pc.post(f"/api/play/{a}/wake")
    assert r.status_code == 200 and admin.dk.state[a] == "running"
    assert pc.post(f"/api/play/{b}/wake").status_code == 404     # hidden = not there at all, same as a world that does not exist
    hist = admin.c.get(f"/api/servers/{a}/history").json()
    assert hist[0]["actor"] == "player:Josh"


def test_whitelist_everywhere(admin):
    a, b = create(admin, "survival"), create(admin, "creative")
    p = add_player(admin)
    r = admin.c.post(f"/api/players/{p['player']['id']}/whitelist-all").json()
    assert sorted(r["added_to"]) == ["creative", "survival"]
    assert sorted(admin.c.post(f"/api/players/{p['player']['id']}/whitelist-all").json()["added_to"]) == ["creative","survival"]
    listed = admin.c.get("/api/players").json()[0]
    assert listed["whitelisted_on"] == []
    assert sorted(listed["assigned_to"]) == ["creative","survival"]
    pc = player_client(admin, p["link_path"])
    assert all(not s["you_whitelisted"] for s in pc.get("/api/play/state").json()["servers"])


def test_player_without_mc_name_cannot_be_whitelisted(admin):
    p = add_player(admin, mc="")
    assert admin.c.post(f"/api/players/{p['player']['id']}/whitelist-all").json()["pending_name"] is True


def test_bad_minecraft_name_rejected(admin):
    assert admin.c.post("/api/players", json={"name": "X", "mc_name": "nobody"}).status_code == 400


def test_player_settings_dont_need_apply(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    admin.c.put(f"/api/servers/{sid}", json={**s, "show_to_players": False, "players_can_wake": False})
    assert admin.c.get(f"/api/servers/{sid}").json()["pending"] == []


def test_modpack_join_info(admin, monkeypatch):
    from mudhut import packs
    monkeypatch.setattr(packs, "modrinth_mrpack_url", lambda v: f"https://cdn.modrinth.com/{v}.mrpack")
    create(admin, "modded", pack_source="modrinth", modrinth_project="cobblemon-fabric",
           modrinth_version="AbC", pack_label="Cobblemon 1.8.1")
    create(admin, "cf", pack_source="curseforge", cf_slug="atm10", cf_file_id="123")
    joins = {s["id"]: s["join"] for s in admin.c.get("/api/play/state").json()["servers"]}
    assert joins["modded"]["download"] == "https://cdn.modrinth.com/AbC.mrpack"
    assert joins["cf"]["page"].endswith("/modpacks/atm10/files/123")


def test_old_database_gains_account_columns(tmp_path):
    import sqlite3
    from mudhut.db import DB
    old = sqlite3.connect(tmp_path / "mudhut.db")
    old.execute("CREATE TABLE players (id INTEGER PRIMARY KEY, name TEXT NOT NULL, mc_name TEXT NOT NULL DEFAULT '', "
                "mc_uuid TEXT NOT NULL DEFAULT '', token_hash TEXT, created_at REAL NOT NULL, last_seen REAL, "
                "revoked INTEGER NOT NULL DEFAULT 0)")
    old.execute("INSERT INTO players(name, created_at) VALUES('Josh', 1)")
    old.commit(); old.close()
    db = DB(tmp_path / "mudhut.db")
    r = db.one("SELECT * FROM players")
    assert r["name"] == "Josh" and r["pw_hash"] is None and r["session_ver"] == 0
    DB(tmp_path / "mudhut.db")   # second open is a no-op


def test_deleted_players_cookie_does_not_carry_over_to_a_new_player(admin):
    # SQLite reuses the id of a deleted newest row: the old cookie must not match the new player.
    karl = add_player(admin, "Karl", "KarlMC")
    karl_browser = player_client(admin, karl["link_path"], "karl", "karlpass123")
    admin.c.delete(f"/api/players/{karl['player']['id']}")
    dave = add_player(admin, "Dave", "DaveMC")
    assert dave["player"]["id"] == karl["player"]["id"]     # the case being guarded
    player_client(admin, dave["link_path"], "dave", "davepass123")
    assert karl_browser.get("/api/play/state").status_code == 401


def test_players_cant_wake_a_server_mid_job(admin):
    import threading
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    admin.dk.state[sid] = "exited"
    p = add_player(admin)
    give_access(admin, p, sid)
    pc = player_client(admin, p["link_path"])
    gate = threading.Event()
    admin.app.state.jobs.start(sid, "restore", lambda p: gate.wait(5) and "done")
    try:
        assert pc.post(f"/api/play/{sid}/wake").status_code == 409
    finally:
        gate.set()


def test_a_server_is_shown_only_to_people_with_access_whatever_its_visibility_setting(admin):
    sid = create(admin, "survival")                      # show_to_players is on (the default)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    p = add_player(admin)
    pc = player_client(admin, p["link_path"])
    assert pc.get("/api/play/state").json()["servers"] == []
    assert pc.get(f"/api/play/{sid}/picture/icon").status_code == 404
    assert pc.get(f"/api/play/{sid}/map/").status_code in (404, 405)
    give_access(admin, p, sid)
    assert [s["id"] for s in pc.get("/api/play/state").json()["servers"]] == [sid]
    # taking access away hides it again
    admin.app.state.db.x("DELETE FROM player_servers")
    assert pc.get("/api/play/state").json()["servers"] == []
