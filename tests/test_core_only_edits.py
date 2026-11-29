"""Tests for the four edits that were found only on core (2026-11-13/14) and merged into the rc line."""
import json
import threading
import time

from mudhut import player_stats as ps
from mudhut.models import ServerSettings


# ---- background stats reader ---------------------------------------------------------------------

class SlowReader(ps.Reader):
    """read() is replaced by a counter; the gate lets a test hold a re-read open."""
    def __init__(self, **kw):
        super().__init__(**kw)
        self.gate = threading.Event()
        self.gate.set()
        self.n = 0

    def read(self, root):
        self.gate.wait(5)
        self.n += 1
        return {"players": {}, "notes": [], "_bytes": 10, "n": self.n}


def test_first_read_waits_then_expired_entry_is_served_while_one_worker_rereads():
    r = SlowReader(background=True)
    assert r.get("/w", now=0)["n"] == 1                      # nothing cached yet: this one waits
    r.gate.clear()
    stale = r.get("/w", now=ps.TTL + 1)                      # expired: served at once, not blocked
    assert stale["n"] == 1
    again = r.get("/w", now=ps.TTL + 2)                      # still re-reading: still the old copy, still no wait
    assert again["n"] == 1
    r.gate.set()
    r.settle()
    assert r.n == 2 and r.get("/w", now=time.time())["n"] == 2   # exactly one re-read, and the new copy is used


def test_invalidate_serves_old_copy_and_reads_again_in_the_background():
    r = SlowReader(background=True)
    r.get("/w", now=time.time())
    r.gate.clear()
    r.invalidate("/w")
    assert r.get("/w")["n"] == 1                             # no waiting for the disk
    r.gate.set()
    r.settle()
    assert r.get("/w")["n"] == 2


def test_default_reader_still_waits_after_invalidate():
    r = SlowReader()                                         # tests and tools: the old behaviour
    r.get("/w", now=time.time())
    r.invalidate("/w")
    assert r.get("/w")["n"] == 2 and r.worker is None


def test_failed_background_read_keeps_serving_the_old_copy():
    r = SlowReader(background=True)
    r.get("/w", now=0)
    def boom(root): raise OSError("disk gone")
    r.read = boom
    assert r.get("/w", now=ps.TTL + 1)["n"] == 1
    r.settle()
    assert r.get("/w", now=ps.TTL + 2)["n"] == 1             # old copy; the worker did not die with the error


def test_one_world_rereading_does_not_block_another():
    r = SlowReader(background=True)
    r.get("/a", now=0)
    r.gate.clear()
    t = threading.Thread(target=lambda: r.get("/b", now=0), daemon=True)   # first read of b blocks on the gate
    t.start()
    r.gate.set()
    t.join(5)
    assert not t.is_alive() and r.get("/a", now=1)["n"] == 1


# ---- cache headers for versioned static files ----------------------------------------------------

def test_versioned_static_urls_are_cached_for_a_year_plain_ones_are_not(admin):
    page = admin.c.get("/").text
    import re
    ref = re.search(r'/static/[A-Za-z0-9._-]+\.js\?v=[0-9a-f]+', page)
    assert ref, "pages must still link their scripts with ?v=<hash>"
    versioned = admin.c.get(ref.group(0))
    assert versioned.status_code == 200
    assert "immutable" in versioned.headers["cache-control"] and "31536000" in versioned.headers["cache-control"]
    plain = admin.c.get("/static/changelog.js")
    assert plain.status_code == 200 and "immutable" not in plain.headers.get("cache-control", "")
    assert admin.c.get("/static/nope.js?v=abc").status_code == 404     # errors are never cached for a year


# ---- asleep servers: lag and "no backup" warnings ------------------------------------------------

def _server(admin, name="Workshop"):
    now = time.time()
    s = ServerSettings(name=name, subdomain=name.lower(), data_path=(admin.root / name.lower()).as_posix(), backup_every_hours=1)
    db = admin.app.state.db
    db.x("INSERT INTO servers VALUES(?,?,?,?,?)", (name.lower(), s.model_dump_json(), s.model_dump_json(), "local-only", now - 100000))
    return name.lower(), s, db


def _lag_event(db, sid, at):
    db.x("INSERT INTO health_events(server_id,at,kind,severity,title,detail) VALUES(?,?,?,?,?,?)",
         (sid, at, "lag", "warn", "Can't keep up", json.dumps({"count": 5, "ticks": 200, "max_ms": 9000, "large_count": 3})))


def _metric(db, sid, at, running):
    db.x("INSERT INTO metrics(server_id,at,running) VALUES(?,?,?)", (sid, at, running))


def _stalls(health):
    return [r for r in health["recommendations"] if "stalls" in r.get("title", "")]


def test_lag_from_a_finished_session_stops_flagging_once_the_server_is_asleep(admin):
    sid, s, db = _server(admin)
    mon = admin.app.state.monitor
    now = time.time()
    for i in range(3):
        _lag_event(db, sid, now - 3600 + i)
    _metric(db, sid, now - 30, 1)
    assert _stalls(mon.server_health(sid, s, now))             # while it runs, players feel it: flagged
    _metric(db, sid, now - 5, 0)                               # newest sample: not running
    assert not _stalls(mon.server_health(sid, s, now))         # asleep: nobody can feel it now


def test_lag_with_no_samples_at_all_does_not_raise(admin):
    sid, s, db = _server(admin)
    _lag_event(db, sid, time.time() - 3600)
    assert admin.app.state.monitor.server_health(sid, s, time.time()) is not None


def _attention_kinds(admin):
    return [a["kind"] for a in admin.c.get("/api/home").json()["attention"]]


def test_no_backup_warning_is_skipped_for_a_server_asleep_since_its_last_good_backup(admin):
    sid, s, db = _server(admin)
    now = time.time()
    db.x("INSERT INTO backups(server_id,file,size,kind,state,created_at) VALUES(?,?,?,?,?,?)",
         (sid, "/x.tar.gz", 1, "scheduled", "ok", now - 5 * 3600))
    admin.dk.state[sid] = "exited"
    admin.dk.finished[sid] = time.strftime("%Y-%m-%dT%H:%M:%S.000000000Z", time.gmtime(now - 6 * 3600))
    assert "backup" not in _attention_kinds(admin)            # nothing changed since: nothing to back up
    admin.dk.finished[sid] = time.strftime("%Y-%m-%dT%H:%M:%S.000000000Z", time.gmtime(now - 3600))
    assert "backup" in _attention_kinds(admin)                # it ran after the last backup: that IS overdue
    admin.dk.state[sid] = "running"
    admin.dk.finished[sid] = "0001-01-01T00:00:00Z"
    assert "backup" in _attention_kinds(admin)                # running and overdue: warn


# ---- player page: "Loading worlds" placeholder ---------------------------------------------------

def test_player_page_has_a_loading_placeholder_that_every_first_answer_removes():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "mudhut" / "static"
    html, js = (root / "play.html").read_text(encoding="utf-8"), (root / "play.js").read_text(encoding="utf-8")
    assert 'id="play-loading"' in html and ".play-loading" in (root / "play.css").read_text(encoding="utf-8")
    assert js.count('$("#play-loading")?.remove()') >= 2      # sign-in gate and the state answer (finally)
