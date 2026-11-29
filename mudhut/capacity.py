"""'Will it fit?': whether this machine has the memory for one more server, or for a bigger one.

A Java server keeps the memory it has taken, so a server is counted at the most it used in the last week
(its container cap if it has no history yet). Asleep servers count too: anyone can wake them by joining,
and then they need their memory back. Two answers come out:

* now: free memory today, minus what the change needs;
* all awake: the same, after every sleeping server has woken up as well (the worst case).
"""
from typing import Optional

MARGIN_MB = 1024        # always leave this much for the machine itself
GB = 1024


def need_mb(memory_gb: float) -> int:
    """The container cap Mudhut gives a server with this heap (see compose.container_limit_mb)."""
    heap = memory_gb * GB
    return int(round(heap + max(1024, heap * 0.25)))


def footprint(srv: dict) -> int:
    """What one server takes once it is up: its real weekly peak, else its cap."""
    peak = srv.get("peak_mb") or 0
    return int(min(peak, srv["cap_mb"])) if peak > 0 else int(srv["cap_mb"])


def room_gb(left_mb: float) -> float:
    """The biggest heap (in half-GB steps) whose container would still fit in left_mb."""
    best = 0.0
    for half in range(2, 257):
        if need_mb(half / 2) > left_mb:
            break
        best = half / 2
    return best


def plan(total_mb: Optional[float], available_mb: Optional[float], servers: list[dict],
         memory_gb: Optional[float] = None, server_id: str = "") -> dict:
    """servers: [{id, name, cap_mb, peak_mb, running, used_mb}]. memory_gb + server_id: that server set to that
    heap (a new server when server_id is ''); without memory_gb, how much room is left."""
    if not total_mb or available_mb is None:
        return {"known": False}
    asleep = [s for s in servers if not s["running"] and s["id"] != server_id]
    wake_mb = sum(footprint(s) for s in asleep)
    change = 0
    if memory_gb is not None:
        new_cap = need_mb(memory_gb)
        mine = next((s for s in servers if s["id"] == server_id), None)
        if mine is None:
            change = new_cap                                  # a new server
        elif mine["running"]:
            change = new_cap - max(mine.get("used_mb") or 0, 0)   # it grows from what it uses now
        else:
            change = new_cap                                  # asleep: all of it comes back on wake
    now_left = available_mb - change - MARGIN_MB
    all_left = now_left - wake_mb
    if memory_gb is None:
        verdict = "ok" if all_left >= 0 else "tight" if now_left >= 0 else "full"
    else:
        verdict = "ok" if all_left >= 0 else "tight" if now_left >= 0 else "no"
    return {"known": True, "total_mb": int(total_mb), "available_mb": int(available_mb), "margin_mb": MARGIN_MB,
            "change_mb": int(change), "asleep_mb": int(wake_mb), "now_left_mb": int(now_left), "all_left_mb": int(all_left),
            "verdict": verdict,
            "room_gb": room_gb(all_left) if memory_gb is None else None,
            "servers": [{"id": s["id"], "name": s["name"], "running": s["running"], "counted_mb": footprint(s),
                         "from_history": bool(s.get("peak_mb"))} for s in servers]}
