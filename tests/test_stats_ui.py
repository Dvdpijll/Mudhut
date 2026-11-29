import shutil
import subprocess
from pathlib import Path

import pytest


def test_world_and_players_ui_smoke():
    node=shutil.which('node')
    if not node:pytest.skip('Optional Node UI smoke runner is not installed')
    root=Path(__file__).resolve().parents[1]
    result=subprocess.run([node,str(root/'tests/stats_ui_smoke.cjs'),str(root/'mudhut/static/play.js')],capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stdout+result.stderr


def test_world_quick_build_ui_smoke():
    node=shutil.which('node')
    if not node:pytest.skip('Optional Node UI smoke runner is not installed')
    root=Path(__file__).resolve().parents[1]
    result=subprocess.run([node,str(root/'tests/world_quick_smoke.cjs'),str(root/'mudhut/static/world-quick.js')],capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stdout+result.stderr
