"""Stops a server that keeps crashing, instead of letting it restart for ever.

Docker already restarts a server that crashes (the compose file says `restart: unless-stopped`), and Mudhut tells
the admin when that happens. What nobody handles is a server that crashes the moment it starts, for example after a
bad mod: it would restart, crash, restart, crash all night, filling the log and the disk. The guard counts those
automatic restarts, and when there are too many in a short time it stops the server and sends an alert.

On unless an admin turns it off for a server. It only counts restarts Docker made on its own, never a Restart or
Apply pressed in Mudhut."""
import json
from typing import Optional

PREFIX = "crashguard:"
WINDOW = 1800            # seconds: how far back crashes are counted
LIMIT = 3                # this many automatic restarts inside the window trips the guard


def _rec(db, sid: str) -> dict:
    try:
        rec = json.loads(db.get_meta(PREFIX + sid) or "{}")
    except ValueError:
        rec = {}
    return rec if isinstance(rec, dict) else {}


def get(db, sid: str) -> dict:
    rec = _rec(db, sid)
    enabled = rec.get("enabled", True) is not False
    return {"enabled": enabled, "tripped_at": rec.get("tripped_at"),
            "tripped_count": rec.get("tripped_count") or 0, "window_minutes": WINDOW // 60, "limit": LIMIT,
            # Held = known broken. Nothing may start it again (a player's wake, a daily restart, the router) until the
            # admin starts it or applies a fix. Only while the guard is on: an admin who switched it off wants no help.
            "held": enabled and bool(rec.get("held")), "held_at": rec.get("held_at"), "held_reason": rec.get("held_reason", "")}


def hold(db, sid: str, now: float, reason: str = "") -> None:
    rec = _rec(db, sid)
    rec.update(held=True, held_at=now, held_reason=reason[:300], stamps=[])
    db.set_meta(PREFIX + sid, json.dumps(rec))


def release(db, sid: str) -> bool:
    """The admin is starting it or applying a fix: let it run, and count crashes afresh. True if it was held."""
    rec = _rec(db, sid)
    if not rec.get("held"):
        return False
    rec.update(held=False, stamps=[])
    db.set_meta(PREFIX + sid, json.dumps(rec))
    return True


def set_enabled(db, sid: str, on: bool) -> dict:
    rec = _rec(db, sid)
    rec["enabled"] = bool(on)
    if on:
        rec["stamps"] = []                      # a fresh start: old crashes do not count against it
    db.set_meta(PREFIX + sid, json.dumps(rec))
    return get(db, sid)


def observe(db, sid: str, restart_count: Optional[int], now: float) -> int:
    """Remember the restarts Docker has made since the last look; returns how many fall inside the window.

    Docker keeps one running total for the container. It goes back to 0 when the container is made again (Apply),
    which is treated as the start of a new count."""
    rec = _rec(db, sid)
    if restart_count is None:
        return 0
    last = rec.get("count")
    stamps = [t for t in (rec.get("stamps") or []) if now - t < WINDOW]
    if last is not None and restart_count > last:
        stamps += [now] * min(restart_count - last, 20)
    rec.update(count=restart_count, stamps=stamps)
    db.set_meta(PREFIX + sid, json.dumps(rec))
    return len(stamps)


def trip(db, sid: str, now: float, count: int, reason: str = "") -> None:
    rec = _rec(db, sid)
    rec.update(tripped_at=now, tripped_count=count, stamps=[], held=True, held_at=now,
               held_reason=reason[:300] or rec.get("held_reason", ""))
    db.set_meta(PREFIX + sid, json.dumps(rec))
