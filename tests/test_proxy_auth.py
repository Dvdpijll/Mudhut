"""Optional sign-in through a reverse proxy header (Authelia, Authentik...)."""
from fastapi.testclient import TestClient

from mudhut.main import player_only


def via(env, ip, **headers):
    """A client whose requests arrive from `ip`, like a proxy would."""
    return TestClient(env.app, client=(ip, 5555), headers={"X-Mudhut": "1", **headers})


def turn_on(admin, trusted="10.0.0.5", header="Remote-User"):
    r = admin.c.put("/api/proxy-auth", json={"enabled": True, "trusted": trusted, "header": header})
    assert r.status_code == 200, r.text


def test_off_by_default_header_is_ignored(admin):
    assert via(admin, "10.0.0.5", **{"Remote-User": "admin"}).get("/api/servers").status_code == 401


def test_trusted_proxy_signs_the_named_admin_in(admin):
    turn_on(admin)
    c = via(admin, "10.0.0.5", **{"Remote-User": "admin"})
    assert c.get("/api/state").json()["user"] == "admin"
    assert c.get("/api/servers").status_code == 200
    assert via(admin, "10.0.0.5", **{"Remote-User": "ADMIN"}).get("/api/servers").status_code == 200   # case-insensitive


def test_other_addresses_cannot_use_the_header(admin):
    turn_on(admin)
    assert via(admin, "10.0.0.6", **{"Remote-User": "admin"}).get("/api/servers").status_code == 401
    assert via(admin, "192.168.1.50", **{"Remote-User": "admin"}).get("/api/servers").status_code == 401


def test_unknown_or_missing_user_gets_nothing(admin):
    turn_on(admin)
    assert via(admin, "10.0.0.5", **{"Remote-User": "stranger"}).get("/api/servers").status_code == 401
    assert via(admin, "10.0.0.5").get("/api/servers").status_code == 401


def test_pending_invite_account_cannot_be_claimed_by_header(admin):
    turn_on(admin)
    admin.c.post("/api/admins", json={"username": "sam"})          # invited, no password yet
    assert via(admin, "10.0.0.5", **{"Remote-User": "sam"}).get("/api/servers").status_code == 401


def test_custom_header_name_and_network(admin):
    turn_on(admin, trusted="172.18.0.0/16", header="X-Forwarded-User")
    assert via(admin, "172.18.4.9", **{"X-Forwarded-User": "admin"}).get("/api/servers").status_code == 200
    assert via(admin, "172.18.4.9", **{"Remote-User": "admin"}).get("/api/servers").status_code == 401


def test_never_honoured_on_the_public_port(admin):
    turn_on(admin)
    # the public wrapper marks the scope, so even a trusted address with the header gets nothing
    seen = {}

    async def probe(scope, receive, send):
        seen["public"] = scope.get("mudhut_public")
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    import asyncio
    asyncio.run(player_only(probe)({"type": "http", "path": "/play", "headers": []}, None, _sink))
    assert seen["public"] is True


async def _sink(message):
    return None


def test_settings_are_checked(admin):
    c = admin.c
    bad = [{"enabled": True, "trusted": ""},                              # on, but nobody trusted
           {"enabled": True, "trusted": "0.0.0.0/0"},                     # the whole internet
           {"enabled": True, "trusted": "10.0.0.0/8"},                    # a whole network
           {"enabled": True, "trusted": "not-an-ip"},
           {"enabled": True, "trusted": "10.0.0.5", "header": "Cookie"},
           {"enabled": True, "trusted": "10.0.0.5", "header": "bad header!"}]
    for b in bad:
        assert c.put("/api/proxy-auth", json=b).status_code == 400, b
    assert c.get("/api/proxy-auth").json()["enabled"] is False


def test_status_shows_what_mudhut_sees(admin):
    turn_on(admin)
    r = via(admin, "10.0.0.5", **{"Remote-User": "admin"}).get("/api/proxy-auth").json()
    assert r["your_address"] == "10.0.0.5" and r["header_seen"] == "admin" and r["enabled"] is True


def test_turning_it_off_stops_it(admin):
    turn_on(admin)
    admin.c.put("/api/proxy-auth", json={"enabled": False, "trusted": "10.0.0.5"})
    assert via(admin, "10.0.0.5", **{"Remote-User": "admin"}).get("/api/servers").status_code == 401
