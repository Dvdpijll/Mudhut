"""Turn an existing docker-compose service (itzg/minecraft-server) into Mudhut settings.

Read-only: nothing is created. The result is a proposal the admin reviews on the normal
import page, with plain-words notes for everything that could not be carried across.
"""
import re
from typing import Optional

import yaml

from . import custom_server
from .models import LOADER_ENV

MAX_TEXT = 200_000
TYPES = {"VANILLA", "PAPER", "FABRIC", "QUILT", "NEOFORGE", "FORGE", "CUSTOM"}
# Settings Mudhut does not manage from a compose file, worth telling the admin about.
KNOWN_IGNORED = {"EULA", "TZ", "UID", "GID", "ENABLE_RCON", "RCON_PASSWORD", "RCON_PORT", "SERVER_PORT",
                 "USE_AIKAR_FLAGS", "INIT_MEMORY", "MAX_MEMORY", "ENABLE_WHITELIST", "ENFORCE_WHITELIST"}


class ComposeImportError(ValueError):
    pass


def _env(raw) -> dict[str, str]:
    if isinstance(raw, dict):
        return {str(k): "" if v is None else str(v) for k, v in raw.items()}
    out: dict[str, str] = {}
    for item in raw or []:
        k, _, v = str(item).partition("=")
        out[k.strip()] = v.strip()
    return out


def _heap_gb(value: str) -> Optional[float]:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([GgMmKk]?)[Bb]?", value.strip())
    if not m:
        return None
    n, unit = float(m[1]), m[2].lower()
    gb = n if unit == "g" else n / 1024 if unit == "m" else n / 1024 / 1024 if unit == "k" else n / 1024 / 1024 / 1024
    return round(max(1.0, min(64.0, gb)), 1)


def _flag(v: Optional[str], default: bool) -> bool:
    return default if v is None else v.strip().lower() in ("true", "1", "yes")


def _int(v: Optional[str], default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(v))) if v not in (None, "") else default
    except ValueError:
        return default


def _data_mount(volumes) -> Optional[str]:
    for v in volumes or []:
        if isinstance(v, dict):
            if v.get("target") == "/data":
                return str(v.get("source") or "")
            continue
        parts = str(v).split(":")
        if len(parts) >= 2 and parts[1] == "/data":
            return parts[0]
    return None


