"""Client-only settings and verified add-on ZIPs for worlds without a complete custom pack."""
import hashlib
import json
import re
import tempfile
import time
import zipfile
from contextlib import closing
from pathlib import Path, PurePosixPath

import requests

from . import importer, personal
from .extras import ExtraError, ExtraFile
from .models import LOADER_ENV, ServerSettings

PROFILE = '_client_profile'
CHOICES = ('FABRIC', 'FORGE', 'QUILT', 'NEOFORGE', 'VANILLA')
clock = time.monotonic


def installed_version(data_path):
    """Prefer the saved world's version, then Minecraft's own last startup marker."""
    try:
        found = importer.inspect(data_path).get('world_version')
    except (OSError, ValueError):
        found = None
    if found:
        return found
    root = Path(data_path).resolve()
    log = root / 'logs/latest.log'
    try:
        if not log.resolve().is_relative_to(root):
            return None
        with log.open('rb') as stream:
            header = stream.read(262144).decode('utf-8', errors='replace')
    except OSError:
        return None
    matches = re.findall(r'^\[[^\r\n\]]{1,50}\] \[Server thread/INFO\]: Starting minecraft server version ([A-Za-z0-9._+-]{1,20})\r?$', header, re.M)
    return matches[-1] if matches else None


def full_pack(live: ServerSettings) -> bool:
    return live.pack_source == 'custom' and bool(live.pack_snapshot)


def editable(live: ServerSettings) -> bool:
    return not full_pack(live) and live.type not in LOADER_ENV


def context(live: ServerSettings, chosen=None) -> ServerSettings:
    """A player's client profile; never save this as server settings or Apply it."""
    minecraft = live.version
    if not minecraft or minecraft.upper() == 'LATEST':
        minecraft = installed_version(live.data_path)
        if not minecraft:
            raise ExtraError("The world's Minecraft version isn't known yet. Ask an admin to check its version before picking extras.")
    if chosen is not None and chosen not in CHOICES:
        raise ExtraError('Choose Fabric, Forge, Quilt, NeoForge or resource packs only')
    if not editable(live):
        if chosen is not None and chosen != live.type:
            raise ExtraError("This world's pack needs its existing client loader. Keep that loader for your extras.")
        loader = live.type
    else:
        loader = chosen or ('FABRIC' if live.type in ('VANILLA', 'PAPER') else 'VANILLA')
    return live.model_copy(update={'type': loader, 'version': minecraft})


def choice(db, pid, sid):
    row = db.one("SELECT resolved FROM player_extras WHERE player_id=? AND server_id=? AND source='marker' AND project_id=?",
                 (pid, sid, PROFILE))
    if row:
        try:
            value = json.loads(row['resolved']).get('loader')
            return value if value in CHOICES else None
        except (ValueError, AttributeError):
            pass
    return None


def settings_for(db, pid, sid, live):
    return context(live, choice(db, pid, sid) if editable(live) else None)


def save_choice(db, pid, sid, live, loader):
    context(live, loader)  # validates both the choice and any fixed pack loader
    now = time.time()
    db.x("INSERT OR REPLACE INTO player_extras(player_id,server_id,project_id,source,kind,resolved,warn,for_minecraft,"
         "for_loader,state,added_at,checked_at) VALUES(?,?,?,'marker','mod',?,'','','','ready',?,?)",
         (pid, sid, PROFILE, json.dumps({'loader': loader}), now, now))
    db.x("UPDATE player_extras SET state='waiting' WHERE player_id=? AND server_id=? AND source='own' AND kind='mod' "
         "AND for_loader!=?", (pid, sid, loader))


def description(live, client):
    return {'minecraft': client.version, 'loader': client.type, 'editable': editable(live),
            'loaders': list(CHOICES) if editable(live) else [client.type],
            'download': 'mrpack' if full_pack(live) else 'zip', 'auto_update': full_pack(live),
            'shader_note': 'Shader packs also need a compatible shader renderer, such as Iris or Oculus, installed in your client.'}


