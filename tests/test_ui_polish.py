"""Small guards for the look-and-feel pass: no layout overflow sources, plain wording, the player pages keep their place."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "mudhut" / "static"


def node(script, target):
    exe = shutil.which("node")
    if not exe:
        pytest.skip("Optional Node UI smoke runner is not installed")
    r = subprocess.run([exe, str(ROOT / "tests" / script), str(STATIC / target)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stdout + r.stderr


def test_visually_hidden_inputs_are_anchored_so_they_cannot_widen_the_page():
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    assert re.search(r"\.wq-size \{ position:relative;", css)
    assert re.search(r"\.wq-size input \{ position:absolute; top:0; left:0;", css)


def test_nothing_is_set_heavier_than_bold():
    for name in ("style.css", "play.css"):
        css = (STATIC / name).read_text(encoding="utf-8")
        assert not re.search(r"font-weight:\s*(?:8|9)\d\d", css), name


@pytest.mark.parametrize("name", ["app.js", "play.js", "index.html", "play.html"])
def test_the_pages_use_plain_wording(name):
    text = (STATIC / name).read_text(encoding="utf-8")
    for slang in ("the boys", "The gang", "be the first!", "jump in", "Welcome to your Mudhut"):
        assert slang not in text, (name, slang)


def test_join_steps_cannot_be_pushed_wider_than_the_screen():
    """A long pack link or address in the steps must shrink inside its column instead of widening the page."""
    css = (Path(__file__).parent.parent / "mudhut" / "static" / "play.css").read_text(encoding="utf-8")
    assert ".st-body { display: grid; grid-template-columns: minmax(0, 1fr) 360px;" in css
    assert ".aw-way ol li { overflow-wrap: anywhere; }" in css and ".st-addr .mono { padding: 10px 16px; font-size: 1.05rem; overflow-wrap: anywhere; min-width: 0; }" in css


def test_overview_dashboard_smoke():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/overview_ui_smoke.cjs"), str(root / "mudhut/static/app.js")], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr


def test_phone_tabs_are_one_swipeable_row():
    css = (Path(__file__).resolve().parent.parent / "mudhut/static/style.css").read_text(encoding="utf-8")
    assert "@media (max-width: 640px) {\n  .tabs { flex-wrap: nowrap; overflow-x: auto;" in css.replace("\r\n", "\n")


def test_shader_support_smoke():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/shader_ui_smoke.cjs"), str(root / "mudhut/static/app.js")], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr


def test_console_tab_smoke():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/console_ui_smoke.cjs"), str(root / "mudhut/static/app.js")], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr


def test_action_rows_in_cards_do_not_stick_but_the_settings_save_bar_does():
    css = (Path(__file__).resolve().parent.parent / "mudhut/static/style.css").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert ".card .form-actions { position: static;" in css
    assert "position: sticky; bottom: 0" in next(l for l in css.splitlines() if l.startswith(".form-actions"))      # Settings keeps it


def test_backups_table_becomes_cards_on_a_phone():
    root = Path(__file__).resolve().parent.parent / "mudhut/static"
    assert 'class="table stack"><thead><tr><th>When</th>' in (root / "app.js").read_text(encoding="utf-8")
    css = (root / "style.css").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert ".table.stack thead { display: none; }" in css and ".table.stack td.row-actions { grid-column: 1 / -1;" in css


import pytest as _pytest


@_pytest.mark.parametrize("smoke", ["gamerules_ui_smoke", "push_ui_smoke", "swap_ui_smoke"])
def test_more_ui_smokes(smoke):
    node = shutil.which("node")
    if not node:
        _pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / f"tests/{smoke}.cjs"), str(root / "mudhut/static/app.js")], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr


def test_player_header_shrinks_on_a_phone():
    root = Path(__file__).resolve().parent.parent / "mudhut/static"
    css = (root / "play.css").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert "@media (max-width: 520px) { .x-top .hide-sm, .a-me .hide-sm { display: none; } }" in css
    assert "white-space: nowrap" in css.split(".a-me b {")[1].split("}")[0]
    js = (root / "play-shell.js").read_text(encoding="utf-8")
    assert '<span class="hide-sm">Account</span>' in js and '<div class="b-text">${icon("users")}' in js          # the account label shrinks away; the preview note keeps its icon beside the text
    assert 'Install<span class="hide-sm"> app</span>' in (root / "play.html").read_text(encoding="utf-8")


def test_health_and_stats_summaries_smoke():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/health_stats_smoke.cjs"), str(root / "mudhut/static/app.js")], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr

def test_access_summary_and_world_state_text():
    root = Path(__file__).resolve().parents[1] / "mudhut" / "static"
    assert ".au-summary" in (root / "style.css").read_text(encoding="utf-8")
    assert 'draft: "Not started"' in (root / "world-quick.js").read_text(encoding="utf-8")

def test_home_shows_servers_before_host_charts():
    root = Path(__file__).resolve().parents[1] / "mudhut" / "static"
    home = (root / "admin-home.js").read_text(encoding="utf-8")
    assert home.index("${homeServersHtml(") < home.index("${v.shell}")   # the servers table comes before the host charts
    assert "if(h.latest){" in (root / "dashboard.js").read_text(encoding="utf-8")
    assert ".jump button { border-radius: 99px; border: 1px solid" in (root / "style.css").read_text(encoding="utf-8")

def test_history_tab_smoke():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/history_ui_smoke.cjs"), str(root / "mudhut/static/app.js")], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr

def test_mod_list_tools_and_tab_row():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/modtools_ui_smoke.cjs"), str(root / "mudhut/static/app.js")], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr
    css = (root / "mudhut/static/style.css").read_text(encoding="utf-8")
    assert "@media (min-width: 1440px) { .tabs { flex-wrap: nowrap; } }" in css     # below this the twelve tabs wrap instead of being cut off
    assert ".mod-list li[hidden] { display: none; }" in css

def test_compose_copy_and_empty_player_stats():
    root = Path(__file__).resolve().parent.parent / "mudhut" / "static"
    app = (root / "app.js").read_text(encoding="utf-8")
    assert 'id="yaml-copy"' in app and "navigator.clipboard.writeText($(\"#yaml\").textContent)" in app
    play = (root / "play.js").read_text(encoding="utf-8")
    assert "Nothing recorded yet. Numbers show up here" in play and "!data.totals.players" in play

def test_update_preview_smoke():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/update_preview_smoke.cjs"), str(root / "mudhut/static/app.js")], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr

def test_extras_smoke():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/extras_ui_smoke.cjs"), str(root / "mudhut/static/app.js"), str(root / "mudhut/static/play.js")],
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr

def test_player_page_smoke():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/player_page_smoke.cjs"), str(root / "mudhut/static/play.js"), str(root / "mudhut/static/app.js"), str(root / "mudhut/static/play.html")],
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr


def test_player_home_smoke():
    node("play_home_smoke.cjs", "play.js")


def test_world_page_keeps_scroll_on_refresh():
    node("world_page_smoke.cjs", "play.js")


def test_setup_page_smoke():
    node("setup_page_smoke.cjs", "play.js")


def test_personal_extras_page_smoke():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run([node, str(root / "tests/personal_extras_ui_smoke.cjs")], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stdout + r.stderr
