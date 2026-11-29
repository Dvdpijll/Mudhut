import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mudhut.main import player_only


@pytest.mark.parametrize("path", ["/", "/play", "/offline.html", "/join/not-a-valid-token"])
def test_main_pages_have_browser_security_headers(env, path):
    response = env.c.get(path)
    csp = response.headers.get("Content-Security-Policy", "")
    assert "frame-ancestors 'none'" in csp
    assert "script-src 'self'" in csp and "'unsafe-eval'" not in csp
    assert "object-src 'none'" in csp and "base-uri 'none'" in csp
    assert response.headers.get("X-Content-Type-Options") == "nosniff"
    assert response.headers.get("X-Frame-Options") == "DENY"


def test_public_listener_has_the_same_page_headers(env):
    response = TestClient(player_only(env.app)).get("/play")
    assert "frame-ancestors 'none'" in response.headers.get("Content-Security-Policy", "")
    assert response.headers.get("X-Content-Type-Options") == "nosniff"


def test_shells_do_not_depend_on_inline_script_handlers():
    static = Path(__file__).parents[1] / "mudhut" / "static"
    for name in ("index.html", "play.html", "offline.html"):
        html = (static / name).read_text(encoding="utf-8")
        assert not re.search(r"\son\w+\s*=", html, re.I), name
        assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html, re.I), name
    # Include handlers embedded in JS-generated markup (e.g. failed avatar images).
    for source in static.glob("*.js"):
        assert not re.search(r'''\son(?:error|load|click|change|input)=["']''', source.read_text(encoding="utf-8")), source.name


def test_healthcheck_requires_each_enabled_listener(monkeypatch):
    from mudhut import healthcheck
    from urllib.error import URLError
    monkeypatch.setenv("MUDHUT_PORT", "19980")
    monkeypatch.setenv("MUDHUT_PLAYER_PORT", "19981")
    calls = []

    class Reply:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): pass

    def open_url(url, timeout):
        calls.append(url)
        if ":19981/" in url:
            raise URLError("player listener is down")
        return Reply()

    assert healthcheck.check(open_url) == 1
    assert any(":19980/" in u for u in calls)
    assert any(":19981/" in u for u in calls)
    monkeypatch.setenv("MUDHUT_PLAYER_PORT", "0")
    calls.clear()
    assert healthcheck.check(open_url) == 0
    assert len(calls) == 1
    dockerfile = (Path(__file__).parents[1] / "Dockerfile").read_text()
    assert "python -m mudhut.healthcheck" in dockerfile
