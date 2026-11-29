"""Build-your-own modpack: find mods on Modrinth and pin the right file for a
server's Minecraft version and loader, with their required dependencies.

The pack is just a list of pinned files (``ServerSettings.custom_mods``). The
server installs them through the image's MODRINTH_PROJECTS (each pinned by
version id); players get the same list as an .mrpack and as packwiz files
(``custom_pack.build``), so both sides always match.
"""
import re
from typing import Callable, Optional

import requests

from . import outbound, packcheck

from .models import CustomMod

UA = {"User-Agent": "mudhut (self-hosted Minecraft server manager)"}
API = "https://api.modrinth.com/v2"
LOADER = {"PAPER": ["paper"], "FABRIC": ["fabric"], "QUILT": ["quilt", "fabric"], "NEOFORGE": ["neoforge"], "FORGE": ["forge"]}
MAX_DEPTH = 6


class ModError(Exception):
    pass


def _get(path: str, params: Optional[dict] = None):
    try:
        r = outbound.get(API + path, headers=UA, params=params, timeout=15)
    except requests.RequestException as e:
        raise ModError(f"couldn't reach Modrinth: {e}") from e
    if r.status_code == 404:
        raise ModError("not found on Modrinth")
    if r.status_code != 200:
        raise ModError(f"Modrinth said HTTP {r.status_code}")
    return r.json()


def loaders_for(server_type: str) -> list[str]:
    try:
        return LOADER[server_type]
    except KeyError:
        raise ModError("a pack needs Fabric, Quilt, NeoForge or Forge - change the server type in Settings") from None


def exact_first(hits: list[dict], query: str) -> list[dict]:
    """Hits whose title is exactly the query (ignoring case) first; otherwise the site's order."""
    q = query.strip().casefold()
    return sorted(hits, key=lambda h: h.get("title", "").strip().casefold() != q)


def search(query: str, mc: str, server_type: str, get: Optional[Callable] = None) -> list[dict]:
    import json
    get = get or _get
    loaders = loaders_for(server_type)
    facets = [["project_type:mod"], [f"categories:{l}" for l in loaders], [f"versions:{mc}"]]
    data = get("/search", {"query": query, "limit": 20, "facets": json.dumps(facets)})
    return exact_first([{"id": h["project_id"], "slug": h["slug"], "title": h["title"], "summary": h.get("description", ""),
             "author": h.get("author", ""), "downloads": h.get("downloads", 0), "icon": h.get("icon_url"),
             "client": h.get("client_side", "unknown"), "server": h.get("server_side", "unknown")}
            for h in data.get("hits", [])], query)


def _side(v: str) -> str:
    return v if v in ("required", "optional", "unsupported") else "required"


def _project(project: str, get: Callable) -> dict:
    proj = get(f"/project/{project}")
    if proj.get("project_type") != "mod":
        raise ModError(f"{proj.get('title', project)} isn't a mod (it's a {proj.get('project_type')})")
    return proj


def _fits(v: dict, mc: str, loaders: list[str]) -> bool:
    return mc in v.get("game_versions", []) and bool(set(v.get("loaders", [])) & set(loaders))


def versions_of(project: str, mc: str, server_type: str, get: Optional[Callable] = None) -> list[dict]:
    """Every file of one project that fits this Minecraft version + loader, newest first,
    so the admin can choose one (including betas and alphas)."""
    import json
    get = get or _get
    loaders = loaders_for(server_type)
    proj = _project(project, get)
    vers = get(f"/project/{proj['id']}/version", {"loaders": json.dumps(loaders), "game_versions": json.dumps([mc])})
    return [{"id": v["id"], "version_number": (v.get("version_number") or "")[:60], "name": (v.get("name") or "")[:100],
             "channel": v.get("version_type") if v.get("version_type") in ("beta", "alpha") else "release",
             "game_versions": v.get("game_versions", [])[:40], "loaders": v.get("loaders", [])[:6],
             "date": v.get("date_published", "")}
            for v in vers if _fits(v, mc, loaders)]


