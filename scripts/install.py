"""Local release-bundle installer. Requires Linux, Python 3, Docker and Compose.

Never downloads mutable scripts, never replaces Compose during an update, and
never operates generated game-server Compose projects.
"""
import argparse
import hashlib
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
from pathlib import Path, PurePosixPath

UPDATE_POLICY_GUIDANCE = (
    "Outbound policy upgrade: public HTTPS is required by default. Existing LAN Ollama or ntfy integrations may be refused. "
    "Review the admin upgrade notice and set MUDHUT_OUTBOUND_ALLOWLIST to the exact trusted origins in the Mudhut container environment. "
    "An .env alone does not pass this setting unless existing Compose maps it. Edit that environment mapping explicitly, preserve your ports, "
    "then recreate only Mudhut. The installer never rewrites your Compose or silently allows an origin."
)
ALPHA_SUPPORT_GUIDANCE = (
    'Alpha support: CurseForge pack installation is UNTESTED without a supplied test API key. '
    'Missing-key requests report how to configure an API key; they are not proof of an install. '
    'Real Minecraft client join/identity, production TLS/DNS, SMTP and browser push delivery remain owner tests.'
)


def env_quote(value):
    value = str(value)
    if any(c in value for c in "\r\n\0\\") or any(ord(c) < 32 for c in value):
        raise ValueError("Environment values cannot contain control characters or backslashes")
    return "'" + value.replace("'", "\\'") + "'"


def env_unquote(value):
    value = value.strip()
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1].replace("\\'", "'")
    if any(c in value for c in "\r\n\0"):
        raise ValueError("Invalid environment value")
    return value


def read_env(path):
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            raise ValueError("Invalid .env key")
        values[key] = env_unquote(value)
    return values