README = """Mudhut personal client extras

Install the server's original modpack or matching Minecraft client first.
This ZIP contains only your chosen extras; it is not a complete modpack and
must not be imported as a new Prism instance.

In Prism, open your existing instance's Minecraft Folder. Copy the mods,
resourcepacks and shaderpacks folders from this ZIP into that folder.
Keep existing files if a filename conflicts; do not overwrite a required
modpack file with a different version. Remove conflicting extras in Mudhut.
Removing an extra here does not remove a copy you installed manually.

Client mods need the loader selected on your setup page, for exactly the
world's Minecraft version. Shader packs also need a compatible client shader
renderer (for example Iris or Oculus). A shader pack alone is not a renderer.
Enable resource packs / shaders in Minecraft's Options after installing them.
Nothing in this ZIP changes the server or its worlds.
"""


def build_zip(picked, directory, max_mb, get=None):
    """Download verified, bounded client files. Caller deletes the returned temp file after sending it."""
    get = get or requests.get
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    files = {}
    cap = max_mb * 1024 * 1024
    for extra in picked:
        for file in extra.files:
            try:
                file = ExtraFile.model_validate(file.model_dump())
            except ValueError as error:
                raise ExtraError('An extra has invalid file metadata. Remove it and add it again.') from error
            parts = PurePosixPath(file.path).parts
            if (len(parts) != 2 or parts[0] not in ('mods', 'resourcepacks', 'shaderpacks')
                    or parts[1] in ('.', '..') or '\\' in file.path):
                raise ExtraError('An extra has an unsafe filename. Remove it and add it again.')
            if not personal.trusted_cdn(file.url):
                raise ExtraError('An extra has an untrusted download address. Remove it and add it again.')
            key = file.path.casefold()
            previous = files.get(key)
            if previous is not None and (previous.sha512, previous.sha1, previous.size) != (file.sha512, file.sha1, file.size):
                raise ExtraError('Two extras need different files with the same name. Remove one of them first.')
            files[key] = file
    if sum(file.size for file in files.values()) > cap:
        raise ExtraError('Your extras exceed this world\'s download limit')
    handle = tempfile.NamedTemporaryFile(prefix='extras-', suffix='.zip', dir=directory, delete=False)
    path = Path(handle.name)
    handle.close()
    try:
        total = 0
        deadline = clock() + 70
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_STORED) as archive:
            archive.writestr('README.txt', README)
            for file in files.values():
                if clock() >= deadline:
                    raise ExtraError('The extras download is taking too long. Try fewer extras at a time.')
                sha1, sha512, size = hashlib.sha1(), hashlib.sha512(), 0
                with closing(get(file.url, stream=True, timeout=(5, 15), allow_redirects=False)) as response:
                    if response.status_code != 200:
                        raise ExtraError('An extra could not be downloaded from Modrinth. Try again later.')
                    with archive.open(file.path, 'w') as target:
                        for chunk in response.iter_content(chunk_size=65536):
                            if not chunk:
                                continue
                            if clock() >= deadline:
                                raise ExtraError('The extras download is taking too long. Try fewer extras at a time.')
                            size += len(chunk)
                            total += len(chunk)
                            if size > file.size or total > cap:
                                raise ExtraError('An extra is larger than its verified size. Remove it and add it again.')
                            sha1.update(chunk)
                            sha512.update(chunk)
                            target.write(chunk)
                if size != file.size or sha1.hexdigest() != file.sha1 or sha512.hexdigest() != file.sha512:
                    raise ExtraError('An extra failed its download checksum. Try again later.')
        return path
    except Exception as error:
        path.unlink(missing_ok=True)
        if isinstance(error, requests.RequestException):
            raise ExtraError("Couldn't download an extra from Modrinth just now. Try again later.") from error
        raise
