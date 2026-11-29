"""The 'new version available' notice: version maths, the GitHub lookup, caching, the off switch."""
import json
import time

import pytest


@pytest.mark.parametrize("latest,current,expected", [
    ("0.52.3", "0.52.3-rc.1", True),
    ("0.52.3-rc.2", "0.52.3-rc.1", True),
    ("0.52.3-rc.1", "0.52.3", False),
    ("0.52.3+build.2", "0.52.3+build.1", False),
    ("0.52.3-rc.10", "0.52.3-rc.2", True),
])
def test_release_candidate_update_order(latest, current, expected):
    from mudhut import updatecheck
    assert updatecheck.is_newer(latest, current) is expected
from fastapi.testclient import TestClient

from conftest import FakeDocker, FakeMail, FakeRcon, fake_lookup, fake_names
from mudhut import __version__, updatecheck
from mudhut.config import Config
from mudhut.main import create_app

REPO = "someone/mudhut"


def release(tag="v9.9.9", **kw):
    return json.dumps({"tag_name": tag, "name": f"Mudhut {tag}", "html_url": f"https://github.com/{REPO}/releases/tag/{tag}",
                       "body": "- a thing\n- another", "published_at": "2026-11-01T10:00:00Z", **kw}).encode()


# ---- pure ---------------------------------------------------------------------------
@pytest.mark.parametrize("latest,current,newer", [
    ("0.22.0", "0.21.0", True), ("v1.0.0", "0.99.9", True), ("0.21.0", "0.21.0", False), ("0.20.9", "0.21.0", False),
    ("0.21.1", "0.21.0", True), ("0.21", "0.21.0", False), ("0.21.0.1", "0.21.0", True), ("10.0.0", "9.0.0", True),
    ("0.22.0-rc1", "0.21.0", True), ("garbage", "0.21.0", False), ("0.22.0", "garbage", False), ("", "0.21.0", False)])
def test_is_newer(latest, current, newer):
    assert updatecheck.is_newer(latest, current) is newer


def test_fetch_latest_parses_and_sanitises():
    seen = {}

    def get(url, headers):
        seen.update(url=url, headers=headers)
        return release("v1.2.3")

    r = updatecheck.fetch_latest(REPO, "0.21.0", get)
    assert r["version"] == "1.2.3" and r["notes"].startswith("- a thing") and r["url"].startswith(f"https://github.com/{REPO}/")
    assert seen["url"] == f"https://api.github.com/repos/{REPO}/releases/latest" and seen["headers"]["User-Agent"] == "Mudhut/0.21.0"
    # a release page pointing somewhere else is not trusted as a link
    evil = updatecheck.fetch_latest(REPO, "0.21.0", lambda u, h: release("v1.2.3", html_url="https://evil.example/x"))
    assert evil["url"] == f"https://github.com/{REPO}/releases"
    assert len(updatecheck.fetch_latest(REPO, "1", lambda u, h: release(body="x" * 50_000))["notes"]) == 3000


def test_fetch_latest_refuses_bad_input():
    for repo in ("", "no-slash", "a/b/c", "../x", "a b/c"):
        with pytest.raises(ValueError):
            updatecheck.fetch_latest(repo, "1", lambda u, h: release())
    with pytest.raises(ValueError):
        updatecheck.fetch_latest(REPO, "1", lambda u, h: json.dumps({"tag_name": "nightly"}).encode())
    with pytest.raises(ValueError):
        updatecheck.fetch_latest(REPO, "1", lambda u, h: b"<html>not json</html>")


def test_due():
    assert updatecheck.due(0, False) and not updatecheck.due(time.time() - 60, False)
    assert not updatecheck.due(time.time() - 1800, True) and updatecheck.due(time.time() - 4000, True)
    assert not updatecheck.due(time.time() - 4000, False)                      # fine results are kept for 12 hours


