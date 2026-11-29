import time

from conftest import wait_job
from mudhut import health
from mudhut.models import ServerSettings
from test_api import create

T0 = "2026-10-13T10:00:00Z"   # container start in the fake


def line(hhmmss: str, text: str) -> str:
    return f"2026-10-13T{hhmmss}.123456789Z {text}"


def settings(**kw) -> ServerSettings:
    return ServerSettings(**{"name": "S", "subdomain": "s", "data_path": "/srv/s", **kw})


# ---- log analysis --------------------------------------------------------------------
def test_lag_counted_but_not_during_startup():
    started = health._ts(line("10:00:00", "x"))[0]
    log = "\n".join([
        line("10:01:00", "[10:01:00] [Server thread/WARN]: Can't keep up! Is the server overloaded? Running 9000ms or 180 ticks behind"),
        line("10:10:00", "[10:10:00] [Server thread/WARN]: Can't keep up! Is the server overloaded? Running 2500ms or 50 ticks behind"),
        line("10:12:00", "[10:12:00 WARN]: Can't keep up! Is the server overloaded? Running 4100ms or 82 ticks behind"),
    ])
    lag = health.analyze_logs(log, started)["lag"]
    assert lag == {"count": 2, "ticks": 132, "max_ms": 4100, "large_count": 0}   # the 10:01 one is startup


def test_watchdog_oom_java_deps_errors():
    log = "\n".join([
        "[Server Watchdog/ERROR]: A single server tick took 60.00 seconds (should be max 0.05)",
        "java.lang.OutOfMemoryError: Java heap space",
        "Exception in thread main java.lang.UnsupportedClassVersionError: net/x/Y has been compiled by a more recent "
        "version of the Java Runtime (class file version 65.0), this version of the Java Runtime only recognizes "
        "class file versions up to 61.0",
        "[main/ERROR]: Missing or unsupported mandatory dependencies:",
        *[f"[Server thread/ERROR] [create/]: Failed to tick block entity at {i} 64 {i}" for i in range(25)],
    ])
    f = health.analyze_logs(log)
    assert f["watchdog"] == [60.0] and f["oom"] == ["Java heap space"] and f["java_needs"] == 21
    assert len(f["deps"]) == 1
    assert f["errors"]["count"] == 25 and f["errors"]["top"][0][1] == 25   # grouped despite coordinates
    kinds = {e["kind"]: e["severity"] for e in health.events_from(f, [])}
    assert kinds == {"watchdog": "bad", "oom": "bad", "java": "bad", "deps": "bad", "errors": "info"}


def test_old_loader_on_new_java():
    f = health.analyze_logs("java.lang.IllegalArgumentException: Unsupported class file major version 65")
    assert f["java_too_new"] == 21


def test_crash_report_reading(tmp_path):
    (tmp_path / "crash-reports").mkdir()
    (tmp_path / "crash-reports" / "crash-2026-10-13_10.20.00-server.txt").write_text(
        "---- Minecraft Crash Report ----\n// Oops.\n\nTime: 2026-10-13\n"
        "Description: Ticking block entity\n\njava.lang.NullPointerException: Cannot invoke \"x\"\n"
        "\tat foo.Bar\n\nSuspected Mods: \n\tCreate (create), Version: 0.5.1\n\t\tat ...\n", encoding="utf-8")
    [c] = health.new_crash_reports(str(tmp_path), 0)
    assert c["description"] == "Ticking block entity"
    assert c["cause"].startswith("java.lang.NullPointerException")
    assert c["suspected"] == ["Create (create), Version: 0.5.1"]
    assert health.new_crash_reports(str(tmp_path), time.time() + 60) == []


def test_stop_events():
    assert health.stop_event(0, False) is None and health.stop_event(143, False) is None
    assert health.stop_event(137, True)["kind"] == "oom"
    assert health.stop_event(137, False)["severity"] == "warn"
    assert health.stop_event(1, False)["severity"] == "bad"


# ---- recommendations -----------------------------------------------------------------
def lag_event(ticks=600, count=12):
    return {"kind": "lag", "severity": "warn", "detail": {"count": count, "ticks": ticks, "max_ms": 5000}}


