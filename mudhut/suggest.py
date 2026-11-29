"""Extras Mudhut suggests to players on its own, aware of what the world's pack already has.

Pure logic and a small curated catalogue; nothing here talks to the network. main.py resolves the entries it offers
through extras.resolve and caches the result. Everything is Modrinth project ids, so a pack mod is recognised by the
same id the pack stores.
"""
from dataclasses import dataclass
from typing import Literal, Optional

Kind = Literal["mod", "resourcepack", "shader"]
ALL_LOADERS = ("fabric", "forge", "neoforge", "quilt")
FAR = "9999"                                    # "no upper limit" for a Minecraft range
LOADER_NAMES = {"forge": "Forge", "neoforge": "NeoForge", "fabric": "Fabric", "quilt": "Quilt"}


@dataclass(frozen=True)
class Entry:
    id: str                                      # Modrinth project id
    kind: Kind
    role: str
    title: str
    note: str                                    # one plain line for the player
    loaders: tuple[str, ...]
    mc_min: str
    mc_max: str
    popular: bool = False
    loader_min: tuple[tuple[str, str], ...] = ()   # ("neoforge", "1.21"): that loader only from that version on


CATALOGUE: tuple[Entry, ...] = (
    # what makes shader packs run
    Entry("GchcoXML", "mod", "shader_support", "Oculus", "Lets Forge run shader packs", ("forge",), "1.16.5", "1.20.1"),
    Entry("YL57xq9U", "mod", "shader_support", "Iris Shaders", "Lets the game run shader packs",
          ("fabric", "quilt", "neoforge"), "1.16.5", FAR, loader_min=(("neoforge", "1.21"),)),
    # a faster renderer (also what shader support runs on)
    Entry("sk9rgfiA", "mod", "renderer", "Embeddium", "Smoother frame rate", ("forge",), "1.20.1", "1.20.1"),
    Entry("4ZqxOvjD", "mod", "renderer", "Rubidium", "Smoother frame rate", ("forge",), "1.16.5", "1.19.2"),
    Entry("AANobbMI", "mod", "renderer", "Sodium", "Smoother frame rate", ("fabric", "quilt", "neoforge"), "1.16.5", FAR,
          loader_min=(("neoforge", "1.21"),)),
    # shader packs
    Entry("HVnmMxH1", "shader", "shader_pack", "Complementary Reimagined", "Soft light and water, runs on most computers",
          ALL_LOADERS, "1.16.5", FAR, popular=True),
    Entry("Q1vvjJYV", "shader", "shader_pack", "BSL Shaders", "Bright, dreamy look", ALL_LOADERS, "1.16.5", FAR),
    # looks and handy extras
    Entry("50dA9Sha", "resourcepack", "animation", "Fresh Animations", "Animals and monsters move like in the trailers",
          ALL_LOADERS, "1.18.2", FAR),
    Entry("4I1XuqiY", "mod", "animation_support", "Entity Model Features", "Needed by Fresh Animations", ALL_LOADERS, "1.18.2", FAR),
    Entry("BVzZfTc1", "mod", "animation_support", "Entity Texture Features", "Needed by Fresh Animations", ALL_LOADERS, "1.16.5", FAR),
    Entry("MPCX6s5C", "mod", "animation", "Not Enough Animations", "Your own character moves more naturally",
          ("fabric", "forge", "neoforge"), "1.16.5", FAR),
    Entry("qyVF9oeo", "mod", "sound", "Sound Physics Remastered", "Sound echoes in caves and muffles behind walls",
          ALL_LOADERS, "1.19", FAR),
    Entry("xv94TkTM", "mod", "keybinds", "Controlling", "Search the key bindings list", ("fabric", "forge", "neoforge"), "1.16.5", FAR),
)

# Pack mods that already fill a role, by Modrinth project id. OptiFine is not on Modrinth and is never offered; it only
# appears here (under a made-up key) so that a pack which has it is not handed a second renderer.
PROVIDES: dict[str, str] = {
    "GchcoXML": "shader_support", "YL57xq9U": "shader_support",
    "sk9rgfiA": "renderer", "4ZqxOvjD": "renderer", "AANobbMI": "renderer",
    "optifine": "optifine",
}

