"""Live maps with BlueMap: a 3D map of each world in the browser.

Two ways to make the map, picked per server (see ``mode``):

* ``mod``: BlueMap runs inside the server as a mod or plugin. The map follows the
  world as it changes and shows where everyone is right now. Only for plain
  loader servers on a Minecraft version the pinned BlueMap build supports.
* ``render``: Mudhut runs the BlueMap command-line renderer in a throwaway
  container now and then. It works for every server (vanilla, older versions,
  modpacks), but there are no live player dots.

Both write the same files to ``<world folder>/bluemap/web``. Mudhut serves the
map viewer from its OWN pinned copy of the BlueMap web app and reads only map
data from the world folder: a mod in the world could rewrite anything in there,
and a page served from Mudhut's address must never run code from it.
"""
import hashlib
import io
import json
import os
import re
import shutil
import threading
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional

from .models import ServerSettings, modrinth_projects

BLUEMAP_VERSION = "5.29"
_RELEASE = f"https://github.com/BlueMap-Minecraft/BlueMap/releases/download/v{BLUEMAP_VERSION}"
WEBAPP_URL = f"{_RELEASE}/bluemap-{BLUEMAP_VERSION}-webapp.zip"
WEBAPP_SHA256 = "18680e9414cfc77779e1f21fb4b030e952534a80fdce49b732d8b474c7ad83fc"
CLI_URL = f"{_RELEASE}/bluemap-{BLUEMAP_VERSION}-cli.jar"
CLI_SHA256 = "e830767fa6364b52b9310fb598508ebde7eec5ebe8360a989e240d991af89a3a"
RENDER_IMAGE = "eclipse-temurin:25-jre"   # plain Java; the renderer jar lives in the world folder
CLI_NAME = f"bluemap-{BLUEMAP_VERSION}-cli.jar"
FABRIC_API = "P7dR8mSH"   # the BlueMap Fabric build needs it

# The Modrinth builds of BLUEMAP_VERSION, by server type, and the Minecraft versions
# each one supports. Pinned (not looked up) so Apply never depends on Modrinth's
# answer, and the map data always matches the web app Mudhut serves.
_ALL = ("26.1", "26.1.1", "26.1.2", "26.2", "26.3")
MOD_BUILDS = {
    "FABRIC": ("SX74rxzP", _ALL),
    "QUILT": ("SX74rxzP", _ALL),       # Quilt loads Fabric mods
    "NEOFORGE": ("kknWg6rw", _ALL),
    "FORGE": ("VRB0pxUE", _ALL),
    "PAPER": ("uHQIrUdf", ("26.1.1", "26.1.2", "26.2", "26.3")),
}

LIVE_PORT = 8100            # BlueMap's own web server inside the container; never published
RENDER_EVERY = 30 * 60      # a render runs at most this often per server, and only if the world changed
RENDER_TIMEOUT = 6 * 3600   # a first render of a huge world is slow; after that only changes are drawn
RENDER_MEMORY_MB = 2048
RENDER_CPUS = 1         # one core: the map must never compete with the game for CPU


def mode(s: ServerSettings) -> str:
    """'mod' when BlueMap can run inside this server, otherwise 'render'."""
    build = MOD_BUILDS.get(s.type)
    if s.pack_source in ("none", "custom") and build and s.version in build[1]:
        return "mod"
    return "render"


def describe(s: ServerSettings) -> str:
    if mode(s) == "mod":
        return "BlueMap runs inside the server: the map keeps itself up to date and shows where everyone is."
    why = ("modpacks" if s.pack_source != "none" else
           "vanilla servers" if s.type == "VANILLA" else f"{s.type.title()} {s.version or 'LATEST'}")
    return (f"For {why}, Mudhut draws the map itself, at most every {RENDER_EVERY // 60} minutes "
            "while the world is changing and nobody is playing on a managed server. "
            "Rendering pauses when someone joins, uses at most one CPU core and yields CPU time to games. "
            "Player positions aren't shown.")


