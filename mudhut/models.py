"""Server settings: the single source of truth for one server.

Everything the admin page can change about a server is a field here. The
compose file is generated from this (see compose.py) and never hand-edited.
"""
import posixpath
from pathlib import Path
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from . import custom_server

SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$")

ServerType = Literal["VANILLA", "PAPER", "FABRIC", "QUILT", "NEOFORGE", "FORGE", "CUSTOM"]

# Env vars Mudhut sets itself. extra_env may not override them, or the settings
# page would silently stop meaning what it says.
MANAGED_ENV = {
    "EULA", "TYPE", "VERSION", "FABRIC_LOADER_VERSION", "QUILT_LOADER_VERSION",
    "NEOFORGE_VERSION", "FORGE_VERSION", "INIT_MEMORY", "MAX_MEMORY", "MEMORY",
    "MODE", "DIFFICULTY", "PVP", "HARDCORE", "ALLOW_FLIGHT", "ENABLE_COMMAND_BLOCK",
    "VIEW_DISTANCE", "SIMULATION_DISTANCE", "SPAWN_PROTECTION", "MAX_PLAYERS", "MOTD", "ONLINE_MODE",
    "ENABLE_WHITELIST", "ENFORCE_WHITELIST", "WHITELIST", "EXISTING_WHITELIST_FILE",
    "OPS", "EXISTING_OPS_FILE", "ENABLE_RCON", "RCON_PASSWORD", "RCON_PORT",
    "SERVER_PORT", "PACKWIZ_URL", "USE_AIKAR_FLAGS",
    "MODPACK_PLATFORM", "MOD_PLATFORM", "MODRINTH_MODPACK", "MODRINTH_VERSION",
    "CF_API_KEY", "CF_SLUG", "CF_PAGE_URL", "CF_FILE_ID", "CF_DOWNLOADS_REPO",
}

PackSource = Literal["none", "modrinth", "curseforge", "packwiz", "custom"]
Side = Literal["required", "optional", "unsupported"]


class CustomMod(BaseModel):
    """One pinned file in a pack built in Mudhut (pack_source='custom')."""
    source: Literal["modrinth", "curseforge"] = "modrinth"
    cf_project_id: int = Field(0, ge=0)
    cf_file_id: int = Field(0, ge=0)
    download_blocked: bool = False
    manual_url: str = Field("", max_length=500)
    project_id: str = Field(pattern=r"^(?:[A-Za-z0-9]{6,12}|cf-[0-9]{1,12})$")
    slug: str = Field(max_length=100)
    title: str = Field(max_length=80)
    icon: str = Field("", max_length=300)
    version_id: str = Field(pattern=r"^(?:[A-Za-z0-9]{6,12}|cf-[0-9]{1,12})$")
    version_number: str = Field("", max_length=60)
    channel: Literal["release", "beta", "alpha"] = "release"
    # The real file name (the server downloads it under this name and stale-jar checks match on it), so it can't be
    # cleaned up - only path-like and shell/markup-special characters are refused. "Arda's Sculks 1.4.3.5_1 [FORGE]
    # [1.20.1].jar" failed here until 0.49.4.
    filename: str = Field(pattern=r"^[A-Za-z0-9._+\-\[\]() '!&,#~@=]{1,120}\.jar$")
    url: str = Field("", max_length=500)
    sha1: str = Field(pattern=r"^[a-f0-9]{40}$")
    sha512: str = Field("", pattern=r"^(?:[a-f0-9]{128})?$")
    size: int = Field(0, ge=0)
    client: Side = "required"
    server: Side = "required"          # "unsupported" = client-only: players get it, the server doesn't
    game_versions: list[str] = Field(default_factory=list)
    loaders: list[str] = Field(default_factory=list)
    required_by: list[str] = Field(default_factory=list)   # project ids that need this one
    auto: bool = False                 # added as a dependency, not picked by the admin
    pinned: bool = False               # the admin chose this exact version: updates leave it alone
    dependencies: list[dict] = Field(default_factory=list, max_length=256)
    provided: dict[str, str] = Field(default_factory=dict)
    ranges: list[dict] = Field(default_factory=list, max_length=512)
    bundled: list[str] = Field(default_factory=list, max_length=512)   # mod ids packed inside the jar (JarJar)
    dependency_notes: list[str] = Field(default_factory=list, max_length=256)

    @model_validator(mode="after")
    def _source_file(self):
        if self.source == "modrinth":
            if not re.fullmatch(r'[A-Za-z0-9]{6,12}', self.project_id) or not re.fullmatch(r'[A-Za-z0-9]{6,12}', self.version_id):
                raise ValueError('Invalid Modrinth identity')
            if not self.url.startswith('https://cdn.modrinth.com/') or not self.sha512:
                raise ValueError('Modrinth files require a CDN URL and SHA-512')
            if self.download_blocked or self.cf_project_id or self.cf_file_id:
                raise ValueError('Modrinth files cannot carry CurseForge settings')
        else:
            if self.project_id != f'cf-{self.cf_project_id}' or self.version_id != f'cf-{self.cf_file_id}' or not self.cf_project_id or not self.cf_file_id:
                raise ValueError('CurseForge files need matching project and file IDs')
            from urllib.parse import urlsplit
            u = urlsplit(self.url)
            if not self.download_blocked and (u.scheme != 'https' or u.hostname not in ('edge.forgecdn.net','mediafilez.forgecdn.net','media.forgecdn.net') or u.username or u.password or u.port not in (None,443)):
                raise ValueError('Invalid CurseForge download URL')
            if self.download_blocked and self.url:
                raise ValueError('Blocked files must not carry an automatic download URL')
            if not re.fullmatch(r'https://www\.curseforge\.com/minecraft/mc-mods/[a-z0-9_-]+/files/[0-9]+', self.manual_url):
                raise ValueError('Invalid CurseForge manual download page')
        return self

