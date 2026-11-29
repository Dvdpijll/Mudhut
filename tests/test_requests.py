"""Requests: players ask for a mod on a server, or for a whole new server / modpack. (The curated one-click mod lists live in suggestions.py.)"""
from test_api import create
from test_players import add_player, player_client


def setup(admin):
    sid = create(admin)
    p = add_player(admin)
    # Since 0.38 a player only sees servers they are assigned to, so only those can be asked about.
    assert admin.c.post(f"/api/players/{p['player']['id']}/access", json={"server_id": sid, "kind": "whitelist", "on": True}).status_code == 200
    return sid, player_client(admin, p["link_path"])


def test_player_asks_for_a_mod_and_admin_sees_and_answers_it(admin):
    sid, pc = setup(admin)
    r = pc.post("/api/play/suggestions", json={"kind": "mod", "server_id": sid, "title": "  Ultimine   Rewind ",
                                               "link": "https://modrinth.com/mod/ultimine-rewind", "note": "veins"})
    assert r.status_code == 200 and r.json()["state"] == "waiting"
    mine = pc.get("/api/play/suggestions").json()
    assert mine[0]["title"] == "Ultimine Rewind" and mine[0]["server"] and mine[0]["state"] == "waiting"
    seen = admin.c.get("/api/suggestions").json()
    assert seen[0]["player"] == "Josh" and seen[0]["server_id"] == sid and seen[0]["pack"] is False
    assert any(a["kind"] == "suggestions" for a in admin.c.get("/api/home").json()["attention"])
    assert admin.c.post(f"/api/suggestions/{seen[0]['id']}/decide", json={"state": "declined", "reason": "too heavy"}).status_code == 200
    again = pc.get("/api/play/suggestions").json()[0]
    assert again["state"] == "declined" and again["reason"] == "too heavy"
    assert not any(a["kind"] == "suggestions" for a in admin.c.get("/api/home").json()["attention"])


def test_new_server_request_needs_no_server_and_duplicates_collapse(admin):
    sid, pc = setup(admin)
    a = pc.post("/api/play/suggestions", json={"kind": "server", "title": "Skyblock modpack"}).json()
    b = pc.post("/api/play/suggestions", json={"kind": "server", "title": "skyblock MODPACK"}).json()
    assert a["id"] == b["id"]
    assert len(admin.c.get("/api/suggestions").json()) == 1


def test_limits_and_validation(admin):
    sid, pc = setup(admin)
    assert pc.post("/api/play/suggestions", json={"kind": "mod", "title": "Thing"}).status_code == 404       # no server
    assert pc.post("/api/play/suggestions", json={"kind": "mod", "server_id": "nope", "title": "Thing"}).status_code == 404
    assert pc.post("/api/play/suggestions", json={"kind": "server", "title": "x"}).status_code == 422
    assert pc.post("/api/play/suggestions", json={"kind": "server", "title": "Ok", "link": "javascript:alert(1)"}).status_code == 422
    for i in range(5):
        assert pc.post("/api/play/suggestions", json={"kind": "server", "title": f"Idea {i}"}).status_code == 200
    assert pc.post("/api/play/suggestions", json={"kind": "server", "title": "One too many"}).status_code == 429


def test_withdraw_only_your_own_and_only_while_waiting(admin):
    sid, pc = setup(admin)
    rid = pc.post("/api/play/suggestions", json={"kind": "server", "title": "Idea"}).json()["id"]
    other = add_player(admin, name="Sam", mc="SamMC")
    sam = player_client(admin, other["link_path"], username="sam")
    assert sam.delete(f"/api/play/suggestions/{rid}").status_code == 404
    assert pc.delete(f"/api/play/suggestions/{rid}").status_code == 200
    assert pc.get("/api/play/suggestions").json() == []
    assert admin.c.get("/api/suggestions").json() == []
    assert admin.c.post(f"/api/suggestions/{rid}/decide", json={"state": "done"}).status_code == 404


def test_players_cannot_use_admin_routes(admin):
    sid, pc = setup(admin)
    assert pc.get("/api/suggestions").status_code == 401
    assert pc.post("/api/suggestions/1/decide", json={"state": "done"}).status_code == 401


def second_player(admin, sid):
    p = add_player(admin, name="Sam", mc="SamMC")
    assert admin.c.post(f"/api/players/{p['player']['id']}/access", json={"server_id": sid, "kind": "whitelist", "on": True}).status_code == 200
    return player_client(admin, p["link_path"], username="sam")


def test_asking_for_what_someone_already_asked_counts_as_a_vote(admin):
    sid, josh = setup(admin)
    sam = second_player(admin, sid)
    rid = josh.post("/api/play/suggestions", json={"kind": "mod", "server_id": sid, "title": "Create"}).json()["id"]
    r = sam.post("/api/play/suggestions", json={"kind": "mod", "server_id": sid, "title": "create"}).json()
    assert r["id"] == rid and r["joined"] is True
    assert len(admin.c.get("/api/suggestions").json()) == 1                      # still one row for the admin
    [row] = admin.c.get("/api/suggestions").json()
    assert row["votes"] == 2 and row["backers"] == ["Sam"]
    assert josh.get("/api/play/suggestions").json()[0]["votes"] == 2


def test_players_can_back_and_unback_each_others_requests(admin):
    sid, josh = setup(admin)
    sam = second_player(admin, sid)
    rid = josh.post("/api/play/suggestions", json={"kind": "server", "title": "Skyblock"}).json()["id"]
    wanted = sam.get("/api/play/wanted").json()
    assert [(w["title"], w["votes"], w["voted"]) for w in wanted] == [("Skyblock", 1, False)]
    assert josh.get("/api/play/wanted").json() == []                                # your own are not offered back to you
    assert sam.post(f"/api/play/suggestions/{rid}/vote").json()["votes"] == 2
    assert sam.post(f"/api/play/suggestions/{rid}/vote").json()["votes"] == 2      # twice is still one vote
    assert sam.get("/api/play/wanted").json()[0]["voted"] is True
    assert josh.post(f"/api/play/suggestions/{rid}/vote").status_code == 409        # not for your own
    assert sam.delete(f"/api/play/suggestions/{rid}/vote").json()["votes"] == 1
    assert sam.post("/api/play/suggestions/9999/vote").status_code == 404


def test_a_mod_request_on_a_server_you_cannot_see_is_not_offered_or_votable(admin):
    sid, josh = setup(admin)
    other = create(admin, sub="creative")
    p = add_player(admin, name="Sam", mc="SamMC")
    sam = player_client(admin, p["link_path"], username="sam")                     # Sam has no access to either server
    rid = josh.post("/api/play/suggestions", json={"kind": "mod", "server_id": sid, "title": "Create"}).json()["id"]
    assert sam.get("/api/play/wanted").json() == []
    assert sam.post(f"/api/play/suggestions/{rid}/vote").status_code == 404
    assert sam.post("/api/play/suggestions", json={"kind": "mod", "server_id": sid, "title": "Create"}).status_code == 404


def test_answering_a_request_closes_the_voting(admin):
    sid, josh = setup(admin)
    sam = second_player(admin, sid)
    rid = josh.post("/api/play/suggestions", json={"kind": "server", "title": "Skyblock"}).json()["id"]
    assert admin.c.post(f"/api/suggestions/{rid}/decide", json={"state": "declined"}).status_code == 200
    assert sam.get("/api/play/wanted").json() == []
    assert sam.post(f"/api/play/suggestions/{rid}/vote").status_code == 404
