"""Task A (2026-11-18): Mudhut must never recreate a running server on its own, and must say when one
differs from its settings. Covers drift.py, the start-up path and the Health card."""
import json
import time

import pytest

from mudhut import drift
from mudhut.main import create_app
from conftest import FakeRcon, FakeMail, fake_lookup, fake_names, wait_job
from test_api import create


def inspect_like(service, **over):
    """What `docker inspect` returns for a container made from `service` (the generated compose service)."""
    env = [f"{k}={str(v).replace('$$', '$')}" for k, v in service["environment"].items()]
    attrs = {"Image": "sha256:abc",
             "Config": {"Env": env, "Labels": dict(service["labels"]), "StopTimeout": service.get("stop_grace_seconds", 90),
                        "Tty": service["tty"], "OpenStdin": service["stdin_open"]},
             "HostConfig": {"Memory": int(service["mem_limit"].removesuffix("m")) * 1024 ** 2,
                            "RestartPolicy": {"Name": service["restart"]}, "PortBindings": {}},
             "Mounts": [{"Destination": m["target"], "Source": m["source"].replace("$$", "$"), "RW": True} for m in service["volumes"]],
             "NetworkSettings": {"Networks": {n: {} for n in service["networks"]}}}
    for k, v in over.items():
        node = attrs
        *path, last = k.split(".")
        for part in path:
            node = node[part]
        node[last] = v
    return attrs


def deployed(admin, state="running"):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    admin.dk.state[sid] = state
    db = admin.app.state.db
    row = dict(db.one("SELECT * FROM servers WHERE id=?", (sid,)))
    from mudhut.compose import STOP_GRACE
    service = json.loads(json.dumps(yaml_service(admin, sid)))
    service["stop_grace_seconds"] = STOP_GRACE
    return sid, row, service


def yaml_service(admin, sid):
    import yaml
    return yaml.safe_load((admin.cfg.stacks_dir / f"{sid}.yml").read_text(encoding="utf-8"))["services"]["server"]


# ---- the rules ----------------------------------------------------------------------------------

@pytest.mark.parametrize("kw,expect", [
    (dict(state="running", players=3), "3 players online"),
    (dict(state="running", players=1), "1 player online"),
    (dict(state="running", players=None), "nobody can say"),
    (dict(state="running", players=0), "restart it"),
    (dict(state="running", players=0, job_active=True), "job is running"),
    (dict(state="running", players=0, pregen=True), "pre-generation"),
    (dict(state="running", players=0, world_build=True), "pre-generation"),
    (dict(state="exited", players=None), None),
    (dict(state="missing", players=None), None),
])
def test_held_reason(kw, expect):
    base = dict(state="exited", players=0, job_active=False, world_build=False, pregen=False)
    why = drift.held_reason(**{**base, **kw})
    assert (why is None) if expect is None else expect in why


def test_job_or_pregen_hold_even_a_stopped_server():
    assert drift.held_reason(state="exited", players=None, job_active=True, world_build=False, pregen=False)
    assert drift.held_reason(state="exited", players=None, job_active=False, world_build=False, pregen=True)


# ---- comparing -----------------------------------------------------------------------------------

def test_a_matching_container_is_not_drift(admin):
    sid, row, service = deployed(admin)
    assert drift.compare(service, inspect_like(service)) == []


def test_foundrys_case_memory_and_heap_differ(admin):
    sid, row, service = deployed(admin)
    attrs = inspect_like(service, **{"HostConfig.Memory": 8 * 1024 ** 3})
    attrs["Config"]["Env"] = [e if not e.startswith("MAX_MEMORY=") else "MAX_MEMORY=4G" for e in attrs["Config"]["Env"]]
    found = drift.compare(service, attrs)
    assert "memory limit" in found and "environment.MAX_MEMORY" in found


def test_a_missing_container_or_unreadable_properties_is_not_reported_as_drift(admin):
    sid, row, service = deployed(admin)
    assert drift.compare(service, None) == []
    assert "server.properties unavailable" not in drift.compare(service, inspect_like(service))


