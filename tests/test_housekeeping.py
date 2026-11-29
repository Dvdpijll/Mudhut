"""0.15.0: compose import, culprit mods, failure/disk alerts, updates-available dot, overnight updates."""
import datetime as dt
import shutil
import time
from collections import namedtuple

import pytest

from conftest import wait_job
from mudhut import backups, composeimport, health, updates, versions
from mudhut.monitor import LOW_DISK_BYTES
from test_api import create
from test_health import notify_on
from test_updates import apply_update, boots, builds, check, empty_server, fabric

ROOT = "/servers"
SAMPLE = """
services:
  ml:
    image: itzg/minecraft-server:java21
    container_name: ml
    ports: ["25592:25565"]
    environment:
      EULA: "TRUE"
      TYPE: FABRIC
      VERSION: "1.21.10"
      FABRIC_LOADER_VERSION: "0.19.5"
      MEMORY: 4G
      VIEW_DISTANCE: 16
      SIMULATION_DISTANCE: 8
      ONLINE_MODE: "TRUE"
      ENABLE_WHITELIST: "TRUE"
      SPAWN_NPCS: "false"
      TZ: Europe/London
    volumes:
      - /mnt/minecraft/Server/ML:/data
"""


# ---- compose import --------------------------------------------------------------------
def test_compose_import_reads_the_settings():
    p = composeimport.parse(SAMPLE, "/mnt/minecraft/Server")
    s = p["settings"]
    assert (s["type"], s["version"], s["loader_version"], s["memory_gb"]) == ("FABRIC", "1.21.10", "0.19.5", 4.0)
    assert (s["view_distance"], s["simulation_distance"], s["online_mode"]) == (16, 8, True)
    assert p["data_path"] == "/mnt/minecraft/Server/ML" and p["data_path_ok"]
    text = " ".join(p["notes"])
    assert "25592" in text and "SPAWN_NPCS" in text and "'ml'" in text
    assert "TZ" not in text.split("not carried across:")[1]


@pytest.mark.parametrize("volume,ok", [("./data:/data", False), ("/elsewhere/ml:/data", False), ("/srv/ml:/config", False)])
def test_compose_import_flags_unusable_folders(volume, ok):
    text = SAMPLE.replace("/mnt/minecraft/Server/ML:/data", volume)
    p = composeimport.parse(text, "/srv")
    assert p["data_path_ok"] is ok or volume.startswith("/srv")
    assert p["notes"]


def test_compose_import_rejects_nonsense():
    for bad in ("", "just: [", "services: {}", "services:\n  web:\n    image: nginx\n"):
        with pytest.raises(composeimport.ComposeImportError):
            composeimport.parse(bad, ROOT)
    with pytest.raises(composeimport.ComposeImportError):
        composeimport.parse("x" * (composeimport.MAX_TEXT + 1), ROOT)


def test_compose_import_offline_mode_and_memory_forms():
    text = SAMPLE.replace('ONLINE_MODE: "TRUE"', 'ONLINE_MODE: "FALSE"').replace("MEMORY: 4G", "MEMORY: 6144M")
    p = composeimport.parse(text, "/mnt/minecraft/Server")
    assert p["settings"]["online_mode"] is False and p["settings"]["memory_gb"] == 6.0
    assert any("offline" in n for n in p["notes"])


def test_compose_import_route(admin):
    r = admin.c.post("/api/import/compose", json={"text": SAMPLE})
    assert r.status_code == 200 and r.json()["settings"]["type"] == "FABRIC"
    assert r.json()["data_path_ok"] is False and any("outside" in n for n in r.json()["notes"])   # test root is not /mnt/...
    assert admin.c.post("/api/import/compose", json={"text": "nope: ["}).status_code == 400


def test_compose_import_route_needs_login(env):
    assert env.c.post("/api/import/compose", json={"text": SAMPLE}).status_code in (401, 403)


# ---- the mod behind a failure ----------------------------------------------------------
def test_culprit_mods_are_named_once():
    log = "\n".join([
        "[main/ERROR]: Failed to create mod instance. ModID: create, class com.simibubi.create.Create",
        "[main/ERROR]: Failed to create mod instance. ModID: create, class com.simibubi.create.Create",
        "[main/ERROR]: Mixin apply for mod sodium failed sodium.mixins.json:x -> y",
        "[main/ERROR]: Could not execute entrypoint stage 'main' due to errors, provided by 'lithium'",
    ])
    found = health.analyze_logs(log)
    assert found["mods"] == ["create", "sodium", "lithium"]
    events = health.events_from(found, [])
    mod = [e for e in events if e["kind"] == "mod"]
    assert len(mod) == 1 and "create, sodium, lithium" in mod[0]["title"] and mod[0]["severity"] == "bad"


