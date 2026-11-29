"""Who plays, and how much.

Two sources, because neither is enough alone:

* Minecraft's own stats files (``<world>/players/stats/<uuid>.json`` on 26.x,
  ``<world>/stats/`` before) count every tick a player has ever spent on the
  world, from long before Mudhut. That's the all-time figure.
* The monitor sees who's online once a minute (``list`` over RCON). Those
  minutes, per player per local day, give "this week", "this month" and
  "last seen", which the stats files can't.
"""
import datetime as dt
import json
import re
import time
from pathlib import Path
from typing import Optional

TICKS_PER_SECOND = 20
MAX_GAP = 150        # seconds: a longer gap between samples (Mudhut was down) isn't counted
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# 1.17+ calls it play_time; before that the same tick count was play_one_minute.
PLAY_KEYS = ("minecraft:play_time", "minecraft:play_one_minute")


def _level(data_path: str) -> str:
    try:
        for line in (Path(data_path) / "server.properties").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("level-name="):
                name = line.split("=", 1)[1].strip()
                if name and re.fullmatch(r"[A-Za-z0-9 _.-]{1,64}", name) and name not in (".", ".."):
                    return name
    except OSError:
        pass
    return "world"


_cache: dict[str, tuple[float, dict]] = {}
CACHE_FOR = 300   # the player page asks often; stats files only change when someone logs out


def all_time(data_path: str, limit: int = 5000, now: Optional[float] = None) -> dict[str, float]:
    """uuid -> seconds ever played on this world, from Minecraft's stats files."""
    now = now or time.time()
    hit = _cache.get(data_path)
    if hit and now - hit[0] < CACHE_FOR:
        return hit[1]
    out = _read_all_time(data_path, limit)
    _cache[data_path] = (now, out)
    return out


def _read_all_time(data_path: str, limit: int) -> dict[str, float]:
    world = Path(data_path) / _level(data_path)
    out: dict[str, float] = {}
    for folder in (world / "players" / "stats", world / "stats"):
        try:
            files = sorted(folder.glob("*.json"))[:limit]
        except OSError:
            continue
        for f in files:
            uuid = f.stem.lower()
            if not UUID_RE.match(uuid) or uuid in out:
                continue
            try:
                if f.is_symlink() or f.stat().st_size > 1_000_000:
                    continue
                custom = json.loads(f.read_text(encoding="utf-8")).get("stats", {}).get("minecraft:custom", {})
            except (OSError, ValueError, AttributeError):
                continue
            ticks = next((custom[k] for k in PLAY_KEYS if isinstance(custom.get(k), (int, float))), None)
            if ticks is not None and ticks >= 0:
                out[uuid] = ticks / TICKS_PER_SECOND
    return out


def known_names(data_path: str) -> dict[str, str]:
    """uuid -> name the server last saw them as (usercache.json), lowercased uuids."""
    try:
        raw = json.loads((Path(data_path) / "usercache.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for e in raw if isinstance(raw, list) else []:
        if isinstance(e, dict) and isinstance(e.get("uuid"), str) and isinstance(e.get("name"), str):
            out[e["uuid"].lower()] = e["name"][:32]
    return out


def credit(db, server_id: str, names: list[str], now: float, prev_at: Optional[float], tz) -> None:
    """Add the time since the previous sample to everyone online now."""
    if not names:
        return
    gap = (now - prev_at) if prev_at else 60.0
    if gap <= 0 or gap > MAX_GAP:
        gap = 60.0 if not prev_at else 0.0
    day = dt.datetime.fromtimestamp(now, tz).strftime("%Y-%m-%d")
    for n in {n[:32] for n in names if n}:
        if gap:
            db.x("INSERT INTO playtime(server_id, name, day, seconds) VALUES(?,?,?,?) "
                 "ON CONFLICT(server_id, name, day) DO UPDATE SET seconds = seconds + excluded.seconds",
                 (server_id, n, day, gap))
        db.x("INSERT INTO player_seen(server_id, name, last_seen) VALUES(?,?,?) "
             "ON CONFLICT(server_id, name) DO UPDATE SET last_seen = excluded.last_seen",
             (server_id, n, now))


def summary(db, server_id: str, data_path: str, now: float, tz, people: list[dict]) -> list[dict]:
    """One row per player: today / 7 days / 30 days (Mudhut's samples), all time
    (the world's stats), last seen. Matches names to uuids through the whitelist,
    ops and the server's usercache, so renamed players stay one row."""
    today = dt.datetime.fromtimestamp(now, tz).date()
    d7, d30 = (today - dt.timedelta(days=6)).isoformat(), (today - dt.timedelta(days=29)).isoformat()
    rows: dict[str, dict] = {}

    def row(name: str) -> dict:
        key = name.lower()
        if key not in rows:
            rows[key] = {"name": name, "uuid": None, "today": 0.0, "week": 0.0, "month": 0.0,
                         "all_time": None, "last_seen": None}
        return rows[key]

    for r in db.q("SELECT name, day, seconds FROM playtime WHERE server_id=? AND day >= ?", (server_id, d30)):
        x = row(r["name"])
        x["month"] += r["seconds"]
        if r["day"] >= d7:
            x["week"] += r["seconds"]
        if r["day"] == today.isoformat():
            x["today"] += r["seconds"]
    for r in db.q("SELECT name, last_seen FROM player_seen WHERE server_id=?", (server_id,)):
        row(r["name"])["last_seen"] = r["last_seen"]
    names = known_names(data_path)
    for p in people:
        if p.get("uuid") and p.get("name"):
            names.setdefault(p["uuid"].lower(), p["name"])
    by_name = {v.lower(): k for k, v in names.items()}
    for key, x in rows.items():
        x["uuid"] = by_name.get(key)
    for uuid, secs in all_time(data_path).items():
        name = names.get(uuid)
        x = next((r for r in rows.values() if r["uuid"] == uuid), None)
        if x is None:
            x = row(name or uuid[:8])
            x["uuid"] = uuid
        x["all_time"] = secs
    # Mudhut may have counted minutes the stats file hasn't saved yet (it saves on logout).
    for x in rows.values():
        if x["all_time"] is not None:
            x["all_time"] = max(x["all_time"], x["month"])
    return sorted(rows.values(), key=lambda r: (-(r["week"]), -(r["all_time"] or r["month"]), r["name"].lower()))
