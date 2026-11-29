"""Install a server pack (a zip, e.g. GregTech New Horizons) from an https link into a CUSTOM server's folder.

Everything here is checked before it touches the live folder: the link (https, a public address, redirects
re-checked), the SHA-256 the admin typed (never "whatever is there now"), then every name inside the zip
(no absolute paths, `..`, links or special files, size and count caps). The pack is unpacked beside the live
folder and only then merged in:

* the world, player lists, server.properties, logs and Mudhut's own files are never replaced;
* a folder the pack ships (`mods`, `config`, `libraries`, ...) that already exists is moved to
  `<name>.before-<label>` and the new one takes its place, so nothing is deleted and the old settings can be
  merged by hand; two copies of a mod would stop the server starting, so old and new are never mixed;
* loose files (launcher jars, scripts) are replaced.

Pure helpers plus `install`; the routes and the job live in serverpack_service.py.
"""
import hashlib
import ipaddress
import os
import posixpath
import re
import shutil
import socket
import stat
import time
import zipfile
from pathlib import Path, PurePosixPath
from typing import Callable, Optional
from urllib.parse import urljoin, urlsplit

import requests

from . import outbound

UA = {"User-Agent": "mudhut (self-hosted Minecraft server manager)"}
MAX_DOWNLOAD = 4 * 1024**3
MAX_UNPACKED = 12 * 1024**3
MAX_FILES = 200_000
MAX_NAME = 300
DOWNLOAD_SECONDS = 45 * 60
MAX_REDIRECTS = 5
LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,39}$")
SHA256 = re.compile(r"^[a-f0-9]{64}$")
HOST = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")

# Top-level names in the live folder that a pack never replaces (when they already exist).
PRESERVE = {"server.properties", "whitelist.json", "ops.json", "banned-players.json", "banned-ips.json",
            "usercache.json", "eula.txt", "server-icon.png", "ops.txt", "white-list.txt", "banned-players.txt",
            "banned-ips.txt", "logs", "crash-reports", "backups", ".mudhut", "world", "world_nether",
            "world_the_end", "DIM-1", "DIM1"}
# Folders a pack ships as content; a zip whose only top-level folder is one of these is not "wrapped" in anything.
CONTENT_DIRS = {"mods", "config", "libraries", "scripts", "plugins", "resources", "defaultconfigs", "kubejs", "world",
                "journeymap", "serverutilities", "local", "data", "structures", "schematics", "versions", "logs"}
STAGE = ".mudhut-serverpack-stage"          # inside the server folder, so moving files out of it never crosses a disk


class ServerPackError(Exception):
    """Something the admin can act on; the message is shown as it is."""


def check_label(label: str) -> str:
    label = (label or "").strip()
    if not LABEL.match(label):
        raise ServerPackError("The version name can be letters, numbers and . _ + - only (for example 2.8.0), up to 40 characters")
    return label


def check_sha256(value: str) -> str:
    value = (value or "").strip().lower()
    if not SHA256.match(value):
        raise ServerPackError("The SHA-256 must be 64 hex characters (letters a-f and numbers). Mudhut will not install a pack "
                              "it cannot check against a checksum you supplied.")
    return value


def _public(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%")[0])
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def _resolve(host: str) -> list[str]:
    try:
        return sorted({i[4][0] for i in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)})
    except OSError as e:
        raise ServerPackError(f"Couldn't look up {host}: {e}") from e


def check_url(url: str, resolve: Optional[Callable[[str], list[str]]] = None) -> str:
    """Validate the shared outbound policy, including every DNS answer."""
    url = (url or "").strip()
    try:
        resolver = lambda host, port, **kw: [
            (socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (a, port))
            for a in (resolve or _resolve)(host)]
        outbound.target(url, resolve=resolver)
    except outbound.PolicyError as e:
        raise ServerPackError(str(e)) from None
    return url


