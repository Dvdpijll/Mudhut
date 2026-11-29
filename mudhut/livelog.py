"""The live console: Docker log lines newer than a cursor.

Docker stamps every line with an RFC 3339 time whose fraction has its trailing zeros
trimmed (".1Z", ".123456789Z"), so stamps don't sort as text. The cursor is the newest
stamp seen, as whole nanoseconds since 1970, sent to the browser as a string (it is
bigger than a JavaScript number can hold exactly)."""
from __future__ import annotations

import calendar
import re
import time
from typing import Optional

STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?Z ?(.*)$")


def stamp_ns(stamp: str) -> Optional[int]:
    """'2026-11-08T02:10:06.1Z' -> nanoseconds since 1970; None if it isn't a Docker stamp."""
    m = STAMP.match(stamp)
    if not m:
        return None
    secs = calendar.timegm(time.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S"))
    return secs * 1_000_000_000 + int((m.group(2) or "").ljust(9, "0"))


def parse_cursor(cursor: Optional[str]) -> Optional[int]:
    if cursor is None or cursor == "":
        return None
    if not cursor.isdigit() or len(cursor) > 20:
        raise ValueError("cursor must be the number the last reply gave")
    return int(cursor)


def newer(text: str, after: Optional[int]) -> tuple[list[str], Optional[int]]:
    """The lines of a timestamped `docker logs` reply that are newer than `after`, without their
    stamps, and the new cursor. A line with no stamp (a long line Docker split) goes with the line
    before it, so it is kept or dropped along with that line."""
    out: list[str] = []
    cursor = after
    keep = after is None
    for raw in text.splitlines():
        m = STAMP.match(raw)
        if m:
            ns = stamp_ns(raw)
            keep = after is None or ns > after
            if keep:
                out.append(m.group(3))
                cursor = ns if cursor is None else max(cursor, ns)
        elif keep:
            out.append(raw)
    return out, cursor
