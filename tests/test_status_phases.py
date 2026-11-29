"""Status phases: Docker's "exited" is asleep only when a join really wakes it; the crash guard's hold, a server
still loading and a never-checked server each get their own words. Both pages read the same `phase`."""
import time

from test_api import create
from test_crash_hold import tripped
from test_players import add_player, player_client


def phase(admin, sid):
    detail = admin.c.get(f"/api/servers/{sid}").json()["status"]["phase"]
    listed = next(s for s in admin.c.get("/api/servers").json() if s["id"] == sid)["status"]["phase"]
    home = next(s for s in admin.c.get("/api/home").json()["servers"] if s["id"] == sid)["status"]["phase"]
    assert detail == listed == home
    return detail


def with_health(admin, health, started_at=None):
    """FakeDocker has no health check; add one the way DockerCtl reports it."""
    plain = admin.dk.status

    def status(sid):
        st = plain(sid)
        if st.get("state") == "running":
            st["health"] = health
            if started_at:
                st["started_at"] = started_at
        return st
    admin.dk.status = status


def test_an_exited_server_is_asleep_only_when_it_sleeps(admin):
    sid = create(admin)
    admin.dk.state[sid] = "exited"
    assert phase(admin, sid) == "asleep"
    settings = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert admin.c.put(f"/api/servers/{sid}", json={**settings, "auto_sleep": False}).status_code == 200
    assert phase(admin, sid) == "stopped"


def test_a_direct_port_means_stopped_because_the_router_cannot_wake_it(admin):
    sid = create(admin)
    admin.dk.state[sid] = "exited"
    settings = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert admin.c.put(f"/api/servers/{sid}", json={**settings, "publish_port": 25601}).status_code == 200
    assert phase(admin, sid) == "stopped"


def test_never_created_and_crash_looping(admin):
    sid = create(admin)
    assert phase(admin, sid) == "missing"
    admin.dk.state[sid] = "restarting"
    assert phase(admin, sid) == "restarting"


def test_held_by_the_crash_guard_on_both_pages(admin):
    sid, _ = tripped(admin)
    assert phase(admin, sid) == "held"
    p = add_player(admin)
    admin.c.post(f"/api/players/{p['player']['id']}/access", json={"server_id": sid, "kind": "whitelist", "on": True})
    s = player_client(admin, p["link_path"]).get("/api/play/state").json()["servers"][0]
    assert s["phase"] == "held" and s["can_wake"] is False


def test_starting_while_docker_still_waits_for_the_first_good_check(admin):
    sid = create(admin)
    admin.dk.state[sid] = "running"
    with_health(admin, "starting")
    assert phase(admin, sid) == "starting"


def test_unhealthy_soon_after_start_is_still_loading_but_later_it_is_running(admin):
    sid = create(admin)
    admin.dk.state[sid] = "running"
    just_now = time.strftime("%Y-%m-%dT%H:%M:%S.000000000Z", time.gmtime(time.time() - 120))
    with_health(admin, "unhealthy", just_now)
    assert phase(admin, sid) == "starting"            # a big pack, past Docker's 2-minute patience
    with_health(admin, "unhealthy", "2026-01-01T00:00:00.000Z")
    assert phase(admin, sid) == "running"             # hours later: up, whatever the check says


def test_the_player_page_says_stopped_not_asleep(admin):
    sid = create(admin)
    admin.dk.state[sid] = "exited"
    settings = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    admin.c.put(f"/api/servers/{sid}", json={**settings, "auto_sleep": False})
    p = add_player(admin)
    admin.c.post(f"/api/players/{p['player']['id']}/access", json={"server_id": sid, "kind": "whitelist", "on": True})
    s = player_client(admin, p["link_path"]).get("/api/play/state").json()["servers"][0]
    assert s["state"] == "exited" and s["phase"] == "stopped"


def test_health_is_awaiting_its_first_check_until_the_log_has_been_read(admin):
    sid = create(admin)
    h = admin.c.get(f"/api/servers/{sid}/health").json()
    assert h["status"] == "ok" and h["checked"] is False and h["checked_at"] is None
    admin.dk.state[sid] = "running"
    mon = admin.app.state.monitor
    row = dict(mon.db.one("SELECT * FROM servers WHERE id=?", (sid,)))
    from mudhut.models import ServerSettings
    mon.check_health(sid, row, ServerSettings.model_validate_json(row["settings"]), time.time())
    h = admin.c.get(f"/api/servers/{sid}/health").json()
    assert h["checked"] is True and h["checked_at"] > 0
