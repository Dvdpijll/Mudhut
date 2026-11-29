import shutil,subprocess
from pathlib import Path
import pytest


def test_access_ui_node_dom_smoke():
    node=shutil.which('node')
    if not node:pytest.skip('Optional Node UI smoke runner is not installed')
    root=Path(__file__).resolve().parents[1]
    p=subprocess.run([node,str(root/'tests/access_ui_smoke.cjs'),str(root/'mudhut/static/access-ui.js'),str(root/'mudhut/static/app.js')],capture_output=True,text=True,timeout=20)
    assert p.returncode==0,p.stdout+p.stderr
