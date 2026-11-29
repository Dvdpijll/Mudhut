"""Changing a server's address: the old one keeps working until it's removed, names
never collide (old ones included), and the server's id stays put."""
import yaml

from conftest import wait_job
from test_api import create, server_body


def settings(admin, sid):
    return admin.c.get(f"/api/servers/{sid}").json()["settings"]


def save(admin, sid, **kw):
    return admin.c.put(f"/api/servers/{sid}", json={**settings(admin, sid), **kw})


def hosts(admin, sid):
    doc = yaml.safe_load((admin.cfg.stacks_dir / f"{sid}.yml").read_text())
    return doc["services"]["server"]["labels"]["mc-router.host"]


def apply(admin, sid):
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"


def test_rename_keeps_the_old_address_working(admin):
    sid = create(admin)
    apply(admin, sid)
    r = save(admin, sid, subdomain="main")
    assert r.status_code == 200, r.text
    s = settings(admin, sid)
    assert s["subdomain"] == "main" and s["old_addresses"] == ["survival"]
    d = admin.c.get(f"/api/servers/{sid}").json()
    assert "subdomain" in d["pending"] and d["address"] == "main.mc.example.com"
    # players see the running address until Apply
    assert admin.c.get("/api/play/state").json()["servers"][0]["address"] == "survival.mc.example.com"
    apply(admin, sid)
    assert hosts(admin, sid) == "main.mc.example.com,survival.mc.example.com"
    assert admin.c.get(f"/api/servers/{sid}").json()["pending"] == []   # old address in the label is not a pending change
    assert admin.c.get("/api/play/state").json()["servers"][0]["address"] == "main.mc.example.com"
    # dropping the old one once everyone has switched
    save(admin, sid, old_addresses=[])
    apply(admin, sid)
    assert hosts(admin, sid) == "main.mc.example.com"
    assert admin.c.get(f"/api/servers/{sid}").json()["id"] == sid == "survival"


def test_renaming_back_and_forth_never_lists_the_current_name_as_old(admin):
    sid = create(admin)
    save(admin, sid, subdomain="main")
    save(admin, sid, subdomain="survival")
    s = settings(admin, sid)
    assert s["subdomain"] == "survival" and s["old_addresses"] == ["main"]


def test_old_addresses_count_as_taken(admin):
    a = create(admin)
    save(admin, a, subdomain="main")                       # 'survival' is now a's old address
    r = admin.c.post("/api/servers", json=server_body(admin, "survival2", subdomain="survival"))
    assert r.status_code == 409 and "old address" in r.json()["detail"]
    b = create(admin, "creative")
    r = save(admin, b, subdomain="survival")
    assert r.status_code == 409
    r = save(admin, b, old_addresses=["main"])
    assert r.status_code == 409 and "already used" in r.json()["detail"]


def test_a_new_server_can_reuse_a_released_name_with_a_new_id(admin):
    a = create(admin)
    save(admin, a, subdomain="main")
    save(admin, a, old_addresses=[])
    r = admin.c.post("/api/servers", json=server_body(admin, "fresh", subdomain="survival"))
    assert r.status_code == 200, r.text
    assert r.json()["id"] == "survival-2"
    assert settings(admin, "survival-2")["subdomain"] == "survival"


def test_bad_old_addresses_are_refused(admin):
    sid = create(admin)
    assert save(admin, sid, old_addresses=["Not OK!"]).status_code == 422
    assert save(admin, sid, old_addresses=["a", "b", "c", "d", "e", "f"]).status_code == 422
