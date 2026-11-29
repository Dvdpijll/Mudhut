"""Assigning players to servers, Minecraft names from the player page,
the admin's emails about them, and the daily name refresh."""
import time

from conftest import RENAMED, wait_job
from test_api import create
from test_player_email import PUBLIC, add, mail_on, wait_mail
from test_players import player_client


def server(admin, sub="survival", **kw):
    sid = create(admin, sub, **kw)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    return sid


def whitelist(admin, sid):
    return [p["name"] for p in admin.c.get(f"/api/servers/{sid}").json()["whitelist"]]


def new_player(admin, name="Josh", mc="", email="josh@example.com", username="josh"):
    p = add(admin, name=name, mc=mc, email=email)
    return p["player"]["id"], player_client(admin, p["link_path"], username=username)


def card(pc, sid):
    return next(s for s in pc.get("/api/play/state").json()["servers"] if s["id"] == sid)


def prove(admin,sid,pid):
    p=dict(admin.app.state.db.one('SELECT * FROM players WHERE id=?',(pid,)))
    row=dict(admin.app.state.db.one('SELECT * FROM servers WHERE id=?',(sid,)))
    text=f"[12:00:00] [User Authenticator #1/INFO]: UUID of player {p['mc_name']} is {p['mc_uuid']}\n[12:00:00] [Server thread/INFO]: Disconnecting {p['mc_name']} (/127.0.0.1:1234): You are not white-listed on this server!"
    return admin.app.state.access.consume(sid,row,text)


def test_assigned_player_is_whitelisted_when_they_confirm_their_name(admin):
    mail_on(admin)
    admin.c.put("/api/notify", json={"smtp_host": "smtp.example.com", "smtp_from": "mudhut@example.com",
                                     "email_to": "admin@example.com"})
    sid = server(admin, whitelist_enabled=True)
    pid, pc = new_player(admin)
    # assigned before they've told us their account: nothing to whitelist yet
    r = admin.c.post(f"/api/players/{pid}/access", json={"server_id": sid, "kind": "whitelist", "on": True}).json()
    assert r["pending_name"] is True and whitelist(admin, sid) == []
    assert admin.c.get("/api/players").json()[0]["assigned_to"] == [sid]
    assert card(pc, sid)["assigned"] is True and card(pc, sid)["you_whitelisted"] is False

    # the player checks, then confirms their name
    assert pc.post("/api/play/mc/check", json={"name": "JoshMC"}).json()["name"] == "JoshMC"
    assert pc.post("/api/play/mc/check", json={"name": "nobody"}).status_code == 400
    r = pc.post("/api/play/mc", json={"name": "JoshMC"}).json()
    assert r["whitelisted_on"] == [] and whitelist(admin,sid)==[]
    assert prove(admin,sid,pid)==[pid]
    assert whitelist(admin, sid) == ["JoshMC"]
    assert card(pc, sid)["you_whitelisted"] is True and pc.get("/api/play/state").json()["me"]["mc_uuid"]
    sent = wait_mail(admin, 1)
    assert sent[0]["to"] == ["admin@example.com"] and "JoshMC" in sent[0]["subject"]
    sent = wait_mail(admin, 2)
    assert any("Whitelisted automatically" in m["html"] and "Survival" in m["text"] for m in sent)

    # un-assigning takes them off again
    admin.c.post(f"/api/players/{pid}/access", json={"server_id": sid, "kind": "whitelist", "on": False})
    assert whitelist(admin, sid) == [] and admin.c.get("/api/players").json()[0]["assigned_to"] == []


def test_assignment_shows_a_hidden_server_to_that_player_only(admin):
    sid = server(admin, show_to_players=False, players_can_wake=True)
    pid, pc = new_player(admin, mc="JoshMC")
    _, other = new_player(admin, name="Sam", mc="SamMC", email="", username="sam")
    assert all(s["id"] != sid for s in pc.get("/api/play/state").json()["servers"])
    admin.c.post(f"/api/players/{pid}/access", json={"server_id": sid, "kind": "whitelist", "on": True})
    assert card(pc, sid)["assigned"] is True
    assert all(s["id"] != sid for s in other.get("/api/play/state").json()["servers"])
    admin.dk.state[sid] = "exited"
    assert pc.post(f"/api/play/{sid}/wake").status_code == 200           # assigned may wake it
    assert other.post(f"/api/play/{sid}/wake").status_code == 404


def test_mc_names_stay_unique(admin):
    sid = server(admin, whitelist_enabled=True)
    pid, pc = new_player(admin, mc="JoshMC")
    _, sam = new_player(admin, name="Sam", mc="", email="", username="sam")
    assert sam.post("/api/play/mc", json={"name": "JoshMC"}).status_code == 200   # lookup is not proof; duplicate pending claims grant nothing
    r = pc.post("/api/play/mc", json={"name": "JoshAlt"}).json()
    assert r["changed"] is True
    assert pc.post("/api/play/mc", json={"name": "joshalt"}).json()["changed"] is False


