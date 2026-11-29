"""Runtime configuration, read once from the environment.

Everything that differs between installs lives here or in the database (set by
the first-run wizard) - never in code.
"""
import os
import posixpath
from dataclasses import dataclass
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Config:
    # Mudhut's own state: SQLite database + session secret.
    data_dir: Path
    # Where generated compose files are written (one per server).
    stacks_dir: Path
    # Host path that every server's data folder must live under. Mudhut mounts
    # it at the same path so it can read server.properties etc. when importing.
    servers_root: str
    # Where world backups are written.
    backups_dir: Path
    # Docker network shared by mc-router, Mudhut and every server.
    network: str
    # False = never talk to Docker (local development and tests).
    docker_enabled: bool
    # Mark the session cookie Secure (set False only for plain-http dev).
    secure_cookies: bool
    # Run the backup scheduler and monitor threads.
    scheduler: bool = True
    # Timezone for report times (the TZ env var, e.g. Europe/London).
    tz: str = "UTC"
    internal_url: str = "http://mudhut:8080"
    # "owner/name" on GitHub whose releases tell Mudhut a newer version exists. Empty = never look.
    update_repo: str = ""


def load() -> Config:
    return Config(
        data_dir=Path(os.environ.get("MUDHUT_DATA_DIR", "/data")),
        stacks_dir=Path(os.environ.get("MUDHUT_STACKS_DIR", "/stacks")),
        servers_root=posixpath.normpath(os.environ.get("MUDHUT_SERVERS_ROOT", "/servers")),
        backups_dir=Path(os.environ.get("MUDHUT_BACKUPS_DIR", "/backups")),
        network=os.environ.get("MUDHUT_NETWORK", "mudhut"),
        docker_enabled=_bool("MUDHUT_DOCKER", True),
        secure_cookies=_bool("MUDHUT_SECURE_COOKIES", True),
        scheduler=_bool("MUDHUT_SCHEDULER", True),
        tz=os.environ.get("TZ") or "UTC",
        internal_url=os.environ.get("MUDHUT_INTERNAL_URL", "http://mudhut:8080").rstrip("/"),
        update_repo=os.environ.get("MUDHUT_UPDATE_REPO", "").strip(),
    )
