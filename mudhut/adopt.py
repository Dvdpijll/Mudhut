"""Use the mods already on a server: read the jars in <data>/mods, recognise them by hash and
turn the ones Mudhut knows into a pinned "build your own" mod list.

* A jar is identified by its hash, never by its file name. Modrinth: one batch lookup of every
  SHA-1. CurseForge (only with a key, only for what Modrinth did not know): the murmur2
  fingerprint of the jar with whitespace bytes removed.
* Each recognised jar becomes a ``CustomMod`` built by the same ``resolve`` the Modpack tab
  uses, pinned to that exact file - and only kept if that file's SHA-1 is the jar on disk, so
  adopting can never change what is installed.
* Nothing is unzipped or run (the hash is all that is read) and nothing is deleted or moved:
  jars Mudhut does not know stay where they are, unmanaged.
"""
import hashlib
import json
import os
import stat
import time
from pathlib import Path
from typing import Callable, Optional

from . import cfmods, mods, packs, outbound
from .models import LOADER_ENV, CustomMod, ServerSettings

MAX_JARS = 256                      # more than this and the rest are not looked at
MAX_JAR_BYTES = 128 * 1024**2       # a bigger file is left alone, not hashed
MAX_TOTAL_BYTES = 2 * 1024**3
MAX_SECONDS = 90                    # for hashing everything
BATCH = 100
CF_GAME = 432


class AdoptError(Exception):
    """The mods can't be looked up right now (nothing was changed)."""


# ---- can this server do it? ----------------------------------------------------------
def blocker(s: ServerSettings) -> str:
    """A plain reason adopting does not apply to this server, or ''."""
    if s.type == "CUSTOM":
        return ("This server runs a server pack you unzipped into its folder, and its mods are part of that pack, "
                "so Mudhut leaves them alone.")
    if s.pack_source not in ("none", "custom"):
        return ("This server follows a published modpack, which decides its mods. "
                "Switch it to 'Build my own' first if you want to manage the mods yourself.")
    if s.type not in LOADER_ENV:
        return "Mods can be managed on Fabric, Quilt, NeoForge or Forge servers. Change the server type in Settings first."
    if not s.version or s.version.upper() == "LATEST":
        return "Pick a Minecraft version (not 'latest') in Settings first - mods are made for one version."
    return ""


# ---- reading the folder ----------------------------------------------------------------
def murmur2(data: bytes) -> int:
    """CurseForge's fingerprint: MurmurHash2 (seed 1) of the file with 9, 10, 13 and 32 removed."""
    data = data.translate(None, b"\t\n\r ")
    m, length = 0x5BD1E995, len(data)
    h = (1 ^ length) & 0xFFFFFFFF
    i = 0
    while length - i >= 4:
        k = int.from_bytes(data[i:i + 4], "little")
        k = (k * m) & 0xFFFFFFFF
        k ^= k >> 24
        k = (k * m) & 0xFFFFFFFF
        h = ((h * m) & 0xFFFFFFFF) ^ k
        i += 4
    rest = length - i
    if rest >= 3:
        h ^= data[i + 2] << 16
    if rest >= 2:
        h ^= data[i + 1] << 8
    if rest >= 1:
        h ^= data[i]
        h = (h * m) & 0xFFFFFFFF
    h ^= h >> 13
    h = (h * m) & 0xFFFFFFFF
    h ^= h >> 15
    return h