def test_deleted_player_takes_assignments_with_them(admin):
    sid = server(admin, whitelist_enabled=True)
    pid, pc = new_player(admin, mc="JoshMC")
    admin.c.post(f"/api/players/{pid}/access", json={"server_id": sid, "kind": "whitelist", "on": True})
    admin.c.delete(f"/api/players/{pid}")
    assert admin.app.state.db.one("SELECT count(*) AS n FROM player_servers")["n"] == 0


def test_whitelist_everywhere_assigns_and_daily_refresh_renames(admin):
    s1, s2 = server(admin), server(admin, "creative")
    pid, pc = new_player(admin, mc="JoshMC")
    admin.c.post(f"/api/players/{pid}/whitelist-all")
    assert sorted(admin.c.get("/api/players").json()[0]["assigned_to"]) == sorted([s1, s2])
    assert prove(admin,s1,pid)==[pid]
    uuid = admin.c.get("/api/players").json()[0]["mc_uuid"]
    RENAMED[uuid] = "JoshTheGreat"
    assert admin.app.state.refresh_names() == 1
    assert admin.c.get("/api/players").json()[0]["mc_name"] == "JoshTheGreat"
    assert whitelist(admin, s1) == ["JoshTheGreat"]
    wl = (admin.root / "survival" / "whitelist.json").read_text()
    assert "JoshTheGreat" in wl and uuid in wl


def test_live_data_is_never_cached(admin):
    """Switching between the admin and player pages must show fresh state: every API
    answer says no-store (pack files keep their own long-lived rule)."""
    for path in ("/api/state", "/api/players", "/api/play/state", "/api/servers"):
        assert admin.c.get(path).headers["cache-control"] == "no-store", path
    from fastapi.testclient import TestClient
    anon = TestClient(admin.app)
    assert anon.get("/api/play/state").headers["cache-control"] == "no-store"   # even a 401
    assert admin.c.get("/play").headers["cache-control"] == "no-cache"


PNG_1PX = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                        "1f15c4890000000d49444154789c6360f8cfc0000003010100c9fe92ef"
                        "0000000049454e44ae426082")


def test_player_page_extras_description_featured_and_pictures(admin):
    sid = server(admin, description="Our main world", featured=True)
    pid, pc = new_player(admin, mc="JoshMC")
    admin.c.post(f"/api/players/{pid}/access", json={"server_id": sid, "kind": "whitelist", "on": True})
    s = card(pc, sid)
    assert s["description"] == "Our main world" and s["featured"] is True and s["max_players"] == 10
    assert s["pictures"] == {}
    # upload: real images only, under 1 MB
    assert admin.c.put(f"/api/servers/{sid}/picture", content=b"<svg onload=alert(1)>").status_code == 400
    assert admin.c.put(f"/api/servers/{sid}/picture", content=b"\xff\xd8\xff" + b"x" * 1_000_001).status_code == 413
    r = admin.c.put(f"/api/servers/{sid}/picture", content=PNG_1PX)
    assert r.status_code == 200 and r.json()["pictures"]["banner"].startswith(f"/api/play/{sid}/picture/banner?v=")
    url = card(pc, sid)["pictures"]["banner"]
    got = pc.get(url)
    assert got.status_code == 200 and got.content == PNG_1PX and got.headers["content-type"] == "image/png"
    assert "sandbox" in got.headers["content-security-policy"] and got.headers["x-content-type-options"] == "nosniff"
    assert pc.post("/api/players").status_code == 401                    # players can't upload (admin API)
    # the world's own server-icon.png, if it is a real PNG file (never a link)
    (admin.root / "survival" / "server-icon.png").write_bytes(PNG_1PX)
    assert pc.get(card(pc, sid)["pictures"]["icon"]).content == PNG_1PX
    # without access, the server and its pictures are not there at all
    admin.c.post(f"/api/players/{pid}/access", json={"server_id": sid, "kind": "whitelist", "on": False})
    assert all(s["id"] != sid for s in pc.get("/api/play/state").json()["servers"])
    assert pc.get(url).status_code == 404
    assert admin.c.delete(f"/api/servers/{sid}/picture").json() == {"ok": True}
    assert admin.c.get(f"/api/servers/{sid}").json()["pictures"].get("banner") is None


def test_sync_skips_players_already_whitelisted_while_a_backup_runs(admin):
    """The minute-by-minute access sync used to queue behind every backup and log 'access sync deferred'."""
    sid = server(admin, whitelist_enabled=True)
    pid, pc = new_player(admin)
    admin.c.post(f"/api/players/{pid}/access", json={"server_id": sid, "kind": "whitelist", "on": True})
    pc.post("/api/play/mc", json={"name": "JoshMC"})
    assert prove(admin, sid, pid) == [pid] and whitelist(admin, sid) == ["JoshMC"]
    db = admin.app.state.db
    p = dict(db.one('SELECT * FROM players WHERE id=?', (pid,)))
    with admin.app.state.jobs.guard(sid, 'backup'):
        assert admin.app.state.access.apply(p) == []
    assert not db.one("SELECT 1 FROM history WHERE action='access sync deferred'")
