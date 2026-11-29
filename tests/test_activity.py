"""Join and leave posts to a friends' channel."""
import pytest

from mudhut import activity, push
from mudhut.models import ServerSettings
from test_api import create

NOW = 7_000_000


def rig(admin, joins=True, leaves=True):
    """A server, a recording channel, posts sent at once; returns (sid, monitor, sent, who_is_on)."""
    sid = create(admin, name="Survival")
    admin.dk.state[sid] = "running"
    db = admin.app.state.db
    db.set_meta("activity_url", "https://discord.com/api/webhooks/1/abc")
    db.set_meta("activity_format", "discord")
    db.set_meta("activity_joins", "1" if joins else "0")
    db.set_meta("activity_leaves", "1" if leaves else "0")
    mon = admin.app.state.monitor
    sent = []
    mon.send_push = lambda url, fmt, title, text, level="warn": sent.append((fmt, title, text, level))
    mon._run = lambda f: f()
    who = {"names": []}
    mon.players_online = lambda s, row: {"online": len(who["names"]), "players": list(who["names"])}
    return sid, mon, sent, who


def look(mon, sid, now):
    row = mon.db.one("SELECT * FROM servers WHERE id=?", (sid,))
    mon.sample(sid, dict(row), ServerSettings.model_validate_json(row["settings"]), now)


def test_joins_and_leaves_are_posted_with_how_long_they_played(admin):
    sid, mon, sent, who = rig(admin)
    look(mon, sid, NOW)                                              # the first look only learns who is on
    who["names"] = ["Josh"]; look(mon, sid, NOW + 60)
    assert sent == [("discord", "Josh joined Survival", "The first one on.", "info")]
    who["names"] = ["Josh", "Sam"]; look(mon, sid, NOW + 120)
    assert sent[-1][1] == "Sam joined Survival" and sent[-1][2] == "2 online now."
    who["names"] = ["Sam"]; look(mon, sid, NOW + 60 + 25 * 60)
    assert sent[-1][1] == "Sam joined Survival"                      # a leave is held back for two minutes, in case it is a dropped connection
    look(mon, sid, NOW + 60 + 25 * 60 + 120)
    assert sent[-1][1] == "Josh left Survival" and "Played 25 minutes." in sent[-1][2] and "1 still online." in sent[-1][2]
    who["names"] = []; look(mon, sid, NOW + 60 + 30 * 60); look(mon, sid, NOW + 60 + 30 * 60 + 120)
    assert sent[-1][1] == "Sam left Survival" and "Nobody is on now." in sent[-1][2]


def test_two_at_once_are_one_post(admin):
    sid, mon, sent, who = rig(admin)
    look(mon, sid, NOW)
    who["names"] = ["Sam", "Josh", "Ana"]; look(mon, sid, NOW + 60)
    assert len(sent) == 1 and sent[0][1] == "Ana, Josh and Sam joined Survival"


def test_the_first_look_after_mudhut_starts_posts_nothing(admin):
    sid, mon, sent, who = rig(admin)
    who["names"] = ["Josh", "Sam"]
    look(mon, sid, NOW)
    assert sent == []
    look(mon, sid, NOW + 60)
    assert sent == []                                                # still the same two


def test_a_quick_reconnect_posts_nothing_at_all_and_stays_one_session(admin):
    sid, mon, sent, who = rig(admin)
    look(mon, sid, NOW)
    who["names"] = ["Josh"]; look(mon, sid, NOW + 60); assert len(sent) == 1
    who["names"] = []; look(mon, sid, NOW + 120)
    who["names"] = ["Josh"]; look(mon, sid, NOW + 180)               # back inside two minutes: a dropped connection
    assert len(sent) == 1                                            # no "left", no second "joined"
    who["names"] = []; look(mon, sid, NOW + 240)
    look(mon, sid, NOW + 270); assert len(sent) == 1                 # still inside the quiet time
    look(mon, sid, NOW + 240 + 120)
    assert [s[1] for s in sent] == ["Josh joined Survival", "Josh left Survival"] and "Played 3 minutes." in sent[-1][2]   # one session, from the first join
    who["names"] = ["Josh"]; look(mon, sid, NOW + 240 + 600)         # back much later: announced
    assert sent[-1][1] == "Josh joined Survival" and len(sent) == 3


