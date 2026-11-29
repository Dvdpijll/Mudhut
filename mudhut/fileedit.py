"""Edit text files in a server's data folder from the admin page, safely.

Only plain text under the server's own folder; symlinks are refused; a save is refused if the file
changed since it was opened; the old version is kept (last HISTORY_KEEP per file) so it can be
brought back; writes are atomic and keep the file's owner and mode.
"""
import difflib
import hashlib
import os
import re
import tempfile
import threading
import time
from pathlib import Path

MAX_BYTES = 1024 * 1024
HISTORY_DIR = ".mudhut-history"
HISTORY_KEEP = 20

# One save at a time per file: the "is it still the version you opened?" check and the write happen under the
# same lock, so two people saving at once can't both pass the check and the second silently undo the first.
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(p: Path) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(os.path.normcase(os.path.abspath(p)), threading.Lock())


class FileEditError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _parts(rel: str) -> list[str]:
    rel = rel.replace("\\", "/").strip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." or "\x00" in p for p in parts) or re.match(r"^[A-Za-z]:", rel):
        raise FileEditError("That path isn't allowed")
    if parts and parts[0] == HISTORY_DIR:
        raise FileEditError("That folder is Mudhut's own")
    return parts


def resolve(data_path: str, rel: str) -> Path:
    """The real path of `rel` inside the data folder. No '..', and no symlink anywhere on the way."""
    base = Path(data_path)
    cur = base
    for part in _parts(rel):
        cur = cur / part
        try:
            if cur.is_symlink():
                raise FileEditError("Links aren't followed here")
        except OSError as e:
            raise FileEditError("Can't read that path") from e
    return cur


def etag_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:20]


def list_dir(data_path: str, rel: str = "") -> dict:
    d = resolve(data_path, rel)
    if not d.is_dir():
        raise FileEditError("No such folder", 404)
    entries = []
    for p in d.iterdir():
        if p.name == HISTORY_DIR or p.is_symlink():
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        isdir = p.is_dir()
        entries.append({"name": p.name, "dir": isdir, "size": None if isdir else st.st_size, "mtime": st.st_mtime,
                        "editable": (not isdir) and st.st_size <= MAX_BYTES and looks_textual(p.name)})
    entries.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    return {"path": "/".join(_parts(rel)), "entries": entries}


BINARY_EXT = {".jar", ".dat", ".dat_old", ".mca", ".mcr", ".zip", ".gz", ".png", ".jpg", ".jpeg", ".ogg", ".nbt",
              ".db", ".sqlite", ".lock", ".so", ".dll", ".exe", ".mrpack", ".tar", ".7z", ".bin", ".class", ".mcmeta.bak"}


def looks_textual(name: str) -> bool:
    return Path(name).suffix.lower() not in BINARY_EXT


def read_text(data_path: str, rel: str) -> dict:
    p = resolve(data_path, rel)
    if not p.is_file():
        raise FileEditError("No such file", 404)
    size = p.stat().st_size
    if size > MAX_BYTES:
        raise FileEditError(f"This file is {size // 1024} KB - the editor handles up to {MAX_BYTES // 1024} KB")
    raw = p.read_bytes()
    if b"\x00" in raw:
        raise FileEditError("This isn't a text file")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        raise FileEditError("This file isn't UTF-8 text, so it can't be edited safely here") from e
    return {"path": "/".join(_parts(rel)), "text": text.replace("\r\n", "\n"), "crlf": "\r\n" in text,
            "etag": etag_of(raw), "size": size}


def unified_diff(old: str, new: str, name: str = "file") -> str:
    a = old.replace("\r\n", "\n").splitlines(keepends=True)
    b = new.replace("\r\n", "\n").splitlines(keepends=True)
    out = "".join(difflib.unified_diff(a, b, f"{name} (now)", f"{name} (your change)", n=3))
    return out


def _history_key(rel: str) -> str:
    """The history folder name for a file. Ordinary paths keep the readable a__b__c.txt form (so existing
    history is still found). That form can't tell `a__b.txt` from `a/b.txt`, so any path it would be ambiguous
    for (a name containing "__", or starting/ending with "_") gets a name built from a hash of the full path."""
    parts = _parts(rel)
    if all("__" not in p and not p.startswith("_") and not p.endswith("_") for p in parts) and not parts[0].startswith("~"):
        return "__".join(parts)
    return "~" + hashlib.sha256("/".join(parts).encode("utf-8")).hexdigest()[:32]


