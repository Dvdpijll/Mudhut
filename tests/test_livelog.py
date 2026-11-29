"""The live console: only lines newer than the cursor, with Docker's trimmed-fraction stamps compared as numbers."""
import pytest

from mudhut import livelog
from test_api import create

LOG = ("2026-11-08T02:10:05.9Z [main/INFO]: Loading\n"
       "2026-11-08T02:10:06.1Z [Server thread/INFO]: Preparing level\n"
       "  a long line Docker split, no stamp of its own\n"
       "2026-11-08T02:10:06.123456789Z [Server thread/INFO]: Done (13.018s)!\n")


def test_trimmed_fractions_compare_as_numbers_not_text():
    # As text ".1Z" sorts after ".123456789Z"; as time it is earlier.
    assert livelog.stamp_ns("2026-11-08T02:10:06.1Z") < livelog.stamp_ns("2026-11-08T02:10:06.123456789Z")
    assert livelog.stamp_ns("2026-11-08T02:10:06Z") % 1_000_000_000 == 0
    assert livelog.stamp_ns("not a stamp") is None


def test_newer_keeps_only_lines_after_the_cursor_and_carries_unstamped_lines():
    lines, cur = livelog.newer(LOG, None)
    assert lines[0] == "[main/INFO]: Loading" and len(lines) == 4
    assert cur == livelog.stamp_ns("2026-11-08T02:10:06.123456789Z")

    after = livelog.stamp_ns("2026-11-08T02:10:05.9Z")
    lines, _ = livelog.newer(LOG, after)
    assert lines == ["[Server thread/INFO]: Preparing level", "  a long line Docker split, no stamp of its own",
                     "[Server thread/INFO]: Done (13.018s)!"]

    lines, same = livelog.newer(LOG, cur)          # nothing new: nothing repeated, cursor unchanged
    assert lines == [] and same == cur


def test_cursor_must_be_a_plain_number():
    assert livelog.parse_cursor(None) is None and livelog.parse_cursor("") is None
    assert livelog.parse_cursor("1794103806123456789") == 1794103806123456789
    for bad in ("-1", "1e9", "12; drop", "9" * 21):
        with pytest.raises(ValueError):
            livelog.parse_cursor(bad)


def test_live_endpoint_gives_tail_then_only_new_lines(admin):
    sid = create(admin, "live")
    admin.dk.live_text = {sid: LOG}
    first = admin.c.get(f"/api/servers/{sid}/logs/live").json()
    assert len(first["lines"]) == 4 and first["more"] is False
    assert isinstance(first["cursor"], str)          # too big for a JavaScript number

    again = admin.c.get(f"/api/servers/{sid}/logs/live", params={"cursor": first["cursor"]}).json()
    assert again["lines"] == [] and again["cursor"] == first["cursor"]
    call = [c for c in admin.dk.calls if c[0] == "logs_after"][-1]
    assert call[2] == int(first["cursor"]) and call[3] == 300

    assert admin.c.get(f"/api/servers/{sid}/logs/live", params={"cursor": "abc"}).status_code == 400
    assert admin.c.get(f"/api/servers/{sid}/logs/live", params={"tail": 99999}).status_code == 200
    assert [c for c in admin.dk.calls if c[0] == "logs_after"][-1][3] == 2000


def test_a_burst_bigger_than_tail_is_flagged(admin):
    sid = create(admin, "burst")
    admin.dk.live_text = {sid: "".join(f"2026-11-08T02:10:07.{i:03d}Z line {i}\n" for i in range(10))}
    r = admin.c.get(f"/api/servers/{sid}/logs/live", params={"cursor": "1", "tail": 10}).json()
    assert r["more"] is True and len(r["lines"]) == 10
