"""Private app state only. Never use these helpers for worlds or backup folders."""
import os
import stat
import tempfile
from pathlib import Path
from typing import Callable


def directory(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or not path.is_dir():
        raise ValueError("Private state must be a real directory, not a symlink")
    if os.name == "posix":
        path.chmod(0o700)


def file(path: Path) -> None:
    """Create without a public-readable window, or restrict an existing regular file."""
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    if path.is_symlink():
        raise ValueError("Private state files must not be symlinks")
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Private state files must be regular files with one link")
        if os.name == "posix":
            os.fchmod(fd, 0o600)
    finally:
        os.close(fd)


def load_or_create(path: Path, generate: Callable[[], bytes]) -> bytes:
    """Publish a complete secret once; another starting process retains the same key."""
    directory(path.parent)
    if not path.exists():
        fd, name = tempfile.mkstemp(prefix=".private-", dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(generate())
                out.flush()
                os.fsync(out.fileno())
            try:
                os.link(name, path)
            except FileExistsError:
                pass
        finally:
            os.unlink(name)
    file(path)
    return path.read_bytes()


def prepare(data: Path, worlds: Path, backups: Path) -> None:
    private = data.resolve()
    for other in (worlds.resolve(), backups.resolve()):
        if private == other or private in other.parents or other in private.parents:
            raise ValueError("Private state, world and backup directories must be separate")
    directory(data)
    # Explicit migration allowlist: do not recursively chmod user content.
    for name in ("mudhut.db", "mudhut.db-wal", "mudhut.db-shm", "mudhut.db-journal",
                 "session.key", "setup-code", "vapid-private.pem"):
        path = data / name
        if path.exists() or path.is_symlink():
            file(path)
