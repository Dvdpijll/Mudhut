"""'Will this start?': the saved settings run on a throwaway copy before Apply touches the real server."""
import yaml

from conftest import wait_job
from test_api import create


def settings_of(admin, sid):
    return admin.c.get(f"/api/servers/{sid}").json()["settings"]


def test_a_passing_try_is_recorded_for_exactly_these_settings_and_cleans_up(admin):
    sid = create(admin)
    assert admin.c.get(f"/api/servers/{sid}/preflight").json() is None
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/preflight").json()["id"])
    assert j["state"] == "ok" and "it starts" in j["message"]
    [boot] = [c for c in admin.dk.calls if c[0] == "apply" and c[1] == f"{sid}_preflight"]
    svc = yaml.safe_load(boot[2])["services"]["server"]
    assert svc["container_name"] == f"mudhut-{sid}_preflight" and "ports" not in svc and svc["restart"] == "no"
    assert svc["labels"] == {"mudhut.preflight": sid}                      # no router label: nobody can be sent to it
    assert [v["target"] for v in svc["volumes"]] == ["/data"] and "_preflight" in svc["volumes"][0]["source"]
    assert ("remove", f"{sid}_preflight") in admin.dk.calls and not (admin.cfg.stacks_dir / f"{sid}_preflight.yml").exists()
    rec = admin.c.get(f"/api/servers/{sid}/preflight").json()
    assert rec["ok"] is True and rec["current"] is True
    s = settings_of(admin, sid)
    assert admin.c.put(f"/api/servers/{sid}", json={**s, "memory_gb": s["memory_gb"] + 1}).status_code == 200
    assert admin.c.get(f"/api/servers/{sid}/preflight").json()["current"] is False   # changed since: needs trying again
    assert admin.dk.state.get(sid) is None                                  # the real server was never touched


def test_a_failing_try_says_why_and_still_cleans_up(admin):
    sid = create(admin)
    original = admin.dk.apply

    def broken(path):
        original(path)
        admin.dk.state[path.stem] = "exited"
    admin.dk.apply = broken
    admin.dk.named_logs[f"mudhut-{sid}_preflight"] = (
        "[main/ERROR] [ne.mi.fm.lo.ModSorter/LOADING]: Mod ultimine_rewind requires ftbultimine 2001.1.0 or above\n")
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/preflight").json()["id"])
    assert j["state"] == "failed" and "ultimine_rewind requires ftbultimine" in j["message"]
    rec = admin.c.get(f"/api/servers/{sid}/preflight").json()
    assert rec["ok"] is False and "ftbultimine" in rec["note"]
    assert ("remove", f"{sid}_preflight") in admin.dk.calls


def test_pack_problems_are_reported_without_starting_anything(admin, monkeypatch):
    from test_custom_pack import pack_server
    sid = pack_server(admin)
    monkeypatch.setattr("mudhut.mods.problems", lambda *a, **k: [{"problem": "Ultimine Rewind needs ftbultimine 2001.1.0 or newer, but it is not in the pack"}])
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/preflight").json()["id"])
    assert j["state"] == "failed" and "not in the pack" in j["message"]
    assert not [c for c in admin.dk.calls if c[0] == "apply" and c[1].endswith("_preflight")]


def test_it_refuses_when_there_is_not_enough_memory(admin, monkeypatch, tmp_path):
    sid = create(admin)
    import mudhut.main as m
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemAvailable:     524288 kB\n")
    monkeypatch.setattr(m, "MEMINFO", meminfo)
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/preflight").json()["id"])
    assert j["state"] == "failed" and "Not enough free memory" in j["message"]
    assert not [c for c in admin.dk.calls if c[0] == "apply" and c[1].endswith("_preflight")]


def test_unknown_server(admin):
    assert admin.c.post("/api/servers/nope/preflight").status_code == 404
    assert admin.c.get("/api/servers/nope/preflight").status_code == 404
