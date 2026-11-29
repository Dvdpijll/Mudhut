"""Personal extras (0.53): what a player adds for their own game, kept on their account, and the private Prism link.

The rules live here and are small on purpose:

* Modrinth's own "client side" / "server side" fields decide what is refused and what only gets a warning. Nothing is
  guessed: if a field is missing, empty or odd, the extra is *unclear* (allowed, with a plain warning), never "client only".
* A stored download address is trusted only if it is HTTPS on Modrinth's CDN. Anything else is refused when it would be
  stored and ignored if it is ever found in the table.
* A Prism link is a long random token. Only its SHA-256 is kept, so a copy of the database cannot reveal a working link.
"""
import hashlib
import json
import re
import secrets
import time
from typing import Callable, Optional
from urllib.parse import urlsplit

from . import extras, mods, suggest
from .custom_pack import _toml_str, file_stem, packwiz
from .extras import Extra, ExtraError
from .models import CustomMod, ServerSettings

CDN_HOST = "cdn.modrinth.com"
DEFAULT_MAX = 20
DEFAULT_MB = 250
SIDES = ("required", "optional", "unsupported")
TOKEN_BYTES = 32
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{43,64}$")
RECHECK = 24 * 3600          # a saved extra is looked at again when older than this
RETRY_AFTER = 600            # and, if Modrinth could not be reached, not tried again for this long
KINDS = ("mod", "resourcepack", "shader")
MARKER = "_ticks_set"       # a row (source "marker") that says this player has chosen their ticks at least once

REFUSE_SERVER = "{title} is needed on the server as well, so it can't be a personal extra. Ask an admin to add it to the pack."
REFUSE_SERVER_ONLY = "{title} only works on the server, so there is nothing to install on your own game."
UNCLEAR = ("Modrinth doesn't say clearly whether {title} works on your own game alone. This might stop you joining. "
           "If it does, take it out here.")


def side_verdict(project: dict) -> tuple[str, str]:
    """("ok" | "unclear" | "refuse", words for the player) from Modrinth's raw project fields."""
    title = str(project.get("title") or project.get("slug") or "That mod")[:80]
    client, server = project.get("client_side"), project.get("server_side")
    if client not in SIDES or server not in SIDES:
        return "unclear", UNCLEAR.format(title=title)           # missing, empty, "unknown" or anything odd
    if server == "required":
        return "refuse", (REFUSE_SERVER_ONLY if client == "unsupported" else REFUSE_SERVER).format(title=title)
    if client == "unsupported" and server == "unsupported":
        return "unclear", UNCLEAR.format(title=title)           # for neither side: contradictory
    if client == "unsupported":
        return "refuse", REFUSE_SERVER_ONLY.format(title=title)
    return "ok", ""


def trusted_cdn(url) -> bool:
    """True only for an HTTPS address on Modrinth's CDN host (default port, no credentials)."""
    if not isinstance(url, str) or not url or url != url.strip() or any(ord(c) < 33 or ord(c) == 127 for c in url) or "\\" in url:
        return False
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        return False
    if u.scheme != "https" or u.username is not None or u.password is not None or port not in (None, 443):
        return False
    return (u.hostname or "") == CDN_HOST and u.netloc in (CDN_HOST, f"{CDN_HOST}:443")


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def token_shape_ok(token) -> bool:
    return isinstance(token, str) and bool(TOKEN_RE.fullmatch(token))


# ---- errors a player can read -------------------------------------------------------------------------------------
class Conflict(ExtraError):
    """409: already added, already in the pack, or over a limit."""


class Unreachable(ExtraError):
    """502: Modrinth could not be reached."""


class NoBuild(ExtraError):
    """Modrinth has nothing for this Minecraft version and loader (yet)."""


def _wrap(e: Exception) -> ExtraError:
    msg = str(e)
    if isinstance(e, ExtraError):
        return NoBuild(msg) if ("has no version" in msg and not isinstance(e, Conflict)) else e
    if msg.startswith("couldn't reach") or msg.startswith("Modrinth said HTTP"):
        return Unreachable("Couldn't reach Modrinth just now. Try again in a minute.")
    if "has no version" in msg:
        return NoBuild(msg)
    return ExtraError(msg)


def clash(project_id: str, pack_ids: set[str]) -> str:
    """Words if this project clashes with something the pack already has (two renderers, say), else ''."""
    e = suggest._BY_ID.get(project_id)
    if e is not None and suggest._blocked(e, suggest._pack_roles(pack_ids)):
        return f"{e.title} clashes with something already in the pack."
    return ""


