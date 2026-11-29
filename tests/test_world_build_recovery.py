"""Task A, the real start-up hazard (2026-11-18): a world build cut off by a Mudhut restart is put back on its normal
profile by stopping and recreating the game. That killed Foundry's Chunky pre-generation on 2026-10-28. It must wait
while players are on or Chunky is still working, say so on Health, and go ahead the moment neither is true."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from conftest import FakeMail, fake_lookup, fake_names
from mudhut import compose
from mudhut.main import create_app
from mudhut.models import ServerSettings
from test_api import create


class Console:
    """An RCON stand-in whose answers a test can change."""
    def __init__(self, players=0, chunky="No tasks currently running.", up=True):
        self.players, self.chunky, self.up, self.sent = players, chunky, up, []

    def __call__(self, host, port, password, cmd, timeout=5):
        from mudhut.rcon import RconError
        if not self.up:
            raise RconError("connection refused")
        self.sent.append(cmd)
        if cmd == "list":
            return f"There are {self.players} of a max of 10 players online: " + ", ".join(["Steve"] * self.players)
        if cmd == "chunky progress":
            return self.chunky
        return ""


def interrupted_build(admin, state="running"):
    """A server in its build profile with the recovery marker a cut-off build leaves behind."""
    sid = create(admin)
    db = admin.app.state.db
    s = ServerSettings.model_validate_json(db.one("SELECT settings FROM servers WHERE id=?", (sid,))["settings"])
    normal = compose.render(sid, s, rcon_password="x", network="test", domain="", eula=True)
    db.set_meta("world_build:" + sid, json.dumps(normal))
    admin.dk.state[sid] = state
    return sid, normal


def start_mudhut(admin, console):
    app = create_app(admin.cfg, docker=admin.dk, lookup=fake_lookup, rcon_cmd=console, send_mail=FakeMail(), name_lookup=fake_names)
    c = TestClient(app, headers={"X-Mudhut": "1"})
    assert c.post("/api/login", json={"username": "admin", "password": "correct horse 1"}).status_code == 200
    return app, c


def touched(admin, before):
    return [c[0] for c in admin.dk.calls[before:] if c[0] in ("apply", "stop", "start", "restart", "remove")]


def test_players_online_hold_the_recovery(admin):
    sid, _ = interrupted_build(admin)
    before = len(admin.dk.calls)
    app, c = start_mudhut(admin, Console(players=2))
    assert touched(admin, before) == []
    assert app.state.db.get_meta("world_build:" + sid)                      # still pending
    assert "2 players online" in json.loads(app.state.db.get_meta("world_build_hold:" + sid))["why"]


def test_a_chunky_task_still_running_holds_it(admin):
    sid, _ = interrupted_build(admin)
    before = len(admin.dk.calls)
    app, c = start_mudhut(admin, Console(players=0, chunky="Task running for minecraft:overworld. Processed: 12345 chunks (41.2%)"))
    assert touched(admin, before) == [] and "still generating" in json.loads(app.state.db.get_meta("world_build_hold:" + sid))["why"]


@pytest.mark.parametrize("console", [Console(up=False), Console(players=0, chunky="")])
def test_unknown_is_never_treated_as_empty_or_idle(admin, console):
    sid, _ = interrupted_build(admin)
    before = len(admin.dk.calls)
    app, c = start_mudhut(admin, console)
    assert touched(admin, before) == [] and app.state.db.get_meta("world_build_hold:" + sid)


def test_empty_server_with_chunky_idle_is_put_back(admin):
    sid, normal = interrupted_build(admin)
    before = len(admin.dk.calls)
    app, c = start_mudhut(admin, Console(players=0))
    assert touched(admin, before) == ["stop", "apply"]
    assert not app.state.db.get_meta("world_build:" + sid) and not app.state.db.get_meta("world_build_hold:" + sid)


def test_a_stopped_server_is_put_back_without_asking_anything(admin):
    sid, normal = interrupted_build(admin, state="exited")
    console = Console(up=False)                                              # no console, but nobody can be on a stopped server
    before = len(admin.dk.calls)
    app, c = start_mudhut(admin, console)
    assert touched(admin, before) == ["stop", "apply"] and not app.state.db.get_meta("world_build:" + sid)


def test_it_goes_ahead_on_a_later_pass_once_the_players_have_left(admin):
    sid, _ = interrupted_build(admin)
    console = Console(players=3)
    before = len(admin.dk.calls)
    app, c = start_mudhut(admin, console)
    assert touched(admin, before) == []
    console.players = 0                                                      # they leave; the monitor loop runs this every minute
    app.state.recover_world_builds()
    assert touched(admin, before) == ["stop", "apply"] and not app.state.db.get_meta("world_build_hold:" + sid)


def test_health_says_what_was_left_alone_and_why(admin):
    sid, _ = interrupted_build(admin)
    app, c = start_mudhut(admin, Console(players=1))
    s = ServerSettings.model_validate_json(app.state.db.one("SELECT settings FROM servers WHERE id=?", (sid,))["settings"])
    card = [r for r in app.state.monitor.server_health(sid, s)["recommendations"] if r.get("id") == "world-build-recovery"]
    assert card and "1 player online" in card[0]["why"] and "every minute" in card[0]["why"]
    history = [r["action"] for r in app.state.db.q("SELECT action FROM history WHERE server_id=?", (sid,))]
    assert history.count("world build recovery waiting") == 1                # said once, not every minute
    app.state.recover_world_builds()
    app.state.recover_world_builds()
    history = [r["action"] for r in app.state.db.q("SELECT action FROM history WHERE server_id=?", (sid,))]
    assert history.count("world build recovery waiting") == 1


def test_a_live_job_is_still_left_to_its_own_thread(admin):
    sid, _ = interrupted_build(admin, state="exited")
    import threading
    gate = threading.Event()
    app, c = start_mudhut(admin, Console())
    # (the first start already recovered it; put the marker back and start a real job on the server)
    interrupted = app.state.db.set_meta("world_build:" + sid, json.dumps({"services": {}}))
    app.state.jobs.start(sid, "world build", lambda p: gate.wait(5), actor="t")
    before = len(admin.dk.calls)
    try:
        app.state.recover_world_builds()
        assert touched(admin, before) == []
    finally:
        gate.set()
