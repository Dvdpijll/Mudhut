"""Fetch one official, versioned amd64 Compose asset and verify it before use."""
import hashlib
from pathlib import Path
import urllib.request

URL = "https://github.com/docker/compose/releases/download/v5.7.1/docker-compose-linux-x86_64"
SHA256 = "af426722a8af5de812fcee30cc1c39f0639f5f723cbadefb25e5d4db054064cf"
with urllib.request.urlopen(URL, timeout=120) as response:
    data = response.read(100 * 1024 * 1024 + 1)
if len(data) > 100 * 1024 * 1024 or hashlib.sha256(data).hexdigest() != SHA256:
    raise RuntimeError("Compose release checksum mismatch")
destination = Path("/build/docker-compose")
destination.write_bytes(data)
destination.chmod(0o755)