def parse(text: str, servers_root: str, service: str = "") -> dict:
    """Returns {services, service, settings, notes, data_path_ok}. Raises ComposeImportError."""
    if len(text) > MAX_TEXT:
        raise ComposeImportError("That file is too large to be a compose file.")
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ComposeImportError(f"That isn't valid YAML: {str(e).splitlines()[0]}") from e
    services = (doc or {}).get("services") if isinstance(doc, dict) else None
    if not isinstance(services, dict) or not services:
        raise ComposeImportError("No services found. Paste a compose file that has a 'services:' section.")
    candidates = [n for n, d in services.items() if isinstance(d, dict) and "minecraft-server" in str(d.get("image", ""))]
    if not candidates:
        raise ComposeImportError("None of the services uses the itzg/minecraft-server image, so there is nothing to read.")
    name = service if service in candidates else candidates[0]
    svc = services[name]
    env = _env(svc.get("environment"))
    notes: list[str] = []
    if len(candidates) > 1:
        notes.append("This file has several Minecraft services (" + ", ".join(candidates) + "); showing '" + name + "'.")

    kind = env.get("TYPE", "VANILLA").strip().upper()
    if kind in ("SPIGOT", "BUKKIT", "PURPUR", "FOLIA"):
        notes.append(f"Type {kind} is not supported by Mudhut; using Paper, which loads the same plugins.")
        kind = "PAPER"
    elif kind not in TYPES:
        notes.append(f"Type '{kind}' is not supported by Mudhut; set the type yourself before importing.")
        kind = "VANILLA"
    if env.get("MODPACK_PLATFORM") or env.get("CF_SLUG") or env.get("MODRINTH_MODPACK") or env.get("CF_PAGE_URL"):
        notes.append("This server installs a published modpack. Mudhut imports the folder as it is (mods included); "
                     "choose the pack source on the next page if you want Mudhut to manage it.")

    custom: dict = {}
    if kind == "CUSTOM":
        jar = env.get("CUSTOM_SERVER", "").strip()
        image_java = re.search(r"minecraft-server:java(\d+)", str(svc.get("image", "")))
        kept, dropped = [], []
        for tok in env.get("JVM_OPTS", "").split() + env.get("JVM_XX_OPTS", "").split():
            try:
                kept.append(custom_server.check_jvm_args(tok))
            except ValueError:
                dropped.append(tok)
        if dropped:
            notes.append("These Java arguments were not carried across (memory is set under Memory; quotes and other "
                         "special characters are not allowed): " + " ".join(dropped[:10]))
        custom = {"custom_jar": "", "jvm_args": " ".join(kept),
                  "java": image_java[1] if image_java and image_java[1] in ("8", "11", "17", "21", "25") else ""}
        if jar.startswith("/data/") or re.fullmatch(r"[A-Za-z0-9._+\-]+\.jar", jar) or jar.startswith("https://"):
            custom["custom_jar"] = jar
        elif jar:
            notes.append(f"The server jar '{jar}' is outside the server folder; copy it in and name it under Jar to run.")
        if env.get("GENERIC_PACK") or env.get("GENERIC_PACKS"):
            notes.append("This compose file downloads and unzips a server pack on every start. Mudhut does not do that yet: "
                         "unzip the pack into the server folder yourself before importing.")
        if not custom["java"]:
            notes.append("Choose the Java version your server pack asks for.")
    heap = _heap_gb(env.get("MEMORY") or env.get("MAX_MEMORY") or "")
    loader_key = LOADER_ENV.get(kind)
    settings = {
        "type": kind,
        "version": "" if env.get("VERSION", "LATEST").upper() == "LATEST" else env.get("VERSION", ""),
        "loader_version": env.get(loader_key, "") if loader_key else "",
        "gamemode": env.get("MODE", "survival").lower() if env.get("MODE", "survival").lower() in
        ("survival", "creative", "adventure", "spectator") else "survival",
        "difficulty": env.get("DIFFICULTY", "normal").lower() if env.get("DIFFICULTY", "normal").lower() in
        ("peaceful", "easy", "normal", "hard") else "normal",
        "pvp": _flag(env.get("PVP"), True),
        "hardcore": _flag(env.get("HARDCORE"), False),
        "allow_flight": _flag(env.get("ALLOW_FLIGHT"), False),
        "command_blocks": _flag(env.get("ENABLE_COMMAND_BLOCK"), False),
        "view_distance": _int(env.get("VIEW_DISTANCE"), 12, 3, 32),
        "simulation_distance": _int(env.get("SIMULATION_DISTANCE"), 8, 3, 32),
        "spawn_protection": _int(env.get("SPAWN_PROTECTION"), 16, 0, 256),
        "max_players": _int(env.get("MAX_PLAYERS"), 10, 1, 200),
        "motd": env.get("MOTD", "")[:120],
        "online_mode": _flag(env.get("ONLINE_MODE"), True),
        "whitelist_enabled": _flag(env.get("ENABLE_WHITELIST"), True),
    }
    settings.update(custom)
    if heap is not None:
        settings["memory_gb"] = heap
    elif env.get("MEMORY") or env.get("MAX_MEMORY"):
        notes.append("The memory setting was not a plain size like 4G, so it was left at Mudhut's default.")
    if not settings["online_mode"]:
        notes.append("This server runs in offline mode. Mudhut's name proof needs online mode, so players are not "
                     "verified until you switch it on.")
    if not env.get("VERSION") and kind != "VANILLA":
        notes.append("No Minecraft version is pinned; Mudhut reads it from the world when you import the folder.")

    mount = _data_mount(svc.get("volumes"))
    root = servers_root.rstrip("/")
    data_path = ""
    ok = False
    if mount is None:
        notes.append("No volume is mounted at /data, so the world folder could not be found.")
    elif mount.startswith("."):
        notes.append(f"The data folder '{mount}' is relative to the compose file. Use its full path on the host.")
    elif mount.startswith(root + "/"):
        data_path, ok = mount, True
    else:
        data_path = mount
        notes.append(f"The data folder {mount} is outside {root}, where Mudhut works. Move or mount it there first.")
    ports = [str(p) for p in svc.get("ports") or []]
    if ports:
        notes.append("Published ports (" + ", ".join(ports) + ") are not copied. Mudhut routes players by address; "
                     "use a direct port in Settings only if you need one.")
    extra = sorted(k for k in env if k not in _MAPPED and k not in KNOWN_IGNORED)
    if extra:
        notes.append("Other settings not carried across: " + ", ".join(extra[:20]) + (" …" if len(extra) > 20 else "")
                     + ". Add what you still need under Settings > Advanced.")
    if svc.get("container_name"):
        notes.append(f"The old container '{svc['container_name']}' keeps running until you stop it. "
                     "Stop it before applying the Mudhut copy, or the two will fight over the same world.")
    return {"services": candidates, "service": name, "settings": settings, "data_path": data_path,
            "data_path_ok": ok, "notes": notes}


_MAPPED = {"TYPE", "VERSION", "MEMORY", "CUSTOM_SERVER", "JVM_OPTS", "JVM_XX_OPTS", "GENERIC_PACK", "GENERIC_PACKS", "MAX_MEMORY", "MODE", "DIFFICULTY", "PVP", "HARDCORE", "ALLOW_FLIGHT",
           "ENABLE_COMMAND_BLOCK", "VIEW_DISTANCE", "SIMULATION_DISTANCE", "SPAWN_PROTECTION", "MAX_PLAYERS", "MOTD", "ONLINE_MODE",
           "ENABLE_WHITELIST", *LOADER_ENV.values()}