def _read_jar(path: Path, root: Path) -> Optional[bytes]:
    """The whole file, only if it is a plain file under the server folder (a link is never followed)."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            return None
        fd = os.open(path, flags)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_JAR_BYTES:
            return None
        return f.read()


def list_jars(s: ServerSettings) -> tuple[list[dict], list[str]]:
    """(jars, notes). Each jar is {name, size, path}. Only *.jar regular files directly in
    <data>/mods; links, other file types and BlueMap (Mudhut's own) are ignored."""
    root = Path(s.data_path).resolve()
    folder = root / "mods"
    if folder.is_symlink() or not folder.is_dir() or not folder.resolve().is_relative_to(root):
        return [], []
    out, notes = [], []
    for p in sorted(folder.iterdir(), key=lambda x: x.name.casefold()):
        if p.suffix.lower() != ".jar" or p.is_symlink() or not p.is_file() or p.name.casefold().startswith("bluemap"):
            continue
        if len(out) >= MAX_JARS:
            notes.append(f"Only the first {MAX_JARS} jars were looked at.")
            break
        st = p.stat()
        out.append({"name": p.name, "size": st.st_size, "path": p, "stamp": (st.st_size, st.st_mtime_ns)})
    return out, notes


# ---- looking them up ---------------------------------------------------------------------
def _chunks(items, n=BATCH):
    items = list(items)
    for i in range(0, len(items), n):
        yield items[i:i + n]


def _modrinth_post(path: str, body: dict):
    import requests

    try:
        r = outbound.post(mods.API + path, headers=mods.UA, json=body, timeout=20)
    except requests.RequestException as e:
        raise mods.ModError(f"couldn't reach Modrinth: {e}") from e
    if r.status_code != 200:
        raise mods.ModError(f"Modrinth said HTTP {r.status_code}")
    return r.json()


def _cf_post(path: str, key: str, body: dict):
    import requests
    try:
        r = outbound.post(cfmods.API + path, headers={**packs.UA, **packs._cf_headers(key)}, json=body, timeout=20)
    except requests.RequestException as e:
        raise packs.PackError(f"couldn't reach api.curseforge.com: {e}") from e
    if r.status_code in (401, 403):
        raise packs.PackError("access denied - check the CurseForge API key")
    if r.status_code != 200:
        raise packs.PackError(f"HTTP {r.status_code}")
    return r.json()


def _seeded(real: Callable, projects: dict, versions: dict) -> Callable:
    """A ``get`` that answers /project/<id> and /version/<id> from what the batch calls already
    returned, so ``mods.resolve`` costs no extra request per jar."""
    def get(path, params=None):
        parts = path.strip("/").split("/")
        if len(parts) == 2 and parts[0] == "project" and parts[1] in projects:
            return projects[parts[1]]
        if len(parts) == 2 and parts[0] == "version" and parts[1] in versions:
            return versions[parts[1]]
        return real(path, params)
    return get


def _seeded_cf(real: Callable, projects: dict, files: dict) -> Callable:
    def get(path, key, params=None):
        parts = path.strip("/").split("/")
        if len(parts) == 2 and parts[0] == "mods" and parts[1] in projects:
            return {"data": projects[parts[1]]}
        if len(parts) == 4 and parts[0] == "mods" and parts[2] == "files" and (parts[1], parts[3]) in files:
            return {"data": files[(parts[1], parts[3])]}
        return real(path, key, params)
    return get


def _later(a: dict, b: dict) -> bool:
    """Is version `a` newer than `b`? Publication date, then the version text."""
    return (a.get("date_published") or "", a.get("version_number") or "") > (b.get("date_published") or "", b.get("version_number") or "")


def scan(s: ServerSettings, *, get: Optional[Callable] = None, post: Optional[Callable] = None,
         cf_key: str = "", cf_get: Optional[Callable] = None, cf_post: Optional[Callable] = None,
         clock: Callable[[], float] = time.monotonic) -> dict:
    """Read the jars and say what each one is. Nothing is saved. Raises ``AdoptError`` when
    Modrinth cannot be reached (nothing is then known about any jar)."""
    get, post = get or mods._get, post or _modrinth_post
    cf_get, cf_post = cf_get or cfmods._get, cf_post or _cf_post
    why = blocker(s)
    jars, notes = list_jars(s)
    root = Path(s.data_path).resolve()
    in_pack_sha = {m.sha1 for m in s.custom_mods}
    result = {"available": not why, "reason": why, "minecraft": s.version, "type": s.type, "notes": notes,
              "mods": [], "left": [], "already": 0, "missing": [], "truncated": False,
              "switches": s.pack_source == "none"}
    if why:
        return result

    # 1. hash everything (a file is read once, one at a time)
    started, total, out_of_budget = clock(), 0, False
    hashed: list[dict] = []
    for j in jars:
        item = {"name": j["name"], "size": j["size"], "path": j["path"], "stamp": j["stamp"]}
        if j["size"] > MAX_JAR_BYTES:
            result["left"].append({**item, "status": "too_large", "reason": "Too big to check (over 128 MB)"})
            continue
        if out_of_budget or total + j["size"] > MAX_TOTAL_BYTES or clock() - started > MAX_SECONDS:
            out_of_budget = result["truncated"] = True
            result["left"].append({**item, "status": "unchecked", "reason": "Not checked - the folder is very large; adopt again to cover the rest"})
            continue
        data = _read_jar(j["path"], root)
        if data is None:
            result["left"].append({**item, "status": "unreadable", "reason": "Couldn't be read"})
            continue
        total += len(data)
        item["sha1"] = hashlib.sha1(data).hexdigest()
        if cf_key:
            item["fingerprint"] = murmur2(data)
        del data
        if item["sha1"] in in_pack_sha:
            result["already"] += 1
            continue
        hashed.append(item)
    if result["truncated"]:
        notes.append("Some jars were not checked because the folder is very large.")

    # 2. identical files under two names: manage one, leave the copy
    first: dict[str, dict] = {}
    unique = []
    for it in hashed:
        if it["sha1"] in first:
            result["left"].append({**it, "status": "duplicate", "reason": f"An exact copy of {first[it['sha1']]['name']} (it will still be reported as an old mod file)"})
        else:
            first[it["sha1"]] = it
            unique.append(it)

    # 3. Modrinth: one batch (per 100) for every hash
    by_hash: dict[str, dict] = {}
    try:
        for chunk in _chunks([u["sha1"] for u in unique]):
            by_hash.update(post("/version_files", {"hashes": chunk, "algorithm": "sha1"}) or {})
        project_ids = {v["project_id"] for v in by_hash.values()}
        projects: dict[str, dict] = {}
        for chunk in _chunks(sorted(project_ids)):
            for p in get("/projects", {"ids": json.dumps(chunk)}):
                projects[p["id"]] = p
                projects[p["slug"]] = p
    except mods.ModError as e:
        raise AdoptError(str(e)) from e
    versions = {v["id"]: v for v in by_hash.values()}
    sget = _seeded(get, projects, versions)

    built: list[dict] = []          # {item, mod, deps, version}
    unknown: list[dict] = []
    for it in unique:
        v = by_hash.get(it["sha1"])
        if v is None:
            unknown.append(it)
            continue
        try:
            mod, deps = mods.resolve(v["project_id"], s.version, s.type, sget, v["id"])
        except mods.ModError as e:
            result["left"].append({**it, "status": "incompatible", "title": (projects.get(v["project_id"]) or {}).get("title", ""),
                                   "version_number": v.get("version_number", ""), "source": "modrinth", "reason": str(e)})
            continue
        if mod.sha1 != it["sha1"]:
            # resolve names the version's main file; this jar is one of its other files
            result["left"].append({**it, "status": "unmatched", "title": mod.title, "version_number": mod.version_number,
                                   "source": "modrinth", "reason": f"Matches an extra file of {mod.title} {mod.version_number}, not its main one"})
            continue
        built.append({"item": it, "mod": mod, "deps": list(dict.fromkeys(deps)), "date": v.get("date_published", ""), "library": "library" in (projects.get(v["project_id"]) or {}).get("categories", [])})

    # 4. CurseForge, for what Modrinth did not know
    if cf_key and unknown:
        try:
            cf_built, unknown = _curseforge(s, unknown, cf_key, cf_get, cf_post, result)
            built += cf_built
        except (packs.PackError, mods.ModError) as e:
            notes.append(f"CurseForge couldn't be checked right now ({e}); jars it might know stay unmatched.")
    for it in unknown:
        result["left"].append({**it, "status": "unmatched", "reason": "Not recognised, will be left alone"})

    # 5. two files of one project: manage the newer, leave the other
    best: dict[str, dict] = {}
    for b in built:
        cur = best.get(b["mod"].project_id)
        if cur is None or _later({"date_published": b["date"], "version_number": b["mod"].version_number},
                                 {"date_published": cur["date"], "version_number": cur["mod"].version_number}):
            if cur is not None:
                result["left"].append(_extra(cur, b))
            best[b["mod"].project_id] = b
        else:
            result["left"].append(_extra(b, cur))
    built = [b for b in built if best.get(b["mod"].project_id) is b]

    # 6. a project already in the pack at another file stays as it is
    have = {m.project_id: m for m in s.custom_mods}
    keep = []
    for b in built:
        if b["mod"].project_id in have:
            m = have[b["mod"].project_id]
            result["left"].append({**b["item"], "status": "other_version", "title": b["mod"].title, "version_number": b["mod"].version_number,
                                   "source": b["mod"].source, "reason": f"{m.title} {m.version_number} is already in the pack"})
        else:
            keep.append(b)
    built = keep

    # 7. which are dependencies of which: what no other adopted mod needs is "a mod the admin picked"
    ids = {b["mod"].project_id for b in built}
    needed_by: dict[str, list[str]] = {i: [] for i in ids}
    for b in built:
        for d in b["deps"]:
            if d in ids and d != b["mod"].project_id:
                needed_by[d].append(b["mod"].project_id)
    roots = {i for i in ids if not needed_by[i]}
    reach, frontier = set(roots), set(roots)
    deps_of = {b["mod"].project_id: b["deps"] for b in built}
    while frontier:                  # a dependency cycle that no picked mod reaches falls back to "picked"
        frontier = {d for i in frontier for d in deps_of[i] if d in ids and d not in reach}
        reach |= frontier
    title_of = {b["mod"].project_id: b["mod"].title for b in built}
    adopted = []
    for b in built:
        pid = b["mod"].project_id
        auto = pid in reach and pid not in roots
        m = b["mod"].model_copy(update={"pinned": True, "auto": auto, "required_by": sorted(set(needed_by[pid])) if auto else []})
        client_only = m.server == "unsupported"
        if client_only:      # it IS on this server today; adopting must not make its jar look stale or change what is installed
            m = m.model_copy(update={"server": "required"})
        adopted.append({"mod": m, "item": b["item"], "library": b["library"], "needed_by": [title_of[x] for x in m.required_by],
                        "client_only": client_only})
    adopted.sort(key=lambda a: (a["mod"].auto, a["mod"].title.casefold()))

    # 8. what a matched mod needs that isn't on the server (Apply would add it)
    missing: dict[str, list[str]] = {}
    for b in built:
        for d in b["deps"]:
            if d not in ids and d not in have:
                missing.setdefault(d, []).append(b["mod"].title)
    names = {}
    try:
        for chunk in _chunks(k for k in missing if not k.startswith("cf-")):
            names.update({p["id"]: p["title"] for p in get("/projects", {"ids": json.dumps(chunk)})})
    except mods.ModError:
        pass                          # a title is a nicety; the id still says what it is
    result["missing"] = [{"project_id": k, "title": names.get(k, k), "needed_by": sorted(set(v))} for k, v in sorted(missing.items())]
    result["adopted"] = adopted
    result["left"].sort(key=lambda x: x["name"].casefold())
    return result


def _extra(older: dict, newer: dict) -> dict:
    m = older["mod"]
    return {**older["item"], "status": "extra_version", "title": m.title, "version_number": m.version_number, "source": m.source,
            "reason": f"A second version of {m.title} - {newer['mod'].version_number} is the newer one and is the one adopted (this one will still be reported as an old mod file)"}


def _curseforge(s, unknown, key, get, post, result):
    """(adopted-to-be, jars CurseForge did not know). Jars it knew but cannot be adopted go straight to result['left']."""
    prints = {u["fingerprint"]: u for u in unknown if "fingerprint" in u}
    matches = []
    for chunk in _chunks(prints):
        data = post("/fingerprints", key, {"fingerprints": chunk})["data"]
        matches += data.get("exactMatches", [])
    found = {}
    for m in matches:
        f = m.get("file") or {}
        fp = f.get("fileFingerprint")
        if fp in prints and fp not in found:
            found[fp] = (str(m["id"]), f)
    if not found:
        return [], unknown
    projects = {}
    ids = sorted({pid for pid, _ in found.values()})
    for chunk in _chunks(ids):
        for p in post("/mods", key, {"modIds": [int(i) for i in chunk]})["data"]:
            projects[str(p["id"])] = p
    files = {(pid, str(f["id"])): f for pid, f in found.values()}
    cget = _seeded_cf(get, projects, files)
    built = []
    for fp, (pid, f) in found.items():
        it = prints[fp]
        try:
            mod, deps = cfmods.resolve(pid, s.version, s.type, key, str(f["id"]), cget)
        except (mods.ModError, packs.PackError) as e:
            result["left"].append({**it, "status": "incompatible", "title": (projects.get(pid) or {}).get("name", ""),
                                   "version_number": f.get("displayName", ""), "source": "curseforge", "reason": str(e)})
            continue
        if mod.sha1 != it["sha1"]:
            # CurseForge matched by fingerprint, but the SHA-1 it lists differs: not safe to call it the same file
            result["left"].append({**it, "status": "unmatched", "reason": "CurseForge's record of this file does not match it exactly"})
            continue
        built.append({"item": it, "mod": mod, "deps": list(dict.fromkeys("cf-" + str(d).removeprefix("cf-") for d in deps)),
                      "date": f.get("fileDate", ""), "library": False})
    return built, [u for u in unknown if u.get("fingerprint") not in found]


# ---- turning the scan into data for the pages and the saved pack ----------------------------
def digest(plan: dict) -> str:
    """Identifies exactly what a preview showed, so Adopt can refuse if the folder changed since."""
    parts = sorted(f"+{a['item']['sha1']}:{a['item']['name']}" for a in plan["adopted"]) \
        + sorted(f"-{x['name']}" for x in plan["left"])
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:32]


