import shutil
import subprocess
from pathlib import Path

import pytest


def test_requests_sidebar_navigation_and_account_only_player_sheet():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is not installed")
    runner = Path(__file__).with_name("flow_regression_smoke.cjs")
    result = subprocess.run([node, str(runner)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