def test_a_server_that_stops_while_a_leave_is_held_posts_no_leave(admin):
    sid, mon, sent, who = rig(admin)
    look(mon, sid, NOW)
    who["names"] = ["Josh"]; look(mon, sid, NOW + 60)
    who["names"] = []; look(mon, sid, NOW + 120); sent.clear()
    admin.dk.state[sid] = "exited"; look(mon, sid, NOW + 180)
    admin.dk.state[sid] = "running"; look(mon, sid, NOW + 400)
    assert sent == []


def test_a_broken_step_is_logged_not_swallowed(admin, caplog):
    import logging
    sid, mon, sent, who = rig(admin)
    def boom(*a):
        raise RuntimeError("database is locked")
    mon._hidden = boom
    look(mon, sid, NOW)
    with caplog.at_level(logging.WARNING, logger="mudhut.monitor"):
        who["names"] = ["Josh"]; look(mon, sid, NOW + 60)
    assert any("track_activity" in r.getMessage() and "database is locked" in r.getMessage() for r in caplog.records)


def test_a_dropped_post_is_logged(admin, caplog):
    import logging
    sid, mon, sent, who = rig(admin)
    with caplog.at_level(logging.INFO, logger="mudhut.monitor"):
        for i in range(activity.CAP[0] + 2):
            mon.post_activity("t", "x", NOW + i)
    assert len(sent) == activity.CAP[0] and any("dropped" in r.getMessage() for r in caplog.records)


def test_the_two_switches_work_separately(admin):
    sid, mon, sent, who = rig(admin, joins=False, leaves=True)
    look(mon, sid, NOW)
    who["names"] = ["Josh"]; look(mon, sid, NOW + 60)
    assert sent == []
    who["names"] = []; look(mon, sid, NOW + 120); look(mon, sid, NOW + 240)
    assert [s[1] for s in sent] == ["Josh left Survival"]


def test_nothing_is_posted_without_a_channel(admin):
    sid, mon, sent, who = rig(admin)
    admin.app.state.db.set_meta("activity_url", "")
    look(mon, sid, NOW)
    who["names"] = ["Josh"]; look(mon, sid, NOW + 60)
    assert sent == []


def test_a_stopped_server_does_not_announce_everyone_leaving(admin):
    sid, mon, sent, who = rig(admin)
    look(mon, sid, NOW)
    who["names"] = ["Josh"]; look(mon, sid, NOW + 60); sent.clear()
    admin.dk.state[sid] = "exited"; look(mon, sid, NOW + 120)
    assert sent == []
    admin.dk.state[sid] = "running"; who["names"] = ["Josh"]; look(mon, sid, NOW + 120 + 600)
    assert [s[1] for s in sent] == ["Josh joined Survival"]          # but a join after the restart is announced


def test_a_failed_player_count_says_nothing(admin):
    sid, mon, sent, who = rig(admin)
    look(mon, sid, NOW)
    who["names"] = ["Josh"]; look(mon, sid, NOW + 60); sent.clear()
    mon.players_online = lambda s, row: None                         # rcon did not answer
    look(mon, sid, NOW + 120)
    assert sent == []


def test_names_that_are_not_minecraft_names_are_never_announced(admin):
    sid, mon, sent, who = rig(admin)
    look(mon, sid, NOW)
    who["names"] = ["@everyone", "Josh<script>", "x" * 40, "Real_Name1"]; look(mon, sid, NOW + 60)
    assert [s[1] for s in sent] == ["Real_Name1 joined Survival"]


