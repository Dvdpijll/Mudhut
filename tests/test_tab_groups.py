"""0.52.0: the server page has six flat tabs (no sub-tab row); the old tab keys still all exist so every
"go to Health" style jump keeps working. The routes and tab bar are exercised in admin_route_smoke / admin_tabs_smoke."""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "mudhut" / "static"
JS = (STATIC / "app.js").read_text(encoding="utf-8").replace("\r\n", "\n")
SHELL = (STATIC / "admin-shell.js").read_text(encoding="utf-8")


def _block(name):
    return re.search(rf"const {name} = \[(.*?)\];\n", JS, re.S).group(1)


def test_sub_tab_row_is_gone():
    assert "TAB_GROUPS" not in JS
    assert "subtabs" not in JS and "subtabs" not in SHELL
    assert "tabNav" not in JS


def test_leave_guard_no_longer_lists_tab_buttons():
    sel = re.search(r'const LEAVE_SEL = "([^"]*)"', JS).group(1)
    assert "#detail .tabs button" not in sel and "#detail .subtabs button" not in sel


def test_every_old_key_still_exists_and_maps_to_a_tab():
    keys = re.findall(r'\["(\w+)", "', _block("TABS"))
    assert len(keys) == 15
    mod = re.search(r"const MOD_TABS = \{(.*?)\};", JS, re.S).group(1)
    for k in keys:
        assert re.search(rf"\b{k}:", mod), k           # moderators keep every key
        assert re.search(rf"\b{k}: \"", SHELL.split("const TOP_OF")[1].split("};")[0]), k


def test_six_tops_in_order():
    assert 'const TOP_TABS = ["overview", "console", "players", "backups", "content", "settings"]' in SHELL