# ---- through the app ----------------------------------------------------------------
def build(tmp_path, fetch, repo=REPO):
    root = tmp_path / "servers"
    root.mkdir()
    cfg = Config(data_dir=tmp_path / "data", stacks_dir=tmp_path / "stacks", servers_root=str(root).replace("\\", "/"),
                 backups_dir=tmp_path / "backups", network="mudhut", docker_enabled=True, secure_cookies=False,
                 scheduler=False, update_repo=repo)
    app = create_app(cfg, docker=FakeDocker(), lookup=fake_lookup, rcon_cmd=FakeRcon(), send_mail=FakeMail(),
                     name_lookup=fake_names, update_fetch=fetch)
    c = TestClient(app, headers={"X-Mudhut": "1"})
    r = c.post("/api/setup", json={"code": app.state.setup_code, "username": "admin", "password": "correct horse 1",
                                   "domain": "mc.example.com", "eula": True})
    assert r.status_code == 200, r.text
    return app, c


class Spy:
    def __init__(self, body=None, error=None):
        self.calls, self.body, self.error = 0, body or release(), error

    def __call__(self, url, headers):
        self.calls += 1
        if self.error:
            raise self.error
        return self.body


def test_newer_release_shows_in_state_and_info(tmp_path):
    spy = Spy(release("v9.9.9"))
    app, c = build(tmp_path, spy)
    assert c.get("/api/state").json()["update"] is None                        # nothing looked up yet
    info = c.post("/api/update-info/check").json()
    assert info["newer"] and info["latest"]["version"] == "9.9.9" and info["current"] == __version__ and spy.calls == 1
    banner = c.get("/api/state").json()["update"]
    assert banner["version"] == "9.9.9" and banner["url"].startswith("https://github.com/")
    assert c.get("/api/update-info").json()["checked_at"]
    assert spy.calls == 1                                                      # reading doesn't ask again


def test_same_or_older_release_shows_nothing(tmp_path):
    app, c = build(tmp_path, Spy(release(f"v{__version__}")))
    info = c.post("/api/update-info/check").json()
    assert info["newer"] is False and c.get("/api/state").json()["update"] is None


def test_background_tick_checks_once_then_waits(tmp_path):
    spy = Spy()
    app, c = build(tmp_path, spy)
    app.state.scheduler_tick()
    assert spy.calls == 1 and c.get("/api/state").json()["update"]
    app.state.scheduler_tick()
    assert spy.calls == 1


def test_a_failed_check_keeps_the_last_answer_and_backs_off(tmp_path):
    spy = Spy()
    app, c = build(tmp_path, spy)
    c.post("/api/update-info/check")
    spy.error = OSError("network down")
    info = c.post("/api/update-info/check").json()
    assert info["error"].startswith("Couldn't check") and info["latest"]["version"] == "9.9.9"
    n = spy.calls
    app.state.scheduler_tick()
    assert spy.calls == n                                                      # an hour must pass before it tries again


def test_off_switch_stops_all_lookups(tmp_path):
    spy = Spy()
    app, c = build(tmp_path, spy)
    assert c.put("/api/update-info", json={"enabled": False}).json()["enabled"] is False
    app.state.scheduler_tick()
    assert spy.calls == 0 and c.get("/api/state").json()["update"] is None
    assert c.put("/api/update-info", json={"enabled": True}).json()["enabled"] is True
    assert spy.calls == 1                                                      # switching on looks straight away


def test_no_source_configured_means_no_lookups(tmp_path):
    spy = Spy()
    app, c = build(tmp_path, spy, repo="")
    app.state.scheduler_tick()
    assert spy.calls == 0
    info = c.get("/api/update-info").json()
    assert info["configured"] is False and info["enabled"] is False
    assert c.post("/api/update-info/check").status_code == 400


def test_only_admins_see_or_change_it(tmp_path):
    from test_staff import make_staff
    app, c = build(tmp_path, Spy())
    env = type("E", (), {"c": c, "app": app})
    mod = make_staff(env, "sam", all_servers=True)
    c.post("/api/update-info/check")
    assert mod.get("/api/state").json()["update"] is None
    assert mod.get("/api/update-info").status_code == 403
    assert mod.put("/api/update-info", json={"enabled": False}).status_code == 403
    assert mod.post("/api/update-info/check").status_code == 403
