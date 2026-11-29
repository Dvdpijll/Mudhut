"""A server the crash guard stopped stays down: nothing wakes it until the admin starts it or applies a fix."""
from conftest import wait_job
from test_api import create
from test_players import add_player, player_client

NOW = 6_000_000


def tripped(admin):
    """A running server whose restarts reach the guard's limit, so it is stopped and held."""
    sid = create(admin)
    admin.dk.state[sid] = "running"
    tick = admin.app.state.guard_tick
    tick(NOW)
    admin.dk.restart_counts[sid] = 3
    tick(NOW + 60)
    assert admin.dk.state[sid] == "exited"
    return sid, tick


def test_tripping_holds_the_server_and_a_restart_while_held_is_put_straight_back(admin):
    sid, tick = tripped(admin)
    g = admin.c.get(f"/api/servers/{sid}/crash-guard").json()
    assert g["held"] is True and g["held_at"] == NOW + 60
    admin.dk.state[sid] = "running"                        # the router (a player joining) woke it
    admin.dk.restart_counts[sid] = 4                       # a single crash, well under the limit of three
    admin.dk.calls.clear()
    tick(NOW + 120)
    assert admin.dk.calls.count(("stop", sid)) == 1 and admin.dk.state[sid] == "exited"
    assert [h for h in admin.c.get(f"/api/servers/{sid}/history").json() if "held until fixed" in h["action"]]


def test_players_cannot_wake_a_held_server_and_the_page_says_why(admin):
    sid, tick = tripped(admin)
    admin.c.put(f"/api/servers/{sid}", json={**admin.c.get(f"/api/servers/{sid}").json()["settings"], "players_can_wake": True})
    p = add_player(admin)
    assert admin.c.post(f"/api/players/{p['player']['id']}/access", json={"server_id": sid, "kind": "whitelist", "on": True}).status_code == 200
    pc = player_client(admin, p["link_path"])
    s = pc.get("/api/play/state").json()["servers"][0]
    assert s["held"] is True and s["can_wake"] is False
    r = pc.post(f"/api/play/{sid}/wake")
    assert r.status_code == 409 and "fixes a problem" in r.json()["detail"]
    assert admin.dk.state[sid] == "exited"


def test_starting_it_by_hand_lifts_the_hold(admin):
    sid, tick = tripped(admin)
    assert admin.c.post(f"/api/servers/{sid}/power/start").status_code == 200
    assert admin.c.get(f"/api/servers/{sid}/crash-guard").json()["held"] is False
    assert admin.dk.state[sid] == "running"
    admin.dk.calls.clear()
    admin.dk.restart_counts[sid] = 4
    tick(NOW + 120)
    assert ("stop", sid) not in admin.dk.calls              # one crash after a deliberate start is not a loop


def test_a_switched_off_guard_never_holds(admin):
    sid = create(admin)
    admin.dk.state[sid] = "running"
    assert admin.c.put(f"/api/servers/{sid}/crash-guard", json={"enabled": False}).status_code == 200
    from mudhut import crashguard
    crashguard.hold(admin.app.state.db, sid, NOW, "x")
    assert admin.c.get(f"/api/servers/{sid}/crash-guard").json()["held"] is False
    admin.app.state.guard_tick(NOW + 60)
    assert ("stop", sid) not in admin.dk.calls


def test_the_cause_comes_from_the_newest_crash_report(admin, tmp_path):
    sid = create(admin)
    folder = tmp_path / "x"
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    reports = __import__("pathlib").Path(s["data_path"]) / "crash-reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "crash-2026-10-27_07.23.46-fml.txt").write_text(
        "---- Minecraft Crash Report ----\nDescription: Mod loading error has occurred\n\n"
        "Failure message: Mod ultimine_rewind requires ftbultimine 2001.1.0 or above\n", encoding="utf-8")
    admin.dk.state[sid] = "running"
    tick = admin.app.state.guard_tick
    tick(NOW)
    admin.dk.restart_counts[sid] = 3
    tick(NOW + 60)
    assert "ultimine_rewind requires ftbultimine" in admin.c.get(f"/api/servers/{sid}/crash-guard").json()["held_reason"]


def test_an_apply_that_fails_to_start_holds_the_server_and_a_later_apply_lifts_it(admin):
    sid = create(admin)
    original = admin.dk.apply

    def failed(path):
        original(path)
        admin.dk.state[sid] = "exited"
        admin.dk.exit[sid] = (0, False)
        admin.dk.boot_text[sid] = "[main/ERROR] Mod ultimine_rewind requires ftbultimine 2001.1.0 or above"

    admin.dk.apply = failed
    job = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])
    assert job["state"] == "failed"
    g = admin.c.get(f"/api/servers/{sid}/crash-guard").json()
    assert g["held"] is True and "ftbultimine" in g["held_reason"]
    admin.dk.apply = original                                  # the admin fixed the pack
    admin.dk.boot_text[sid] = '[Server thread/INFO]: Done (3.2s)! For help, type "help"'
    admin.dk.exit.pop(sid, None)
    again = admin.c.post(f"/api/servers/{sid}/apply")
    assert again.status_code == 200, again.text
    job = wait_job(admin.c, again.json()["id"])
    assert job["state"] == "ok", job
    assert admin.c.get(f"/api/servers/{sid}/crash-guard").json()["held"] is False