def atomic_write(path, data):
    fd, name = tempfile.mkstemp(prefix=".mudhut-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data if isinstance(data, bytes) else data.encode("utf-8"))
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def replace_image(path, image):
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
        raise ValueError("Release image must be an immutable local image ID")
    lines = path.read_text(encoding="utf-8").splitlines()
    if sum(line.startswith("MUDHUT_IMAGE=") for line in lines) != 1:
        raise ValueError("Expected exactly one MUDHUT_IMAGE in .env")
    atomic_write(path, "\n".join("MUDHUT_IMAGE=" + env_quote(image) if line.startswith("MUDHUT_IMAGE=") else line
                                 for line in lines) + "\n")


def validate_settings(values):
    paths = [Path(values[key]).expanduser() for key in ("MUDHUT_DIR", "SERVERS_ROOT", "BACKUPS_ROOT")]
    for path in paths:
        env_quote(str(path))
        if not path.is_absolute() or path == Path(path.anchor) or path.is_symlink():
            raise ValueError("Use separate absolute directories, not filesystem roots or symlinks")
    resolved = [p.resolve() for p in paths]
    for name in ("data", "stacks", "recovery"):
        child = paths[0] / name
        if child.is_symlink() or not child.resolve().is_relative_to(resolved[0]):
            raise ValueError("Private state and recovery directories must not be symlinks")
    for i, path in enumerate(resolved):
        if any(path == other or path in other.parents or other in path.parents for other in resolved[i + 1:]):
            raise ValueError("App, world and backup directories must be separate and non-overlapping")
    ports = []
    for key in ("MUDHUT_PORT", "PLAYER_PORT", "GAME_PORT"):
        text = str(values.get(key, {"MUDHUT_PORT": "8080", "PLAYER_PORT": "8081", "GAME_PORT": "25565"}[key]))
        if not text.isdecimal() or not 1 <= int(text) <= 65535:
            raise ValueError("Ports must be integers from 1 to 65535")
        ports.append(int(text))
    if len(set(ports)) != len(ports):
        raise ValueError("Admin, player and game ports must be different")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", values.get("MUDHUT_PROJECT", "mudhut")):
        raise ValueError("Invalid Compose project name")
    for key in ("ADMIN_BIND", "PLAYER_BIND", "GAME_BIND"):
        ipaddress.ip_address(values.get(key, "0.0.0.0" if key == "GAME_BIND" else "127.0.0.1"))
    if values.get("SECURE_COOKIES", "false") not in ("true", "false"):
        raise ValueError("SECURE_COOKIES must be true or false")
    for value in values.values():
        env_quote(value)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_bundle(bundle):
    manifest = json.loads((bundle / "release.json").read_text(encoding="utf-8"))
    if manifest.get("platform") != "linux/amd64" or not re.fullmatch(r"sha256:[a-f0-9]{64}", manifest.get("image", "")):
        raise ValueError("Invalid or unsupported release manifest")
    files = manifest.get("files", {})
    if manifest.get('router_image'):
        if ('router-image.tar' not in files or not re.fullmatch(r'sha256:[a-f0-9]{64}', manifest['router_image']) or
            not re.fullmatch(r'itzg/mc-router@sha256:[a-f0-9]{64}', manifest.get('router_reference',''))):
            raise ValueError('Invalid supplied router identity')
    for required in ("mudhut-image.tar", "docker-compose.hub.yml", "install.sh", "scripts/install.py"):
        if required not in files:
            raise ValueError("Incomplete release bundle")
    for name, digest in files.items():
        rel = PurePosixPath(name)
        path = bundle / name
        if rel.is_absolute() or ".." in rel.parts or "\\" in name or path.is_symlink() or not path.is_file():
            raise ValueError("Invalid release file path")
        if not re.fullmatch(r"[a-f0-9]{64}", digest) or sha256(path) != digest:
            raise ValueError("Release file checksum mismatch: " + name)
    return manifest


class Docker:
    def __init__(self, directory):
        self.directory = directory

    def __call__(self, args):
        environment = os.environ.copy()
        env_path = self.directory / ".env"
        if env_path.exists():
            environment.update(read_env(env_path))
        result = subprocess.run(["docker", *args], cwd=self.directory, env=environment,
                                capture_output=True, text=True, timeout=900)
        if result.returncode:
            raise RuntimeError("Docker command failed: " + " ".join(args[:3]) + "; inspect Docker logs locally")
        return result.stdout.strip()


def wait_healthy(docker, timeout=180):
    end = time.monotonic() + timeout
    while True:
        ids = docker(["compose", "ps", "-a", "-q", "mudhut"]).split()
        if len(ids) == 1:
            item = json.loads(docker(["inspect", ids[0]]))[0]
            state = item.get("State", {})
            if state.get("Status") == "running" and state.get("Health", {}).get("Status") == "healthy":
                return
            if state.get("Status") in ("dead", "exited"):
                raise RuntimeError("Mudhut exited before becoming healthy")
        if time.monotonic() >= end:
            raise RuntimeError("Mudhut did not become healthy before the timeout")
        time.sleep(1)


def snapshot(directory, docker, *, restart=True):
    """App-only stop: captures DB/WAL, keys, settings, stacks, Compose and environment together."""
    ids = docker(["compose", "ps", "-a", "-q", "mudhut"]).split()
    if len(ids) != 1:
        raise RuntimeError("Expected one Mudhut container for the selected project")
    inspected = json.loads(docker(["inspect", ids[0]]))[0]
    image = inspected["Image"]
    running = inspected["State"]["Status"] == "running"
    recovery = directory / "recovery"
    if recovery.is_symlink():
        raise ValueError("Recovery directory must not be a symlink")
    recovery.mkdir(mode=0o700, exist_ok=True)
    recovery.chmod(0o700)
    target = recovery / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + uuid.uuid4().hex[:12])
    target.mkdir(mode=0o700)
    completed = False
    try:
        if running:
            docker(["compose", "stop", "mudhut"])
        archive = target / "state.tar.gz"
        with archive.open("xb") as out:
            os.chmod(archive, 0o600)
            with tarfile.open(fileobj=out, mode="w:gz") as tar:
                for name in ("data", "stacks", ".env", "docker-compose.yml", "release.json"):
                    path = directory / name
                    if path.exists():
                        tar.add(path, arcname=name)
        atomic_write(target / "snapshot.json", json.dumps({"image": image, "sha256": sha256(archive),
                     "project": read_env(directory / ".env").get("MUDHUT_PROJECT", "mudhut")}, indent=2))
        completed = True
        return target
    finally:
        if running and (restart or not completed):
            docker(["compose", "up", "-d", "--no-deps", "mudhut"])


