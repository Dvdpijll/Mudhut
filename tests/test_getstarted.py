"""The Getting started checklist: it ticks itself off from what Mudhut knows, checks DNS, and only asks the outside
checker when the admin presses the button."""
import time

import pytest

from mudhut import getstarted
from mudhut.db import DB
from test_api import create
from test_players import add_player
from test_staff import make_staff


@pytest.fixture(autouse=True)
def quiet_network(monkeypatch):
    """No test reaches the real DNS or the real checker: each one says what they answer."""
    getstarted._dns_cache.clear()
    asked = {"dns": [], "status": []}
    # public: resolver -> answer, as default_public_resolve gives it; {} = no public resolver could be asked
    answers = {"dns": ["93.184.216.34"], "public": {}, "status": {"online": True, "version": "1.21.1", "players": {"online": 0, "max": 10}}}

    def resolve(host):
        asked["dns"].append(host)
        if isinstance(answers["dns"], Exception):
            raise answers["dns"]
        return answers["dns"]

    def status(address, version):
        asked["status"].append(address)
        return answers["status"]

    monkeypatch.setattr(getstarted, "default_resolve", resolve)
    monkeypatch.setattr(getstarted, "default_status", status)
    monkeypatch.setattr(getstarted, "default_public_resolve", lambda host: answers["public"])
    return type("Net", (), {"asked": asked, "answers": answers})


def steps(admin, **q):
    r = admin.c.get("/api/getting-started", params=q)
    assert r.status_code == 200, r.text
    return r.json(), {s["key"]: s for s in r.json()["steps"]}


def test_a_new_install_starts_with_the_basics_to_do(admin, quiet_network):
    g, s = steps(admin)
    assert not g["hidden"] and g["total"] == 9 and s["alerts"]["optional"]
    assert s["domain"]["state"] == "done"                       # set in the setup page
    assert s["dns"]["state"] == "done" and "93.184.216.34" in s["dns"]["detail"]
    assert quiet_network.asked["dns"] == ["mudhut-dns-check.mc.example.com"]   # a made-up name: only a wildcard answers
    assert s["router"]["state"] == "todo" and "docker compose up -d" in s["router"]["detail"]
    for k in ("server", "started", "outside", "invite", "backup", "https"):
        assert s[k]["state"] == "todo", k
    assert s["server"]["action"] == {"kind": "add"}
    assert s["outside"]["action"] is None                       # nothing to check before a server exists
    assert quiet_network.asked["status"] == []                  # the outside checker is never asked on its own


def test_steps_tick_off_as_things_happen(admin, quiet_network):
    admin.dk.state["router"] = "running"
    sid = create(admin)
    _, s = steps(admin)
    assert s["router"]["state"] == "done" and s["server"]["state"] == "done"
    assert s["started"]["state"] == "todo" and s["started"]["action"] == {"kind": "server", "id": sid}
    admin.dk.state[sid] = "running"
    add_player(admin)
    db = DB(admin.cfg.data_dir / "mudhut.db")
    db.x("INSERT INTO backups(server_id,file,size,kind,state,created_at) VALUES(?,?,?,?,?,?)", (sid, "/b/x.zip", 1, "manual", "ok", time.time()))
    admin.c.put("/api/meta", json={"domain": "mc.example.com", "public_url": "https://play.example.com"})
    g, s = steps(admin)
    for k in ("started", "invite", "backup", "https"):
        assert s[k]["state"] == "done", (k, s[k])
    assert s["outside"]["action"] == {"kind": "outside"}
    assert g["done"] == 8 and g["total"] == 9                    # only the outside check is left


def test_dns_trouble_is_explained(admin, quiet_network):
    quiet_network.answers["dns"] = OSError("NXDOMAIN")
    _, s = steps(admin)
    assert s["dns"]["state"] == "todo" and "*.mc.example.com" in s["dns"]["detail"] and "A record" in s["dns"]["detail"]
    quiet_network.answers["dns"] = ["192.168.1.40"]
    _, s = steps(admin)
    assert s["dns"]["state"] == "todo"                          # cached for a few minutes...
    _, s = steps(admin, fresh=1)                                # ...unless "Check again" is pressed
    assert s["dns"]["state"] == "warn" and "home-network" in s["dns"]["detail"]


