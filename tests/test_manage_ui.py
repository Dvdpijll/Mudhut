import shutil
import subprocess
from pathlib import Path

import pytest


def test_manage_panel_ui_smoke():
    node = shutil.which('node')
    if not node:
        pytest.skip('Optional Node UI smoke runner is not installed')
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([node, str(root / 'tests/manage_ui_smoke.cjs'), str(root / 'mudhut/static/play.js')], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
