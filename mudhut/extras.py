"""Optional extras for players: shaders, resource packs and client-side mods they can tick before downloading.

The server never sees them. They are kept apart from the pack's mod list (so they cannot change what the server
loads or need an Apply) and are added to the player's own download only when that player ticks them. The admin
picks which extras are offered; the files come from Modrinth, the same way the pack's mods do."""
import io
import json
import re
import zipfile
from typing import Callable, Literal, Optional

from pydantic import BaseModel, Field

from . import mods
from .models import CustomMod

PREFIX = "extras:"
MAX_EXTRAS = 40
FOLDER = {"mod": "mods", "resourcepack": "resourcepacks", "shader": "shaderpacks"}
PROJECT_TYPE = {"mod": "mod", "resourcepack": "resourcepack", "shader": "shader"}
ZIP_TIME = (2020, 1, 1, 0, 0, 0)
ID_RE = re.compile(r"^[A-Za-z0-9]{6,12}$")


class ExtraFile(BaseModel):
    path: str = Field(max_length=160, pattern=r"^(mods|resourcepacks|shaderpacks)/[A-Za-z0-9._+\-\[\]() ]{1,120}$")
    url: str = Field(max_length=500, pattern=r"^https://cdn\.modrinth\.com/")
    sha1: str = Field(pattern=r"^[a-f0-9]{40}$")
    sha512: str = Field(pattern=r"^[a-f0-9]{128}$")
    size: int = Field(0, ge=0)


class Extra(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9]{6,12}$")          # the Modrinth project id
    kind: Literal["mod", "resourcepack", "shader"]
    slug: str = Field(max_length=100)
    title: str = Field(max_length=80)
    icon: str = Field("", max_length=300)
    note: str = Field("", max_length=160)                     # the admin's one line for players ("Minimap, press M")
    recommended: bool = False                                 # ticked to begin with
    version_number: str = Field("", max_length=60)
    files: list[ExtraFile] = Field(max_length=12)             # the file itself and whatever it needs

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)


class ExtraError(ValueError):
    pass


def load(db, sid: str) -> list[Extra]:
    try:
        raw = json.loads(db.get_meta(PREFIX + sid) or "[]")
        return [Extra.model_validate(x) for x in raw] if isinstance(raw, list) else []
    except ValueError:
        return []


def save(db, sid: str, items: list[Extra]) -> None:
    db.set_meta(PREFIX + sid, json.dumps([x.model_dump() for x in items]))


def view(x: Extra) -> dict:
    """What the admin and the player page see (no file addresses)."""
    return {"id": x.id, "kind": x.kind, "slug": x.slug, "title": x.title, "icon": x.icon, "note": x.note,
            "recommended": x.recommended, "version": x.version_number, "size": x.size, "files": len(x.files)}


def _clean(name: str) -> str:
    """A file name that is safe as a path inside a pack."""
    return re.sub(r"[^A-Za-z0-9._+\-\[\]() ]", "_", name)[:120]


def _file(path: str, f: dict) -> ExtraFile:
    return ExtraFile(path=path, url=f["url"], sha1=f["hashes"]["sha1"], sha512=f["hashes"]["sha512"], size=int(f.get("size") or 0))


def search(query: str, kind: str, mc: str, server_type: str, get: Optional[Callable] = None) -> list[dict]:
    """Modrinth projects of this kind for this Minecraft version. Mods must also fit the loader."""
    get = get or mods._get
    facets = [[f"project_type:{PROJECT_TYPE[kind]}"], [f"versions:{mc}"]]
    if kind == "mod":
        facets.insert(1, [f"categories:{l}" for l in mods.loaders_for(server_type)])
    data = get("/search", {"query": query[:100], "limit": 20, "facets": json.dumps(facets)})
    return [{"id": h["project_id"], "slug": h["slug"], "title": h["title"], "summary": h.get("description", ""),
             "downloads": h.get("downloads", 0), "icon": h.get("icon_url")} for h in data.get("hits", [])]