# role -> roles it cannot sit beside. A renderer clashes with another renderer and with OptiFine; one shader support
# is enough.
CLASHES: dict[str, set[str]] = {
    "renderer": {"renderer", "optifine"},
    "optifine": {"renderer"},
    "shader_support": {"shader_support"},
}

# The entries an item cannot work without, other than shader support (see needs()).
REQUIRES: dict[str, tuple[str, ...]] = {
    "50dA9Sha": ("4I1XuqiY", "BVzZfTc1"),
}

_BY_ID = {e.id: e for e in CATALOGUE}


def version_key(v: str) -> tuple:
    """"1.21.10" -> (1, 21, 10): compared as numbers, so 1.21.10 is newer than 1.21.2 and 26.1 newer than both."""
    out = []
    for part in v.split("."):
        digits = "".join(c for c in part if c.isdigit())
        out.append(int(digits) if digits else 0)
    return tuple(out)


def _fits(e: Entry, mc: str, loader: str) -> bool:
    if loader not in e.loaders:
        return False
    m = version_key(mc)
    if not (version_key(e.mc_min) <= m <= version_key(e.mc_max)):
        return False
    floor = dict(e.loader_min).get(loader)
    return floor is None or m >= version_key(floor)


def _pack_roles(pack_ids: set[str]) -> set[str]:
    return {PROVIDES[i] for i in pack_ids if i in PROVIDES}


def _blocked(e: Entry, roles: set[str]) -> bool:
    return bool(CLASHES.get(e.role, set()) & roles)


def offer(mc: str, loader: str, pack_ids: set[str], admin_ids: set[str]) -> list[Entry]:
    """The catalogue entries worth offering this world: they fit its Minecraft version and loader, and are not
    already in the pack, not clashing with something in it, and not already offered by the admin."""
    roles = _pack_roles(pack_ids)
    fit = [e for e in CATALOGUE if _fits(e, mc, loader) and e.id not in pack_ids and e.id not in admin_ids
           and not _blocked(e, roles)]
    # a shader pack needs something to run it, either already in the pack or offered right here
    can_run = "shader_support" in roles or any(_fits(e, mc, loader) and e.role == "shader_support" for e in CATALOGUE)
    return [e for e in fit if e.role != "shader_pack" or can_run]


def _support_for(mc: str, loader: str) -> Optional[Entry]:
    return next((e for e in CATALOGUE if e.role == "shader_support" and _fits(e, mc, loader)), None)


def needs(e: Entry, mc: str, loader: str, pack_ids: set[str]) -> list[str]:
    """Ids of catalogue entries this one cannot work without that the pack does not already have."""
    if e.role == "shader_pack":
        if "shader_support" in _pack_roles(pack_ids):
            return []
        support = _support_for(mc, loader)
        return [support.id] if support else []
    return [i for i in REQUIRES.get(e.id, ()) if i not in pack_ids]


def _short(title: str) -> str:
    return title.split()[0]


def tip(world: str, mc: str, loader: str, pack_ids: set[str], offered: list[Entry]) -> Optional[dict]:
    """One sentence about shaders for this world, with what the button adds. None when there is nothing to say."""
    packs = [e for e in offered if e.role == "shader_pack"]
    if not packs:
        return None
    pick = next((e for e in packs if e.popular), packs[0])
    have = [_BY_ID[i].title for i in pack_ids if PROVIDES.get(i) == "shader_support" and i in _BY_ID]
    if have:
        return {"text": f"Shaders are ready to go. The {world} pack already has {' and '.join(sorted(have))}, so all you "
                        f"need is a shader pack. {pick.title} is the one most people pick.",
                "add": [pick.id], "label": f"Add {_short(pick.title)}"}
    support = next((e for e in offered if e.role == "shader_support"), None)
    if support is None:
        return None
    return {"text": f"Want shaders while you're here? {world} is on {LOADER_NAMES.get(loader, loader)} {mc}, so shaders "
                    f"need {support.title}. {pick.title} is the one most people pick.",
            "add": [support.id, pick.id], "label": f"Add {_short(support.title)} and {_short(pick.title)}"}
