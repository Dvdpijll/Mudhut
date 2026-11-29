"""Requests v2 (planned, replies, problems, link check, everyone told), events, "email me when", player profiles."""
import datetime as dt
import time

from mudhut import mods
from test_api import create
from test_player_email import mail_on, wait_mail
from test_players import add_player, player_client


def player(admin, sid, name="Josh", mc="JoshMC", username="josh", email="", proven=True):
    p = add_player(admin, name=name, mc=mc)
    pid = p["player"]["id"]
    if sid:
        assert admin.c.post(f"/api/players/{pid}/access", json={"server_id": sid, "kind": "whitelist", "on": True}).status_code == 200
    c = player_client(admin, p["link_path"], username=username)
    db = admin.app.state.db
    if email:
        db.x("UPDATE players SET email=? WHERE id=?", (email, pid))
    if proven:
        db.x("UPDATE players SET proven_at=?, mc_uuid=? WHERE id=?", (time.time(), f"uuid-{username}", pid))
    return pid, c


# ---- requests -------------------------------------------------------------------------
def test_planned_stays_open_and_everyone_who_backed_it_hears(admin):
    sid = create(admin)
    mail_on(admin)
    _, josh = player(admin, sid, email="josh@example.com")
    _, sam = player(admin, sid, name="Sam", mc="SamMC", username="sam", email="sam@example.com")
    rid = josh.post("/api/play/suggestions", json={"kind": "server", "title": "Skyblock"}).json()["id"]
    assert sam.post(f"/api/play/suggestions/{rid}/vote").status_code == 200
    n = len(wait_mail(admin, 1))
    assert admin.c.post(f"/api/suggestions/{rid}/decide", json={"state": "planned", "reason": "Next weekend"}).status_code == 200
    sent = wait_mail(admin, n + 2)[n:]
    assert {m["to"][0] for m in sent} == {"josh@example.com", "sam@example.com"}
    assert any("backed" in m["subject"] for m in sent) and all("planned" in m["subject"] for m in sent)
    # still open: can be backed by others, and appears in Sam's own list as backed
    mine = sam.get("/api/play/suggestions").json()
    assert mine[0]["id"] == rid and mine[0]["mine"] is False and mine[0]["state"] == "planned"
    assert admin.c.post(f"/api/suggestions/{rid}/decide", json={"state": "done"}).status_code == 200
    assert len(wait_mail(admin, n + 4)) == n + 4


def test_replies_from_asker_backer_and_admin_only(admin):
    sid = create(admin)
    _, josh = player(admin, sid)
    _, sam = player(admin, sid, name="Sam", mc="SamMC", username="sam")
    _, kid = player(admin, sid, name="Kid", mc="KidMC", username="kid")
    rid = josh.post("/api/play/suggestions", json={"kind": "server", "title": "Skyblock"}).json()["id"]
    assert kid.post(f"/api/play/suggestions/{rid}/replies", json={"body": "hi"}).status_code == 404     # not theirs, not backed
    sam.post(f"/api/play/suggestions/{rid}/vote")
    assert sam.post(f"/api/play/suggestions/{rid}/replies", json={"body": "  me   too  "}).status_code == 200
    assert admin.c.post(f"/api/suggestions/{rid}/replies", json={"body": "Which one?"}).status_code == 200
    r = josh.post(f"/api/play/suggestions/{rid}/replies", json={"body": "SkyFactory 4"}).json()["replies"]
    assert [(x["author"], x["admin"], x["body"]) for x in r] == [("Sam", False, "me too"), ("admin", True, "Which one?"), ("Josh", False, "SkyFactory 4")]
    assert admin.c.get("/api/suggestions").json()[0]["replies"][1]["body"] == "Which one?"
    assert josh.post(f"/api/play/suggestions/{rid}/replies", json={"body": ""}).status_code == 422


def test_problem_reports_need_a_server_and_reach_the_admin(admin):
    sid = create(admin)
    mail_on(admin)
    admin.c.put("/api/notify", json={"smtp_host": "smtp.example.com", "smtp_from": "mudhut@example.com", "email_to": "admin@example.com"})
    _, josh = player(admin, sid)
    assert josh.post("/api/play/suggestions", json={"kind": "problem", "title": "Lag at spawn"}).status_code == 404
    r = josh.post("/api/play/suggestions", json={"kind": "problem", "server_id": sid, "title": "Lag at spawn", "note": "since 8pm"})
    assert r.status_code == 200
    assert any("reported a problem" in m["subject"] for m in wait_mail(admin, 1))
    assert admin.c.get("/api/suggestions").json()[0]["kind"] == "problem"


