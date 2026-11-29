import shutil
import subprocess
from pathlib import Path

import pytest


def test_player_notification_dialog_states():
    node=shutil.which('node')
    if not node:pytest.skip('Node is not installed')
    result=subprocess.run([node,str(Path(__file__).with_name('player_push_smoke.cjs'))],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stdout+result.stderr