def resolve(project: str, mc: str, server_type: str, get: Optional[Callable] = None, version_id: str = "") -> tuple[CustomMod, list[str]]:
    """One file of one project for this Minecraft version + loader, and the project ids
    it requires. By default the newest (releases first; betas only if there's nothing
    else); with `version_id`, exactly that file, whatever its channel."""
    import json
    get = get or _get
    loaders = loaders_for(server_type)
    proj = _project(project, get)
    if version_id:
        pick = get(f"/version/{version_id}")
        if pick.get("project_id") != proj["id"]:
            raise ModError(f"that version belongs to a different mod than {proj['title']}")
        if not _fits(pick, mc, loaders):
            raise ModError(f"{proj['title']} {pick.get('version_number', '')} is not for Minecraft {mc} on {'/'.join(loaders)}")
    else:
        vers = get(f"/project/{proj['id']}/version", {"loaders": json.dumps(loaders), "game_versions": json.dumps([mc])})
        if not vers:
            raise ModError(f"{proj['title']} has no version for Minecraft {mc} on {'/'.join(loaders)}")
        pick = next((v for v in vers if v.get("version_type") == "release"), vers[0])
    files = pick.get("files") or []
    f = next((x for x in files if x.get("primary")), files[0] if files else None)
    if f is None or not f.get("hashes", {}).get("sha512") or not f.get("hashes", {}).get("sha1"):
        raise ModError(f"{proj['title']} {pick.get('version_number')} has no downloadable file")
    mod = CustomMod(
        project_id=proj["id"], slug=proj["slug"], title=proj["title"][:80], icon=(proj.get("icon_url") or "")[:300],
        version_id=pick["id"], version_number=(pick.get("version_number") or "")[:60],
        channel=pick.get("version_type") if pick.get("version_type") in ("beta", "alpha") else "release",
        filename=f["filename"], url=f["url"], sha1=f["hashes"]["sha1"], sha512=f["hashes"]["sha512"],
        size=int(f.get("size") or 0), server=_side(proj.get("server_side")),
        client="unsupported" if proj["slug"] in packcheck.SERVER_ONLY_TOOLS and _side(proj.get("server_side")) != "unsupported" else _side(proj.get("client_side")),
        game_versions=([mc] if mc in pick.get("game_versions", []) else []) + [g for g in pick.get("game_versions", []) if g != mc][:39],
        loaders=pick.get("loaders", [])[:6],
        dependencies=[{k:d.get(k) for k in ('project_id','version_id','dependency_type')} for d in pick.get('dependencies', [])][:256])
    # Some required pins carry only a version id. Resolve its project as well.
    # A pin to a file for another loader or Minecraft version can never be met here, so it is dropped and only the
    # project is required: Fossils and Archeology's Forge file pins More Hitboxes' FABRIC build, which made every
    # Forge Apply need "dependency override" (Foundry, 2026-11-07).
    for dep in mod.dependencies:
        if dep.get('dependency_type') == 'required' and dep.get('version_id'):
            try:
                pinned = get('/version/' + dep['version_id'])
            except ModError:
                if not dep.get('project_id'):
                    raise
                continue          # can't look it up now: keep the pin, the check will show it
            dep['project_id'] = dep.get('project_id') or pinned.get('project_id')
            if not _fits(pinned, mc, loaders):
                dep['version_id'] = None
    deps = [d["project_id"] for d in mod.dependencies
            if d.get("dependency_type") == "required" and d.get("project_id")]
    return mod, deps


def _grower(out: list[CustomMod], mc: str, server_type: str, get: Optional[Callable]):
    """walk(pid, needed_by, depth, pick) adds a project and everything it requires to `out`
    (mutated in place); returns the titles added so far. `pick` is an already resolved
    (mod, deps) for the first project, used when the admin chose a specific version."""
    have = {m.project_id: m for m in out}
    added: list[str] = []

    def walk(pid: str, needed_by: Optional[str], depth: int, pick=None) -> None:
        if depth > MAX_DEPTH:
            return
        if pid in have:
            m = have[pid]
            if needed_by and needed_by not in m.required_by:
                m2 = m.model_copy(update={"required_by": [*m.required_by, needed_by]})
                out[out.index(m)] = have[pid] = m2
            return
        mod, deps = pick or resolve(pid, mc, server_type, get)
        if mod.project_id in have:          # asked by slug, already there by id
            return walk(mod.project_id, needed_by, depth)
        if needed_by:
            mod = mod.model_copy(update={"required_by": [needed_by], "auto": True})
        have[mod.project_id] = mod
        out.append(mod)
        added.append(mod.title)
        for d in deps:
            walk(d, mod.project_id, depth + 1)

    return walk, added


