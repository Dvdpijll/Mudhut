"""0.52.0 server Settings: one section at a time, drafts collect in the bar. Behaviour is in admin_settings_smoke.cjs."""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "mudhut" / "static"
JS = (STATIC / "app.js").read_text(encoding="utf-8").replace("\r\n", "\n")
SET = (STATIC / "admin-settings.js").read_text(encoding="utf-8")
CSS = (STATIC / "admin.css").read_text(encoding="utf-8")


def test_settings_smoke():
    from test_admin_redesign import run_smoke
    assert "PASS" in run_smoke("admin_settings_smoke.cjs")


def test_every_fields_title_maps_to_exactly_one_draft_section():
    titles = re.findall(r'^  \["(\w[\w ]*)", \[$', JS[JS.index("const FIELDS = ["):JS.index("const CUSTOM_MEMORY_HINT")], re.M)
    assert titles == ["Server", "Version", "Resources", "Gameplay", "Player page", "Access", "Backups", "Advanced"]
    mapping = re.search(r"const SECTION_FIELDS = \{(.*?)\};", SET, re.S).group(1)
    assert sorted(re.findall(r'"([A-Z][\w ]*)"', mapping)) == sorted(titles)
    drafts = re.findall(r'\["(\w+)", "[^"]+", "[^"]+", "draft"\]', SET)
    assert len(drafts) == 8 and sorted(re.findall(r"(\w+): \"", mapping)) == sorted(drafts)


def test_sections_say_how_they_save():
    assert "Saves straight away" in JS and "Changes collect in the bar below" in JS


def test_read_form_uses_the_shared_coercion():
    body = JS[JS.index("function readForm("):JS.index("// ---- time zones")]
    assert "coerceField(" in body
    assert 'split("\\n")' not in body        # the env-parsing loop moved out


def test_a_draft_is_not_cleared_by_redrawing_the_page():
    page = JS[JS.index("function tabSettings("):JS.index("async function tabPeople(")]
    assert "Drafts.raw(" in page and "Drafts.edit(" in page
    assert "S.unsaved = null" not in page


def test_the_phone_gets_a_select_not_a_list():
    assert "@media (max-width: 760px)" in CSS and ".m-secsel" in CSS