def _adopted_row(a: dict) -> dict:
    m = a["mod"]
    return {"filename": a["item"]["name"], "title": m.title, "version_number": m.version_number, "channel": m.channel, "source": m.source,
            "role": "dependency" if m.auto else "mod", "library": a["library"], "needed_by": a["needed_by"],
            "renamed_to": m.filename if m.filename != a["item"]["name"] else "", "icon": m.icon,
            "note": "Made for players' computers, but it is on your server so it stays there (tick 'Players only' to stop installing it)" if a.get("client_only") else ""}


def view(plan: dict) -> dict:
    """The JSON for the preview."""
    if not plan["available"]:
        return {"available": False, "reason": plan["reason"], "found": 0, "recognised": 0, "unrecognised": 0}
    rows = [_adopted_row(a) for a in plan["adopted"]]
    left = [{k: x.get(k, "") for k in ("name", "size", "status", "reason", "title", "version_number", "source")} for x in plan["left"]]
    found = len(rows) + len(left)
    return {"available": True, "reason": "", "checked": True, "minecraft": plan["minecraft"], "type": plan["type"],
            "found": found, "recognised": len(rows), "unrecognised": len(left), "already_in_pack": plan["already"],
            "mods": rows, "left_alone": left, "notes": plan["notes"], "truncated": plan["truncated"],
            "also_needed": plan["missing"], "switches_to_own_pack": plan["switches"],
            "digest": digest(plan)}


