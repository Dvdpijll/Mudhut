"""Staff roles and permissions for the admin page.

admin      everything, including managing admins and Mudhut's own settings.
moderator  only the servers they were given, and only the permissions an admin ticked for them.

Moderators are deny-by-default: a request is allowed only if it matches the table below, on a server
they were given, and carries a permission they hold. Anything new that gets added to the app is
therefore admin-only until someone decides otherwise here.
"""
import re

ROLES = ("admin", "moderator")

# key -> (label, what it allows). Order is the order shown in the UI.
PERMS = {
    "run": ("Run the server", "Start, stop and restart; console and commands"),
    "people": ("Whitelist and ops", "Add or remove people on a server's whitelist and ops list"),
    "backups_create": ("Take backups", "Make a backup now"),
    "settings": ("Everyday settings", "Change settings (game mode, MOTD, memory, backups...), Apply them, set the picture"),
    "versions_packs": ("Versions and packs", "Change Minecraft version, loader and modpack; add, remove and update mods"),
    "world": ("World tools and live map", "Pre-generate the world, run the live map"),
    "schedule": ("Timed tasks", "Create timed restarts, messages, commands and backups (each kind also needs the matching permission above)"),
    "files": ("Edit files", "Browse and edit the server's config files (each save is kept and can be brought back)"),
    "backups_manage": ("Restore and manage backups", "Restore, download, check and delete backups"),
    "players": ("Player accounts and requests", "Player accounts, invite links and mod suggestions (for every server)"),
    "advanced": ("Host-level settings", "Data folder, address, port, Java, extra environment and the compose file. These reach the host: "
                                          "only for someone you'd trust with it."),
}
PRESETS = {
    "basic": ["run", "people", "backups_create", "settings"],
    "trusted": [k for k in PERMS if k != "advanced"],
}
DEFAULT_PERMS = PRESETS["basic"]

# Which permission each setting needs (settings not listed need "settings").
FIELD_PERM = {
    **{k: "advanced" for k in ("data_path", "extra_env", "publish_port", "subdomain", "old_addresses", "java", "jvm_args")},
    **{k: "versions_packs" for k in ("type", "version", "loader_version", "pack_source", "modrinth_project",
                                     "modrinth_version", "cf_slug", "cf_file_id", "pack_url", "pack_snapshot",
                                     "pack_label", "custom_mods", "custom_jar", "unmanaged_jars")},
}


def clean_perms(perms) -> list[str]:
    bad = [p for p in perms if p not in PERMS]
    if bad:
        raise ValueError("Unknown permission: " + ", ".join(bad))
    return [p for p in PERMS if p in set(perms)]


def locked_fields(perms) -> list[str]:
    """Settings a moderator holding `perms` may NOT change."""
    held = set(perms)
    return sorted(f for f, p in FIELD_PERM.items() if p not in held)


# (method, path after /api/servers/<id>, permission or None = any moderator on that server)
ON_SERVER = [
    ("GET", r"/health/events", None),
    ("GET", r"", None),
    ("GET", r"/(health|history|logs|logs/live|metrics|playtime|startup-crash|access|backups|updates|map|world|world-stats|world/plan|pack)", None),
    ("PUT", r"", "settings"),                                   # which fields: FIELD_PERM, checked in the handler
    ("PUT", r"/picture", "settings"), ("DELETE", r"/picture", "settings"),
    ("POST", r"/apply", "settings"), ("POST", r"/apply/queue", "settings"), ("DELETE", r"/apply/queue", "settings"),
    ("POST", r"/power/(start|stop|restart)", "run"),
    ("POST", r"/console", "run"),
    ("POST", r"/backups", "backups_create"),
    ("POST", r"/people", "people"), ("DELETE", r"/people/[^/]+/[^/]+", "people"),
    ("GET", r"/pack/search", "versions_packs"), ("GET", r"/pack/curseforge/[^/]+/files", "versions_packs"),
    ("POST", r"/pack/mods", "versions_packs"), ("DELETE", r"/pack/mods/[^/]+", "versions_packs"),
    ("POST", r"/pack/mods/[^/]+/side", "versions_packs"), ("POST", r"/pack/update", "versions_packs"),
    ("POST", r"/updates/(apply|check|rollback)", "versions_packs"), ("PUT", r"/updates/auto", "versions_packs"),
    ("POST", r"/map/render", "world"),
    ("POST", r"/world/(area|build|cancel|chunky|detect|discover|plan/run)", "world"),
    ("PUT", r"/world/plan", "world"),
    ("POST", r"/world/schedule", "world"), ("PUT", r"/world/schedule", "world"), ("DELETE", r"/world/schedule", "world"),
    ("GET", r"/files", "files"), ("GET", r"/file", "files"), ("GET", r"/file/version", "files"),
    ("GET", r"/file/download", "files"), ("GET", r"/files/download", "files"),
    ("POST", r"/file/diff", "files"), ("PUT", r"/file", "files"),
    ("GET", r"/compose", "advanced"),
    # added in Mudhut 0.2x-0.47 and ported in 0.48
    ("GET", r"/findmod", "versions_packs"), ("POST", r"/findmod", "versions_packs"),
    ("GET", r"/serverpack", "versions_packs"), ("POST", r"/serverpack", "versions_packs"),
    ("POST", r"/serverpack/(file|upload)", "versions_packs"),
    ("GET", r"/kept", "versions_packs"), ("DELETE", r"/kept/[^/]+", "versions_packs"),
    ("POST", r"/pack/rebuild", "versions_packs"),
    ("GET", r"/extras", "versions_packs"), ("GET", r"/extras/search", "versions_packs"), ("POST", r"/extras", "versions_packs"),
    ("PUT", r"/extras/[^/]+", "versions_packs"), ("DELETE", r"/extras/[^/]+", "versions_packs"),
    ("GET", r"/pack/mods/[^/]+/(versions|preview)", "versions_packs"), ("POST", r"/pack/mods/[^/]+/(version|pin)", "versions_packs"),
    ("GET", r"/pack/update/preview", "versions_packs"), ("GET", r"/pack/adopt/preview", "versions_packs"),
    ("POST", r"/pack/adopt", "versions_packs"),
    ("GET", r"/world/estimate", "world"),
    ("GET", r"/preflight", "settings"), ("POST", r"/preflight", "settings"),
    ("GET", r"/crash-guard", "settings"), ("PUT", r"/crash-guard", "settings"),
    ("GET", r"/gamerules", None), ("POST", r"/gamerules", "run"),
    ("GET", r"/suggestions", "players"), ("POST", r"/access/all", "players"),
    ("GET", r"/player-extras", "players"), ("DELETE", r"/player-extras/\d+/[A-Za-z0-9]+", "players"),
    ("POST", r"/player-extras/\d+/link/revoke", "players"),
    ("GET", r"/tasks", None),
    ("POST", r"/tasks", "schedule"), ("PUT", r"/tasks/\d+", "schedule"), ("DELETE", r"/tasks/\d+", "schedule"),
    ("POST", r"/tasks/\d+/run", "schedule"),
]