def test_lag_recommendation_is_concrete():
    s = settings(type="FABRIC", view_distance=16, simulation_distance=12, memory_gb=6)
    [r] = health.recommend(s, [lag_event()], mem_pct=97, mods=["lithium-fabric-0.14.jar"])
    assert r["id"] == "lag"
    assert r["patch"] == {"memory_gb": 8, "view_distance": 10, "simulation_distance": 6}
    assert any("FerriteCore" in st for st in r["steps"]) and not any("Lithium" in st for st in r["steps"])
    assert ["spark", "https://spark.lucko.me/download"] in r["links"]


def test_lag_on_a_tuned_server_doesnt_touch_settings():
    s = settings(type="PAPER", view_distance=8, simulation_distance=6)
    [r] = health.recommend(s, [lag_event()], mem_pct=60, mods=[])
    assert r["patch"] == {}
    assert health.recommend(s, [lag_event(ticks=40, count=2)], mem_pct=60, mods=[]) == []   # a blip


def test_vanilla_lag_suggests_paper_and_packs_get_no_mod_advice():
    [r] = health.recommend(settings(), [lag_event()], mem_pct=None, mods=[])
    assert any("Paper" in st for st in r["steps"])
    pack = settings(type="NEOFORGE", pack_source="modrinth", modrinth_project="atm10", modrinth_version="abc")
    [r] = health.recommend(pack, [lag_event()], mem_pct=None, mods=[])
    assert not any("ModernFix" in st for st in r["steps"])


def test_java_crash_and_sleep_recommendations():
    java = {"kind": "java", "severity": "bad", "detail": {"needs": 21}}
    crash = {"kind": "crash", "severity": "bad", "title": "Crashed: Ticking entity",
             "detail": {"suspected": ["Create (create)"], "cause": "java.lang.NPE"}}
    recs = health.recommend(settings(java="17"), [java, crash], mem_pct=None, mods=[])
    assert recs[0]["patch"] == {"java": "21"}
    assert any("Create (create)" in st for st in next(r for r in recs if r["id"] == "crash")["steps"])
    idle = health.recommend(settings(auto_sleep=False), [], mem_pct=None, mods=[], play_minutes_14d=0, days_tracked=9)
    assert [r["id"] for r in idle] == ["sleep"] and idle[0]["patch"] == {"auto_sleep": True}
    assert health.overall(idle) == "ok" and health.overall(recs) == "bad"
    # Sleep can't work with a direct port, so don't suggest it there.
    assert health.recommend(settings(auto_sleep=False, publish_port=25592), [], mem_pct=None, mods=[],
                            play_minutes_14d=0, days_tracked=9) == []