def test_a_modrinth_link_is_kept_for_one_click_add(admin):
    sid = create(admin)
    _, josh = player(admin, sid)
    josh.post("/api/play/suggestions", json={"kind": "mod", "server_id": sid, "title": "Create", "link": "https://modrinth.com/mod/create/versions"})
    josh.post("/api/play/suggestions", json={"kind": "mod", "server_id": sid, "title": "JEI", "link": "https://www.curseforge.com/minecraft/mc-mods/jei"})
    got = {x["title"]: x["project"] for x in admin.c.get("/api/suggestions").json()}
    assert got == {"Create": "create", "JEI": ""}


def test_modcheck_says_whether_the_mod_fits_this_server(admin, monkeypatch):
    plain = create(admin)
    sid = create(admin, "modded", type="FABRIC")
    _, josh = player(admin, sid)
    admin.c.post(f"/api/players/{admin.app.state.db.one('SELECT id FROM players')['id']}/access",
                 json={"server_id": plain, "kind": "whitelist", "on": True})
    calls = []

    def fake_get(path, params=None):
        calls.append(path)
        if path == "/project/sodium":
            return {"id": "AANobbMI", "slug": "sodium", "title": "Sodium", "project_type": "mod", "icon_url": "https://x/i.png"}
        if path == "/project/AANobbMI":
            return {"id": "AANobbMI", "slug": "sodium", "title": "Sodium", "project_type": "mod"}
        if path == "/project/AANobbMI/version":
            return []                       # nothing for this server's version + loader
        raise RuntimeError("404")
    monkeypatch.setattr(mods, "_get", fake_get)
    r = josh.get("/api/play/modcheck", params={"server_id": sid, "link": "https://modrinth.com/mod/sodium"}).json()
    assert r["ok"] and r["title"] == "Sodium" and r["fits"] is False and "can't be added" in r["message"], r
    v = josh.get("/api/play/modcheck", params={"server_id": plain, "link": "https://modrinth.com/mod/sodium"}).json()
    assert v["fits"] is False and "plain Minecraft" in v["message"]
    n = len(calls)
    josh.get("/api/play/modcheck", params={"server_id": sid, "link": "https://modrinth.com/mod/sodium"})
    assert len(calls) == n                  # cached
    bad = josh.get("/api/play/modcheck", params={"server_id": sid, "link": "https://modrinth.com/mod/nope"}).json()
    assert bad["ok"] is False
    assert josh.get("/api/play/modcheck", params={"server_id": sid, "link": "https://example.com"}).json()["ok"] is False
    assert josh.get("/api/play/modcheck", params={"server_id": "other", "link": "x"}).status_code == 404


# ---- events ---------------------------------------------------------------------------
def test_events_and_news_show_to_the_right_players_and_take_rsvps(admin):
    sid = create(admin)
    other = create(admin, "creative")
    _, josh = player(admin, sid, email="josh@example.com")
    _, sam = player(admin, other, name="Sam", mc="SamMC", username="sam")
    mail_on(admin)
    soon = time.time() + 86400
    e1 = admin.c.post("/api/events", json={"title": "Survival reset", "starts_at": soon, "server_id": sid, "email": True}).json()["id"]
    admin.c.post("/api/events", json={"title": "New modpack soon", "body": "Friday!"})
    admin.c.post("/api/events", json={"title": "Long ago", "starts_at": time.time() - 86400})
    jt = [e["title"] for e in josh.get("/api/play/state").json()["events"]]
    st = [e["title"] for e in sam.get("/api/play/state").json()["events"]]
    assert jt == ["Survival reset", "New modpack soon"] and st == ["New modpack soon"]
    assert any(m["to"] == ["josh@example.com"] and "Survival reset" in m["subject"] for m in wait_mail(admin, 1))
    assert josh.post(f"/api/play/events/{e1}/rsvp").status_code == 200
    ev = josh.get("/api/play/state").json()["events"][0]
    assert ev["me_going"] and ev["going"][0]["name"] == "Josh"
    assert sam.post(f"/api/play/events/{e1}/rsvp").status_code == 404            # can't see that server
    news = josh.get("/api/play/state").json()["events"][1]["id"]
    assert josh.post(f"/api/play/events/{news}/rsvp").status_code == 404          # news has no date to come to
    # sending the email twice is refused quietly: editing does not mail again
    n = len(admin.mail.sent)
    admin.c.put(f"/api/events/{e1}", json={"title": "Survival reset!", "starts_at": soon, "server_id": sid, "email": True})
    time.sleep(0.2)
    assert len(admin.mail.sent) == n
    assert admin.c.delete(f"/api/events/{e1}").status_code == 200
    assert [e["title"] for e in josh.get("/api/play/state").json()["events"]] == ["New modpack soon"]


