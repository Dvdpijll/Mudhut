from pathlib import Path
import re


def test_only_the_tag_release_workflow_publishes():
    """Publishing to a registry or creating a GitHub release happens only in release.yml, and only on a v* tag."""
    root = Path(__file__).parents[1]
    for workflow in (root / ".github" / "workflows").glob("*.yml"):
        text = workflow.read_text(encoding="utf-8")
        publishes = re.search(r"^\s*push:\s*true\s*$", text, re.M) or "gh release create" in text
        if workflow.name != "release.yml":
            assert not publishes, workflow.name
            continue
        assert re.search(r'tags:\s*\["v\*"\]', text), "release.yml must only run on v* tags"
        assert not re.search(r"^\s*branches:", text, re.M), "release.yml must not run on branch pushes"