def search(query: str, kind: str, mc: str, server_type: str, pack_ids: set[str], have_ids: set[str],
           get: Optional[Callable] = None) -> list[dict]:
    """Modrinth projects of this kind for this world's Minecraft version (and loader, for mods), each with a verdict."""
    get = get or mods._get
    if kind not in KINDS:
        raise ExtraError("Pick mods, resource packs or shaders")
    if kind == 'mod' and server_type not in ('FABRIC', 'FORGE', 'QUILT', 'NEOFORGE'):
        raise ExtraError('Choose the loader installed in your client before searching for mods. Resource packs and shaders can be chosen now.')
    facets = [[f"project_type:{extras.PROJECT_TYPE[kind]}"], [f"versions:{mc}"]]
    if kind == "mod":
        facets.insert(1, [f"categories:{l}" for l in mods.loaders_for(server_type)])
    try:
        data = get("/search", {"query": query[:100], "limit": 20, "facets": json.dumps(facets)})
    except mods.ModError as e:
        raise _wrap(e) from e
    out = []
    for h in data.get("hits", []):
        pid = h["project_id"]
        verdict, why = ("ok", "") if kind != "mod" else side_verdict({"title": h.get("title"), "slug": h.get("slug"),
                                                                       "client_side": h.get("client_side"), "server_side": h.get("server_side")})
        in_pack = pid in pack_ids
        clashes = "" if in_pack else clash(pid, pack_ids)
        if clashes:
            verdict, why = "refuse", clashes
        out.append({"id": pid, "slug": h["slug"], "title": h["title"], "summary": h.get("description", ""), "downloads": h.get("downloads", 0),
                    "icon": h.get("icon_url"), "kind": kind, "verdict": verdict, "why": why, "in_pack": in_pack, "have": pid in have_ids})
    return mods.exact_first(out, query)


def _modrinth_files(items: list[CustomMod]) -> list[extras.ExtraFile]:
    for m in items:
        if not trusted_cdn(m.url):
            raise ExtraError(f"{m.title}'s download isn't on Modrinth's own servers, so it can't be added.")
    return [extras.ExtraFile(path=f"mods/{extras._clean(m.filename)}", url=m.url, sha1=m.sha1, sha512=m.sha512, size=m.size) for m in items]


def resolve(project: str, kind: str, mc: str, server_type: str, base: list[CustomMod],
            get: Optional[Callable] = None) -> tuple[Extra, str, list[str]]:
    """One extra with its exact files, the plain warning (or ''), and the titles of what it brought with it.
    Raises ExtraError (and Conflict / Unreachable / NoBuild) with words a player can read."""
    get = get or mods._get
    if kind not in KINDS:
        raise ExtraError("Pick mods, resource packs or shaders")
    if kind == 'mod' and server_type not in ('FABRIC', 'FORGE', 'QUILT', 'NEOFORGE'):
        raise ExtraError('Choose the loader installed in your client before adding mods.')
    try:
        if kind != "mod":
            x = extras.resolve(project, kind, mc, server_type, base, get)
            if not all(trusted_cdn(f.url) for f in x.files):
                raise ExtraError(f"{x.title}'s download isn't on Modrinth's own servers, so it can't be added.")
            return x, "", []
        have = {m.project_id for m in base}
        proj = mods._project(project, get)
        if proj["id"] in have:
            raise Conflict(f"{proj['title']} is already in the pack, so every player gets it")
        verdict, why = side_verdict(proj)
        if verdict == "refuse":
            raise ExtraError(why)
        warns = [why] if why else []
        new, _added = mods.add(list(base), proj["id"], mc, server_type, get)
        fresh = [m for m in new if m.project_id not in have]
        main = next(m for m in fresh if m.project_id == proj["id"])
        needs = []
        for dep in fresh:
            if dep.project_id == main.project_id:
                continue
            needs.append(dep.title)
            v, w = side_verdict(get(f"/project/{dep.project_id}"))
            if v == "refuse":
                raise ExtraError(f"{main.title} needs {dep.title}. {w}")
            if v == "unclear" and w not in warns:
                warns.append(w)
        files = _modrinth_files(fresh)
        x = Extra(id=main.project_id, kind="mod", slug=main.slug, title=main.title, icon=main.icon, version_number=main.version_number, files=files)
        return x, " ".join(warns), needs
    except ExtraError as e:
        raise _wrap(e) from e
    except mods.ModError as e:
        raise _wrap(e) from e
    except ValueError as e:                                   # a file that fails the Extra model's own checks
        raise ExtraError(f"That can't be added: {str(e).splitlines()[0][:120]}") from e


