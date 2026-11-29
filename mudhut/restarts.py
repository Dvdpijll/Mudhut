"""A restart at the same time every day, with warnings to the players first.

Switched off until an admin turns it on for a server. The times are in the admin's time zone, and each step
(5-minute warning, 1-minute warning, restart) happens at most once a day."""
import datetime as dt
import json
import re
from typing import Optional

PREFIX = "restart:"
TIME_RE = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
WARNINGS = {"warn5": "Server restarting in 5 minutes", "warn1": "Server restarting in 1 minute - finish up and stand somewhere safe"}


class RestartError(ValueError):
    pass


def _rec(db, sid: str) -> dict:
    try:
        rec = json.loads(db.get_meta(PREFIX + sid) or "{}")
    except ValueError:
        rec = {}
    return rec if isinstance(rec, dict) else {}


def get(db, sid: str) -> dict:
    rec = _rec(db, sid)
    return {"enabled": bool(rec.get("enabled")), "time": rec.get("time") or "04:00", "done": dict(rec.get("done") or {})}


STEPS = (("warn5", -5, -1), ("warn1", -1, 0), ("go", 0, 5))


def _target(rec: dict, local: dt.datetime) -> dt.datetime:
    """The restart moment nearest to `local` (so a 00:02 restart is found from 23:58, and a late tick from 00:01)."""
    hh, mm = (int(x) for x in rec["time"].split(":"))
    target = local.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if target - local > dt.timedelta(hours=12):
        target -= dt.timedelta(days=1)
    elif local - target > dt.timedelta(hours=12):
        target += dt.timedelta(days=1)
    return target


def set_schedule(db, sid: str, enabled: bool, time: str, local: Optional[dt.datetime] = None) -> dict:
    if not TIME_RE.fullmatch(time or ""):
        raise RestartError("Pick a time like 04:00")
    rec = get(db, sid)
    if (rec["time"], rec["enabled"]) != (time, bool(enabled)):
        rec["done"] = {}                                   # a new time starts a fresh day ...
        if enabled and local is not None:
            # ... but a step whose moment has already begun is not run late: switching it on at 04:03 for 04:00
            # must not restart the server with no warning. The first restart is the next one.
            target = _target({"time": time}, local)
            minutes = (local - target).total_seconds() / 60
            for name, lo, _hi in STEPS:
                if minutes >= lo:
                    rec["done"][name] = target.strftime("%Y-%m-%d")
    rec.update(enabled=bool(enabled), time=time)
    db.set_meta(PREFIX + sid, json.dumps(rec))
    return rec


def stage(rec: dict, local: dt.datetime) -> Optional[tuple[str, str]]:
    """(step, day it belongs to) when something is due right now, else None. `local` is in the admin's time zone."""
    if not rec["enabled"]:
        return None
    target = _target(rec, local)
    minutes = (local - target).total_seconds() / 60        # negative before the restart time
    day = target.strftime("%Y-%m-%d")
    for name, lo, hi in STEPS:
        if lo <= minutes < hi and rec["done"].get(name) != day:
            return name, day
    return None


def mark(db, sid: str, step: str, day: str) -> None:
    rec = get(db, sid)
    rec["done"][step] = day
    db.set_meta(PREFIX + sid, json.dumps(rec))
