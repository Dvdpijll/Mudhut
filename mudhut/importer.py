"""Read an existing server folder so it can be adopted without losing anything.

Adoption matters because Mudhut synchronises whitelist.json / ops.json from its
own lists on every start - so the existing lists must be imported first, or the
first apply would empty them.
"""
import gzip
import json
import re
import struct
from pathlib import Path
from typing import Callable, Optional


def _props(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = unescape(v.strip())
    return out


_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "f": "\f"}


def unescape(v: str) -> str:
    """Java .properties escapes: \\uXXXX (how colour codes are stored), \\n \\t \\r \\f,
    and backslash before any other character (\\: \\= \\\\)."""
    def sub(m: re.Match) -> str:
        if m.group(1):
            return chr(int(m.group(1), 16))
        c = m.group(2)
        return _ESCAPES.get(c, c)
    return re.sub(r"\\(?:u([0-9a-fA-F]{4})|(.))", sub, v)


def _json_list(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    return [{"uuid": e["uuid"], "name": e.get("name", "?")}
            for e in data if isinstance(e, dict) and e.get("uuid")]


def _bool(v: str | None, default: bool) -> bool:
    return default if v is None else v.lower() == "true"


def _int(v: str | None, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(v))) if v is not None else default
    except ValueError:
        return default


def _launcher_from(jars: list[str], has_args: bool) -> Optional[dict]:
    """The settings that run a pack with its own launcher, from the jar names in its top folder."""
    jars = sorted(jars)
    patch = next((j for j in jars if "forgepatches" in j.lower()), None)
    if not patch:
        return None      # a java9args.txt alone doesn't say which jar launches the pack: leave the type to the admin
    out = {"type": "CUSTOM", "custom_jar": patch, "java": "21"}
    out["jvm_args"] = " ".join(["-Dfml.readTimeout=180"] + ["@java9args.txt"] * has_args)
    forge = next((j for j in jars if j.lower().startswith("forge-")), "")
    m = re.match(r"forge-(1\.\d+(?:\.\d+)?)-", forge, re.I)
    if m:
        out["version"] = m[1]
    return out


def _custom_launcher(folder: Path) -> Optional[dict]:
    """A server pack with its own launcher (GregTech New Horizons and similar): a Forge-patches jar and/or the
    Java 9+ arguments file sit in the folder. Returns the settings that run it, or None."""
    return _launcher_from([p.name for p in folder.glob("*.jar")], (folder / "java9args.txt").is_file())


def zips_in(folder: Path, limit: int = 8) -> list[dict]:
    """.zip files lying directly in a folder (a server pack someone copied there). Never follows links."""
    out = []
    try:
        for p in sorted(folder.glob("*.zip"), key=lambda p: p.name.lower()):
            if p.is_file() and not p.is_symlink():
                out.append({"name": p.name, "size": p.stat().st_size})
    except OSError:
        pass
    return out[:limit]


def describe_zip(top_level: set[str], has_file: Callable[[str], bool]) -> dict:
    """What a zip's top-level contents are, in words, plus the settings a pack of that kind needs.
    `top_level` = names directly inside the pack (a wrapping folder already dropped)."""
    jars = [n for n in top_level if n.lower().endswith(".jar") and has_file(n)]
    launcher = _launcher_from(jars, "java9args.txt" in top_level)
    lower = {n.lower() for n in top_level}
    if launcher:
        return {"kind": "launcher-pack", "label": "A server pack with its own launcher (like GregTech New Horizons)",
                "settings": launcher}
    if any(n.startswith("forge-") and n.endswith("-universal.jar") for n in lower) or {"mods", "libraries"} <= lower:
        return {"kind": "modded-server", "label": "A modded server folder (mods and libraries). Pick its loader and version after unpacking.",
                "settings": {}}
    if "server.properties" in lower or "level.dat" in lower or any(n.lower().startswith("world") for n in top_level):
        return {"kind": "world", "label": "A server folder with its world and settings", "settings": {}}
    return {"kind": "unknown", "label": "Unpacks fine, but Mudhut cannot tell what kind of server it is", "settings": {}}


def _guess_type(folder: Path) -> str:
    if _custom_launcher(folder):
        return "CUSTOM"
    names = " ".join(p.name.lower() for p in folder.glob("*.jar"))
    names += " " + " ".join(p.name.lower() for p in folder.glob(".*"))
    for needle, kind in (("neoforge", "NEOFORGE"), ("fabric", "FABRIC"), ("quilt", "QUILT"),
                         ("paper", "PAPER"), ("forge", "FORGE")):
        if needle in names:
            return kind
    return "VANILLA"


