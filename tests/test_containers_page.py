"""All containers page: power buttons for containers Mudhut doesn't manage, and the extra health fields."""
from unittest.mock import MagicMock

from mudhut.config import Config
from mudhut.docker_ctl import DockerCtl, _health
from test_api import create, wait_job


def _old(admin, name="minecraft-ml-1", state="running", data_path="/mnt/minecraft/Server/ML", role="server"):
    admin.dk.others.append({"name": name, "role": role, "state": state, "data_path": data_path})


def test_stop_and_start_an_unmanaged_container(admin):
    _old(admin)
    r = admin.c.post("/api/containers/minecraft-ml-1/power/stop")
    assert r.status_code == 200 and r.json()["state"] == "exited"
    assert ("power_named", "minecraft-ml-1", "stop") in admin.dk.calls
    assert admin.c.post("/api/containers/minecraft-ml-1/power/start").json()["state"] == "running"
    hist = admin.c.get("/api/home").json()["activity"]
    assert any(a["server"] == "minecraft-ml-1" and a["action"].startswith("started") for a in hist)


def test_only_minecraft_containers_and_known_actions(admin):
    assert admin.c.post("/api/containers/postgres/power/stop").status_code == 404
    _old(admin)
    assert admin.c.post("/api/containers/minecraft-ml-1/power/delete").status_code == 404


def test_mudhut_servers_keep_their_own_buttons(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    r = admin.c.post(f"/api/containers/mudhut-{sid}/power/stop")
    assert r.status_code == 409 and "own page" in r.json()["detail"]
    assert not any(c[0] == "power_named" for c in admin.dk.calls)


def test_mudhut_cannot_stop_itself(admin):
    _old(admin, name="mudhut", role="mudhut", data_path=None)
    assert admin.c.post("/api/containers/mudhut/power/stop").status_code == 409


def test_refuses_to_start_a_second_server_on_one_world(admin):
    _old(admin, name="minecraft-ml-1", state="running", data_path="/srv/ML")
    _old(admin, name="minecraft-ml-copy", state="exited", data_path="/srv/ML")
    r = admin.c.post("/api/containers/minecraft-ml-copy/power/start")
    assert r.status_code == 409 and "minecraft-ml-1" in r.json()["detail"]
    # stopping is always allowed
    assert admin.c.post("/api/containers/minecraft-ml-1/power/stop").status_code == 200
    assert admin.c.post("/api/containers/minecraft-ml-copy/power/start").status_code == 200


def test_refuses_when_a_mudhut_server_runs_on_that_world(admin):
    sid = create(admin)
    wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    world = admin.c.get(f"/api/servers/{sid}").json()["settings"]["data_path"]
    _old(admin, name="minecraft-old", state="exited", data_path=world)
    r = admin.c.post("/api/containers/minecraft-old/power/start")
    assert r.status_code == 409 and "stop it first" in r.json()["detail"]


def test_health_fields_from_inspect():
    h = _health({"State": {"Status": "restarting", "Restarting": True, "ExitCode": 1, "OOMKilled": True,
                           "Health": {"Status": "unhealthy"}},
                 "RestartCount": 7, "HostConfig": {"Memory": 4 * 1048576 * 1024, "NanoCpus": 2_000_000_000}})
    assert h == {"health": None, "restart_count": 7, "restarting": True, "exit_code": 1, "oom_killed": True,
                 "error": "", "mem_limit_mb": 4096, "cpu_limit": 2.0}
    assert _health({})["mem_limit_mb"] is None and _health({})["health"] is None
    assert _health({"State": {"Status": "running", "Health": {"Status": "unhealthy"}}})["health"] == "unhealthy"


def test_asleep_server_is_not_called_unhealthy():
    # mc-router stops a sleeping server; Docker keeps the last check ("unhealthy", taken during shutdown)
    st = {"State": {"Status": "exited", "ExitCode": 0, "Health": {"Status": "unhealthy", "FailingStreak": 0}}}
    assert _health(st)["health"] is None


def test_usage_of_reports_cores_like_docker_stats(tmp_path):
    ctl = DockerCtl(Config(data_dir=tmp_path, stacks_dir=tmp_path, servers_root=str(tmp_path), backups_dir=tmp_path,
                           network="x", docker_enabled=True, secure_cookies=False))
    c = MagicMock(status="running")
    c.stats.return_value = {"memory_stats": {"usage": 3 * 1048576 * 1024, "limit": 8 * 1048576 * 1024, "stats": {"inactive_file": 1048576 * 1024}},
                            "cpu_stats": {"cpu_usage": {"total_usage": 3_000}, "system_cpu_usage": 10_000, "online_cpus": 8},
                            "precpu_stats": {"cpu_usage": {"total_usage": 1_000}, "system_cpu_usage": 2_000}}
    ctl._get = lambda name: c
    u = ctl.usage_of("anything")
    assert u == {"used_mb": 2048, "limit_mb": 8192, "cpu": 2.0}     # 2000/8000 of 8 cores = 2 cores
    c.stats.return_value = {"memory_stats": {}, "cpu_stats": {}, "precpu_stats": {}}
    assert ctl.usage_of("anything") == {"used_mb": None, "limit_mb": None, "cpu": None}