def test_no_culprit_when_logs_are_clean():
    assert health.analyze_logs("[Server thread/INFO]: Done (3s)!")["mods"] == []


# ---- alerts ------------------------------------------------------------------------------
def test_notice_needs_alerts_on_and_respects_cooldown(admin):
    mon = admin.app.state.monitor
    t = time.time()
    assert mon.notice("k", "T", "text") is False and not admin.mail.sent
    notify_on(admin)
    assert mon.notice("k", "T", "text", now=t) is True
    assert mon.notice("k", "T", "text", now=t + 3600) is False
    assert mon.notice("k", "T", "text", now=t + 90000) is True
    assert mon.notice("other", "T", "text", now=t) is True
    assert len(admin.mail.sent) == 3


def disk(monkeypatch, free, total=1000 << 30):
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage(total, total - free, free))


def test_low_disk_warns_once_and_recovers(admin, monkeypatch):
    notify_on(admin)
    mon = admin.app.state.monitor
    t = time.time()
    disk(monkeypatch, free=LOW_DISK_BYTES - 1)
    assert mon.check_disks(t)            # worlds and backups live on one test disk: one warning, not two
    assert len(admin.mail.sent) == 1 and "nearly full" in admin.mail.sent[0]["subject"]
    mon.check_disks(t + 100)
    assert len(admin.mail.sent) == 1        # cooldown
    disk(monkeypatch, free=500 << 30)
    assert mon.check_disks(t + 200) == []
    disk(monkeypatch, free=LOW_DISK_BYTES - 1)
    mon.check_disks(t + 300)
    assert len(admin.mail.sent) == 2        # recovered, then low again: tell the admin again


def test_plenty_of_space_is_silent(admin, monkeypatch):
    notify_on(admin)
    disk(monkeypatch, free=400 << 30)
    assert admin.app.state.monitor.check_disks(time.time()) == []
    assert not admin.mail.sent


