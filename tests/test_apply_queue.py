import time

from conftest import FakeRcon, wait_job
from test_api import create

from mudhut import applyqueue


def applied_with_pending(env):
    sid = create(env)
    assert wait_job(env.c, env.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    s = env.c.get(f"/api/servers/{sid}").json()["settings"]
    env.c.put(f"/api/servers/{sid}", json={**s, "memory_gb": 4})
    assert env.c.get(f"/api/servers/{sid}").json()["pending"] == ["memory_gb"]
    return sid


def samples(env, sid, players, minutes, running=1):
    """One metrics row a minute for the last `minutes`, all with this player count."""
    now = time.time()
    for i in range(minutes, -1, -1):
        env.app.state.db.x("INSERT INTO metrics(server_id, at, running, players) VALUES(?,?,?,?)",
                           (sid, now - i * 60, running, players))


def applies_done(env):
    return [c for c in env.dk.calls if c[0] == "apply"]


def empty_rcon(monkeypatch, online=0):
    def call(self, host, port, password, cmd, timeout=5):
        if cmd == "list":
            return f"There are {online} of a max of 10 players online:"
        return orig(self, host, port, password, cmd, timeout)
    orig = FakeRcon.__call__
    monkeypatch.setattr(FakeRcon, "__call__", call)


def test_queue_needs_something_pending(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    assert admin.c.post(f"/api/servers/{sid}/apply/queue").status_code == 409


def test_queue_shows_on_the_server_and_can_be_cancelled(admin):
    sid = applied_with_pending(admin)
    r = admin.c.post(f"/api/servers/{sid}/apply/queue")
    assert r.status_code == 200
    assert admin.c.get(f"/api/servers/{sid}").json()["apply_queue"]["quiet_minutes"] == 15
    assert admin.c.delete(f"/api/servers/{sid}/apply/queue").status_code == 200
    assert admin.c.get(f"/api/servers/{sid}").json()["apply_queue"] is None
    assert admin.c.get(f"/api/servers/{sid}").json()["pending"] == ["memory_gb"]   # still saved


def test_waits_while_someone_is_on(admin):
    sid = applied_with_pending(admin)
    samples(admin, sid, 1, 30)
    admin.c.post(f"/api/servers/{sid}/apply/queue")
    before = len(applies_done(admin))
    admin.app.state.scheduler_tick()
    assert len(applies_done(admin)) == before
    assert applyqueue.get(admin.app.state.db, sid)


def test_a_recent_leaver_restarts_the_wait(admin, monkeypatch):
    sid = applied_with_pending(admin)
    now = time.time()
    db = admin.app.state.db
    for i in range(30, -1, -1):          # someone was on until 5 minutes ago
        db.x("INSERT INTO metrics(server_id, at, running, players) VALUES(?,?,?,?)", (sid, now - i * 60, 1, 1 if i > 5 else 0))
    empty_rcon(monkeypatch)
    admin.c.post(f"/api/servers/{sid}/apply/queue")
    before = len(applies_done(admin))
    admin.app.state.scheduler_tick()
    assert len(applies_done(admin)) == before


def test_applies_after_the_quiet_time(admin, monkeypatch):
    sid = applied_with_pending(admin)
    samples(admin, sid, 0, 16)
    empty_rcon(monkeypatch)
    admin.c.post(f"/api/servers/{sid}/apply/queue")
    before = len(applies_done(admin))
    admin.app.state.scheduler_tick()
    for _ in range(100):
        if len(applies_done(admin)) > before:
            break
        time.sleep(0.05)
    assert len(applies_done(admin)) == before + 1
    assert admin.c.get(f"/api/servers/{sid}").json()["pending"] == []
    assert applyqueue.get(admin.app.state.db, sid) is None
    assert any(h["action"] == "apply queued" for h in admin.c.get(f"/api/servers/{sid}/history").json())


def test_rcon_saying_someone_is_on_beats_the_samples(admin):
    sid = applied_with_pending(admin)
    samples(admin, sid, 0, 20)           # the default fake RCON reports one player
    admin.c.post(f"/api/servers/{sid}/apply/queue")
    before = len(applies_done(admin))
    admin.app.state.scheduler_tick()
    assert len(applies_done(admin)) == before


def test_unknown_player_count_is_not_empty(admin):
    sid = applied_with_pending(admin)
    now = time.time()
    for i in range(20, -1, -1):
        admin.app.state.db.x("INSERT INTO metrics(server_id, at, running, players) VALUES(?,?,?,NULL)", (sid, now - i * 60, 1))
    assert applyqueue.quiet_seconds(admin.app.state.db, sid) == 0


def test_stale_samples_cannot_vouch(admin):
    sid = applied_with_pending(admin)
    admin.app.state.db.x("INSERT INTO metrics(server_id, at, running, players) VALUES(?,?,?,?)", (sid, time.time() - 3600, 0, 0))
    assert applyqueue.quiet_seconds(admin.app.state.db, sid) is None


def test_a_sleeping_server_applies_without_asking_rcon(admin):
    sid = applied_with_pending(admin)
    admin.dk.state[sid] = "exited"
    samples(admin, sid, 0, 16, running=0)
    admin.c.post(f"/api/servers/{sid}/apply/queue")
    before = len(applies_done(admin))
    admin.app.state.scheduler_tick()
    for _ in range(100):
        if len(applies_done(admin)) > before:
            break
        time.sleep(0.05)
    assert len(applies_done(admin)) == before + 1


def test_pressing_apply_spends_the_queue(admin):
    sid = applied_with_pending(admin)
    admin.c.post(f"/api/servers/{sid}/apply/queue")
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    assert applyqueue.get(admin.app.state.db, sid) is None


def test_reverting_the_changes_drops_the_queue(admin):
    sid = applied_with_pending(admin)
    admin.c.post(f"/api/servers/{sid}/apply/queue")
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    admin.c.put(f"/api/servers/{sid}", json={**s, "memory_gb": 2})
    admin.app.state.scheduler_tick()
    assert applyqueue.get(admin.app.state.db, sid) is None


def test_quiet_time_is_a_setting_and_needs_no_apply(admin):
    sid = applied_with_pending(admin)
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert s["apply_quiet_minutes"] == 15
    admin.c.put(f"/api/servers/{sid}", json={**s, "apply_quiet_minutes": 30})
    assert admin.c.get(f"/api/servers/{sid}").json()["pending"] == ["memory_gb"]
    admin.c.post(f"/api/servers/{sid}/apply/queue")
    assert admin.c.get(f"/api/servers/{sid}").json()["apply_queue"]["quiet_minutes"] == 30