def level_name(data_path: str) -> str:
    try:
        for line in (Path(data_path) / "server.properties").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("level-name="):
                name = line.split("=", 1)[1].strip()
                # A level name is a folder inside the world: never let it climb out.
                if name and re.fullmatch(r"[A-Za-z0-9 _.-]{1,64}", name) and name not in (".", ".."):
                    return name
    except OSError:
        pass
    return "world"


def config_dir(s: ServerSettings) -> Path:
    """Where the mod/plugin reads its config inside the world folder."""
    data = Path(s.data_path)
    return data / "plugins" / "BlueMap" if s.type == "PAPER" else data / "config" / "bluemap"


def web_root(data_path: str) -> Path:
    return Path(data_path) / "bluemap" / "web"


def has_map(data_path: str) -> bool:
    return (web_root(data_path) / "settings.json").is_file()


# ---- mod mode ----------------------------------------------------------------------------

def _managed_by_image(data: Path, jar: str) -> bool:
    """Whether the server image downloaded this jar itself (it keeps a manifest of
    them, and deletes them when they leave MODRINTH_PROJECTS)."""
    for f in (data / ".modrinth-manifest.json", data / "mods" / ".modrinth-manifest.json"):
        try:
            if jar in f.read_text(encoding="utf-8", errors="replace"):
                return True
        except OSError:
            continue
    return False


def mod_env(s: ServerSettings) -> dict[str, str]:
    """Env to add to the server so the image installs BlueMap. Entries are marked '?'
    (optional): if Modrinth is down, the server still starts, just without a map."""
    build_id, _ = MOD_BUILDS[s.type]
    projects = modrinth_projects(s)
    projects = [p for p in projects if p.split(":")[0].rstrip("?").lower() != "bluemap"]
    projects.append(f"bluemap?:{build_id}")
    if s.type in ("FABRIC", "QUILT"):
        named = any(p.split(":")[0].rstrip("?").lower() in ("fabric-api", FABRIC_API.lower()) for p in projects)             or (s.pack_source == "custom" and any(m.slug == "fabric-api" and m.server != "unsupported" for m in s.custom_mods))
        # A Fabric API jar someone dropped in by hand stays theirs: a second copy
        # from the image would stop the server from starting.
        mods = Path(s.data_path) / "mods"
        by_hand = any(not _managed_by_image(Path(s.data_path), j.name)
                      for j in (mods.glob("fabric-api*.jar") if mods.is_dir() else ()))
        if not named and not by_hand:
            projects.append("fabric-api?")
    return {"MODRINTH_PROJECTS": ",".join(projects)}


CORE_CONF = """# Written by Mudhut. accept-download lets BlueMap fetch Minecraft's textures from Mojang.
accept-download: true
data: "bluemap"
render-thread-count: 1
scan-for-mod-resources: true
metrics: false
"""


def prepare_mod(s: ServerSettings, owner: Optional[tuple[int, int]]) -> None:
    """BlueMap won't draw anything until accept-download is true. Write that before
    the first start (BlueMap fills in every other setting with its defaults)."""
    d = config_dir(s)
    core = d / "core.conf"
    if core.is_file():
        text = core.read_text(encoding="utf-8", errors="replace")
        fixed = re.sub(r"(?m)^(\s*accept-download\s*:\s*)false\b", r"\1true", text)
        if fixed != text:
            _write(core, fixed, owner, Path(s.data_path))
        return
    _write(core, CORE_CONF, owner, Path(s.data_path))


# ---- render mode -------------------------------------------------------------------------
_MAP_COMMON = """storage: "file"
render-edges: true
enable-perspective-view: true
enable-flat-view: true
enable-free-flight-view: true
enable-hires: true
render-mask: [
  {
  }
"""

_MAPS = {
    "overworld": ("minecraft:overworld", "Overworld", 0, '"#7dabff"', '"#000000"', 1, 0.1, 55, ""),
    "nether": ("minecraft:the_nether", "Nether", 100, '"#290000"', '"#150000"', 1, 0.6, -10000,
               "  {\n    subtract: true\n    min-y: 90\n    max-y: 127\n  }\n"),
    "end": ("minecraft:the_end", "End", 200, '"#080010"', '"#080010"', 0, 0.6, -10000, ""),
}


