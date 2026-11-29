"""Sanity checks on a build-your-own mod list: things that would bite players or the server, found from the list alone.

Each check says what is wrong in plain words and, where Mudhut can fix it in one press, what the fix is.
Nothing here changes anything."""

SHADER_MODS = {"oculus", "iris", "optifine"}
SHADER_FOR = {"FORGE": ("oculus", "Oculus"), "NEOFORGE": ("oculus", "Oculus"), "FABRIC": ("iris", "Iris"), "QUILT": ("iris", "Iris")}
RENDERERS = {"sodium", "embeddium", "rubidium", "optifine"}
# Mods that only draw things on a player's screen: the server gains nothing from loading them
CLIENT_ONLY = {"sodium", "embeddium", "rubidium", "iris", "oculus", "immediatelyfast", "entityculling", "mouse-tweaks", "modmenu",
               "xaeros-minimap", "xaeros-world-map", "betterf3", "dynamic-fps", "better-ping-display", "reeses-sodium-options"}
# Tools that only ever run on the server. Players never need them, and in a player pack they can do harm: Chunky in the
# pack silently broke Distant Horizons for every client on Foundry (2026-11-09) until it was set to "server only".
SERVER_ONLY_TOOLS = {"chunky", "chunkyborder"}
HOOKS_A_CLIENT_MOD = {"chunky": "Distant Horizons"}
OVERLAPS = [("recipe viewers", {"jei", "rei", "emi"}, "JEI, REI and EMI all show recipes, so one is enough"),
            ("minimaps", {"journeymap", "xaeros-minimap", "voxelmap"}, "Two minimaps draw over each other")]


def check(mods, loader: str) -> list[dict]:
    slugs = {m.slug: m for m in mods}
    out = []
    # 1. players have the speed mod but nothing that loads shaders
    if mods and loader in SHADER_FOR and not (SHADER_MODS & slugs.keys()):
        slug, name = SHADER_FOR[loader]
        out.append({"id": "shaders", "level": "info", "title": "Players cannot use shader packs",
                    "detail": f"Nothing in this pack loads shaders. {name} adds that for players only: the server is not touched and does not restart.",
                    "fix": {"kind": "shaders", "slug": slug, "name": name}})
    # 2. two optimisers fighting over the same job crash the game
    both = sorted(RENDERERS & slugs.keys())
    if len(both) > 1:
        out.append({"id": "renderers", "level": "warn", "title": "Two rendering mods that clash",
                    "detail": f"{', '.join(slugs[s].title for s in both)} do the same job and will crash the game together. Keep one.", "fix": None})
    # 3. screen-only mods that the server is also loading
    wasted = [m for m in mods if m.slug in CLIENT_ONLY and m.server != "unsupported"]
    if wasted:
        out.append({"id": "client-only", "level": "warn", "title": "Screen-only mods are loaded on the server",
                    "detail": "These only change what a player sees. The server cannot use them and may refuse to start with them: " +
                              ", ".join(m.title for m in wasted) + ".",
                    "fix": {"kind": "players-only", "mods": [{"project_id": m.project_id, "title": m.title} for m in wasted]}})
    # 3b. server-side tools that players would download
    visible = [m for m in mods if m.slug in SERVER_ONLY_TOOLS and m.client != "unsupported" and m.server != "unsupported"]
    if visible:
        hooks = sorted({HOOKS_A_CLIENT_MOD[m.slug] for m in visible if m.slug in HOOKS_A_CLIENT_MOD and
                        (HOOKS_A_CLIENT_MOD[m.slug].replace(" ", "").lower() in slugs)})
        out.append({"id": "server-only", "level": "warn" if hooks else "info",
                    "title": "Server tools are in the player pack",
                    "detail": ", ".join(m.title for m in visible) + " only work on the server; players never need them. " +
                              (f"They can also hook {', '.join(hooks)} on each player's game and stop it working. " if hooks else "") +
                              "Marking them server only keeps them on the server and out of what players download.",
                    "fix": {"kind": "server-only", "mods": [{"project_id": m.project_id, "title": m.title} for m in visible]}})
    # 4. more than one of a kind
    for label, group, why in OVERLAPS:
        found = sorted(group & slugs.keys())
        if len(found) > 1:
            out.append({"id": "overlap-" + label.split()[0], "level": "info", "title": f"More than one of the {label}",
                        "detail": f"{why}: {', '.join(slugs[s].title for s in found)}.", "fix": None})
    # 5. files Mudhut cannot download for players
    blocked = [m for m in mods if m.download_blocked and m.client != "unsupported"]
    if blocked:
        out.append({"id": "manual", "level": "info", "title": f"{len(blocked)} mod{'s' if len(blocked) != 1 else ''} players must download by hand",
                    "detail": "The authors block automatic downloads, so these are left out of the player pack and listed in manual-install.txt: " +
                              ", ".join(m.title for m in blocked) + ".", "fix": None})
    return out
