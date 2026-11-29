"""Player setup must not mix installation methods or issue duplicate downloads."""
import shutil
import subprocess
from pathlib import Path

import pytest


def test_prism_install_choices_and_download_requests():
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    result = subprocess.run([node, str(Path(__file__).with_name("prism_setup_smoke.cjs"))],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