def _nbt(buf: bytes, pos: int, tag: int):
    """Read one NBT payload; returns (value, new position). Only compounds,
    strings and ints are kept - everything else is skipped over."""
    fixed = {1: 1, 2: 2, 3: 4, 4: 8, 5: 4, 6: 8}
    if tag in fixed:
        val = struct.unpack_from(">i", buf, pos)[0] if tag == 3 else None
        return val, pos + fixed[tag]
    if tag == 8:
        (n,) = struct.unpack_from(">H", buf, pos)
        return buf[pos + 2:pos + 2 + n].decode("utf-8", "replace"), pos + 2 + n
    if tag in (7, 11, 12):
        (n,) = struct.unpack_from(">i", buf, pos)
        return None, pos + 4 + n * {7: 1, 11: 4, 12: 8}[tag]
    if tag == 9:
        inner, n = struct.unpack_from(">bi", buf, pos)
        pos += 5
        for _ in range(max(n, 0)):
            _, pos = _nbt(buf, pos, inner)
        return None, pos
    if tag == 10:
        out = {}
        while True:
            t = buf[pos]
            pos += 1
            if t == 0:
                return out, pos
            name, pos = _nbt(buf, pos, 8)
            out[name], pos = _nbt(buf, pos, t)
    raise ValueError(f"bad NBT tag {tag}")


def world_version(level_dat: Path) -> Optional[str]:
    """The Minecraft version a world was last saved with (level.dat Data.Version.Name).
    None for worlds older than 1.9 or anything unreadable."""
    try:
        buf = gzip.decompress(level_dat.read_bytes())
        root, _ = _nbt(buf, 3 + struct.unpack_from(">H", buf, 1)[0], 10)
        name = root["Data"]["Version"]["Name"]
    except (OSError, EOFError, ValueError, KeyError, TypeError, IndexError, struct.error):
        return None
    return name if isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9._+-]{1,20}", name) else None


def folders(root: str) -> list[dict]:
    """The folders under the servers root, for the import picker: which look like a
    Minecraft server, and what version their world was last saved on. Cheap enough
    to run on every open - it reads two small files per folder, never walks a world."""
    out = []
    base = Path(root)
    if not base.is_dir():
        return out
    for p in sorted(base.iterdir(), key=lambda p: p.name.lower()):
        name = p.name
        if (name.startswith(".") or ".before-restore-" in name or name.endswith(".mudhut-restore")
                or not p.is_dir() or p.is_symlink()):
            continue
        props = _props(p / "server.properties")
        level = props.get("level-name", "world")
        has_world = (p / level).is_dir()
        out.append({
            "name": name, "path": f"{root.rstrip('/')}/{name}",
            "is_server": (p / "server.properties").is_file() or has_world,
            "world_version": world_version(p / level / "level.dat") if has_world else None,
            "motd": unescape(props.get("motd", ""))[:120],
            "has_mods": (p / "mods").is_dir(),
            "zips": zips_in(p, 4),
        })
    return out


def inspect(data_path: str) -> dict:
    folder = Path(data_path)
    if not folder.is_dir():
        raise FileNotFoundError(f"{data_path} doesn't exist (or isn't mounted into Mudhut)")
    p = _props(folder / "server.properties")
    level = p.get("level-name", "world")
    found_version = world_version(folder / level / "level.dat")
    settings = {
        "data_path": data_path,
        "type": _guess_type(folder),
        # Blank = unknown: the page then makes the admin pick, rather than
        # defaulting to the newest version (which would upgrade the world).
        "version": found_version or "",
        "gamemode": p.get("gamemode", "survival") if p.get("gamemode") in
        ("survival", "creative", "adventure", "spectator") else "survival",
        "difficulty": p.get("difficulty", "normal") if p.get("difficulty") in
        ("peaceful", "easy", "normal", "hard") else "normal",
        "pvp": _bool(p.get("pvp"), True),
        "hardcore": _bool(p.get("hardcore"), False),
        "allow_flight": _bool(p.get("allow-flight"), False),
        "command_blocks": _bool(p.get("enable-command-block"), False),
        "view_distance": _int(p.get("view-distance"), 12, 3, 32),
        "simulation_distance": _int(p.get("simulation-distance"), 8, 3, 32),
        "spawn_protection": _int(p.get("spawn-protection"), 16, 0, 256),
        "max_players": _int(p.get("max-players"), 10, 1, 200),
        "motd": p.get("motd", "")[:120],
        "whitelist_enabled": _bool(p.get("white-list"), True),
        "online_mode": _bool(p.get("online-mode"), True),
        "extra_env": {} if level == "world" else {"LEVEL": level},
    }
    custom = _custom_launcher(folder)
    if custom:
        # The world's own files can't name a pre-1.9 version, but the pack's Forge jar can.
        settings.update({k: v for k, v in custom.items() if k != "version" or not found_version})
        if "memory_gb" not in settings:
            settings["memory_gb"] = 6
    return {
        "settings": settings,
        "whitelist": _json_list(folder / "whitelist.json"),
        "ops": _json_list(folder / "ops.json"),
        "has_world": (folder / level).is_dir(),
        "level_name": level,
        "world_version": found_version,
        "has_mods": (folder / "mods").is_dir() and any((folder / "mods").glob("*.jar")),
    }