def resolve(project: str, kind: str, mc: str, server_type: str, base: list[CustomMod], get: Optional[Callable] = None) -> Extra:
    """One extra, with the exact files to download. A mod brings what it needs, except what the pack already has."""
    get = get or mods._get
    if kind not in FOLDER:
        raise ExtraError("Pick mods, resource packs or shaders")
    if kind == "mod":
        have = {m.project_id for m in base}
        proj = mods._project(project, get)
        if proj["id"] in have:
            raise ExtraError(f"{proj['title']} is already in the pack, so every player gets it")
        new, _added = mods.add(list(base), proj["id"], mc, server_type, get)
        fresh = [m for m in new if m.project_id not in have]
        main = next(m for m in fresh if m.project_id == proj["id"])
        files = [ExtraFile(path=f"mods/{_clean(m.filename)}", url=m.url, sha1=m.sha1, sha512=m.sha512, size=m.size) for m in fresh]
        return Extra(id=main.project_id, kind="mod", slug=main.slug, title=main.title, icon=main.icon,
                     version_number=main.version_number, files=files)
    proj = get(f"/project/{project}")
    if proj.get("project_type") != PROJECT_TYPE[kind]:
        raise ExtraError(f"{proj.get('title', project)} is not a {'resource pack' if kind == 'resourcepack' else 'shader pack'}")
    vers = get(f"/project/{proj['id']}/version", {"game_versions": json.dumps([mc])})
    if not vers:
        raise ExtraError(f"{proj['title']} has no version for Minecraft {mc}")
    pick = next((v for v in vers if v.get("version_type") == "release"), vers[0])
    files = pick.get("files") or []
    f = next((x for x in files if x.get("primary")), files[0] if files else None)
    if f is None or not f.get("hashes", {}).get("sha512") or not f.get("hashes", {}).get("sha1"):
        raise ExtraError(f"{proj['title']} has no downloadable file")
    name = _clean(f["filename"])
    return Extra(id=proj["id"], kind=kind, slug=proj["slug"], title=proj["title"][:80], icon=(proj.get("icon_url") or "")[:300],
                 version_number=(pick.get("version_number") or "")[:60], files=[_file(f"{FOLDER[kind]}/{name}", f)])


def add(items: list[Extra], new: Extra, note: str = "", recommended: bool = False) -> list[Extra]:
    if any(x.id == new.id for x in items):
        raise ExtraError(f"{new.title} is already offered")
    if len(items) >= MAX_EXTRAS:
        raise ExtraError(f"At most {MAX_EXTRAS} extras can be offered")
    return [*items, new.model_copy(update={"note": note.strip()[:160], "recommended": bool(recommended)})]


def chosen(items: list[Extra], ids: list[str]) -> list[Extra]:
    """The extras with these ids, in the admin's order. An id nobody offers is an error, never ignored."""
    wanted = list(dict.fromkeys(ids))
    known = {x.id for x in items}
    bad = [i for i in wanted if i not in known]
    if bad:
        raise ExtraError("That extra is not offered for this server")
    return [x for x in items if x.id in wanted]


def extend_mrpack(base: bytes, picked: list[Extra]) -> bytes:
    """The pack's .mrpack with the picked extras added. The server column is "unsupported": players only."""
    with zipfile.ZipFile(io.BytesIO(base)) as z:
        index = json.loads(z.read("modrinth.index.json"))
        others = [(i, z.read(i.filename)) for i in z.infolist() if i.filename != "modrinth.index.json"]
    have = {f["path"] for f in index["files"]}
    for x in picked:
        for f in x.files:
            if f.path in have:
                continue                                # the pack, or another extra, already brings this file
            have.add(f.path)
            index["files"].append({"path": f.path, "hashes": {"sha1": f.sha1, "sha512": f.sha512},
                                   "env": {"client": "required", "server": "unsupported"}, "downloads": [f.url], "fileSize": f.size})
    if picked:
        index["name"] = f"{index.get('name', 'Pack')} + extras"[:120]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        info = zipfile.ZipInfo("modrinth.index.json", ZIP_TIME)
        info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, json.dumps(index, indent=2, ensure_ascii=False))
        for i, data in others:
            z.writestr(i, data)
    return buf.getvalue()