def download(url: str, dest: Path, *, progress: Callable[[str], None], get: Optional[Callable] = None,
             resolve: Optional[Callable[[str], list[str]]] = None, clock: Callable[[], float] = time.monotonic,
             max_bytes: int = MAX_DOWNLOAD, seconds: int = DOWNLOAD_SECONDS) -> str:
    """Stream the file to `dest` and return its SHA-256. Redirects are followed by hand so each hop is checked.
    A file over the size cap, or a download over the time limit, is abandoned and removed."""
    get = get or outbound.get
    url = check_url(url, resolve)
    resp = None
    for _ in range(MAX_REDIRECTS + 1):
        try:
            resp = get(url, stream=True, allow_redirects=False, timeout=(10, 60), headers=UA)
        except requests.RequestException as e:
            raise ServerPackError(f"Couldn't download the pack: {e}") from e
        if resp.status_code in (301, 302, 303, 307, 308):
            where = resp.headers.get("Location", "")
            resp.close()
            if not where:
                raise ServerPackError("The link answered with a redirect that has no destination")
            nxt = urljoin(url, where)
            url = check_url(nxt, resolve)
            continue
        break
    else:
        raise ServerPackError("The link redirected too many times")
    try:
        if resp.status_code != 200:
            raise ServerPackError(f"The download said HTTP {resp.status_code}")
        try:
            declared = int(resp.headers.get("Content-Length") or 0)
        except ValueError:
            declared = 0
        if declared > max_bytes:
            raise ServerPackError(f"The pack is {declared // 1024**2} MB, over the {max_bytes // 1024**2} MB limit")
        partial = dest.with_name(dest.name + ".partial")
        h, total, started, last = hashlib.sha256(), 0, clock(), 0
        try:
            with open(partial, "wb") as out:
                for chunk in resp.iter_content(1024 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        raise ServerPackError(f"The download is larger than the {max_bytes // 1024**2} MB limit; stopped")
                    if clock() - started > seconds:
                        raise ServerPackError("The download took too long and was stopped")
                    h.update(chunk)
                    out.write(chunk)
                    if total - last >= 50 * 1024**2:
                        last = total
                        progress(f"downloaded {total // 1024**2} MB")
            os.replace(partial, dest)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
    finally:
        resp.close()
    return h.hexdigest()


def _clean_name(raw: str) -> tuple[str, ...]:
    if not raw or "\x00" in raw or "\\" in raw or len(raw) > MAX_NAME:
        raise ServerPackError(f"The zip holds a file name Mudhut will not unpack ({raw[:60]!r})")
    p = PurePosixPath(raw)
    if p.is_absolute() or re.match(r"^[A-Za-z]:", raw) or any(part in ("..",) for part in p.parts):
        raise ServerPackError(f"The zip holds an unsafe path ({raw[:60]!r}), so nothing was unpacked")
    return tuple(part for part in p.parts if part not in ("", "."))


def entries_of(zf: zipfile.ZipFile, max_unpacked: int = MAX_UNPACKED, max_files: int = MAX_FILES) -> list[tuple[zipfile.ZipInfo, tuple[str, ...]]]:
    """Every member that will be unpacked, with its path inside the pack (a single wrapping folder is dropped).
    Raises before anything is written if any member is a link, special file, encrypted or unsafe."""
    out, total = [], 0
    for info in zf.infolist():
        parts = _clean_name(info.filename)
        if not parts or parts[0] == "__MACOSX" or parts[-1] == ".DS_Store":
            continue
        mode = info.external_attr >> 16
        kind = stat.S_IFMT(mode)
        if info.flag_bits & 0x1:
            raise ServerPackError("The zip is password protected")
        if kind and kind not in (stat.S_IFREG, stat.S_IFDIR):
            raise ServerPackError(f"The zip holds a link or special file ({info.filename[:60]!r}); Mudhut will not unpack it")
        total += info.file_size
        out.append((info, parts))
        if len(out) > max_files:
            raise ServerPackError(f"The zip holds more than {max_files:,} files")
    if total > max_unpacked:
        raise ServerPackError(f"The pack would unpack to {total // 1024**2} MB, over the {max_unpacked // 1024**2} MB size limit")
    firsts = {parts[0] for _, parts in out}
    if len(firsts) == 1 and next(iter(firsts)).lower() not in CONTENT_DIRS and all(len(parts) > 1 or info.is_dir() for info, parts in out):
        out = [(info, parts[1:]) for info, parts in out if len(parts) > 1]       # one wrapping folder: look inside it
    if not any(not info.is_dir() for info, _ in out):
        raise ServerPackError("The zip has no files in it")
    seen, folders = {}, set()
    for info, parts in out:
        key = tuple(p.casefold() for p in parts)
        for i in range(1, len(key)):
            folders.add(key[:i])
        if info.is_dir():
            folders.add(key)
        elif key in seen:
            raise ServerPackError(f"The zip lists {'/'.join(parts)} twice (or twice differing only in capitals)")
        else:
            seen[key] = parts
    clash = next((p for k, p in seen.items() if k in folders), None)
    if clash:
        raise ServerPackError(f"The zip has {'/'.join(clash)} as both a file and a folder")
    return out


def extract(zf: zipfile.ZipFile, entries, stage: Path, max_unpacked: int = MAX_UNPACKED,
            progress: Callable[[str], None] = lambda m: None) -> int:
    """Unpack into `stage` (a fresh folder). Counts the bytes actually written, not what the zip claims."""
    stage.mkdir(parents=True)
    try:
        return _extract(zf, entries, stage, max_unpacked, progress)
    except OSError as e:
        raise ServerPackError(f"Couldn't unpack the pack ({e.strerror or e})") from e


SCRIPT_EXT = {".sh", ".command", ".bash"}


def _executable(info: zipfile.ZipInfo, dest: Path) -> bool:
    """Should the unpacked file be runnable on Linux? Yes if the zip says so (Unix-made zips carry the mode),
    or if it is a launch script by name or by its "#!" first line. Zips made on Windows carry no mode at all, and
    some Unix tools store scripts as 644, so the mode alone left start scripts unrunnable ("Permission denied")."""
    mode = info.external_attr >> 16
    if mode & 0o111:
        return True
    if dest.suffix.lower() in SCRIPT_EXT:
        return True
    if dest.suffix == "" or dest.suffix.lower() in (".run", ".start"):
        try:
            with open(dest, "rb") as f:
                return f.read(2) == b"#!"
        except OSError:
            return False
    return False


def _extract(zf, entries, stage, max_unpacked, progress) -> int:
    root, written, done = stage.resolve(), 0, 0
    for info, parts in entries:
        dest = stage.joinpath(*parts)
        if not dest.resolve().is_relative_to(root):
            raise ServerPackError(f"The zip holds an unsafe path ({info.filename[:60]!r})")
        if info.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(info) as src, open(dest, "wb") as out:
            while chunk := src.read(1024 * 1024):
                written += len(chunk)
                if written > max_unpacked:
                    raise ServerPackError("The pack unpacked to more than the size limit; stopped")
                out.write(chunk)
        os.chmod(dest, 0o755 if _executable(info, dest) else 0o644)
        done += 1
        if done % 2000 == 0:
            progress(f"unpacked {done:,} files")
    return done


def level_name(live: Path) -> str:
    try:
        for line in (live / "server.properties").read_text("utf-8", "replace").splitlines():
            if line.startswith("level-name="):
                return line.split("=", 1)[1].strip() or "world"
    except OSError:
        pass
    return "world"


def is_preserved(name: str, level: str) -> bool:
    return name in PRESERVE or name == level or name.startswith("world_")


def _aside(live: Path, name: str, label: str) -> Path:
    target = live / f"{name}.before-{label}"
    n = 1
    while os.path.lexists(target):
        n += 1
        target = live / f"{name}.before-{label}-{n}"
    return target


def merge(stage: Path, live: Path, label: str) -> dict:
    """Move what was unpacked into the live folder following the rules at the top. Returns what happened.
    Every move is journaled: if one fails part-way, the ones already done are undone so the folder is as it was."""
    level = level_name(live)
    kept, moved, replaced, added = [], [], [], []
    journal = []          # (undo callable) per completed step, undone in reverse
    holding = live / (STAGE + "-old")
    try:
        for child in sorted(stage.iterdir(), key=lambda p: p.name):
            name, target = child.name, live / child.name
            exists = os.path.lexists(target)
            if exists and is_preserved(name, level):
                kept.append(name)
                continue
            if exists and (child.is_dir() or target.is_dir() or target.is_symlink()):
                aside = _aside(live, name, label)
                os.replace(target, aside)
                journal.append(lambda t=target, a=aside: os.replace(a, t))
                moved.append({"name": name, "to": aside.name})
            elif exists:
                holding.mkdir(exist_ok=True)
                old = holding / name
                os.replace(target, old)                    # the old loose file waits here until everything has worked
                journal.append(lambda t=target, o=old: os.replace(o, t))
                replaced.append(name)
            else:
                added.append(name)
            os.replace(child, target)
            journal.append(lambda t=target, c=child: os.replace(t, c))
    except BaseException as e:
        for undo in reversed(journal):
            try:
                undo()
            except OSError:
                pass
        shutil.rmtree(holding, ignore_errors=True)
        if isinstance(e, OSError):
            raise ServerPackError(f"Couldn't put the new files in the server folder ({e.strerror or e}). "
                                  "Everything was put back as it was.") from e
        raise
    shutil.rmtree(holding, ignore_errors=True)
    return {"kept": kept, "moved_aside": moved, "replaced": replaced, "added": added}


def suggested_settings(live: Path, current) -> dict:
    """Settings the pack itself implies, only where the admin has not already pointed at something that exists.
    The Java version is never suggested: it is required for a custom server and the admin has already chosen it."""
    from . import importer
    found = importer._custom_launcher(live)
    if not found:
        return {}
    out = {}
    jar = posixpath.normpath((current.custom_jar or "").replace("/data/", "", 1)) if current.custom_jar else ""
    named_elsewhere = jar.startswith(("https://", "/")) or jar.startswith("https:/")      # a link or a path outside the folder
    if not jar or (not named_elsewhere and not (live / jar).is_file()):
        out["custom_jar"] = found["custom_jar"]
    if not (current.jvm_args or "").strip():
        out["jvm_args"] = found["jvm_args"]
    return out


def _run(live: Path, *, label: str, work: Path, progress, fetch: Callable[[], tuple[Path, str]], owner, chown,
         max_unpacked: int, before_merge: Callable[[], None], keep_archive: bool) -> dict:
    """The shared half: `fetch()` puts the zip somewhere and returns (path, sha256); then check, unpack beside, merge."""
    work.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(work).free < 3 * 1024**3:
        raise ServerPackError("Less than 3 GB is free on the disk Mudhut stores its data on; free some space first")
    stage = live / STAGE
    shutil.rmtree(stage, ignore_errors=True)
    shutil.rmtree(live / (STAGE + "-old"), ignore_errors=True)
    try:
        archive, digest = fetch()
        progress("checking the zip")
        try:
            zf = zipfile.ZipFile(archive)
        except zipfile.BadZipFile as e:
            raise ServerPackError("That is not a zip file") from e
        with zf:
            entries = entries_of(zf, max_unpacked)
            if shutil.disk_usage(live).free < sum(i.file_size for i, _ in entries) + 1024**3:
                raise ServerPackError("Not enough free space next to the server folder to unpack this pack")
            progress("unpacking")
            count = extract(zf, entries, stage, max_unpacked, progress)
        if owner and chown:
            chown(stage, *owner)
        before_merge()          # last look: the server must still be stopped
        progress("putting the new files in the server folder")
        result = merge(stage, live, label)
        result.update(files=count, sha256=digest, size=archive.stat().st_size)
        return result
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        if not keep_archive:
            shutil.rmtree(work, ignore_errors=True)


def install(live: Path, *, url: str, sha256: str, label: str, work: Path, progress: Callable[[str], None],
            get: Optional[Callable] = None, resolve: Optional[Callable[[str], list[str]]] = None,
            owner: Optional[tuple[int, int]] = None, chown: Optional[Callable[[Path, int, int], None]] = None,
            max_unpacked: int = MAX_UNPACKED, max_download: int = MAX_DOWNLOAD,
            before_merge: Callable[[], None] = lambda: None) -> dict:
    """Download, verify, unpack beside `live`, merge. `work` is a scratch folder for the zip (removed afterwards).
    Raises ServerPackError for anything the admin should hear about; `live` is only touched at the final merge."""
    label, sha256 = check_label(label), check_sha256(sha256)

    def fetch():
        archive = work / "serverpack.zip"
        progress("downloading the pack")
        got = download(url, archive, progress=progress, get=get, resolve=resolve, max_bytes=max_download)
        if got != sha256:
            raise ServerPackError(f"The file's SHA-256 is {got}, not the {sha256} you gave. Nothing was installed. "
                                  "Check you copied the checksum for this exact file.")
        return archive, got
    return _run(live, label=label, work=work, progress=progress, fetch=fetch, owner=owner, chown=chown,
                max_unpacked=max_unpacked, before_merge=before_merge, keep_archive=False)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(4 * 1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def install_file(live: Path, archive: Path, *, label: str, work: Path, progress: Callable[[str], None],
                 owner: Optional[tuple[int, int]] = None, chown: Optional[Callable[[Path, int, int], None]] = None,
                 max_unpacked: int = MAX_UNPACKED, before_merge: Callable[[], None] = lambda: None,
                 delete_archive: bool = False) -> dict:
    """The same as `install`, for a zip the admin already has on the host (dropped in the server folder or uploaded).
    No checksum is asked for: the admin handed Mudhut this exact file. Its SHA-256 is recorded for the history."""
    label = check_label(label)

    def fetch():
        progress("reading the zip")
        return archive, sha256_of(archive)
    try:
        return _run(live, label=label, work=work, progress=progress, fetch=fetch, owner=owner, chown=chown,
                    max_unpacked=max_unpacked, before_merge=before_merge, keep_archive=not delete_archive)
    finally:
        if delete_archive:
            archive.unlink(missing_ok=True)