def render_files(s: ServerSettings) -> dict[str, str]:
    """Config files for the renderer, relative to <world>/bluemap/config. Paths are
    the ones the render container sees: the world folder is mounted at /data."""
    level = level_name(s.data_path)
    data = Path(s.data_path)
    files = {
        "core.conf": ('accept-download: true\ndata: "/data/bluemap/data"\nrender-thread-count: 1\n'
                      'scan-for-mod-resources: true\nmetrics: false\n'
                      'log: { file: "/data/bluemap/data/logs/render.log", append: false }\n'),
        "webapp.conf": 'enabled: true\nwebroot: "/data/bluemap/web"\nupdate-settings-file: true\nuse-cookies: true\n',
        "webserver.conf": 'enabled: false\nwebroot: "/data/bluemap/web"\nport: 8100\n',
        "storages/file.conf": 'storage-type: file\nroot: "/data/bluemap/web/maps"\ncompression: gzip\n',
    }
    for key, (dim, name, sort, sky, void, sky_light, ambient, caves, mask) in _MAPS.items():
        # Paper and old Bukkit servers keep the Nether and End in their own folders.
        own = {"nether": f"{level}_nether", "end": f"{level}_the_end"}.get(key)
        world = own if own and (data / own).is_dir() else level
        files[f"maps/{key}.conf"] = (
            f'world: "/data/{world}"\ndimension: "{dim}"\nname: "{name}"\nsorting: {sort}\n'
            f"start-pos: {{ x: 0, z: 0 }}\nsky-color: {sky}\nvoid-color: {void}\nsky-light: {sky_light}\n"
            f"ambient-light: {ambient}\nremove-caves-below-y: {caves}\ncave-detection-ocean-floor: -5\n"
            + _MAP_COMMON + mask + "]\n")
    return files


def prepare_render(s: ServerSettings, owner: Optional[tuple[int, int]]) -> Path:
    base = Path(s.data_path) / "bluemap" / "config"
    for rel, text in render_files(s).items():
        _write(base / rel, text, owner, Path(s.data_path))
    return base


def render_command(s: ServerSettings, mc_version: Optional[str], *, full: bool = False) -> list[str]:
    cmd = ["java", f"-Xmx{RENDER_MEMORY_MB - 512}m", "-jar", f"/data/bluemap/{CLI_NAME}",
           "-c", "/data/bluemap/config", "-r", "-g"]
    if mc_version:
        cmd += ["-v", mc_version]
    if (Path(s.data_path) / "mods").is_dir():
        cmd += ["-n", "/data/mods"]     # modded blocks get their real textures
    if full:
        cmd.append("-f")
    return cmd




def world_changed_at(s: ServerSettings) -> float:
    """Newest change to any region file: cheap (one listing per dimension folder)."""
    data = Path(s.data_path)
    level = level_name(s.data_path)
    newest = 0.0
    roots = [data / level, data / f"{level}_nether", data / f"{level}_the_end"]
    for root in roots:
        if not root.is_dir():
            continue
        for region in [root / "region", root / "DIM-1" / "region", root / "DIM1" / "region",
                       *root.glob("dimensions/*/*/region")]:
            try:
                with os.scandir(region) as it:
                    for e in it:
                        if e.name.endswith(".mca"):
                            newest = max(newest, e.stat().st_mtime)
            except OSError:
                continue
    return newest


def ensure_cli(data_dir: Path, s: ServerSettings, owner: Optional[tuple[int, int]], fetch=None) -> Path:
    """Put the pinned renderer jar in <world>/bluemap/. The render container only
    mounts the world folder (Mudhut can't know the host path of its own data
    folder), so the jar has to live there. One download, kept in Mudhut's data."""
    target = Path(s.data_path) / "bluemap" / CLI_NAME
    if target.is_file() and _sha(target.read_bytes()) == CLI_SHA256:
        return target
    cache = data_dir / "bluemap-cli" / CLI_NAME
    raw = cache.read_bytes() if cache.is_file() else b""
    if _sha(raw) != CLI_SHA256:
        raw = (fetch or _download)(CLI_URL)
        if _sha(raw) != CLI_SHA256:
            raise RuntimeError("the BlueMap renderer download didn't match its checksum")
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(raw)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".mudhut-tmp")
    tmp.write_bytes(raw)
    os.replace(tmp, target)
    if owner and hasattr(os, "chown"):
        for p in (target, target.parent):
            try:
                os.chown(p, *owner)  # type: ignore[attr-defined]
            except OSError:
                pass
    return target


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