def add(mods: list[CustomMod], project: str, mc: str, server_type: str, get: Optional[Callable] = None,
        version_id: str = "") -> tuple[list[CustomMod], list[str]]:
    """The pack with one mod (and whatever it needs) added. Returns (new list, titles added).
    With `version_id` the mod is that exact file and is marked pinned; its dependencies are
    resolved the usual way (newest release of each)."""
    out = list(mods)
    walk, added = _grower(out, mc, server_type, get)
    pick = None
    if version_id:
        mod, deps = resolve(project, mc, server_type, get, version_id)
        pick = (mod.model_copy(update={"pinned": True}), deps)
    walk(project, None, 0, pick)
    return out, added


def drop_unneeded(mods: list[CustomMod], owner: str, keep: set[str]) -> list[CustomMod]:
    """After `owner` switched files: dependencies it no longer requires lose it as a user,
    and any that nothing else needs (and the admin didn't pick) go, cascading."""
    stripped = {m.project_id for m in mods if m.auto and owner in m.required_by and m.project_id not in keep}
    out = [m.model_copy(update={"required_by": [u for u in m.required_by if u != owner]}) if m.project_id in stripped else m
           for m in mods]
    frontier = stripped
    while frontier:
        gone = {m.project_id for m in out if m.project_id in frontier and m.auto and not m.required_by}
        out = [m for m in out if m.project_id not in gone]
        frontier = {m.project_id for m in out if set(m.required_by) & gone}
        out = [m.model_copy(update={"required_by": [u for u in m.required_by if u not in gone]}) if m.project_id in frontier else m
               for m in out]
    return out


def change_version(mods: list[CustomMod], project_id: str, version_id: str, mc: str, server_type: str,
                   get: Optional[Callable] = None) -> tuple[list[CustomMod], list[str]]:
    """The pack with one Modrinth mod switched to an exact file (pinned, so updates keep it).
    What the new file requires is added; dependencies only the old file needed go away.
    Returns (new list, titles of dependencies added)."""
    target = next((m for m in mods if project_id in (m.project_id, m.slug)), None)
    if target is None:
        raise ModError("that mod isn't in the pack")
    if target.source != "modrinth":
        raise ModError("this mod comes from CurseForge - pick its file there")
    new, deps = resolve(target.project_id, mc, server_type, get, version_id)
    new = new.model_copy(update={"required_by": target.required_by, "auto": target.auto, "client": target.client,
                                 "server": target.server, "pinned": True})
    out = [new if m.project_id == target.project_id else m for m in mods]
    out = drop_unneeded(out, target.project_id, set(deps))
    walk, added = _grower(out, mc, server_type, get)
    for d in deps:
        walk(d, target.project_id, 1)
    return out, added


def set_pinned(mods: list[CustomMod], project_id: str, pinned: bool) -> list[CustomMod]:
    """Keep (or stop keeping) a mod on the version it has now."""
    if not any(project_id in (m.project_id, m.slug) for m in mods):
        raise ModError("that mod isn't in the pack")
    return [m.model_copy(update={"pinned": pinned}) if project_id in (m.project_id, m.slug) else m for m in mods]


def remove(mods: list[CustomMod], project_id: str) -> tuple[list[CustomMod], list[str]]:
    """Take a mod out, plus dependencies nothing else needs any more. Refuses
    while another mod still needs it."""
    by_id = {m.project_id: m for m in mods}
    target = by_id.get(project_id) or next((m for m in mods if m.slug == project_id), None)
    if target is None:
        raise ModError("that mod isn't in the pack")
    users = [by_id[u].title for u in target.required_by if u in by_id]
    if users:
        raise ModError(f"{target.title} is needed by {', '.join(users)} - remove that first")
    gone = {target.project_id}
    changed = True
    while changed:
        changed = False
        for m in mods:
            if m.project_id in gone or not m.auto:
                continue
            if m.required_by and all(u in gone for u in m.required_by):
                gone.add(m.project_id)
                changed = True
    keep = [m.model_copy(update={"required_by": [u for u in m.required_by if u not in gone]})
            for m in mods if m.project_id not in gone]
    return keep, [by_id[g].title for g in gone]


def _before_1_14(mc: str) -> bool:
    m = re.fullmatch(r"1\.(\d+)(?:\.\d+)?", mc or "")
    return bool(m) and int(m.group(1)) < 14


SITE = {"modrinth": "Modrinth", "curseforge": "CurseForge"}


def _same_name(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (title or "").lower())