# Which env var carries the loader version for each server type.
LOADER_ENV = {
    "FABRIC": "FABRIC_LOADER_VERSION",
    "QUILT": "QUILT_LOADER_VERSION",
    "NEOFORGE": "NEOFORGE_VERSION",
    "FORGE": "FORGE_VERSION",
}


class ServerSettings(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    subdomain: str = Field(description="Address = <subdomain>.<domain>")
    old_addresses: list[str] = Field(default_factory=list, max_length=5,
                                     description="Earlier addresses that still lead here, so saved server entries keep working")
    data_path: str = Field(description="Absolute host path of the server's /data folder")

    type: ServerType = "VANILLA"
    version: str = Field("LATEST", max_length=20)
    loader_version: str = Field("", max_length=40, description="Blank = loader's latest for this version")
    java: Literal["auto", "8", "11", "17", "21", "25", "latest"] = "auto"
    # ---- type CUSTOM: a server pack the admin unzipped into the folder (see custom_server.py) ----
    custom_jar: str = Field("", max_length=400, description="CUSTOM: the launcher jar - a file name in the server folder, a /data/ path or an https link")
    jvm_args: str = Field("", max_length=custom_server.MAX_ARGS_LEN, description="CUSTOM: extra Java arguments, e.g. -Dfml.readTimeout=180 @java9args.txt")
    start_timeout_minutes: int = Field(10, ge=1, le=120, description="How long Apply waits for the world to finish loading")

    world_warning_pct: int = Field(70, ge=1, le=100)

    memory_gb: float = Field(3, ge=1, le=64, description="Max Java heap")

    gamemode: Literal["survival", "creative", "adventure", "spectator"] = "survival"
    difficulty: Literal["peaceful", "easy", "normal", "hard"] = "normal"
    pvp: bool = True
    hardcore: bool = False
    allow_flight: bool = False
    command_blocks: bool = False
    view_distance: int = Field(12, ge=3, le=32)
    simulation_distance: int = Field(8, ge=3, le=32)
    spawn_protection: int = Field(16, ge=0, le=256)   # radius around world spawn only ops can build/open things in; 0 = off
    max_players: int = Field(10, ge=1, le=200)
    motd: str = Field("", max_length=120)
    pack_notice: str = Field("", max_length=90, description="Set by Apply when the mods players install changed: added to the server list message")
    whitelist_enabled: bool = True
    online_mode: bool = True

    # ---- player page ----
    show_to_players: bool = Field(True, description="List this server on the player page")
    players_can_wake: bool = Field(True, description="Players can start it from the player page")
    suggest_extras: bool = Field(True, description="Suggest extras to players automatically")
    player_extras: bool = Field(False, description="Players can search for and keep their own extras (and use a private Prism link)")
    player_extras_max: int = Field(20, ge=1, le=100, description="Most personal extras one player may keep for this world")
    player_extras_mb: int = Field(250, ge=1, le=5000, description="Most megabytes of personal extras one player may keep for this world")
    description: str = Field("", max_length=300, description="A line or two for the player page")
    featured: bool = Field(False, description="Shown big at the top of the player page")
    web_chat: bool = Field(True, description="Players can read the in-game chat on the player page and send messages into it")
    places: bool = Field(True, description="Players can save named places, shown on the player page and the live map")
    screenshots: bool = Field(True, description="Players can share screenshots in a gallery on the player page")
    apply_quiet_minutes: int = Field(15, ge=1, le=240, description="Apply when empty waits until nobody has been on for this long")
    live_map: bool = Field(False, description="A 3D BlueMap of the world on the player page")

    auto_sleep: bool = Field(True, description="mc-router stops it when idle and wakes it on connect")
    publish_port: Optional[int] = Field(None, ge=1024, le=65535,
                                        description="Optional direct port, e.g. while players move to the address")
    # ---- modpack ----
    # A pack decides the Minecraft + loader version itself, so type/version are
    # ignored when pack_source != "none". Packs are always pinned: an unpinned
    # CurseForge pack silently upgrades itself on every start.
    pack_source: PackSource = "none"
    modrinth_project: str = Field("", max_length=100, description="Slug or ID")
    modrinth_version: str = Field("", max_length=40, description="Version ID (pinned)")
    cf_slug: str = Field("", max_length=100)
    cf_file_id: str = Field("", max_length=20, description="File ID (pinned)")
    pack_url: str = Field("", max_length=500, description="packwiz pack.toml URL")
    pack_snapshot: str = Field("", pattern=r"^(?:[a-f0-9]{64})?$")
    pack_label: str = Field("", max_length=120, description="Human name of the pinned pack version")
    custom_mods: list[CustomMod] = Field(default_factory=list, max_length=400,
                                         description="pack_source='custom': the mods, each pinned to one file")
    unmanaged_jars: list[str] = Field(default_factory=list, max_length=256,
                                      description="Jars in mods/ that 'Use the mods already here' did not recognise: kept, not managed, not 'stale'")

    # ---- backups ----
    backup_every_hours: int = Field(6, ge=0, le=168, description="0 = no scheduled backups")
    backup_keep_last: int = Field(6, ge=1, le=100)
    backup_keep_daily: int = Field(7, ge=0, le=60)
    backup_keep_weekly: int = Field(4, ge=0, le=52)
    backup_before_apply: bool = True

    extra_env: dict[str, str] = Field(default_factory=dict)

    @property
    def sleeps(self) -> bool:
        """Whether mc-router may put it to sleep. Never with a direct port: players
        on that port bypass the router, so it would think the server is empty."""
        return self.auto_sleep and not self.publish_port

    @model_validator(mode="after")
    def _pack_pinned(self):
        if self.pack_source == "modrinth":
            if not self.modrinth_project:
                raise ValueError("Modrinth pack: choose a project")
            if not self.modrinth_version:
                raise ValueError("Modrinth pack: pick a version to pin")
        if self.pack_source == "curseforge":
            if not self.cf_slug:
                raise ValueError("CurseForge pack: choose a project")
            if not re.fullmatch(r"\d+", self.cf_file_id or ""):
                raise ValueError("CurseForge pack: pick a version (file ID) to pin")
        if self.pack_source == "packwiz" and not self.pack_url:
            raise ValueError("packwiz: enter the pack.toml URL")
        if self.type == "CUSTOM" and self.pack_source == "custom":
            # Switching a server to the Custom type: its own pack ships the mods, so the build-your-own list is
            # simply no longer used (the stored list stays, in case the type is changed back).
            self.pack_source = "none"
        if self.pack_source == "custom" and self.type not in LOADER_ENV:
            raise ValueError("Your own pack needs a mod loader: set the server type to Fabric, Quilt, NeoForge or Forge")
        if self.type == "CUSTOM":
            self._check_custom()
        return self

    def _check_custom(self) -> None:
        if self.pack_source != "none":
            raise ValueError("A custom server runs the server pack you unzipped into its folder: leave the modpack source on none")
        self.custom_jar = custom_server.normalise_jar(self.custom_jar)
        self.jvm_args = custom_server.check_jvm_args(self.jvm_args)
        if self.java not in custom_server.JAVA_CHOICES:
            raise ValueError("A custom server needs its Java version chosen (8, 11, 17, 21 or 25) - it can't be worked out from the "
                             "Minecraft version. Use the one your server pack asks for")
        if not self.version or self.version.upper() == "LATEST":
            raise ValueError("A custom server needs its Minecraft version (for example 1.7.10)")
        if self.live_map:
            raise ValueError(custom_server.unsupported("CUSTOM", self.version)["live_map"])
        minor = custom_server.mc_minor(self.version)
        if self.gamemode == "spectator" and minor is not None and minor < 8:
            raise ValueError("Spectator mode does not exist before Minecraft 1.8: pick survival, creative or adventure")
        clash = sorted({"JVM_OPTS", "JVM_XX_OPTS", "CUSTOM_SERVER", "GENERIC_PACK", "GENERIC_PACKS"} & set(self.extra_env))
        if clash:
            raise ValueError(f"{', '.join(clash)} is managed by Mudhut for custom servers - use Jar to run / Java arguments")

    @field_validator("modrinth_project", "modrinth_version", "cf_slug")
    @classmethod
    def _ident(cls, v: str) -> str:
        v = v.strip()
        if v and not re.fullmatch(r"[A-Za-z0-9._-]+", v):
            raise ValueError("letters, numbers, dot, dash or underscore only")
        return v

    @field_validator("subdomain")
    @classmethod
    def _subdomain(cls, v: str) -> str:
        v = v.strip().lower()
        if not SLUG_RE.match(v):
            raise ValueError("letters, numbers and dashes only (max 32)")
        return v

    @field_validator("old_addresses")
    @classmethod
    def _old_addresses(cls, v: list[str]) -> list[str]:
        out = []
        for a in v:
            a = a.strip().lower()
            if not a:
                continue
            if not SLUG_RE.match(a):
                raise ValueError(f"old address '{a}': letters, numbers and dashes only (max 32)")
            if a not in out:
                out.append(a)
        return out

    @model_validator(mode="after")
    def _old_not_current(self):
        self.old_addresses = [a for a in self.old_addresses if a != self.subdomain]
        return self

    @property
    def addresses(self) -> list[str]:
        """Every name players can use: the current one first."""
        return [self.subdomain, *self.old_addresses]

    @field_validator("data_path")
    @classmethod
    def _data_path(cls, v: str) -> str:
        v = v.strip().replace("\\", "/")
        # Drive-letter paths are only for running the test suite on Windows.
        if not (v.startswith("/") or re.match(r"^[A-Za-z]:/", v)):
            raise ValueError("must be an absolute path")
        return posixpath.normpath(v)

    @field_validator("version", "loader_version")
    @classmethod
    def _version(cls, v: str) -> str:
        v = v.strip()
        if v and not re.match(r"^[A-Za-z0-9._+-]+$", v):
            raise ValueError("invalid version")
        return v

    @field_validator("motd", "pack_notice")
    @classmethod
    def _motd(cls, v: str) -> str:
        return v.replace("\r", " ").replace("\n", " ").strip()

    @field_validator("pack_url")
    @classmethod
    def _pack_url(cls, v: str) -> str:
        v = v.strip()
        if v and not re.match(r"^https?://", v):
            raise ValueError("must be an http(s) URL")
        return v

    @field_validator("extra_env")
    @classmethod
    def _extra_env(cls, v: dict[str, str]) -> dict[str, str]:
        for k in v:
            if not re.match(r"^[A-Z_][A-Z0-9_]*$", k):
                raise ValueError(f"{k}: env names are UPPER_CASE")
            if k in MANAGED_ENV:
                raise ValueError(f"{k} is managed by Mudhut - use the setting instead")
        return v


def modrinth_projects(s: ServerSettings) -> list[str]:
    """MODRINTH_PROJECTS for this server before any extras (the map): the admin's own
    entries from extra_env, then a built pack's server-side mods, each pinned."""
    import re as _re
    out = [p for p in _re.split(r"[,\s]+", s.extra_env.get("MODRINTH_PROJECTS", "")) if p]
    if s.pack_source == "custom":
        out += [f"{m.project_id}:{m.version_id}" for m in s.custom_mods if m.server != "unsupported" and m.source == "modrinth"]
    return out


def inside_root(path: str, root: str) -> bool:
    try:
        target, base = Path(path).resolve(), Path(root).resolve()
        return target != base and target.is_relative_to(base)
    except (OSError, RuntimeError):
        return False
