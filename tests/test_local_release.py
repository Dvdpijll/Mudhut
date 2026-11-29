from pathlib import Path
import re


def test_local_candidate_has_no_automatic_registry_or_release_publication():
    root = Path(__file__).parents[1]
    for workflow in (root / ".github" / "workflows").glob("*.yml"):
        text = workflow.read_text(encoding="utf-8")
        assert not re.search(r"^\s*push:\s*true\s*$", text, re.M), workflow.name
        assert "gh release create" not in text, workflow.name
