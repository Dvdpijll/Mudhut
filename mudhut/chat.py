"""Web chat: the in-game chat on the player page, and messages typed there sent into the game.

Reading needs no mod or plugin: every loader writes public chat to the server log as ``<Name> message``
(``[Not Secure] <Name> message`` on newer vanilla). Mudhut reads the log from where it last stopped and keeps a
couple of weeks of it. Private messages (/msg, /tell) are not written there, so they never show.

Sending uses ``tellraw @a`` over RCON. tellraw output never reaches the log, so a web message can't be read back
in as a second copy; Mudhut stores it itself when it is sent.
"""
import json
import re
import time
from typing import Iterable, Optional

KEEP = 14 * 86400           # how long chat is kept
BODY_MAX = 256              # what Minecraft itself allows in one chat message
SEND_CAP = (5, 15)          # at most this many web messages per player in this many seconds
PAGE = 100

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Za-z0-9]|[\x00-\x08\x0b-\x1f\x7f]")
COLOUR = re.compile(r"§.?")
NAME = re.compile(r"[A-Za-z0-9_]{1,16}")
# "...]: <Steve> hi", "...]: [Not Secure] <Steve> hi", "...] [Server thread/INFO] [minecraft/MinecraftServer]: <Steve> hi"
SAY = re.compile(r"\]:\s+(?:\[Not Secure\]\s+)?<([^<>]{1,64})>\s(.*)$")
EMOTE = re.compile(r"\]:\s+(?:\[Not Secure\]\s+)?\*\s([A-Za-z0-9_]{1,16})\s(.+)$")
JOIN = re.compile(r"\]:\s+([A-Za-z0-9_]{1,16}) (joined|left) the game\s*$")
STAMP = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?Z\s?(.*)$")


def stamp_key(ts: str, frac: Optional[str]) -> str:
    """Docker's RFC 3339 time as a string that sorts correctly (its fractions vary in length)."""
    return f"{ts}.{(frac or '').ljust(9, '0')}"


def _epoch(key: str) -> float:
    import datetime as dt
    base, frac = key.split(".")
    return dt.datetime.strptime(base, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp() + int(frac) / 1e9


def speaker(raw: str) -> Optional[str]:
    """The player's name out of what sat between < and >. Ranks and prefixes ('[Admin] Dave') are dropped."""
    names = NAME.findall(COLOUR.sub("", raw))
    return names[-1] if names else None


def parse(text: str, after: str = "") -> tuple[list[dict], str]:
    """Chat lines in Docker log text (with timestamps) that are newer than `after`; returns them and the new cursor."""
    out, cursor = [], after
    # Docker ends lines with a newline only. Not splitlines(): Forge's console puts a carriage return in the middle
    # of a line (it redraws its ">" prompt), which would cut the timestamp off the chat text.
    for line in text.split("\n"):
        m = STAMP.match(line)
        if not m:
            continue
        key = stamp_key(m[1], m[2])
        if key <= after:
            continue
        cursor = max(cursor, key)
        body = ANSI.sub("", m[3])
        hit = SAY.search(body)
        if hit:
            who = speaker(hit[1])
            said = COLOUR.sub("", hit[2]).strip()
            if who and said:
                out.append({"at": _epoch(key), "name": who, "body": said[:BODY_MAX], "kind": "game"})
            continue
        hit = EMOTE.search(body)
        if hit:
            out.append({"at": _epoch(key), "name": hit[1], "body": COLOUR.sub("", hit[2]).strip()[:BODY_MAX], "kind": "emote"})
            continue
        hit = JOIN.search(body)
        if hit:
            out.append({"at": _epoch(key), "name": hit[1], "body": "", "kind": "join" if hit[2] == "joined" else "leave"})
    return out, cursor


def clean(text: str) -> str:
    """What a web message may contain: one line of printable text, no colour codes."""
    text = COLOUR.sub("", str(text or ""))
    text = "".join(ch for ch in text if ch.isprintable())
    return re.sub(r"\s+", " ", text).strip()[:BODY_MAX]


def tellraw(name: str, body: str) -> str:
    """The command that shows '[web] Name: message' to everyone in the game. A plain JSON text component is
    read by every version from 1.7 (JSON) to 26.x (SNBT also accepts quoted JSON), so it needs no version check."""
    comp = {"text": "", "extra": [{"text": "[web] ", "color": "gray"}, {"text": name, "color": "aqua"},
                                  {"text": ": " + body, "color": "white"}]}
    return "tellraw @a " + json.dumps(comp, ensure_ascii=False)


class Limiter:
    """SEND_CAP per key, in memory (a restart forgets it, which is fine for a spam guard)."""
    def __init__(self, cap=SEND_CAP):
        self.n, self.span = cap
        self.hits: dict = {}

    def allow(self, key, now: Optional[float] = None) -> bool:
        now = now or time.time()
        recent = [t for t in self.hits.get(key, []) if now - t < self.span]
        if len(recent) >= self.n:
            self.hits[key] = recent
            return False
        self.hits[key] = recent + [now]
        return True


def rows_out(rows: Iterable[dict], me_names: set[str]) -> list[dict]:
    return [{"id": r["id"], "at": r["at"], "name": r["name"], "body": r["body"], "kind": r["kind"],
             "you": r["name"].lower() in me_names} for r in rows]