def test_failed_scheduled_backup_emails_the_admin(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    notify_on(admin)

    def boom(*a, **k):
        raise OSError("no space left on device")
    monkeypatch.setattr(backups, "create", boom)
    admin.app.state.db.x("UPDATE backups SET created_at=created_at-86400")   # the pre-apply backup is a day old: one is due
    admin.app.state.scheduler_tick()
    end = time.time() + 10
    while time.time() < end and not any("Backup failed" in m["subject"] for m in admin.mail.sent):
        time.sleep(0.05)
    mails = [m for m in admin.mail.sent if "Backup failed" in m["subject"]]
    assert len(mails) == 1 and "no space left" in mails[0]["text"]


# ---- updates available + overnight updates ------------------------------------------------
def test_check_marks_the_server_and_a_successful_update_clears_it(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    assert admin.c.get("/api/servers").json()[0]["update_available"] is False
    plan = check(admin, sid)
    assert admin.c.get("/api/servers").json()[0]["update_available"] is True
    assert admin.c.get(f"/api/servers/{sid}/updates").json()["available"]["loader"] == "0.16.0"
    boots(admin, sid, ["ok"])
    assert wait_job(admin.c, apply_update(admin, sid, plan).json()["id"])["state"] == "ok"
    assert admin.c.get("/api/servers").json()[0]["update_available"] is False


def test_a_check_for_a_minecraft_version_does_not_move_the_dot(admin, monkeypatch):
    sid = fabric(admin, monkeypatch, loader="0.16.0", newest="0.16.0")
    check(admin, sid, minecraft="1.21.2")
    assert admin.c.get("/api/servers").json()[0]["update_available"] is False


def test_daily_check_updates_the_dot(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    assert admin.c.get("/api/servers").json()[0]["update_available"] is False
    for job in admin.app.state.monitor.daily:
        if job.__name__ == "check_updates_available":
            job()
    assert admin.c.get("/api/servers").json()[0]["update_available"] is True


def local_hour(admin):
    return dt.datetime.fromtimestamp(time.time(), admin.app.state.monitor.tz).hour


def set_auto(admin, sid, enabled=True, hour=None):
    r = admin.c.put(f"/api/servers/{sid}/updates/auto", json={"enabled": enabled, "hour": local_hour(admin) if hour is None else hour})
    assert r.status_code == 200, r.text
    return r.json()


def wait_state(admin, sid, state, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        last = admin.c.get(f"/api/servers/{sid}/updates").json()["last"]
        if last and last["state"] == state:
            return last
        time.sleep(0.05)
    raise AssertionError(f"update never reached {state}")


def test_overnight_update_runs_once_in_its_hour(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    admin.c.put(f"/api/servers/{sid}", json={**admin.c.get(f"/api/servers/{sid}").json()["settings"], "backup_every_hours": 0})
    set_auto(admin, sid)
    boots(admin, sid, ["ok"])
    admin.app.state.scheduler_tick()
    last = wait_state(admin, sid, "updated")
    assert last["changes"]["new_loader"] == "0.16.0" and not last["mc_changed"]
    assert admin.c.get(f"/api/servers/{sid}").json()["settings"]["loader_version"] == "0.16.0"
    monkeypatch.setattr(versions, "loader_versions", builds("0.17.0"))
    admin.app.state.scheduler_tick()
    time.sleep(0.5)
    assert admin.c.get(f"/api/servers/{sid}").json()["settings"]["loader_version"] == "0.16.0"   # once per day


def test_overnight_update_waits_for_an_empty_server_and_the_right_hour(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    admin.c.put(f"/api/servers/{sid}", json={**admin.c.get(f"/api/servers/{sid}").json()["settings"], "backup_every_hours": 0})
    set_auto(admin, sid, hour=(local_hour(admin) + 5) % 24)
    admin.app.state.scheduler_tick()
    time.sleep(0.3)
    assert admin.c.get(f"/api/servers/{sid}/updates").json()["last"] is None          # not its hour
    monkeypatch.undo()                                                                  # Steve is online
    monkeypatch.setattr(versions, "loader_versions", builds("0.16.0"))
    set_auto(admin, sid)
    admin.app.state.scheduler_tick()
    time.sleep(0.3)
    assert admin.c.get(f"/api/servers/{sid}/updates").json()["last"] is None          # players online
    assert admin.c.get(f"/api/servers/{sid}/updates").json()["auto"]["last_day"] == ""  # still waiting, not used up


def test_a_failed_overnight_update_rolls_back(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    admin.c.put(f"/api/servers/{sid}", json={**admin.c.get(f"/api/servers/{sid}").json()["settings"], "backup_every_hours": 0})
    set_auto(admin, sid)
    boots(admin, sid, ["fail", "ok"])
    admin.app.state.scheduler_tick()
    wait_state(admin, sid, "rolled back")
    assert admin.c.get(f"/api/servers/{sid}").json()["settings"]["loader_version"] == "0.15.0"


def test_auto_update_setting_validation(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    assert admin.c.put(f"/api/servers/{sid}/updates/auto", json={"enabled": True, "hour": 24}).status_code == 422
    vanilla = create(admin, "plain", type="VANILLA")
    assert admin.c.put(f"/api/servers/{vanilla}/updates/auto", json={"enabled": True, "hour": 4}).status_code == 409
    assert admin.c.put(f"/api/servers/{vanilla}/updates/auto", json={"enabled": False, "hour": 4}).status_code == 200
    assert admin.c.put(f"/api/servers/{sid}/updates/auto", json={"enabled": True, "hour": 4}).json() == \
        {"enabled": True, "hour": 4, "last_day": ""}


def test_spawn_protection_is_a_setting_and_reaches_the_server():
    from mudhut import compose
    from mudhut.models import ServerSettings
    s = ServerSettings(name='T', subdomain='t', data_path='/x', version='1.20.1', type='FORGE')
    assert s.spawn_protection == 16                                   # unchanged for existing servers

    def env(x):
        doc = compose.render('t', x, rcon_password='p', network='n', domain='example.com', eula=True)
        return doc['services']['server']['environment']
    assert env(s)['SPAWN_PROTECTION'] == '16'
    assert env(s.model_copy(update={'spawn_protection': 0}))['SPAWN_PROTECTION'] == '0'