def restore_snapshot(directory, docker, source):
    info = json.loads((source / "snapshot.json").read_text(encoding="utf-8"))
    if info["project"] != read_env(directory / ".env").get("MUDHUT_PROJECT", "mudhut"):
        raise ValueError("Snapshot belongs to a different Compose project")
    archive = source / "state.tar.gz"
    if sha256(archive) != info["sha256"]:
        raise ValueError("Snapshot checksum mismatch")
    docker(["image", "inspect", info["image"]])  # fail before changing state if the old image is unavailable
    with tempfile.TemporaryDirectory(prefix=".restore-", dir=directory) as tmp:
        stage = Path(tmp)
        with tarfile.open(archive) as tar:
            members = tar.getmembers()
            if len(members) > 200000 or sum(m.size for m in members) > 16 * 1024**3:
                raise ValueError("Snapshot exceeds restore limits")
            for member in members:
                path = PurePosixPath(member.name)
                if (path.is_absolute() or ".." in path.parts or "\\" in member.name or
                    path.parts[0] not in ("data", "stacks", ".env", "docker-compose.yml", "release.json") or
                    not (member.isfile() or member.isdir())):
                    raise ValueError("Unsafe snapshot entry")
            tar.extractall(stage, members=members, numeric_owner=True, filter="fully_trusted")
        if not (stage / "data" / "mudhut.db").is_file() or not (stage / "data" / "session.key").is_file():
            raise ValueError("Snapshot lacks database or session key")
        recovery = directory / "recovery"
        if recovery.is_symlink():
            raise ValueError("Recovery directory must not be a symlink")
        recovery.mkdir(mode=0o700, exist_ok=True)
        docker(["compose", "stop", "mudhut"])
        quarantine = directory / "recovery" / ("before-restore-" + uuid.uuid4().hex)
        quarantine.mkdir(mode=0o700)
        changed = []
        try:
            for name in ("data", "stacks", ".env", "docker-compose.yml", "release.json"):
                if (directory / name).exists():
                    os.replace(directory / name, quarantine / name)
                changed.append(name)
                if (stage / name).exists():
                    os.replace(stage / name, directory / name)
            replace_image(directory / ".env", info["image"])
            docker(["compose", "up", "-d", "--no-deps", "mudhut"])
            wait_healthy(docker)
        except BaseException:
            # Never replace DB files while the unhealthy restored app may still have them open.
            docker(["compose", "stop", "mudhut"])
            for name in reversed(changed):
                if (directory / name).exists():
                    os.replace(directory / name, stage / name)
                if (quarantine / name).exists():
                    os.replace(quarantine / name, directory / name)
            docker(["compose", "up", "-d", "--no-deps", "mudhut"])
            raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("install", "update", "backup", "rollback"))
    parser.add_argument("--bundle", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--directory", type=Path, default=Path(os.environ.get("MUDHUT_DIR", "/opt/mudhut")))
    parser.add_argument("--snapshot", type=Path)
    args = parser.parse_args(argv)
    if sys.version_info < (3, 12):
        raise ValueError("The release-bundle installer requires Python 3.12 or newer")
    if sys.platform != "linux" or os.uname().machine not in ("x86_64", "amd64"):
        raise ValueError("This local candidate installer supports Linux/amd64 only")
    directory = args.directory.absolute()
    print("WARNING: Docker socket access gives Mudhut and its router host-level authority. Use a dedicated host/VM.")
    if args.operation in ('install', 'update'):
        print(ALPHA_SUPPORT_GUIDANCE)
    if args.operation == "install":
        defaults = {"SERVERS_ROOT": "/srv/minecraft/servers", "BACKUPS_ROOT": "/srv/minecraft/backups",
                    "MUDHUT_PORT": "8080", "PLAYER_PORT": "8081", "GAME_PORT": "25565", "ADMIN_BIND": "127.0.0.1",
                    "PLAYER_BIND": "127.0.0.1", "GAME_BIND": "0.0.0.0", "MUDHUT_PROJECT": "mudhut", "TZ": "UTC",
                    "SECURE_COOKIES": "false", "SLEEP_AFTER": "15m", "MUDHUT_OUTBOUND_ALLOWLIST": ""}
        values = {key: os.environ.get(key, value) for key, value in defaults.items()}
        values["MUDHUT_DIR"] = str(directory)
        validate_settings(values)
        if (directory / ".env").exists() or (directory / "docker-compose.yml").exists():
            raise ValueError("Existing installation found; use update explicitly")
        manifest = verify_bundle(args.bundle)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        docker = Docker(directory)
        docker(["info"])
        docker(["compose", "version"])
        docker(["load", "--input", str((args.bundle / "mudhut-image.tar").resolve())])
        docker(["image", "inspect", manifest["image"]])
        router_reference = None
        if manifest.get('router_image'):
            docker(['load', '--input', str((args.bundle / 'router-image.tar').resolve())])
            try:
                docker(['image','inspect',manifest['router_image']])
                router_reference = manifest['router_image']
            except RuntimeError:
                docker(['image','inspect',manifest['router_reference']])
                router_reference = manifest['router_reference']
        for key in ("SERVERS_ROOT", "BACKUPS_ROOT"):
            Path(values[key]).mkdir(parents=True, exist_ok=True)  # never chmod existing game/backup folders
        for name in ("data", "stacks"):
            (directory / name).mkdir(mode=0o700, exist_ok=True)
        values["MUDHUT_IMAGE"] = manifest["image"]
        atomic_write(directory / ".env", "\n".join(key + "=" + env_quote(value) for key, value in values.items()) + "\n")
        compose_text = (args.bundle / 'docker-compose.hub.yml').read_text(encoding='utf-8')
        if router_reference:
            compose_text = compose_text.replace(manifest['router_image'], router_reference)
        atomic_write(directory / "docker-compose.yml", compose_text)
        atomic_write(directory / "release.json", json.dumps(manifest, indent=2))
        docker(["compose", "config", "--quiet"])
        docker(["compose", "up", "-d", *(['--pull','never'] if router_reference else [])])
        wait_healthy(docker)
        routers = docker(["compose", "ps", "-q", "router"]).split()
        if len(routers) != 1 or json.loads(docker(["inspect", routers[0]]))[0]["State"]["Status"] != "running":
            raise RuntimeError("Router is not running")
        print("Installation healthy. Admin: http://127.0.0.1:" + values["MUDHUT_PORT"])
        print("Read the setup code locally from " + str(directory / "data" / "setup-code"))
    else:
        if not (directory / ".env").is_file() or not (directory / "docker-compose.yml").is_file():
            raise ValueError("No installation at the selected directory")
        values = read_env(directory / ".env")
        values["MUDHUT_DIR"] = str(directory)
        validate_settings(values)
        docker = Docker(directory)
        if args.operation == "rollback":
            if args.snapshot is None:
                raise ValueError("rollback needs --snapshot")
            restore_snapshot(directory, docker, args.snapshot.resolve())
            print("Rollback healthy. Worlds and router were not restarted by the installer.")
        elif args.operation == "backup":
            result = snapshot(directory, docker)
            wait_healthy(docker)
            print("State backup complete; Mudhut healthy: " + str(result))
        else:
            print(UPDATE_POLICY_GUIDANCE)
            manifest = verify_bundle(args.bundle)
            docker(["load", "--input", str((args.bundle / "mudhut-image.tar").resolve())])
            docker(["image", "inspect", manifest["image"]])
            saved = snapshot(directory, docker, restart=False)
            replace_image(directory / ".env", manifest["image"])
            docker(["compose", "up", "-d", "--no-deps", "mudhut"])
            wait_healthy(docker)
            atomic_write(directory / "release.json", json.dumps(manifest, indent=2))
            print("Update healthy. Existing Compose preserved. Recovery snapshot: " + str(saved))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
        print("Stopped: " + str(error), file=sys.stderr)
        sys.exit(1)