def _history_dir(data_path: str, rel: str) -> Path:
    """The file's history folder. The server folder is written by the game (and by anyone with access to it), so
    `.mudhut-history` or a folder inside it could be a link to somewhere else: refuse it rather than follow it."""
    top = Path(data_path) / HISTORY_DIR
    d = top / _history_key(rel)
    if top.is_symlink() or d.is_symlink():
        raise FileEditError(f"Mudhut's history folder for this file is a link, so it isn't used. "
                            f"Remove {HISTORY_DIR} from the server folder and try again.")
    return d


def _plain_file(f: Path) -> bool:
    return not f.is_symlink() and f.is_file()


def history(data_path: str, rel: str) -> list[dict]:
    d = _history_dir(data_path, rel)
    if not d.is_dir():
        return []
    items = []
    for f in sorted(d.iterdir(), reverse=True):
        if _plain_file(f):
            st = f.stat()
            items.append({"id": f.name, "saved_at": st.st_mtime, "size": st.st_size})
    return items


def history_text(data_path: str, rel: str, version: str) -> str:
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}(?:-[0-9]+)?", version):
        raise FileEditError("No such version", 404)
    f = _history_dir(data_path, rel) / version
    if not _plain_file(f):
        raise FileEditError("No such version", 404)
    if f.stat().st_size > MAX_BYTES:
        raise FileEditError("That version is too big to open here")
    return f.read_bytes().decode("utf-8", "replace").replace("\r\n", "\n")


def _render(old: bytes, new_text: str) -> bytes:
    """The exact bytes a save writes. The editor works in \\n; a file that used \\r\\n gets it back."""
    out = new_text.replace("\r\n", "\n")
    if b"\r\n" in old:
        out = out.replace("\n", "\r\n")
    return out.encode("utf-8")


def _opened(data_path: str, rel: str, etag: str | None) -> tuple[Path, bytes]:
    """The file and its bytes, refused if it changed since the editor opened it (`etag`)."""
    p = resolve(data_path, rel)
    if not p.is_file():
        raise FileEditError("No such file", 404)
    old = p.read_bytes()
    if etag is not None and etag_of(old) != etag:
        raise FileEditError("This file changed since you opened it (the server or someone else wrote to it). "
                            "Reload it and make your change again.", 409)
    if b"\x00" in old:
        raise FileEditError("This isn't a text file")
    return p, old


def preview(data_path: str, rel: str, new_text: str, etag: str | None = None) -> dict:
    """What Save would do, diffed against the bytes it would really write, so a line-ending change shows too."""
    p, old = _opened(data_path, rel, etag)
    data = _render(old, new_text)
    before, after = old.decode("utf-8", "replace"), data.decode("utf-8")
    diff = "".join(difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                        f"{p.name} (now)", f"{p.name} (your change)", n=3)).replace("\r", "")
    note = None
    if data != old and before.replace("\r\n", "\n") == after.replace("\r\n", "\n"):
        note = "Only the line endings change."
    elif data != old and b"\r\n" in old and re.search(rb"(?<!\r)\n", old):
        note = "This file mixes Windows and Unix line endings; saving gives every line Windows (CRLF) endings."
    return {"diff": diff, "changed": data != old, "note": note, "size": len(data), "too_big": len(data) > MAX_BYTES}


def save(data_path: str, rel: str, new_text: str, etag: str) -> dict:
    """Write `new_text` if the file is still the version the editor opened (`etag`). Keeps the old one."""
    with _lock_for(resolve(data_path, rel)):
        return _save_locked(data_path, rel, new_text, etag)


