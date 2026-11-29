"""Who joined and left, posted to a chat channel (Discord, ntfy or any JSON address).

This is a separate address from the phone alerts on purpose: alerts are for the admin ("Foundry crashed"), this
is for a friends' channel ("Josh joined Survival"). Like the alert address it is a secret, so it is never shown
or put in an error. Players who chose to hide their stats are never announced."""
import re
from typing import Iterable

NAME_RE = re.compile(r"[A-Za-z0-9_]{1,16}")           # what a Minecraft name can be; anything else is not announced
QUIET = 120          # seconds: a player who left and comes straight back (a dropped connection) is not announced again
CAP = (20, 600)      # at most this many posts in this many seconds; past that they are dropped, not queued


def valid_names(names: Iterable[str]) -> set[str]:
    return {n for n in names if isinstance(n, str) and NAME_RE.fullmatch(n)}


def duration(seconds: float) -> str:
    m = int(max(0, seconds) // 60)
    if m < 1:
        return "under a minute"
    if m < 60:
        return f"{m} minute{'s' if m != 1 else ''}"
    h, r = divmod(m, 60)
    return f"{h} hour{'s' if h != 1 else ''}" + (f" {r} min" if r else "")


def _list(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def joined(server: str, names: list[str], online: int) -> tuple[str, str]:
    names = sorted(names)
    text = "The first one on." if online <= len(names) else f"{online} online now."
    return f"{_list(names)} joined {server}", text


def left(server: str, names: list[str], played: dict[str, float], online: int) -> tuple[str, str]:
    names = sorted(names)
    if len(names) == 1 and names[0] in played:
        text = f"Played {duration(played[names[0]])}."
    else:
        text = ""
    text = (text + " " + ("Nobody is on now." if online == 0 else f"{online} still online.")).strip()
    return f"{_list(names)} left {server}", text
