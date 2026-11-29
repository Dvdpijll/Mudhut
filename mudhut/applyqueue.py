"""Apply when empty: the admin saves settings now and Mudhut applies them (a restart) once
nobody has been on the server for a while. "Nobody" is judged from the monitor's
one-minute samples, so unknown never counts as empty."""
from __future__ import annotations

import json
import time
from typing import Optional

KEY = "apply_queue:"
QUIET_DEFAULT = 15          # minutes with nobody on before a queued Apply runs
FRESH = 180                 # the newest sample must be this recent, or the monitor can't vouch for "empty"


def get(db, sid: str) -> Optional[dict]:
    raw = db.get_meta(KEY + sid)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def put(db, sid: str, who: str, quiet_minutes: int, override_dependencies: bool, set_aside_old: bool,
        now: Optional[float] = None) -> dict:
    entry = {"who": who, "at": now or time.time(), "quiet_minutes": quiet_minutes,
             "override_dependencies": override_dependencies, "set_aside_old": set_aside_old}
    db.set_meta(KEY + sid, json.dumps(entry))
    return entry


def clear(db, sid: str) -> None:
    db.x("DELETE FROM meta WHERE key=?", (KEY + sid,))


def queued_ids(db) -> list[str]:
    return [r["key"][len(KEY):] for r in db.q("SELECT key FROM meta WHERE key LIKE ?", (KEY + "%",))]


def quiet_seconds(db, sid: str, now: Optional[float] = None) -> Optional[float]:
    """How long the server has been continuously empty (a stopped, sleeping server counts as
    empty), or None when the samples can't say. A sample with players unknown or above 0 ends it."""
    now = now or time.time()
    newest = db.one("SELECT max(at) AS at, min(at) AS first FROM metrics WHERE server_id=?", (sid,))
    if not newest or newest["at"] is None or now - newest["at"] > FRESH:
        return None
    busy = db.one("SELECT max(at) AS at FROM metrics WHERE server_id=? AND (players IS NULL OR players > 0)", (sid,))
    since = max((busy and busy["at"]) or 0, newest["first"])
    return max(0.0, newest["at"] - since)


def public(db, sid: str, now: Optional[float] = None) -> Optional[dict]:
    """What the page shows: who queued it, the wait, and how much of it has passed."""
    entry = get(db, sid)
    if not entry:
        return None
    q = quiet_seconds(db, sid, now)
    return {"who": entry["who"], "at": entry["at"], "quiet_minutes": entry["quiet_minutes"],
            "quiet_seconds": None if q is None else int(q)}