# ---- the app --------------------------------------------------------------------------------------

def test_drift_is_reported_held_while_players_are_on_and_nothing_is_touched(admin):
    sid, row, service = deployed(admin)
    admin.dk.attrs[sid] = inspect_like(service, **{"HostConfig.Memory": 8 * 1024 ** 3})
    admin.app.state.db.x("INSERT INTO metrics(server_id,at,running,players) VALUES(?,?,?,?)", (sid, time.time() - 20, 1, 4))
    calls = len(admin.dk.calls)
    hits = admin.app.state.drift_check()
    assert [h["server_id"] for h in hits] == [sid] and "memory limit" in hits[0]["fields"]
    assert "4 players online" in hits[0]["held"]
    assert [c[0] for c in admin.dk.calls[calls:]] == []        # looked, never touched
    card = [r for r in admin.app.state.monitor.server_health(sid, _settings(admin, sid))["recommendations"] if r.get("id") == "drift"]
    assert card and "held back right now" in card[0]["why"]


def _settings(admin, sid):
    from mudhut.models import ServerSettings
    return ServerSettings.model_validate_json(admin.app.state.db.one("SELECT settings FROM servers WHERE id=?", (sid,))["settings"])


def test_a_stopped_server_that_differs_is_reported_as_harmless_and_clears_when_fixed(admin):
    sid, row, service = deployed(admin, state="exited")
    admin.dk.attrs[sid] = inspect_like(service, **{"HostConfig.Memory": 1})
    hit = admin.app.state.drift_check()[0]
    assert hit["held"] is None
    card = [r for r in admin.app.state.monitor.server_health(sid, _settings(admin, sid))["recommendations"] if r.get("id") == "drift"]
    assert card and "without disconnecting anyone" in card[0]["why"]
    admin.dk.attrs[sid] = inspect_like(service)                # now it matches
    assert admin.app.state.drift_check() == []
    assert not [r for r in admin.app.state.monitor.server_health(sid, _settings(admin, sid))["recommendations"] if r.get("id") == "drift"]


def test_a_running_job_holds_it(admin):
    sid, row, service = deployed(admin, state="exited")
    admin.dk.attrs[sid] = inspect_like(service, **{"HostConfig.Memory": 1})
    import threading
    gate = threading.Event()
    admin.app.state.jobs.start(sid, "backup", lambda progress: gate.wait(5), actor="test")
    try:
        hit = admin.app.state.drift_check()[0]
        assert "job" in hit["held"]
    finally:
        gate.set()


def test_restarting_mudhut_with_drifted_servers_recreates_nothing(admin):
    """The 2026-10-28 worry, as a test: saved settings differ from what runs, Mudhut starts again (scheduler ON
    so every start-up thread runs) and no server is applied, started, stopped or restarted."""
    sid, row, service = deployed(admin)
    admin.dk.attrs[sid] = inspect_like(service, **{"HostConfig.Memory": 8 * 1024 ** 3})
    db = admin.app.state.db
    saved = json.loads(db.one("SELECT settings FROM servers WHERE id=?", (sid,))["settings"])
    saved["memory_gb"] = 11.0
    db.x("UPDATE servers SET settings=? WHERE id=?", (json.dumps(saved), sid))
    before = len(admin.dk.calls)
    from dataclasses import replace
    cfg = replace(admin.cfg, scheduler=True)
    app2 = create_app(cfg, docker=admin.dk, lookup=fake_lookup, rcon_cmd=FakeRcon(), send_mail=FakeMail(), name_lookup=fake_names)
    deadline = time.time() + 5
    while time.time() < deadline and not app2.state.db.get_meta("drift:" + sid):
        time.sleep(0.1)
    assert app2.state.db.get_meta("drift:" + sid), "the start-up check should have recorded the difference"
    assert [c for c in admin.dk.calls[before:] if c[0] in ("apply", "start", "stop", "restart", "remove")] == []
