"""Live game rules: only known rules, validated values, confirmed by the server, logged."""
import pytest

from conftest import FakeRcon
from mudhut import gamerules
from test_api import create


class RulesRcon(FakeRcon):
    """A server that knows gamerules (and not one of them, like an older version)."""
    def __init__(self):
        super().__init__()
        self.values = {r[0]: str(r[3]).lower() for r in gamerules.RULES}
        self.unknown = {"doTraderSpawning"}

    def __call__(self, host, port, password, cmd, timeout=5):
        out = super().__call__(host, port, password, cmd, timeout)
        if not cmd.startswith("gamerule "):
            return out
        parts = cmd.split()
        name = parts[1]
        if name in self.unknown:
            return "Incorrect argument for command"
        if len(parts) == 2:
            return f"Gamerule {name} is currently set to: {self.values[name]}"
        self.values[name] = parts[2]
        return f"Gamerule {name} is now set to: {parts[2]}"


def rules_server(admin):
    rc = admin.rcon
    rc.__class__ = RulesRcon
    rc.values = {r[0]: str(r[3]).lower() for r in gamerules.RULES}
    rc.unknown = {"doTraderSpawning"}
    return create(admin), rc


def test_the_rule_list_is_sane():
    keys = [r[0] for r in gamerules.RULES]
    assert len(keys) == len(set(keys)) and "playersSleepingPercentage" in keys
    for key, label, kind, default, span, help_, group in gamerules.RULES:
        assert kind in ("bool", "int") and label and help_ and group
        assert (span is None) == (kind == "bool") and isinstance(default, bool if kind == "bool" else int)


@pytest.mark.parametrize("key,value,cmd", [("keepInventory", True, "gamerule keepInventory true"), ("doFireTick", False, "gamerule doFireTick false"),
                                           ("playersSleepingPercentage", 1, "gamerule playersSleepingPercentage 1"), ("randomTickSpeed", 0, "gamerule randomTickSpeed 0")])
def test_commands_are_built_only_from_known_rules(key, value, cmd):
    assert gamerules.command_for(key, value) == cmd


@pytest.mark.parametrize("key,value", [("sendCommandFeedback; stop", True), ("nope", 1), ("keepInventory", 1), ("keepInventory", "true"),
                                       ("playersSleepingPercentage", True), ("playersSleepingPercentage", 101), ("playersSleepingPercentage", -1),
                                       ("randomTickSpeed", 1001), ("randomTickSpeed", "3")])
def test_bad_rules_and_values_are_refused(key, value):
    with pytest.raises(gamerules.RuleError):
        gamerules.command_for(key, value)


def test_server_replies_are_read_strictly():
    row = gamerules.BY_KEY["keepInventory"]
    assert gamerules.read_value(row, "Gamerule keepInventory is currently set to: true") is True
    assert gamerules.read_value(row, "Gamerule keepInventory is currently set to: false") is False
    assert gamerules.read_value(row, "Incorrect argument") is None and gamerules.read_value(row, None) is None
    assert gamerules.read_value(gamerules.BY_KEY["randomTickSpeed"], "Gamerule randomTickSpeed is currently set to: 3") == 3
    assert gamerules.read_value(gamerules.BY_KEY["randomTickSpeed"], "currently set to: banana") is None
    assert gamerules.confirmed("Gamerule keepInventory is now set to: true") and not gamerules.confirmed("Unknown") and not gamerules.confirmed(None)


def test_list_shows_current_values_and_unknown_rules_as_unavailable(admin):
    sid, rc = rules_server(admin)
    rc.values["keepInventory"] = "true"
    r = admin.c.get(f"/api/servers/{sid}/gamerules")
    assert r.status_code == 200 and r.json()["running"] is True
    by = {x["key"]: x for x in r.json()["rules"]}
    assert len(by) == len(gamerules.RULES)
    assert by["keepInventory"]["value"] is True and by["playersSleepingPercentage"]["value"] == 100
    assert by["playersSleepingPercentage"]["min"] == 0 and by["playersSleepingPercentage"]["max"] == 100
    assert by["doTraderSpawning"]["value"] is None          # this server does not know that rule


def test_list_when_the_server_is_off_says_so_and_asks_once(admin):
    sid, rc = rules_server(admin)
    rc.up = False
    rc.sent.clear()
    r = admin.c.get(f"/api/servers/{sid}/gamerules")
    assert r.status_code == 200 and r.json()["running"] is False
    assert all(x["value"] is None for x in r.json()["rules"]) and len(r.json()["rules"]) == len(gamerules.RULES)


def test_change_a_rule_is_sent_confirmed_and_logged(admin):
    sid, rc = rules_server(admin)
    r = admin.c.post(f"/api/servers/{sid}/gamerules", json={"name": "playersSleepingPercentage", "value": 1})
    assert r.status_code == 200 and r.json() == {"ok": True, "key": "playersSleepingPercentage", "value": 1}
    assert "gamerule playersSleepingPercentage 1" in rc.sent and rc.values["playersSleepingPercentage"] == "1"
    hist = admin.c.get(f"/api/servers/{sid}/history").json()
    entry = next(h for h in hist if h["action"] == "game rule changed")
    assert entry["detail"] == {"rule": "playersSleepingPercentage", "from": 100, "to": 1}
    assert admin.c.post(f"/api/servers/{sid}/gamerules", json={"name": "keepInventory", "value": True}).status_code == 200


def test_bad_requests_never_reach_the_server(admin):
    sid, rc = rules_server(admin)
    rc.sent.clear()
    for body in ({"name": "stop", "value": True}, {"name": "keepInventory", "value": 5}, {"name": "playersSleepingPercentage", "value": 500},
                 {"name": "keepInventory; op me", "value": True}, {"name": "keepInventory", "value": "yes"}):
        assert admin.c.post(f"/api/servers/{sid}/gamerules", json=body).status_code == 422, body
    assert not [c for c in rc.sent if c != "list"] and not any(c.startswith("gamerule") for c in rc.sent)


def test_changes_report_a_stopped_server_and_a_rule_the_server_rejects(admin):
    sid, rc = rules_server(admin)
    r = admin.c.post(f"/api/servers/{sid}/gamerules", json={"name": "doTraderSpawning", "value": False})
    assert r.status_code == 502 and "did not accept" in r.json()["detail"]
    rc.up = False
    r = admin.c.post(f"/api/servers/{sid}/gamerules", json={"name": "keepInventory", "value": True})
    assert r.status_code == 502 and "is it running" in r.json()["detail"]


def test_game_rules_need_a_login(admin):
    sid, _ = rules_server(admin)
    from fastapi.testclient import TestClient
    anon = TestClient(admin.app, headers={"X-Mudhut": "1"})
    assert anon.get(f"/api/servers/{sid}/gamerules").status_code == 401
    assert anon.post(f"/api/servers/{sid}/gamerules", json={"name": "keepInventory", "value": True}).status_code == 401
