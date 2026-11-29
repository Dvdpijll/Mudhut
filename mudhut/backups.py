"""World backups: create, prune, restore.

Lessons built in from running the itzg/mc-backup sidecars:
- Pruning works from Mudhut's own records, never by matching a file extension -
  a changed extension once stranded 60 GB of backups that nothing would delete.
- Retention is explicit (last N + daily + weekly), not "everything for 7 days".
- A stopped server that hasn't run since its last backup is not backed up again.
"""
import datetime as dt
import os
import shutil
import tarfile
import time
import tempfile
import zlib
from pathlib import Path
from typing import Callable, Optional
from . import restore_staging

# Re-downloadable or throwaway - not worth backing up.
SKIP_TOP = {"logs", "crash-reports", "cache", "libraries", "versions", ".fabric", ".cache",
            "debug", "bluemap", "dynmap"}
SKIP_SUFFIX = (".jar", ".tmp", ".lock", ".mudhut-tmp", ".zip")   # a server pack zip left in the folder is not part of the server
# The itzg image's "this loader is installed" records - only true while libraries/ is there too.
LOADER_MARKERS = (".forge-manifest.json", ".neoforge-manifest.json", ".fabric-manifest.json", ".quilt-manifest.json")
PROTECTED_KINDS ={"manual", "pre-restore", "final"}  # never auto-pruned ("final" = taken on removal)


def _skip(rel: str, keep_launcher: bool = False) -> bool:
    """keep_launcher: a custom server's jars and libraries came from the admin's server pack,
    nothing re-downloads them, so they must be in the archive."""
    parts = rel.split("/")
    if ".before-" in parts[0] or parts[0].startswith(".mudhut-serverpack"):
        return True      # folders a server pack install set aside (and its scratch space): old copies, not the server
    if keep_launcher:
        if parts[0] in SKIP_TOP - {"libraries", "versions"}:
            return True
        return len(parts) == 1 and parts[0].endswith(tuple(x for x in SKIP_SUFFIX if x != ".jar"))
    if parts[0] in SKIP_TOP:
        return True
    # Top-level server jars only - mods/*.jar must be kept.
    return len(parts) == 1 and parts[0].endswith(SKIP_SUFFIX)


def folder_size(path: Path, keep_launcher: bool = False) -> int:
    total = 0
    def unreadable(error):
        raise error
    for root, dirs, files in os.walk(path, onerror=unreadable):
        rel_root = os.path.relpath(root, path).replace(os.sep, "/")
        if rel_root != "." and _skip(rel_root, keep_launcher):
            dirs[:] = []
            continue
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                raise
    return total


def create(data_path: str, dest_dir: Path, server_id: str, kind: str,
           progress: Callable[[str], None], backup_id: Optional[int] = None,
           keep_launcher: bool = False) -> tuple[Path, int]:
    src = Path(data_path)
    if not src.is_dir():
        raise FileNotFoundError(f"{data_path} not found")
    dest_dir.mkdir(parents=True, exist_ok=True)
    need = folder_size(src, keep_launcher)
    free = shutil.disk_usage(dest_dir).free
    if free < need * 0.8:  # compressed worlds are rarely under ~60% of raw; leave margin
        raise OSError(f"not enough space for the backup: ~{need >> 20} MB needed, {free >> 20} MB free")
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    # The id keeps names unique: two backups in one second must never share a file.
    suffix = f"-{backup_id}" if backup_id is not None else ""
    final = dest_dir / f"{server_id}-{stamp}-{kind}{suffix}.tar.gz"
    if final.exists():
        raise FileExistsError(f"{final.name} already exists")
    tmp = final.with_name(final.name + ".partial")
    done = 0
    last = 0.0
    try:
        with tarfile.open(tmp, "w:gz", compresslevel=6) as tar:
            def unreadable(error):
                raise error
            for root, dirs, files in os.walk(src, onerror=unreadable):
                rel_root = os.path.relpath(root, src).replace(os.sep, "/")
                rel_root = "" if rel_root == "." else rel_root
                dirs[:] = [d for d in dirs if not _skip(f"{rel_root}/{d}".lstrip("/"), keep_launcher)]
                for d in dirs:
                    if Path(root, d).is_symlink():
                        raise OSError(f"Backup refuses symlink directory: {Path(root, d)}")
                    tar.add(Path(root, d), arcname=f"{rel_root}/{d}".lstrip("/"), recursive=False)
                for f in files:
                    rel = f"{rel_root}/{f}".lstrip("/")
                    if _skip(rel, keep_launcher) or f == "session.lock":
                        continue
                    full = os.path.join(root, f)
                    if Path(full).is_symlink():
                        raise OSError(f"Backup refuses symlink file: {full}")
                    tar.add(full, arcname=rel, recursive=False)
                    done += os.lstat(full).st_size
                    if time.time() - last > 1:
                        last = time.time()
                        pct = int(done * 100 / need) if need else 100
                        progress(f"backing up… {min(pct, 99)}%")
        os.replace(tmp, final)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return final, final.stat().st_size


