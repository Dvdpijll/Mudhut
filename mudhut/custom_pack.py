"""Turn a built pack (ServerSettings.custom_mods) into files players can use:

* ``<name>.mrpack``: Modrinth's pack format. Prism Launcher and the Modrinth app
  import it from a link in one step, with the exact same files as the server.
* packwiz metadata (pack.toml, index.toml, mods/*.pw.toml) for anyone who uses
  packwiz tools.

The files land in pack-snapshots/<sha256 of them>/, the same store (and the same
public route) as frozen packwiz packs, so a changed pack is a new URL and an old
link keeps giving the old pack.
"""
import errno
import os
import requests
import hashlib
import io
import json
import re
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

from .models import ServerSettings

MRPACK_LOADER = {"FABRIC": "fabric-loader", "QUILT": "quilt-loader", "NEOFORGE": "neoforge", "FORGE": "forge"}
PACKWIZ_LOADER = {"FABRIC": "fabric", "QUILT": "quilt", "NEOFORGE": "neoforge", "FORGE": "forge"}
ZIP_TIME = (2020, 1, 1, 0, 0, 0)   # fixed, so the same pack always zips to the same bytes


def file_stem(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")[:60] or "pack"


def _toml_str(v: str) -> str:
    return json.dumps(v, ensure_ascii=False)   # a JSON string is a valid TOML basic string


def mrpack(s: ServerSettings) -> bytes:
    # A launcher skips files flagged "optional" in a pack, and Modrinth flags many libraries (Create, Balm,
    # CodeChicken Lib) that way even though other mods in the pack need them. Everything in the pack is
    # installed on purpose, so on the client "optional" is sent as "required".
    if any(not m.download_blocked and not m.sha512 for m in s.custom_mods):
        raise ValueError('Build the snapshot to verify CurseForge file hashes before exporting')
    # A "server only" mod (Chunky and the like) is not in what players download at all: a flag the launcher might
    # ignore is not enough, because one that ends up in a client's game can break its other mods.
    client_mods = [m for m in s.custom_mods if m.client != "unsupported"]
    index = {
        "formatVersion": 1, "game": "minecraft", "name": s.pack_label or s.name,
        "versionId": hashlib.sha256(json.dumps([m.version_id for m in client_mods]).encode()).hexdigest()[:12],
        "summary": f"{s.name} - built in Mudhut",
        "files": [{"path": f"mods/{m.filename}", "hashes": {"sha1": m.sha1, "sha512": m.sha512},
                   "env": {"client": "required" if m.client == "optional" else m.client, "server": m.server},
                   "downloads": [m.url], "fileSize": m.size}
                  for m in client_mods if not m.download_blocked],
        "dependencies": {"minecraft": s.version, MRPACK_LOADER[s.type]: s.loader_version},
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        info = zipfile.ZipInfo("modrinth.index.json", ZIP_TIME)
        info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, json.dumps(index, indent=2, ensure_ascii=False))
    return buf.getvalue()


def packwiz(s: ServerSettings, more: dict[str, bytes] | None = None) -> dict[str, bytes]:
    """The pack as packwiz files. `more` adds ready-made metafiles (a player's personal extras) before the index is written."""
    files: dict[str, bytes] = {}
    for m in s.custom_mods:
        if m.download_blocked or m.client == "unsupported":      # blocked: manual-install.txt; server only: never in the player pack
            continue
        where = "client" if m.server == "unsupported" else "both"
        stem = f'cf-{m.cf_project_id}-{file_stem(m.slug)}' if m.source == 'curseforge' else file_stem(m.slug)
        files[f"mods/{stem}.pw.toml"] = "\n".join([
            f"name = {_toml_str(m.title)}", f"filename = {_toml_str(m.filename)}", f"side = {_toml_str(where)}", "",
            "[download]", f"url = {_toml_str(m.url)}", f'hash-format = {_toml_str("sha512" if m.sha512 else "sha1")}', f"hash = {_toml_str(m.sha512 or m.sha1)}", "",
            "[update]", *(["[update.curseforge]", f"project-id = {m.cf_project_id}", f"file-id = {m.cf_file_id}"]
                         if m.source == 'curseforge' else ["[update.modrinth]", f"mod-id = {_toml_str(m.project_id)}", f"version = {_toml_str(m.version_id)}"]), ""]
        ).encode()
    files.update(more or {})
    index = ['hash-format = "sha256"', ""]
    for name, data in sorted(files.items()):
        index += ["[[files]]", f"file = {_toml_str(name)}", f"hash = {_toml_str(hashlib.sha256(data).hexdigest())}",
                  "metafile = true", ""]
    index_data = "\n".join(index).encode()
    files["index.toml"] = index_data
    files["pack.toml"] = "\n".join([
        f"name = {_toml_str(s.pack_label or s.name)}", 'pack-format = "packwiz:1.1.0"', "",
        "[index]", 'file = "index.toml"', 'hash-format = "sha256"', f"hash = {_toml_str(hashlib.sha256(index_data).hexdigest())}", "",
        "[versions]", f"minecraft = {_toml_str(s.version)}", f"{PACKWIZ_LOADER[s.type]} = {_toml_str(s.loader_version)}", ""]
    ).encode()
    return files


def mrpack_name(s: ServerSettings) -> str:
    return f"{file_stem(s.pack_label or s.name)}.mrpack"


def pack_notice(old, new, when=None) -> str:
    """One line for the server list when the mods a player installs changed between two applies ('' = nothing to say).

    Only mods that go to players count (a server-only mod changes nothing on their side). It names the date and not
    "new", so it stays true until the next change and never needs an expiry (an expiry would change the compose file
    on its own and have the next Mudhut start recreate the server)."""
    mine = lambda mods: {m.project_id: m for m in mods if m.client != "unsupported"}
    a, b = mine(old), mine(new)
    added = [b[k].title for k in b if k not in a]
    removed = [a[k].title for k in a if k not in b]
    updated = [k for k in b if k in a and b[k].version_id != a[k].version_id]
    if not (added or removed or updated):
        return ""
    day = time.strftime("%d %b", when or time.localtime()).lstrip("0")
    bits = []
    if added:
        bits.append("+" + ", +".join(added[:2]) + (f" +{len(added) - 2} more" if len(added) > 2 else ""))
    if removed:
        bits.append("-" + ", -".join(removed[:2]) + (f" -{len(removed) - 2} more" if len(removed) > 2 else ""))
    if updated:
        bits.append(f"{len(updated)} updated")
    text = f"Pack updated {day}: " + ", ".join(bits)
    return text if len(text) <= 90 else f"Pack updated {day}: {len(added) + len(removed) + len(updated)} changes"


CF_HOSTS = ("edge.forgecdn.net", "mediafilez.forgecdn.net", "media.forgecdn.net")   # as models.CustomMod allows


def cf_download(url: str, hops: int = 3) -> requests.Response:
    """GET a CurseForge file. edge.forgecdn.net answers 302 -> mediafilez.forgecdn.net (seen 2026-11-07, every
    CurseForge mod failed Apply as "download unavailable"), so redirects are followed - but only over https and
    only between CurseForge's own CDN hosts, never to anywhere a redirect points."""
    from urllib.parse import urljoin, urlsplit
    for _ in range(hops + 1):
        from . import outbound
        r = outbound.get(url, stream=True, timeout=60, allow_redirects=False)
        if r.status_code not in (301, 302, 303, 307, 308):
            return r
        nxt = urljoin(url, r.headers.get("location", ""))
        r.close()
        u = urlsplit(nxt)
        if u.scheme != "https" or u.hostname not in CF_HOSTS or u.username or u.password or u.port not in (None, 443):
            raise ValueError(f"CurseForge download redirected somewhere untrusted ({u.hostname}); pack was not applied")
        url = nxt
    raise ValueError("CurseForge download redirected too many times; pack was not applied")


def build(s: ServerSettings, root: Path) -> str:
    """Write the snapshot and return its id (the sha256 the URL uses)."""
    if not s.custom_mods:
        raise ValueError("The pack has no mods yet - add some in the Modpack tab")
    if not s.loader_version:
        raise ValueError("The loader version isn't locked in yet")
    hydrated = []
    for m in s.custom_mods:
        if m.source == 'curseforge' and not m.download_blocked and not m.sha512:
            h1, h512, size = hashlib.sha1(), hashlib.sha512(), 0
            with cf_download(m.url) as response:
                if response.status_code != 200:
                    raise ValueError(f'{m.title}: download unavailable; pack was not applied')
                for chunk in response.iter_content(1024 * 1024):
                    size += len(chunk)
                    if size > 512 * 1024**2:
                        raise ValueError('CurseForge file exceeds 512 MiB')
                    h1.update(chunk); h512.update(chunk)
            if h1.hexdigest() != m.sha1 or (m.size and size != m.size):
                raise ValueError(f'{m.title}: pinned CurseForge file checksum/size mismatch')
            m = m.model_copy(update={'sha512': h512.hexdigest(), 'size': size})
        hydrated.append(m)
    s = s.model_copy(update={'custom_mods': hydrated})
    files = {**packwiz(s), mrpack_name(s): mrpack(s)}
    manual = manual_list(s)
    if manual:
        files['manual-install.txt'] = manual.encode('utf-8')
    digest = hashlib.sha256()
    for name, data in sorted(files.items()):
        digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    identity = digest.hexdigest()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / identity
    if destination.exists():
        return identity
    stage = Path(tempfile.mkdtemp(prefix=".snapshot-", dir=root))
    try:
        for name, data in files.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        try:
            stage.rename(destination)
        except OSError as e:
            if e.errno not in (errno.EEXIST, errno.ENOTEMPTY) or not destination.is_dir():
                raise
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return identity


def manual_list(s):
    blocked = [m for m in s.custom_mods if m.download_blocked and m.client != 'unsupported']
    if not blocked:
        return ''
    return ('Manual client installation required. These files are NOT included in the .mrpack or packwiz download.\n'
            'Download the exact pinned file from its author page and put it in your client mods folder.\n\n'
            + '\n'.join(f'{m.title}: {m.filename} (project {m.cf_project_id}, file {m.cf_file_id})\n{m.manual_url}\nSHA-1: {m.sha1}\n' for m in blocked))


def prepare_manual(s, previous=None):
    """Blocked server jars come ONLY from the owner's local downloads repository.
    Check every input before changing mods. Only remove our old unchanged files.
    """
    root = Path(s.data_path).resolve()
    folder = root / 'mods'
    repo = root / '.mudhut' / 'cf-downloads'
    for target in (folder, repo):
        if target.is_symlink() or not target.resolve().is_relative_to(root):
            raise ValueError('Mod folders must stay inside the server data folder')
    desired = s.custom_mods if s.pack_source == 'custom' else []
    wanted = [m for m in desired if m.source == 'curseforge' and m.download_blocked and m.server != 'unsupported']
    before = [m for m in (previous.custom_mods if previous else [])
              if m.source == 'curseforge' and m.download_blocked and m.server != 'unsupported']
    names = [m.filename.casefold() for m in desired if m.server != 'unsupported']
    if len(names) != len(set(names)):
        raise ValueError('Two server mods use the same filename; remove one before applying')
    inputs = []
    for m in wanted:
        source = repo / m.filename
        target = folder / m.filename
        if source.is_symlink() or not source.is_file():
            raise ValueError(f'{m.title} blocks third-party downloads. Download file {m.cf_file_id} from {m.manual_url} and place {m.filename} in {repo}')
        if source.stat().st_size > 512 * 1024**2:
            raise ValueError('Manual mod exceeds 512 MiB')
        with source.open('rb') as handle:
            digest = hashlib.file_digest(handle, 'sha1').hexdigest()
        if source.stat().st_size > 512 * 1024**2 or digest != m.sha1:
            raise ValueError(f'{m.title}: manual file checksum mismatch; download the pinned file again')
        if target.is_symlink():
            raise ValueError('Cannot replace a linked mod file')
        if target.exists():
            with target.open('rb') as handle:
                digest = hashlib.file_digest(handle, 'sha1').hexdigest()
            owned = next((old for old in before if old.filename == m.filename), None)
            if digest != m.sha1 and (owned is None or digest != owned.sha1):
                raise ValueError(f'{m.filename} already exists and is not a Mudhut-managed copy')
        inputs.append((source, target))
    folder.mkdir(parents=True, exist_ok=True)
    for source, target in inputs:
        tmp = target.with_name(target.name + '.mudhut-tmp')
        if tmp.is_symlink():
            raise ValueError('Temporary mod file is a link')
        shutil.copyfile(source, tmp)
        try:
            st = folder.stat(); os.chown(tmp, st.st_uid, st.st_gid)
        except (AttributeError, OSError):
            pass
        os.replace(tmp, target)
    keep = {m.filename for m in desired if m.server != 'unsupported'}
    for old in before:
        target = folder / old.filename
        if old.filename not in keep and target.is_file() and not target.is_symlink():
            with target.open('rb') as handle:
                if hashlib.file_digest(handle, 'sha1').hexdigest() != old.sha1:
                    raise ValueError(f'{old.filename} was changed by hand; remove it manually')
            target.unlink()


# ---- jars the pack no longer lists ---------------------------------------------------
def stale_mods(s) -> list[Path]:
    """Jars in the server's mods folder that this pack does not list. The image only ever adds the
    files a pack names, so after a version change the old jars stay behind next to the new ones and
    the server runs a mix (Forge loads the highest version of a duplicate), which the players'
    pack-built clients then fail to match."""
    root = Path(s.data_path).resolve()
    folder = root / 'mods'
    if s.pack_source != 'custom' or folder.is_symlink() or not folder.is_dir() or not folder.resolve().is_relative_to(root):
        return []
    wanted = {m.filename.casefold() for m in s.custom_mods if m.server != 'unsupported'} | {n.casefold() for n in s.unmanaged_jars}
    return sorted(p for p in folder.iterdir()
                  if p.suffix == '.jar' and p.is_file() and not p.is_symlink()
                  and p.name.casefold() not in wanted
                  and not p.name.casefold().startswith('bluemap'))   # BlueMap is added by Mudhut, not listed in the pack


def set_aside_stale(s, stamp: str) -> tuple[list[str], str]:
    """Move stale jars to <data>/.mudhut/old-mods/<stamp>/ - out of the mods folder, never deleted.
    Returns (names moved, a reason when it declined to). A pack whose names do not match the folder
    at all is more likely a naming problem than leftovers, so a mass move is refused."""
    stale = stale_mods(s)
    if not stale:
        return [], ''
    total = sum(1 for p in (Path(s.data_path) / 'mods').iterdir() if p.suffix == '.jar')
    if len(stale) > max(10, total // 2):
        return [], f'{len(stale)} of {total} jars in the mods folder are not in the pack, which is too many to move automatically. Check the folder by hand.'
    dest = Path(s.data_path).resolve() / '.mudhut' / 'old-mods' / stamp
    dest.mkdir(parents=True, exist_ok=True)
    moved = []
    for p in stale:
        shutil.move(str(p), str(dest / p.name))
        moved.append(p.name)
    return moved, ''
