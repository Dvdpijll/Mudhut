"""0.52.0 admin redesign: Node smokes on the real scripts, plus guards on the markup."""
import shutil
import subprocess
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
STATIC = TESTS.parent / "mudhut" / "static"


def run_smoke(name):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is not installed")
    r = subprocess.run([node, str(TESTS / name)], capture_output=True, text=True, timeout=120, cwd=str(TESTS.parent))
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
    return r.stdout


def test_routes():
    assert "PASS" in run_smoke("admin_route_smoke.cjs")


def test_sidebar():
    assert "PASS" in run_smoke("admin_sidebar_smoke.cjs")


IDS = ["overview-btn", "all-btn", "players-btn", "sugg-btn", "domain-btn", "news-btn", "logout-btn", "home-btn", "add-btn", "install-app",
       "server-list", "docker-off", "update-banner", "detail", "empty", "main"]


def test_index_html_frame():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for i in IDS:
        assert f'id="{i}"' in html, i
    assert 'class="topbar"' not in html
    assert html.index("/static/style.css") < html.index("/static/admin.css")
    assert html.index("/static/admin-shell.js") < html.index("/static/app.js")
    assert (STATIC / "admin.css").exists()


def test_nav():
    assert "PASS" in run_smoke("admin_nav_smoke.cjs")


def test_home():
    assert "PASS" in run_smoke("admin_home_smoke.cjs")


def test_tabs():
    assert "PASS" in run_smoke("admin_tabs_smoke.cjs")


def test_backups_links_to_its_schedule_section():
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    body = app[app.index("async function tabBackups"):app.index("function checkLines")]
    assert "When backups run" in body and "/settings/backups" in body


def test_content_parts_show_a_back_link():
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'id="tab-head"' in app and "Back to Content" in app


def test_bar():
    assert "PASS" in run_smoke("admin_bar_smoke.cjs")


def test_console_poll_does_not_stop_because_the_tab_is_not_console():
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    body = app[app.index("function tabConsole("):app.index("function tabTasks(")]
    assert "function tabConsole(host" in app
    assert 'S.tab !== "console") clearInterval' not in body          # the old stop condition
    assert "S.drawerOpen" in body


def test_the_bar_replaces_the_pending_banner_and_the_in_page_save_bar():
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'id="m-bar"' in app and "saveAreaHtml(" in app
    assert "banner warn" not in app[app.index("function renderPending("):app.index("async function showPreflightNote")]
    page = app[app.index("function settingsDraftSection("):app.index("function settingsPicture(")]
    assert 'id="save-bar"' not in page


NEW_FILES = ["admin-shell.js", "admin-home.js", "admin-settings.js", "admin.css"]


def test_new_files_are_served_to_admins_and_not_on_the_player_port(admin):
    from fastapi.testclient import TestClient
    from mudhut.main import player_only
    pub = TestClient(player_only(admin.app), headers={"X-Mudhut": "1"})
    for name in NEW_FILES:
        assert admin.c.get(f"/static/{name}").status_code == 200, name
        assert pub.get(f"/static/{name}").status_code == 404, name


def test_admin_css_keeps_corners_small_and_never_uses_faint_text():
    import re
    css = (STATIC / "admin.css").read_text(encoding="utf-8")
    for m in re.finditer(r"border-radius:\s*([^;}]+)", css):
        for v in m.group(1).split():
            if v.endswith("px"):
                assert float(v[:-2]) <= 6, m.group(0)
            elif v.endswith("%"):
                assert v == "50%", m.group(0)
    assert not re.search(r"(?<![-\w])color:\s*var\(--faint\)", css)


def test_release_has_a_matching_whats_new_entry():
    import re
    from mudhut import __version__
    init = (TESTS.parent / "mudhut" / "__init__.py").read_text(encoding="utf-8")
    assert f'__version__ = "{__version__}"' in init
    log = (STATIC / "changelog.js").read_text(encoding="utf-8")
    assert re.search(r'const CHANGELOG = \[\s*\{version: "' + re.escape(__version__) + '"', log)


def test_apply_route():
    assert "PASS" in run_smoke("admin_apply_smoke.cjs")


def test_load_detail():
    assert "PASS" in run_smoke("admin_load_smoke.cjs")


def test_people_page():
    assert "PASS" in run_smoke("admin_people_smoke.cjs")
