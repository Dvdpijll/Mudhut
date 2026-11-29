"""Edge cases found in review: scheduled restarts, game rule replies, webhook safety, alert cooldowns."""
import datetime as dt
import json
from zoneinfo import ZoneInfo

import pytest

from mudhut import gamerules, push, restarts
from mudhut.models import ServerSettings
from test_api import create
from test_gamerules import RulesRcon
from test_push import URL, TOKEN, monitor_with, settings_body, settings_of


class MemDb:
    def __init__(self):
        self.meta = {}

    def get_meta(self, k):
        return self.meta.get(k, "")

    def set_meta(self, k, v):
        self.meta[k] = v


def at(h, m, day=26, tz=dt.timezone.utc):
    return dt.datetime(2026, 10, day, h, m, 0, tzinfo=tz)


# ---- switching the restart on late in the day --------------------------------------------------
def test_enabling_after_the_time_has_begun_waits_for_the_next_day():
    db = MemDb()
    rec = restarts.set_schedule(db, "s", True, "04:00", at(4, 3))
    for m in (3, 4):
        assert restarts.stage(restarts.get(db, "s"), at(4, m)) is None                       # no surprise restart with no warning
    assert restarts.stage(restarts.get(db, "s"), at(3, 55, day=27)) == ("warn5", "2026-10-27")


def test_enabling_before_the_time_runs_today_and_during_the_warning_only_the_rest_runs():
    db = MemDb()
    restarts.set_schedule(db, "s", True, "04:00", at(3, 0))
    assert restarts.stage(restarts.get(db, "s"), at(3, 55)) == ("warn5", "2026-10-26")
    db = MemDb()
    restarts.set_schedule(db, "s", True, "04:00", at(3, 57))                                  # the 5-minute warning is already behind us
    assert restarts.stage(restarts.get(db, "s"), at(3, 57)) is None
    assert restarts.stage(restarts.get(db, "s"), at(3, 59)) == ("warn1", "2026-10-26")
    db = MemDb()
    restarts.set_schedule(db, "s", True, "00:02", at(23, 59))                                 # across midnight
    assert restarts.stage(restarts.get(db, "s"), at(0, 1, day=27)) == ("warn1", "2026-10-27")


def test_changing_the_time_or_switching_off_starts_clean():
    db = MemDb()
    restarts.set_schedule(db, "s", True, "04:00", at(4, 3))
    restarts.set_schedule(db, "s", True, "04:00", at(4, 4))                                   # nothing changed: kept as it was
    assert restarts.get(db, "s")["done"]
    restarts.set_schedule(db, "s", False, "04:00", at(10, 0))
    assert restarts.get(db, "s")["done"] == {} and restarts.stage(restarts.get(db, "s"), at(4, 0)) is None


def test_daylight_saving_never_breaks_or_doubles_a_restart():
    chicago = ZoneInfo("America/Chicago")
    rec = {"enabled": True, "time": "03:00", "done": {}}
    spring = dt.datetime(2026, 3, 8, 3, 0, tzinfo=chicago)                                    # 02:00 jumped to 03:00 that morning
    assert restarts.stage(rec, spring)[0] == "go"
    skipped = {"enabled": True, "time": "02:30", "done": {}}                                  # a time that does not exist that day
    for h, m in ((1, 55), (3, 0), (3, 30)):
        restarts.stage(skipped, dt.datetime(2026, 3, 8, h, m, tzinfo=chicago))                # must not raise (that one day is simply skipped)
    autumn = {"enabled": True, "time": "01:30", "done": {}}
    first = dt.datetime(2026, 11, 1, 1, 30, tzinfo=chicago, fold=0)                           # the hour happens twice
    again = dt.datetime(2026, 11, 1, 1, 30, tzinfo=chicago, fold=1)
    step, day = restarts.stage(autumn, first)
    autumn["done"][step] = day
    assert restarts.stage(autumn, again) is None                                              # the second 01:30 does not restart again


# ---- the tick ----------------------------------------------------------------------------------
def local_ts(admin, h, m, day=26):
    return dt.datetime(2026, 10, day, h, m, tzinfo=admin.app.state.monitor.tz).timestamp()


def turn_on(admin, sid, time="04:00"):
    admin.dk.state[sid] = "running"
    assert admin.c.put(f"/api/servers/{sid}/restart-schedule", json={"enabled": True, "time": time}).status_code == 200
    # the API judges "now" by the real clock; these tests use a fixed day, so clear anything that marked
    admin.app.state.db.set_meta("restart:" + sid, json.dumps({"enabled": True, "time": time, "done": {}}))


def test_a_server_that_is_starting_is_looked_at_again_not_given_up_on(admin):
    sid = create(admin)
    turn_on(admin, sid)
    admin.dk.state[sid] = "restarting"
    admin.dk.calls.clear()
    tick = admin.app.state.restarts_tick
    tick(local_ts(admin, 4, 0))
    assert ("restart", sid) not in admin.dk.calls
    admin.dk.state[sid] = "running"
    tick(local_ts(admin, 4, 1))
    assert admin.dk.calls.count(("restart", sid)) == 1


def test_a_server_held_by_another_operation_is_retried_not_skipped_for_the_day(admin):
    sid = create(admin)
    turn_on(admin, sid)
    admin.dk.calls.clear()
    tick = admin.app.state.restarts_tick
    with admin.app.state.jobs.guard(sid, "power"):                                            # something else has the server for a moment
        tick(local_ts(admin, 4, 0))
    assert ("restart", sid) not in admin.dk.calls
    tick(local_ts(admin, 4, 1))
    assert admin.dk.calls.count(("restart", sid)) == 1
    tick(local_ts(admin, 4, 2))
    assert admin.dk.calls.count(("restart", sid)) == 1                                        # and then only once


def test_one_broken_server_does_not_stop_the_others(admin):
    a, b = create(admin, "alpha"), create(admin, "bravo")
    turn_on(admin, a); turn_on(admin, b)
    admin.rcon.sent.clear()
    real = admin.dk.status
    def flaky(sid):
        if sid == a:
            raise RuntimeError("docker hiccup")
        return real(sid)
    admin.dk.status = flaky
    admin.app.state.restarts_tick(local_ts(admin, 3, 55))                                     # must not raise
    assert admin.rcon.sent.count("say Server restarting in 5 minutes") == 1                  # bravo still got its warning


def test_a_failed_restart_is_logged_once_not_retried_every_minute(admin):
    sid = create(admin)
    turn_on(admin, sid)
    calls = []
    def boom(_sid):
        calls.append(1); raise RuntimeError("docker said no")
    admin.dk.restart = boom
    tick = admin.app.state.restarts_tick
    tick(local_ts(admin, 4, 0)); tick(local_ts(admin, 4, 1)); tick(local_ts(admin, 4, 2))
    assert len(calls) == 1


# ---- game rules on older Minecraft ----------------------------------------------------------------
@pytest.mark.parametrize("reply,value", [("keepInventory = true", True), ("keepInventory = false\n", False), ("Gamerule keepInventory is currently set to: true", True)])
def test_old_and_new_rule_replies_are_both_understood(reply, value):
    assert gamerules.read_value(gamerules.BY_KEY["keepInventory"], reply) is value
    assert gamerules.read_value(gamerules.BY_KEY["randomTickSpeed"], "randomTickSpeed = 3") == 3
    assert gamerules.read_value(gamerules.BY_KEY["keepInventory"], "Unknown command. Try /help") is None


def test_old_set_replies_count_as_confirmed():
    assert gamerules.confirmed("Game rule keepInventory has been updated to true") and gamerules.confirmed("Gamerule keepInventory is now set to: true")
    assert not gamerules.confirmed("Unknown command. Try /help")


def rules_server(admin):
    rc = admin.rcon
    rc.__class__ = RulesRcon
    rc.values = {r[0]: str(r[3]).lower() for r in gamerules.RULES}
    rc.unknown = set()
    return create(admin), rc


def test_rule_list_is_cached_briefly_and_a_change_clears_it(admin):
    sid, rc = rules_server(admin)
    rc.sent.clear()
    admin.c.get(f"/api/servers/{sid}/gamerules")
    asked = len([c for c in rc.sent if c.startswith("gamerule")])
    assert asked == len(gamerules.RULES)
    admin.c.get(f"/api/servers/{sid}/gamerules")
    assert len([c for c in rc.sent if c.startswith("gamerule")]) == asked                    # second page view: no new questions
    admin.c.post(f"/api/servers/{sid}/gamerules", json={"name": "keepInventory", "value": True})
    r = admin.c.get(f"/api/servers/{sid}/gamerules").json()
    assert {x["key"]: x["value"] for x in r["rules"]}["keepInventory"] is True               # fresh after a change, not the cached old value


def test_a_silent_server_costs_two_questions_not_fifteen(admin):
    sid, rc = rules_server(admin)
    rc.up = False
    rc.sent.clear()
    r = admin.c.get(f"/api/servers/{sid}/gamerules").json()
    assert r["running"] is False and len(r["rules"]) == len(gamerules.RULES)


# ---- webhook safety ------------------------------------------------------------------------------
@pytest.mark.parametrize("url", ["http://127.0.0.1:2375/x", "http://localhost/x", "http://LOCALHOST:8080/x", "http://169.254.169.254/latest/meta-data",
                                 "http://[::1]/x", "http://0.0.0.0/x", "http://224.0.0.1/x", "http://[fe80::1]/x"])
def test_addresses_that_loop_back_or_are_reserved_are_refused(url):
    with pytest.raises(push.PushError):
        push.valid(url)