# ---- the viewer --------------------------------------------------------------------------
_webapp_lock = threading.Lock()


def webapp_dir(data_dir: Path, fetch=None) -> Path:
    """Mudhut's own copy of the BlueMap web app, downloaded once and checked
    against its pinned hash."""
    target = data_dir / "bluemap-webapp" / BLUEMAP_VERSION
    if (target / "index.html").is_file():
        return target
    with _webapp_lock:
        if (target / "index.html").is_file():
            return target
        raw = (fetch or _download)(WEBAPP_URL)
        if hashlib.sha256(raw).hexdigest() != WEBAPP_SHA256:
            raise RuntimeError("the BlueMap web app download didn't match its checksum")
        tmp = target.with_name(target.name + ".part")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            for info in z.infolist():
                dest = (tmp / info.filename).resolve()
                if not dest.is_relative_to(tmp.resolve()):
                    raise RuntimeError("the BlueMap web app has a bad file path")
                if info.is_dir():
                    dest.mkdir(parents=True, exist_ok=True)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(z.read(info))
        shutil.rmtree(target, ignore_errors=True)
        tmp.rename(target)
    return target


def _download(url: str) -> bytes:
    from . import outbound
    data = bytearray()
    with outbound.get(url, headers={"User-Agent": "Mudhut"}, timeout=60, stream=True) as r:
        r.raise_for_status()
        for chunk in r.iter_content(65536):
            data.extend(chunk)
            if len(data) > 50_000_000:
                raise ValueError("Map download exceeds the size limit")
    return bytes(data)


def viewer_settings(data_path: str) -> Optional[dict]:
    """The map list from the world folder, cleaned: BlueMap's settings.json can name
    extra scripts and styles to load, which would run on Mudhut's own address."""
    try:
        raw = json.loads((web_root(data_path) / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    maps = [m for m in raw.get("maps") or [] if isinstance(m, str) and MAP_ID.fullmatch(m)]
    out = {k: v for k, v in raw.items() if isinstance(v, (bool, int, float)) or k == "version"}
    out.update({"maps": maps, "mapDataRoot": "maps", "liveDataRoot": "maps", "scripts": [], "styles": [],
                "useCookies": True})
    return out


MAP_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
# The only files the viewer reads from a world: tiles, map settings, textures, player heads.
DATA_FILE = re.compile(r"^[A-Za-z0-9_-]{1,64}/(?:settings\.json|textures\.json|live/(?:markers|players)\.json|"
                       r"tiles/\d+(?:/[xz]?-?\d+){1,12}\.(?:prbm|png)|assets/playerheads/[A-Za-z0-9-]{1,40}\.png)$")


def data_file(data_path: str, rel: str) -> Optional[tuple[Path, bool]]:
    """(file, is_gzipped) for a viewer request, or None. Only DATA_FILE shapes are
    ever served, so nothing else in the world folder can be read through the map."""
    if not DATA_FILE.match(rel):
        return None
    root = web_root(data_path) / "maps"
    for path, gz in ((root / (rel + ".gz"), True), (root / rel, False)):
        try:
            if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root.resolve()):
                return path, gz
        except OSError:
            continue
    return None


def _write(path: Path, text: str, owner: Optional[tuple[int, int]], world: Path) -> None:
    """Write a config file as the world folder's owner (and any folders made for it),
    so the server can still change it - Mudhut itself runs as root."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".mudhut-tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)
    if not owner or not hasattr(os, "chown"):
        return
    cur = path
    while cur != world and world in cur.parents:
        try:
            os.chown(cur, *owner)  # type: ignore[attr-defined]
        except OSError:
            pass
        cur = cur.parent
