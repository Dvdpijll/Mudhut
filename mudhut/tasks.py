"""Timed tasks for a server: restart it at 4am with a warning, send a message, run a command, back it up.

Pure scheduling logic lives here (validation, "when next", "which warnings are due"); main.py runs the
actions from its once-a-minute scheduler tick, using the same code paths as the buttons on the page.
"""
import datetime as dt
import json
import re
import zoneinfo
from dataclasses import dataclass
from typing import Optional

KINDS = ("restart", "stop", "start", "message", "command", "backup")
NEEDS_TEXT = ("message", "command")
CAN_WARN = ("restart", "stop")
WARN_CHOICES = (1, 2, 3, 5, 10, 15, 30)
MAX_PER_SERVER = 30
# A task whose time passed while Mudhut was down still runs if it's this recent; older ones are skipped.
GRACE_SECONDS = 10 * 60

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
EVERY_DAY, WEEKDAYS, WEEKENDS = 127, 31, 96


class TaskError(ValueError):
    pass


@dataclass
class Spec:
    name: str
    kind: str
    arg: str
    days: int
    at: str
    warn: list[int]
    enabled: bool


def clean(name: str, kind: str, arg: str, days: int, at: str, warn: list[int], enabled: bool = True) -> Spec:
    name = " ".join((name or "").split())
    if not 1 <= len(name) <= 60:
        raise TaskError("Give the task a name (up to 60 characters)")
    if kind not in KINDS:
        raise TaskError("Unknown kind of task")
    arg = (arg or "").strip()
    if kind in NEEDS_TEXT:
        if kind == "command":
            arg = arg.lstrip("/").strip()
        if not arg:
            raise TaskError("Say what to send" if kind == "message" else "Type the command to run")
        if len(arg) > 256 or re.search(r"[\r\n\x00]", arg):
            raise TaskError("Keep it to one line of up to 256 characters")
    else:
        arg = ""
    if not isinstance(days, int) or not 1 <= days <= 127:
        raise TaskError("Pick at least one day")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at or ""):
        raise TaskError("Time must look like 04:00")
    warn = sorted({int(w) for w in warn or []}, reverse=True)
    if any(w not in WARN_CHOICES for w in warn):
        raise TaskError("Warnings can be 1, 2, 3, 5, 10, 15 or 30 minutes before")
    if warn and kind not in CAN_WARN:
        raise TaskError("Only restarts and stops can warn players first")
    return Spec(name, kind, arg, days, at, warn, bool(enabled))


def next_run(days: int, at: str, tz: str, after: float) -> float:
    """The next time (epoch seconds) strictly after `after` that falls on one of `days` at `at` in zone `tz`."""
    zone = zoneinfo.ZoneInfo(tz)
    hh, mm = int(at[:2]), int(at[3:])
    start = dt.datetime.fromtimestamp(after, zone)
    for offset in range(0, 9):
        day = (start + dt.timedelta(days=offset)).date()
        if not days & (1 << day.weekday()):
            continue
        cand = dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=zone)
        if cand.timestamp() > after:
            return cand.timestamp()
    raise TaskError("No day selected")


def describe(days: int, at: str) -> str:
    if days == EVERY_DAY:
        when = "Every day"
    elif days == WEEKDAYS:
        when = "Weekdays"
    elif days == WEEKENDS:
        when = "Weekends"
    else:
        when = ", ".join(n for i, n in enumerate(DAY_NAMES) if days & (1 << i))
    return f"{when} at {at}"


def warnings_due(warn: list[int], due_at: float, already: list[int], now: float) -> list[int]:
    """Warnings (minutes before) whose moment has come but haven't been sent for this run. Only the
    latest one that's due is returned if several are, so a late tick doesn't send a burst of messages."""
    due = [w for w in warn if w not in already and due_at - w * 60 <= now < due_at]
    return due[-1:] if due else []


def warned_state(raw: str, due_at: float) -> list[int]:
    try:
        d = json.loads(raw or "{}")
    except ValueError:
        return []
    return list(d.get("sent", [])) if d.get("for") == due_at else []


def warn_text(kind: str, minutes: int) -> str:
    what = "restarting" if kind == "restart" else "shutting down"
    return f"Server {what} in {minutes} minute{'s' if minutes != 1 else ''}"


def stale(due_at: float, now: float) -> bool:
    return now - due_at > GRACE_SECONDS


def public(row: dict, tz: str, now: Optional[float] = None) -> dict:
    return {"id": row["id"], "name": row["name"], "kind": row["kind"], "arg": row["arg"], "days": row["days"], "at": row["at_time"],
            "warn": json.loads(row["warn"] or "[]"), "enabled": bool(row["enabled"]), "next_run": row["next_run"] if row["enabled"] else None,
            "last_run": row["last_run"], "last_result": row["last_result"], "created_by": row["created_by"],
            "when": describe(row["days"], row["at_time"])}