def test_the_outside_check_uses_a_running_server_and_remembers_the_answer(admin, quiet_network):
    asleep = create(admin, "lobby"); awake = create(admin, "survival")
    admin.dk.state[asleep] = "exited"; admin.dk.state[awake] = "running"
    r = admin.c.post("/api/getting-started/outside-check")
    assert r.status_code == 200, r.text
    assert quiet_network.asked["status"] == ["survival.mc.example.com"]
    s = {x["key"]: x for x in r.json()["steps"]}
    assert s["outside"]["state"] == "done" and "Reached survival.mc.example.com" in s["outside"]["detail"]
    quiet_network.answers["status"] = {"online": False}
    admin.dk.state[awake] = "exited"
    _, s = steps(admin)
    assert s["outside"]["state"] == "done"                      # the last answer is kept until checked again
    s = {x["key"]: x for x in admin.c.post("/api/getting-started/outside-check").json()["steps"]}
    assert s["outside"]["state"] == "warn" and "25565" in s["outside"]["detail"] and "asleep" in s["outside"]["detail"]


def test_a_checker_that_cannot_be_asked_is_not_a_failure(admin, quiet_network, monkeypatch):
    sid = create(admin); admin.dk.state[sid] = "running"
    monkeypatch.setattr(getstarted, "default_status", lambda a, v: (_ for _ in ()).throw(TimeoutError()))
    s = {x["key"]: x for x in admin.c.post("/api/getting-started/outside-check").json()["steps"]}
    assert s["outside"]["state"] == "todo" and "Couldn't ask the checker" in s["outside"]["detail"]


def test_hiding_it_sticks_and_it_can_come_back(admin):
    assert admin.c.put("/api/getting-started", json={"hidden": True}).json()["hidden"] is True
    assert steps(admin)[0]["hidden"] is True
    assert admin.c.put("/api/getting-started", json={"hidden": False}).json()["hidden"] is False


def test_moderators_do_not_get_the_checklist(admin):
    sid = create(admin)
    sam = make_staff(admin, "sam", servers=[sid], perms=["run"])
    assert sam.get("/api/getting-started").status_code == 403
    assert sam.post("/api/getting-started/outside-check").status_code == 403
    assert sam.put("/api/getting-started", json={"hidden": True}).status_code == 403


CF, GOOGLE = getstarted.PUBLIC_DNS


def test_a_home_dns_override_is_fine_when_the_internet_sees_the_public_ip(admin, quiet_network):
    quiet_network.answers["dns"] = ["192.168.1.21"]
    quiet_network.answers["public"] = {CF: ["93.184.216.34"], GOOGLE: ["93.184.216.34"]}
    _, s = steps(admin, fresh=1)
    assert s["dns"]["state"] == "done"
    assert "93.184.216.34 from the internet" in s["dns"]["detail"] and "local DNS override" in s["dns"]["detail"]


def test_a_dynamic_dns_name_that_only_some_resolvers_find_is_flagged(admin, quiet_network):
    quiet_network.answers["dns"] = ["192.168.1.21"]
    quiet_network.answers["public"] = {CF: ["93.184.216.34"], GOOGLE: []}
    _, s = steps(admin, fresh=1)
    assert s["dns"]["state"] == "warn"
    assert "only works some of the time" in s["dns"]["detail"] and "dns.google" in s["dns"]["detail"]


def test_a_record_only_on_the_home_network_is_flagged(admin, quiet_network):
    quiet_network.answers["dns"] = ["192.168.1.21"]
    quiet_network.answers["public"] = {CF: [], GOOGLE: []}
    _, s = steps(admin, fresh=1)
    assert s["dns"]["state"] == "warn" and "public DNS doesn't know it" in s["dns"]["detail"]


def test_without_public_resolvers_the_local_answer_decides(admin, quiet_network):
    quiet_network.answers["dns"] = ["192.168.1.21"]
    _, s = steps(admin, fresh=1)
    assert s["dns"]["state"] == "warn" and "home-network address" in s["dns"]["detail"]


def test_the_outside_check_blames_dns_when_the_checker_could_not_look_the_name_up():
    r = getstarted.outside_check("survival.mc.example.com", "1", lambda a, v: {
        "online": False, "debug": {"errors": [{"type": "ip", "message": "DNS lookup failed, no IP detected."}]}})
    assert r["ok"] is False and "DNS problem, not your router" in r["detail"]
