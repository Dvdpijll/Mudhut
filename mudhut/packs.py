"""Look up modpacks and their versions on Modrinth and CurseForge, so switching
a server to a new pack version is "pick from a list", not "find a file ID"."""
from typing import Optional

import requests

from . import outbound

UA = {"User-Agent": "mudhut (self-hosted Minecraft server manager)"}
CF_GAME_MINECRAFT = 432
CF_CLASS_MODPACK = 4471


class PackError(Exception):
    pass


def _get(url: str, *, headers: Optional[dict] = None, params: Optional[dict] = None) -> object:
    try:
        r = outbound.get(url, headers={**UA, **(headers or {})}, params=params, timeout=15)
    except requests.RequestException as e:
        raise PackError(f"couldn't reach {url.split('/')[2]}: {e}") from e
    if r.status_code == 404:
        raise PackError("not found")
    if r.status_code in (401, 403):
        raise PackError("access denied - check the CurseForge API key")
    if r.status_code != 200:
        raise PackError(f"HTTP {r.status_code}")
    return r.json()


# ---- Modrinth -------------------------------------------------------------------
def modrinth_search(query: str) -> list[dict]:
    data = _get("https://api.modrinth.com/v2/search",
                params={"query": query, "limit": 12, "facets": '[["project_type:modpack"]]'})
    return [{"id": h["slug"], "title": h["title"], "summary": h.get("description", ""),
             "downloads": h.get("downloads", 0), "icon": h.get("icon_url")} for h in data["hits"]]


def modrinth_versions(project: str) -> dict:
    proj = _get(f"https://api.modrinth.com/v2/project/{project}")
    vers = _get(f"https://api.modrinth.com/v2/project/{project}/version")
    return {
        "project": {"id": proj["slug"], "title": proj["title"]},
        "versions": [{
            "id": v["id"],
            "name": v.get("version_number") or v.get("name"),
            "minecraft": (v.get("game_versions") or [""])[0],
            "loaders": v.get("loaders", []),
            "channel": v.get("version_type", "release"),
            "date": v.get("date_published", ""),
        } for v in vers],
    }


_mr_file_cache: dict[str, Optional[str]] = {}


def modrinth_mrpack_url(version_id: str) -> Optional[str]:
    """Direct .mrpack download for one pinned Modrinth version (Prism imports it by URL)."""
    if version_id not in _mr_file_cache:
        try:
            v = _get(f"https://api.modrinth.com/v2/version/{version_id}")
            files = v.get("files") or []
            primary = next((f for f in files if f.get("primary")), files[0] if files else None)
            _mr_file_cache[version_id] = primary["url"] if primary else None
        except PackError:
            return None  # don't cache failures
    return _mr_file_cache[version_id]


# ---- CurseForge -------------------------------------------------------------------
def _cf_headers(api_key: str) -> dict:
    if not api_key:
        raise PackError("set a CurseForge API key first (Settings > Integrations)")
    return {"x-api-key": api_key, "Accept": "application/json"}


def curseforge_search(query: str, api_key: str) -> list[dict]:
    data = _get("https://api.curseforge.com/v1/mods/search", headers=_cf_headers(api_key),
                params={"gameId": CF_GAME_MINECRAFT, "classId": CF_CLASS_MODPACK,
                        "searchFilter": query, "sortField": 2, "sortOrder": "desc", "pageSize": 12})
    return [{"id": m["slug"], "title": m["name"], "summary": m.get("summary", ""),
             "downloads": m.get("downloadCount", 0), "icon": (m.get("logo") or {}).get("thumbnailUrl")}
            for m in data["data"]]


def curseforge_versions(slug: str, api_key: str) -> dict:
    h = _cf_headers(api_key)
    found = _get("https://api.curseforge.com/v1/mods/search", headers=h,
                 params={"gameId": CF_GAME_MINECRAFT, "classId": CF_CLASS_MODPACK, "slug": slug})["data"]
    if not found:
        raise PackError(f"no CurseForge modpack called {slug}")
    mod = found[0]
    files = _get(f"https://api.curseforge.com/v1/mods/{mod['id']}/files", headers=h,
                 params={"pageSize": 50})["data"]
    channel = {1: "release", 2: "beta", 3: "alpha"}
    out = []
    for f in sorted(files, key=lambda f: f.get("fileDate", ""), reverse=True):
        mc = [g for g in f.get("gameVersions", []) if g[:1].isdigit()]
        out.append({
            "id": str(f["id"]),
            "name": f.get("displayName") or f.get("fileName"),
            "minecraft": mc[0] if mc else "",
            "loaders": [g.lower() for g in f.get("gameVersions", []) if g.lower() in ("forge", "neoforge", "fabric", "quilt")],
            "channel": channel.get(f.get("releaseType"), "release"),
            "date": f.get("fileDate", ""),
            "has_server_pack": bool(f.get("serverPackFileId")),
        })
    return {"project": {"id": mod["slug"], "title": mod["name"]}, "versions": out}
