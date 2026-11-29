"""Does a running game server still match what Mudhut would generate for it?

Nothing here changes a container. It only compares and reports, so a restart of Mudhut (or a
look at Health) shows what an Apply WOULD change and whether it is safe to do now, instead of
anyone finding out by a server restarting under its players.

The compared pair is "what Apply last wrote" (the applied settings, rendered by the same
compose.plan that Apply uses) against the live container. That is the case that bit on
2026-10-28: Foundry ran 4 GB / 8 GB while the saved and applied settings said 11 GB / 14 GB.
"""
from __future__ import annotations

import json
import time
from typing import Callable, Optional

from . import cutover_compare

KEY = "drift:"


def held_reason(*, state: str, players: Optional[int], job_active: bool, world_build: bool, pregen: bool) -> Optional[str]:
    """Why a recreate must wait right now, or None when it could go ahead.
    A server that is not running has no one to disconnect and nothing to interrupt."""
    if job_active:
        return "a backup, restore or other job is running on it"
    if world_build or pregen:
        return "a world pre-generation is running"
    if state == "running":
        if players is None:
            return "it is running and nobody can say whether players are on"
        if players > 0:
            return f"{players} player{'s' if players != 1 else ''} online"
        return "it is running (an Apply would restart it)"
    return None


def compare(service: dict, attrs: Optional[dict]) -> list[str]:
    """Names of the settings that differ between the generated service and the live container
    (cutover_compare's list, without the server.properties check: the image rewrites that file)."""
    if attrs is None:
        return []
    image_ids = {service["image"]: attrs.get("Image")}      # tag drift is reported by image review, not here
    found = cutover_compare.compare(service, attrs, image_ids)
    return [f for f in found if not f.startswith("server.properties") and f != "server.properties unavailable"]


def check_one(*, sid: str, name: str, service: dict, attrs: Optional[dict], state: str, players: Optional[int],
              job_active: bool, world_build: bool, pregen: bool, now: float) -> Optional[dict]:
    fields = compare(service, attrs)
    if not fields:
        return None
    why = held_reason(state=state, players=players, job_active=job_active, world_build=world_build, pregen=pregen)
    return {"server_id": sid, "name": name, "fields": fields, "held": why, "state": state, "at": now}


def check_all(db, *, servers: list[dict], render: Callable[[str, dict], dict], inspect: Callable[[str], Optional[dict]],
              status: Callable[[str], dict], players: Callable[[str], Optional[int]], job_active: Callable[[str], bool],
              pregen: Callable[[str], bool] = lambda sid: False, log=None, now: Optional[float] = None) -> list[dict]:
    """Compare every applied server with its container and remember the answer (meta drift:<id>).
    Never starts, stops or recreates anything. Returns the servers that differ."""
    now = now or time.time()
    out = []
    for row in servers:
        sid = row["id"]
        try:
            if not row.get("applied"):
                db.x("DELETE FROM meta WHERE key=?", (KEY + sid,))
                continue
            state = status(sid).get("state", "unknown")
            attrs = inspect(sid) if state not in ("missing", "unknown") else None
            service = render(sid, row)
            hit = check_one(sid=sid, name=row.get("name") or sid, service=service, attrs=attrs, state=state,
                            players=players(sid), job_active=job_active(sid),
                            world_build=bool(db.get_meta("world_build:" + sid)),
                            pregen=bool(pregen(sid)), now=now)
        except Exception as error:  # noqa: BLE001 - one server's trouble must not hide the others
            if log:
                log.warning("drift check for %s failed: %s", sid, error)
            continue
        if hit is None:
            db.x("DELETE FROM meta WHERE key=?", (KEY + sid,))
            continue
        db.set_meta(KEY + sid, json.dumps(hit))
        out.append(hit)
        if log:
            log.info("%s: the running container differs from its settings (%s). Left alone%s.",
                     hit["name"], ", ".join(hit["fields"][:8]), f": {hit['held']}" if hit["held"] else " (not running, so Apply is harmless)")
    return out


def get(db, sid: str) -> Optional[dict]:
    raw = db.get_meta(KEY + sid)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def recommendation(hit: dict) -> dict:
    """Health card for one server whose container differs from its settings."""
    fields = ", ".join(hit["fields"][:6]) + ("…" if len(hit["fields"]) > 6 else "")
    held = hit.get("held")
    return {"id": "drift", "severity": "info",
            "title": "The running server differs from its saved settings",
            "why": f"Differences: {fields}. Mudhut has not changed anything. " +
                   (f"Pressing Apply would recreate it, and it is held back right now: {held}." if held else
                    "It is not running, so pressing Apply will bring it in line without disconnecting anyone."),
            "steps": ["Press Apply (or queue it for when the server is empty) when you want it to match.",
                      "Or change the setting back so the saved value matches what is running."],
            "links": [], "patch": {}}