def test_a_player_who_hides_their_stats_is_not_announced(admin):
    sid, mon, sent, who = rig(admin)
    db = admin.app.state.db
    r = admin.c.post("/api/players", json={"name": "Quiet", "mc_name": "QuietMC", "email": "q@example.com"}).json()
    db.x("UPDATE players SET proven_at=1, stats_hidden=1 WHERE id=?", (r["player"]["id"],))
    look(mon, sid, NOW)
    who["names"] = ["QuietMC", "Loud"]; look(mon, sid, NOW + 60)
    assert [s[1] for s in sent] == ["Loud joined Survival"]
    who["names"] = ["Loud"]; look(mon, sid, NOW + 120); look(mon, sid, NOW + 300)
    assert len(sent) == 1                                            # and the hidden one leaving is not announced either


def test_a_flood_is_capped_and_a_down_channel_does_not_break_the_monitor(admin):
    sid, mon, sent, who = rig(admin)
    look(mon, sid, NOW)
    for i in range(30):
        who["names"] = [f"P{i}"]; look(mon, sid, NOW + 5 * (i + 1))      # 60 posts wanted inside 150 seconds
    assert len(sent) <= activity.CAP[0]

    def down(*a, **k):
        raise push.PushError("down")
    mon.send_push = down
    who["names"] = ["After"]; look(mon, sid, NOW + 60 * 200)         # must not raise


def test_the_settings_keep_the_address_secret_and_can_clear_it(admin):
    n = admin.c.get("/api/notify").json()
    assert n["has_activity"] is False and n["activity_joins"] is True and n["activity_leaves"] is True
    r = admin.c.put("/api/notify", json={"activity_url": "https://discord.com/api/webhooks/1/secrettoken", "activity_format": "discord",
                                          "activity_joins": True, "activity_leaves": False})
    assert r.status_code == 200
    n = r.json()
    assert n["has_activity"] and n["activity_host"] == "discord.com" and n["activity_leaves"] is False
    assert "secrettoken" not in r.text
    assert "secrettoken" not in admin.c.get("/api/notify").text
    assert admin.c.put("/api/notify", json={"activity_format": "discord"}).json()["has_activity"] is True      # None keeps it
    assert admin.c.put("/api/notify", json={"activity_url": ""}).json()["has_activity"] is False


@pytest.mark.parametrize("bad", ["ftp://x/y", "http://localhost/hook", "http://127.0.0.1/hook", "https://u:p@example.com/x", "not a url"])
def test_a_bad_or_dangerous_address_is_refused(admin, bad):
    r = admin.c.put("/api/notify", json={"activity_url": bad})
    assert r.status_code == 400
    assert admin.c.get("/api/notify").json()["has_activity"] is False


def test_the_test_post_needs_an_address_and_reports_errors_without_the_address(admin):
    assert admin.c.post("/api/notify/activity-test").status_code == 400
    admin.c.put("/api/notify", json={"activity_url": "https://discord.com/api/webhooks/1/secrettoken"})
    mon = admin.app.state.monitor
    seen = []
    mon.send_push = lambda *a: seen.append(a)
    r = admin.c.post("/api/notify/activity-test")
    assert r.status_code == 200 and r.json()["host"] == "discord.com" and seen[0][3] == "Player join and leave posts will appear here."

    def down(*a):
        raise push.PushError("discord.com answered 404")
    mon.send_push = down
    r = admin.c.post("/api/notify/activity-test")
    assert r.status_code == 400 and "secrettoken" not in r.text


def test_message_helpers():
    assert activity.duration(30) == "under a minute" and activity.duration(61) == "1 minute" and activity.duration(3600) == "1 hour"
    assert activity.duration(5400) == "1 hour 30 min" and activity.duration(7200 + 60) == "2 hours 1 min"
    assert activity.joined("S", ["b", "a"], 5) == ("a and b joined S", "5 online now.")
    assert activity.left("S", ["a"], {"a": 600}, 0)[1] == "Played 10 minutes. Nobody is on now."
    assert activity.left("S", ["a", "b"], {}, 3) == ("a and b left S", "3 still online.")
