"""Whitelist and ops: Mudhut's tables are the truth; the server's JSON files are
written from them.

Why files and not the image's WHITELIST/OPS env vars: env is baked into the
container when it's created, so a player added between restarts would be
removed again on the next restart by the image's sync. Writing the files (plus
an RCON reload when running) keeps them correct without recreating anything.
"""
import json
import os
from pathlib import Path


def _write_owned_like_folder(path: Path, text: str) -> None:
    """Write atomically and give the file the folder's owner, so the server
    process (not root) can still update it when someone uses /whitelist in game."""
    tmp = path.with_name(path.name + ".mudhut-tmp")
    tmp.write_text(text, encoding="utf-8")
    try:
        st = path.parent.stat()
        os.chown(tmp, st.st_uid, st.st_gid)  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        pass  # Windows dev / not permitted - the image re-chowns /data on start
    os.replace(tmp, path)


def write_lists(data_path: str, whitelist: list[dict], ops: list[dict]) -> None:
    folder = Path(data_path)
    folder.mkdir(parents=True, exist_ok=True)
    _write_owned_like_folder(folder / "whitelist.json", json.dumps(
        [{"uuid": p["uuid"], "name": p["name"]} for p in whitelist], indent=2))
    _write_owned_like_folder(folder / "ops.json", json.dumps(
        [{"uuid": p["uuid"], "name": p["name"], "level": 4, "bypassesPlayerLimit": False}
         for p in ops], indent=2))
