"""Well-known mods to offer in one click: extras for players, and mining helpers for the server.

Plain lists, checked against Modrinth when written (slug, kind and loaders). Nothing here is added by itself: the admin
presses a button, and the usual add runs, which finds the right file for the server's Minecraft version and loader and
says so if there is none."""

ALL = ("fabric", "quilt", "forge", "neoforge")
LOADER = {"FABRIC": "fabric", "QUILT": "quilt", "FORGE": "forge", "NEOFORGE": "neoforge"}

# For players: they change how the game looks or feels for one person and never need to be on the server.
EXTRAS = [
    {"slug": "embeddium", "kind": "mod", "title": "Embeddium", "loaders": ("forge", "neoforge"),
     "why": "Faster graphics. Needed before shaders will work."},
    {"slug": "oculus", "kind": "mod", "title": "Oculus", "loaders": ("forge", "neoforge"),
     "why": "Lets you use shader packs. Needs Embeddium."},
    {"slug": "sodium", "kind": "mod", "title": "Sodium", "loaders": ("fabric", "quilt"),
     "why": "Faster graphics. Needed before shaders will work."},
    {"slug": "iris", "kind": "mod", "title": "Iris Shaders", "loaders": ("fabric", "quilt"),
     "why": "Lets you use shader packs. Needs Sodium."},
    {"slug": "fusion-connected-textures", "kind": "mod", "title": "Fusion (Connected Textures)", "loaders": ALL,
     "why": "Glass, bookshelves and more join up, when your resource pack supports it."},
    {"slug": "xaeros-minimap", "kind": "mod", "title": "Xaero's Minimap", "loaders": ALL,
     "why": "A minimap in the corner of the screen."},
    {"slug": "complementary-reimagined", "kind": "shader", "title": "Complementary Shaders - Reimagined", "loaders": ALL,
     "why": "Pretty shaders that run on most graphics cards."},
    {"slug": "faithful-32x", "kind": "resourcepack", "title": "Faithful 32x", "loaders": ALL,
     "why": "Sharper vanilla textures."},
]

# For the server: mine a whole vein or chop a whole tree at once. "side" says who needs it.
MINING = [
    {"slug": "ultimine-rewind", "title": "FTB Ultimine Rewind", "loaders": ("forge", "neoforge"), "side": "everyone",
     "why": "Hold a key to mine a whole vein of ore or chop a whole tree. One mod does both."},
    {"slug": "server-side-vein-miner", "title": "Server-side Vein Miner & Tunneler", "loaders": ("forge",), "side": "server",
     "why": "Vein mining and tunnelling run on the server, so players install nothing."},
    {"slug": "liteminer", "title": "Liteminer", "loaders": ALL, "side": "everyone",
     "why": "Breaks a whole vein of ore or a tree at once."},
]


def for_loader(server_type: str) -> dict:
    """The suggestions that exist for this loader (an unknown loader gets none)."""
    loader = LOADER.get(server_type)
    if not loader:
        return {"extras": [], "mining": []}
    return {"extras": [dict(x, loaders=list(x["loaders"])) for x in EXTRAS if loader in x["loaders"]],
            "mining": [dict(x, loaders=list(x["loaders"])) for x in MINING if loader in x["loaders"]]}


# ---- does it fit this server? ----------------------------------------------------------------------------------
import time
from concurrent.futures import ThreadPoolExecutor

_fit_cache: dict = {}
FIT_TTL = 600           # seconds a Modrinth answer is reused, so reopening the tab doesn't ask again


def fit(s, slug: str, get=None) -> dict:
    """Would this mining helper work on this server right now? {fits, reason}. Asks what Apply would do: finds a file for the
    server's Minecraft version and loader, adds whatever it needs, and looks for problems the pack didn't already have.
    Two vein miners fight over the same keys and blocks, so a second one is refused while another is in the pack."""
    from . import mods
    have = {m.slug for m in s.custom_mods} | {m.project_id for m in s.custom_mods}
    other = next((x for x in MINING if x["slug"] != slug and x["slug"] in have), None)
    if other:
        return {"fits": False, "reason": f"{other['title']} is already in the pack, and two of these fight over the same keys. One is enough."}
    key = (s.type, s.version, s.loader_version, slug, tuple(sorted(have)))
    hit = _fit_cache.get(key)
    if hit and time.time() - hit[0] < FIT_TTL:
        return hit[1]
    try:
        new, _added = mods.add(s.custom_mods, slug, s.version, s.type, get)
    except mods.ModError as e:
        out = {"fits": False, "reason": f"No file for {s.type.title()} {s.version} yet ({e})"}
    else:
        was = {(p["project_id"], p["problem"]) for p in mods.problems(s.custom_mods, s.version, s.type, s.loader_version)}
        new_problems = [p for p in mods.problems(new, s.version, s.type, s.loader_version) if (p["project_id"], p["problem"]) not in was]
        out = {"fits": not new_problems, "reason": "; ".join(f"{p['title'] or 'the pack'}: {p['problem']}" for p in new_problems[:2])}
    if not out["fits"] or "network" not in out.get("reason", ""):
        _fit_cache[key] = (time.time(), out)
    return out


def with_fit(s, items: list[dict], get=None) -> list[dict]:
    """The suggestions with {fits, reason} added; items already in the pack skip the lookup. A lookup that blows up
    leaves the item offered, because the real add then says what is wrong."""
    def one(x):
        if x.get("added"):
            return {**x, "fits": True, "reason": ""}
        try:
            return {**x, **fit(s, x["slug"], get)}
        except Exception:  # noqa: BLE001 - a lookup problem must not hide the card
            return {**x, "fits": True, "reason": ""}
    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(one, items))
