"""Mudhut installs as an app: manifests, service worker, icons, offline page; nothing private is cached."""
import json
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mudhut import main
from mudhut.main import player_only

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "mudhut" / "static"


def png_size(path: Path) -> tuple[int, int]:
    head = path.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", head[16:24])


@pytest.mark.parametrize("url,start,scope", [("/manifest.webmanifest", "/", "/"), ("/play.webmanifest", "/play", "/play")])
def test_manifests_make_the_browser_offer_install(admin, url, start, scope):
    r = admin.c.get(url)
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/manifest+json")
    m = r.json()
    assert m["start_url"] == start and m["scope"] == scope and m["id"] == start and m["display"] == "standalone"
    assert m["name"] and m["short_name"] == "Mudhut" and re.fullmatch(r"#[0-9a-f]{6}", m["theme_color"]) and re.fullmatch(r"#[0-9a-f]{6}", m["background_color"])
    sizes = {(i["sizes"], i["purpose"]) for i in m["icons"]}
    assert {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= sizes     # what Chrome needs to offer Install
    for i in m["icons"]:
        w, h = png_size(STATIC / Path(i["src"]).name)
        assert f"{w}x{h}" == i["sizes"], i
        assert admin.c.get(i["src"]).status_code == 200
    assert png_size(STATIC / "apple-touch-icon.png") == (180, 180)


def test_service_worker_is_served_from_the_root_and_never_caches_private_things(admin):
    r = admin.c.get("/sw.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]
    assert r.headers["service-worker-allowed"] == "/" and r.headers["cache-control"] == "no-cache"
    assert main.STATIC_VERSION in r.text and "__VERSION__" not in r.text      # a new Mudhut = a new worker
    code = STATIC.joinpath("sw.js").read_text(encoding="utf-8")
    assert 'req.method !== "GET"' in code and "url.origin !== self.location.origin" in code
    # only versioned static files are kept; /api, maps and pages go to the network
    assert 'url.pathname.startsWith("/static/") && url.searchParams.has("v")' in code
    cached_paths = re.findall(r'pathname\.startsWith\("([^"]+)"\)', code)
    assert cached_paths == ["/static/"]


def test_offline_page_is_served_for_the_worker(admin):
    r = admin.c.get("/offline.html")
    assert r.status_code == 200 and "Can't reach Mudhut" in r.text
    assert "<svg" in r.text and "/static/" not in r.text            # drawn inline: needs nothing from the network or the cache


def test_both_pages_link_the_manifest_and_the_install_script(admin):
    admin_html = admin.c.get("/").text
    play_html = admin.c.get("/play").text
    assert 'href="/manifest.webmanifest"' in admin_html and 'href="/play.webmanifest"' in play_html
    for html in (admin_html, play_html):
        assert 'rel="apple-touch-icon"' in html and 'name="theme-color"' in html and 'id="install-app"' in html
        assert re.search(r'/static/pwa\.js\?v=[0-9a-f]{10}', html)


def test_the_public_player_port_serves_the_player_app_but_not_the_admin_one(admin):
    pub = TestClient(player_only(admin.app), headers={"X-Mudhut": "1"})
    for path in ("/play.webmanifest", "/sw.js", "/offline.html", "/static/pwa.js", "/static/icon-192.png", "/static/icon-512.png",
                 "/static/icon-maskable-512.png", "/static/apple-touch-icon.png"):
        assert pub.get(path).status_code == 200, path
    assert pub.get("/api/servers").status_code == 404                      # unchanged: nothing of the admin API
    assert pub.get("/static/app.js").status_code == 404
    # nothing admin-side or unlisted: not the admin manifest, not other images in the folder
    for path in ("/manifest.webmanifest", "/static/icon-evil.png", "/static/icon-1024.png", "/static/changelog.js"):
        assert pub.get(path).status_code == 404, path


def test_install_button_script_smoke():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    r = subprocess.run([node, str(ROOT / "tests/pwa_smoke.cjs"), str(STATIC / "pwa.js")], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr


def test_install_button_sits_with_the_account_controls_not_mid_header():
    css = (STATIC / "play.css").read_text(encoding="utf-8")
    assert "#install-app:not([hidden]) { margin-left: auto; }" in css     # the install button sits by the account controls, on the right


def test_service_worker_behaviour_smoke():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    r = subprocess.run([node, str(ROOT / "tests/sw_smoke.cjs"), str(STATIC / "sw.js")], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr
