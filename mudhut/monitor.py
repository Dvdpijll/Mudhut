"""The monitor: once a minute it samples every server for the graphs; every five
minutes it reads new log lines and crash reports for the health page; it emails
alerts for serious problems and sends the daily/weekly report.

Runs in its own thread (main.py starts it). Every step is wrapped so one broken
server or a mail outage never stops the others.
"""
import datetime as dt
import html
import json
import logging
import os
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import activity, drift, emails, health, playtime, push, worlds, hostmetrics, world_distance
from .backups import human
from .models import ServerSettings

log = logging.getLogger(__name__)

HEALTH_EVERY = 300        # seconds between log reviews
DISK_EVERY = 1800         # seconds between world-size walks
KIND_WORDS = {"lag": "fell behind", "watchdog": "froze", "oom": "out of memory", "java": "wrong Java",
              "deps": "mod problems", "crash": "crashed", "errors": "error floods", "stopped": "stopped unexpectedly", "mod": "a mod failed"}
ADMIN_FOOT = "You're getting this because email is switched on in Mudhut &rsaquo; Settings &rsaquo; Email."
ALERT_COOLDOWN = 6 * 3600 # one email per server per kind of problem per 6 h
KEEP_METRICS = 14 * 86400
KEEP_EVENTS = 30 * 86400
RANGES = {"1h": (3600, 60), "6h": (6 * 3600, 60), "24h": (86400, 300), "7d": (7 * 86400, 1800), "14d": (14 * 86400, 3600)}
NOTIFY_KEYS = ("smtp_host", "smtp_port", "smtp_security", "smtp_username", "smtp_from", "email_to",
               "alerts", "report_every", "report_hour", "access_emails")
DAILY = 86400
DISK_CHECK_EVERY = 3600
LOW_DISK_PCT = 10          # warn when a disk has less than this much free ...
LOW_DISK_BYTES = 20 << 30  # ... or less than this
NOTICE_COOLDOWN = 24 * 3600


def tree_size(path: Path) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def docker_time(s: Optional[str]) -> Optional[float]:
    """Docker timestamps have nanoseconds and 'Z'; zero time means 'never'."""
    if not s or s.startswith("0001"):
        return None
    try:
        return dt.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()
    except ValueError:
        return None