def jar_names(s: ServerSettings) -> list[dict]:
    """For the 'can't check right now' answer: what is there, with nothing known about it."""
    jars, _ = list_jars(s)
    named = {m.filename.casefold() for m in s.custom_mods}
    return [{"name": j["name"], "size": j["size"], "status": "unchecked", "reason": ""} for j in jars if j["name"].casefold() not in named]


# Only jars that really are "something Mudhut does not manage" stop being reported as stale. A copy of a
# mod that IS adopted (identical file, an older second version, another file of the same project) and a jar
# for another Minecraft version are real conflicts: they keep showing up as old mod files.
UNMANAGED = {"unmatched", "too_large", "unreadable"}


def unmanaged_names(s: ServerSettings, plan: dict) -> list[str]:
    """Earlier choices that still hold (the file is still there, was not adopted now and isn't in the pack) plus this
    scan's unrecognised jars - merged, so a scan that stopped early or was capped never forgets a decision."""
    adopted = {a["item"]["name"].casefold() for a in plan["adopted"]}
    pack = {m.filename.casefold() for m in s.custom_mods}
    folder = Path(s.data_path) / "mods"
    conflicts = {x["name"].casefold() for x in plan["left"] if x["status"] not in UNMANAGED}      # now a copy / older version / wrong version
    kept = [n for n in s.unmanaged_jars if (folder / n).is_file() and n.casefold() not in adopted | pack | conflicts]
    return sorted({*kept, *(x["name"] for x in plan["left"] if x["status"] in UNMANAGED)})[:256]


def build_settings(s: ServerSettings, plan: dict) -> tuple[ServerSettings, list[CustomMod]]:
    """The settings with the adopted mods added (pinned) and the unrecognised jars marked as left alone.
    A server whose pack source is 'none' becomes a build-your-own pack. The jars stay exactly where they are."""
    new = [a["mod"] for a in plan["adopted"]]
    update = {"custom_mods": [*s.custom_mods, *new], "unmanaged_jars": unmanaged_names(s, plan)}
    if s.pack_source == "none":
        update.update(pack_source="custom", pack_label=s.pack_label or f"{s.name} pack")
    return s.model_copy(update=update), new


def changed_since(plan: dict) -> list[str]:
    """Names of scanned jars that are no longer the same file (size or time) - checked right before saving."""
    gone = []
    for a in plan["adopted"]:
        i = a["item"]
        try:
            st = i["path"].stat()
        except OSError:
            gone.append(i["name"])
            continue
        if (st.st_size, st.st_mtime_ns) != i["stamp"]:
            gone.append(i["name"])
    return gone


def count_jars(s: ServerSettings) -> int:
    return len(jar_names(s))