def choose_keep(backups: list[dict], keep_last: int, keep_daily: int, keep_weekly: int) -> set[int]:
    """backups: [{id, created_at, kind, state}] (any order). Returns ids to keep."""
    ok = sorted((b for b in backups if b["state"] == "ok"), key=lambda b: b["created_at"], reverse=True)
    keep = {b["id"] for b in ok if b["kind"] in PROTECTED_KINDS}
    auto = [b for b in ok if b["kind"] not in PROTECTED_KINDS]
    keep |= {b["id"] for b in auto[:keep_last]}
    days: dict[str, int] = {}
    weeks: dict[tuple, int] = {}
    for b in auto:  # newest first, so the first seen per bucket is the newest
        d = dt.datetime.fromtimestamp(b["created_at"])
        day, week = d.strftime("%Y-%m-%d"), tuple(d.isocalendar()[:2])
        if day not in days and len(days) < keep_daily:
            days[day] = b["id"]
        if week not in weeks and len(weeks) < keep_weekly:
            weeks[week] = b["id"]
    return keep | set(days.values()) | set(weeks.values())


def restore(archive: Path, data_path: str, progress: Callable[[str], None], *, reuse_runtime: bool = False, staging_db=None) -> Path:
    """Extract next to the live folder, then swap. The old folder is kept as
    <folder>.before-restore-<time> - nothing is deleted."""
    live = Path(data_path)
    if live.is_symlink() or os.path.ismount(live):
        raise OSError("Restore needs a regular world folder, not a symlink or filesystem mount point")
    live.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".mudhut-restore-", dir=live.parent.resolve()))
    try:
        if staging_db is not None:
            restore_staging.register(staging_db, stage, live)
        progress("extracting backup…")
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(stage, filter="data")  # refuses absolute paths, .. and device files
        # Reuse runtime files only when the caller knows the runtime is identical.
        if reuse_runtime and live.is_dir():
            for name in os.listdir(live):
                if name in SKIP_TOP or name.endswith(".jar"):
                    src = live / name
                    if not (stage / name).exists():
                        shutil.copytree(src, stage / name, symlinks=True) if src.is_dir() else shutil.copy2(src, stage / name)
        # Backups leave libraries/ out (it re-downloads) but keep the loader's "installed" marker, so the
        # image would skip the install and fail on the missing libraries/.../unix_args.txt (Foundry 2026-11-07).
        if not (stage / "libraries").is_dir():
            for marker in LOADER_MARKERS:
                (stage / marker).unlink(missing_ok=True)
        # Fail before swapping if this filesystem cannot preserve save permissions.
        owner = (live if live.exists() else live.parent).stat()
        chown_tree(stage, owner.st_uid, owner.st_gid)
        progress("swapping folders…")
        stamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S')
        kept = live.with_name(f"{live.name}.before-restore-{stamp}")
        while kept.exists():
            stamp = (dt.datetime.strptime(stamp, '%Y%m%d-%H%M%S') + dt.timedelta(seconds=1)).strftime('%Y%m%d-%H%M%S')
            kept = live.with_name(f"{live.name}.before-restore-{stamp}")
        moved = False
        try:
            if live.exists():
                os.replace(live, kept)
                moved = True
            os.replace(stage, live)
        except BaseException:
            if moved and not live.exists():
                os.replace(kept, live)
            raise
        return kept
    finally:
        # This unique folder belongs to this restore, never another world's path.
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
        if staging_db is not None and not stage.exists():
            restore_staging.forget(staging_db, stage)


def check(archive: Path, progress: Callable[[str], None]) -> dict:
    """Read the whole archive back: every byte is decompressed, so gzip's checksum
    catches corruption, and every name must be one restore would accept. Also finds
    the world and the version it was saved with. Raises ValueError when it's bad."""
    from . import importer
    files = total = 0
    level_dat: dict[str, bytes] = {}
    props = b""
    last = 0.0
    try:
        with tarfile.open(archive, "r:gz") as tar:
            for m in tar:
                name = m.name
                if name.startswith("/") or ".." in Path(name).parts or not (m.isfile() or m.isdir()):
                    raise ValueError(f"unsafe entry in the archive: {name}")
                if not m.isfile():
                    continue
                f = tar.extractfile(m)
                head = b""
                while chunk := f.read(1 << 20):
                    if not head:
                        head = chunk
                    total += len(chunk)
                files += 1
                if name.count("/") == 1 and name.endswith("/level.dat"):
                    level_dat[name.split("/")[0]] = head
                elif name == "server.properties":
                    props = head
                if time.time() - last > 1:
                    last = time.time()
                    progress(f"checking… {files:,} files, {total >> 20:,} MB read")
    except (tarfile.TarError, EOFError, OSError, zlib.error) as e:
        raise ValueError(f"the archive is damaged: {e}") from e
    level = "world"
    for line in props.decode("utf-8", "replace").splitlines():
        if line.strip().startswith("level-name="):
            level = line.split("=", 1)[1].strip() or "world"
    if level not in level_dat:
        raise ValueError(f"no world in the archive ({level}/level.dat is missing)")
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "level.dat"
        p.write_bytes(level_dat[level])
        version = importer.world_version(p)
    return {"files": files, "bytes": total, "world": level, "version": version}


def chown_tree(root: Path, uid: int, gid: int) -> None:
    if not hasattr(os, "lchown"):
        return  # Windows dev
    def assign(path):
        owner = os.lstat(path)
        if (owner.st_uid, owner.st_gid) != (uid, gid):
            os.lchown(path, uid, gid)
    def unreadable(error):
        raise error
    assign(root)
    for base, dirs, files in os.walk(root, onerror=unreadable):
        for name in dirs + files:
            assign(os.path.join(base, name))


def human(n: Optional[int]) -> str:
    if n is None:
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"