def cross_site_duplicates(before: list[CustomMod], after: list[CustomMod]) -> list[dict]:
    """Mods that `after` adds which are already in `before` from the other download site.
    Modrinth and CurseForge give the same mod different ids, so adding it from the second site looks new -
    and two copies of one mod on the server normally stop it starting. Matched on the file itself
    (same SHA-1 or the same file name), else on the mod's name."""
    have = {m.project_id for m in before}
    out = []
    for m in after:
        if m.project_id in have:
            continue
        for o in before:
            if o.source == m.source:
                continue
            if m.sha1 and m.sha1 == o.sha1:
                why = "the same file"
            elif m.filename == o.filename:
                why = "the same file name"
            elif _same_name(m.title) and _same_name(m.title) == _same_name(o.title):
                why = "the same name"
            else:
                continue
            out.append({"title": m.title, "source": SITE.get(m.source, m.source), "version": m.version_number,
                        "auto": m.auto, "existing": o.title, "existing_source": SITE.get(o.source, o.source),
                        "existing_version": o.version_number, "why": why})
            break
    return out


def duplicate_message(dups: list[dict], requested: str) -> str:
    """One plain paragraph for the 'already in the pack' warning."""
    lines = []
    for d in dups:
        what = (f"{d['title']} is already in the pack from {d['existing_source']}" if d["title"] == requested else
                f"Adding {requested} would also add {d['title']} from {d['source']}, but it is already in the pack from "
                f"{d['existing_source']}")
        lines.append(f"{what} ({d['existing']} {d['existing_version']}, {d['why']}).")
    return (" ".join(lines) + " Two copies of one mod normally stop the server starting. "
            + ("If the mod is on the other site too, add it from there instead. " if any(d["title"] != requested for d in dups) else "")
            + "Only add it anyway if you know they are different mods.")


def problems(mods: list[CustomMod], mc: str, server_type: str, loader_version: str = '', local=None) -> list[dict]:
    """Mods whose pinned file isn't for this Minecraft version / loader (after the
    admin changed either in Settings). Apply refuses until they're updated."""
    try:
        loaders = loaders_for(server_type)
    except ModError as e:
        return [{"project_id": None, "title": "", "problem": str(e)}]
    out = []
    for m in mods:
        if mc not in m.game_versions:
            out.append({"project_id": m.project_id, "title": m.title, "problem": f"pinned file is not for Minecraft {mc}"})
        elif not set(m.loaders) & set(loaders) and not (not m.loaders and m.source == "curseforge" and "forge" in loaders
                                                        and _before_1_14(mc)):
            # (an untagged CurseForge file from before 1.14 is a Forge file; packs saved by 0.50.0 and older hold these)
            out.append({"project_id": m.project_id, "title": m.title, "problem": f"pinned file is not for {loaders[0]}"})
    from . import dependencies
    return out + dependencies.problems(mods, mc, server_type, loader_version, local)


def reconcile(items, mc, server_type, *, cache=None, local=None, download=False, fetch=None, loader_version='', get=None):
    from . import dependencies
    return dependencies.reconcile(items, mc, server_type,
        cache=dependencies.JarCache(cache, local, download, fetch, loader=server_type), get=get or _get,
        resolve=resolve, add=add, loader_version=loader_version)


def keeps_pin(m: CustomMod, mc: str, server_type: str) -> bool:
    """True when updates must leave this mod alone: the admin chose its version and that
    file still fits the Minecraft version + loader being updated to."""
    try:
        loaders = loaders_for(server_type)
    except ModError:
        return False
    return m.pinned and mc in m.game_versions and bool(set(m.loaders) & set(loaders))


def update_all(mods: list[CustomMod], mc: str, server_type: str, get: Optional[Callable] = None) -> tuple[list[CustomMod], list[dict]]:
    """Every mod re-pinned to its newest file for this version + loader. Mods with
    no such file stay as they are and are reported. Keeps the admin's side choice.
    A pinned mod (a version the admin chose) stays put while that file still fits."""
    out, report = [], []
    for m in mods:
        if keeps_pin(m, mc, server_type):
            out.append(m)
            continue
        try:
            new, _ = resolve(m.project_id, mc, server_type, get)
        except ModError as e:
            out.append(m)
            report.append({"title": m.title, "from": m.version_number, "to": None, "error": str(e)})
            continue
        new = new.model_copy(update={"required_by": m.required_by, "auto": m.auto, "client": m.client, "server": m.server})
        out.append(new)  # (a pin on a file that no longer fits the target Minecraft version ends here)
        if new.version_id != m.version_id:
            report.append({"title": m.title, "from": m.version_number, "to": new.version_number, "error": None})
    return out, report
