"""Release build inputs must be bounded, immutable and hash-locked."""
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_build_inputs_are_explicit_and_immutable():
    dockerfile = (ROOT / "Dockerfile").read_text()
    images = re.findall(r"^FROM\s+(\S+)", dockerfile, re.M)
    assert images and all(image == 'scratch' or re.search(r"@sha256:[a-f0-9]{64}$", image) for image in images)
    assert "--require-hashes" in dockerfile
    assert "pip uninstall" in dockerfile and "ensurepip" in dockerfile
    assert "zlib1g" in dockerfile
    assert "COPY LICENSE" in dockerfile and "licenses" in dockerfile
    assert 'apt-get purge' in dockerfile and 'perl-base' in dockerfile and 'util-linux' in dockerfile
    assert 'apt-get upgrade' in dockerfile
    assert all(':' not in image.split('@')[0] for image in images)  # immutable digest, version documented separately
    lines = (ROOT / ".dockerignore").read_text().splitlines()
    assert next(line for line in lines if line and not line.startswith("#")) == "**"


def test_runtime_lock_contains_only_exact_versions_with_hashes():
    lock = (ROOT / "requirements.lock").read_text()
    entries = [line for line in lock.splitlines() if line and not line.startswith("#")]
    assert len(entries) > 20
    for line in entries:
        assert re.fullmatch(r"[A-Za-z0-9_.-]+==[^\s;]+ --hash=sha256:[a-f0-9]{64}", line), line
        assert not line.lower().startswith(("pip==", "setuptools==", "wheel=="))