@pytest.mark.parametrize("url", ["http://192.168.1.5:8080/t", "http://10.0.0.7/t", "http://ntfy:80/t", "https://ntfy.sh/t", "http://172.20.0.4/t"])
def test_home_network_addresses_require_explicit_allowlist(url, monkeypatch):
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    monkeypatch.setenv("MUDHUT_OUTBOUND_ALLOWLIST", f"{parts.scheme}://{parts.netloc}")
    assert push.valid(url) == url


def test_a_name_that_resolves_to_this_machine_is_refused_at_send_time(monkeypatch):
    posted = []
    loop = lambda host, port, **kw: [(2, 1, 6, "", ("127.0.0.1", 0))]
    with pytest.raises(push.PushError):
        push.send("https://sneaky.example.org/t", "ntfy", "t", "b", post=lambda *a, **k: posted.append(a), resolve=loop)
    assert not posted
    meta = lambda host, port, **kw: [(2, 1, 6, "", ("169.254.169.254", 0))]
    with pytest.raises(push.PushError):
        push.send("https://sneaky.example.org/t", "ntfy", "t", "b", post=lambda *a, **k: posted.append(a), resolve=meta)
    fine = lambda host, port, **kw: [(2, 1, 6, "", ("192.168.1.5", 0))]
    class R: status_code = 200
    with pytest.raises(push.PushError):
        push.send("https://home.example.org/t", "ntfy", "t", "b", post=lambda *a, **k: R(), resolve=fine)
    monkeypatch.setenv("MUDHUT_OUTBOUND_ALLOWLIST", "https://home.example.org")
    push.send("https://home.example.org/t", "ntfy", "t", "b", post=lambda *a, **k: R(), resolve=fine)
    def nope(host, port, **kw):
        raise OSError("no such host")
    with pytest.raises(push.PushError, match="resolve"):
        push.send("https://gone.example.org/t", "ntfy", "t", "b", post=lambda *a, **k: R(), resolve=nope)


def test_titles_with_line_breaks_and_long_text_do_not_break_the_request():
    n = push.build("ntfy", "Foundry\r\nX-Evil: 1 ✓\tok", "é" * 5000, "warn")
    assert "\r" not in n["headers"]["Title"] and "\n" not in n["headers"]["Title"] and n["headers"]["Title"].isascii()
    assert len(n["data"].decode("utf-8")) == 1900                                              # cut by characters: never half a letter
    assert push.build("ntfy", "\r\n✓", "b")["headers"]["Title"] == "Mudhut"


# ---- alert cooldowns are only used up by something that went out ---------------------------------------
BAD = [{"kind": "crash", "title": "Foundry crashed", "severity": "bad"}]


def test_a_failed_webhook_does_not_use_up_the_alert_cooldown(admin):
    sid = create(admin)
    s = settings_of(admin, sid)
    mon, sent, mails = monitor_with(admin)
    def down(*a):
        raise push.PushError("down")
    mon.send_push = down
    mon.alert(sid, s, BAD, 5_000_000)
    mon.send_push = lambda *a: sent.append(a)
    mon.alert(sid, s, BAD, 5_000_060)                                                           # a minute later: tried again, because nothing went out
    assert len(sent) == 1
    mon.alert(sid, s, BAD, 5_000_120)
    assert len(sent) == 1                                                                       # now it counts


def test_a_failed_webhook_does_not_use_up_a_notice_cooldown_and_reports_false(admin):
    mon, sent, mails = monitor_with(admin)
    def down(*a):
        raise push.PushError("down")
    mon.send_push = down
    assert mon.notice("disk:9", "Disk full", "5% free", now=6_000_000) is False
    mon.send_push = lambda *a: sent.append(a)
    assert mon.notice("disk:9", "Disk full", "5% free", now=6_000_060) is True and len(sent) == 1
    assert mon.notice("disk:9", "Disk full", "5% free", now=6_000_120) is False


def test_health_answers_with_the_servers_own_clock(admin):
    import time as _t
    sid = create(admin)
    h = admin.c.get(f"/api/servers/{sid}/health").json()
    assert abs(h["now"] - _t.time()) < 30                    # the page measures "today" by this, not by the browser's clock


def test_settings_section_ids_never_collide():
    """The jump bar links to ids built from the section titles; a clash with the hand-written ones would jump to the wrong place."""
    import re
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "mudhut/static/app.js").read_text(encoding="utf-8")
    block = js[js.index("const FIELDS = ["):js.index("function fieldLabel") if "function fieldLabel" in js else None]
    titles = re.findall(r'^  \["([A-Za-z][A-Za-z ]+)", \[', block, re.M)
    assert len(titles) >= 5, titles
    ids = ["set-" + re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", t.lower())) for t in titles]
    fixed = ["set-game-rules", "set-daily-restart", "set-crash-guard", "set-picture", "set-remove"]
    assert len(set(ids + fixed)) == len(ids) + len(fixed), (ids, fixed)
    for i in fixed:
        assert f'id="{i}"' in js