# ---- email me when ----------------------------------------------------------------------
def test_back_online_is_one_shot_and_needs_an_email(admin):
    sid = create(admin)
    _, josh = player(admin, sid)
    assert josh.post("/api/play/watch", json={"kind": "online", "target": sid}).status_code == 400   # no email yet
    admin.app.state.db.x("UPDATE players SET email='josh@example.com'")
    assert josh.post("/api/play/watch", json={"kind": "online", "target": sid}).status_code == 200
    assert josh.get("/api/play/state").json()["watching_online"] == [sid]
    mail_on(admin)
    mon = admin.app.state.monitor
    s = admin.app.state.db.one("SELECT settings FROM servers WHERE id=?", (sid,))
    from mudhut.models import ServerSettings
    mon.on_online(sid, ServerSettings.model_validate_json(s["settings"]))
    assert any("is back online" in m["subject"] for m in wait_mail(admin, 1))
    assert josh.get("/api/play/state").json()["watching_online"] == []


def test_friend_joined_email_with_cooldown_and_visibility(admin):
    sid = create(admin)
    other = create(admin, "creative")
    _, josh = player(admin, sid, email="josh@example.com")
    player(admin, sid, name="Sam", mc="SamMC", username="sam")
    player(admin, other, name="Kid", mc="KidMC", username="kid")
    assert josh.post("/api/play/watch", json={"kind": "friend", "target": "KidMC"}).status_code == 404   # no shared server
    assert josh.post("/api/play/watch", json={"kind": "friend", "target": "SamMC"}).status_code == 200
    mail_on(admin)
    mon = admin.app.state.monitor
    from mudhut.models import ServerSettings
    st = ServerSettings.model_validate_json(admin.app.state.db.one("SELECT settings FROM servers WHERE id=?", (sid,))["settings"])
    mon.on_joined(sid, st, ["SamMC"])
    assert any(m["subject"] == f"SamMC just joined {st.name}" for m in wait_mail(admin, 1))
    n = len(admin.mail.sent)
    mon.on_joined(sid, st, ["SamMC"])          # inside the cooldown
    time.sleep(0.2)
    assert len(admin.mail.sent) == n
    assert josh.post("/api/play/watch", json={"kind": "friend", "target": "SamMC", "on": False}).status_code == 200


# ---- people ----------------------------------------------------------------------------
def test_people_share_a_server_and_hidden_stay_hidden(admin):
    sid = create(admin)
    other = create(admin, "creative")
    _, josh = player(admin, sid)
    sam_id, _ = player(admin, sid, name="Sam", mc="SamMC", username="sam")
    player(admin, other, name="Kid", mc="KidMC", username="kid")
    shy_id, _ = player(admin, sid, name="Shy", mc="ShyMC", username="shy")
    player(admin, sid, name="New", mc="NewMC", username="newbie", proven=False)
    admin.app.state.db.x("UPDATE players SET stats_hidden=1 WHERE id=?", (shy_id,))
    names = {p["name"]: p["you"] for p in josh.get("/api/play/people").json()}
    assert names == {"Josh": True, "Sam": False}
    assert josh.get(f"/api/play/people/{shy_id}").status_code == 404


def test_profile_has_days_and_badges(admin):
    sid = create(admin)
    _, josh = player(admin, sid)
    sam_id, _ = player(admin, sid, name="Sam", mc="SamMC", username="sam")
    db = admin.app.state.db
    tz = admin.app.state.monitor.tz
    for i in range(6):
        day = (dt.datetime.now(tz).date() - dt.timedelta(days=i)).isoformat()
        db.x("INSERT INTO playtime(server_id, name, day, seconds) VALUES(?,?,?,?)", (sid, "SamMC", day, 3600))
    p = josh.get(f"/api/play/people/{sam_id}").json()
    assert len(p["days"]) == 14 and p["days"][-1]["seconds"] == 3600 and p["week_seconds"] == 6 * 3600
    assert "regular" in {b["key"] for b in p["badges"]} and p["can_watch"] is True
    assert josh.get("/api/play/people").json()[1]["week_seconds"] == 6 * 3600