def extra_of(row) -> Optional[Extra]:
    """The stored extra, or None if it is damaged or any address is not Modrinth's CDN (such a row is never used)."""
    try:
        x = Extra.model_validate(json.loads(row["resolved"]))
    except (ValueError, TypeError):
        return None
    return x if x.files and all(trusted_cdn(f.url) for f in x.files) else None


def _raw(row) -> dict:
    try:
        d = json.loads(row["resolved"])
        return d if isinstance(d, dict) else {}
    except (ValueError, TypeError):
        return {}


def pack_ids_of(live: ServerSettings) -> set[str]:
    return {m.project_id for m in live.custom_mods}


def title_of(row) -> str:
    x = extra_of(row)
    return x.title if x else str(_raw(row).get("title") or row["project_id"])[:80]


class Personal:
    """The per-player, per-world store and the private links. One of these lives on the app; `db` is Mudhut's database."""

    def __init__(self, db):
        self.db = db
        self.retry_at: dict[tuple, float] = {}

    # ---- rows -------------------------------------------------------------------------------------------------
    def rows(self, pid: int, sid: str, source: Optional[str] = None) -> list[dict]:
        q = ("SELECT * FROM player_extras WHERE player_id=? AND server_id=?" + (" AND source=?" if source else " AND source != 'marker'")
             + " ORDER BY added_at, project_id")
        return [dict(r) for r in self.db.q(q, (pid, sid) + ((source,) if source else ()))]

    def own_items(self, pid: int, sid: str, live: ServerSettings) -> list[dict]:
        pack = pack_ids_of(live)
        out = []
        for r in self.rows(pid, sid, "own"):
            x = extra_of(r)
            state = "unusable" if x is None else "in_pack" if r["project_id"] in pack else r["state"]
            out.append({"id": r["project_id"], "kind": r["kind"], "title": title_of(r), "slug": x.slug if x else "",
                        "icon": x.icon if x else "", "version": x.version_number if x else "", "size": x.size if x else 0,
                        "source": "own", "state": state, "warn": r["warn"],
                        "needs": [str(n)[:80] for n in _raw(r).get("needs", [])][:12], "added_at": r["added_at"]})
        return out

    def ticks(self, pid: int, sid: str, offered: list[Extra]) -> list[str]:
        """The offered extras this player ticked that are still offered (anything no longer offered is forgotten)."""
        still = {x.id for x in offered}
        ticked = [r["project_id"] for r in self.rows(pid, sid, "offered")]
        for gone in [t for t in ticked if t not in still]:
            self.db.x("DELETE FROM player_extras WHERE player_id=? AND server_id=? AND project_id=? AND source='offered'", (pid, sid, gone))
        return [x.id for x in offered if x.id in ticked]

    def usage(self, pid: int, sid: str, live: ServerSettings, offered: list[Extra]) -> tuple[int, int]:
        """(how many extras, how many bytes) this player is keeping for this world."""
        n = size = 0
        for it in self.own_items(pid, sid, live):
            if it["state"] in ("ready", "waiting"):
                n += 1
                size += it["size"] if it["state"] == "ready" else 0
        ticked = set(self.ticks(pid, sid, offered))
        for x in offered:
            if x.id in ticked:
                n += 1
                size += x.size
        return n, size

    def check_room(self, pid: int, sid: str, live: ServerSettings, offered: list[Extra], add_n: int, add_bytes: int,
                   max_n: int, max_mb: int) -> None:
        n, size = self.usage(pid, sid, live, offered)
        if n + add_n > max_n:
            raise Conflict(f"You can keep {max_n} extras for this world. Take one out first.")
        if size + add_bytes > max_mb * 1024 * 1024:
            raise Conflict(f"That would take you over {max_mb} MB of extras for this world. Take one out first.")

    def add(self, pid: int, sid: str, project: str, kind: str, live: ServerSettings, offered: list[Extra], max_n: int, max_mb: int,
            get: Optional[Callable] = None) -> dict:
        x, warn, needs = resolve(project, kind, live.version, live.type, live.custom_mods, get)
        if self.db.one("SELECT 1 FROM player_extras WHERE player_id=? AND server_id=? AND project_id=?", (pid, sid, x.id)):
            raise Conflict(f"{x.title} is already in your extras.")
        self.check_room(pid, sid, live, offered, 1, x.size, max_n, max_mb)
        now = time.time()
        self.db.x("INSERT INTO player_extras(player_id, server_id, project_id, source, kind, resolved, warn, for_minecraft, for_loader, "
                  "state, added_at, checked_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                  (pid, sid, x.id, "own", kind, json.dumps({**x.model_dump(), "needs": needs}), warn, live.version, live.type,
                   "ready", now, now))
        return {"added": x.title, "needs": needs, "warn": warn, "id": x.id}

    def remove(self, pid: int, sid: str, project: str) -> Optional[str]:
        """Delete an own row; returns its title, or None if there was none."""
        r = self.db.one("SELECT * FROM player_extras WHERE player_id=? AND server_id=? AND project_id=? AND source='own'", (pid, sid, project))
        if r is None:
            return None
        title = title_of(dict(r))
        self.db.x("DELETE FROM player_extras WHERE player_id=? AND server_id=? AND project_id=?", (pid, sid, project))
        return title

    def staff_remove(self, pid: int, sid: str, project: str, offered: list[Extra]) -> Optional[str]:
        r = self.db.one("SELECT * FROM player_extras WHERE player_id=? AND server_id=? AND project_id=?", (pid, sid, project))
        if r is None:
            return None
        title = title_of(dict(r)) if r["source"] == "own" else next((x.title for x in offered if x.id == project), project)
        self.db.x("DELETE FROM player_extras WHERE player_id=? AND server_id=? AND project_id=?", (pid, sid, project))
        return title

    def set_ticks(self, pid: int, sid: str, ids: list[str], live: ServerSettings, offered: list[Extra], max_n: int, max_mb: int) -> list[str]:
        by_id = {x.id: x for x in offered}
        want = list(dict.fromkeys(ids))
        if [i for i in want if i not in by_id]:
            raise ExtraError("Those extras aren't offered for this world.")
        own = [i for i in self.own_items(pid, sid, live) if i["state"] in ("ready", "waiting")]
        if len(own) + len(want) > max_n:
            raise Conflict(f"You can keep {max_n} extras for this world. Take one out first.")
        if sum(i["size"] for i in own if i["state"] == "ready") + sum(by_id[i].size for i in want) > max_mb * 1024 * 1024:
            raise Conflict(f"That would take you over {max_mb} MB of extras for this world. Take one out first.")
        self.db.x("DELETE FROM player_extras WHERE player_id=? AND server_id=? AND source='offered'", (pid, sid))
        now = time.time()
        for i in want:
            self.db.x("INSERT INTO player_extras(player_id, server_id, project_id, source, kind, resolved, warn, for_minecraft, for_loader, "
                      "state, added_at, checked_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                      (pid, sid, i, "offered", by_id[i].kind, "", "", live.version, live.type, "ready", now, now))
        # "They have chosen their ticks at least once": from then on an empty list means none, not "the admin's suggestions".
        self.db.x("INSERT OR REPLACE INTO player_extras(player_id, server_id, project_id, source, kind, resolved, warn, for_minecraft, "
                  "for_loader, state, added_at, checked_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                  (pid, sid, MARKER, "marker", "mod", "", "", "", "", "ready", now, now))
        return [x.id for x in offered if x.id in want]

    def ticks_saved(self, pid: int, sid: str) -> bool:
        return self.db.one("SELECT 1 FROM player_extras WHERE player_id=? AND server_id=? AND source='marker' AND project_id=?", (pid, sid, MARKER)) is not None

    # ---- keeping current --------------------------------------------------------------------------------------------
    def refresh(self, pid: int, sid: str, live: ServerSettings, get: Optional[Callable] = None, now: Optional[float] = None) -> None:
        """Look again at own rows that are over a day old or were made for another Minecraft version or loader."""
        now = now or time.time()
        for r in self.rows(pid, sid, "own"):
            due = now - r["checked_at"] > RECHECK or r["for_minecraft"] != live.version or r["for_loader"] != live.type
            key = (pid, sid, r["project_id"])
            if not due or self.retry_at.get(key, 0) > now:
                continue
            where = (pid, sid, r["project_id"])
            try:
                x, warn, needs = resolve(r["project_id"], r["kind"], live.version, live.type, live.custom_mods, get)
            except Unreachable:
                self.retry_at[key] = now + RETRY_AFTER          # keep the last good answer, try again in a few minutes
                continue
            except Conflict:
                # The pack has it now (shown as "in the pack"), so it is not looked up again until the next day.
                self.db.x("UPDATE player_extras SET checked_at=?, for_minecraft=?, for_loader=? "
                          "WHERE player_id=? AND server_id=? AND project_id=?", (now, live.version, live.type) + where)
                continue
            except ExtraError:
                self.db.x("UPDATE player_extras SET state='waiting', for_minecraft=?, for_loader=?, checked_at=? "
                          "WHERE player_id=? AND server_id=? AND project_id=?", (live.version, live.type, now) + where)
                continue
            self.retry_at.pop(key, None)
            self.db.x("UPDATE player_extras SET resolved=?, warn=?, state='ready', for_minecraft=?, for_loader=?, checked_at=? "
                      "WHERE player_id=? AND server_id=? AND project_id=?",
                      (json.dumps({**x.model_dump(), "needs": needs}), warn, live.version, live.type, now) + where)

    # ---- what goes into a download ------------------------------------------------------------------------------------
    def picked(self, pid: int, sid: str, live: ServerSettings, offered: list[Extra]) -> list[Extra]:
        """Their own ready extras and their ticked offered ones, minus anything the pack has by now."""
        pack = pack_ids_of(live)
        out: list[Extra] = []
        for r in self.rows(pid, sid, "own"):
            x = extra_of(r)
            if x is not None and r["state"] == "ready" and r["project_id"] not in pack:
                out.append(x)
        ticked = set(self.ticks(pid, sid, offered))
        out += [x for x in offered if x.id in ticked and x.id not in pack and all(trusted_cdn(f.url) for f in x.files)]
        return out

    # ---- the private Prism link ----------------------------------------------------------------------------------------
    def make_link(self, pid: int, sid: str, now: Optional[float] = None) -> tuple[str, bool]:
        """A new token (shown once, never stored). Any link this player had for this world stops at once."""
        now = now or time.time()
        regenerated = self.db.x("UPDATE player_pack_links SET revoked_at=?, revoked_by='player' "
                                "WHERE player_id=? AND server_id=? AND revoked_at IS NULL", (now, pid, sid)) > 0
        token = new_token()
        self.db.x("INSERT INTO player_pack_links(token_hash, player_id, server_id, created_at) VALUES(?,?,?,?)",
                  (hash_token(token), pid, sid, now))
        return token, regenerated

    def revoke_link(self, pid: int, sid: str, by: str, now: Optional[float] = None) -> bool:
        return self.db.x("UPDATE player_pack_links SET revoked_at=?, revoked_by=? WHERE player_id=? AND server_id=? AND revoked_at IS NULL",
                         (now or time.time(), by, pid, sid)) > 0

    def link_state(self, pid: int, sid: str) -> dict:
        r = self.db.one("SELECT * FROM player_pack_links WHERE player_id=? AND server_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                        (pid, sid))
        if r is None:
            return {"exists": False, "made_at": None, "last_used": None, "revoked_by": None}
        live = r["revoked_at"] is None
        return {"exists": live, "made_at": r["created_at"], "last_used": r["last_used"], "revoked_by": None if live else r["revoked_by"]}

    def find_link(self, token) -> Optional[dict]:
        """The live link row for this token, or None for anything else (unknown, revoked, malformed): the caller cannot tell which."""
        if not token_shape_ok(token):
            return None
        r = self.db.one("SELECT * FROM player_pack_links WHERE token_hash=? AND revoked_at IS NULL", (hash_token(token),))
        return dict(r) if r else None

    def touch_link(self, token_hash: str, now: Optional[float] = None) -> None:
        now = now or time.time()
        self.db.x("UPDATE player_pack_links SET last_used=? WHERE token_hash=? AND (last_used IS NULL OR last_used < ?)",
                  (now, token_hash, now - 60))

    def forget_world(self, sid: str) -> None:
        self.db.x("DELETE FROM player_extras WHERE server_id=?", (sid,))
        self.db.x("DELETE FROM player_pack_links WHERE server_id=?", (sid,))


def extras_metafiles(picked: list[Extra]) -> dict[str, bytes]:
    """packwiz metafiles (side = client, straight from Modrinth's CDN) for a player's extras."""
    out: dict[str, bytes] = {}
    for x in picked:
        for i, f in enumerate(x.files):
            folder, _, name = f.path.partition("/")
            stem = file_stem(name.rsplit(".", 1)[0]) or file_stem(x.slug)
            path = f"{folder}/{stem}.pw.toml"
            n = 2
            while path in out:
                path = f"{folder}/{stem}-{n}.pw.toml"
                n += 1
            out[path] = "\n".join([f"name = {_toml_str(x.title if i == 0 else name)}", f"filename = {_toml_str(name)}", 'side = "client"', "",
                                   "[download]", f"url = {_toml_str(f.url)}", 'hash-format = "sha512"', f"hash = {_toml_str(f.sha512)}",
                                   ""]).encode()
    return out


def link_files(live: ServerSettings, picked: list[Extra]) -> dict[str, bytes]:
    """The world's pack plus these extras, as the files Prism reads (pack.toml, index.toml, one .pw.toml each)."""
    return packwiz(live, extras_metafiles(picked))