def _save_locked(data_path: str, rel: str, new_text: str, etag: str) -> dict:
    p, old = _opened(data_path, rel, etag)
    data = _render(old, new_text)
    if len(data) > MAX_BYTES:
        raise FileEditError(f"Too big - the editor handles up to {MAX_BYTES // 1024} KB")
    if data == old:
        return {"changed": False, "etag": etag_of(old)}

    st = p.stat()
    hist = _history_dir(data_path, rel)
    hist.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    keep = hist / stamp
    n = 1
    while keep.exists():
        keep = hist / f"{stamp}-{n}"
        n += 1
    # O_EXCL (+ O_NOFOLLOW where there is one): never write through a link someone planted under that name.
    fd = os.open(keep, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o644)
    with os.fdopen(fd, "wb") as fh:
        fh.write(old)
    _match_owner(hist.parent, st)
    _match_owner(hist, st)
    _match_owner(keep, st)
    for stale in sorted(hist.iterdir(), reverse=True)[HISTORY_KEEP:]:
        stale.unlink(missing_ok=True)       # unlink removes a link itself, never what it points at

    fd, tmp = tempfile.mkstemp(prefix=".mudhut-edit-", dir=str(p.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, st.st_mode & 0o7777)
        _match_owner(Path(tmp), st)
        os.replace(tmp, p)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return {"changed": True, "etag": etag_of(data), "kept": keep.name}


def _match_owner(path: Path, like: os.stat_result) -> None:
    if hasattr(os, "chown"):
        try:
            os.chown(path, like.st_uid, like.st_gid)
        except OSError:
            pass


# Files Mudhut writes itself. Editing them here works, but the next Apply/start can undo the change.
def warnings_for(rel: str) -> list[str]:
    name = "/".join(_parts(rel)).lower()
    if name == "server.properties":
        return ["Mudhut sets several of these lines from the server's Settings every time it starts (game mode, "
                "difficulty, PvP, view distance, MOTD, whitelist, RCON and more). Change those in Settings; "
                "changes here to those lines are overwritten on the next start."]
    if name in ("whitelist.json", "ops.json"):
        return ["Mudhut manages this list from the Players and Access pages. Hand edits can be overwritten, "
                "and a typo can stop the server reading the list."]
    if name.endswith(".json"):
        return ["This is JSON: a missing comma or quote stops the server reading it. Mudhut checks it before saving."]
    return []


def validate(rel: str, text: str) -> str | None:
    """A problem that would stop the game reading the file, or None."""
    if rel.lower().endswith(".json"):
        import json
        try:
            json.loads(text)          # an empty file isn't valid JSON either
        except ValueError as e:
            return f"This isn't valid JSON: {e}"
    return None


# ---- downloads --------------------------------------------------------------------------------------------------
def download_file(data_path: str, rel: str) -> Path:
    """Any file under the folder (text or not, any size) for downloading. Same path rules as editing."""
    p = resolve(data_path, rel)
    if not p.is_file():
        raise FileEditError("No such file", 404)
    return p


class _Sink:
    """A write-only stream: zipfile writes into it and the response takes what's there, so a big folder is
    sent as it's read instead of being built in memory or on disk first. No tell(), so zipfile streams."""
    def __init__(self):
        self.parts: list[bytes] = []

    def write(self, b) -> int:
        self.parts.append(bytes(b))
        return len(b)

    def flush(self):
        pass

    def drain(self):
        out, self.parts = b"".join(self.parts), []
        return out


def zip_folder(data_path: str, rel: str = "", chunk: int = 1 << 20):
    """(name for the download, generator of zip bytes) for a folder. Skips links and Mudhut's own history."""
    import zipfile
    d = resolve(data_path, rel)
    if not d.is_dir():
        raise FileEditError("No such folder", 404)
    top = d.name if rel.strip("/") else Path(data_path).name or "server"

    def files():
        for root, dirs, names in os.walk(d, followlinks=False):
            dirs[:] = sorted(x for x in dirs if x != HISTORY_DIR and not os.path.islink(os.path.join(root, x)))
            for n in sorted(names):
                p = Path(root) / n
                if not p.is_symlink() and p.is_file():
                    yield p

    def gen():
        sink = _Sink()
        with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            for p in files():
                arc = f"{top}/{p.relative_to(d).as_posix()}"
                try:
                    st = p.stat()
                    info = zipfile.ZipInfo(arc, time.localtime(max(st.st_mtime, 315532800))[:6])
                    info.compress_type = zipfile.ZIP_DEFLATED
                    with open(p, "rb") as src, zf.open(info, "w", force_zip64=True) as dst:
                        while True:
                            b = src.read(chunk)
                            if not b:
                                break
                            dst.write(b)
                            if len(sink.parts) > 8:
                                yield sink.drain()
                except OSError:
                    continue            # a file that vanished or can't be read (e.g. locked) is left out, not fatal
                yield sink.drain()
        yield sink.drain()

    return f"{top}.zip", gen()
