"""Assemble a local amd64 release bundle from an already built Docker image archive."""
import argparse
import hashlib
import json
import re
import shutil
import tarfile
from pathlib import Path


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--router-archive", type=Path,
                        help="Include the pinned amd64 router for a supplied-files-only fresh install")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    version = __import__("re").search(r'__version__ = "([^"]+)"', (root / "mudhut" / "__init__.py").read_text())[1]
    with tarfile.open(args.archive) as archive:
        manifests = json.load(archive.extractfile("manifest.json"))
        if len(manifests) != 1:
            raise ValueError("Supply an archive containing exactly one candidate image")
        config_bytes = archive.extractfile(manifests[0]["Config"]).read()
        config = json.loads(config_bytes)
        if config.get("architecture") != "amd64" or config.get("os") != "linux":
            raise ValueError("Only Linux/amd64 is supported by this candidate")
        labels = config.get("config", {}).get("Labels", {})
        if labels.get("org.opencontainers.image.version") != version:
            raise ValueError("Archive image version does not match the source version")
        if labels.get("org.opencontainers.image.revision") != args.revision:
            raise ValueError("Archive image revision does not match the selected source commit")
        image = "sha256:" + hashlib.sha256(config_bytes).hexdigest()
    args.output.mkdir(parents=True, exist_ok=False)
    files = ["install.sh", "scripts/install.py", "docker-compose.hub.yml", "LICENSE", "requirements.lock", "SECURITY.md",
             "docs/install-release.md", "docs/outbound-policy.md", "docs/image-security.md", "docs/router-wake.md",
             "scripts/live_cutover.py", "scripts/shadow_mudhut_rc.ps1", "docs/live-cutover.md"]
    for name in files:
        target = args.output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, target)
    router = {}
    if args.router_archive:
        compose_file = args.output / 'docker-compose.hub.yml'
        text = compose_file.read_text(encoding='utf-8')
        reference = re.search(r'itzg/mc-router@sha256:[a-f0-9]{64}', text)[0]
        with tarfile.open(args.router_archive) as archive:
            manifests = json.load(archive.extractfile('manifest.json'))
            if len(manifests) != 1:
                raise ValueError('Supply one Linux/amd64 router image')
            config_bytes = archive.extractfile(manifests[0]['Config']).read()
            config = json.loads(config_bytes)
            index = json.load(archive.extractfile('index.json'))
            if (config.get('os') != 'linux' or config.get('architecture') != 'amd64' or
                config.get('config', {}).get('Labels', {}).get('org.opencontainers.image.version') != '1.56.1' or
                reference.split('@')[1] not in [m['digest'] for m in index.get('manifests', [])]):
                raise ValueError('Router archive does not match the reviewed amd64 release/pin')
            image_id = 'sha256:' + hashlib.sha256(config_bytes).hexdigest()
        shutil.copyfile(args.router_archive, args.output / 'router-image.tar')
        files.append('router-image.tar')
        compose_file.write_text(text.replace(reference, image_id), encoding='utf-8')
        router = {'router_image': image_id, 'router_reference': reference}
    shutil.copyfile(args.archive, args.output / "mudhut-image.tar")
    files.append("mudhut-image.tar")
    manifest = {"version": version, "revision": args.revision, "platform": "linux/amd64", "image": image,
                **router, "files": {name: digest(args.output / name) for name in files}}
    (args.output / "release.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in manifest.items() if k != "files"}, indent=2))


if __name__ == "__main__":
    main()