class Monitor:
    def __init__(self, db, dk, cfg, *, players_online: Callable[[str, dict], Optional[dict]],
                 send_mail: Callable[..., None], daily: tuple[Callable[[], None], ...] = (),
                 world_command=None, access_poll=None, stats_invalidate=None):
        self.db, self.dk, self.cfg = db, dk, cfg
        self.world_command = world_command
        self.access_poll = access_poll
        self.chat_poll = None                    # fn(sid): read new chat lines from the log (web chat)
        self.stats_invalidate = stats_invalidate
        self.daily = daily                      # jobs run about once a day (e.g. refreshing Minecraft names)
        self.players_online = players_online
        self.send_mail = send_mail
        self.send_push = push.send               # replaced in tests
        self.browser_push = lambda kind, title, body, server_id=None: None     # set by main.py: browser notifications
        self.host_sampler = hostmetrics.Sampler()
        self._host_at = None
        self._prev: dict[str, tuple] = {}       # server_id -> (at, cpu_ns, rx, tx) for rates
        self._disk: dict[str, tuple] = {}       # server_id -> (at, bytes)
        self._seen_at: dict[str, float] = {}    # server_id -> last sample that saw players (playtime)
        self._online: dict[str, set] = {}       # server_id -> who was on at the last look (join/leave posts)
        self._since: dict[tuple, float] = {}    # (server_id, name) -> when they were first seen this session
        self._pending: dict[tuple, float] = {}  # (server_id, name) -> when they left, held back in case they come straight back
        self._posted: list[float] = []          # when the last posts went out (the cap)
        self._outbox = ThreadPoolExecutor(max_workers=1, thread_name_prefix="activity")
        self._run = self._outbox.submit         # replaced in tests so a post happens at once
        self.on_joined = None                    # fn(sid, settings, [names]): players page "email me when a friend joins"
        self.on_online = None                    # fn(sid, settings): a stopped server is running again
        self._up: dict[str, bool] = {}
        self._last_health = 0.0
        self._last_prune = 0.0
        self._last_disks = 0.0
        self._world_distance = {}

    @property
    def tz_name(self) -> str:
        """The time zone chosen in Mudhut (setup / Settings); the TZ env var is only a fallback."""
        return self.db.get_meta("timezone") or self.cfg.tz

    @property
    def tz(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.tz_name)
        except (ZoneInfoNotFoundError, ValueError):
            return ZoneInfo("UTC")

    # ---- the loop body ----------------------------------------------------------------
    def servers(self) -> list[tuple[str, dict, ServerSettings]]:
        out = []
        for r in self.db.q("SELECT * FROM servers ORDER BY created_at"):
            row = dict(r)
            out.append((row["id"], row, ServerSettings.model_validate_json(row["settings"])))
        return out

    def tick(self, now: Optional[float] = None) -> None:
        now = now or time.time()
        self._guard(self.sample_host, now)
        for sid, row, s in self.servers():
            if self.access_poll:
                self._guard(self.access_poll, sid, row, now)
            if self.chat_poll and s.web_chat:
                self._guard(self.chat_poll, sid)
            self._guard(self.sample, sid, row, s, now)
        if now - self._last_health >= HEALTH_EVERY:
            self._last_health = now
            for sid, row, s in self.servers():
                self._guard(self.check_health, sid, row, s, now)
        if now - self._last_prune >= 3600:
            self._last_prune = now
            self.db.x("DELETE FROM metrics WHERE at < ?", (now - KEEP_METRICS,))
            self.db.x("DELETE FROM host_metrics WHERE at < ?", (now - KEEP_METRICS,))
            self.db.x("DELETE FROM health_events WHERE at < ?", (now - KEEP_EVENTS,))
            cutoff = dt.datetime.fromtimestamp(now - 400 * 86400, self.tz).strftime("%Y-%m-%d")
            self.db.x("DELETE FROM playtime WHERE day < ?", (cutoff,))   # a year+ of daily rows is plenty
            self.db.x("DELETE FROM activity_log WHERE at < ?", (now - KEEP_METRICS,))
            self.db.x("DELETE FROM chat_messages WHERE at < ?", (now - 14 * 86400,))
        if now - self._last_disks >= DISK_CHECK_EVERY:
            self._last_disks = now
            self._guard(self.check_disks, now)
        if self.daily and now - float(self.db.get_meta("daily_jobs_at") or 0) >= DAILY:
            self.db.set_meta("daily_jobs_at", str(now))
            for job in self.daily:
                self._guard(job)
        self._guard(self.maybe_report, now)

    @staticmethod
    def _guard(fn, *args) -> None:
        try:
            fn(*args)
        except Exception as e:  # noqa: BLE001 - the monitor must never die
            log.warning("monitor step %s failed: %s", getattr(fn, "__name__", "?"), e)

    # ---- metrics ---------------------------------------------------------------------
    def sample_host(self, now):
        if self._host_at is not None and now - self._host_at < 60:
            return
        self._host_at = now
        values = self.host_sampler.read(now, self.cfg.servers_root, self.cfg.backups_dir)
        fields = hostmetrics.FIELDS
        self.db.x('INSERT OR REPLACE INTO host_metrics(at,' + ','.join(fields) + ') VALUES(' + ','.join('?' for _ in range(len(fields)+1)) + ')',
                  (now,) + tuple(values[k] for k in fields))

    def host_series(self, rng, now=None):
        now = now or time.time()
        span,bucket = RANGES[rng]
        fields = hostmetrics.FIELDS
        rows = self.db.q('SELECT CAST(at / ? AS INTEGER) * ? AS t,' +
                         ','.join(('max' if k in ('cpu_pct','load1') else 'avg') + '(' + k + ') AS ' + k for k in fields) +
                         ' FROM host_metrics WHERE at >= ? GROUP BY t ORDER BY t', (bucket,bucket,now-span))
        last = self.db.one('SELECT * FROM host_metrics ORDER BY at DESC LIMIT 1')
        return {'scope': 'Linux readings visible inside Mudhut; network is this network namespace, disk is mounted folders.',
                'latest': dict(last) if last and now-last['at']<180 else None,
                'series': {k:[r[k] for r in rows] for k in ('t',)+fields},
                'from':now-span,'to':now,'bucket':bucket,'range':rng}

    def sample(self, sid: str, row: dict, s: ServerSettings, now: float) -> None:
        st = self.dk.status(sid)
        if st.get("state") in ("missing", "unknown"):
            return
        running = st.get("state") == "running"
        if running and self._up.get(sid) is False and self.on_online:
            self._guard(self.on_online, sid, s)
        self._up[sid] = running
        raw = self.dk.sample(sid) if running else None
        cpu = rx = tx = None
        if raw:
            prev = self._prev.get(sid)
            if prev and now > prev[0]:
                span = now - prev[0]
                if raw["cpu_ns"] is not None and prev[1] is not None and raw["cpu_ns"] >= prev[1]:
                    cpu = round((raw["cpu_ns"] - prev[1]) / 1e9 / span, 3)
                if raw["net_rx"] is not None and prev[2] is not None and raw["net_rx"] >= prev[2]:
                    rx = round((raw["net_rx"] - prev[2]) / span, 1)
                if raw["net_tx"] is not None and prev[3] is not None and raw["net_tx"] >= prev[3]:
                    tx = round((raw["net_tx"] - prev[3]) / span, 1)
            self._prev[sid] = (now, raw["cpu_ns"], raw["net_rx"], raw["net_tx"])
        else:
            self._prev.pop(sid, None)   # counters restart with the container
        players = None
        if running:
            p = self.players_online(sid, row)
            players = p.get("online") if p else None
            names = (p or {}).get("players") or []
            playtime.credit(self.db, sid, names, now, self._seen_at.get(sid), self.tz)
            runtime = ServerSettings.model_validate_json(row.get('applied') or row['settings'])
            if names and self.world_command and worlds.tracking_supported(runtime.version):
                for name in names:
                    if not re.fullmatch(r'[A-Za-z0-9_]{1,16}', name):
                        continue
                    self._guard(self.track_player, sid, row, name, now)
                self._guard(self.world_alerts, sid, s, now)
            if names:
                self._seen_at[sid] = now
            else:
                self._seen_at.pop(sid, None)
            if p is not None:                                       # a look that failed says nothing about who is on
                self._guard(self.track_activity, sid, s, names, now)
        else:
            players = 0
            self._seen_at.pop(sid, None)
            self._online[sid] = set()                               # stopped: nobody is on, and nobody "left"
            for k in [k for k in self._since if k[0] == sid]:
                self._since.pop(k, None)
            for k in [k for k in self._pending if k[0] == sid]:
                self._pending.pop(k, None)
        disk = self._disk.get(sid)
        if disk is None or now - disk[0] >= DISK_EVERY:
            path = Path(s.data_path)
            disk = (now, tree_size(path) if path.is_dir() else None)
            self._disk[sid] = disk
        self.db.x("INSERT INTO metrics(server_id, at, running, cpu, mem_mb, limit_mb, rx_bps, tx_bps, players, disk) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (sid, now, int(running), cpu, raw and raw["mem_mb"], raw and raw["mem_limit_mb"],
                   rx, tx, players, disk[1]))

    def series(self, sid: str, rng: str, now: Optional[float] = None) -> dict:
        span, bucket = RANGES[rng]
        now = now or time.time()
        rows = self.db.q(
            "SELECT CAST(at / ? AS INTEGER) * ? AS t, max(cpu) AS cpu, avg(mem_mb) AS mem, max(limit_mb) AS lim, "
            "avg(rx_bps) AS rx, avg(tx_bps) AS tx, max(players) AS players, max(disk) AS disk, "
            "max(running) AS running FROM metrics WHERE server_id=? AND at >= ? GROUP BY t ORDER BY t",
            (bucket, bucket, sid, now - span))
        cols = ("t", "cpu", "mem", "lim", "rx", "tx", "players", "disk", "running")
        out = {c: [r[c] for r in rows] for c in cols}
        # CPU is the PEAK per bucket: a 5-min average hides the lag spikes people feel.
        out.update({"range": rng, "bucket": bucket, "from": now - span, "to": now, "cpu_peak": bucket > 60})
        return out

    def track_player(self, sid, row, name, now):
        dim = worlds.parse_dimension(self.world_command(sid, row, f'data get entity {name} Dimension'))
        pos = worlds.parse_pos(self.world_command(sid, row, f'data get entity {name} Pos'))
        if dim and pos:
            worlds.record(self.db, sid, dim, name, pos[0], pos[2], now)
            self.db.x('INSERT INTO world_positions(server_id,player,dimension,x,z,at) VALUES(?,?,?,?,?,?) '
                      'ON CONFLICT(server_id,player) DO UPDATE SET dimension=excluded.dimension,x=excluded.x,'
                      'z=excluded.z,at=excluded.at', (sid, name, dim, pos[0], pos[2], now))

    # ---- who joined and left -----------------------------------------------------------
    def activity_on(self) -> bool:
        return bool(self.db.get_meta("activity_url"))

    def _hidden(self, names) -> set:
        """Names of players who asked to be left out of the stats; they are not announced either."""
        out = set()
        for r in self.db.q("SELECT mc_name FROM players WHERE proven_at IS NOT NULL AND stats_hidden=1 AND mc_name!=''"):
            out.add(r["mc_name"].lower())
        return {n for n in names if n.lower() in out}

    def track_activity(self, sid: str, s: ServerSettings, names, now: float) -> None:
        """Compare who is on with the last look. A join is recorded at once. A leave is held back for activity.QUIET
        seconds: a player who drops and reconnects inside that time is the same session, with nothing recorded.
        Everything is kept for the player page; it is also posted to the channel when one is set up."""
        names = activity.valid_names(names)
        prev = self._online.get(sid)
        self._online[sid] = names
        returned = {n for n in names if self._pending.pop((sid, n), None) is not None}
        for n in names:
            self._since.setdefault((sid, n), now)
        for n in (prev or set()) - names:
            self._pending[(sid, n)] = now
        if prev is None:
            return                                                  # the first look after Mudhut starts only learns who is on
        post = self.activity_on()
        new = sorted(names - prev - returned)
        hide = self._hidden(new) if new else set()
        new = [n for n in new if n not in hide]
        for n in new:
            self.db.x("INSERT INTO activity_log(server_id, at, kind, name, seconds) VALUES(?,?,?,?,NULL)", (sid, now, "join", n))
        if new and self.on_joined:
            self._guard(self.on_joined, sid, s, list(new))
        if post and new and self.db.get_meta("activity_joins") != "0":
            self.post_activity(*activity.joined(s.name, new, len(names)), now)
        due = {k[1]: t for k, t in self._pending.items() if k[0] == sid and now - t >= activity.QUIET}
        played = {}
        for n, t in due.items():
            self._pending.pop((sid, n), None)
            played[n] = t - self._since.pop((sid, n), t)
        hide = self._hidden(due) if due else set()
        out = sorted(n for n in due if n not in hide)
        for n in out:
            self.db.x("INSERT INTO activity_log(server_id, at, kind, name, seconds) VALUES(?,?,?,?,?)", (sid, due[n], "leave", n, int(played[n])))
        if post and out and self.db.get_meta("activity_leaves") != "0":
            self.post_activity(*activity.left(s.name, out, {n: played[n] for n in out}, len(names)), now)

    def post_activity(self, title: str, text: str, now: float) -> bool:
        """Queue one post to the activity channel, unless too many went out lately. Returns False when it was dropped."""
        n, window = activity.CAP
        self._posted = [t for t in self._posted if now - t < window]
        if len(self._posted) >= n:
            log.info("activity post dropped: %s posts in the last %s minutes already", n, window // 60)
            return False
        self._posted.append(now)
        url, fmt = self.db.get_meta("activity_url"), self.db.get_meta("activity_format") or "discord"

        def send() -> None:
            try:
                self.send_push(url, fmt, title, text, "info")
            except Exception as e:  # noqa: BLE001 - a chat outage must never touch the monitor
                log.warning("activity post failed: %s", e)
        self._run(send)
        return True

    def world_alerts(self, sid, s, now):
        for area in worlds.rows(self.db, sid):
            key = f"world_crossing:{sid}:{area['dimension']}"
            crossed = area['percentage'] is not None and area['percentage'] >= s.world_warning_pct
            if not crossed:
                self.db.x('DELETE FROM meta WHERE key=?', (key,))
            elif not self.db.get_meta(key):
                event = {'kind': 'world:' + area['dimension'], 'severity': 'warn',
                         'title': health.world_warning(area)['title'], 'detail': area}
                self.alert(sid, s, [event], now)
                self.db.set_meta(key, str(now))

    # ---- health ----------------------------------------------------------------------
    def check_health(self, sid: str, row: dict, s: ServerSettings, now: float) -> list[dict]:
        st = self.dk.status(sid)
        if st.get("state") in ("missing", "unknown"):
            return []
        previous = self._world_distance.get(sid)
        if previous is None or now - previous[0] >= HEALTH_EVERY:
            runtime = ServerSettings.model_validate_json(row.get('applied') or row['settings'])
            self._world_distance[sid] = (now, world_distance.inspect_world(runtime.data_path))
        cursor = float(self.db.get_meta(f"health_cursor:{sid}") or (now - HEALTH_EVERY))
        text = self.dk.logs_since(sid, cursor)
        if self.stats_invalidate and re.search(r'Saved the game|Saved the world|All chunks are saved|All dimensions are saved',text,re.I):
            runtime=ServerSettings.model_validate_json(row.get('applied') or row['settings'])
            self.stats_invalidate(runtime.data_path)
            playtime._cache.pop(runtime.data_path,None)
        findings = health.analyze_logs(text, docker_time(st.get("started_at")))
        crashes = health.new_crash_reports(s.data_path, cursor)
        stop = None
        finished = st.get("finished_at") or ""
        seen = self.db.get_meta(f"health_finished:{sid}", None)
        if st.get("state") != "running" and seen is not None and finished != seen:
            stop = health.stop_event(st.get("exit_code"), bool(st.get("oom_killed")))
        if finished != seen:
            self.db.set_meta(f"health_finished:{sid}", finished)
        events = health.events_from(findings, crashes, stop)
        for e in events:
            self.db.x("INSERT INTO health_events(server_id, at, kind, severity, title, detail) VALUES(?,?,?,?,?,?)",
                      (sid, now, e["kind"], e["severity"], e["title"], json.dumps(e["detail"])))
        self.db.set_meta(f"health_cursor:{sid}", str(now))
        bad = [e for e in events if e["severity"] == "bad"]
        if bad:
            self._guard(self.alert, sid, s, bad, now)
        return events

    def events(self, sid: str, since: float) -> list[dict]:
        return [{**dict(r), "detail": json.loads(r["detail"])} for r in self.db.q(
            "SELECT id, at, kind, severity, title, detail FROM health_events WHERE server_id=? AND at >= ? "
            "ORDER BY at DESC, id DESC LIMIT 300", (sid, since))]

    def server_health(self, sid: str, s: ServerSettings, now: Optional[float] = None) -> dict:
        now = now or time.time()
        day = self.events(sid, now - 86400)
        # The visible event feed is bounded; a busy error stream must not hide
        # earlier long stalls from the full-day recommendation.
        total = self.db.one("SELECT sum(json_extract(detail,'$.count')) AS count, "
                            "sum(json_extract(detail,'$.ticks')) AS ticks, "
                            "max(json_extract(detail,'$.max_ms')) AS max_ms, "
                            "sum(json_extract(detail,'$.large_count')) AS large_count "
                            "FROM health_events WHERE server_id=? AND kind='lag' AND at>=? AND at<=? "
                            "AND json_valid(detail)", (sid, now - 86400, now))
        day = [e for e in day if e['kind'] != 'lag']
        if total['count']:
            day.append({'kind': 'lag', 'detail': {k: total[k] or 0 for k in ('count', 'ticks', 'max_ms', 'large_count')}})
        last = self.db.one("SELECT at, mem_mb, limit_mb FROM metrics WHERE server_id=? ORDER BY at DESC LIMIT 1", (sid,))
        mem_pct = (round(last["mem_mb"] * 100 / last["limit_mb"])
                   if last and last["mem_mb"] and last["limit_mb"] and now - last["at"] < 600 else None)
        mods_dir = Path(s.data_path) / "mods"
        mods = [p.name.lower() for p in mods_dir.glob("*.jar")] if mods_dir.is_dir() else []
        first = self.db.one("SELECT min(at) AS t FROM metrics WHERE server_id=?", (sid,))
        days_tracked = int((now - first["t"]) / 86400) if first and first["t"] else 0
        played = self.db.one("SELECT count(*) AS n FROM metrics WHERE server_id=? AND at >= ? AND players > 0",
                             (sid, now - 14 * 86400))["n"]
        failed = 0
        for b in self.db.q("SELECT state FROM backups WHERE server_id=? AND state IN ('ok','failed') "
                           "ORDER BY created_at DESC LIMIT 5", (sid,)):
            if b["state"] != "failed":
                break
            failed += 1
        # Lag belongs to a session that has ended once the server is asleep or stopped: nobody can feel it now,
        # so it must not keep the server flagged for a day after the last stop.
        if last and now - last["at"] < 600 and not self.db.one(
                "SELECT running FROM metrics WHERE server_id=? ORDER BY at DESC LIMIT 1", (sid,))["running"]:
            day = [e for e in day if e["kind"] != "lag"]
        recs = health.recommend(s, day, mem_pct=mem_pct, mods=mods, play_minutes_14d=played,
                                days_tracked=days_tracked, failed_backups=failed)
        recs += [health.world_warning(a) for a in worlds.rows(self.db, sid)
                 if a['percentage'] is not None and a['percentage'] >= s.world_warning_pct]
        waiting = json.loads(self.db.get_meta("world_build_hold:" + sid) or "{}")
        if waiting.get("why"):
            recs.append({"id": "world-build-recovery", "severity": "warn",
                         "title": "A world build was cut off and the server is still on its build settings",
                         "why": f"Mudhut was restarted during a world build. It has not stopped the server to put its normal settings back, "
                                f"because {waiting['why']}. It checks again every minute and will do it as soon as that is no longer true.",
                         "steps": ["Let the generation finish (World tab), or cancel it there.",
                                   "Normal memory settings come back by themselves afterwards, with one restart."],
                         "links": [], "patch": {}})
        hit = drift.get(self.db, sid)
        if hit:
            recs.append(drift.recommendation(hit))
        observed = self._world_distance.get(sid)
        if observed:
            positions = self.db.q('SELECT dimension,x,z,at FROM world_positions WHERE server_id=? AND at>=? AND at<=?',
                                  (sid, now - world_distance.RECENT_SECONDS, now))
            recs += world_distance.recommend(observed[1], positions, now)
        # The log scan has never run (new server, or it has never existed in Docker): "ok" would mean "nothing
        # looked", so the UI says "Awaiting first check" instead of "Healthy".
        checked_at = self.db.get_meta(f"health_cursor:{sid}")
        from . import activity_paging
        event_page = activity_paging.page(self.db, 'health', server_id=sid, until=now)
        return {"status": health.overall(recs), "recommendations": recs, "mem_pct": mem_pct, "now": now,
                "checked": bool(checked_at), "checked_at": float(checked_at) if checked_at else None,
                "events": event_page['items'], "event_page": {k: v for k, v in event_page.items() if k != 'items'},
                "summary": activity_paging.health_summary(self.db, sid, event_page)}

    # ---- email -----------------------------------------------------------------------
    def notify_cfg(self) -> dict:
        c = {k: self.db.get_meta(k) for k in NOTIFY_KEYS}
        c["smtp_password"] = self.db.get_meta("smtp_password")
        return c

    def recipients(self) -> list[str]:
        return [a.strip() for a in self.db.get_meta("email_to").replace(";", ",").split(",") if a.strip()]

    def pushing(self) -> bool:
        return bool(self.db.get_meta("push_url"))

    def push(self, title: str, text: str, level: str = "warn") -> bool:
        """The same alert to the phone channel, if one is set. True when it was delivered. A webhook outage must
        never break what noticed the problem."""
        url = self.db.get_meta("push_url")
        if not url:
            return False
        try:
            self.send_push(url, self.db.get_meta("push_format") or "ntfy", title, text, level)
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("push alert failed: %s", e)
            return False

    def mail(self, subject: str, text: str, html_body: str = "") -> None:
        self.send_mail(self.notify_cfg(), self.recipients(), subject, text, html_body)

    def _push_alert(self, sid: str, s: ServerSettings, bad: list[dict], now: float) -> None:
        fresh = []
        for e in bad:
            key = f"push_sent:{sid}:{e['kind']}"
            if now - float(self.db.get_meta(key) or 0) >= ALERT_COOLDOWN:
                fresh.append(e)
                self.db.set_meta(key, str(now))
        if fresh:
            more = f" (+{len(fresh) - 1} more)" if len(fresh) > 1 else ""
            self.browser_push("server_problem", f"{s.name} needs a look", fresh[0]["title"] + more, server_id=sid)

    def alert(self, sid: str, s: ServerSettings, bad: list[dict], now: float) -> None:
        self._push_alert(sid, s, bad, now)       # browser notifications don't depend on the email switch
        if self.db.get_meta("alerts") != "1" or not (self.recipients() or self.pushing()):
            return
        fresh = [e for e in bad if now - float(self.db.get_meta(f"alert_sent:{sid}:{e['kind']}") or 0) >= ALERT_COOLDOWN]
        if not fresh:
            return
        def sent() -> None:
            for e in fresh:
                self.db.set_meta(f"alert_sent:{sid}:{e['kind']}", str(now))
        recs = self.server_health(sid, s, now)["recommendations"]
        lines = [f"- {e['title']}" for e in fresh]
        text = (f"{s.name} needs a look:\n\n" + "\n".join(lines) + "\n\n" + _recs_text(recs)
                + "\nOpen Mudhut > " + s.name + " > Health for details.\n")
        tone = "bad" if any(e["severity"] == "bad" for e in fresh) else "warn"
        if self.push(f"{s.name}: {fresh[0]['title']}", "\n".join(lines) + ("\n" + _recs_text(recs) if recs else ""), tone):
            sent()
        if not self.recipients():
            return
        when = dt.datetime.fromtimestamp(now, self.tz).strftime("%a %d %b, %H:%M")
        body = (emails.p(f"Mudhut spotted {'a problem' if len(fresh) == 1 else f'{len(fresh)} problems'} on "
                         f"<b>{html.escape(s.name)}</b> at {html.escape(when)}.")
                + "".join(emails.callout("bad" if e["severity"] == "bad" else "warn", e["title"]) for e in fresh)
                + (f"<h2 style='margin:24px 0 4px;font-size:17px;color:{emails.INK}'>What to do</h2>" + emails.recommendations(recs)
                   if recs else "")
                + emails.p(f"Open Mudhut &rsaquo; <b>{html.escape(s.name)}</b> &rsaquo; <b>Health</b> for the full story. "
                           "You'll get at most one email per problem every 6 hours.", muted=True, size=14, margin="18px 0 0"))
        self.mail(f"[Mudhut] {s.name}: {fresh[0]['title']}", text,
                  emails.layout(title=f"{s.name} needs a look", kicker="Health alert", tone=tone,
                                preheader=fresh[0]["title"], body=body, footer=ADMIN_FOOT))
        sent()

    def notice(self, key: str, title: str, text: str, now: Optional[float] = None, cooldown: int = NOTICE_COOLDOWN) -> bool:
        """One email about something that is not tied to a log line (a failed backup, a full disk).
        Sent at most once per `cooldown` per key, and only when alerts are switched on."""
        now = now or time.time()
        pk = "push_notice_sent:" + key
        if now - float(self.db.get_meta(pk) or 0) >= cooldown:
            self.db.set_meta(pk, str(now))
            kind, _, tail = key.partition(":")
            sid = tail if kind in ("backup", "check", "queued-apply", "queued-apply-failed") and tail else None
            self.browser_push("mudhut_warning", title, text, server_id=sid)
        if self.db.get_meta("alerts") != "1" or not (self.recipients() or self.pushing()):
            return False
        meta = "notice_sent:" + key
        if now - float(self.db.get_meta(meta) or 0) < cooldown:
            return False
        delivered = self.push(title, text, "warn")
        if self.recipients():
            try:
                self.mail(f"[Mudhut] {title}", text, emails.layout(
                    title=title, kicker="Heads up", tone="warn", preheader=text,
                    body=emails.p(html.escape(text)), footer=ADMIN_FOOT))
                delivered = True
            except Exception:  # noqa: BLE001 - a mail outage must not break the job that noticed
                pass
        if delivered:
            self.db.set_meta(meta, str(now))         # the cooldown is only used up by something that really went out
        return delivered

    def check_disks(self, now: float) -> list[str]:
        """Warn before a disk fills: backups and worlds stop working when it does."""
        seen: dict[int, str] = {}
        warned = []
        for label, path in (("worlds", self.cfg.servers_root), ("backups", str(self.cfg.backups_dir))):
            try:
                du = shutil.disk_usage(path)
                dev = os.stat(path).st_dev
            except OSError:
                continue
            if dev in seen:
                continue
            seen[dev] = label
            low = du.free < LOW_DISK_BYTES or du.free * 100 < du.total * LOW_DISK_PCT
            key = "disk:" + str(dev)
            if not low:
                self.db.x("DELETE FROM meta WHERE key=?", ("notice_sent:" + key,))
                continue
            used = self.db.one("SELECT COALESCE(SUM(size),0) AS n FROM backups WHERE state='ok'")["n"]
            warned.append(label)
            self.notice(key, f"Disk is nearly full ({label})",
                        f"The disk holding {label} has {human(du.free)} free of {human(du.total)}. "
                        f"Mudhut's own backups use {human(used)} of it. Delete old backups, lower how many are kept "
                        "in the server's Settings, or free space elsewhere before backups start failing.", now)
        return warned

    # ---- reports -----------------------------------------------------------------------
    def last_slot(self, now: float) -> Optional[float]:
        """The most recent moment a report was due (local time), or None if reports are off."""
        every = self.db.get_meta("report_every") or "off"
        if every not in ("daily", "weekly"):
            return None
        hour = int(self.db.get_meta("report_hour") or 8)
        local = dt.datetime.fromtimestamp(now, self.tz)
        slot = local.replace(hour=hour, minute=0, second=0, microsecond=0)
        if slot > local:
            slot -= dt.timedelta(days=1)
        if every == "weekly":
            slot -= dt.timedelta(days=slot.weekday())   # Monday
            if slot > local:
                slot -= dt.timedelta(days=7)
        return slot.timestamp()

    def maybe_report(self, now: float) -> bool:
        slot = self.last_slot(now)
        if slot is None or not self.recipients():
            return False
        last = self.db.get_meta("last_report_at")
        if not last:  # just switched on: start counting from now, don't send a report straight away
            self.db.set_meta("last_report_at", str(now))
            return False
        if float(last) >= slot:
            return False
        self.send_report(float(last), now)
        return True

    def send_report(self, since: float, now: float) -> None:
        subject, text, body = self.build_report(since, now)
        self.mail(subject, text, body)
        self.db.set_meta("last_report_at", str(now))

    def build_report(self, since: float, now: float) -> tuple[str, str, str]:
        rows, texts, worst = [], [], "ok"
        counts = {"ok": 0, "warn": 0, "bad": 0}
        for sid, _row, s in self.servers():
            h = self.server_health(sid, s, now)
            if h["status"] == "bad" or (h["status"] == "warn" and worst == "ok"):
                worst = h["status"]
            m = self.db.one(
                "SELECT max(players) AS peak, sum(CASE WHEN players > 0 THEN 1 ELSE 0 END) AS played, "
                "avg(CASE WHEN running = 1 THEN cpu END) AS cpu, sum(running) AS up, count(*) AS n "
                "FROM metrics WHERE server_id=? AND at >= ?", (sid, since))
            disk = self.db.one("SELECT disk FROM metrics WHERE server_id=? AND disk IS NOT NULL "
                               "ORDER BY at DESC LIMIT 1", (sid,))
            b = self.db.one("SELECT sum(state='ok') AS ok, sum(state='failed') AS failed FROM backups "
                            "WHERE server_id=? AND created_at >= ?", (sid, since))
            ev = self.db.q("SELECT kind, count(*) AS n FROM health_events WHERE server_id=? AND at >= ? "
                           "AND severity != 'info' GROUP BY kind", (sid, since))
            played_h = (m["played"] or 0) / 60
            stats = {
                "Played": f"{played_h:.1f} h" if played_h else "nobody",
                "Peak players": str(m["peak"] or 0),
                "Awake": f"{(m['up'] or 0) * 100 // max(m['n'] or 1, 1)}%",
                "Avg CPU": f"{m['cpu']:.2f} cores" if m["cpu"] is not None else "-",
                "World": human(disk["disk"]) if disk else "-",
                "Backups": f"{b['ok'] or 0} ok" + (f", {b['failed']} failed" if b["failed"] else ""),
            }
            issues = ", ".join(f"{KIND_WORDS.get(r['kind'], r['kind'])} ({r['n']}×)" for r in ev) or "none"
            label = {"ok": "Healthy", "warn": "Worth a look", "bad": "Needs attention"}[h["status"]]
            counts[h["status"]] += 1
            rows.append(emails.section(
                html.escape(s.name), right=emails.badge(h["status"], label),
                body=emails.stat_grid(list(stats.items()))
                + (emails.p(f"<b>Problems:</b> {html.escape(issues)}", size=14, margin="10px 0 0") if ev else "")
                + emails.recommendations(h["recommendations"])))
            texts.append(f"== {s.name}: {label} ==\n" + "\n".join(f"{k}: {v}" for k, v in stats.items())
                         + f"\nProblems: {issues}\n" + _recs_text(h["recommendations"]))
        try:
            du = shutil.disk_usage(self.cfg.backups_dir)
            disk_line = f"Backup disk: {human(du.free)} free of {human(du.total)}"
        except OSError:
            disk_line = ""
        start = dt.datetime.fromtimestamp(since, self.tz).strftime("%a %d %b %H:%M")
        end = dt.datetime.fromtimestamp(now, self.tz).strftime("%a %d %b %H:%M")
        head = {"ok": "all healthy", "warn": "something worth a look", "bad": "something needs attention"}[worst]
        subject = f"[Mudhut] Report {end[:10]}: {head}"
        every = self.db.get_meta("report_every")
        n = len(rows)
        summary = (f"{counts['ok']} of {n} server{'s' if n != 1 else ''} healthy"
                   + (f", {counts['warn']} worth a look" if counts["warn"] else "")
                   + (f", {counts['bad']} need{'s' if counts['bad'] == 1 else ''} attention" if counts["bad"] else ""))
        intro = emails.p(f"{html.escape(start)} &ndash; {html.escape(end)}", muted=True, size=14, margin="-8px 0 14px")
        intro += emails.callout(worst, summary if n else "No servers yet", html.escape(disk_line) if disk_line else "")
        title = {"ok": "All healthy", "warn": "Something's worth a look", "bad": "Something needs attention"}[worst]
        body = emails.layout(
            title=title, kicker=f"{'Weekly' if every == 'weekly' else 'Daily'} report", tone="" if worst == "ok" else worst,
            preheader=f"{summary}. {disk_line}".strip(), footer=ADMIN_FOOT,
            body=intro + "".join(rows))
        text = f"Mudhut report {start} - {end}\n{disk_line}\n\n" + ("\n\n".join(texts) or "No servers yet.")
        return subject, text, body


def _recs_text(recs: list[dict]) -> str:
    if not recs:
        return "Nothing to fix.\n"
    out = []
    for r in recs:
        out.append(f"* {r['title']} - {r['why']}")
        out += [f"    - {step}" for step in r["steps"]]
    return "Recommended:\n" + "\n".join(out) + "\n"