# Backups are addressed by id, not by server; main.py looks up which server a backup belongs to.
ON_BACKUP = [
    ("DELETE", r"/api/backups/(\d+)", "backups_manage"),
    ("GET", r"/api/backups/(\d+)/download", "backups_manage"),
    ("POST", r"/api/backups/(\d+)/(check|restore|test-boot)", "backups_manage"),
]

# Jobs are addressed by id too; main.py checks the job's server (0.49.2: any moderator could read any job).
ON_JOB = [
    ("GET", r"/api/jobs/(\d+)", None),
]

# Not tied to a server.
GLOBAL = [
    ("GET", r"/api/servers", None),
    ("GET", r"/api/versions(/loaders)?", None),
    ("GET", r"/api/ports", None),
    ("GET", r"/api/capacity", None),
    ("GET", r"/api/packs/(search|versions)", "versions_packs"),
    ("POST", r"/api/suggestions/\d+/replies", "players"),
    ("GET", r"/api/events", "players"), ("POST", r"/api/events", "players"),
    ("PUT", r"/api/events/[^/]+", "players"), ("DELETE", r"/api/events/[^/]+", "players"),
    ("GET", r"/api/play-notice", "players"), ("PUT", r"/api/play-notice", "players"),
    ("GET", r"/api/push", None), ("POST", r"/api/push/(subscribe|unsubscribe|test)", None), ("PUT", r"/api/push/events", None),
    ("POST", r"/api/logout", None),
    ("POST", r"/api/account/password", None),
    ("POST", r"/api/account/2fa/(start|enable|disable)", None),
    ("GET", r"/api/players", "players"), ("POST", r"/api/players", "players"),
    ("PUT", r"/api/players/\d+", "players"), ("DELETE", r"/api/players/\d+", "players"),
    ("GET", r"/api/players/\d+/personal-extras", "players"),
    ("POST", r"/api/players/\d+/[a-z-]+", "players"),
    ("GET", r"/api/requests", "players"), ("POST", r"/api/requests/\d+/(approve|decline)", "players"),
    ("GET", r"/api/suggestions", "players"), ("POST", r"/api/suggestions/\d+/decide", "players"),
    ("PUT", r"/api/access/claims", "players"),
]


def _compile(rows):
    return [(m, re.compile(p + "$"), perm) for m, p, perm in rows]


_ON_SERVER, _ON_BACKUP, _ON_JOB, _GLOBAL = _compile(ON_SERVER), _compile(ON_BACKUP), _compile(ON_JOB), _compile(GLOBAL)
_SERVER_PATH = re.compile(r"^/api/servers/([^/]+)((?:/.*)?)$")


def decide(method: str, path: str):
    """For a moderator: (kind, target, permission) when the request is on the list, else None.
    kind 'any' = any staff member; 'server' = target is a server id; 'backup' = target is a backup id; 'job' = a job id."""
    path = path.rstrip("/") or "/"
    for m, rx, perm in _GLOBAL:
        if m == method and rx.match(path):
            return ("any", None, perm)
    for m, rx, perm in _ON_BACKUP:
        hit = rx.match(path)
        if m == method and hit:
            return ("backup", int(hit.group(1)), perm)
    for m, rx, perm in _ON_JOB:
        hit = rx.match(path)
        if m == method and hit:
            return ("job", int(hit.group(1)), perm)
    hit = _SERVER_PATH.match(path)
    if hit:
        sid, rest = hit.group(1), hit.group(2)
        for m, rx, perm in _ON_SERVER:
            if m == method and rx.match(rest):
                return ("server", sid, perm)
    return None