# ---- monitor ---------------------------------------------------------------------------
def running_server(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    return sid


def test_metrics_rates_and_series(admin):
    sid = running_server(admin)
    mon = admin.app.state.monitor
    now = time.time()
    admin.dk.counters[sid] = {"cpu_ns": 0, "mem_mb": 3000, "mem_limit_mb": 4096, "net_rx": 0, "net_tx": 0}
    mon.sample(sid, *_row(admin, sid), now)
    admin.dk.counters[sid] = {"cpu_ns": 90 * 10**9, "mem_mb": 3100, "mem_limit_mb": 4096,
                              "net_rx": 600_000, "net_tx": 1_200_000}
    mon.sample(sid, *_row(admin, sid), now + 60)
    r = admin.c.get(f"/api/servers/{sid}/metrics?range=6h").json()
    assert r["cpu"][-1] == 1.5 and r["rx"][-1] == 10_000 and r["tx"][-1] == 20_000
    assert r["players"][-1] == 1 and r["lim"][-1] == 4096 and r["disk"][-1] > 0
    assert admin.c.get(f"/api/servers/{sid}/metrics?range=1y").status_code == 400


def test_long_ranges_show_peak_cpu(admin):
    sid = running_server(admin)
    mon = admin.app.state.monitor
    t0 = (int(time.time()) // 300) * 300 - 600   # start of a 5-minute bucket
    ns = 0
    for i, cores in enumerate([0.2, 3.0, 0.2, 0.2]):
        ns += int(cores * 60 * 10**9) if i else 0
        admin.dk.counters[sid] = {"cpu_ns": ns, "mem_mb": 3000, "mem_limit_mb": 4096, "net_rx": 0, "net_tx": 0}
        mon.sample(sid, *_row(admin, sid), t0 + i * 60)
    r = admin.c.get(f"/api/servers/{sid}/metrics?range=24h").json()
    assert r["cpu_peak"] is True and max(c for c in r["cpu"] if c is not None) == 3.0
    assert admin.c.get(f"/api/servers/{sid}/metrics?range=6h").json()["cpu_peak"] is False


def _row(admin, sid):
    from mudhut.models import ServerSettings
    row = dict(admin.app.state.db.one("SELECT * FROM servers WHERE id=?", (sid,)))
    return row, ServerSettings.model_validate_json(row["settings"])


def notify_on(admin, **kw):
    body = {"smtp_host": "smtp.example.com", "smtp_from": "mudhut@example.com", "email_to": "admin@example.com",
            "smtp_password": "s3cret", "alerts": True, **kw}
    r = admin.c.put("/api/notify", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_health_check_records_events_and_emails_once(admin):
    sid = running_server(admin)
    notify_on(admin)
    mon = admin.app.state.monitor
    admin.dk.log_text[sid] = line("11:00:00", "java.lang.OutOfMemoryError: Java heap space")
    first_tick = time.time() - 300  # both scans must be inside the API's current snapshot, not in the future
    events = mon.check_health(sid, *_row(admin, sid), first_tick)
    assert [e["kind"] for e in events] == ["oom"]
    assert len(admin.mail.sent) == 1 and "Ran out of memory" in admin.mail.sent[0]["subject"]
    assert "Give it more memory" in admin.mail.sent[0]["text"]
    admin.dk.log_text[sid] = line("11:05:00", "java.lang.OutOfMemoryError: Java heap space")
    mon.check_health(sid, *_row(admin, sid), first_tick + 300)
    assert len(admin.mail.sent) == 1          # cooldown
    h = admin.c.get(f"/api/servers/{sid}/health").json()
    assert h["status"] == "bad" and h["recommendations"][0]["patch"] == {"memory_gb": 4}
    assert len(h["events"]) == 2
    assert admin.c.get("/api/servers").json()[0]["health"] == "bad"


def test_unexpected_stop_is_noticed_once(admin):
    sid = running_server(admin)
    mon = admin.app.state.monitor
    mon.check_health(sid, *_row(admin, sid), time.time())               # first look: remembers state
    admin.dk.state[sid] = "exited"
    admin.dk.finished[sid] = "2026-10-13T12:00:00Z"
    admin.dk.exit[sid] = (1, False)
    assert [e["kind"] for e in mon.check_health(sid, *_row(admin, sid), time.time())] == ["stopped"]
    assert mon.check_health(sid, *_row(admin, sid), time.time()) == []    # same stop, not again


def test_notify_settings_keep_the_password_secret(admin):
    r = notify_on(admin)
    assert r["has_password"] is True and "smtp_password" not in r
    admin.c.put("/api/notify", json={"smtp_host": "smtp.example.com", "smtp_from": "a@b.c", "email_to": "x@y.z"})
    assert admin.app.state.monitor.notify_cfg()["smtp_password"] == "s3cret"    # None = unchanged
    assert admin.c.post("/api/notify/test").json()["to"] == ["x@y.z"]
    admin.mail.fail = "connection refused"
    r = admin.c.post("/api/notify/test")
    assert r.status_code == 400 and "connection refused" in r.json()["detail"]   # never 502: Cloudflare hides those


def test_daily_report_is_sent_once_per_slot(admin):
    import datetime as dt
    sid = running_server(admin)
    notify_on(admin, report_every="daily", report_hour=8)
    mon = admin.app.state.monitor
    utc = dt.timezone.utc
    day1 = dt.datetime(2026, 10, 13, 9, 0, tzinfo=utc).timestamp()
    assert mon.maybe_report(day1) is False                      # switched on: starts counting
    assert mon.maybe_report(day1 + 3600) is False               # before the next 08:00
    assert mon.maybe_report(day1 + 23 * 3600 + 60) is True      # 08:01 next day
    assert mon.maybe_report(day1 + 23 * 3600 + 120) is False    # already sent for that slot
    mail = admin.mail.sent[-1]
    assert mail["subject"].startswith("[Mudhut] Report") and "Survival" in mail["html"]
    assert admin.c.get("/api/notify/report-preview").text.startswith("<!doctype html>")
    assert sid


def test_weekly_slot_is_monday(admin):
    import datetime as dt
    notify_on(admin, report_every="weekly", report_hour=8)
    mon = admin.app.state.monitor
    thu = dt.datetime(2026, 10, 15, 12, 0, tzinfo=dt.timezone.utc).timestamp()
    slot = dt.datetime.fromtimestamp(mon.last_slot(thu), dt.timezone.utc)
    assert (slot.weekday(), slot.hour, slot.day) == (0, 8, 12)
