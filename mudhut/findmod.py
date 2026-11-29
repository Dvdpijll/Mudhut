"""Find the mod that stops a server starting: switch half the suspects off on a throwaway copy, see whether it
starts, and keep the half that holds the culprit.

Switching a mod off also switches off every mod that needs it (read from the jars' own metadata), so a round
never fails only because a library went missing. A round that fails with "missing mod" anyway (old packs whose
jars don't list their needs) counts as "can't tell", and the other half is tried instead.

This module only plans; main.run_findmod boots the copies. Rounds:

1. everything on: it must fail, or there is nothing to find on a fresh world;
2. every mod off: it must start, or the cause is not a mod (the loader or the config);
3. halves, until one mod (plus whatever needs it) is left.
"""
from pathlib import Path
from typing import Optional

from . import dependencies

MAX_ROUNDS = 16


def graph(mods_dir: Path, loader: Optional[str]) -> dict[str, dict]:
    """{jar file name: {'provides': {ids}, 'needs': {ids}}} for the jars in a mods folder."""
    out = {}
    for f in sorted(mods_dir.glob("*.jar")) if mods_dir.is_dir() else ():
        if f.is_symlink() or not f.is_file():
            continue
        try:
            meta = dependencies.inspect_jar(f, "", loader)
            provides = {k.lower() for k in meta["provided"]} | {b.lower() for b in meta["bundled"]}
            needs = {r["id"].lower() for r in meta["ranges"] if r["required"]}
        except Exception:  # noqa: BLE001 - an odd or broken jar simply has no known needs
            provides, needs = set(), set()
        out[f.name] = {"provides": provides, "needs": needs}
    # Ids the loader and the game provide themselves are never missing.
    builtin = {"minecraft", "java", "forge", "neoforge", "fabricloader", "fabric-loader", "quilt_loader", "fml", "mcp"}
    for g in out.values():
        g["needs"] = {n for n in g["needs"] if n not in builtin and n not in g["provides"]}
    return out


def closure(off: set[str], g: dict[str, dict]) -> set[str]:
    """`off` plus every jar that needs something only the switched-off jars provided."""
    off = set(off)
    while True:
        on = [f for f in g if f not in off]
        have = set().union(*(g[f]["provides"] for f in on)) if on else set()
        gone = set().union(*(g[f]["provides"] for f in off)) if off else set()
        more = {f for f in on if (g[f]["needs"] & gone) - have}
        if not more:
            return off
        off |= more


def start(g: dict[str, dict]) -> dict:
    return {"stage": "baseline", "suspects": sorted(g), "cleared": [], "rounds": [], "try": None, "skipped_half": False,
            "done": False, "result": None}


def next_off(st: dict, g: dict[str, dict]) -> Optional[set[str]]:
    """The jars to switch off in the next round, or None when finished. Records the half being tried in st['try']."""
    if st["done"]:
        return None
    if st["stage"] == "baseline":
        return set()
    if st["stage"] == "none":
        return set(g)
    sus = st["suspects"]
    if len(sus) <= 1 or len(st["rounds"]) >= MAX_ROUNDS:
        return None
    half = sus[:len(sus) // 2] if not st["skipped_half"] else sus[len(sus) // 2:]
    off = closure(set(st["cleared"]) | set(half), g)
    tried = sorted(off & set(sus))
    if set(tried) == set(sus):                 # the half drags every suspect with it: can't split further
        return None
    st["try"] = tried
    return off


def record(st: dict, off: set[str], outcome: str, note: str = "") -> None:
    """outcome: 'starts' | 'fails' | 'unclear' (failed for a missing mod)."""
    st["rounds"].append({"off": len(off), "outcome": outcome, "note": note[-300:], "stage": st["stage"],
                         "trying": len(st["try"] or [])})
    if st["stage"] == "baseline":
        if outcome == "starts":
            st.update(done=True, result={"kind": "starts", "text": "It starts fine on a fresh world with every mod on. "
                      "The crash needs your world (a broken chunk or an item) or players, so switching mods off can't find it."})
        else:
            st["stage"] = "none"
        return
    if st["stage"] == "none":
        if outcome != "starts":
            st.update(done=True, result={"kind": "not-mods", "text": "It doesn't start even with every mod switched off, "
                      "so the cause isn't a mod: look at the loader version, the Java version or the config files."})
        else:
            st["stage"] = "halves"
        return
    tried = set(st["try"] or [])
    if outcome == "fails":                       # still broken with these off: they're not it
        st["cleared"] = sorted(set(st["cleared"]) | off)   # and they stay off: fewer mods, quicker boots
        st["suspects"] = [s for s in st["suspects"] if s not in tried]
        st["skipped_half"] = False
    elif outcome == "starts":                    # fixed by switching these off: it's one of them
        st["suspects"] = [s for s in st["suspects"] if s in tried]
        st["skipped_half"] = False
    elif not st["skipped_half"]:
        st["skipped_half"] = True                # try the other half before giving up
    else:
        st["done"] = True
    st["try"] = None


def finish(st: dict, g: dict[str, dict]) -> dict:
    """The answer once next_off says there is nothing more to try."""
    if st["result"]:
        return st["result"]
    sus = st["suspects"]
    if len(sus) == 1:
        culprit = sus[0]
        with_it = sorted(closure({culprit}, g) - {culprit})
        return {"kind": "found", "culprit": culprit, "with": with_it,
                "text": f"{culprit} stops it starting." + (f" Switching it off also switches off {len(with_it)} mod"
                                                         f"{'s' if len(with_it) != 1 else ''} that need it." if with_it else "")}
    return {"kind": "narrowed", "suspects": sus,
            "text": f"It's one of these {len(sus)} mods; they can't be split further because they need each other "
                    "(or their jars don't say what they need)."}
