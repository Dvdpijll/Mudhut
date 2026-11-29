"""Available Minecraft and loader versions per server type, from each project's
official metadata. Cached for an hour - these lists change a few times a week."""
import re
import threading
import time
import xml.etree.ElementTree as ET
from typing import Callable

import requests

from . import outbound

UA = {"User-Agent": "mudhut (self-hosted Minecraft server manager)"}
TTL = 3600
_cache: dict[str, tuple[float, object]] = {}
_lock = threading.Lock()


class VersionError(Exception):
    pass


def _cached(key: str, fn: Callable[[], object]):
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < TTL:
            return hit[1]
    value = fn()
    with _lock:
        _cache[key] = (time.time(), value)
    return value


def _get(url: str, *, text: bool = False):
    try:
        r = outbound.get(url, headers=UA, timeout=15)
        r.raise_for_status()
    except requests.RequestException as e:
        raise VersionError(f"couldn't load versions from {url.split('/')[2]}: {e}") from e
    return r.text if text else r.json()


def _sort_key(v: str):
    """Newest first for both 1.21.10 and the year-based 26.1.2 scheme."""
    return [int(x) if x.isdigit() else -1 for x in re.split(r"[.-]", v)]


# ---- Minecraft versions per type --------------------------------------------------
def _vanilla() -> list[str]:
    d = _get("https://piston-meta.mojang.com/mc/game/version_manifest_v2.json")
    return [v["id"] for v in d["versions"] if v["type"] == "release"]


def _paper() -> list[str]:
    d = _get("https://fill.papermc.io/v3/projects/paper")
    out = [v for group in d["versions"].values() for v in group
           if re.fullmatch(r"\d+(\.\d+)*", v)]
    return sorted(set(out), key=_sort_key, reverse=True)


def _fabric() -> list[str]:
    return [v["version"] for v in _get("https://meta.fabricmc.net/v2/versions/game") if v.get("stable")]


def _quilt() -> list[str]:
    return [v["version"] for v in _get("https://meta.quiltmc.org/v3/versions/game") if v.get("stable")]


def neoforge_mc(v: str) -> str:
    """NeoForge versions encode Minecraft's: 21.1.172 -> 1.21.1, 21.0.x -> 1.21,
    and from the year scheme on 26.3.0.76 -> 26.3, 26.1.2.5 -> 26.1.2."""
    parts = v.split("-")[0].split(".")
    major, minor = int(parts[0]), int(parts[1])
    if major >= 26:
        patch = int(parts[2]) if len(parts) > 3 else 0
        return f"{major}.{minor}" + (f".{patch}" if patch else "")
    return f"1.{major}" + (f".{minor}" if minor else "")


def _neoforge_all() -> list[str]:
    return _get("https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge")["versions"]


def _neoforge() -> list[str]:
    mcs = set()
    for v in _neoforge_all():
        try:
            mcs.add(neoforge_mc(v))
        except (ValueError, IndexError):
            continue
    return sorted(mcs, key=_sort_key, reverse=True)


def _forge_all() -> list[tuple[str, str]]:
    xml = _get("https://maven.minecraftforge.net/net/minecraftforge/forge/maven-metadata.xml", text=True)
    out = []
    for el in ET.fromstring(xml).iter("version"):
        mc, _, loader = (el.text or "").partition("-")
        if mc and loader:
            out.append((mc, loader))
    return out


def _forge() -> list[str]:
    return sorted({mc for mc, _ in _forge_all() if re.fullmatch(r"\d+(\.\d+)*", mc)}, key=_sort_key, reverse=True)


MC_SOURCES = {"VANILLA": _vanilla, "CUSTOM": _vanilla, "PAPER": _paper, "FABRIC": _fabric, "QUILT": _quilt,
              "NEOFORGE": _neoforge, "FORGE": _forge}


def minecraft_versions(server_type: str) -> list[str]:
    fn = MC_SOURCES.get(server_type)
    if fn is None:
        raise VersionError(f"unknown type {server_type}")
    return _cached(f"mc:{server_type}", fn)


# ---- loader versions for one Minecraft version -----------------------------------------
def loader_versions(server_type: str, mc: str) -> list[dict]:
    """[{id, label, recommended}] newest first. Empty for types without a loader."""
    if server_type == "FABRIC":
        loaders = _cached("loader:fabric", lambda: _get("https://meta.fabricmc.net/v2/versions/loader"))
        rec = next((l["version"] for l in loaders if l.get("stable")), None)
        return [{"id": l["version"], "label": l["version"], "recommended": l["version"] == rec} for l in loaders[:40]]
    if server_type == "QUILT":
        loaders = _cached("loader:quilt", lambda: _get("https://meta.quiltmc.org/v3/versions/loader"))
        rel = [l for l in loaders if "-" not in l["version"]]
        return [{"id": l["version"], "label": l["version"], "recommended": i == 0} for i, l in enumerate(rel)]
    if server_type == "NEOFORGE":
        allv = _cached("loader:neoforge", _neoforge_all)
        match = [v for v in allv if _safe(neoforge_mc, v) == mc]
        match.sort(key=_sort_key, reverse=True)
        stable = [v for v in match if "beta" not in v]
        first = stable[0] if stable else (match[0] if match else None)
        return [{"id": v, "label": v + (" (beta)" if "beta" in v else ""), "recommended": v == first} for v in match]
    if server_type == "FORGE":
        allv = _cached("loader:forge", _forge_all)
        promos = _cached("forge:promos", lambda: _get(
            "https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json")["promos"])
        rec = promos.get(f"{mc}-recommended") or promos.get(f"{mc}-latest")
        match = sorted({l for m, l in allv if m == mc}, key=_sort_key, reverse=True)
        return [{"id": l, "label": l + (" (recommended)" if l == rec else ""), "recommended": l == rec} for l in match]
    return []


def _safe(fn, v):
    try:
        return fn(v)
    except (ValueError, IndexError):
        return None
