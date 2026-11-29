"""Mudhut web app: admin API + static admin page."""
import copy
import datetime as dt
import gzip
import hashlib
import html
import ipaddress
import json
import os
import re
import secrets
import shutil
import tarfile
import threading
import time
import requests
import logging
import urllib.parse
import urllib.request
import zoneinfo
from email.utils import parseaddr
from html import escape as html_escape
from contextlib import contextmanager, asynccontextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional, Literal

import segno
import yaml
import zipfile
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool, StrictInt, ValidationError, model_validator
from starlette.middleware.sessions import SessionMiddleware

from . import ai, personal, suggest, applyqueue, crashguard, livelog, extras, gamerules, suggestions, packcheck, push, restarts, access, adopt, __version__, auth, backups, compose, custom_pack, custom_server, cfmods, emails, importer, mailer, maps, mods, mojang, player_stats, packs, people, playtime, rcon, versions, pack_snapshots, updates, composeimport, fileedit, staff, tasks, totp, updatecheck, webpush as pushlib
from .config import Config, load
from .db import DB
from .docker_ctl import DockerCtl, DockerUnavailable
from .startup import wait_for_start
from . import manager_service, serverpack_service
from . import capacity, chat, findmod, places, getstarted
from .player_notifications import pack_fingerprint
from . import restore_staging
from . import outbound_upgrade
from . import drift, serverpack
from . import activity_paging
from . import personal_clients
from .update_service import Deps as UpdateDeps, UpdateBody, UpdateService
from .jobs import Busy, Jobs
from .models import LOADER_ENV, CustomMod, ServerSettings, inside_root
from .monitor import RANGES, Monitor, tree_size


def activity_args(limit: int = Query(10, ge=1, le=25), offset: int = Query(0, ge=0, le=1000000),
                 since: Optional[float] = Query(None, ge=0, allow_inf_nan=False),
                 until: Optional[float] = Query(None, ge=0, allow_inf_nan=False),
                 before_id: Optional[int] = Query(None, ge=0)) -> dict:
    if since is not None and until is not None and since > until:
        raise HTTPException(400, "Activity start must be before its end")
    return dict(limit=limit, offset=offset, since=since, until=until, before_id=before_id)


STATIC = Path(__file__).parent / "static"
FAILED_BACKUP_RETRY = 3600  # seconds
# Settings that only change Mudhut's own behaviour - no container change needed.
MUDHUT_ONLY = {"world_warning_pct", "pack_label", "unmanaged_jars", "show_to_players", "players_can_wake", "description", "featured", "apply_quiet_minutes",
               "suggest_extras", "web_chat", "places", "screenshots", "player_extras", "player_extras_max", "player_extras_mb"}
WAKE_COOLDOWN = 60  # seconds between player wake-ups of one server
INVITE_DAYS = 7     # how long an invite / password-reset link works
FORGOT_MINUTES = 60      # a link from "Forgot password?" works this long
FORGOT_COOLDOWN = 600    # at most one "Forgot password?" email per player per 10 minutes
EMAIL_RE = re.compile(r"^[^@\s<>,;\"]+@[^@\s<>,;\"]+\.[^@\s<>,;\".]+$")
log = logging.getLogger("mudhut")
PLAYER_USERNAME = re.compile(r"^[A-Za-z0-9_.-]{3,20}$")
CHECK_AFTER = 300            # seconds a new backup waits before its automatic check
TESTBOOT_TIMEOUT = 15 * 60   # big modpacks take minutes to start
TESTBOOT_POLL = 5
FINDMOD_STAY = 45  # seconds a mod-finder copy must keep running after "Done" to count as started
MEMINFO = Path("/proc/meminfo")   # where "will this start?" looks up free memory
DONE_RE = re.compile(r"\bDone \([0-9.,]+m?s\)!")


# ---- request bodies ----------------------------------------------------------
class SetupBody(BaseModel):
    code: str = Field("", max_length=100)
    username: str = Field(min_length=2, max_length=32)
    password: str = Field(min_length=10, max_length=200)
    domain: str = Field("", max_length=200)
    timezone: str = Field("", max_length=64)
    public_url: str = Field("", max_length=200)
    eula: bool


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)
    code: str = Field("", max_length=40)      # 6-digit app code or a recovery code, once 2FA is on


class ProxyAuthBody(BaseModel):
    enabled: bool
    trusted: str = Field("", max_length=400)         # comma-separated addresses or networks of the proxy
    header: str = Field("Remote-User", max_length=64)


class TaskBody(BaseModel):
    name: str = Field(max_length=80)
    kind: str = Field(max_length=20)
    arg: str = Field("", max_length=400)
    days: int = Field(tasks.EVERY_DAY, ge=0, le=255)
    at: str = Field("04:00", max_length=5)
    warn: list[int] = Field(default_factory=list, max_length=8)
    enabled: bool = True


class PushSubscribeBody(BaseModel):
    endpoint: str = Field(max_length=600)
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)
    events: Optional[list[str]] = Field(None, max_length=20)


class PushEventsBody(BaseModel):
    endpoint: str = Field(max_length=600)
    events: list[str] = Field(max_length=20)


class PushEndpointBody(BaseModel):
    endpoint: str = Field(max_length=600)


class PlayerNotificationBody(BaseModel):
    email_friends: Optional[StrictBool] = None
    pack_server: str = Field('', max_length=64)
    pack_email: Optional[StrictBool] = None


class UpdateInfoBody(BaseModel):
    enabled: bool


class GettingStartedBody(BaseModel):
    hidden: bool


class FileDiffBody(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    text: str = Field(max_length=1_200_000)
    etag: str = Field("", max_length=64)          # the version the editor opened; empty = diff against what's there


class FileSaveBody(FileDiffBody):
    etag: str = Field(min_length=1, max_length=64)


class TotpEnableBody(BaseModel):
    code: str = Field(min_length=6, max_length=12)


class TotpDisableBody(BaseModel):
    password: str = Field(max_length=200)
    code: str = Field(max_length=40)


class MetaBody(BaseModel):
    domain: str = Field(max_length=200)
    cf_api_key: Optional[str] = Field(None, max_length=200, description="None = leave unchanged, '' = remove")
    public_url: Optional[str] = Field(None, max_length=200, description="None = leave unchanged, '' = remove")
    timezone: Optional[str] = Field(None, max_length=64, description="None = leave unchanged")


class CreateBody(BaseModel):
    settings: ServerSettings
    whitelist: list[dict] = []
    ops: list[dict] = []


class PersonBody(BaseModel):
    kind: str = Field(pattern="^(whitelist|op)$")
    name: str


class ConsoleBody(BaseModel):
    command: str = Field(min_length=1, max_length=500)


class PlayerBody(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    mc_name: str = Field("", max_length=16)
    email: Optional[str] = Field(None, max_length=200, description="None = leave unchanged, '' = remove")
    send_email: bool = False   # adding: email the invite straight away


class McNameBody(BaseModel):
    name: str = Field(min_length=1, max_length=16)


class SuggestBody(BaseModel):
    kind: Literal["mod", "server", "problem"]
    server_id: str = Field("", max_length=64)
    title: str = Field(min_length=2, max_length=100)
    link: str = Field("", max_length=300, pattern=r"^(?:https?://\S+)?$")
    note: str = Field("", max_length=500)


class SuggestDecideBody(BaseModel):
    state: Literal["done", "declined", "planned"]
    reason: str = Field("", max_length=300)


class ReplyBody(BaseModel):
    body: str = Field(min_length=1, max_length=500)


class EventBody(BaseModel):
    title: str = Field(min_length=2, max_length=100)
    body: str = Field("", max_length=1000)
    server_id: str = Field("", max_length=64)
    starts_at: Optional[float] = None          # None = news, no date
    email: bool = False                        # email the players who can see it (once)


class ChatBody(BaseModel):
    body: str = Field(min_length=1, max_length=1000)


class PlaceBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    note: str = Field("", max_length=400)
    here: bool = False                 # where the player is standing right now
    dim: str = Field("minecraft:overworld", max_length=130)
    x: Optional[float] = None
    y: Optional[float] = None
    z: Optional[float] = None
    shared: bool = True


class WatchBody(BaseModel):
    kind: Literal["online", "friend"]
    target: str = Field(min_length=1, max_length=64)
    on: bool = True


class LinkBody(BaseModel):
    send_email: bool = False


class ForgotBody(BaseModel):
    who: str = Field(min_length=1, max_length=200)   # username or email address


class PlayerEmailBody(BaseModel):
    email: str = Field("", max_length=200)
    password: str = Field(min_length=1, max_length=200)


class AccessBody(BaseModel):
    server_id: str = Field(min_length=1, max_length=64)
    kind: str = Field(pattern="^(whitelist|op|manager)$")
    on: bool


class SetupAccountBody(BaseModel):
    token: str = Field(max_length=100)
    username: str = Field("", max_length=20)
    password: str = Field(min_length=8, max_length=200)


class InviteBody(BaseModel):
    token: str = Field(max_length=100)


class PasswordBody(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(min_length=8, max_length=200)


class AdminAddBody(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    role: Literal["admin", "moderator"] = "admin"
    all_servers: bool = False                              # moderators: every server, now and later
    servers: list[str] = Field(default_factory=list, max_length=500)
    perms: Optional[list[str]] = Field(None, max_length=30, description="staff.PERMS keys; None = the basic preset")
    max_memory_gb: Optional[float] = Field(None, ge=0, le=512, description="most RAM they may give a server; 0 = no cap")


class AdminAccessBody(BaseModel):
    role: Literal["admin", "moderator"]
    all_servers: bool = False
    servers: list[str] = Field(default_factory=list, max_length=500)
    perms: Optional[list[str]] = Field(None, max_length=30, description="None = leave as they are")
    max_memory_gb: Optional[float] = Field(None, ge=0, le=512, description="None = leave as it is; 0 = no cap")


class AdminInviteBody(BaseModel):
    token: str = Field(min_length=10, max_length=100)
    password: Optional[str] = Field(None, min_length=10, max_length=200)


class AdminPasswordBody(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(min_length=10, max_length=200)


class NotifyBody(BaseModel):
    smtp_host: str = Field("", max_length=200)
    smtp_port: int = Field(587, ge=1, le=65535)
    smtp_security: str = Field("starttls", pattern="^(starttls|ssl|none)$")
    smtp_username: str = Field("", max_length=200)
    smtp_password: Optional[str] = Field(None, max_length=500, description="None = leave unchanged")
    smtp_from: str = Field("", max_length=200)
    email_to: str = Field("", max_length=1000)
    alerts: bool = True
    report_every: str = Field("off", pattern="^(off|daily|weekly)$")
    report_hour: int = Field(8, ge=0, le=23)
    access_emails: bool = True   # email the admin about Minecraft names
    push_url: Optional[str] = Field(None, max_length=500, description="None = leave unchanged, empty = switch off")
    push_format: str = Field("ntfy", pattern="^(ntfy|discord|json)$")
    activity_url: Optional[str] = Field(None, max_length=500, description="None = leave unchanged, empty = switch off")
    activity_format: str = Field("discord", pattern="^(ntfy|discord|json)$")
    activity_joins: bool = True
    activity_leaves: bool = True


class RemoveBody(BaseModel):
    backup_first: bool = True    # kept for old clients; a final backup is always taken now (D41)


class InspectBody(BaseModel):
    data_path: str


class ZipImportBody(BaseModel):
    data_path: str = Field(max_length=500)
    name: str = Field(max_length=200)
    label: str = Field(default="import", max_length=40)


class ComposeImportBody(BaseModel):
    text: str = Field(max_length=composeimport.MAX_TEXT)
    service: str = Field("", max_length=100)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _docker_time(s: Optional[str]) -> Optional[float]:
    """Docker timestamps have nanoseconds and 'Z'; zero time means 'never'."""
    if not s or s.startswith("0001"):
        return None
    m = re.match(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", s)
    if not m:
        return None
    return dt.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()


def _clean_domain(d: str) -> str:
    d = d.strip().lower().strip(".")
    if d.startswith(("http://", "https://")):
        raise HTTPException(400, "Domain only, without http:// (e.g. mc.example.com)")
    return d


def _clean_public_url(u: str) -> str:
    u = u.strip().rstrip("/")
    if u and not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?", u):
        raise HTTPException(400, "Player page address: just the start of the web address, "
                                 "e.g. https://play.example.com")
    return u


def _clean_email(e: Optional[str]) -> str:
    e = (e or "").strip()
    if e and not EMAIL_RE.match(e):
        raise HTTPException(400, "That email address doesn't look right")
    return e


def _clean_timezone(tz: str) -> str:
    tz = tz.strip()
    if tz and tz not in zoneinfo.available_timezones():
        raise HTTPException(400, f"Unknown time zone '{tz}' - pick one from the list, e.g. Europe/London")
    return tz


KEPT_RE = re.compile(r"\.before-restore-\d{8}-\d{6}$")

# Browsers keep scripts and styles that come without caching rules, so after an
# update a phone could run the old app.js for hours. Each page links its files
# with ?v=<hash of every static file>: new code = new URL = fetched at once.
STATIC_VERSION = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(STATIC.iterdir()) if p.is_file())).hexdigest()[:10]
STATIC_REF = re.compile(r"""(/static/[A-Za-z0-9._-]+\.(?:js|css|svg))(?=["'])""")


class VersionedStatic(StaticFiles):
    """A ?v=<hash> address never changes content, so browsers and Cloudflare may keep it for a year
    instead of asking again on every page load. Plain addresses keep the default revalidation."""
    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200 and re.search(rb"(^|&)v=", scope.get("query_string", b"")):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def page(name: str, status_code: int = 200) -> HTMLResponse:
    html = STATIC_REF.sub(rf"\1?v={STATIC_VERSION}", (STATIC / name).read_text(encoding="utf-8"))
    return HTMLResponse(html, status_code=status_code, headers={"Cache-Control": "no-cache"})

# Everything the player page needs - and nothing else. The admin API controls Docker.
PLAYER_PATHS = re.compile(r"^/(play|join/[^/]+|api/play/.+|map/[A-Za-z0-9_-]+(?:/.*)?|static/(play(-shell|-home|-world|-setup)?\.(js|css)|scene\.js|style\.css|icon\.svg|pwa\.js|offline\.html|apple-touch-icon\.png|icon-(192|512|maskable-512)\.png)|play\.webmanifest|sw\.js|offline\.html)$")


def _http_get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=2) as r:
        return r.read(2_000_000)


def player_only(app):
    """The same app, cut down to the player page, for the public port. A reverse
    proxy pointed at this port can't expose the admin page however it's set up."""
    async def guarded(scope, receive, send):
        if scope["type"] != "http":
            return  # no websockets; lifespan is the main port's job
        path = scope["path"]
        if path == "/":
            return await RedirectResponse("/play", status_code=302)(scope, receive, send)
        if not PLAYER_PATHS.match(path):
            return await PlainTextResponse("Not found", status_code=404)(scope, receive, send)
        # Marks the public port: a proxy sign-in header is never honoured here, whatever the settings say.
        await app({**scope, "mudhut_public": True}, receive, send)
    return guarded


def create_app(cfg: Optional[Config] = None, *, docker: Optional[DockerCtl] = None,
               lookup: Callable[[str], dict] = mojang.lookup,
               rcon_cmd: Callable[..., str] = rcon.command,
               send_mail: Callable[..., None] = mailer.send,
               name_lookup: Callable[[str], str] = mojang.name_of,
               live_fetch: Optional[Callable[[str], bytes]] = None,
               update_fetch: Optional[Callable[[str, dict], bytes]] = None,
               push_send: Optional[Callable[[dict, str, str, str], None]] = None,
               dns_resolve: Optional[Callable[[str], list]] = None,
               status_fetch: Optional[Callable[[str, str], dict]] = None) -> FastAPI:
    cfg = cfg or load()
    from . import private_state
    private_state.prepare(cfg.data_dir, Path(cfg.servers_root), cfg.backups_dir)
    db = DB(cfg.data_dir / "mudhut.db")
    outbound_upgrade.review(db)
    stats_reader=player_stats.Reader(background=True)
    dk = docker or DockerCtl(cfg)
    throttle = auth.Throttle()
    player_throttle = auth.Throttle()

    app = FastAPI(title="Mudhut", version=__version__, docs_url=None, redoc_url=None)
    app.state.stats_reader=stats_reader
    app.add_middleware(SessionMiddleware, secret_key=auth.load_secret(cfg.data_dir),
                       session_cookie="mudhut_session", max_age=14 * 24 * 3600,
                       same_site="strict", https_only=cfg.secure_cookies)
    app.state.db, app.state.cfg = db, cfg
    app.state.live_fetch = live_fetch      # tests stand in for BlueMap inside a server
    app.state.update_fetch = update_fetch  # ...and for GitHub's releases page
    app.state.download = None              # ...and for GitHub (BlueMap downloads)
    app.state.mod_download = None          # injectable passive jar cache transport

    # ---- guards ---------------------------------------------------------------
    # Picture uploads are the only big player-page bodies: they get their handler's own cap (SHOT_MAX/THUMB_MAX
    # below), everything else on the player page stays small. Before 0.49.2 the 64 KB cap hit pictures too.
    SHOT_UPLOAD = re.compile(r"/api/play/[^/]+/shots")
    THUMB_UPLOAD = re.compile(r"/api/play/[^/]+/shots/\d+/thumb")
    FILE_BODY = re.compile(r"/api/servers/[^/]+/file(?:/diff)?")

    def body_limit(request: Request) -> int:
        path = request.url.path
        if request.method == "POST" and SHOT_UPLOAD.fullmatch(path):
            return 4 * 1024 * 1024
        if request.method == "PUT" and THUMB_UPLOAD.fullmatch(path):
            return 400 * 1024
        # The file editor sends up to 1 MB of text as JSON, where every quote, backslash, tab and newline takes
        # two bytes (control characters six). A 1 MB cap refused files the editor itself had opened.
        if request.method in ("PUT", "POST") and FILE_BODY.fullmatch(path):
            return 6 * fileedit.MAX_BYTES + 65536
        return 65536 if path.startswith("/api/play/") else 1048576

    @app.middleware("http")
    async def csrf_guard(request: Request, call_next):
        limit = body_limit(request)
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > limit:
            return JSONResponse({"detail":"Request body is too large"}, status_code=413)
        original_receive = request._receive
        received = 0
        async def bounded_receive():
            nonlocal received
            message = await original_receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(413, "Request body is too large")
            return message
        request._receive = bounded_receive
        # Mutations must carry a custom header. Browsers can't add one cross-site
        # without a CORS preflight, which we never grant.
        if request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get("x-mudhut") != "1":
                return JSONResponse({"detail": "missing X-Mudhut header"}, status_code=403)
        response = await call_next(request)
        if received > limit:
            return JSONResponse({"detail":"Request body is too large"}, status_code=413)
        # Live state must never come from a cache (browser, proxy or CDN). Pack files set
        # their own long-lived rule and keep it.
        if request.url.path.startswith("/api/") and "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
        return response

    def has_users() -> bool:
        return db.one("SELECT 1 FROM users LIMIT 1") is not None

    @app.middleware("http")
    async def browser_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if response.headers.get("content-type", "").startswith("text/html"):
            # Map viewers and untrusted pack files already carry their own stricter/specialised policy.
            if "content-security-policy" not in response.headers:
                response.headers["Content-Security-Policy"] = (
                    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                    "img-src 'self' data: blob: https:; font-src 'self' data:; connect-src 'self'; "
                    "worker-src 'self' blob:; frame-src 'self'; media-src 'self' blob:; "
                    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
                response.headers["X-Frame-Options"] = "DENY"
        return response

    # A fresh install can be reached by anyone on the network before the admin
    # exists, and the admin controls Docker. The setup wizard therefore needs a
    # code that only someone who can read the container's logs (or data dir) has.
    code_file = cfg.data_dir / "setup-code"
    app.state.setup_code = None
    if not has_users():
        app.state.setup_code = private_state.load_or_create(
            code_file, lambda: secrets.token_urlsafe(9).encode()).decode().strip()
        print(f"\n  Mudhut setup code: {app.state.setup_code}\n"
              f"  (enter it on the setup page; also saved in {code_file})\n", flush=True)

    def proxy_networks() -> list:
        out = []
        for part in db.get_meta("proxy_auth_trusted", "").split(","):
            try:
                if part.strip():
                    out.append(ipaddress.ip_network(part.strip(), strict=False))
            except ValueError:
                pass
        return out

    def proxy_user(request: Request) -> Optional[str]:
        """The admin a trusted reverse proxy (Authelia, Authentik...) says is signed in - only when the
        setting is on, the request really came from a trusted address, and it's the admin port."""
        if db.get_meta("proxy_auth", "") != "1" or request.scope.get("mudhut_public") or request.client is None:
            return None
        try:
            peer = ipaddress.ip_address(request.client.host)
        except ValueError:
            return None
        if not any(peer in n for n in proxy_networks()):
            return None
        claimed = request.headers.get(db.get_meta("proxy_auth_header", "") or "Remote-User", "").strip()
        if not claimed:
            return None
        r = db.one("SELECT username FROM users WHERE lower(username)=? AND pw_hash!=''", (claimed.lower(),))
        return r["username"] if r else None       # never creates an account: the admin must already exist

    def session_user(request: Request) -> Optional[str]:
        name = request.session.get("user")
        if not name:
            return proxy_user(request)
        r = db.one("SELECT session_ver, created_at FROM users WHERE username=?", (name,))
        # session_ver bumps on a password change/reset: every other session ends. created_at pins the session to
        # this account: a removed admin's cookie must not wake up when someone is added again under the same name
        # (the new account's session_ver starts over at 0). Players have the same guard (player_since).
        if (r is None or request.session.get("user_ver") != r["session_ver"]
                or request.session.get("user_since") != r["created_at"]):
            return None
        return name

    def staff_of(name: str) -> dict:
        r = db.one("SELECT role, all_servers, perms, max_memory_gb FROM users WHERE username=?", (name,))
        if r is None or r["role"] == "admin":
            return {"role": "admin", "all": True, "perms": list(staff.PERMS), "max_memory_gb": 0}
        return {"role": r["role"], "all": bool(r["all_servers"]), "perms": json.loads(r["perms"] or "[]"),
                "max_memory_gb": r["max_memory_gb"] or 0}

    def staff_servers(name: str) -> Optional[set]:
        """None = every server (admins, and moderators with 'all servers'); else the ids they were given."""
        s = staff_of(name)
        if s["role"] == "admin" or s["all"]:
            return None
        return {r["server_id"] for r in db.q("SELECT server_id FROM staff_servers WHERE username=?", (name,))}

    def user(request: Request) -> str:
        name = session_user(request)
        if not name:
            raise HTTPException(401, "Not logged in")
        me = staff_of(name)
        if me["role"] != "admin":
            # Moderators are deny-by-default: see staff.py for exactly what they may do.
            verdict = staff.decide(request.method, request.url.path)
            if verdict is None:
                raise HTTPException(403, "Your account can't do that - ask an admin")
            kind, target, perm = verdict
            if perm and perm not in me["perms"]:
                raise HTTPException(403, f"You haven't been given permission for that ({staff.PERMS[perm][0]}) - ask an admin")
            if kind == "backup":
                b = db.one("SELECT server_id FROM backups WHERE id=?", (target,))
                kind, target = "server", (b["server_id"] if b else None)
            if kind == "job":
                j = jobs.get(target)
                if j is not None and not j.get("server_id"):
                    raise HTTPException(403, "Your account can't do that - ask an admin")   # host-wide jobs: admins only
                kind, target = "server", (j["server_id"] if j else None)
            if kind == "server" and target is not None:
                allowed = staff_servers(name)
                if allowed is not None and target not in allowed:
                    raise HTTPException(403, "You haven't been given access to that server")
        return name

    def sign_in_admin(request: Request, username: str) -> None:
        r = db.one("SELECT session_ver, created_at FROM users WHERE username=?", (username,))
        request.session["user"] = username
        request.session["user_ver"] = r["session_ver"]
        request.session["user_since"] = r["created_at"]

    def get_server(server_id: str) -> dict:
        row = db.one("SELECT * FROM servers WHERE id=?", (server_id,))
        if row is None:
            raise HTTPException(404, "No such server")
        return dict(row)

    def settings_of(row: dict) -> ServerSettings:
        return ServerSettings.model_validate_json(row["settings"])

    def live_settings(row: dict) -> ServerSettings:
        return ServerSettings.model_validate_json(row["applied"] or row["settings"])

    def known_status(server_id: str) -> dict:
        status = dk.status(server_id)
        state = status.get("state")
        if state == "restarting":
            raise HTTPException(409, "It keeps crashing and restarting, so its world can't be backed up safely. "
                                     "Press Stop, then try again - a stopped server is backed up as it is.")
        if state == "paused":
            raise HTTPException(409, "It's paused in Docker. Press Stop, then try again.")
        if state not in ("running", "exited", "created", "missing"):
            raise HTTPException(503, f"Can't tell what state the server is in ({state}) - is Docker reachable? "
                                     "Nothing was changed.")
        return status

    def phase_of(server_id: str, row: dict, st: dict) -> str:
        """What the server is doing, in the words both pages use. Docker's "exited" is two different things:
        asleep (mc-router wakes it when someone joins) or stopped (nobody's join will start it). That follows the
        APPLIED settings, because the router's wake labels come from the last Apply, not a saved edit.
        held | starting | running | asleep | stopped | restarting | paused | missing | unknown"""
        state = st.get("state")
        if crashguard.get(db, server_id)["held"] and state != "running":
            return "held"
        if state == "running":
            h = st.get("health")
            if h == "starting":
                return "starting"
            if h == "unhealthy":      # Docker gives up waiting after ~2 min; big packs are still loading then
                started = _docker_time(st.get("started_at"))
                limit = live_settings(row).start_timeout_minutes * 60
                if started and time.time() - started < limit:
                    return "starting"
            return "running"
        if state in ("exited", "created"):
            return "asleep" if live_settings(row).sleeps else "stopped"
        return state if state in ("restarting", "paused", "missing") else "unknown"

    def status_of(server_id: str, row: dict) -> dict:
        st = dk.status(server_id)
        st["phase"] = phase_of(server_id, row, st)
        return st

    def say(progress: Callable[[str], None], msg: str) -> None:
        """Progress for clean-up steps that must run even while Mudhut shuts down."""
        try:
            progress(msg)
        except RuntimeError:
            pass

    def pending(row: dict) -> list[str]:
        """Settings fields that differ from what the container was last created with."""
        if not row["applied"]:
            return ["(never applied)"]
        new, old = json.loads(row["settings"]), json.loads(row["applied"])
        # Backup settings and labels are Mudhut-side only - no container change needed.
        out = [k for k in new if new.get(k) != old.get(k)
               and not k.startswith("backup_") and k not in MUDHUT_ONLY]
        # The domain is a Mudhut setting, not a server one: after it changes, the router
        # still sends players to the old address until the server is applied again.
        if "address" not in out and routed_address(row["id"]) not in (None, address(settings_of(row))):
            out.append("address")
        return out

    def routed_address(server_id: str) -> Optional[str]:
        """The address mc-router was given at the last Apply (None if unknown)."""
        try:
            doc = yaml.safe_load((cfg.stacks_dir / f"{server_id}.yml").read_text(encoding="utf-8"))
            # The label is "<address>,<old address>,..." (old ones keep working); the first entry is the current address.
            return str(doc["services"]["server"]["labels"]["mc-router.host"]).split(",")[0].strip()
        except (OSError, KeyError, TypeError, yaml.YAMLError):
            return None

    def address(s: ServerSettings) -> str:
        domain = db.get_meta("domain")
        return f"{s.subdomain}.{domain}" if domain else s.subdomain

    def try_rcon(server_id: str, row: dict, cmd: str, timeout: float = 3) -> Optional[str]:
        try:
            return rcon_cmd(f"mudhut-{server_id}", compose.RCON_PORT, row["rcon_password"], cmd, timeout=timeout)
        except rcon.RconError:
            return None

    def sync_files(server_id: str, s: ServerSettings) -> None:
        folder = Path(s.data_path)
        try:
            folder.mkdir(parents=True)
        except FileExistsError:
            pass  # existing/adopted folders keep their owner and permissions
        else:
            if os.name == "posix" and os.geteuid() == 0:
                os.chown(folder, 1000, 1000)  # only a new folder; the game's unprivileged default
        people.write_lists(s.data_path, db.people(server_id, "whitelist"), db.people(server_id, "op"))

    def check_path(s: ServerSettings) -> None:
        if not inside_root(s.data_path, cfg.servers_root):
            raise HTTPException(400, f"Server folders must be inside {cfg.servers_root}")
        if Path(s.data_path).is_symlink():
            raise HTTPException(400, "A server's world folder cannot be a symlink")
        if Path(cfg.backups_dir).resolve().is_relative_to(Path(s.data_path).resolve()):
            raise HTTPException(400, "Backups must be stored outside the world being backed up")

    def unique_address(s: ServerSettings, exclude: str = "") -> None:
        for r in db.q("SELECT id, settings FROM servers WHERE id != ?", (exclude,)):
            other = ServerSettings.model_validate_json(r["settings"])
            for a in s.addresses:
                if a in other.addresses:
                    raise HTTPException(409, f"'{a}' is already used by {other.name}"
                                             + ("" if a == other.subdomain else " (as an old address)"))
            a, b = Path(other.data_path).resolve(), Path(s.data_path).resolve()
            if a.is_relative_to(b) or b.is_relative_to(a):
                raise HTTPException(409, f"That folder is already used by {other.name}")
            if s.publish_port and other.publish_port == s.publish_port:
                raise HTTPException(409, f"Port {s.publish_port} is already used by {other.name}")

    def used_ports() -> dict[int, str]:
        ports: dict[int, str] = {}
        if dk.enabled:
            try:
                ports.update(dk.used_ports())
            except DockerUnavailable:
                pass
        ports.setdefault(compose.GAME_PORT, "mc-router")  # the shared player port
        for r in db.q("SELECT id, settings FROM servers"):
            p = ServerSettings.model_validate_json(r["settings"]).publish_port
            if p:
                ports.setdefault(p, f"mudhut-{r['id']}")
        return ports

    def port_taken(server_id: str, port: Optional[int]) -> Optional[str]:
        if not port:
            return None
        owner = used_ports().get(port)
        return owner if owner and owner != f"mudhut-{server_id}" else None

    def world_in_use(server_id: str, data_path: str) -> Optional[str]:
        """Name of another running container using this world, if any. Two
        servers on one world corrupt it - the classic adoption mistake."""
        if not dk.enabled:
            return None
        try:
            containers = dk.all_minecraft()
        except DockerUnavailable as e:
            raise HTTPException(503, "Cannot check world ownership in Docker") from e
        for c in containers:
            if (c["role"] == "server" and c["state"] == "running" and c["data_path"] and Path(c["data_path"]).resolve() == Path(data_path).resolve()
                    and c["name"] != f"mudhut-{server_id}"):
                return c["name"]
        return None

    def folder_users(target: Path) -> list[str]:
        """Every registered server or container (running or not) whose world is this
        folder or lives inside it - a kept folder can have been adopted since."""
        t = target.resolve()
        users = []
        for r in db.q("SELECT id, settings, applied FROM servers"):
            for raw in (r["settings"], r["applied"]):
                if raw and Path(ServerSettings.model_validate_json(raw).data_path).resolve().is_relative_to(t):
                    users.append(ServerSettings.model_validate_json(raw).name)
                    break
        if dk.enabled:
            try:
                containers = dk.all_minecraft()
            except DockerUnavailable as e:
                raise HTTPException(503, "Cannot check in Docker whether a container uses this folder") from e
            users += [c["name"] for c in containers
                      if c["data_path"] and Path(c["data_path"]).resolve().is_relative_to(t)]
        return users

    def check_world_free(server_id: str, row: dict) -> None:
        """Before anything boots a server: no other container may be running on its world."""
        other = world_in_use(server_id, live_settings(row).data_path)
        if other:
            raise HTTPException(409, f"Container '{other}' is running on this world. Stop it first - "
                                     "two servers on one world will corrupt it.")

    # ---- jobs + backups ------------------------------------------------------------
    def job_done(job: dict) -> None:
        if job["state"] in ("failed", "interrupted"):
            db.log(job["server_id"], job["actor"], f"{job['kind']} {job['state']}", {"error": job["message"][-2000:]})
            if job["kind"] == "apply" and job["actor"].endswith(" (queued)"):
                row = db.one("SELECT settings FROM servers WHERE id=?", (job["server_id"],))
                name = json.loads(row["settings"]).get("name", job["server_id"]) if row else job["server_id"]
                mon.notice("queued-apply-failed:" + job["server_id"], f"Queued apply failed: {name}",
                           f"The apply Mudhut ran by itself for {name} didn't finish: {job['message'][-300:]} "
                           "Open the server to see where it stands.")

    def recovery_for(kind: str, last_step: str) -> str:
        """What the admin should do about a job that never finished."""
        return {
            "world plan": "The plan was interrupted. Mudhut restores the normal profile; completed dimensions remain recorded and partial targets rerun safely. Check the World tab before resuming.",
            "world build": "The world build was interrupted. Mudhut retries restoring the normal profile. Check the World tab and server status before building again. Partial chunks are kept; no built area is recorded until completion.",
            "apply": "Apply was cut off part-way. Check the server's status, then press Apply again - it's safe to repeat.",
            "restore": "The restore was cut off. If the world looks wrong, the previous one is kept as a "
                       "'.before-restore-' folder (Backups tab) and the backup can be restored again. "
                       "If the server shows as not created, press Apply.",
            "backup": "The backup didn't finish, so nothing was saved. Press 'Back up now' or wait for the "
                      "schedule. If world saving was paused, Mudhut switches it back on by itself.",
            "cleanup": "Deleting an old world folder was cut off, so part of it may be left. Delete it again "
                       "from the Backups tab.",
            "remove": "Removing this server from Mudhut was cut off. Its world folder wasn't touched - "
                      "press Remove again.",
            "update": "The update was cut off. Open the server's Updates tab: it says what was interrupted and offers 'Roll back' to return to the version from before the update.",
            "update rollback": "The rollback was cut off. Open the server's Updates tab and press 'Roll back' again - it is safe to repeat.",
            "check": "The backup check was cut off - run it again.",
            "test boot": "The test boot was cut off. Mudhut cleaned up the test copy when it started again - "
                         "run it again.",
        }.get(kind, "Check the server, then try again.") + (f" (Last step: {last_step}.)" if last_step else "")

    class Store:
        COLS = "id, server_id, kind, actor, state, message, started, finished, recovery, dismissed"

        def begin(self, job: dict) -> int:
            return db.insert("INSERT INTO jobs(server_id, kind, actor, state, message, started) VALUES(?,?,?,?,?,?)",
                             (job["server_id"], job["kind"], job["actor"], job["state"], job["message"], job["started"]))

        def save(self, job: dict) -> None:
            recovery = recovery_for(job["kind"], "") if job["state"] == "interrupted" else ""
            db.x("UPDATE jobs SET state=?, message=?, finished=?, recovery=? WHERE id=?",
                 (job["state"], job["message"][-2000:], job["finished"], recovery, job["id"]))

        def get(self, job_id: int) -> Optional[dict]:
            r = db.one(f"SELECT {self.COLS} FROM jobs WHERE id=?", (job_id,))
            return dict(r) if r else None

        def recent(self, limit: int) -> list[dict]:
            return [dict(r) for r in db.q(f"SELECT {self.COLS} FROM jobs ORDER BY started DESC LIMIT ?", (limit,))]

    # Jobs still "running" in the table were cut off by a restart or crash: keep them
    # on record with their last step and what to do, instead of losing them.
    for r in db.q("SELECT * FROM jobs WHERE state='running'"):
        what = recovery_for(r["kind"], r["message"] if r["message"] != "starting" else "")
        db.x("UPDATE jobs SET state='interrupted', finished=?, recovery=? WHERE id=?", (time.time(), what, r["id"]))
        db.log(r["server_id"], "system", f"{r['kind']} interrupted", {"last_step": r["message"], "what_to_do": what})
    for sid, rec in updates.reconcile(db):
        db.log(sid, "system", "update interrupted", {"was": rec["interrupted_from"], "backup_id": rec.get("backup_id")})
    db.x("DELETE FROM jobs WHERE finished < ? AND state != 'interrupted'", (time.time() - 90 * 86400,))

    jobs = Jobs(on_finish=job_done, store=Store())
    app.state.jobs = jobs

    @contextmanager
    def operation(server_id: str, kind: str):
        if kind != 'world build recovery' and db.get_meta('world_build:' + server_id):
            raise HTTPException(409, 'World build normal profile recovery is pending')
        try:
            with jobs.guard(server_id, kind) as reservation:
                yield reservation
        except Busy as e:
            raise HTTPException(409, str(e)) from e

    # Jobs live in memory, so a backup still "running" at start-up was cut off by a
    # restart: it would otherwise show as running forever and refuse to be deleted.
    db.x("UPDATE backups SET state='failed', note='interrupted - Mudhut restarted' WHERE state='running'")
    for leftover in cfg.backups_dir.glob("*/*.tar.gz.partial") if cfg.backups_dir.is_dir() else ():
        leftover.unlink(missing_ok=True)
    protected_restore_paths = [cfg.data_dir, cfg.stacks_dir, cfg.backups_dir]
    for row in db.q('SELECT settings,applied FROM servers'):
        for raw in (row['settings'], row['applied']):
            if raw:
                protected_restore_paths.append(ServerSettings.model_validate_json(raw).data_path)
    restore_staging.cleanup(db, protected_restore_paths)

    def prune(server_id: str, s: ServerSettings) -> int:
        rows = [dict(r) for r in db.q("SELECT id, created_at, kind, state, file FROM backups "
                                      "WHERE server_id=? AND state='ok'", (server_id,))]
        keep = backups.choose_keep(rows, s.backup_keep_last, s.backup_keep_daily, s.backup_keep_weekly)
        removed = 0
        for r in rows:
            if r["id"] not in keep:
                Path(r["file"]).unlink(missing_ok=True)
                db.x("UPDATE backups SET state='deleted' WHERE id=?", (r["id"],))
                removed += 1
        return removed

    def resume_saves(server_id: str, row: dict) -> bool:
        for _ in range(3):
            reply = try_rcon(server_id, row, "save-on", timeout=5)
            if reply is not None and rcon.saving_enabled(reply):
                db.x("DELETE FROM meta WHERE key=?", ("save_pause:" + server_id,))
                return True
        return False

    def recover_saves() -> None:
        for marker in db.q("SELECT key FROM meta WHERE key LIKE 'save_pause:%'"):
            sid = marker["key"].removeprefix("save_pause:")
            if jobs.active(sid):
                continue
            try:
                with operation(sid, "save recovery"):
                    status = known_status(sid)
                    if status["state"] == "running":
                        resume_saves(sid, get_server(sid))
                    else:
                        db.x("DELETE FROM meta WHERE key=?", (marker["key"],))
            except HTTPException:
                continue

    app.state.recover_saves = recover_saves
    recover_saves()

    def run_backup(server_id: str, kind: str, progress: Callable[[str], None], *, do_prune: bool = True) -> str:
        row = get_server(server_id)
        s = live_settings(row)
        check_path(s)
        other = world_in_use(server_id, s.data_path)
        if other:
            raise RuntimeError(f"Another container uses this world: {other}")
        status = known_status(server_id)
        # An import's target settings do not prove what created its existing world.
        verified = bool(row["applied"]) and not (s.pack_source == "packwiz" and not s.pack_snapshot)
        runtime = {"settings": json.loads(s.model_dump_json()), "compose": render_for(server_id, row, s)} if verified else None
        if verified and s.version.upper() == "LATEST" and s.pack_source in ("none", "packwiz"):
            found = importer.inspect(s.data_path).get("world_version")
            if found:
                pinned = s.model_copy(update={"version": found})
                runtime = {"settings": json.loads(pinned.model_dump_json()), "compose": render_for(server_id, row, pinned)}
            else:
                runtime = None  # backup is usable manually; an automatic restore must know its runtime
        if runtime:
            image = dk.image_reference(server_id)
            if image:
                runtime["compose"]["services"]["server"]["image"] = image
        bid = db.insert("INSERT INTO backups(server_id,file,size,kind,state,created_at,runtime) VALUES(?,?,?,?,?,?,?)",
                        (server_id, "", None, kind, "running", time.time(), json.dumps(runtime) if runtime else None))
        attempted_pause = False
        path = None
        try:
            if status["state"] == "running":
                progress("pausing world saves…")
                # Persist before sending: a lost acknowledgement may still mean saves were disabled.
                db.set_meta("save_pause:" + server_id, str(time.time()))
                attempted_pause = True
                reply = try_rcon(server_id, row, "save-off")
                if reply is None or not rcon.saving_disabled(reply):
                    raise RuntimeError("The server's console didn't answer, so world saving couldn't be paused and "
                                       "the backup was refused. If it's still starting, wait a minute; if it's stuck, "
                                       "press Stop and try again - a stopped server is backed up as it is.")
                reply = try_rcon(server_id, row, "save-all flush", timeout=120)
                if reply is None or not rcon.world_saved(reply):
                    raise RuntimeError("World flush was not confirmed; backup refused")
            path, size = backups.create(s.data_path, cfg.backups_dir / server_id, server_id, kind, progress, backup_id=bid,
                                        **({'keep_launcher': True} if s.type == 'CUSTOM' else {}))
            db.x("UPDATE backups SET file=?,size=? WHERE id=?", (str(path), size, bid))
            after = known_status(server_id)
            if (after["state"], after.get("started_at"), after.get("finished_at")) != (status["state"], status.get("started_at"), status.get("finished_at")):
                raise RuntimeError("Server power state changed during backup; archive rejected")
        except Exception as e:
            db.x("UPDATE backups SET state='failed',note=? WHERE id=?", (str(e)[:500], bid))
            if path:
                path.unlink(missing_ok=True)
            raise
        finally:
            if attempted_pause and not resume_saves(server_id, row):
                if known_status(server_id)["state"] != "running":
                    # The server stopped or went to sleep during the backup (the router sleeps an empty server after a
                    # while, and a big world takes longer than that). There is nothing left to switch back on: a
                    # server that starts again has saving on. Saying "could not re-enable saves" here hid the real
                    # reason (Foundry, 2026-11-14..18) and left a recovery marker for nothing.
                    db.x("DELETE FROM meta WHERE key=?", ("save_pause:" + server_id,))
                else:
                    db.x("UPDATE backups SET state='failed',note=? WHERE id=?", ("Could not re-enable world saves; recovery will retry", bid))
                    db.log(server_id, "system", "world saving recovery needed")
                    raise RuntimeError("World saves could not be re-enabled; recovery marker retained")
        db.x("UPDATE backups SET file=?,size=?,state='ok' WHERE id=?", (str(path),size,bid))
        removed = prune(server_id, settings_of(row)) if do_prune else 0
        db.log(server_id, "system" if kind == "scheduled" else "mudhut", "backup", {"kind":kind,"size":size,"pruned":removed})
        return f"backup saved ({backups.human(size)})"

    def scheduled_backup(sid: str, progress) -> str:
        try:
            try:
                return run_backup(sid, "scheduled", progress)
            except RuntimeError as first:
                # A server that went to sleep in the middle of a long backup is simply stopped now, and a stopped server
                # is backed up as it is, quickly and consistently: do that now, not an hour later. (One extra try only;
                # if it was woken instead, the files are changing and the next scheduled run is the right time.)
                if "power state changed" not in str(first) or known_status(sid)["state"] == "running":
                    raise
                progress("the server went to sleep during the backup; backing it up again now that it is stopped")
                return run_backup(sid, "scheduled", progress)
        except Exception as e:
            name = settings_of(get_server(sid)).name
            mon.notice("backup:" + sid, f"Backup failed: {name}",
                       f"The scheduled backup of {name} failed: {str(e)[:300]}. Mudhut tries again about an hour later; "
                       "until one works, the newest backup is older than you planned.")
            raise

    def run_auto_update(sid: str, local) -> None:
        """The overnight update: same plan, backup and automatic rollback as the button, but only when the server is empty."""
        with operation(sid, 'update') as reservation:
            row = get_server(sid)
            s = live_settings(row)
            update_svc.preconditions(sid, row, s)           # not empty / pending settings: try again next minute
            updates.auto_mark(db, sid, local)           # past this point it counts as today's run
            plan = update_svc.compute(s, UpdateBody())      # loader + mods only; never a Minecraft version
            updates.save_available(db, sid, plan)
            if not plan['supported'] or not plan['has_changes']:
                return
            start_job(sid, 'update', update_svc.work(sid, row, s, plan, 'scheduler', False), 'scheduler', reservation=reservation)

    def auto_updates_tick(now: float) -> None:
        local = dt.datetime.fromtimestamp(now, mon.tz)
        for r in db.q("SELECT id FROM servers"):
            sid = r["id"]
            if not updates.auto_due(updates.auto_get(db, sid), local) or jobs.active(sid):
                continue
            try:
                run_auto_update(sid, local)
            except Exception:  # noqa: BLE001 - busy, players online, or a lookup failed: next minute tries again
                continue

    def restarts_tick(now: float) -> None:
        """Daily restarts the admin asked for: a warning in game 5 and 1 minutes before, then the restart."""
        local = dt.datetime.fromtimestamp(now, mon.tz)
        for r in db.q("SELECT id FROM servers"):
            try:
                restart_one(r["id"], local)
            except Exception as e:  # noqa: BLE001 - one server must never stop the others being looked at
                log.warning("scheduled restart check for %s failed: %s", r["id"], e)

    def restart_one(sid: str, local) -> None:
        rec = restarts.get(db, sid)
        due = restarts.stage(rec, local)
        if not due:
            return
        step, day = due
        row = get_server(sid)
        state = dk.status(sid).get("state")
        if state in ("exited", "missing", "dead", "created"):
            restarts.mark(db, sid, step, day)                  # asleep or stopped: nothing to warn or restart
            return
        if state != "running":
            return                                             # starting, restarting or paused: look again next minute
        if step in restarts.WARNINGS:
            restarts.mark(db, sid, step, day)
            try_rcon(sid, row, "say " + restarts.WARNINGS[step], timeout=3)
            return
        if jobs.active(sid):
            return                                             # a backup or update is running: try again inside the window
        try:
            with operation(sid, "power"):
                check_world_free(sid, row)
                dk.restart(sid)
        except HTTPException as e:
            if e.status_code == 409:
                return                                         # something else has the server for a moment: try again next minute
            failed = str(e.detail)
        except Exception as e:  # noqa: BLE001
            failed = str(e)
        else:
            restarts.mark(db, sid, step, day)
            db.log(sid, "scheduler", "scheduled restart", {"at": rec["time"]})
            return
        restarts.mark(db, sid, step, day)                      # a real failure is reported once, not retried every minute
        db.log(sid, "scheduler", "scheduled restart failed", {"error": failed[:300]})
        mon.notice("restart:" + sid, "A scheduled restart failed", f"{settings_of(row).name} did not restart at {rec['time']}: {failed[:200]}")

    def guard_tick(now: float) -> None:
        """A server that crashes again and again is stopped, so it does not restart all night."""
        for r in db.q("SELECT id FROM servers"):
            try:
                guard_one(r["id"], now)
            except Exception as e:  # noqa: BLE001 - one server must never stop the others being looked at
                log.warning("crash guard check for %s failed: %s", r["id"], e)

    def startup_cause(sid: str, s: ServerSettings) -> str:
        """The first line of the newest crash report, for the 'why is it held' note (best effort)."""
        try:
            folder = Path(s.data_path) / "crash-reports"
            files = [f for f in folder.glob("*.txt") if f.is_file() and not f.is_symlink()] if folder.is_dir() else []
            if not files:
                return ""
            newest = max(files, key=lambda f: f.stat().st_mtime)
            text = newest.read_text(encoding="utf-8", errors="replace")[:20000]
            for pat in (r"Mod \S+ requires [^\n\r]+", r"^Description: *(.+)$", r"^[\w.$]+(?:Exception|Error)[^\n\r]*"):
                m = re.search(pat, re.sub(r"\x1b\[[0-9;]*m|\u00a7.", "", text), re.M)
                if m:
                    return (m.group(1) if m.groups() else m.group(0)).strip()
        except OSError:
            pass
        return ""

    def guard_one(sid: str, now: float) -> None:
        cfg_g = crashguard.get(db, sid)
        st = dk.status(sid)
        n = crashguard.observe(db, sid, st.get("restart_count"), now)
        if cfg_g["held"] and st.get("state") in ("running", "restarting") and not jobs.active(sid):
            # Something started a server that is known to be broken (a player joining wakes it through the router).
            # One crash is enough proof it is still broken: put it back down without waiting for three more.
            try:
                dk.stop(sid)
            except DockerUnavailable as e:
                log.warning("crash guard could not hold %s: %s", sid, e)
                return
            db.log(sid, "mudhut", "stopped again: it is held until fixed", {})
            return
        if not cfg_g["enabled"] or n < crashguard.LIMIT or st.get("state") not in ("running", "restarting"):
            return
        if jobs.active(sid):
            return                                             # an Apply or a backup is handling the container
        s = settings_of(get_server(sid))
        try:
            dk.stop(sid)
        except DockerUnavailable as e:
            log.warning("crash guard could not stop %s: %s", sid, e)
            return
        crashguard.trip(db, sid, now, n, startup_cause(sid, s))
        db.x("INSERT INTO health_events(server_id, at, kind, severity, title, detail) VALUES(?,?,?,?,?,?)",
             (sid, now, "stopped", "bad", f"Stopped by the crash guard after {n} crashes in {crashguard.WINDOW // 60} minutes",
              json.dumps({"crashes": n, "guard": True})))
        db.log(sid, "mudhut", "stopped after repeated crashes", {"crashes": n, "minutes": crashguard.WINDOW // 60})
        mon.notice("crashguard:" + sid, f"{s.name} was stopped: it kept crashing",
                   f"{s.name} crashed {n} times in {crashguard.WINDOW // 60} minutes, so Mudhut stopped it instead of letting it restart "
                   f"for ever. Open Health to see why (a recent mod or version change is the usual cause), fix it, then press Start.", now, cooldown=3600)

    def scheduler_tick() -> None:
        restarts_tick(time.time())
        guard_tick(time.time())
        recover_saves()
        if hasattr(app.state, 'world_plan_tick'):
            app.state.world_plan_tick()
        now = time.time()
        for r in db.q("SELECT * FROM servers"):
            row = dict(r)
            s = settings_of(row)
            if s.backup_every_hours == 0 or jobs.active(row["id"]) or db.get_meta("world_build:" + row["id"]) or not Path(s.data_path).is_dir():
                continue
            last = db.one("SELECT created_at FROM backups WHERE server_id=? AND state='ok' "
                          "ORDER BY created_at DESC LIMIT 1", (row["id"],))
            if last and now - last["created_at"] < s.backup_every_hours * 3600:
                continue
            # A failing backup (disk full, unreadable file) waits an hour before
            # trying again instead of retrying every tick.
            failed = db.one("SELECT created_at FROM backups WHERE server_id=? AND state='failed' "
                            "ORDER BY created_at DESC LIMIT 1", (row["id"],))
            if (failed and now - failed["created_at"] < FAILED_BACKUP_RETRY
                    and (not last or failed["created_at"] > last["created_at"])):
                continue
            st = dk.status(row["id"])
            if st.get("state") == "missing":
                continue
            started_at = _docker_time(st.get("started_at"))
            if st.get("state") == "running" and started_at and now - started_at < 300:
                continue  # still starting: saves cannot be paused and resumed reliably yet
            if st.get("state") != "running" and last:
                stopped = _docker_time(st.get("finished_at"))
                if stopped and stopped < last["created_at"]:
                    continue  # asleep since the last backup - nothing has changed
            sid = row["id"]
            try:
                jobs.start(sid, "backup", lambda p, sid=sid: scheduled_backup(sid, p), actor="scheduler")
            except Busy:
                pass

        auto_updates_tick(now)
        queued_apply_tick()
        tasks_tick(now)
        update_tick(now)

        # The newest good backup of each server gets read back once, so the page can say
        # it's known to be readable - not just that it was written.
        for r in db.q("SELECT id FROM servers"):
            sid = r["id"]
            newest = db.one("SELECT id, created_at, checked_at FROM backups WHERE server_id=? AND state='ok' "
                            "ORDER BY created_at DESC LIMIT 1", (sid,))
            if newest and newest["checked_at"] is None and now - newest["created_at"] > CHECK_AFTER and not jobs.active(sid):
                try:
                    jobs.start(sid, "check", lambda p, bid=newest["id"]: run_check(bid, p), actor="scheduler")
                except Busy:
                    pass

    def scheduler_loop() -> None:
        while True:
            time.sleep(60)
            try:
                scheduler_tick()
            except Exception:  # noqa: BLE001 - the scheduler must never die
                pass

    app.state.scheduler_tick = scheduler_tick
    app.state.restarts_tick = restarts_tick
    app.state.guard_tick = guard_tick
    if cfg.scheduler:
        threading.Thread(target=scheduler_loop, name="backup-scheduler", daemon=True).start()

    def public_job(j: Optional[dict]) -> Optional[dict]:
        return {k: v for k, v in j.items() if k != "trace"} if j else None

    def has_world(data_path: str) -> bool:
        p = Path(data_path)
        return p.is_dir() and any(p.iterdir())

    def start_job(server_id: str, kind: str, fn, who: str, reservation=None) -> dict:
        try:
            return jobs.start(server_id, kind, fn, actor=who, reservation=reservation)
        except Busy as e:
            raise HTTPException(409, str(e)) from e

    def remember_admin_url(request: Request) -> None:
        """Where the admin opens Mudhut, for the buttons in access emails. Only ever set
        from a signed-in admin's own request, and an https address is never replaced by a
        plain-http LAN one (the phone-friendly address is the one worth keeping)."""
        proto = (request.headers.get("x-forwarded-proto") or request.url.scheme).split(",")[0].strip()
        host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
        if proto not in ("http", "https") or not re.fullmatch(r"[A-Za-z0-9.-]+(:\d{1,5})?", host):
            return
        url, old = f"{proto}://{host}", db.get_meta("admin_url")
        if url != old and not (old.startswith("https://") and proto == "http"):
            db.set_meta("admin_url", url)

    # ---- session ----------------------------------------------------------------
    @app.get("/api/state")
    def state(request: Request):
        name = session_user(request)
        logged_in = name is not None
        if logged_in:
            remember_admin_url(request)
        return {"version": __version__, "setup_needed": not has_users(),
                "user": name,
                "role": staff_of(name)["role"] if logged_in else None,
                "update": update_banner() if logged_in and staff_of(name)["role"] == "admin" else None,
                "outbound_upgrade_notice": outbound_upgrade.notice(db) if logged_in and staff_of(name)['role'] == 'admin' else None,
                "perms": staff_of(name)["perms"] if logged_in else [],
                "max_memory_gb": staff_of(name)["max_memory_gb"] if logged_in else 0,
                "two_factor": bool((db.one("SELECT totp_enabled FROM users WHERE username=?", (name,)) or {"totp_enabled": 0})["totp_enabled"]) if logged_in else False,
                "blocked_settings": staff.locked_fields(staff_of(name)["perms"]) if logged_in and staff_of(name)["role"] != "admin" else [],
                "domain": db.get_meta("domain") if logged_in else None,
                "public_url": db.get_meta("public_url") if logged_in else None,
                "timezone": db.get_meta("timezone") if logged_in else None,   # '' = not chosen yet
                "timezone_now": mon.tz_name if logged_in else None,
                "has_cf_key": bool(db.get_meta("cf_api_key")) if logged_in else None,
                "servers_root": cfg.servers_root if logged_in else None,
                "mail_ready": mail_ready() if logged_in else None,
                "save_recovery_pending": [r["key"].removeprefix("save_pause:") for r in db.q("SELECT key FROM meta WHERE key LIKE 'save_pause:%'")] if logged_in else [],
                "docker": dk.enabled}

    @app.post("/api/setup")
    def setup(body: SetupBody, request: Request):
        if has_users():
            raise HTTPException(409, "Mudhut is already set up")
        if throttle.blocked("setup"):
            raise HTTPException(429, "Too many attempts - wait 10 minutes")
        if not app.state.setup_code or not secrets.compare_digest(body.code.strip(), app.state.setup_code):
            throttle.fail("setup")
            raise HTTPException(403, "Wrong setup code - it's in the Mudhut container's log "
                                     "(docker compose logs mudhut from the installation folder) or the setup-code file in its data folder")
        if not body.eula:
            raise HTTPException(400, "You must accept the Minecraft EULA to run servers")
        # Same rule as adding an admin later. "   " used to pass the length check and save an empty name,
        # which then could never sign in.
        if not re.fullmatch(r"[A-Za-z0-9._-]{2,32}", body.username.strip()):
            raise HTTPException(400, "Usernames are 2-32 letters, numbers, dots, dashes and underscores")
        # Check every field before creating the admin, so a typo can't leave a half-finished setup.
        domain = _clean_domain(body.domain)
        timezone = _clean_timezone(body.timezone)
        public_url = _clean_public_url(body.public_url)
        # Hash before taking SQLite's write lock; the transaction rechecks the admin count.
        if not db.claim_setup(body.username.strip(), auth.hash_password(body.password), {
            "domain": domain, "timezone": timezone, "public_url": public_url,
            "eula_accepted_at": str(time.time()), "eula_accepted_by": body.username.strip(),
        }):
            raise HTTPException(409, "Mudhut is already set up")
        code_file.unlink(missing_ok=True)
        app.state.setup_code = None
        sign_in_admin(request, body.username.strip())
        db.set_meta('outbound_policy_reviewed', '1')  # new installs see policy errors at configuration time
        return {"ok": True}

    @app.post('/api/outbound-policy/notice/dismiss')
    def dismiss_outbound_notice(who: str = Depends(user)):
        if staff_of(who)['role'] != 'admin':
            raise HTTPException(403, 'Only an administrator can review host integrations')
        db.set_meta('outbound_policy_notice', '')
        return {'ok': True}

    def check_second_factor(row, code: str) -> bool:
        """An authenticator code (each used once) or a one-time recovery code.
        Each is claimed with a conditional UPDATE, so two sign-ins racing with the same code can't both win."""
        step = totp.verify(row["totp_secret"], code, row["totp_last"])
        if step is not None:
            return db.x("UPDATE users SET totp_last=? WHERE username=? AND totp_last<?",
                        (step, row["username"], step)) == 1
        spent = totp.hash_recovery(code)
        for _ in range(5):          # another code spent at the same moment changes the list: re-read and try again
            left = json.loads(row["recovery_codes"] or "[]")
            if spent not in left:
                return False
            left.remove(spent)
            if db.x("UPDATE users SET recovery_codes=? WHERE username=? AND recovery_codes IS ?",
                    (json.dumps(left), row["username"], row["recovery_codes"])) == 1:
                db.log("", row["username"], "recovery code used", {"left": len(left)})
                return True
            row = db.one("SELECT username, recovery_codes FROM users WHERE username=?", (row["username"],))
            if row is None:
                return False
        return False

    @app.post("/api/login")
    def login(body: LoginBody, request: Request):
        key = body.username.strip().lower()
        if not key:
            raise HTTPException(401, "Wrong username or password")
        if throttle.blocked(key):
            raise HTTPException(429, "Too many attempts - wait 10 minutes")
        row = db.one("SELECT username, pw_hash,session_ver,totp_secret,totp_enabled,totp_last,recovery_codes "
                     "FROM users WHERE lower(username)=?", (key,))
        if row is None or not auth.check_password(body.password, row["pw_hash"]):
            throttle.fail(key)
            raise HTTPException(401, "Wrong username or password")
        if row["totp_enabled"]:
            # Only reached with the right password, so this doesn't tell strangers who has 2FA.
            if not body.code.strip():
                return {"ok": False, "need_code": True}
            if not check_second_factor(row, body.code):
                throttle.fail(key)
                raise HTTPException(401, "That code didn't work - try the next one from your app, or a recovery code")
        throttle.clear(key)
        sign_in_admin(request, row["username"])
        db.x("UPDATE users SET last_login=? WHERE username=?", (time.time(), row["username"]))
        return {"ok": True}

    # ---- admins -----------------------------------------------------------------------
    # Every admin can do everything (Docker access is all-or-nothing anyway). New admins
    # and password resets get a one-time link, so nobody has to hand a password over.
    def admin_rows() -> list[dict]:
        return [dict(r) for r in db.q("SELECT * FROM users ORDER BY created_at, id")]

    def public_admin(r: dict, who: str) -> dict:
        return {"username": r["username"], "created_at": r["created_at"], "last_login": r["last_login"],
                "added_by": r["added_by"], "has_password": bool(r["pw_hash"]), "you": r["username"] == who,
                "link_open": bool(r["invite_hash"] and (r["invite_expires"] or 0) > time.time()),
                "two_factor": bool(r["totp_enabled"]), "role": r["role"], "all_servers": bool(r["all_servers"]),
                "perms": json.loads(r["perms"] or "[]") if r["role"] == "moderator" else [],
                "max_memory_gb": (r["max_memory_gb"] or 0) if r["role"] == "moderator" else 0,
                "servers": [x["server_id"] for x in db.q("SELECT server_id FROM staff_servers WHERE username=? ORDER BY server_id", (r["username"],))]}

    def set_staff(username: str, role: str, all_servers: bool, servers: list[str],
                  perms: Optional[list[str]] = None, max_memory_gb: Optional[float] = None) -> None:
        try:
            perms = staff.clean_perms(perms) if perms is not None else None
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        known = {x["id"] for x in db.q("SELECT id FROM servers")}
        bad = [s for s in servers if s not in known]
        if bad:
            raise HTTPException(400, f"No such server: {', '.join(bad)}")
        if role == "moderator" and not all_servers and not servers:
            raise HTTPException(400, "Pick at least one server for a moderator, or allow all servers")
        db.x("UPDATE users SET role=?, all_servers=? WHERE username=?",
             (role, 1 if (role == "moderator" and all_servers) else 0, username))
        if role != "moderator":
            db.x("UPDATE users SET perms='[]', max_memory_gb=0 WHERE username=?", (username,))
        else:
            if perms is not None:
                db.x("UPDATE users SET perms=? WHERE username=?", (json.dumps(perms), username))
            elif not json.loads(db.one("SELECT perms FROM users WHERE username=?", (username,))["perms"] or "[]"):
                db.x("UPDATE users SET perms=? WHERE username=?", (json.dumps(staff.DEFAULT_PERMS), username))   # new moderator: basic preset
            if max_memory_gb is not None:
                db.x("UPDATE users SET max_memory_gb=? WHERE username=?", (max_memory_gb, username))
        db.x("DELETE FROM staff_servers WHERE username=?", (username,))
        if role == "moderator" and not all_servers:
            for s in sorted(set(servers)):
                db.x("INSERT INTO staff_servers(username, server_id) VALUES(?,?)", (username, s))

    def admin_named(username: str) -> dict:
        r = db.one("SELECT * FROM users WHERE lower(username)=?", (username.strip().lower(),))
        if r is None:
            raise HTTPException(404, "No admin with that name")
        return dict(r)

    def admin_link(username: str) -> dict:
        token = secrets.token_urlsafe(24)
        db.x("UPDATE users SET invite_hash=?, invite_expires=? WHERE username=?",
             (_hash(token), time.time() + INVITE_DAYS * 86400, username))
        return {"link_path": f"/admin-join/{token}", "days": INVITE_DAYS}

    @app.get("/api/staff/permissions")
    def staff_permissions(who: str = Depends(user)):
        return {"perms": [{"key": k, "label": v[0], "help": v[1]} for k, v in staff.PERMS.items()], "presets": staff.PRESETS}

    @app.get("/api/admins")
    def list_admins(who: str = Depends(user)):
        return [public_admin(r, who) for r in admin_rows()]

    @app.post("/api/admins")
    def add_admin(body: AdminAddBody, who: str = Depends(user)):
        name = body.username.strip()
        if not re.fullmatch(r"[A-Za-z0-9._-]{2,64}", name):
            raise HTTPException(400, "Usernames are letters, numbers, dots, dashes and underscores")
        if db.one("SELECT 1 FROM users WHERE lower(username)=?", (name.lower(),)):
            raise HTTPException(409, f"There's already an admin called {name}")
        if body.role == "moderator" and not body.all_servers and not body.servers:
            raise HTTPException(400, "Pick at least one server for a moderator, or allow all servers")
        db.x("INSERT INTO users(username, pw_hash, created_at, added_by) VALUES(?,?,?,?)", (name, "", time.time(), who))
        try:
            set_staff(name, body.role, body.all_servers, body.servers, body.perms, body.max_memory_gb)
        except HTTPException:
            db.x("DELETE FROM users WHERE username=?", (name,))      # don't leave a half-made account
            raise
        db.log("", who, "admin added", {"name": name, "role": body.role})
        return {"admin": public_admin(admin_named(name), who), **admin_link(name)}

    @app.put("/api/admins/{username}/access")
    def admin_access(username: str, body: AdminAccessBody, who: str = Depends(user)):
        """Change someone's role and which servers a moderator may use. Takes effect on their next request."""
        r = admin_named(username)
        if r["username"] == who:
            raise HTTPException(400, "You can't change your own role - ask another admin")
        if body.role != "admin" and r["role"] == "admin":
            others = [a for a in admin_rows() if a["username"] != r["username"] and a["pw_hash"] and a["role"] == "admin"]
            if not others:
                raise HTTPException(400, "Mudhut needs at least one admin who can sign in")
        set_staff(r["username"], body.role, body.all_servers, body.servers, body.perms, body.max_memory_gb)
        db.log("", who, "staff access changed", {"name": r["username"], "role": body.role, "all_servers": body.all_servers,
                                                  "servers": body.servers, "perms": body.perms, "max_memory_gb": body.max_memory_gb})
        return {"admin": public_admin(admin_named(r["username"]), who)}

    @app.post("/api/admins/{username}/link")
    def admin_reset_link(username: str, who: str = Depends(user)):
        """A fresh link to choose a password. The old password keeps working until it's used."""
        r = admin_named(username)
        db.log("", who, "admin password link made", {"name": r["username"]})
        return admin_link(r["username"])

    @app.post("/api/admins/{username}/sign-out")
    def admin_sign_out(username: str, request: Request, who: str = Depends(user)):
        r = admin_named(username)
        db.x("UPDATE users SET session_ver=session_ver+1 WHERE username=?", (r["username"],))
        db.log("", who, "admin signed out everywhere", {"name": r["username"]})
        if r["username"] == who:
            sign_in_admin(request, who)       # this browser stays signed in
        return {"ok": True}

    @app.delete("/api/admins/{username}")
    def remove_admin(username: str, who: str = Depends(user)):
        r = admin_named(username)
        if r["username"] == who:
            raise HTTPException(400, "You can't remove yourself - ask another admin")
        others = [a for a in admin_rows() if a["username"] != r["username"] and a["pw_hash"] and a["role"] == "admin"]
        if not others:
            raise HTTPException(400, "Mudhut needs at least one admin who can sign in")
        db.x("DELETE FROM users WHERE username=?", (r["username"],))
        db.x("DELETE FROM staff_servers WHERE username=?", (r["username"],))
        pushsvc.forget_user(r["username"])
        db.log("", who, "admin removed", {"name": r["username"]})
        return {"ok": True}

    @app.get("/admin-join/{token}", include_in_schema=False)
    def admin_join(token: str):
        # The token moves into the fragment, so it isn't in proxy logs or Referer headers.
        return RedirectResponse(f"/#admin-invite={token}", status_code=303)

    @app.post("/api/admin-invite")
    def admin_invite(body: AdminInviteBody, request: Request):
        """Check a link (no password) or use it (password): sets the password and signs in."""
        key = f"admin-invite:{request.client.host if request.client else ''}"
        if throttle.blocked(key):
            raise HTTPException(429, "Too many attempts - wait 10 minutes")
        r = db.one("SELECT * FROM users WHERE invite_hash=? AND invite_expires > ?", (_hash(body.token), time.time()))
        if r is None:
            throttle.fail(key)
            raise HTTPException(404, "This link has expired or was already used - ask an admin for a new one")
        if body.password is None:
            return {"username": r["username"], "reset": bool(r["pw_hash"])}
        # The link is used up in the same UPDATE that sets the password: two clicks racing through the (slow)
        # hashing can't both succeed, and the second can't replace the first one's password.
        if db.x("UPDATE users SET pw_hash=?, invite_hash=NULL, invite_expires=NULL, session_ver=session_ver+1, "
                "last_login=? WHERE id=? AND created_at=? AND invite_hash=? AND invite_expires > ?",
                (auth.hash_password(body.password), time.time(), r["id"], r["created_at"], _hash(body.token),
                 time.time())) != 1:
            raise HTTPException(404, "This link has expired or was already used - ask an admin for a new one")
        db.log("", r["username"], "admin password set", {})
        if r["totp_enabled"]:
            # A link must not skip the second factor: set the password, then sign in the normal way.
            return {"ok": True, "sign_in": True}
        sign_in_admin(request, r["username"])
        return {"ok": True}

    @app.post("/api/logout")
    def logout(request: Request):
        request.session.clear()
        return {"ok": True}

    # ---- two-factor sign-in (authenticator app) -----------------------------------------
    # ---- sign-in through a reverse proxy (Authelia, Authentik...) -----------------------
    @app.get("/api/proxy-auth")
    def proxy_auth_get(request: Request, who: str = Depends(user)):
        header = db.get_meta("proxy_auth_header", "") or "Remote-User"
        return {"enabled": db.get_meta("proxy_auth", "") == "1", "trusted": db.get_meta("proxy_auth_trusted", ""),
                "header": header,
                # What Mudhut sees for THIS request - open the page through your proxy to find the address to trust.
                "your_address": request.client.host if request.client else "",
                "header_seen": request.headers.get(header, "")}

    @app.put("/api/proxy-auth")
    def proxy_auth_put(body: ProxyAuthBody, who: str = Depends(user)):
        header = body.header.strip() or "Remote-User"
        if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", header) or header.lower() in ("cookie", "authorization", "host", "x-mudhut"):
            raise HTTPException(400, "That isn't a usable header name - Remote-User is the usual one")
        nets = []
        for part in [p.strip() for p in body.trusted.split(",") if p.strip()]:
            try:
                net = ipaddress.ip_network(part, strict=False)
            except ValueError:
                raise HTTPException(400, f"'{part}' isn't an IP address or network like 192.168.1.10 or 172.18.0.0/16") from None
            if net.prefixlen < (16 if net.version == 4 else 48):
                raise HTTPException(400, f"{part} covers too many machines. Trust just your proxy's address, "
                                         "because anyone at a trusted address can sign in as any admin.")
            nets.append(str(net))
        if body.enabled and not nets:
            raise HTTPException(400, "Add the proxy's address first - without it nobody could be trusted")
        db.set_meta("proxy_auth", "1" if body.enabled else "")
        db.set_meta("proxy_auth_trusted", ", ".join(nets))
        db.set_meta("proxy_auth_header", header)
        db.log("", who, "proxy sign-in " + ("on" if body.enabled else "off"), {"trusted": nets, "header": header})
        return {"ok": True}

    @app.post("/api/account/2fa/start")
    def totp_start(who: str = Depends(user)):
        """A fresh secret to put in the app. Nothing changes at sign-in until /enable proves it works."""
        if db.one("SELECT totp_enabled FROM users WHERE username=?", (who,))["totp_enabled"]:
            raise HTTPException(409, "Two-factor sign-in is already on - turn it off first to set it up again")
        secret = totp.new_secret()
        db.x("UPDATE users SET totp_secret=? WHERE username=?", (secret, who))
        uri = totp.uri(secret, who)
        # Drawn here, so the secret never goes to a third-party QR service. Only paths and numbers: safe to inline.
        qr = segno.make(uri, error="m").svg_inline(scale=5, border=2, dark="#111", light="#fff", omitsize=False)
        return {"secret": secret, "uri": uri, "qr_svg": qr}

    @app.post("/api/account/2fa/enable")
    def totp_enable(body: TotpEnableBody, request: Request, who: str = Depends(user)):
        if throttle.blocked(f"2fa:{who}"):
            raise HTTPException(429, "Too many attempts - wait 10 minutes")
        row = db.one("SELECT totp_secret, totp_enabled FROM users WHERE username=?", (who,))
        if row["totp_enabled"] or not row["totp_secret"]:
            raise HTTPException(409, "Start the setup first")
        step = totp.verify(row["totp_secret"], body.code)
        if step is None:
            throttle.fail(f"2fa:{who}")
            raise HTTPException(400, "That code is wrong - check the app's clock and try the next one")
        codes = totp.new_recovery_codes()
        db.x("UPDATE users SET totp_enabled=1, totp_last=?, recovery_codes=?, session_ver=session_ver+1 WHERE username=?",
             (step, json.dumps([totp.hash_recovery(c) for c in codes]), who))
        db.log("", who, "two-factor turned on", {})
        sign_in_admin(request, who)          # other devices must sign in again, with a code
        return {"recovery_codes": codes}     # shown once - only the hashes are kept

    @app.post("/api/account/2fa/disable")
    def totp_disable(body: TotpDisableBody, request: Request, who: str = Depends(user)):
        if throttle.blocked(f"2fa:{who}"):
            raise HTTPException(429, "Too many attempts - wait 10 minutes")
        row = db.one("SELECT username, pw_hash, totp_secret, totp_enabled, totp_last, recovery_codes FROM users WHERE username=?", (who,))
        if not row["totp_enabled"]:
            return {"ok": True}
        if not auth.check_password(body.password, row["pw_hash"]) or not check_second_factor(row, body.code):
            throttle.fail(f"2fa:{who}")
            raise HTTPException(400, "Your password or code is wrong")
        db.x("UPDATE users SET totp_enabled=0, totp_secret='', totp_last=0, recovery_codes='[]', "
             "session_ver=session_ver+1 WHERE username=?", (who,))
        db.log("", who, "two-factor turned off", {})
        sign_in_admin(request, who)
        return {"ok": True}

    @app.post("/api/admins/{username}/2fa-reset")
    def admin_totp_reset(username: str, request: Request, who: str = Depends(user)):
        """For an admin who lost their phone and recovery codes: another admin switches it off."""
        r = admin_named(username)
        if r["username"] == who:
            raise HTTPException(400, "Use 'Turn off' in your own account settings")
        db.x("UPDATE users SET totp_enabled=0, totp_secret='', totp_last=0, recovery_codes='[]', "
             "session_ver=session_ver+1 WHERE username=?", (r["username"],))
        db.log("", who, "admin two-factor reset", {"name": r["username"]})
        return {"ok": True}

    @app.post("/api/account/password")
    def admin_password(body: AdminPasswordBody, request: Request, who: str = Depends(user)):
        row = db.one("SELECT pw_hash FROM users WHERE username=?", (who,))
        if not auth.check_password(body.current, row["pw_hash"]):
            raise HTTPException(400, "Your current password is wrong")
        db.x("UPDATE users SET pw_hash=?, session_ver=session_ver+1 WHERE username=?",
             (auth.hash_password(body.new), who))
        sign_in_admin(request, who)   # stay signed in here, everywhere else is signed out
        return {"ok": True}

    @app.put("/api/meta")
    def set_meta(body: MetaBody, who: str = Depends(user)):
        # Validate everything first: a bad field must not leave the others half-saved.
        changes = {"domain": _clean_domain(body.domain)}
        if body.cf_api_key is not None:
            changes["cf_api_key"] = body.cf_api_key.strip()
        if body.public_url is not None:
            changes["public_url"] = _clean_public_url(body.public_url)
        if body.timezone is not None:
            changes["timezone"] = _clean_timezone(body.timezone)
        moved = db.get_meta("domain") != changes["domain"]
        for k, v in changes.items():
            db.set_meta(k, v)
        return {"ok": True, "note": "Saved - press Apply on each server to move it to the new addresses"
                if moved else "Saved"}

    # ---- servers ------------------------------------------------------------------
    @app.get("/api/servers")
    def list_servers(who: str = Depends(user)):
        out = []
        allowed = staff_servers(who)
        for r in db.q("SELECT * FROM servers ORDER BY created_at"):
            row = dict(r)
            if allowed is not None and row["id"] not in allowed:
                continue
            s = settings_of(row)
            out.append({"id": row["id"], "name": s.name, "address": address(s), "type": s.type,
                        "version": s.version, "memory_gb": s.memory_gb, "auto_sleep": s.sleeps,
                        "pack_source": s.pack_source, "pack_label": s.pack_label,
                        "whitelist_enabled": s.whitelist_enabled,
                        "status": status_of(row["id"], row), "pending": pending(row),
                        "health": mon.server_health(row["id"], s)["status"],
                        "update_available": bool((updates.available(db, row["id"]) or {}).get("has"))})
        return out

    @app.get("/api/home")
    def home(who: str = Depends(user)):
        """The admin's home page: every server at a glance, what needs a look, and what happened lately.
        Players/RAM/CPU come from the monitor's last sample (at most a minute old), so this never waits on RCON."""
        now = time.time()
        servers, attention, names = [], [], {}
        for r in db.q("SELECT * FROM servers ORDER BY created_at"):
            row = dict(r)
            s = settings_of(row)
            names[row["id"]] = s.name
            last = db.one("SELECT at, running, cpu, mem_mb, limit_mb, players FROM metrics WHERE server_id=? "
                          "ORDER BY at DESC LIMIT 1", (row["id"],))
            fresh = dict(last) if last and now - last["at"] < 300 else {}
            bk = db.one("SELECT created_at, state FROM backups WHERE server_id=? AND state IN ('ok','failed') "
                        "ORDER BY created_at DESC LIMIT 1", (row["id"],))
            assessment = mon.server_health(row["id"], s)
            health = assessment["status"]
            changes = pending(row)
            st = status_of(row["id"], row)
            servers.append({"id": row["id"], "name": s.name, "address": address(s), "type": s.type,
                            "version": s.version, "pack_source": s.pack_source, "pack_label": s.pack_label,
                            "status": st, "health": health, "pending": len(changes),
                            "players": fresh.get("players") if st.get("state") == "running" else 0,
                            "mem_mb": fresh.get("mem_mb"), "limit_mb": fresh.get("limit_mb"), "cpu": fresh.get("cpu"),
                            "last_backup": dict(bk) if bk else None})
            if health in ("bad", "warn"):
                attention.append({"server_id": row["id"], "kind": "health", "level": health,
                                  "text": f"{s.name} {'needs attention' if health == 'bad' else 'is worth a look'} - "
                                  + (assessment["recommendations"][0]["title"] if assessment["recommendations"] else "see Health")})
            if changes:
                attention.append({"server_id": row["id"], "kind": "pending", "level": "info",
                                  "text": f"{s.name} has {len(changes)} saved change{'s' if len(changes) != 1 else ''} waiting for Apply"
                                  if row["applied"] else f"{s.name} hasn't been applied yet - press Apply to start it"})
            if bk and bk["state"] == "failed":
                attention.append({"server_id": row["id"], "kind": "backup", "level": "bad",
                                  "text": f"{s.name}'s last backup failed"})
        for j in db.q("SELECT server_id, kind FROM jobs WHERE state='interrupted' AND dismissed=0 ORDER BY started DESC"):
            if j["server_id"] in names:
                attention.append({"server_id": j["server_id"], "kind": "job", "level": "bad",
                                  "text": f"{names[j['server_id']]}: a {j['kind']} was cut off - open it to see what to do"})
        asked = db.one("SELECT count(*) AS n FROM suggestions WHERE state='waiting'")["n"]
        if asked:
            attention.insert(0, {"server_id": None, "kind": "suggestions", "level": "info",
                                 "text": f"{asked} mod or server request{'s' if asked != 1 else ''} from players"})
        claims = db.one("SELECT count(*) AS n FROM players WHERE revoked=0 AND proven_at IS NULL AND mc_name!=''")["n"]
        if claims:
            attention.append({"server_id": None, "kind": "claims", "level": "info",
                              "text": f"{claims} Minecraft name claims waiting for proof or review"})
        for j in db.q("SELECT server_id,kind FROM jobs WHERE state='running'"):
            if j['server_id'] in names:
                attention.append({"server_id":j['server_id'],"kind":"job","level":"info",
                                  "text":f"{names[j['server_id']]}: {j['kind']} running"})
        for r in db.q("SELECT * FROM servers"):
            setting = settings_of(dict(r))
            if not setting.backup_every_hours: continue
            last_ok = db.one("SELECT max(created_at) AS at FROM backups WHERE server_id=? AND state='ok'", (r['id'],))['at']
            if now-(last_ok or r['created_at']) > setting.backup_every_hours*3600*1.5:
                # Same rule as the scheduler: asleep since the last good backup means nothing has changed to back up.
                st = dk.status(r['id'])
                stopped = _docker_time(st.get('finished_at'))
                if last_ok and st.get('state') != 'running' and stopped and stopped < last_ok:
                    continue
                attention.append({"server_id":r['id'],"kind":"backup","level":"warn",
                                  "text":f"{setting.name}: no successful backup within the scheduled interval; sleeping servers may skip backups"})
        host_latest = mon.host_series('1h', now)['latest']
        for folder in ('servers','backups'):
            if host_latest and host_latest[folder+'_total'] and host_latest[folder+'_free'] is not None and host_latest[folder+'_free']/host_latest[folder+'_total']<.1:
                attention.append({"server_id":None,"kind":"disk","level":"warn","text":f"{folder.title()} disk has less than 10% available"})
        removed = {r["id"]: ServerSettings.model_validate_json(r["settings"]).name
                   for r in db.q("SELECT id, settings FROM removed_servers")}
        recent = home_activity_page(until=now)
        size = db.one("SELECT sum(size) AS n FROM backups WHERE state='ok'")["n"] or 0
        return {"servers": servers, "attention": attention, "activity": recent['items'],
                "activity_page": {k: v for k, v in recent.items() if k != 'items'},
                "removed": len(removed), "backup_bytes": size,
                "players_online": sum(x["players"] or 0 for x in servers),
                "awake": sum(1 for x in servers if x["status"].get("state") == "running"),
                "ram_mb": sum(x["mem_mb"] or 0 for x in servers if x["status"].get("state") == "running")}

    def home_activity_page(**args):
        result = activity_paging.page(db, **args)
        names = {r['id']: ServerSettings.model_validate_json(r['settings']).name
                 for table in ('removed_servers', 'servers') for r in db.q(f'SELECT id,settings FROM {table}')}
        result['items'] = [{k: v for k, v in r.items() if k != 'detail'} | {'server': names.get(r['server_id'], r['server_id'])}
                           for r in result['items']]
        return result

    @app.get('/api/home/activity')
    def home_activity(args: dict = Depends(activity_args), who: str = Depends(user)):
        return home_activity_page(**args)

    @app.get("/api/dashboard/metrics")
    def dashboard_metrics(range: str = "1h", who: str = Depends(user)):
        if range not in ("1h", "24h", "7d", "14d"):
            raise HTTPException(400, "Choose 1h, 24h, 7d or 14d")
        now = time.time()
        host = mon.host_series(range, now)
        # What Mudhut's own backups use, as opposed to the free space on the shared pool.
        host["backups_used"] = db.one("SELECT COALESCE(SUM(size),0) AS n FROM backups WHERE state='ok'")["n"]
        return {"host": host,
                "servers": [{"id": r["id"], "name": settings_of(dict(r)).name,
                             "metrics": mon.series(r["id"], range, now)}
                            for r in db.q("SELECT * FROM servers ORDER BY created_at")]}

    @app.get("/api/import/folders")
    def import_folders(who: str = Depends(user)):
        """Folders under the servers root, marked with who's using each one."""
        managed = {}
        for r in db.q("SELECT id, settings FROM servers"):
            s = settings_of(dict(r))
            managed[Path(s.data_path).resolve()] = s.name
        running = {}
        if dk.enabled:
            try:
                for c in dk.all_minecraft():
                    if c["role"] == "server" and c["data_path"]:
                        running.setdefault(Path(c["data_path"]).resolve(), (c["name"], c["state"]))
            except DockerUnavailable:
                pass
        removed = {}
        for r in db.q("SELECT id, settings FROM removed_servers"):
            removed[Path(settings_of(dict(r)).data_path).resolve()] = r["id"]
        out = []
        for f in importer.folders(cfg.servers_root):
            key = Path(f["path"]).resolve()
            ct = running.get(key)
            out.append({**f, "in_mudhut": managed.get(key), "removed": removed.get(key),
                        "container": ct[0] if ct else None, "container_running": bool(ct and ct[1] == "running")})
        return {"root": cfg.servers_root, "folders": out}

    @app.post("/api/import/compose")
    def import_compose(body: ComposeImportBody, who: str = Depends(user)):
        """Read a pasted docker-compose file and propose settings. Creates nothing."""
        try:
            return composeimport.parse(body.text, cfg.servers_root, body.service)
        except composeimport.ComposeImportError as e:
            raise HTTPException(400, str(e)) from e

    @app.post("/api/import/inspect")
    def inspect(body: InspectBody, who: str = Depends(user)):
        path = body.data_path.strip()
        if not inside_root(path, cfg.servers_root):
            raise HTTPException(400, f"Server folders must be inside {cfg.servers_root}")
        try:
            return importer.inspect(path)
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from e

    def import_zip_target(body: ZipImportBody) -> tuple[Path, Path]:
        path = body.data_path.strip()
        if not inside_root(path, cfg.servers_root):
            raise HTTPException(400, f"Server folders must be inside {cfg.servers_root}")
        folder = Path(path)
        if not folder.is_dir():
            raise HTTPException(404, f"{path} doesn't exist (or isn't mounted into Mudhut)")
        for r in db.q("SELECT id, settings FROM servers"):
            if Path(settings_of(dict(r)).data_path).resolve() == folder.resolve():
                raise HTTPException(409, f"That folder is already the Mudhut server '{settings_of(dict(r)).name}'. "
                                         "Use its Content tab > Server pack to unpack a zip into it.")
        if body.name not in {z["name"] for z in importer.zips_in(folder, 200)}:
            raise HTTPException(404, "There is no such .zip directly in that folder")
        return folder, folder / body.name

    @app.post("/api/import/zip/preview")
    def import_zip_preview(body: ZipImportBody, who: str = Depends(user)):
        """Look inside a .zip that sits in a server folder and say what it is. Reads the zip's index only; unpacks nothing."""
        folder, archive = import_zip_target(body)
        try:
            with zipfile.ZipFile(archive) as zf:
                entries = serverpack.entries_of(zf)
        except zipfile.BadZipFile as e:
            raise HTTPException(400, "That is not a zip file") from e
        except serverpack.ServerPackError as e:
            raise HTTPException(400, str(e)) from e
        top = {parts[0] for _, parts in entries}
        files_at_top = {parts[0] for info, parts in entries if len(parts) == 1 and not info.is_dir()}
        found = importer.describe_zip(top, lambda n: n in files_at_top)
        level = serverpack.level_name(folder)
        return {"name": body.name, "files": sum(1 for i, _ in entries if not i.is_dir()),
                "unpacked_bytes": sum(i.file_size for i, _ in entries), "kind": found["kind"], "label": found["label"],
                "settings": found["settings"],
                "keeps": sorted(n for n in top if (folder / n).exists() and serverpack.is_preserved(n, level)),
                "sets_aside": sorted(n for n in top if (folder / n).exists() and not serverpack.is_preserved(n, level)
                                     and (folder / n).is_dir())}

    @app.post("/api/import/zip/unpack")
    def import_zip_unpack(body: ZipImportBody, who: str = Depends(user)):
        """Unpack that zip into its folder (safe names, size caps, never over eula/ops/whitelist/world, owner kept, scripts
        executable). Creates no server and applies nothing: the admin then looks inside the folder and confirms the settings."""
        folder, archive = import_zip_target(body)
        try:
            serverpack.check_label(body.label)
        except serverpack.ServerPackError as e:
            raise HTTPException(400, str(e)) from e
        other = world_in_use("", str(folder))
        if other:
            raise HTTPException(409, f"Container '{other}' is running on this folder. Stop it before unpacking into it.")
        st = folder.stat()

        def still_stopped() -> None:
            if world_in_use("", str(folder)):
                raise serverpack.ServerPackError("A container started on this folder while the zip was being prepared, so nothing was changed.")

        def work(progress) -> str:
            try:
                r = serverpack.install_file(folder, archive, label=body.label, work=cfg.data_dir / "serverpack" / ("import-" + folder.name),
                                            progress=progress, owner=(st.st_uid, st.st_gid), chown=backups.chown_tree,
                                            before_merge=still_stopped)
            except serverpack.ServerPackError as e:
                raise RuntimeError(str(e)) from e
            log.info("%s unpacked %s into %s (%d files; kept %s)", who, body.name, folder, r["files"], ", ".join(r["kept"]) or "nothing")
            return f"Unpacked {r['files']:,} files. Kept: {', '.join(r['kept']) or 'nothing of yours was in the way'}. Now look inside the folder."
        return start_job("import:" + folder.name, "unpack zip", work, who)

    @app.post("/api/servers")
    def create(body: CreateBody, who: str = Depends(user)):
        s = body.settings
        check_path(s)
        unique_address(s)
        # The id is fixed for life (it names the container and folders); after a rename
        # it no longer matches the address, so a new server may need another one.
        server_id = s.subdomain
        n = 2
        while db.one("SELECT 1 FROM servers WHERE id=?", (server_id,)):
            server_id = f"{s.subdomain[:29]}-{n}"
            n += 1
        db.x("INSERT INTO servers(id, settings, applied, rcon_password, created_at) VALUES(?,?,NULL,?,?)",
             (server_id, s.model_dump_json(), secrets.token_urlsafe(24), time.time()))
        now = time.time()
        for kind, entries in (("whitelist", body.whitelist), ("op", body.ops)):
            for e in entries:
                if e.get("uuid") and e.get("name"):
                    db.x("INSERT OR IGNORE INTO people(server_id, kind, uuid, name, added_at) VALUES(?,?,?,?,?)",
                         (server_id, kind, str(e["uuid"]), str(e["name"]), now))
        gone = db.one("SELECT settings FROM removed_servers WHERE id=?", (server_id,))
        if gone and Path(settings_of(dict(gone)).data_path).resolve() == Path(s.data_path).resolve():
            db.x("DELETE FROM removed_servers WHERE id=?", (server_id,))   # brought back by importing it
        db.log(server_id, who, "created", {"settings": json.loads(s.model_dump_json()),
                                           "imported_whitelist": len(body.whitelist),
                                           "imported_ops": len(body.ops)})
        return {"id": server_id}

    @app.get("/api/servers/{server_id}")
    def detail(server_id: str, who: str = Depends(user)):
        row = get_server(server_id)
        s = settings_of(row)
        st = status_of(server_id, row)
        mem = players = None
        if st.get("state") == "running":
            try:
                mem = dk.memory(server_id)
            except DockerUnavailable:
                pass
            reply = try_rcon(server_id, row, "list")
            players = rcon.parse_list(reply) if reply is not None else None
        return {"id": server_id, "settings": json.loads(row["settings"]), "address": address(s), "pictures": picture_urls(row),
                "start_failure": json.loads(db.get_meta('start_failure:' + server_id, 'null')),
                "status": st, "memory": mem, "players": players, "pending": pending(row),
                "apply_queue": applyqueue.public(db, server_id),
                "image": f"itzg/minecraft-server:{compose.java_tag(s)}",
                "unsupported": custom_server.unsupported(s.type, s.version),
                "container_limit_mb": compose.container_limit_mb(s),
                "job": public_job(jobs.active(server_id)),
                "interrupted": [dict(j) for j in db.q(
                    "SELECT id, kind, message, started, finished, recovery FROM jobs WHERE server_id=? "
                    "AND state='interrupted' AND dismissed=0 ORDER BY started DESC LIMIT 5", (server_id,))],
                "whitelist": db.people(server_id, "whitelist"), "ops": db.people(server_id, "op")}

    @app.put("/api/servers/{server_id}")
    def update(server_id: str, body: ServerSettings, who: str = Depends(user)):
        with operation(server_id, "settings") as reservation:
            row = get_server(server_id)
            old = json.loads(row["settings"])
            body = body.model_copy(update={"pack_notice": old.get("pack_notice", "")})   # Apply owns it, a settings save never clears it
            me = staff_of(who)
            if me["role"] != "admin":
                # Permissions first, before any other check can answer for them.
                asked = {k: v for k, v in json.loads(body.model_dump_json()).items() if old.get(k) != v}
                held = sorted(k for k in asked if staff.FIELD_PERM.get(k, "settings") not in me["perms"])
                if held:
                    raise HTTPException(403, "You haven't been given permission to change: " + ", ".join(held))
                cap = me["max_memory_gb"]
                if cap and "memory_gb" in asked and asked["memory_gb"] > cap:
                    raise HTTPException(403, f"Your limit is {cap:g} GB of RAM per server - ask an admin for more")
            if row["applied"] and Path(body.data_path).resolve() != Path(live_settings(row).data_path).resolve():
                raise HTTPException(400, "An applied server cannot change world folders; create/import a separate server")
            if body.subdomain != old["subdomain"] and old["subdomain"] not in body.old_addresses:
                # The old name keeps leading here until the admin removes it.
                body = body.model_copy(update={"old_addresses": [old["subdomain"], *body.old_addresses][:5]})
                body = ServerSettings.model_validate(body.model_dump())
            check_path(body)
            unique_address(body, exclude=server_id)
            new = json.loads(body.model_dump_json())
            changes = {k: {"from": old.get(k), "to": v} for k, v in new.items() if old.get(k) != v}
            if not changes:
                return {"ok": True, "changes": {}}
            db.x("UPDATE servers SET settings=? WHERE id=?", (body.model_dump_json(), server_id))
            db.log(server_id, who, "settings changed", changes)
            return {"ok": True, "changes": changes}

    def render_for(server_id: str, row: dict, s: ServerSettings, *, mask: bool = False) -> dict:
        try:
            return compose.plan(server_id, s, data_dir=cfg.data_dir, internal_url=cfg.internal_url,
                rcon_password=row['rcon_password'], network=cfg.network, domain=db.get_meta('domain'),
                eula=bool(db.get_meta('eula_accepted_at')), cf_api_key=db.get_meta('cf_api_key'),
                owner=(owner_of(s.data_path) or (1000, 1000)) if os.name == 'posix' else None, mask=mask)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    def pin_loader(server_id: str, s: ServerSettings, who: str) -> Optional[ServerSettings]:
        """A blank loader version makes the image pick the newest loader on every
        start, so a wake-up could upgrade Fabric/Forge under the mods. Apply locks
        in today's recommended build instead. A loader build belongs to one Minecraft
        version, so LATEST is first locked to today's newest. Returns the saved
        settings, or None when nothing needed pinning."""
        if s.type not in LOADER_ENV or s.pack_source in ("modrinth", "curseforge"):
            return None
        floating = not s.version or s.version.upper() == "LATEST"
        if not floating and s.loader_version:
            return None
        update: dict = {}
        mc = s.version
        if floating:
            try:
                newest = versions.minecraft_versions(s.type)
            except versions.VersionError as e:
                raise HTTPException(502, f"Couldn't look up the newest Minecraft for {s.type.lower()} ({e}) - "
                                         "pick a version in Settings, or try again") from e
            if not newest:
                raise HTTPException(502, f"No Minecraft versions listed for {s.type.lower()} - pick one in Settings")
            mc = update["version"] = newest[0]
        if floating or not s.loader_version:
            # A loader picked for the old LATEST target may not exist for the locked version.
            try:
                builds = versions.loader_versions(s.type, mc)
            except versions.VersionError as e:
                raise HTTPException(502, f"Couldn't look up the {s.type.lower()} loader version ({e}) - "
                                         "pick one in Settings, or try again") from e
            if not (s.loader_version and s.loader_version in [b["id"] for b in builds]):
                pick = next((b for b in builds if b["recommended"]), builds[0] if builds else None)
                if pick is None:
                    raise HTTPException(400, f"There's no {s.type.lower()} loader for Minecraft {mc}")
                update["loader_version"] = pick["id"]
        pinned = s.model_copy(update=update)
        db.x("UPDATE servers SET settings=? WHERE id=?", (pinned.model_dump_json(), server_id))
        db.log(server_id, who, "settings changed",
               {k: {"from": getattr(s, k), "to": v} for k, v in update.items()})
        return pinned

    def make_apply_work(server_id: str, row: dict, s: ServerSettings, who: str, override_dependencies: bool,
                        changed, take_backup: bool = True, set_aside_old: bool = False):
        """The body of Apply as a job function, shared with the one-button update and its rollback."""
        snapshot = row["settings"]

        def work(progress):
            nonlocal s, snapshot
            # Save the last known pack before applied is overwritten. A failed boot
            # must not make its eventual successful retry look like an unchanged pack.
            db.x('INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)',
                 ('player_pack_ready:' + server_id,
                  pack_fingerprint(live_settings(row)) if row['applied'] else ''))
            if s.pack_source == 'custom':
                progress('Adding any missing dependencies and checking mod versions')
                before = {m.project_id for m in s.custom_mods}
                checked = mods.reconcile(s.custom_mods, s.version, s.type,
                    cache=cfg.data_dir / 'mod-metadata', local=Path(s.data_path) / 'mods',
                    download=True, fetch=app.state.mod_download, loader_version=s.loader_version)
                added = [m.title for m in checked if m.project_id not in before]
                if added:
                    progress('Added ' + str(len(added)) + ' required mod(s): ' + ', '.join(added[:6]) + ('…' if len(added) > 6 else ''))
                    db.log(server_id, who, 'dependencies added on apply', {'added': added})
                s = s.model_copy(update={'custom_mods':checked})
                snapshot = s.model_dump_json()
                db.x('UPDATE servers SET settings=? WHERE id=?', (snapshot, server_id))
                bad = mods.problems(checked, s.version, s.type, s.loader_version, Path(s.data_path) / 'mods')
                if override_dependencies:
                    db.log(server_id, who, 'dependency override used', {'problems':bad})
                    bad = [p for p in bad if p.get('kind') != 'dependency']
                if bad:
                    raise RuntimeError('Pack problems: ' + '; '.join(p['problem'] for p in bad[:5]))
            if s.pack_source == "packwiz":
                progress("pinning packwiz metadata…")
                identity = pack_snapshots.freeze(s.pack_url, cfg.data_dir / "pack-snapshots")
                s = s.model_copy(update={"pack_snapshot": identity})
                snapshot = s.model_dump_json()
                db.x("UPDATE servers SET settings=? WHERE id=?", (snapshot, server_id))
            if s.pack_source == "custom":
                progress("building the pack for players…")
                identity = custom_pack.build(s, cfg.data_dir / "pack-snapshots")
                s = s.model_copy(update={"pack_snapshot": identity})
                before = live_settings(row)
                if row["applied"] and before.pack_source == "custom" and before.custom_mods:
                    note = custom_pack.pack_notice(before.custom_mods, s.custom_mods)
                    if note:
                        s = s.model_copy(update={"pack_notice": note})
                snapshot = s.model_dump_json()
                db.x("UPDATE servers SET settings=? WHERE id=?", (snapshot, server_id))
            if take_backup and s.backup_before_apply and has_world(live_settings(row).data_path):
                progress("backing up before applying…")
                run_backup(server_id, "pre-apply", progress)
            if s.pack_source == "custom" or live_settings(row).pack_source == "custom":
                custom_pack.prepare_manual(s, live_settings(row))
            if s.pack_source == "custom" and set_aside_old:
                moved, why = custom_pack.set_aside_stale(s, time.strftime("%Y%m%d-%H%M%S"))
                if moved:
                    progress(f"moved {len(moved)} old mod file(s) out of the mods folder")
                    db.log(server_id, who, "old mod files set aside", {"files": moved, "folder": ".mudhut/old-mods"})
                if why:
                    progress(why)
                    db.log(server_id, who, "old mod files left alone", {"reason": why})
            progress("writing compose file…")
            doc = render_for(server_id, row, s)
            path = compose.write(cfg.stacks_dir, server_id, doc)
            sync_files(server_id, s)
            if s.live_map and maps.mode(s) == "mod":
                maps.prepare_mod(s, owner_of(s.data_path))
            if crashguard.release(db, server_id):
                db.log(server_id, who, "hold released: applying a fix")
            progress("creating container…")
            crash_folder = Path(s.data_path) / 'crash-reports'
            before_reports = {}
            if crash_folder.is_dir() and not crash_folder.is_symlink():
                before_reports = {f.name:(f.stat().st_mtime_ns,f.stat().st_size)
                    for f in list(crash_folder.glob('*.txt'))[:500] if f.is_file() and not f.is_symlink()}
            began = time.time()
            dk.apply(path)
            db.x("UPDATE servers SET applied=? WHERE id=?", (snapshot, server_id))
            try:
                wait_for_start(dk, server_id, progress, timeout=s.start_timeout_minutes * 60)
            except Exception as exc:
                folder = Path(s.data_path) / 'crash-reports'
                candidates = []
                if folder.is_dir() and not folder.is_symlink():
                    candidates = [f for f in list(folder.glob('*.txt'))[:500]
                                  if not f.is_symlink() and f.is_file()
                                  and before_reports.get(f.name) != (f.stat().st_mtime_ns,f.stat().st_size)
                                  and f.stat().st_mtime >= began - 2
                                  and f.stat().st_size <= 4 * 1024**2]
                crash = max(candidates, key=lambda f:f.stat().st_mtime).name if candidates else None
                db.set_meta('start_failure:' + server_id, json.dumps({'message':str(exc)[:1000],
                    'crash':crash, 'at':time.time(),
                    'crash_url':f'/api/servers/{server_id}/startup-crash' if crash else None}))
                # It will not start: do not let Docker keep retrying it or the router wake it into the same crash.
                # (Not when it merely ran out of waiting time: a big pack can still be loading and will be fine.)
                if crashguard.get(db, server_id)["enabled"] and time.time() - began < s.start_timeout_minutes * 60 - 5:
                    try:
                        dk.stop(server_id)
                    except DockerUnavailable as stop_error:
                        log.warning("could not stop %s after a failed start: %s", server_id, stop_error)
                    crashguard.hold(db, server_id, time.time(), str(exc))
                raise
            db.x('DELETE FROM meta WHERE key=?', ('start_failure:' + server_id,))
            db.log(server_id, who, "applied", {"changed": changed})
            try:
                player_pack_applied(server_id, s)
            except Exception as exc:  # notification trouble must not fail a successful Apply
                log.warning('player pack notice failed: %s', exc)
            return "applied"
        return work

    @app.post("/api/servers/{server_id}/apply")
    def apply(server_id: str, override_dependencies: bool = False, set_aside_old: bool = False, who: str = Depends(user)):
        return begin_apply(server_id, who, override_dependencies, set_aside_old)

    def begin_apply(server_id: str, who: str, override_dependencies: bool = False, set_aside_old: bool = False) -> dict:
        """Apply now. Shared by the button and the queued "apply when empty"; either way a queue entry is spent."""
        with operation(server_id, "apply") as reservation:
            row = get_server(server_id)
            s = settings_of(row)
            check_path(s)
            if not db.get_meta("domain"):
                raise HTTPException(400, "Set your domain first (top right)")
            other = world_in_use(server_id, s.data_path)
            if other:
                raise HTTPException(409, f"Container '{other}' is running on this world. Stop it first - "
                                         "two servers on one world will corrupt it.")
            holder = port_taken(server_id, s.publish_port)
            if holder:
                raise HTTPException(409, f"Port {s.publish_port} is already used by '{holder}'. "
                                         "Pick a free one in Settings, or stop that container first.")
            if s.pack_source == "custom":
                if not s.custom_mods:
                    raise HTTPException(400, "Your pack has no mods yet - add some in the Modpack tab")
                bad = mods.problems(s.custom_mods, s.version, s.type, s.loader_version, Path(s.data_path) / 'mods')
                if override_dependencies:
                    db.log(server_id, who, 'dependency override requested', {'problems':bad})
                # Missing or too-old dependencies are repaired by the apply job itself (it adds what Modrinth has and fails
                # with the leftovers before anything is started), so only the other kinds of problem refuse here.
                bad = [p for p in bad if p.get('kind') != 'dependency']
                if bad:
                    raise HTTPException(409, 'Pack problems: ' + '; '.join(b['title'] + ': ' + b['problem'] for b in bad[:5]))
                leftovers = custom_pack.stale_mods(s)
                if leftovers and not set_aside_old:
                    raise HTTPException(409, f'{len(leftovers)} mod file(s) on the server are not in the pack ({", ".join(p.name for p in leftovers[:4])}'
                                             f'{"…" if len(leftovers) > 4 else ""}). If any is a NEWER version of a mod in the pack, the world may '
                                             'have been built with it: moving it away removes its blocks from the world. Review them in the Modpack tab, '
                                             'then confirm to set them aside.')
            if s.type == 'CUSTOM':
                missing = custom_server.launcher_problem(s.data_path, s.custom_jar, s.jvm_args)
                if missing:
                    raise HTTPException(400, missing)
            pinned = pin_loader(server_id, s, who)
            if pinned:
                s = pinned
                row = get_server(server_id)
            work = make_apply_work(server_id, row, s, who, override_dependencies, pending(row), set_aside_old=set_aside_old)
            applyqueue.clear(db, server_id)
            return start_job(server_id, "apply", work, who, reservation=reservation)

    @app.post("/api/servers/{server_id}/apply/queue")
    def queue_apply(server_id: str, override_dependencies: bool = False, set_aside_old: bool = False, who: str = Depends(user)):
        """Apply the saved changes by themselves once nobody has been on for the server's quiet time."""
        row = get_server(server_id)
        if not row["applied"]:
            raise HTTPException(409, "This server hasn't been created yet - press Apply to create and start it")
        if not pending(row):
            raise HTTPException(409, "There are no saved changes waiting")
        s = settings_of(row)
        applyqueue.put(db, server_id, who, s.apply_quiet_minutes, override_dependencies, set_aside_old)
        db.log(server_id, who, "apply queued", {"quiet_minutes": s.apply_quiet_minutes, "changes": pending(row)})
        return {"ok": True, "apply_queue": applyqueue.public(db, server_id)}

    @app.delete("/api/servers/{server_id}/apply/queue")
    def cancel_queued_apply(server_id: str, who: str = Depends(user)):
        get_server(server_id)
        if applyqueue.get(db, server_id):
            applyqueue.clear(db, server_id)
            db.log(server_id, who, "apply queue cancelled", {})
        return {"ok": True}

    def queued_apply_tick() -> None:
        """Runs each minute: start any queued Apply whose server has been empty long enough."""
        for sid in applyqueue.queued_ids(db):
            try:
                row = get_server(sid)
            except HTTPException:
                applyqueue.clear(db, sid)       # the server was removed
                continue
            entry = applyqueue.get(db, sid)
            if not entry:
                continue
            if not row["applied"] or not pending(row):
                applyqueue.clear(db, sid)       # the changes were applied or put back by hand
                continue
            if jobs.active(sid) or db.get_meta("world_build:" + sid):
                continue
            quiet = applyqueue.quiet_seconds(db, sid)
            if quiet is None or quiet < entry["quiet_minutes"] * 60:
                continue
            st = dk.status(sid)
            if st.get("state") == "running":
                # Just woken for someone who is still loading in, or the player count can't be read: not empty.
                started = _docker_time(st.get("started_at"))
                if started and time.time() - started < 300:
                    continue
                listing = rcon.parse_list(try_rcon(sid, row, "list", timeout=5) or "")
                if not listing or listing.get("online") != 0:
                    continue
            elif st.get("state") not in ("exited", "created"):
                continue
            who = entry["who"] + " (queued)"
            try:
                begin_apply(sid, who, entry["override_dependencies"], entry["set_aside_old"])
            except HTTPException as e:
                if jobs.active(sid):
                    continue                    # busy with something else: try again next minute
                applyqueue.clear(db, sid)
                db.log(sid, who, "queued apply refused", {"why": str(e.detail)})
                name = settings_of(row).name
                mon.notice("queued-apply:" + sid, f"Queued apply didn't run: {name}",
                           f"The changes queued for {name} could not be applied: {e.detail} They are still saved - "
                           "open the server and press Apply when it suits you.")

    @app.get('/api/servers/{server_id}/startup-crash')
    def startup_crash(server_id: str, who: str = Depends(user)):
        row = get_server(server_id)
        failure = json.loads(db.get_meta('start_failure:' + server_id, 'null'))
        name = failure.get('crash') if failure else None
        if not name or Path(name).name != name or not name.endswith('.txt'):
            raise HTTPException(404, 'No startup crash report')
        folder = Path(live_settings(row).data_path) / 'crash-reports'
        file = folder / name
        if folder.is_symlink() or file.is_symlink() or not file.is_file() or file.stat().st_size > 4 * 1024**2:
            raise HTTPException(404, 'Crash report is unavailable')
        return FileResponse(file, media_type='text/plain', filename=name,
                            headers={'X-Content-Type-Options':'nosniff', 'Content-Security-Policy':'sandbox'})

    # ---- one-button updates: routes, rollback and orchestration live in update_service.py ----
    update_svc = UpdateService(app, UpdateDeps(
        db=db, dk=dk, cfg=cfg, user=user, get_server=get_server, live_settings=live_settings, pending=pending,
        known_status=known_status, try_rcon=try_rcon, check_world_free=check_world_free, operation=operation,
        start_job=start_job, run_backup=run_backup, make_apply_work=make_apply_work,
        stop_map_render=lambda sid: stop_map_render(sid),
        alert_recipients=lambda: mon.recipients(),
        alert_mail=lambda subject, text, body: mon.mail(subject, text, body)))

    # ---- install a server pack (zip) from a link into a CUSTOM server: serverpack_service.py ----
    serverpack_service.ServerPackService(app, serverpack_service.Deps(
        db=db, cfg=cfg, user=user, get_server=get_server, settings_of=settings_of, known_status=known_status,
        check_path=check_path, run_backup=run_backup, start_job=start_job))

    @app.get("/api/servers/{server_id}/compose", response_class=PlainTextResponse)
    def compose_preview(server_id: str, who: str = Depends(user)):
        row = get_server(server_id)
        return compose.to_yaml(render_for(server_id, row, settings_of(row), mask=True))

    # ---- jobs -------------------------------------------------------------------
    @app.get("/api/jobs/{job_id}")
    def job(job_id: int, who: str = Depends(user)):
        j = jobs.get(job_id)
        if j is None:
            raise HTTPException(404, "No such job")
        return {k: v for k, v in j.items() if k != "trace"}

    @app.post("/api/jobs/{job_id}/dismiss")
    def dismiss_job(job_id: int, who: str = Depends(user)):
        if db.x("UPDATE jobs SET dismissed=1 WHERE id=?", (job_id,)) != 1:
            raise HTTPException(404, "No such job")
        return {"ok": True}

    @app.get("/api/jobs")
    def recent_jobs(who: str = Depends(user)):
        return [{k: v for k, v in j.items() if k != "trace"} for j in jobs.recent()]

    # ---- backups -----------------------------------------------------------------
    def backup_row(backup_id: int) -> dict:
        r = db.one("SELECT * FROM backups WHERE id=?", (backup_id,))
        if r is None or r["state"] == "deleted":
            raise HTTPException(404, "No such backup")
        r = dict(r)
        p = Path(r["file"])
        if r["state"] == "ok" and not (p.is_file() and inside_root(str(p).replace("\\", "/"),
                                                                    str(cfg.backups_dir).replace("\\", "/"))):
            raise HTTPException(410, "The backup file is missing from disk")
        return r

    @app.get("/api/servers/{server_id}/backups")
    def list_backups(server_id: str, who: str = Depends(user)):
        get_server(server_id)
        rows = [dict(r) for r in db.q("SELECT id, size, kind, state, note, created_at, runtime IS NOT NULL AS restorable, "
                                      "checked_at, check_ok, check_note, booted_at, boot_ok, boot_note FROM backups "
                                      "WHERE server_id=? AND state != 'deleted' ORDER BY created_at DESC",
                                      (server_id,))]
        total = sum(r["size"] or 0 for r in rows if r["state"] == "ok")
        return {"backups": rows, "total_size": total, "active_job": public_job(jobs.active(server_id))}

    @app.post("/api/servers/{server_id}/backups")
    def backup_now(server_id: str, who: str = Depends(user)):
        get_server(server_id)
        return start_job(server_id, "backup", lambda p: run_backup(server_id, "manual", p), who)

    @app.delete("/api/backups/{backup_id}")
    def delete_backup(backup_id: int, who: str = Depends(user)):
        r = db.one("SELECT * FROM backups WHERE id=?", (backup_id,))
        if r is None:
            raise HTTPException(404, "No such backup")
        with operation(r["server_id"], "delete backup"):
            r = db.one("SELECT * FROM backups WHERE id=?", (backup_id,))
            if r is None or r["state"] in ("deleted", "running"):
                raise HTTPException(404, "No such backup")
            if jobs.active(r["server_id"]):
                raise HTTPException(409, "A world job is using this server; wait before deleting backups")
            if r["file"]:
                Path(r["file"]).unlink(missing_ok=True)
            db.x("UPDATE backups SET state='deleted' WHERE id=?", (backup_id,))
            db.log(r["server_id"], who, "backup deleted", {"id": backup_id, "kind": r["kind"]})
            return {"ok": True}

    @app.get("/api/backups/{backup_id}/download")
    def download_backup(backup_id: int, who: str = Depends(user)):
        r = backup_row(backup_id)
        if r["state"] != "ok":
            raise HTTPException(409, "Backup isn't finished")
        return FileResponse(r["file"], filename=Path(r["file"]).name, media_type="application/gzip")

    def run_check(backup_id: int, progress: Callable[[str], None]) -> str:
        r = backup_row(backup_id)
        try:
            info = backups.check(Path(r["file"]), progress)
        except ValueError as e:
            db.x("UPDATE backups SET checked_at=?, check_ok=0, check_note=? WHERE id=?", (time.time(), str(e)[:500], backup_id))
            db.log(r["server_id"], "system", "backup check failed", {"id": backup_id, "error": str(e)})
            mon.notice("check:" + r["server_id"], "A backup is damaged",
                       f"Mudhut read back the newest backup of {settings_of(get_server(r['server_id'])).name} and it is damaged: {e}. "
                       "Take a new backup now.")
            raise RuntimeError(f"this backup is damaged - {e}") from e
        note = (f"{info['files']:,} files, {backups.human(info['bytes'])} unpacked, world '{info['world']}'"
                + (f" saved on {info['version']}" if info["version"] else ""))
        db.x("UPDATE backups SET checked_at=?, check_ok=1, check_note=? WHERE id=?", (time.time(), note, backup_id))
        return f"backup is readable - {note}"

    @app.post("/api/backups/{backup_id}/check")
    def check_backup(backup_id: int, who: str = Depends(user)):
        r = backup_row(backup_id)
        if r["state"] != "ok":
            raise HTTPException(409, "Backup isn't finished")
        return start_job(r["server_id"], "check", lambda p: run_check(backup_id, p), who)

    def testboot_paths(server_id: str) -> tuple[str, Path, Path]:
        """Container name, compose file and world copy of a test boot. '_' can't occur in a
        server id, so these never collide with a real server."""
        return (f"mudhut-{server_id}_testboot", cfg.stacks_dir / f"{server_id}_testboot.yml",
                cfg.backups_dir / ".testboot" / server_id)

    def testboot_cleanup(server_id: str) -> None:
        _, compose_file, stage = testboot_paths(server_id)
        if compose_file.exists():
            try:
                dk.remove(compose_file)
            except DockerUnavailable:
                pass
            compose_file.unlink(missing_ok=True)
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)

    # ---- "will this start?": the saved settings on a throwaway copy, before Apply touches the real server ----
    def preflight_paths(server_id: str) -> tuple[str, Path, Path]:
        return (f"mudhut-{server_id}_preflight", cfg.stacks_dir / f"{server_id}_preflight.yml",
                cfg.backups_dir / ".testboot" / f"{server_id}_preflight")

    def preflight_cleanup(server_id: str) -> None:
        _, compose_file, stage = preflight_paths(server_id)
        if compose_file.exists():
            try:
                dk.remove(compose_file)
            except DockerUnavailable:
                pass
            compose_file.unlink(missing_ok=True)
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)

    def settings_key(row: dict) -> str:
        return hashlib.sha256(row["settings"].encode("utf-8")).hexdigest()[:16]

    def memory_available_gb() -> Optional[float]:
        try:
            for line in MEMINFO.read_text().splitlines():
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 1024 / 1024
        except (OSError, ValueError, IndexError):
            pass
        return None

    def managed_jars(live: Path) -> set[str]:
        """Mod files the image downloads itself (listed in its Modrinth manifest). The copy lets it download the
        pending versions instead, so the old ones must not come along."""
        try:
            doc = json.loads((live / ".modrinth-manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return set()
        found: set[str] = set()
        todo = [doc]
        while todo:
            x = todo.pop()
            if isinstance(x, dict):
                todo += list(x.values())
            elif isinstance(x, list):
                todo += x
            elif isinstance(x, str) and x.lower().endswith(".jar"):
                found.add(Path(x.replace("\\", "/")).name)
        return found

    def run_preflight(server_id: str, progress: Callable[[str], None]) -> str:
        """Start the saved (not yet applied) settings in a container with no players, router or ports, on a fresh
        world plus a copy of the config and hand-placed mods, and wait for it to say it is ready."""
        row = get_server(server_id)
        s = settings_of(row)
        key = settings_key(row)
        name, compose_file, stage = preflight_paths(server_id)
        started = time.time()

        def record(ok: bool, note: str) -> None:
            db.set_meta("preflight:" + server_id, json.dumps({"ok": ok, "at": time.time(), "note": note[-1500:], "key": key}))
            db.log(server_id, "system", "start test " + ("passed" if ok else "failed"), {"note": note[-300:]})

        try:
            if s.pack_source == "custom":
                bad = mods.problems(s.custom_mods, s.version, s.type, s.loader_version, Path(s.data_path) / 'mods')
                if bad:
                    raise RuntimeError("Pack problems (found without starting anything): " + "; ".join(p["problem"] for p in bad[:5]))
            need = s.memory_gb * 1.25 + 1.5
            free = memory_available_gb()
            if free is not None and free < need:
                raise RuntimeError(f"Not enough free memory to try it ({free:.1f} GB free, about {need:.1f} GB needed). "
                                   "Stop another server, or try it while this one is stopped.")
            preflight_cleanup(server_id)
            stage.mkdir(parents=True)
            live = Path(s.data_path)
            say(progress, "copying the settings and your own mod files…")
            managed = managed_jars(live)
            for folder in ("config", "defaultconfigs", "kubejs"):
                if (live / folder).is_dir() and not (live / folder).is_symlink():
                    shutil.copytree(live / folder, stage / folder, symlinks=True)
            if (live / "mods").is_dir() and not (live / "mods").is_symlink():
                (stage / "mods").mkdir()
                for f in (live / "mods").iterdir():
                    if f.is_file() and not f.is_symlink() and f.suffix == ".jar" and f.name not in managed:
                        shutil.copy2(f, stage / "mods" / f.name)
            owner = (live if live.exists() else live.parent).stat()
            backups.chown_tree(stage, owner.st_uid, owner.st_gid)
            doc = copy.deepcopy(render_for(server_id, row, s))
            doc["name"] = name
            svc = doc["services"]["server"]
            svc.pop("ports", None)
            svc.update({"container_name": name, "restart": "no", "labels": {"mudhut.preflight": server_id},
                        "volumes": [{"type": "bind", "source": str(stage).replace("$", "$$"), "target": "/data",
                                     "bind": {"create_host_path": False}}]})
            compose.write(cfg.stacks_dir, f"{server_id}_preflight", doc)
            say(progress, "starting the test copy (this downloads the mods and builds a small new world)…")
            dk.apply(compose_file)
            limit = max(120, s.start_timeout_minutes * 60)
            while time.time() - started < limit:
                time.sleep(TESTBOOT_POLL)
                logs = dk.logs_of(name, tail=400)
                if DONE_RE.search(logs):
                    took = int(time.time() - started)
                    record(True, f"started in {took} s")
                    return f"it starts - the test copy was ready in {took} s"
                if dk.state_of(name) in (None, "exited", "dead"):
                    clean = re.sub(r"\x1b\[[0-9;]*[A-Za-z]|§.", "", logs)
                    hit = next((ln.strip() for ln in clean.splitlines() if re.search(r"requires|Missing|ERROR|FATAL|Exception", ln)), "")
                    tail = "\n".join(clean.strip().splitlines()[-12:])
                    raise RuntimeError(f"It would not start. {hit or 'The test copy stopped before it finished starting.'}\nLast lines:\n{tail}")
                progress(f"waiting for it to finish starting… {int(time.time() - started)} s")
            raise RuntimeError(f"It had not finished starting after {limit // 60} minutes (a big pack may just need longer: "
                               "raise the start timeout in Settings).")
        except Exception as e:
            record(False, str(e))
            raise
        finally:
            say(progress, "removing the test copy…")
            preflight_cleanup(server_id)

    @app.post("/api/servers/{server_id}/preflight")
    def start_preflight(server_id: str, who: str = Depends(user)):
        get_server(server_id)
        return start_job(server_id, "preflight", lambda p: run_preflight(server_id, p), who)

    @app.get("/api/servers/{server_id}/preflight")
    def get_preflight(server_id: str, who: str = Depends(user)):
        row = get_server(server_id)
        try:
            rec = json.loads(db.get_meta("preflight:" + server_id) or "null")
        except ValueError:
            rec = None
        if not isinstance(rec, dict):
            return None
        return {**rec, "current": rec.get("key") == settings_key(row)}

    # ---- "will it fit?": memory for one more server, or a bigger one --------------------------------------
    def host_memory_mb() -> tuple[Optional[float], Optional[float]]:
        total = avail = None
        try:
            for line in MEMINFO.read_text().splitlines():
                key, _, rest = line.partition(":")
                if key in ("MemTotal", "MemAvailable"):
                    val = int(rest.split()[0]) / 1024
                    total, avail = (val, avail) if key == "MemTotal" else (total, val)
        except (OSError, ValueError, IndexError):
            pass
        return total, avail

    def capacity_servers() -> list[dict]:
        week = time.time() - 7 * 86400
        out = []
        for r in db.q("SELECT * FROM servers ORDER BY created_at"):
            row = dict(r)
            s = live_settings(row)
            st = dk.status(row["id"]).get("state")
            peak = db.one("SELECT max(mem_mb) AS m FROM metrics WHERE server_id=? AND at>=? AND running=1", (row["id"], week))["m"]
            mem = dk.memory(row["id"]) if st == "running" else None
            out.append({"id": row["id"], "name": s.name, "cap_mb": compose.container_limit_mb(s), "peak_mb": peak or 0,
                        "running": st == "running", "used_mb": (mem or {}).get("used_mb") or 0,
                        "missing": st in ("missing", None)})
        # Never created yet: nothing to wake, and nothing running.
        return [x for x in out if not x.pop("missing")]

    @app.get("/api/capacity")
    def get_capacity(memory_gb: Optional[float] = None, server_id: str = "", who: str = Depends(user)):
        if memory_gb is not None and not 0.5 <= memory_gb <= 256:
            raise HTTPException(422, "Memory must be between 0.5 and 256 GB")
        total, avail = host_memory_mb()
        return capacity.plan(total, avail, capacity_servers(), memory_gb, server_id)

    # ---- find the mod that stops a server starting (findmod.py plans, this boots the copies) -------------
    MISSING_MOD = re.compile(r"Missing (?:or unsupported )?mandatory dependencies|Missing Mods|MissingModsException|"
                             r"requires .{1,120} (?:which is missing|but (?:none|it is missing))|depends on .{1,80} which is missing|"
                             r"Mod resolution failed|Incompatible mods? found", re.I)
    SKIP_COPY = {"logs", "crash-reports", "bluemap", "backups", "journeymap", "dynmap", "squaremap", "mods",
                 "simplebackups", "world-backups", ".mudhut-bisect"}

    def findmod_paths(server_id: str) -> tuple[str, Path, Path]:
        return (f"mudhut-{server_id}_findmod", cfg.stacks_dir / f"{server_id}_findmod.yml",
                cfg.backups_dir / ".testboot" / f"{server_id}_findmod")

    def findmod_stop(server_id: str) -> None:
        _, compose_file, _ = findmod_paths(server_id)
        if compose_file.exists():
            try:
                dk.remove(compose_file)
            except DockerUnavailable:
                pass
            compose_file.unlink(missing_ok=True)

    def findmod_cleanup(server_id: str) -> None:
        findmod_stop(server_id)
        shutil.rmtree(findmod_paths(server_id)[2], ignore_errors=True)

    def findmod_support(s: ServerSettings) -> Optional[str]:
        """Why the mod finder can't run on this server, or None."""
        if s.pack_source not in ("none", "custom"):
            return ("It works on servers with hand-placed mods or a pack built in Mudhut. A CurseForge, Modrinth or "
                    "packwiz pack puts back any mod that's taken out, so it can't be switched off for a test.")
        if re.search(r"(?m)^\s*MODRINTH_PROJECTS\s*=", "\n".join(f"{k}={v}" for k, v in s.extra_env.items())):
            return "This server downloads extra mods from its Extra environment (MODRINTH_PROJECTS), which would put them back."
        mods_dir = Path(s.data_path) / "mods"
        if not mods_dir.is_dir() or not any(mods_dir.glob("*.jar")):
            return "This server has no mods to switch off."
        return None

    def findmod_record(server_id: str, **kw) -> None:
        try:
            cur = json.loads(db.get_meta("findmod:" + server_id) or "{}")
        except ValueError:
            cur = {}
        db.set_meta("findmod:" + server_id, json.dumps({**cur, **kw}))

    def run_findmod(server_id: str, progress: Callable[[str], None]) -> str:
        row = get_server(server_id)
        s = live_settings(row)                # what actually runs (and crashes), not a pending edit
        why = findmod_support(s)
        if why:
            raise RuntimeError(why)
        need = s.memory_gb * 1.25 + 1.5
        free = memory_available_gb()
        if free is not None and free < need:
            raise RuntimeError(f"Not enough free memory for the test copies ({free:.1f} GB free, about {need:.1f} GB needed).")
        name, compose_file, stage = findmod_paths(server_id)
        live = Path(s.data_path)
        level = places.level_name(s.data_path)
        skip = SKIP_COPY | {level, f"{level}_nether", f"{level}_the_end", "findmod-world"}
        findmod_cleanup(server_id)
        findmod_record(server_id, state="running", started=time.time(), result=None, rounds=[], error="")
        try:
            say(progress, "copying the server without its world…")
            stage.mkdir(parents=True)
            for item in live.iterdir():
                if item.name in skip or item.is_symlink():
                    continue
                if item.is_dir():
                    shutil.copytree(item, stage / item.name, symlinks=True)
                elif item.is_file() and item.stat().st_size < 512 * 1024 * 1024:
                    shutil.copy2(item, stage / item.name)
            props = stage / "server.properties"
            if props.is_file():   # the image sets it from LEVEL too; this covers custom launchers
                text = props.read_text(encoding="utf-8", errors="replace")
                text = re.sub(r"(?m)^level-name=.*$", "level-name=findmod-world", text)
                if "level-name=" not in text:
                    text += "\nlevel-name=findmod-world\n"
                props.write_text(text, encoding="utf-8")
            pool = stage / ".mudhut-bisect"
            pool.mkdir()
            for f in (live / "mods").glob("*.jar"):
                if f.is_file() and not f.is_symlink():
                    shutil.copy2(f, pool / f.name)
            owner = live.stat()
            backups.chown_tree(stage, owner.st_uid, owner.st_gid)
            loader = s.type if s.type in LOADER_ENV else None
            g = findmod.graph(pool, loader)
            titles = {m.filename: m.title for m in s.custom_mods}
            st = findmod.start(g)
            limit = max(180, s.start_timeout_minutes * 60)

            def boot(off: set[str]) -> tuple[str, str]:
                mods_dir = stage / "mods"
                shutil.rmtree(mods_dir, ignore_errors=True)
                mods_dir.mkdir()
                for jar in g:
                    if jar not in off:
                        try:
                            os.link(pool / jar, mods_dir / jar)
                        except OSError:
                            shutil.copy2(pool / jar, mods_dir / jar)
                shutil.rmtree(stage / "findmod-world", ignore_errors=True)   # a fresh world every round
                backups.chown_tree(mods_dir, owner.st_uid, owner.st_gid)
                trial = s.model_copy(update={"custom_mods": [m for m in s.custom_mods if m.filename not in off]})
                doc = copy.deepcopy(render_for(server_id, row, trial))
                doc["name"] = name
                svc = doc["services"]["server"]
                svc.pop("ports", None)
                svc.update({"container_name": name, "restart": "no", "labels": {"mudhut.findmod": server_id},
                            "volumes": [{"type": "bind", "source": str(stage).replace("$", "$$"), "target": "/data",
                                         "bind": {"create_host_path": False}}]})
                svc["environment"].update({"LEVEL": "findmod-world", "ENABLE_WHITELIST": "true", "ENFORCE_WHITELIST": "true"})
                compose.write(cfg.stacks_dir, f"{server_id}_findmod", doc)
                started = time.time()
                dk.apply(compose_file)
                try:
                    done_at = None
                    while time.time() - started < limit:
                        time.sleep(TESTBOOT_POLL)
                        logs = dk.logs_of(name, tail=600)
                        clean = re.sub(r"\x1b\[[0-9;]*[A-Za-z]|§.", "", logs)
                        state = dk.state_of(name)
                        if state in (None, "exited", "dead"):
                            tail = "\n".join(clean.strip().splitlines()[-8:])
                            return ("unclear" if MISSING_MOD.search(clean) else "fails"), tail
                        if done_at is None and DONE_RE.search(logs):
                            done_at = time.time()
                        if done_at and time.time() - done_at >= FINDMOD_STAY:
                            return "starts", f"started in {int(done_at - started)} s"
                        progress(f"round {len(st['rounds']) + 1}: {len(off)} of {len(g)} mods off, waiting… "
                                 f"{int(time.time() - started)} s")
                    return "fails", f"not started after {limit // 60} minutes"
                finally:
                    findmod_stop(server_id)

            while True:
                off = findmod.next_off(st, g)
                if off is None:
                    break
                what = {"baseline": "with every mod on (it should fail)", "none": "with every mod off (it should start)"}.get(
                    st["stage"], f"with {len(st['try'] or [])} of {len(st['suspects'])} suspects off")
                say(progress, f"round {len(st['rounds']) + 1}: starting a copy {what}…")
                outcome, note = boot(off)
                findmod.record(st, off, outcome, note)
                findmod_record(server_id, rounds=st["rounds"], suspects=len(st["suspects"]))
            result = findmod.finish(st, g)
            if result.get("culprit"):
                result["title"] = titles.get(result["culprit"], "")
                result["with_titles"] = [titles.get(f, f) for f in result.get("with", [])]
            if result.get("suspects"):
                result["suspect_titles"] = [titles.get(f, f) for f in result["suspects"]]
            findmod_record(server_id, state="done", finished=time.time(), result=result, rounds=st["rounds"])
            db.log(server_id, "system", "mod finder finished", {"result": result.get("text", "")[:300]})
            return result["text"]
        except Exception as e:
            findmod_record(server_id, state="failed", finished=time.time(), error=str(e)[-1500:])
            raise
        finally:
            say(progress, "removing the test copy…")
            findmod_cleanup(server_id)

    @app.post("/api/servers/{server_id}/findmod")
    def start_findmod(server_id: str, who: str = Depends(user)):
        row = get_server(server_id)
        why = findmod_support(live_settings(row))
        if why:
            raise HTTPException(409, why)
        if not dk.enabled:
            raise HTTPException(503, "Docker is switched off")
        return start_job(server_id, "find the mod", lambda p: run_findmod(server_id, p), who)

    @app.get("/api/servers/{server_id}/findmod")
    def get_findmod(server_id: str, who: str = Depends(user)):
        row = get_server(server_id)
        try:
            rec = json.loads(db.get_meta("findmod:" + server_id) or "null")
        except ValueError:
            rec = None
        return {"supported": findmod_support(live_settings(row)) is None, "why": findmod_support(live_settings(row)),
                "last": rec if isinstance(rec, dict) else None}

    def run_test_boot(backup_id: int, progress: Callable[[str], None]) -> str:
        """Start the backup's recorded runtime on a throwaway copy of its world - no
        players, no router, no ports - and wait for the server to say it's ready."""
        r = backup_row(backup_id)
        sid = r["server_id"]
        runtime = json.loads(r["runtime"])
        name, compose_file, stage = testboot_paths(sid)
        started = time.time()

        def record(ok: bool, note: str) -> None:
            db.x("UPDATE backups SET booted_at=?, boot_ok=?, boot_note=? WHERE id=?",
                 (time.time(), int(ok), note[-1500:], backup_id))

        try:
            testboot_cleanup(sid)   # anything left by an earlier, interrupted run
            stage.mkdir(parents=True)
            say(progress, "unpacking a copy of the backup…")
            with tarfile.open(r["file"], "r:gz") as tar:
                tar.extractall(stage, filter="data")
            live = Path(live_settings(get_server(sid)).data_path)
            owner = (live if live.exists() else live.parent).stat()
            backups.chown_tree(stage, owner.st_uid, owner.st_gid)
            doc = copy.deepcopy(runtime["compose"])
            doc["name"] = name
            svc = doc["services"]["server"]
            svc.pop("ports", None)
            svc.update({"container_name": name, "restart": "no", "labels": {"mudhut.testboot": sid},
                        "volumes": [{"type": "bind", "source": str(stage).replace("$", "$$"), "target": "/data",
                                     "bind": {"create_host_path": False}}]})
            svc["environment"].update({"ENABLE_WHITELIST": "true", "ENFORCE_WHITELIST": "true"})
            compose.write(cfg.stacks_dir, f"{sid}_testboot", doc)
            say(progress, "starting the test copy…")
            dk.apply(compose_file)
            while time.time() - started < TESTBOOT_TIMEOUT:
                time.sleep(TESTBOOT_POLL)
                logs = dk.logs_of(name, tail=400)
                if DONE_RE.search(logs):
                    took = int(time.time() - started)
                    record(True, f"started in {took} s")
                    db.log(sid, "system", "backup test boot passed", {"id": backup_id, "seconds": took})
                    return f"the backup starts - the test copy was ready in {took} s"
                if dk.state_of(name) in (None, "exited", "dead"):
                    tail = "\n".join(logs.strip().splitlines()[-15:])
                    raise RuntimeError(f"the test copy stopped before it finished starting. Last lines:\n{tail}")
                progress(f"waiting for it to finish starting… {int(time.time() - started)} s")
            raise RuntimeError(f"it hadn't finished starting after {TESTBOOT_TIMEOUT // 60} minutes")
        except Exception as e:
            record(False, str(e))
            db.log(sid, "system", "backup test boot failed", {"id": backup_id, "error": str(e)[-1500:]})
            raise
        finally:
            say(progress, "removing the test copy…")
            testboot_cleanup(sid)

    @app.post("/api/backups/{backup_id}/test-boot")
    def test_boot(backup_id: int, who: str = Depends(user)):
        r = backup_row(backup_id)
        if r["state"] != "ok":
            raise HTTPException(409, "Backup isn't finished")
        if not r["runtime"]:
            raise HTTPException(409, "This backup doesn't record what ran it, so it can't be test-booted")
        if not dk.enabled:
            raise HTTPException(503, "Docker is switched off")
        return start_job(r["server_id"], "test boot", lambda p: run_test_boot(backup_id, p), who)

    # A test boot cut off by a restart left its container and world copy behind.
    def sweep_testboots() -> None:
        for f in cfg.stacks_dir.glob("*_testboot.yml") if cfg.stacks_dir.is_dir() else ():
            testboot_cleanup(f.name.removesuffix("_testboot.yml"))
        for f in cfg.stacks_dir.glob("*_findmod.yml") if cfg.stacks_dir.is_dir() else ():
            findmod_cleanup(f.name.removesuffix("_findmod.yml"))
        for sid_key in [r["key"] for r in db.q("SELECT key FROM meta WHERE key LIKE 'findmod:%'")]:
            try:
                if json.loads(db.get_meta(sid_key) or "{}").get("state") == "running":   # cut off by a restart
                    findmod_record(sid_key.split(":", 1)[1], state="failed", error="Mudhut restarted while it was running")
            except ValueError:
                pass
        shutil.rmtree(cfg.backups_dir / ".testboot", ignore_errors=True)

    if dk.enabled:
        threading.Thread(target=sweep_testboots, name="testboot-sweep", daemon=True).start()

    @app.post("/api/servers/{server_id}/remove")
    def remove_server(server_id: str, body: RemoveBody, who: str = Depends(user)):
        """Take a server out of Mudhut without touching its world folder. One final backup is
        kept as its restore file and the older ones are deleted; Bring back uses it if the folder is gone."""
        with operation(server_id, "remove") as reservation:
            row = get_server(server_id)
            s = live_settings(row)
            exists = dk.enabled and known_status(server_id)["state"] != "missing"
            compose_file = cfg.stacks_dir / f"{server_id}.yml"
            if exists and not compose_file.exists():
                compose.write(cfg.stacks_dir, server_id, render_for(server_id, row, s))

            def work(progress):
                if has_world(s.data_path):
                    progress("taking a final backup…")
                    run_backup(server_id, "final", progress, do_prune=False)   # a failure stops here, nothing removed
                keep = db.one("SELECT id FROM backups WHERE server_id=? AND state='ok' ORDER BY created_at DESC LIMIT 1",
                              (server_id,))
                if keep:
                    progress("keeping one backup as the restore file…")
                    for b in db.q("SELECT id, file FROM backups WHERE server_id=? AND state='ok' AND id != ?",
                                  (server_id, keep["id"])):
                        Path(b["file"]).unlink(missing_ok=True)
                        db.x("UPDATE backups SET state='deleted' WHERE id=?", (b["id"],))
                stop_map_render(server_id)
                if exists:
                    progress("stopping and removing the container…")
                    dk.remove(compose_file)
                compose_file.unlink(missing_ok=True)
                # Remembered, so it can be brought back in one click (people, stats and backups included).
                cur = get_server(server_id)
                people = [dict(p) for p in db.q("SELECT kind, uuid, name, added_at FROM people WHERE server_id=?", (server_id,))]
                db.x("INSERT OR REPLACE INTO removed_servers(id, settings, applied, rcon_password, created_at, people, "
                     "removed_at, removed_by) VALUES(?,?,?,?,?,?,?,?)",
                     (server_id, cur["settings"], cur["applied"], cur["rcon_password"], cur["created_at"],
                      json.dumps(people), time.time(), who))
                db.x("DELETE FROM people WHERE server_id=?", (server_id,))
                db.x("DELETE FROM meta WHERE key=?", ("save_pause:" + server_id,))
                db.x("DELETE FROM servers WHERE id=?", (server_id,))
                db.log(server_id, who, "removed from Mudhut", {"world": s.data_path, "restore_backup": keep and keep["id"]})
                return (f"removed from Mudhut. Its world is still in {s.data_path}"
                        + (" and one backup is kept as its restore file" if keep else "")
                        + ". Bring it back any time from Removed servers.")

            return start_job(server_id, "remove", work, who, reservation=reservation)

    # ---- removed servers: remembered so they can come back -------------------------
    def removed_blocker(r: dict, s: ServerSettings) -> Optional[str]:
        """Why a removed server can't come back right now, or None."""
        taken = db.one("SELECT settings FROM servers WHERE id=?", (r["id"],))
        if taken:
            return f"The address '{r['id']}' is used again by {settings_of(dict(taken)).name}"
        try:
            check_path(s)
            unique_address(s)
        except HTTPException as e:
            return str(e.detail)
        if not has_world(s.data_path) and not restore_file(r["id"]):
            return f"Its world folder {s.data_path} is missing or empty, and there's no backup to rebuild it from"
        return None

    def restore_file(server_id: str) -> Optional[dict]:
        r = db.one("SELECT * FROM backups WHERE server_id=? AND state='ok' ORDER BY created_at DESC LIMIT 1", (server_id,))
        return dict(r) if r and Path(r["file"]).is_file() else None

    @app.get("/api/removed")
    def removed_list(who: str = Depends(user)):
        out = []
        for r in db.q("SELECT * FROM removed_servers ORDER BY removed_at DESC"):
            r = dict(r)
            s = ServerSettings.model_validate_json(r["settings"])
            n = db.one("SELECT count(*) AS n FROM backups WHERE server_id=? AND state='ok'", (r["id"],))["n"]
            out.append({"id": r["id"], "name": s.name, "address": address(s), "type": s.type, "version": s.version,
                        "data_path": s.data_path, "world_found": has_world(s.data_path), "backups": n,
                        "restore_file": (lambda b: b and {"created_at": b["created_at"], "size": b["size"]})(restore_file(r["id"])),
                        "people": len(json.loads(r["people"] or "[]")), "removed_at": r["removed_at"],
                        "removed_by": r["removed_by"], "blocked": removed_blocker(r, s)})
        return {"removed": out}

    @app.post("/api/removed/{server_id}/restore")
    def removed_restore(server_id: str, who: str = Depends(user)):
        """Put a removed server back as it was - un-applied, so nothing starts until Apply.
        If its world folder is missing or empty, the world is rebuilt from its restore file (a job)."""
        with operation(server_id, "bring back") as reservation:
            r = db.one("SELECT * FROM removed_servers WHERE id=?", (server_id,))
            if not r:
                raise HTTPException(404, "No removed server with that address")
            r = dict(r)
            s = ServerSettings.model_validate_json(r["settings"])
            why = removed_blocker(r, s)
            if why:
                raise HTTPException(409, why)
            db.x("INSERT INTO servers(id, settings, applied, rcon_password, created_at) VALUES(?,?,NULL,?,?)",
                 (server_id, r["settings"], r["rcon_password"], r["created_at"]))
            for p in json.loads(r["people"] or "[]"):
                db.x("INSERT OR IGNORE INTO people(server_id, kind, uuid, name, added_at) VALUES(?,?,?,?,?)",
                     (server_id, p["kind"], p["uuid"], p["name"], p["added_at"]))
            db.x("DELETE FROM removed_servers WHERE id=?", (server_id,))
            db.log(server_id, who, "brought back into Mudhut", {"world": s.data_path})
            if has_world(s.data_path):
                return {"id": server_id, "job": None}
            b = restore_file(server_id)

            def work(progress):
                stop_map_render(server_id)   # the renderer must not write into the old world
                kept = backups.restore(Path(b["file"]), s.data_path, progress, staging_db=db)
                sync_files(server_id, settings_of(get_server(server_id)))
                db.log(server_id, who, "world rebuilt from its restore file", {"backup_id": b["id"], "from": b["created_at"]})
                if kept.exists() and not any(kept.iterdir()):
                    kept.rmdir()          # the empty folder it replaced
                return "world rebuilt from its backup - check the settings, then press Apply to start it"
            return {"id": server_id, "job": start_job(server_id, "restore", work, who, reservation=reservation)}

    @app.delete("/api/removed/{server_id}")
    def removed_forget(server_id: str, who: str = Depends(user)):
        """Stop remembering a removed server. Its world folder and backups are still not touched."""
        r = db.one("SELECT settings FROM removed_servers WHERE id=?", (server_id,))
        if not r:
            raise HTTPException(404, "No removed server with that address")
        db.x("DELETE FROM removed_servers WHERE id=?", (server_id,))
        # What players added on the player page goes with it (the world is not touched).
        personal_store.forget_world(server_id)                 # personal extras and Prism links (0.53)
        for table in ("places", "screenshots", "chat_messages"):
            db.x(f"DELETE FROM {table} WHERE server_id=?", (server_id,))
        shutil.rmtree(cfg.data_dir / "screenshots" / server_id, ignore_errors=True)
        db.log(server_id, who, "forgotten by Mudhut", {"world": settings_of(dict(r)).data_path})
        return {"ok": True}

    def restore_world_only(backup_id: int, r: dict, server_id: str, s: ServerSettings, who: str, reservation) -> dict:
        """For backups that don't record what ran the world (e.g. the one taken before
        an import's first Apply). Only the files come back; the server is left removed
        and un-applied, so nothing starts it on settings that may not match the world
        until the admin has checked them and pressed Apply."""
        def work(progress):
            compose_file = cfg.stacks_dir / f"{server_id}.yml"
            existed = known_status(server_id)["state"] != "missing"
            if has_world(s.data_path):
                progress("backing up the current world first…")
                run_backup(server_id, "pre-restore", progress, do_prune=False)
            if existed:
                progress("stopping server…")
                dk.remove(compose_file)
            db.x("UPDATE servers SET applied=NULL WHERE id=?", (server_id,))
            stop_map_render(server_id)   # the renderer must not write into the old world
            kept = backups.restore(Path(r["file"]), s.data_path, progress, staging_db=db)
            sync_files(server_id, settings_of(get_server(server_id)))
            db.log(server_id, who, "restored world only",
                   {"backup_id": backup_id, "from": r["created_at"], "previous_world_kept_at": str(kept)})
            return (f"world restored and the server left stopped - check Version and Type in Settings, "
                    f"then press Apply. The previous folder was kept as {kept.name}")
        return start_job(server_id, "restore", work, who, reservation=reservation)

    @app.post("/api/backups/{backup_id}/restore")
    def restore_backup(backup_id: int, who: str = Depends(user), world_only: bool = False):
        r = backup_row(backup_id)
        if r["state"] != "ok":
            raise HTTPException(409, "Backup isn't finished")
        server_id = r["server_id"]
        with operation(server_id, "restore") as reservation:
            row = get_server(server_id)
            s = live_settings(row)
            check_path(s)
            known_status(server_id)
            if not r.get("runtime"):
                if not world_only:
                    raise HTTPException(409, "This backup doesn't record which version ran the world - "
                                             "restore the world only, then check the settings and Apply")
                if Path(s.data_path).is_symlink() or os.path.ismount(s.data_path):
                    raise HTTPException(409, "Restore requires a regular folder, not a symlink or mount point")
                other = world_in_use(server_id, s.data_path)
                if other:
                    raise HTTPException(409, f"Container '{other}' is using this world - stop it first")
                return restore_world_only(backup_id, r, server_id, s, who, reservation)
            runtime = json.loads(r["runtime"])
            restored = ServerSettings.model_validate(runtime["settings"])
            if Path(restored.data_path).resolve() != Path(s.data_path).resolve():
                raise HTTPException(409, "Backup belongs to a different world folder")
            if Path(s.data_path).is_symlink() or os.path.ismount(s.data_path):
                raise HTTPException(409, "Restore requires a regular folder, not a symlink or mount point")
            other = world_in_use(server_id, s.data_path)
            if other:
                raise HTTPException(409, f"Container '{other}' is using this world - stop it first")

            def work(progress):
                compose_file = cfg.stacks_dir / f"{server_id}.yml"
                existed = known_status(server_id)["state"] != "missing"
                if has_world(s.data_path):
                    progress("backing up the current world first…")
                    run_backup(server_id, "pre-restore", progress, do_prune=False)
                removed = False
                swapped = False
                old_compose = compose_file.read_bytes() if compose_file.exists() else None
                try:
                    if existed:
                        progress("stopping server…")
                        dk.remove(compose_file)
                        removed = True
                    stop_map_render(server_id)   # the renderer must not write into the old world
                    kept = backups.restore(Path(r["file"]), s.data_path, progress, staging_db=db)
                    swapped = True
                    restored = ServerSettings.model_validate(runtime["settings"])
                    desired = settings_of(row)
                    controls = {k:v for k,v in desired.model_dump().items() if k.startswith("backup_") or k in MUDHUT_ONLY}
                    restored = restored.model_copy(update=controls)
                    sync_files(server_id, restored)
                    compose.write(cfg.stacks_dir, server_id, runtime["compose"])
                    db.x("UPDATE servers SET settings=?,applied=? WHERE id=?", (restored.model_dump_json(),restored.model_dump_json(),server_id))
                except Exception:
                    if swapped:
                        # Never boot a partially finished restore under the previous runtime.
                        removed = False
                    elif old_compose is not None:
                        compose_file.write_bytes(old_compose)
                    raise
                finally:
                    if removed and Path(s.data_path).is_dir():
                        # Not progress(): it raises while Mudhut shuts down, which
                        # would skip this and leave the server deleted.
                        say(progress, "starting server…")
                        dk.apply(compose_file)
                db.log(server_id, who, "restored", {"backup_id":backup_id,"from":r["created_at"],"previous_world_kept_at":str(kept)})
                return f"restored - the previous folder was kept as {kept.name}"

            return start_job(server_id, "restore", work, who, reservation=reservation)

    # ---- world folders kept by restores -------------------------------------------------
    def kept_dirs(s: ServerSettings) -> list[Path]:
        live = Path(s.data_path)
        if not live.parent.is_dir():
            return []
        return sorted((p for p in live.parent.iterdir()
                       if p.name.startswith(live.name + ".before-restore-") and KEPT_RE.search(p.name)
                       and p.is_dir() and not p.is_symlink()), key=lambda p: p.name, reverse=True)

    @app.get("/api/servers/{server_id}/kept")
    def list_kept(server_id: str, who: str = Depends(user)):
        s = settings_of(get_server(server_id))
        out = []
        for p in kept_dirs(s):
            stamp = p.name.rsplit("-", 2)
            when = dt.datetime.strptime(f"{stamp[-2]}-{stamp[-1]}", "%Y%m%d-%H%M%S").timestamp()
            out.append({"name": p.name, "at": when, "size": tree_size(p)})
        return out

    @app.delete("/api/servers/{server_id}/kept/{name}")
    def delete_kept(server_id: str, name: str, who: str = Depends(user)):
        s = settings_of(get_server(server_id))
        target = next((p for p in kept_dirs(s) if p.name == name), None)
        if target is None or not inside_root(str(target).replace("\\", "/"), cfg.servers_root):
            raise HTTPException(404, "No such kept folder")
        with operation(server_id, "cleanup") as reservation:
            users = folder_users(target)
            if users:
                raise HTTPException(409, f"{name} is now the world of {', '.join(sorted(set(users)))} - "
                                         "it can't be deleted from here")

            def work(progress):
                # Checked again here: something may have adopted it while the job queued.
                if folder_users(target):
                    raise RuntimeError(f"{name} is in use by a server now - nothing was deleted")
                progress(f"deleting {name}…")
                shutil.rmtree(target)
                db.log(server_id, who, "old world deleted", {"name": name})
                return f"deleted {name}"

            return start_job(server_id, "cleanup", work, who, reservation=reservation)

    # ---- packs ----------------------------------------------------------------------
    # ---- world building -------------------------------------------------------------
    from . import worlds
    import threading as world_threading
    world_cancels = {}

    class WorldAreaBody(BaseModel):
        dimension: str = Field('minecraft:overworld', max_length=160)
        x: float = Field(0, ge=-29999000, le=29999000)
        z: float = Field(0, ge=-29999000, le=29999000)
        radius: int = Field(200, ge=1, le=1000000)
        shape: Literal['square', 'circle'] = 'square'
        from_radius: Optional[int] = Field(None, ge=1, le=1000000)   # already built to this: build only the ring around it

    def world_dimension(body):
        try:
            return worlds.dimension(body.dimension)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.get('/api/servers/{server_id}/world')
    def get_world(server_id: str, who: str = Depends(user)):
        row = get_server(server_id)
        s = live_settings(row)
        folder = Path(s.data_path) / ('plugins' if s.type == 'PAPER' else 'mods')
        installed = any('chunky' in p.name.lower() for p in folder.glob('*.jar'))
        no = custom_server.unsupported(s.type, s.version)
        return {'dimensions': worlds.rows(db, server_id), 'supported': s.type != 'VANILLA' and 'chunky' not in no,
                'reason': no.get('chunky', ''),
                'tracking': worlds.tracking_supported(s.version), 'chunky': installed,
                'warning_pct': settings_of(row).world_warning_pct,
                'recovering': bool(db.get_meta('world_build:' + server_id))}

    @app.post('/api/servers/{server_id}/world/area')
    def manual_world(server_id: str, body: WorldAreaBody, who: str = Depends(user)):
        with operation(server_id, 'built area'):
            get_server(server_id)
            world_dimension(body)
            worlds.set_area(db, server_id, body.dimension, body.x, body.z, body.radius, body.shape)
            db.log(server_id, who, 'built area recorded', body.model_dump())
        return get_world(server_id, who)

    @app.post('/api/servers/{server_id}/world/detect')
    def detect_world(server_id: str, who: str = Depends(user)):
        with operation(server_id, 'detect built area'):
            s = live_settings(get_server(server_id))
            # LEVEL_NAME follows the same world folder convention as backups.
            level = s.extra_env.get('LEVEL', 'world')
            root = Path(s.data_path).resolve()
            target = (root / level).resolve()
            if target == root or not target.is_relative_to(root):
                raise HTTPException(409, 'World folder is outside the server data folder')
            detected = worlds.detect(target)
            for a in detected:
                worlds.set_area(db, server_id, a['dimension'], a['x'], a['z'], a['radius'], a['shape'], a['source'])
            db.log(server_id, who, 'built area detected', {'dimensions': len(detected), 'estimate': True})
        return get_world(server_id, who)

    @app.post('/api/servers/{server_id}/world/chunky')
    def add_chunky(server_id: str, who: str = Depends(user)):
        with operation(server_id, 'pack edit'):
            row = get_server(server_id)
            s = settings_of(row)
            if 'chunky' in custom_server.unsupported(s.type, s.version):
                raise HTTPException(409, custom_server.unsupported(s.type, s.version)['chunky'])
            if s.type == 'PAPER' and s.pack_source == 'none':
                try:
                    plugin, _ = mods.resolve('chunky', s.version, 'PAPER')
                except mods.ModError as e:
                    raise HTTPException(400, str(e)) from e
                extra = dict(s.extra_env)
                entries = [p for p in re.split(r'[,\s]+', extra.get('MODRINTH_PROJECTS', '')) if p]
                entries = [p for p in entries if p.split(':')[0] not in ('chunky', plugin.project_id)]
                extra['MODRINTH_PROJECTS'] = ','.join([*entries, f'{plugin.project_id}:{plugin.version_id}'])
                s2 = s.model_copy(update={'extra_env': extra})
                db.x('UPDATE servers SET settings=? WHERE id=?', (s2.model_dump_json(), server_id))
                db.log(server_id, who, 'Chunky plugin pinned', {'version': plugin.version_id})
                return {'ok': True, 'message': 'Chunky plugin pinned; press Apply'}
            if s.pack_source == 'none' and s.type in LOADER_ENV:
                try:
                    new, added = mods.add([], 'chunky', s.version, s.type)
                except mods.ModError as e:
                    raise HTTPException(400, str(e)) from e
                extra = dict(s.extra_env)
                entries = [p for p in re.split(r'[,\s]+', extra.get('MODRINTH_PROJECTS', '')) if p]
                identities = {v for m in new for v in (m.project_id, m.slug)}
                entries = [p for p in entries if p.split(':')[0] not in identities]
                entries += [f'{m.project_id}:{m.version_id}' for m in new if m.server != 'unsupported']
                extra['MODRINTH_PROJECTS'] = ','.join(entries)
                s2 = s.model_copy(update={'extra_env': extra})
                db.x('UPDATE servers SET settings=? WHERE id=?', (s2.model_dump_json(), server_id))
                db.log(server_id, who, 'Chunky pinned', {'added': added})
                return {'ok': True, 'message': 'Chunky pinned; press Apply'}
            if s.pack_source not in ('none', 'custom') or s.type not in LOADER_ENV:
                raise HTTPException(409, 'Published packs must include Chunky themselves; use their pack update process')
            try:
                new, added = mods.add(s.custom_mods, 'chunky', s.version, s.type)
            except mods.ModError as e:
                raise HTTPException(400, str(e)) from e
            s = s.model_copy(update={'pack_source': 'custom'})
            return save_mods(server_id, s, new, who, 'Chunky added', {'added': added})

    @app.post('/api/servers/{server_id}/world/build')
    def build_world(server_id: str, body: WorldAreaBody, who: str = Depends(user)):
        with operation(server_id, 'world build') as reservation:
            row = get_server(server_id)
            world_dimension(body)
            s = live_settings(row)
            if not row['applied'] or pending(row):
                raise HTTPException(409, 'Apply pending settings before building')
            if s.type == 'VANILLA':
                raise HTTPException(409, 'Vanilla does not support Chunky')
            if 'chunky' in custom_server.unsupported(s.type, s.version):
                raise HTTPException(409, custom_server.unsupported(s.type, s.version)['chunky'])
            if body.shape != 'square':
                raise HTTPException(400, 'World builds use a square radius')
            if not get_world(server_id, who)['chunky']:
                raise HTTPException(409, 'Chunky must be installed and applied first: open the World tab and press "Install Chunky and apply"')
            if abs(body.x) + body.radius > 29999984 or abs(body.z) + body.radius > 29999984:
                raise HTTPException(400, 'Build extends beyond Minecraft coordinates')
            if db.get_meta('world_build:' + server_id):
                raise HTTPException(409, 'Normal profile recovery is still pending; check job recovery')
            check_world_free(server_id, row)
            # Fresh, uncached list; unknown never means empty. A stopped (auto-slept) server has nobody on it
            # and is woken by the job; a running one must prove it is empty.
            if known_status(server_id)['state'] == 'running':
                players = rcon.parse_list(try_rcon(server_id, row, 'list', timeout=5) or '')
                if not players or players.get('online') != 0:
                    raise HTTPException(409, 'Build requires a server with no players; try again when empty')
            try:
                free = worlds.available_memory()
            except (OSError, RuntimeError) as e:
                raise HTTPException(409, 'Cannot check host MemAvailable; build refused') from e
            if free < worlds.memory_required(compose.container_limit_mb(s)):
                raise HTTPException(409, 'Not enough free host memory for the build plus 4 GiB reserve')
            normal = render_for(server_id, row, s)
            cancelled = world_threading.Event()
            world_cancels[server_id] = cancelled
            def work(progress):
                try:
                    # Recheck after the job reservation, and again after backup.
                    def backup(p):
                        wake_if_asleep(server_id, p)
                        result = run_backup(server_id, 'pre-build', p)
                        current = rcon.parse_list(try_rcon(server_id, row, 'list') or '')
                        if not current or current.get('online') != 0:
                            raise RuntimeError('Players joined before build; build refused')
                        if worlds.available_memory() < worlds.memory_required(compose.container_limit_mb(s)):
                            raise RuntimeError('Host memory fell below build reserve')
                        return result
                    return worlds.run_build(db=db, sid=server_id, area=body.model_dump(), normal=normal,
                        write=lambda doc: compose.write(cfg.stacks_dir, server_id, doc), docker=dk,
                        command=lambda cmd: try_rcon(server_id, row, cmd, timeout=120 if cmd == 'save-all flush' else 5),
                        backup=backup, cancelled=cancelled, progress=progress)
                finally:
                    world_cancels.pop(server_id, None)
            return start_job(server_id, 'world build', work, who, reservation=reservation)

    @app.post('/api/servers/{server_id}/world/cancel')
    def cancel_world(server_id: str, who: str = Depends(user)):
        get_server(server_id)
        flag = world_cancels.get(server_id)
        if flag is None:
            raise HTTPException(409, 'No world build is running')
        flag.set()
        db.log(server_id, who, 'world build cancel requested')
        return {'ok': True}

    def recovery_hold(sid: str, row: dict) -> Optional[str]:
        """Why an interrupted world build must NOT be put back to its normal profile right now, or None.
        Putting it back stops the game and recreates it. When Mudhut itself was restarted mid-build, the Chunky task
        keeps running inside the game, so stopping it throws the pre-generation away (Foundry, 2026-10-28) and
        disconnects anyone who joined. A stopped server has neither problem. Unknown never counts as empty or idle."""
        if known_status(sid)["state"] != "running":
            return None
        listing = rcon.parse_list(try_rcon(sid, row, "list", timeout=5) or "")
        if not listing or listing.get("online") is None:
            return "the server is running and its console is not answering, so Mudhut cannot tell whether anyone is on"
        if listing.get("online") != 0:
            n = listing.get("online")
            return f"{n} player{'s' if n != 1 else ''} online"
        progress_reply = try_rcon(sid, row, "chunky progress", timeout=5)
        if not progress_reply:
            return "Chunky is not answering, so Mudhut cannot tell whether it is still generating chunks"
        if not worlds.NO_TASKS.search(progress_reply):
            return "Chunky is still generating chunks"
        return None

    def recover_world_builds():
        """Put servers back on their normal profile after a world build was cut off (Mudhut restarted, job lost).
        A server that is running with players on it, or with Chunky still working, is left alone and reported on
        Health; this runs again every minute, so it is put back as soon as that is no longer true."""
        for marker in db.q("SELECT key,value FROM meta WHERE key LIKE 'world_build:%'"):
            sid = marker['key'].removeprefix('world_build:')
            if jobs.active(sid):
                continue
            hold_key = 'world_build_hold:' + sid
            try:
                try:
                    row = get_server(sid)
                except HTTPException:
                    row = None
                why = recovery_hold(sid, row) if row is not None else None
                if why:
                    old = json.loads(db.get_meta(hold_key) or '{}')
                    db.set_meta(hold_key, json.dumps({'why': why, 'at': old.get('at') if old.get('why') == why else time.time()}))
                    if old.get('why') != why:
                        db.log(sid, 'system', 'world build recovery waiting', {'why': why})
                        log.info('%s: normal profile after an interrupted world build is waiting: %s', sid, why)
                    continue
                with operation(sid, 'world build recovery'):
                    doc = json.loads(marker['value'])
                    try:
                        path = compose.write(cfg.stacks_dir, sid, doc)
                    finally:
                        dk.stop(sid)
                    dk.apply(path)
                    db.x('DELETE FROM meta WHERE key=?', (marker['key'],))
                    db.x('DELETE FROM meta WHERE key=?', (hold_key,))
                    db.log(sid, 'system', 'world build normal profile restored')
            except Exception:
                # Keep the marker and NORMAL compose; retry on next monitor pass.
                pass

    # ---- durable multi-dimension plans -----------------------------------------------
    from . import worldplans, dimensions as dimension_discovery
    plan_store = worldplans.Store(db)
    app.state.world_plans = plan_store
    schedule_lock = threading.RLock()

    class WorldPlanBody(BaseModel):
        targets: list[WorldAreaBody] = Field(min_length=0, max_length=32)

    class WorldScheduleBody(BaseModel):
        mode: Literal['once','daily','weekly'] = 'once'
        at: str = Field('', max_length=32)
        time: str = Field('02:00', pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
        weekday: int = Field(0, ge=0, le=6)
        end: Optional[str] = Field(None, pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
        guard: bool = True
        email_start: bool = False

    class ScheduleControl(BaseModel):
        enabled: bool

    def discovery_view(server_id):
        found=db.one('SELECT document,at FROM world_discovery WHERE server_id=?',(server_id,))
        if found:
            result=json.loads(found['document']);result['at']=found['at'];return result
        return {'dimensions':[],'notes':['Press Discover dimensions to check the running registry.'],'at':None}

    @app.get('/api/servers/{server_id}/world/estimate')
    def world_estimate(server_id: str, dimension: str, radius: int, who: str = Depends(user)):
        """What growing a built dimension to `radius` would involve: only the new ring, and roughly how long
        (from how fast earlier ring builds ran on this machine; unknown until there has been one)."""
        get_server(server_id)
        try:
            worlds.dimension(dimension)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        area = db.one('SELECT * FROM built_areas WHERE server_id=? AND dimension=?', (server_id, dimension))
        old = int(area['radius']) if area else 0
        if not 1 <= radius <= 1000000:
            raise HTTPException(400, 'Pick a size between 1 and 1,000,000 blocks')
        if radius <= old:
            return {'built': old, 'radius': radius, 'new_chunks': 0, 'seconds': 0, 'per_second': worlds.stored_rate(db, server_id),
                    'ring': False, 'note': 'Already built at least this far'}
        rate = worlds.stored_rate(db, server_id)
        chunks = worlds.ring_chunks(old, radius)
        return {'built': old, 'radius': radius, 'new_chunks': chunks, 'seconds': worlds.estimate_seconds(chunks, rate),
                'per_second': rate, 'ring': old > 0, 'note': ''}

    @app.get('/api/servers/{server_id}/world/plan')
    def plan_view(server_id: str, who: str = Depends(user)):
        get_server(server_id)
        return {**plan_store.view(server_id),'discovery':discovery_view(server_id),'timezone':mon.tz_name}

    @app.post('/api/servers/{server_id}/world/discover')
    def discover_dimensions(server_id: str, who: str = Depends(user)):
        with operation(server_id,'dimension discovery') as reservation:
            row=get_server(server_id);s=live_settings(row)
            if known_status(server_id)['state']!='running':
                raise HTTPException(409,'Start the server first. Mudhut confirms each dimension by asking the running server.')
            def discover(p):
                level=s.extra_env.get('LEVEL','world')
                candidates,notes=dimension_discovery.candidates(s.data_path,level,s.version,dk.logs_since(server_id,time.time()-86400))
                items=dimension_discovery.confirm(candidates,lambda cmd:try_rcon(server_id,row,cmd,timeout=5),p)
                db.x('INSERT INTO world_discovery(server_id,document,at) VALUES(?,?,?) ON CONFLICT(server_id) DO UPDATE SET document=excluded.document,at=excluded.at',
                     (server_id,json.dumps({'dimensions':items,'notes':notes}),time.time()))
                return f"Discovered {len(items)} candidates; {sum(d['confirmed'] for d in items)} confirmed"
            return start_job(server_id,'dimension discovery',discover,who,reservation)

    @app.put('/api/servers/{server_id}/world/plan')
    def save_plan(server_id: str, body: WorldPlanBody, who: str = Depends(user)):
        with operation(server_id,'world plan edit'):
            get_server(server_id)
            try:values=worldplans.targets([t.model_dump() for t in body.targets])
            except ValueError as e:raise HTTPException(400,str(e)) from e
            confirmed={d['dimension'] for d in discovery_view(server_id)['dimensions'] if d['confirmed']}
            if any(v['dimension'] not in confirmed for v in values):raise HTTPException(409,'Discover and confirm every dimension before adding it to a plan')
            plan_store.save(server_id,values)
            db.log(server_id,who,'world plan saved',{'targets':len(values)})
            # Editing an existing schedule's plan requires explicitly enabling/resaving it.
            db.x("UPDATE world_schedules SET enabled=0,last_result='Disabled: plan edited; review and re-enable' WHERE server_id=?",(server_id,))
        return plan_view(server_id,who)

    def plan_event(sid,state,message,*,email=True):
        message=message[:1500];now=time.time()
        db.log(sid,'scheduler','world plan '+state,{'message':message})
        db.x('INSERT INTO health_events(server_id,at,kind,severity,title,detail) VALUES(?,?,?,?,?,?)',
             (sid,now,'world-plan','warn' if state in ('skipped','missed','paused','failed') else 'info','World plan '+state+': '+message,'{}'))
        if not email or db.get_meta('alerts')!='1' or not mon.recipients():return
        key='world_plan_mail:'+sid+':'+state
        if state in ('skipped','failed') and now-float(db.get_meta(key) or 0)<6*3600:return
        try:
            mon.mail('[Mudhut] World plan '+state,message,emails.layout(title='World plan '+state,kicker='World build',preheader=message,body=emails.p(html.escape(message)),footer='Open Mudhut > World for details.'))
            db.set_meta(key,str(now))
        except Exception:db.log(sid,'system','world plan email failed')

    def wake_if_asleep(sid, progress):
        """Auto-sleep stops an empty server's container. Builds confirm dimensions and prove 'nobody is on'
        through the server console, so start it first and wait until it answers."""
        if known_status(sid)['state']=='running':return
        progress('The server is asleep - starting it first')
        dk.start(sid)
        row=get_server(sid)
        wait_for_start(dk, sid, progress, timeout=live_settings(row).start_timeout_minutes * 60)
        for _ in range(20):
            if rcon.parse_list(try_rcon(sid,row,'list',timeout=3) or '').get('online') is not None:return
            time.sleep(3)
        raise RuntimeError('The server started but is not answering console commands yet')

    def plan_preconditions(sid):
        row=get_server(sid);s=live_settings(row)
        if not row['applied'] or pending(row):raise HTTPException(409,'Apply pending settings before building')
        if s.type in ('VANILLA','CUSTOM') or not get_world(sid,'scheduler')['chunky']:raise HTTPException(409,'Chunky must be installed and applied first: open the World tab and press "Install Chunky and apply"')
        check_world_free(sid,row)
        # An auto-slept server is stopped, so nobody can be on it: the build job wakes it first.
        # A RUNNING server must prove it is empty - unknown never means empty.
        if known_status(sid)['state']=='running':
            players=rcon.parse_list(try_rcon(sid,row,'list',timeout=5) or '')
            if not players or players.get('online')!=0:raise HTTPException(409,'players online or player count unavailable')
        try:free=worlds.available_memory()
        except (OSError,RuntimeError) as e:raise HTTPException(409,'Cannot verify host MemAvailable') from e
        if free<worlds.memory_required(compose.container_limit_mb(s)):raise HTTPException(409,'low host memory')
        return row,s

    def start_plan(sid,who,*,deadline=None,guard=True,email_start=False):
        with operation(sid,'world plan') as reservation:
            doc=plan_store.get(sid)
            areas=[{**t,'resume':doc['progress'].get(t['dimension'],{}).get('state')=='partial'} for t in doc['targets'] if doc['progress'].get(t['dimension'],{}).get('state')!='done']
            if not areas:raise HTTPException(409,'No unfinished plan targets')
            row,s=plan_preconditions(sid)
            normal=render_for(sid,row,s)
            flag=threading.Event();world_cancels[sid]=flag
            run_id=db.insert('INSERT INTO world_plan_runs(server_id,started,state,message) VALUES(?,?,?,?)',(sid,time.time(),'running','Starting plan'))
            doc.update(state='running',message='Starting plan');plan_store.put(sid,doc)
            def work(progress):
                state='failed';message='Plan failed'
                try:
                    if email_start:plan_event(sid,'started','Building '+str(len(areas))+' dimensions')
                    def backup_once(p):
                        wake_if_asleep(sid,p)
                        plan_preconditions(sid)
                        run_backup(sid,'pre-build',p)
                        plan_preconditions(sid)
                        checked=dimension_discovery.confirm([{'dimension':t['dimension']} for t in areas],lambda cmd:try_rcon(sid,row,cmd),p)
                        if not all(d['confirmed'] for d in checked):raise RuntimeError('A target is not confirmed by the running server')
                    def host_guard():
                        try:return worldplans.guard_state(Path('/proc/meminfo').read_text(),Path('/proc/loadavg').read_text())
                        except OSError:return 'Host guard readings unavailable'
                    state=worlds.run_plan(db=db,sid=sid,areas=areas,normal=normal,
                        write=lambda d:compose.write(cfg.stacks_dir,sid,d),docker=dk,
                        command=lambda c:try_rcon(sid,row,c,timeout=120 if c=='save-all flush' else 5),backup=backup_once,
                        cancelled=flag,progress=progress,checkpoint=lambda *a:plan_store.checkpoint(sid,*a),
                        deadline=deadline,guard=host_guard if guard else None)
                    message={'complete':'All dimensions built and saved; normal profile restored','paused':'Window ended; saved chunks kept, normal profile restored',
                             'guard-paused':'Host guard pause limit reached; partial chunks saved, normal profile restored','cancelled':'Cancelled; finished dimensions kept, normal profile restored'}[state]
                    return message
                except Exception as e:
                    message=str(e);raise
                finally:
                    world_cancels.pop(sid,None)
                    current=plan_store.get(sid);current.update(state=state,message=message);plan_store.put(sid,current)
                    db.x('UPDATE world_plan_runs SET state=?,message=?,finished=? WHERE id=?',(state,message,time.time(),run_id))
                    db.x('UPDATE world_schedules SET running=0,last_result=?,last_run=? WHERE server_id=?',(state+': '+message,time.time(),sid))
                    if state=='complete':db.x('UPDATE world_schedules SET enabled=0 WHERE server_id=?',(sid,))
                    plan_event(sid,state,message)
            try:
                job=start_job(sid,'world plan',work,who,reservation)
                db.x('UPDATE world_plan_runs SET job_id=? WHERE id=?',(job['id'],run_id))
                return job
            except Exception:
                world_cancels.pop(sid,None)
                doc=plan_store.get(sid);doc.update(state='failed',message='Could not start the world plan job');plan_store.put(sid,doc)
                db.x("UPDATE world_plan_runs SET state='failed',message=?,finished=? WHERE id=?",(doc['message'],time.time(),run_id))
                raise

    @app.post('/api/servers/{server_id}/world/plan/run')
    def run_plan_now(server_id: str, who: str = Depends(user)):
        return start_plan(server_id,who)

    @app.post('/api/servers/{server_id}/world/schedule')
    def save_schedule(server_id: str, body: WorldScheduleBody, who: str = Depends(user)):
        with schedule_lock:
            with operation(server_id,'world schedule'):
                get_server(server_id)
                if not plan_store.get(server_id)['targets']:raise HTTPException(409,'Save a build plan first')
                spec=body.model_dump();zone=mon.tz_name
                try:next_run=worldplans.next_time(spec,zone,time.time())
                except (ValueError,OverflowError) as e:raise HTTPException(400,'Invalid local schedule date/time') from e
                if spec['mode']=='once' and next_run<=time.time():raise HTTPException(400,'Choose a future local time')
                db.x('INSERT INTO world_schedules(server_id,spec,zone,next_run) VALUES(?,?,?,?) ON CONFLICT(server_id) DO UPDATE SET spec=excluded.spec,zone=excluded.zone,next_run=excluded.next_run,retry_at=0,enabled=1,running=0,last_result=?',
                     (server_id,json.dumps(spec),zone,next_run,'Schedule saved'))
                db.log(server_id,who,'world schedule saved',{'next_run':next_run,'zone':zone})
            return plan_view(server_id,who)


    @app.put('/api/servers/{server_id}/world/schedule')
    def control_schedule(server_id: str, body: ScheduleControl, who: str = Depends(user)):
        with schedule_lock:
            get_server(server_id)
            stored=db.one('SELECT next_run,running FROM world_schedules WHERE server_id=?',(server_id,))
            if body.enabled and not plan_store.get(server_id)['targets']:
                raise HTTPException(409,'Save a nonempty plan before enabling its schedule')
            if body.enabled and stored and stored['next_run'] is None:
                raise HTTPException(409,'Save a new future schedule to continue this one-off plan')
            db.x('UPDATE world_schedules SET enabled=? WHERE server_id=?',(int(body.enabled),server_id))
            if not body.enabled and server_id in world_cancels:world_cancels[server_id].set()
            return plan_view(server_id,who)

    @app.delete('/api/servers/{server_id}/world/schedule')
    def delete_schedule(server_id: str, who: str = Depends(user)):
        with schedule_lock:
            get_server(server_id)
            db.x('DELETE FROM world_schedules WHERE server_id=?',(server_id,))
            if server_id in world_cancels:world_cancels[server_id].set()
            return {'ok':True}


    def world_plan_tick(now=None):
        now=now or time.time()
        with schedule_lock:
            for r in db.q('SELECT * FROM world_schedules WHERE enabled=1 AND running=0 AND next_run<=? AND retry_at<=?',(now,now)):
                sid=r['server_id'];spec=json.loads(r['spec']);end=worldplans.window_end(spec,r['zone'],r['next_run'])
                doc=plan_store.get(sid)
                if doc['targets'] and all(doc['progress'].get(t['dimension'],{}).get('state')=='done' for t in doc['targets']):
                    db.x("UPDATE world_schedules SET enabled=0,last_result='complete: all targets already finished' WHERE server_id=?",(sid,));continue
                cutoff=end or r['next_run']+86400
                def advance():
                    next_run=worldplans.next_time(spec,r['zone'],max(now,r['next_run'])+1) if spec['mode']!='once' else None
                    db.x('UPDATE world_schedules SET next_run=?,enabled=?,retry_at=0 WHERE server_id=?',(next_run,int(next_run is not None),sid))
                if now>=cutoff:
                    db.x("UPDATE world_schedules SET last_result='missed: start window elapsed',last_run=? WHERE server_id=?",(now,sid))
                    plan_event(sid,'missed','Scheduled start window elapsed while Mudhut was unavailable or waiting')
                    advance();continue
                # Atomic claim before any asynchronous work; protects overlapping ticks.
                if not db.x('UPDATE world_schedules SET running=1 WHERE server_id=? AND running=0 AND enabled=1 AND next_run=?',(sid,r['next_run'])):continue
                try:
                    start_plan(sid,'scheduler',deadline=end,guard=spec['guard'],email_start=spec['email_start'])
                    advance()
                    if plan_store.get(sid)['state']=='complete':db.x('UPDATE world_schedules SET enabled=0 WHERE server_id=?',(sid,))
                except Exception as e:
                    message=str(e.detail) if isinstance(e,HTTPException) else str(e)
                    db.x('UPDATE world_schedules SET running=0,retry_at=?,last_result=?,last_run=? WHERE server_id=?',(now+180,'skipped: '+message,now,sid))
                    plan_event(sid,'skipped',message+'; retry in three minutes within the start window')
    app.state.world_plan_tick=world_plan_tick
    app.state.start_world_plan=start_plan
    app.state.recover_world_builds=recover_world_builds
    # Recovery never declares a partial dimension complete. Normal marker recovery runs below.
    for run in db.q("SELECT * FROM world_plan_runs WHERE state='running'"):
        sid=run['server_id'];doc=plan_store.get(sid)
        for v in doc['progress'].values():
            if v.get('state')=='running':v['state']='partial'
        doc.update(state='paused',message='Mudhut restarted; normal profile recovery required before resuming')
        plan_store.put(sid,doc)
        db.x("UPDATE world_plan_runs SET state='interrupted',message=?,finished=? WHERE id=?",(doc['message'],time.time(),run['id']))
    db.x("UPDATE world_schedules SET running=0,last_result='interrupted: normal recovery before retry' WHERE running=1")

    # ---- build your own pack ---------------------------------------------------------
    def save_mods(server_id: str, s: ServerSettings, new: list[CustomMod], who: str, action: str, detail: dict) -> dict:
        new = mods.reconcile(new, s.version, s.type, cache=cfg.data_dir / 'mod-metadata',
                             local=Path(s.data_path) / 'mods', download=True,
                             fetch=app.state.mod_download, loader_version=s.loader_version)
        previous = {m.project_id:m for m in s.custom_mods}
        detail = {**detail, 'dependency_updates':[
            {'title':m.title,'from':previous[m.project_id].version_number,'to':m.version_number}
            for m in new if m.project_id in previous and previous[m.project_id].version_id != m.version_id]}
        s2 = ServerSettings.model_validate({**json.loads(s.model_dump_json()), "custom_mods": [m.model_dump() for m in new]})
        db.x("UPDATE servers SET settings=? WHERE id=?", (s2.model_dump_json(), server_id))
        db.log(server_id, who, action, detail)
        return pack_view(server_id)

    def adopt_hint(s: ServerSettings) -> dict:
        """Whether 'Use the mods already on this server' applies, and how many jars it would look at (names only)."""
        why = adopt.blocker(s)
        # the count is only shown on an empty pack, so no folder listing on every pack edit otherwise
        return {"available": not why, "reason": why, "jars": adopt.count_jars(s) if not why and not s.custom_mods else 0}

    def pack_view(server_id: str) -> dict:
        row = get_server(server_id)
        s = settings_of(row)
        live = live_settings(row)
        return {"manual": [{"title":m.title,"filename":m.filename,"url":m.manual_url,"file_id":m.cf_file_id,
                            "server":m.server,"client":m.client} for m in s.custom_mods if m.download_blocked],
                "mods": [m.model_dump() for m in s.custom_mods], "minecraft": s.version, "type": s.type,
                "problems": mods.problems(s.custom_mods, s.version, s.type, s.loader_version, Path(s.data_path) / 'mods') if s.custom_mods else [],
                "changed": json.dumps([m.model_dump() for m in s.custom_mods], sort_keys=True)
                != json.dumps([m.model_dump() for m in live.custom_mods], sort_keys=True) if row["applied"] else True,
                "stale": [p.name for p in custom_pack.stale_mods(s)],
                "checks": packcheck.check(s.custom_mods, s.type),
                "unmanaged": s.unmanaged_jars,
                "adopt": adopt_hint(s),
                "join": join_info(live, server_id) if live.pack_source == "custom" and live.pack_snapshot else None}

    def custom_settings(server_id: str) -> ServerSettings:
        s = settings_of(get_server(server_id))
        if s.pack_source != "custom":
            raise HTTPException(409, "Choose 'Build my own' in the Modpack tab first")
        if s.type not in LOADER_ENV:
            raise HTTPException(409, "Set the server type to Fabric, Quilt, NeoForge or Forge in Settings first")
        if not s.version or s.version.upper() == "LATEST":
            raise HTTPException(409, "Pick a Minecraft version in Settings first - mods are made for one version")
        return s

    class ModAddBody(BaseModel):
        source: Literal['modrinth', 'curseforge'] = 'modrinth'
        file_id: str = Field('', pattern=r'^(?:[0-9]{1,12})?$')
        version_id: str = Field('', pattern=r'^(?:[A-Za-z0-9]{6,12})?$')      # Modrinth: add this exact version
        project: str = Field(min_length=2, max_length=100, pattern=r"^[A-Za-z0-9._-]+$")
        allow_duplicates: bool = False      # added after the "already in the pack from the other site" warning

    class ModSideBody(BaseModel):
        """Exactly one of the two: players only (not on the server) or server only (not in what players download)."""
        client_only: Optional[bool] = None
        server_only: Optional[bool] = None

        @model_validator(mode="after")
        def _one(self):
            if (self.client_only is None) == (self.server_only is None):
                raise ValueError("Send client_only or server_only, not both")
            return self

    class ModVersionBody(BaseModel):
        version_id: str = Field(pattern=r'^(?:[A-Za-z0-9]{6,12}|[0-9]{1,12})$')   # Modrinth version id, or CurseForge file id

    class ModPinBody(BaseModel):
        pinned: bool

    @app.get("/api/servers/{server_id}/pack")
    def get_pack(server_id: str, who: str = Depends(user)):
        return pack_view(server_id)

    @app.post("/api/servers/{server_id}/pack/rebuild")
    def rebuild_player_pack(server_id: str, who: str = Depends(user)):
        """Make the player download again. No restart: the server's own files are untouched, only the copy players
        fetch. Used after Mudhut changes how packs are written, and for players-only mods (shaders, minimaps)."""
        row = get_server(server_id)
        s = settings_of(row)
        if s.pack_source != "custom" or not row["applied"]:
            raise HTTPException(409, "Only a server running its own mod list, and already applied, has a player pack to rebuild")
        live = live_settings(row)
        # What the server runs must be unchanged: mods that are players-only (shaders, minimaps) can join the
        # download without touching the server, anything else needs Apply (which restarts it).
        # (which files the server loads - bookkeeping such as "needed by" may change when a client-only mod is added)
        on_server = lambda mods: sorted((m.project_id, m.version_id, m.filename, m.sha1, m.url) for m in mods if m.server != "unsupported")
        if on_server(s.custom_mods) != on_server(live.custom_mods):
            raise HTTPException(409, "The mod list has changes for the server waiting - press Apply, which makes the player pack too")
        try:
            identity = custom_pack.build(s, cfg.data_dir / "pack-snapshots")
        except (ValueError, requests.RequestException, OSError) as e:
            raise HTTPException(502, f"Could not make the player pack: {e}") from e
        db.x("UPDATE servers SET settings=? WHERE id=?", (s.model_copy(update={"pack_snapshot": identity}).model_dump_json(), server_id))
        db.x("UPDATE servers SET applied=? WHERE id=?", (live.model_copy(update={"custom_mods": s.custom_mods, "pack_snapshot": identity}).model_dump_json(), server_id))
        db.log(server_id, who, "player pack rebuilt", {"snapshot": identity[:12]})
        return pack_view(server_id)

    @app.get("/api/servers/{server_id}/pack/search")
    def pack_mod_search(server_id: str, q: str, source: Literal['modrinth','curseforge'] = 'modrinth', who: str = Depends(user)):
        s = custom_settings(server_id)
        try:
            hits = (cfmods.search(q[:100], s.version, s.type, db.get_meta('cf_api_key')) if source == 'curseforge'
                    else mods.search(q[:100], s.version, s.type))
        except (mods.ModError, packs.PackError) as e:
            raise HTTPException(502, str(e)) from e
        have = {m.project_id for m in s.custom_mods}
        # The same mod from the other site has another id: say so before anyone adds it twice.
        other = {mods._same_name(m.title): m for m in s.custom_mods if m.source != source}
        def also(h):
            m = other.get(mods._same_name(h.get("title", "")))
            return f"{m.title} from {mods.SITE.get(m.source, m.source)}" if m else ""
        return [{**h, "added": ("cf-" + h["id"] if source == "curseforge" else h["id"]) in have, "in_pack_as": also(h)}
                for h in hits]

    # ---- optional extras for players (extras.py): shaders, resource packs, client-side mods -------------
    class ExtraBody(BaseModel):
        project: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{1,99}$")          # a Modrinth id or its slug
        kind: Literal["mod", "resourcepack", "shader"]
        note: str = Field("", max_length=160)
        recommended: bool = False

    class ExtraEdit(BaseModel):
        note: str = Field("", max_length=160)
        recommended: bool = False

    @app.get("/api/servers/{server_id}/suggestions")
    def pack_suggestions(server_id: str, who: str = Depends(user)):
        """Well-known mods to add in one click for this server's loader, and which of them are already in."""
        s = custom_settings(server_id)
        in_pack = {m.slug for m in s.custom_mods}
        offered = {x.slug for x in extras.load(db, server_id)}
        out = suggestions.for_loader(s.type)
        return {"extras": [{**x, "added": x["slug"] in in_pack or x["slug"] in offered} for x in out["extras"]],
                "mining": suggestions.with_fit(s, [{**x, "added": x["slug"] in in_pack} for x in out["mining"]])}

    @app.get("/api/servers/{server_id}/extras")
    def extras_list(server_id: str, who: str = Depends(user)):
        get_server(server_id)
        return {"extras": [extras.view(x) for x in extras.load(db, server_id)], "max": extras.MAX_EXTRAS}

    @app.get("/api/servers/{server_id}/extras/search")
    def extras_search(server_id: str, q: str, kind: Literal["mod", "resourcepack", "shader"] = "mod", who: str = Depends(user)):
        s = custom_settings(server_id)
        try:
            hits = extras.search(q, kind, s.version, s.type)
        except mods.ModError as e:
            raise HTTPException(502, str(e)) from e
        have = {x.id for x in extras.load(db, server_id)} | {m.project_id for m in s.custom_mods}
        return [{**h, "added": h["id"] in have} for h in hits]

    @app.post("/api/servers/{server_id}/extras")
    def extras_add(server_id: str, body: ExtraBody, who: str = Depends(user)):
        s = custom_settings(server_id)
        try:
            new = extras.resolve(body.project, body.kind, s.version, s.type, s.custom_mods)
            items = extras.add(extras.load(db, server_id), new, body.note, body.recommended)
        except extras.ExtraError as e:
            raise HTTPException(409, str(e)) from e
        except mods.ModError as e:
            raise HTTPException(502, str(e)) from e
        except ValidationError as e:
            raise HTTPException(409, "That one cannot be offered as an extra: " + ("it needs too many other files" if "files" in str(e) and "at most" in str(e)
                                                                             else "one of its files has an unusual name or address")) from e
        extras.save(db, server_id, items)
        db.log(server_id, who, "extra added", {"extra": new.title, "kind": new.kind})
        return {"extras": [extras.view(x) for x in items], "added": new.title}

    @app.put("/api/servers/{server_id}/extras/{project}")
    def extras_edit(server_id: str, project: str, body: ExtraEdit, who: str = Depends(user)):
        get_server(server_id)
        items = extras.load(db, server_id)
        if not any(x.id == project for x in items):
            raise HTTPException(404, "That extra is not offered")
        items = [x.model_copy(update={"note": body.note.strip()[:160], "recommended": body.recommended}) if x.id == project else x for x in items]
        extras.save(db, server_id, items)
        return {"extras": [extras.view(x) for x in items], "max": extras.MAX_EXTRAS}

    @app.delete("/api/servers/{server_id}/extras/{project}")
    def extras_remove(server_id: str, project: str, who: str = Depends(user)):
        get_server(server_id)
        items = extras.load(db, server_id)
        gone = next((x for x in items if x.id == project), None)
        if gone is None:
            raise HTTPException(404, "That extra is not offered")
        extras.save(db, server_id, [x for x in items if x.id != project])
        db.log(server_id, who, "extra removed", {"extra": gone.title})
        return {"extras": [extras.view(x) for x in items if x.id != project], "max": extras.MAX_EXTRAS}

    mrpack_cache: dict[tuple, bytes] = {}                      # a download is a few KB and the same ticks give the same bytes

    @app.get("/api/play/{server_id}/custom.mrpack")
    def custom_mrpack(server_id: str, x: str = ""):
        """The server's pack plus the extras this player ticked, as one .mrpack. Public like the pack files: it holds
        only what those already do plus public Modrinth addresses."""
        row = get_server(server_id)
        live = live_settings(row)
        if live.pack_source != "custom" or not live.pack_snapshot:
            raise HTTPException(404, "This server has no pack to customise")
        ids = [i for i in x.split(",") if i]
        if len(ids) > extras.MAX_EXTRAS or not all(extras.ID_RE.match(i) for i in ids):
            raise HTTPException(400, "Those extras are not valid")
        try:
            picked = extras.chosen(extras_offered(server_id, row, live), ids)
        except extras.ExtraError as e:
            raise HTTPException(404, str(e)) from e
        path = cfg.data_dir / "pack-snapshots" / live.pack_snapshot / custom_pack.mrpack_name(live)
        if not path.is_file():
            raise HTTPException(404, "The pack file is not ready yet")
        key = (live.pack_snapshot, tuple(x.id for x in picked), tuple(f.sha1 for x in picked for f in x.files))
        data = mrpack_cache.get(key)
        if data is None:
            data = extras.extend_mrpack(path.read_bytes(), picked)
            if len(mrpack_cache) >= 64:
                mrpack_cache.pop(next(iter(mrpack_cache)))
            mrpack_cache[key] = data
        stem = custom_pack.file_stem((live.pack_label or live.name) + (" extras" if picked else ""))
        return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{stem}.mrpack"'})

    @app.get('/api/servers/{server_id}/pack/curseforge/{project}/files')
    def cf_mod_files(server_id: str, project: str, who: str = Depends(user)):
        s = custom_settings(server_id)
        try:
            files = cfmods.files(project, s.version, s.type, db.get_meta('cf_api_key'))
        except (mods.ModError, packs.PackError) as e:
            raise HTTPException(502, str(e)) from e
        return [{'id':str(f['id']), 'name':f.get('displayName') or f['fileName'],
                 'channel':{1:'release',2:'beta',3:'alpha'}.get(f.get('releaseType'),'release'),
                 'blocked':not bool(f.get('downloadUrl'))} for f in files]

    @app.post("/api/servers/{server_id}/pack/mods")
    def pack_add(server_id: str, body: ModAddBody, who: str = Depends(user)):
        with operation(server_id, "pack edit"):
            s = custom_settings(server_id)
            try:
                if body.source == 'curseforge':
                    new, added = cfmods.add(s.custom_mods, body.project, s.version, s.type, db.get_meta('cf_api_key'), body.file_id)
                else:
                    new, added = mods.add(s.custom_mods, body.project, s.version, s.type, version_id=body.version_id)
            except (mods.ModError, packs.PackError) as e:
                raise HTTPException(400, str(e)) from e
            if not added:
                raise HTTPException(409, "That mod is already in the pack")
            dups = mods.cross_site_duplicates(s.custom_mods, new)
            if dups and not body.allow_duplicates:
                raise HTTPException(409, {"kind": "duplicate", "duplicates": dups,
                                          "message": mods.duplicate_message(dups, added[0])})
            detail = {"added": added}
            if dups:
                detail["added_despite_duplicate"] = dups
            if body.version_id or body.file_id:
                detail["chosen"] = body.version_id or body.file_id
            return {**save_mods(server_id, s, new, who, "mods added", detail), "added": added}

    def version_plan(s: ServerSettings, project: str, version_id: str, source: str) -> tuple[list[CustomMod], list[str], Optional[CustomMod]]:
        """The pack as it would be with `project` on this exact version: (new list, dependencies added, mod before
        or None when the mod is new - it is then the first one added, at index len(s.custom_mods)).
        Nothing is saved. Works for a mod already in the pack (change) or not yet (add)."""
        have = next((m for m in s.custom_mods if project in (m.project_id, m.slug, m.project_id.removeprefix("cf-"))), None)
        key = db.get_meta('cf_api_key')
        if have and have.source == "curseforge" or (not have and source == "curseforge"):
            if not re.fullmatch(r"[0-9]{1,12}", version_id):
                raise HTTPException(400, "CurseForge files are chosen by their numeric file id")
            if have:
                new, added = cfmods.change_file(s.custom_mods, have.project_id, version_id, s.version, s.type, key)
            else:
                new, added = cfmods.add(s.custom_mods, project, s.version, s.type, key, version_id)
                added = added[1:]
        else:
            if not re.fullmatch(r"[A-Za-z0-9]{6,12}", version_id):
                raise HTTPException(400, "bad version id")
            if have:
                new, added = mods.change_version(s.custom_mods, have.project_id, version_id, s.version, s.type)
            else:
                new, added = mods.add(s.custom_mods, project, s.version, s.type, version_id=version_id)
                added = added[1:]
        return new, added, have

    @app.get("/api/servers/{server_id}/pack/mods/{project}/versions")
    def pack_mod_versions(server_id: str, project: str, source: Literal['modrinth', 'curseforge'] = 'modrinth',
                          who: str = Depends(user)):
        """Every file of a mod that fits this server, newest first, with its channel, so one can be chosen."""
        s = custom_settings(server_id)
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", project):
            raise HTTPException(400, "bad project")
        have = next((m for m in s.custom_mods if project in (m.project_id, m.slug, m.project_id.removeprefix("cf-"))), None)
        if have:
            source = have.source
        try:
            vers = (cfmods.versions_of(project, s.version, s.type, db.get_meta('cf_api_key')) if source == 'curseforge'
                    else mods.versions_of(project, s.version, s.type))
        except (mods.ModError, packs.PackError) as e:
            raise HTTPException(502, str(e)) from e
        cur = (have.cf_file_id and str(have.cf_file_id) if have and have.source == 'curseforge' else have.version_id if have else '')
        return {"source": source, "in_pack": bool(have), "current": cur, "pinned": bool(have and have.pinned),
                "minecraft": s.version, "versions": [{**v, "current": v["id"] == cur} for v in vers[:150]]}

    @app.get("/api/servers/{server_id}/pack/mods/{project}/preview")
    def pack_mod_preview(server_id: str, project: str, version: str, source: Literal['modrinth', 'curseforge'] = 'modrinth',
                         who: str = Depends(user)):
        """What choosing this version would add or drop, without changing anything."""
        s = custom_settings(server_id)
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", project):
            raise HTTPException(400, "bad project")
        try:
            new, added, have = version_plan(s, project, version, source)
        except (mods.ModError, packs.PackError) as e:
            raise HTTPException(400, str(e)) from e
        before = {m.project_id for m in s.custom_mods}
        after = {m.project_id: m for m in new}
        picked = next(m for m in new if m.project_id == have.project_id) if have else new[len(s.custom_mods)]
        dups = mods.cross_site_duplicates(s.custom_mods, new)
        return {"title": picked.title, "version_number": picked.version_number, "channel": picked.channel,
                "added": added, "removed": [m.title for m in s.custom_mods if m.project_id not in after],
                "dependencies_before": len(before), "duplicates": dups,
                "duplicate_message": mods.duplicate_message(dups, picked.title) if dups else ""}

    @app.post("/api/servers/{server_id}/pack/mods/{project_id}/version")
    def pack_mod_version(server_id: str, project_id: str, body: ModVersionBody, who: str = Depends(user)):
        """Move one mod to an exact version (any channel) and keep it there: updates won't move it."""
        with operation(server_id, "pack edit"):
            s = custom_settings(server_id)
            if not any(project_id in (m.project_id, m.slug) for m in s.custom_mods):
                raise HTTPException(404, "That mod isn't in the pack")
            try:
                new, added, old = version_plan(s, project_id, body.version_id, "modrinth")
            except (mods.ModError, packs.PackError) as e:
                raise HTTPException(400, str(e)) from e
            now = next(m for m in new if m.project_id == old.project_id)
            gone = [m.title for m in s.custom_mods if m.project_id not in {x.project_id for x in new}]
            detail = {"mod": old.title, "from": old.version_number, "to": now.version_number, "channel": now.channel,
                      "added": added, "removed": gone}
            return {**save_mods(server_id, s, new, who, "mod version changed", detail), "added": added, "removed": gone}

    @app.post("/api/servers/{server_id}/pack/mods/{project_id}/pin")
    def pack_mod_pin(server_id: str, project_id: str, body: ModPinBody, who: str = Depends(user)):
        """Keep a mod on the version it has now (updates skip it) - or let updates move it again."""
        with operation(server_id, "pack edit"):
            s = custom_settings(server_id)
            try:
                new = mods.set_pinned(s.custom_mods, project_id, body.pinned)
            except mods.ModError as e:
                raise HTTPException(404, str(e)) from e
            title = next(m.title for m in s.custom_mods if project_id in (m.project_id, m.slug))
            return save_mods(server_id, s, new, who, "mod pin changed", {"mod": title, "pinned": body.pinned})

    @app.delete("/api/servers/{server_id}/pack/mods/{project_id}")
    def pack_remove(server_id: str, project_id: str, who: str = Depends(user)):
        with operation(server_id, "pack edit"):
            s = custom_settings(server_id)
            try:
                new, gone = mods.remove(s.custom_mods, project_id)
            except mods.ModError as e:
                raise HTTPException(409, str(e)) from e
            return {**save_mods(server_id, s, new, who, "mods removed", {"removed": gone}), "removed": gone}

    @app.post("/api/servers/{server_id}/pack/mods/{project_id}/side")
    def pack_side(server_id: str, project_id: str, body: ModSideBody, who: str = Depends(user)):
        """Players only (minimaps, shaders) or server only (Chunky, other server tools): a mod can be either, never both."""
        with operation(server_id, "pack edit"):
            s = custom_settings(server_id)
            target = next((m for m in s.custom_mods if m.project_id == project_id), None)
            if target is None:
                raise HTTPException(404, "That mod isn't in the pack")
            if body.server_only is not None:
                if body.server_only and target.server == "unsupported":
                    raise HTTPException(409, f"{target.title} is players-only; it cannot also be server-only. Untick that first.")
                change = {"client": "unsupported" if body.server_only else ("required" if target.client == "unsupported" else target.client)}
                what = {"mod": target.title, "server_only": body.server_only}
            else:
                if body.client_only and target.client == "unsupported":
                    raise HTTPException(409, f"{target.title} is server-only; it cannot also be players-only. Untick that first.")
                change = {"server": "unsupported" if body.client_only else ("required" if target.server == "unsupported" else target.server)}
                what = {"mod": target.title, "client_only": body.client_only}
            new = [m.model_copy(update=change) if m.project_id == project_id else m for m in s.custom_mods]
            return save_mods(server_id, s, new, who, "mod side changed", what)

    def update_plan(s: ServerSettings) -> dict:
        """What 'Update all mods' would do, worked out without saving anything (it may fetch files into the cache)."""
        try:
            new, report = mods.update_all([m for m in s.custom_mods if m.source == 'modrinth'], s.version, s.type)
            if any(m.source == 'curseforge' for m in s.custom_mods):
                new, cf_report = cfmods.update_all(new + [m for m in s.custom_mods if m.source == 'curseforge'], s.version, s.type, db.get_meta('cf_api_key'))
                report += cf_report
        except (mods.ModError, packs.PackError) as e:
            raise HTTPException(502, str(e)) from e
        new = mods.reconcile(new, s.version, s.type, cache=cfg.data_dir / 'mod-metadata',
            local=Path(s.data_path) / 'mods', download=True, fetch=app.state.mod_download,
            loader_version=s.loader_version)
        old = {m.project_id:m for m in s.custom_mods}
        report = [r for r in report if r.get('error')] + [
            {'title':m.title,'from':old[m.project_id].version_number,'to':m.version_number,'error':None}
            for m in new if m.project_id in old and old[m.project_id].version_id != m.version_id]
        kept = {m.project_id for m in new}
        return {"new": new, "report": report,
                "changes": [{"title": m.title, "from": old[m.project_id].version_number, "to": m.version_number,
                             "channel": m.channel, "auto": m.auto}
                            for m in new if m.project_id in old and old[m.project_id].version_id != m.version_id],
                "added": [{"title": m.title, "version": m.version_number, "auto": m.auto} for m in new if m.project_id not in old],
                "removed": [{"title": m.title, "version": m.version_number} for m in s.custom_mods if m.project_id not in kept],
                "errors": [{"title": r["title"], "error": r["error"]} for r in report if r.get("error")],
                "pinned": [m.title for m in new if m.pinned],
                "digest": hashlib.sha1(json.dumps(sorted((m.project_id, m.version_id) for m in new)).encode()).hexdigest()[:16]}

    @app.get("/api/servers/{server_id}/pack/update/preview")
    def pack_update_preview(server_id: str, who: str = Depends(user)):
        """The mods an update would change, what it would add or drop, and what it would leave alone. Saves nothing."""
        with operation(server_id, "pack edit"):               # it fetches files into the cache, so it waits its turn like the update
            s = custom_settings(server_id)
            plan = update_plan(s)
            return {k: v for k, v in plan.items() if k not in ("new", "report")} | {"mods": len(s.custom_mods)}

    class PackUpdateBody(BaseModel):
        digest: str = Field("", pattern=r"^(?:[a-f0-9]{16})?$")        # from the preview: refuse if the answer changed since

    @app.post("/api/servers/{server_id}/pack/update")
    def pack_update(server_id: str, body: Optional[PackUpdateBody] = None, who: str = Depends(user)):
        with operation(server_id, "pack edit"):
            s = custom_settings(server_id)
            plan = update_plan(s)
            if body and body.digest and body.digest != plan["digest"]:
                raise HTTPException(409, "The newest versions changed since you looked. Look again, then update.")
            new, report = plan["new"], plan["report"]
            moved = [r for r in report if r["to"]]
            changed = [m.model_dump() for m in new] != [m.model_dump() for m in s.custom_mods]
            out = save_mods(server_id, s, new, who, "mods updated", {"updated": moved}) if changed else pack_view(server_id)
            return {**out, "report": report, "kept": [m.title for m in new if m.pinned]}

    # ---- use the mods already on the server (adopt.py) --------------------------------
    class AdoptBody(BaseModel):
        digest: str = Field(pattern=r"^[a-f0-9]{32}$")        # from the preview: refuse if the folder changed since

    def adopt_scan(s: ServerSettings) -> dict:
        return adopt.scan(s, cf_key=db.get_meta("cf_api_key") or "")

    @app.get("/api/servers/{server_id}/pack/adopt/preview")
    def pack_adopt_preview(server_id: str, who: str = Depends(user)):
        """What is in the server's mods folder and which of it Mudhut recognises. Reads and hashes; changes nothing."""
        s = settings_of(get_server(server_id))
        why = adopt.blocker(s)
        if why:
            return {"available": False, "reason": why, "found": 0, "recognised": 0, "unrecognised": 0}
        try:
            return adopt.view(adopt_scan(s))
        except adopt.AdoptError as e:
            return {"available": True, "checked": False, "found": len(adopt.jar_names(s)), "recognised": 0, "unrecognised": 0,
                    "error": f"Can't check these right now ({e}). Nothing was changed - try again in a minute.",
                    "mods": [], "left_alone": adopt.jar_names(s), "also_needed": [], "notes": [], "digest": ""}

    @app.post("/api/servers/{server_id}/pack/adopt")
    def pack_adopt(server_id: str, body: AdoptBody, who: str = Depends(user)):
        """Add the recognised jars to the pack, each pinned to the exact file found. No restart: the change waits for Apply."""
        s = settings_of(get_server(server_id))
        why = adopt.blocker(s)
        if why:
            raise HTTPException(409, why)
        try:
            plan = adopt_scan(s)               # the slow part (hashing, lookups) is done before the server's edit lock is taken
        except adopt.AdoptError as e:
            raise HTTPException(502, f"Can't check the mods right now ({e}). Nothing was changed.") from e
        if adopt.digest(plan) != body.digest:
            raise HTTPException(409, "The mods folder changed since you looked. Look again, then adopt.")
        if not plan["adopted"]:
            raise HTTPException(409, "There is nothing to adopt: none of the jars was recognised.")
        with operation(server_id, "pack edit"):
            now = settings_of(get_server(server_id))
            if now.custom_mods != s.custom_mods or now.pack_source != s.pack_source or adopt.changed_since(plan):
                raise HTTPException(409, "The pack or the mods folder changed while checking. Look again, then adopt.")
            s2, new = adopt.build_settings(now, plan)
            before = {m.project_id for m in s2.custom_mods}
            out = save_mods(server_id, s2, s2.custom_mods, who, "mods adopted",
                            {"adopted": [{"mod": m.title, "version": m.version_number, "source": m.source, "file": a["item"]["name"]}
                                         for a, m in zip(plan["adopted"], new)],
                             "left_alone": [x["name"] for x in plan["left"]], "switched_to_own_pack": s.pack_source == "none"})
            return {**out, "adopted": [m.title for m in new], "left_alone": [x["name"] for x in plan["left"]],
                    "added_by_dependency_check": [m["title"] for m in out["mods"] if m["project_id"] not in before]}

    @app.get("/api/packs/search")
    def pack_search(source: str, q: str, who: str = Depends(user)):
        try:
            if source == "modrinth":
                return packs.modrinth_search(q)
            if source == "curseforge":
                return packs.curseforge_search(q, db.get_meta("cf_api_key"))
        except packs.PackError as e:
            raise HTTPException(502, str(e)) from e
        raise HTTPException(400, "source must be modrinth or curseforge")

    @app.get("/api/packs/versions")
    def pack_versions(source: str, project: str, who: str = Depends(user)):
        if not re.fullmatch(r"[A-Za-z0-9._-]+", project):
            raise HTTPException(400, "bad project")
        try:
            if source == "modrinth":
                return packs.modrinth_versions(project)
            if source == "curseforge":
                return packs.curseforge_versions(project, db.get_meta("cf_api_key"))
        except packs.PackError as e:
            raise HTTPException(502, str(e)) from e
        raise HTTPException(400, "source must be modrinth or curseforge")

    # ---- ports -----------------------------------------------------------------------
    @app.get("/api/ports")
    def ports(server_id: str = "", who: str = Depends(user)):
        """Host ports in use, plus free ones to suggest for a direct port."""
        used = used_ports()
        mine = f"mudhut-{server_id}" if server_id else None
        free = [p for p in range(25566, 25700) if p not in used][:6]
        return {"used": [{"port": p, "by": n, "mine": n == mine} for p, n in sorted(used.items())],
                "suggested": free, "router_port": compose.GAME_PORT}

    # ---- version lists -------------------------------------------------------------
    @app.get("/api/versions")
    def mc_versions(type: str, who: str = Depends(user)):
        try:
            return {"type": type, "minecraft": versions.minecraft_versions(type.upper())}
        except versions.VersionError as e:
            raise HTTPException(502, str(e)) from e

    @app.get("/api/versions/loaders")
    def loader_list(type: str, mc: str, who: str = Depends(user)):
        if not re.fullmatch(r"[0-9A-Za-z._-]{1,20}", mc):
            raise HTTPException(400, "bad version")
        try:
            return versions.loader_versions(type.upper(), mc)
        except versions.VersionError as e:
            raise HTTPException(502, str(e)) from e

    # ---- monitoring --------------------------------------------------------------
    @app.get("/api/containers")
    def containers(who: str = Depends(user)):
        try:
            items = dk.all_minecraft() + (dk.helpers() if hasattr(dk, "helpers") else [])
        except DockerUnavailable as e:
            raise HTTPException(502, str(e)) from e
        live = [c for c in items if c["state"] == "running"]
        # usage_of waits for Docker's second CPU sample (~1 s), so every container is asked at once.
        use = getattr(dk, "usage_of", None) or dk.memory_of
        with ThreadPoolExecutor(max_workers=max(1, min(16, len(live)))) as ex:
            usage = list(ex.map(lambda c: use(c["name"]), live))
        for c, u in zip(live, usage):
            c["memory"] = u
            c["cpu"] = (u or {}).get("cpu")
        running = [c for c in live if c["role"] == "server"]
        sizes = {r["server_id"]: r["total"] for r in db.q(
            "SELECT server_id, sum(size) AS total FROM backups WHERE state='ok' GROUP BY server_id")}
        return {"containers": items,
                "running_memory_mb": sum((c.get("memory") or {}).get("used_mb", 0) for c in running),
                "backup_bytes": sum(v or 0 for v in sizes.values())}

    @app.post("/api/containers/{name}/power/{action}")
    def container_power(name: str, action: str, who: str = Depends(user)):
        """Start, stop or restart a Minecraft container Mudhut does not manage (the old stacks, mc-router, sidecars,
        a stuck map renderer). Mudhut's own servers keep their own buttons, which also handle backups and locks."""
        if action not in ("start", "stop", "restart"):
            raise HTTPException(404, "Unknown action")
        try:
            items = dk.all_minecraft() + (dk.helpers() if hasattr(dk, "helpers") else [])
        except DockerUnavailable as e:
            raise HTTPException(502, str(e)) from e
        c = next((x for x in items if x["name"] == name), None)
        if c is None:
            raise HTTPException(404, "That is not a Minecraft container on this host")
        if c.get("managed_by"):
            raise HTTPException(409, "Mudhut runs this server: use Start, Stop and Restart on its own page")
        if c["role"] == "mudhut":
            raise HTTPException(409, "Mudhut can't switch itself off from here")
        if action != "stop" and c["role"] == "server" and c.get("data_path"):
            # Two servers on one world corrupt it: refuse while anything else is running on this folder.
            here = Path(c["data_path"]).resolve()
            other = next((x["name"] for x in items if x["name"] != name and x["role"] == "server" and x["state"] == "running"
                          and x.get("data_path") and Path(x["data_path"]).resolve() == here), None)
            if other:
                raise HTTPException(409, f"{other} is already running on this world - stop it first")
            for r in db.q("SELECT id, settings, applied FROM servers"):
                s = ServerSettings.model_validate_json(r["applied"] or r["settings"])
                if Path(s.data_path).resolve() == here and dk.state_of(f"mudhut-{r['id']}") == "running":
                    raise HTTPException(409, f"Mudhut's {s.name} is running on this world - stop it first")
        try:
            dk.power_named(name, action)
        except DockerUnavailable as e:
            raise HTTPException(502, str(e)) from e
        db.log(name, who, {"start": "started", "stop": "stopped", "restart": "restarted"}[action] + " (from All containers)",
               {"container": name, "role": c["role"]})
        return {"ok": True, "state": dk.state_of(name)}

    @app.post("/api/servers/{server_id}/power/{action}")
    def power(server_id: str, action: str, who: str = Depends(user)):
        with operation(server_id, "power") as reservation:
            if action not in ("start", "stop", "restart"):
                raise HTTPException(404, "Unknown action")
            row = get_server(server_id)
            busy = jobs.active(server_id)
            if busy:
                raise HTTPException(409, f"{busy['kind']} is running on this server - wait for it to finish")
            if action != "stop":
                check_world_free(server_id, row)
                if crashguard.release(db, server_id):
                    db.log(server_id, who, "hold released: started by hand")
            try:
                getattr(dk, action)(server_id)
            except DockerUnavailable as e:
                raise HTTPException(502, str(e)) from e
            db.log(server_id, who, action)
            return {"ok": True}

    class RestartBody(BaseModel):
        enabled: bool
        time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")

    @app.get("/api/servers/{server_id}/restart-schedule")
    def get_restart_schedule(server_id: str, who: str = Depends(user)):
        get_server(server_id)
        rec = restarts.get(db, server_id)
        return {"enabled": rec["enabled"], "time": rec["time"], "tz": mon.tz_name}

    @app.put("/api/servers/{server_id}/restart-schedule")
    def set_restart_schedule(server_id: str, body: RestartBody, who: str = Depends(user)):
        get_server(server_id)
        try:
            rec = restarts.set_schedule(db, server_id, body.enabled, body.time, dt.datetime.now(mon.tz))
        except restarts.RestartError as e:
            raise HTTPException(422, str(e)) from e
        db.log(server_id, who, "restart schedule changed", {"enabled": rec["enabled"], "time": rec["time"]})
        return {"enabled": rec["enabled"], "time": rec["time"], "tz": mon.tz_name}

    class GuardBody(BaseModel):
        enabled: bool

    @app.get("/api/servers/{server_id}/crash-guard")
    def get_crash_guard(server_id: str, who: str = Depends(user)):
        get_server(server_id)
        return crashguard.get(db, server_id)

    @app.put("/api/servers/{server_id}/crash-guard")
    def set_crash_guard(server_id: str, body: GuardBody, who: str = Depends(user)):
        get_server(server_id)
        out = crashguard.set_enabled(db, server_id, body.enabled)
        db.log(server_id, who, "crash guard changed", {"enabled": out["enabled"]})
        return out

    @app.get("/api/servers/{server_id}/logs", response_class=PlainTextResponse)
    def logs(server_id: str, tail: int = 300, who: str = Depends(user)):
        get_server(server_id)
        try:
            return dk.logs(server_id, tail=max(10, min(tail, 5000)))
        except DockerUnavailable as e:
            raise HTTPException(502, str(e)) from e

    @app.get("/api/servers/{server_id}/logs/live")
    def logs_live(server_id: str, cursor: Optional[str] = None, tail: int = 300, who: str = Depends(user)):
        """The console's live view. No cursor: the last `tail` lines. With the cursor the last reply
        gave: only lines newer than it. `more` means a burst outran `tail` and older lines were skipped."""
        get_server(server_id)
        try:
            after = livelog.parse_cursor(cursor)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        tail = max(10, min(tail, 2000))
        try:
            text = dk.logs_after(server_id, after, tail)
        except DockerUnavailable as e:
            raise HTTPException(502, str(e)) from e
        lines, newest = livelog.newer(text, after)
        stamped = sum(1 for ln in text.splitlines() if livelog.STAMP.match(ln))
        return {"lines": lines, "cursor": None if newest is None else str(newest),
                "more": after is not None and stamped >= tail}

    @app.post("/api/servers/{server_id}/console")
    def console(server_id: str, body: ConsoleBody, who: str = Depends(user)):
        with operation(server_id, "console") as reservation:
            row = get_server(server_id)
            cmd = body.command.strip().lstrip("/")
            try:
                reply = rcon_cmd(f"mudhut-{server_id}", compose.RCON_PORT, row["rcon_password"], cmd)
            except rcon.RconError as e:
                raise HTTPException(502, f"Server didn't answer (is it running?): {e}") from e
            if cmd.startswith('save-all') and reply and rcon.world_saved(reply):
                stats_reader.invalidate(live_settings(row).data_path)
                playtime._cache.pop(live_settings(row).data_path,None)
            db.log(server_id, who, "console", {"command": cmd})
            return {"reply": reply}

    # ---- game rules: vanilla /gamerule through RCON, so it is live and needs no Apply ---------------
    rules_cache: dict[str, tuple[float, dict]] = {}

    @app.get("/api/servers/{server_id}/gamerules")
    def get_gamerules(server_id: str, who: str = Depends(user)):
        hit = rules_cache.get(server_id)
        if hit and time.time() - hit[0] < 5:
            return hit[1]
        row = get_server(server_id)
        rules, misses, running = [], 0, False
        for i, r in enumerate(gamerules.RULES):
            reply = try_rcon(server_id, row, f"gamerule {r[0]}", timeout=2) if misses < 2 else None
            if reply is None:
                misses += 1                                  # two silences in a row: the server is off or too busy, stop asking
            else:
                misses = 0
                running = True
            rules.append(gamerules.describe(r, gamerules.read_value(r, reply)))
        out = {"running": running, "rules": rules}
        rules_cache[server_id] = (time.time(), out)
        return out

    class GameRuleBody(BaseModel):
        name: str = Field(min_length=1, max_length=60)
        value: StrictBool | StrictInt     # "yes" or "3" as text must not be quietly turned into a value

    @app.post("/api/servers/{server_id}/gamerules")
    def set_gamerule(server_id: str, body: GameRuleBody, who: str = Depends(user)):
        try:
            cmd = gamerules.command_for(body.name, body.value)
        except gamerules.RuleError as e:
            raise HTTPException(422, str(e)) from e
        with operation(server_id, "console") as reservation:
            row = get_server(server_id)
            before = gamerules.read_value(gamerules.BY_KEY[body.name], try_rcon(server_id, row, f"gamerule {body.name}", timeout=3))
            try:
                reply = rcon_cmd(f"mudhut-{server_id}", compose.RCON_PORT, row["rcon_password"], cmd)
            except rcon.RconError as e:
                raise HTTPException(502, f"Server didn't answer (is it running?): {e}") from e
            if not gamerules.confirmed(reply):
                raise HTTPException(502, f"The server did not accept that: {(reply or 'no reply').strip()[:200]}")
            rules_cache.pop(server_id, None)
            db.log(server_id, who, "game rule changed", {"rule": body.name, "from": before, "to": body.value})
            return {"ok": True, "key": body.name, "value": body.value}

    # ---- browser notifications ----------------------------------------------------
    def push_contact() -> str:
        base = db.get_meta("public_url")
        if base.startswith("https://"):
            return base
        if cfg.update_repo:
            return f"https://github.com/{cfg.update_repo}"
        mail = (db.get_meta("email_to").replace(";", ",").split(",")[0] or "").strip()
        return f"mailto:{mail}" if mail else "mailto:noreply@mudhut.invalid"

    pushsvc = pushlib.Push(cfg.data_dir, db, contact=push_contact, send=push_send)
    app.state.webpush = pushsvc

    def push_offered(name: str) -> list[str]:
        """The notification kinds this person can be sent: what they could see on the page anyway."""
        me = staff_of(name)
        if me["role"] == "admin":
            return list(pushlib.EVENTS)
        out = ["server_problem", "mudhut_warning", "task_failed"]
        return out

    def push_event(kind: str, title: str, body: str, *, server_id: Optional[str] = None, url: str = "/") -> None:
        def may(name: str) -> bool:
            me = staff_of(name)
            if me["role"] == "admin":
                return True
            if kind not in push_offered(name):
                return False
            if server_id is None:
                return False                       # host-wide news (a full disk) is for admins
            allowed = staff_servers(name)
            return allowed is None or server_id in allowed
        try:
            pushsvc.notify(kind, title, body, url=url, tag=f"{kind}:{server_id or ''}", may_receive=may)
        except Exception as e:  # noqa: BLE001 - a notification problem must never break the thing that raised it
            log.warning("push failed: %s", e)

    app.state.push_event = push_event

    @app.get("/api/push")
    def push_info(who: str = Depends(user)):
        offered = push_offered(who)
        return {"public_key": pushsvc.public_key(), "events": [{"key": k, "label": pushlib.EVENTS[k]} for k in offered],
                "devices": pushsvc.mine(who)}

    @app.post("/api/push/subscribe")
    def push_subscribe(body: PushSubscribeBody, request: Request, who: str = Depends(user)):
        offered = push_offered(who)
        events = [e for e in (body.events if body.events is not None else offered) if e in offered]
        try:
            pushsvc.subscribe(who, body.endpoint, body.p256dh, body.auth, events, request.headers.get("user-agent", ""))
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"ok": True, "events": events}

    @app.post("/api/push/unsubscribe")
    def push_unsubscribe(body: PushEndpointBody, who: str = Depends(user)):
        pushsvc.unsubscribe(who, body.endpoint)
        return {"ok": True}

    @app.put("/api/push/events")
    def push_set_events(body: PushEventsBody, who: str = Depends(user)):
        offered = push_offered(who)
        if not pushsvc.set_events(who, body.endpoint, [e for e in body.events if e in offered]):
            raise HTTPException(404, "That device isn't signed up")
        return {"ok": True}

    @app.post("/api/push/test")
    def push_test(who: str = Depends(user)):
        reached = pushsvc.send_to(who, "Mudhut", "Notifications are working on this device.")
        if not reached:
            raise HTTPException(409, "No device could be reached - turn notifications on first")
        return {"reached": reached}

    # ---- is there a newer Mudhut? ------------------------------------------------
    def update_enabled() -> bool:
        return bool(cfg.update_repo) and db.get_meta("update_check", "1") != "0"

    def update_cached() -> dict:
        try:
            return json.loads(db.get_meta("update_latest", "") or "{}")
        except ValueError:
            return {}

    def update_view() -> dict:
        c = update_cached()
        latest = c.get("latest")
        return {"current": __version__, "configured": bool(cfg.update_repo), "enabled": update_enabled(), "repo": cfg.update_repo,
                "latest": latest, "newer": bool(latest and updatecheck.is_newer(latest["version"], __version__)),
                "checked_at": c.get("checked_at"), "error": c.get("error", "")}

    def update_banner() -> Optional[dict]:
        v = update_view()
        return {"version": v["latest"]["version"], "url": v["latest"]["url"]} if v["enabled"] and v["newer"] else None

    def update_check_now() -> dict:
        try:
            latest = updatecheck.fetch_latest(cfg.update_repo, __version__, app.state.update_fetch or updatecheck.default_get)
            cache = {"latest": latest, "checked_at": time.time(), "error": ""}
        except (ValueError, OSError) as e:
            # keep the last good answer; remember that it failed so we don't ask again every minute
            cache = {**update_cached(), "checked_at": time.time(), "error": f"Couldn't check: {str(e)[:150]}"}
        db.set_meta("update_latest", json.dumps(cache))
        view = update_view()
        if view["newer"] and db.get_meta("update_pushed") != view["latest"]["version"]:
            db.set_meta("update_pushed", view["latest"]["version"])
            push_event("update", f"Mudhut {view['latest']['version']} is out", "Settings > Updates has the commands to update.")
        return view

    def update_tick(now: float) -> None:
        if not update_enabled():
            return
        c = update_cached()
        if not c or updatecheck.due(c.get("checked_at") or 0, bool(c.get("error")), now):
            update_check_now()

    @app.get("/api/update-info")
    def update_info(who: str = Depends(user)):
        return update_view()

    @app.post("/api/update-info/check")
    def update_info_check(who: str = Depends(user)):
        if not cfg.update_repo:
            raise HTTPException(400, "This install has no update source set (MUDHUT_UPDATE_REPO)")
        return update_check_now()

    @app.put("/api/update-info")
    def update_info_set(body: UpdateInfoBody, who: str = Depends(user)):
        db.set_meta("update_check", "1" if body.enabled else "0")
        db.log("", who, "update check " + ("on" if body.enabled else "off"), {})
        if body.enabled and cfg.update_repo and not update_cached():
            update_check_now()
        return update_view()

    # ---- getting started checklist (Overview) --------------------------------------------
    def getting_started_view(fresh: bool = False) -> dict:
        domain = db.get_meta("domain") or ""
        servers = []
        for r in db.q("SELECT * FROM servers ORDER BY created_at"):
            s = settings_of(dict(r))
            try:
                made = dk.state_of(f"mudhut-{r['id']}") is not None
            except Exception:  # noqa: BLE001 - Docker unreachable: show the step as not done rather than fail the page
                made = False
            servers.append({"id": r["id"], "name": s.name, "address": address(s), "created": made})
        try:
            router = dk.state_of("mudhut-router")
        except Exception:  # noqa: BLE001
            router = None
        try:
            outside = json.loads(db.get_meta("getting_started_outside") or "null")
        except ValueError:
            outside = None
        alerts = bool((db.get_meta("alerts") == "1" and mon.recipients()) or mon.pushing()
                      or db.one("SELECT count(*) AS n FROM push_subscriptions")["n"])
        steps = getstarted.build(
            domain=domain, router_state=router, servers=servers, alerts_on=alerts, outside=outside,
            dns=getstarted.check_dns(domain, dns_resolve or getstarted.default_resolve, fresh=fresh,
                                     public_resolve=None if dns_resolve else getstarted.default_public_resolve) if domain else None,
            players=db.one("SELECT count(*) AS n FROM players WHERE revoked=0")["n"],
            backups_ok=db.one("SELECT count(*) AS n FROM backups WHERE state='ok'")["n"],
            public_url=db.get_meta("public_url") or "")
        need = [x for x in steps if not x["optional"]]
        return {"hidden": db.get_meta("getting_started_hidden") == "1", "steps": steps,
                "done": sum(x["state"] == "done" for x in need), "total": len(need)}

    @app.get("/api/getting-started")
    def getting_started(fresh: bool = False, who: str = Depends(user)):
        return getting_started_view(fresh)

    @app.put("/api/getting-started")
    def getting_started_set(body: GettingStartedBody, who: str = Depends(user)):
        db.set_meta("getting_started_hidden", "1" if body.hidden else "0")
        return getting_started_view()

    @app.post("/api/getting-started/outside-check")
    def getting_started_outside(who: str = Depends(user)):
        """Ask a public checker to reach one server from the internet: a running one if there is one."""
        rows = [dict(r) for r in db.q("SELECT * FROM servers ORDER BY created_at")]
        if not rows or not db.get_meta("domain"):
            raise HTTPException(400, "Add a domain and a server first")
        states = {}
        for r in rows:
            try:
                states[r["id"]] = dk.state_of(f"mudhut-{r['id']}")
            except Exception:  # noqa: BLE001
                states[r["id"]] = None
        made = [r for r in rows if states[r["id"]] is not None] or rows
        pick = next((r for r in made if states[r["id"]] == "running"), made[0])
        result = getstarted.outside_check(address(settings_of(pick)), __version__,
                                          status_fetch or getstarted.default_status,
                                          asleep=states[pick["id"]] != "running")
        db.set_meta("getting_started_outside", json.dumps(result))
        return getting_started_view()

    # ---- timed tasks ------------------------------------------------------------
    # What each kind of task needs, on top of "Timed tasks": a moderator can't schedule what they couldn't do by hand.
    TASK_PERM = {"restart": "run", "stop": "run", "start": "run", "message": "run", "command": "run", "backup": "backups_create"}

    def task_row(server_id: str, task_id: int) -> dict:
        r = db.one("SELECT * FROM scheduled_tasks WHERE id=? AND server_id=?", (task_id, server_id))
        if r is None:
            raise HTTPException(404, "No such task")
        return dict(r)

    def task_allowed(who: str, kind: str) -> None:
        me = staff_of(who)
        if me["role"] != "admin" and TASK_PERM.get(kind, "run") not in me["perms"]:
            raise HTTPException(403, f"You haven't been given permission to schedule that ({staff.PERMS[TASK_PERM[kind]][0]})")

    def task_spec(body: TaskBody) -> tasks.Spec:
        try:
            return tasks.clean(body.name, body.kind, body.arg, body.days, body.at, body.warn, body.enabled)
        except tasks.TaskError as e:
            raise HTTPException(400, str(e)) from e

    def run_task(t: dict, who: str) -> Optional[str]:
        """Do the task now, the way the buttons would. Returns what happened, or None if the server is busy (try again)."""
        sid, kind, arg = t["server_id"], t["kind"], t["arg"]
        row = get_server(sid)
        try:
            if kind == "backup":
                jobs.start(sid, "backup", lambda p: scheduled_backup(sid, p), actor="scheduler")
                return "backup started"
            running = known_status(sid)["state"] == "running"
            if kind == "start":
                if running:
                    return "skipped: it was already running"
                power(sid, "start", who)
                return "started"
            if not running:
                return "skipped: the server wasn't running"
            if kind == "message":
                return "sent" if try_rcon(sid, row, "say " + arg) is not None else "failed: the server didn't answer"
            if kind == "command":
                console(sid, ConsoleBody(command=arg), who)
                return "ran"
            power(sid, kind, who)                 # restart / stop
            return "restarted" if kind == "restart" else "stopped"
        except Busy:
            return None
        except HTTPException as e:
            return None if e.status_code == 409 else f"failed: {e.detail}"

    def running_now(sid: str) -> bool:
        """For a warning: is anyone there to read it? A paused or unreachable server just isn't (never an error)."""
        try:
            return known_status(sid)["state"] == "running"
        except Exception:                        # noqa: BLE001 - paused (409), Docker away... the warning is skipped
            return False

    def tick_task(t: dict, now: float, tz: str) -> None:
        sid, due = t["server_id"], t["next_run"]
        if not due or t["tz"] != tz:          # new task, or the time zone changed: work the time out again
            due = tasks.next_run(t["days"], t["at_time"], tz, now)
            db.x("UPDATE scheduled_tasks SET next_run=?, tz=?, warned='{}' WHERE id=?", (due, tz, t["id"]))
            return
        if now < due:
            warn = json.loads(t["warn"] or "[]")
            if warn and t["kind"] in tasks.CAN_WARN:
                sent = tasks.warned_state(t["warned"], due)
                for w in tasks.warnings_due(warn, due, sent, now):
                    if running_now(sid):
                        try_rcon(sid, get_server(sid), "say " + tasks.warn_text(t["kind"], w))
                    # Sending "5 minutes" makes the longer ones (10, 15...) pointless, so they count as sent too.
                    sent = sorted(set(sent) | {x for x in warn if x >= w}, reverse=True)
                    db.x("UPDATE scheduled_tasks SET warned=? WHERE id=?", (json.dumps({"for": due, "sent": sent}), t["id"]))
            return
        result = "missed: Mudhut wasn't running at the time" if tasks.stale(due, now) else run_task(t, "scheduler")
        if result is None:
            return                            # busy: the next minute tries again, until it's too late to matter
        db.x("UPDATE scheduled_tasks SET next_run=?, last_run=?, last_result=?, warned='{}' WHERE id=?",
             (tasks.next_run(t["days"], t["at_time"], tz, max(now, due)), now, result, t["id"]))
        db.log(sid, "scheduler", "timed task", {"name": t["name"], "kind": t["kind"], "result": result})
        if result.startswith(("failed", "missed")):
            push_event("task_failed", f"{settings_of(get_server(sid)).name}: {t['name']}", result, server_id=sid)

    def tasks_tick(now: float) -> None:
        tz = mon.tz_name
        for r in db.q("SELECT t.* FROM scheduled_tasks t JOIN servers s ON s.id=t.server_id WHERE t.enabled=1"):
            t = dict(r)
            # One task going wrong (a paused server, Docker hiccup) must not hold up every other server's tasks.
            try:
                tick_task(t, now, tz)
            except Exception as e:               # noqa: BLE001 - logged; the next minute tries this one again
                log.warning("timed task %s (%s) on %s failed this minute: %s", t["id"], t["name"], t["server_id"], e)

    app.state.tasks_tick = tasks_tick

    def move_daily_restarts() -> None:
        """0.48: the Settings tab's Daily restart became a timed task on the Schedule tab. Each one that is switched on
        is moved over once (same time, warnings 5 and 1 minutes before) and the old one is switched off, so the server
        is never restarted twice. Its next run is worked out on the first tick, so nothing fires at start-up."""
        for r in db.q("SELECT id FROM servers"):
            sid = r["id"]
            rec = restarts.get(db, sid)
            if not rec["enabled"]:
                continue
            db.x("INSERT INTO scheduled_tasks(server_id,name,kind,arg,days,at_time,warn,enabled,next_run,tz,created_by,created_at) "
                 "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, "Daily restart", "restart", "", tasks.EVERY_DAY, rec["time"], json.dumps([5, 1]), 1, 0, "", "Mudhut", time.time()))
            restarts.set_schedule(db, sid, False, rec["time"])
            db.log(sid, "Mudhut", "timed task added", {"name": "Daily restart", "kind": "restart",
                                                        "when": tasks.describe(tasks.EVERY_DAY, rec["time"]), "moved_from": "Daily restart"})

    move_daily_restarts()

    @app.get("/api/servers/{server_id}/tasks")
    def tasks_list(server_id: str, who: str = Depends(user)):
        get_server(server_id)
        rows = [dict(r) for r in db.q("SELECT * FROM scheduled_tasks WHERE server_id=? ORDER BY at_time, id", (server_id,))]
        return {"timezone": mon.tz_name, "tasks": [tasks.public(r, mon.tz_name) for r in rows],
                "warn_choices": list(tasks.WARN_CHOICES), "now": time.time()}

    @app.post("/api/servers/{server_id}/tasks")
    def task_create(server_id: str, body: TaskBody, who: str = Depends(user)):
        get_server(server_id)
        spec = task_spec(body)
        task_allowed(who, spec.kind)
        if db.one("SELECT COUNT(*) n FROM scheduled_tasks WHERE server_id=?", (server_id,))["n"] >= tasks.MAX_PER_SERVER:
            raise HTTPException(400, f"A server can have up to {tasks.MAX_PER_SERVER} timed tasks")
        tz = mon.tz_name
        cur = db.x("INSERT INTO scheduled_tasks(server_id,name,kind,arg,days,at_time,warn,enabled,next_run,tz,created_by,created_at) "
                   "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (server_id, spec.name, spec.kind, spec.arg, spec.days, spec.at, json.dumps(spec.warn), int(spec.enabled),
                    tasks.next_run(spec.days, spec.at, tz, time.time()), tz, who, time.time()))
        tid = db.one("SELECT MAX(id) m FROM scheduled_tasks WHERE server_id=?", (server_id,))["m"]
        db.log(server_id, who, "timed task added", {"name": spec.name, "kind": spec.kind, "when": tasks.describe(spec.days, spec.at)})
        return tasks.public(task_row(server_id, tid), tz)

    @app.put("/api/servers/{server_id}/tasks/{task_id}")
    def task_update(server_id: str, task_id: int, body: TaskBody, who: str = Depends(user)):
        old = task_row(server_id, task_id)
        spec = task_spec(body)
        task_allowed(who, old["kind"])
        task_allowed(who, spec.kind)
        tz = mon.tz_name
        db.x("UPDATE scheduled_tasks SET name=?,kind=?,arg=?,days=?,at_time=?,warn=?,enabled=?,next_run=?,tz=?,warned='{}' WHERE id=?",
             (spec.name, spec.kind, spec.arg, spec.days, spec.at, json.dumps(spec.warn), int(spec.enabled),
              tasks.next_run(spec.days, spec.at, tz, time.time()), tz, task_id))
        db.log(server_id, who, "timed task changed", {"name": spec.name, "kind": spec.kind, "when": tasks.describe(spec.days, spec.at),
                                                      "enabled": spec.enabled})
        return tasks.public(task_row(server_id, task_id), tz)

    @app.delete("/api/servers/{server_id}/tasks/{task_id}")
    def task_delete(server_id: str, task_id: int, who: str = Depends(user)):
        old = task_row(server_id, task_id)
        task_allowed(who, old["kind"])
        db.x("DELETE FROM scheduled_tasks WHERE id=?", (task_id,))
        db.log(server_id, who, "timed task removed", {"name": old["name"], "kind": old["kind"]})
        return {"ok": True}

    @app.post("/api/servers/{server_id}/tasks/{task_id}/run")
    def task_run_now(server_id: str, task_id: int, who: str = Depends(user)):
        t = task_row(server_id, task_id)
        task_allowed(who, t["kind"])
        result = run_task(t, who)
        if result is None:
            raise HTTPException(409, "The server is busy right now - try again in a moment")
        db.x("UPDATE scheduled_tasks SET last_run=?, last_result=? WHERE id=?", (time.time(), result, task_id))
        db.log(server_id, who, "timed task run by hand", {"name": t["name"], "kind": t["kind"], "result": result})
        return {"result": result}

    # ---- files ------------------------------------------------------------------
    def files_root(server_id: str) -> str:
        return live_settings(get_server(server_id)).data_path

    def file_errors(fn):
        try:
            return fn()
        except fileedit.FileEditError as e:
            raise HTTPException(e.status, str(e)) from e
        except OSError as e:
            raise HTTPException(500, f"Couldn't use that file: {e.strerror or e}") from e

    @app.get("/api/servers/{server_id}/files")
    def files_list(server_id: str, path: str = "", who: str = Depends(user)):
        root = files_root(server_id)
        return file_errors(lambda: fileedit.list_dir(root, path))

    @app.get("/api/servers/{server_id}/file")
    def file_open(server_id: str, path: str, who: str = Depends(user)):
        root = files_root(server_id)
        def go():
            f = fileedit.read_text(root, path)
            return {**f, "warnings": fileedit.warnings_for(path), "history": fileedit.history(root, path)}
        return file_errors(go)

    @app.get("/api/servers/{server_id}/file/download")
    def file_download(server_id: str, path: str, who: str = Depends(user)):
        """Any one file (configs, logs, a mod jar, a region file) as a download. Read-only, so nothing to log."""
        p = file_errors(lambda: fileedit.download_file(files_root(server_id), path))
        return FileResponse(p, filename=p.name, media_type="application/octet-stream")

    @app.get("/api/servers/{server_id}/files/download")
    def folder_download(server_id: str, path: str = "", who: str = Depends(user)):
        """A folder as a zip, streamed while it's read. A running server keeps writing its world, so for a copy you can
        restore, the Backups tab is the right tool; this is for grabbing configs, logs or a world to look at."""
        name, body = file_errors(lambda: fileedit.zip_folder(files_root(server_id), path))
        db.log(server_id, who, "folder downloaded", {"path": path or "/"})
        return StreamingResponse(body, media_type="application/zip",
                                 headers={"Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(name)}"})

    @app.post("/api/servers/{server_id}/file/diff")
    def file_diff(server_id: str, body: FileDiffBody, who: str = Depends(user)):
        root = files_root(server_id)
        def go():
            # Diffed against the version the editor opened (etag), and against the bytes Save would write.
            r = fileedit.preview(root, body.path, body.text, body.etag or None)
            problem = fileedit.validate(body.path, body.text)
            if not problem and r["too_big"]:
                problem = f"It would be over the editor's {fileedit.MAX_BYTES // 1024} KB limit."
            return {**r, "problem": problem}
        return file_errors(go)

    @app.put("/api/servers/{server_id}/file")
    def file_save(server_id: str, body: FileSaveBody, who: str = Depends(user)):
        root = files_root(server_id)
        problem = fileedit.validate(body.path, body.text)
        if problem:
            raise HTTPException(400, problem)
        r = file_errors(lambda: fileedit.save(root, body.path, body.text, body.etag))
        if r["changed"]:
            db.log(server_id, who, "file edited", {"path": body.path})
        return {**r, "history": fileedit.history(root, body.path)}

    @app.get("/api/servers/{server_id}/file/version")
    def file_version(server_id: str, path: str, version: str, who: str = Depends(user)):
        root = files_root(server_id)
        return {"text": file_errors(lambda: fileedit.history_text(root, path, version))}

    # ---- people -----------------------------------------------------------------
    def grant(server_id: str, kind: str, acct: dict, who: str) -> Optional[bool]:
        with operation(server_id, "people") as reservation:
            """Add an account to a server's whitelist/ops. None = already there, else whether it applied live."""
            row = get_server(server_id)
            if db.one("SELECT 1 FROM people WHERE server_id=? AND kind=? AND uuid=?", (server_id, kind, acct["uuid"])):
                return None
            db.x("INSERT INTO people(server_id, kind, uuid, name, added_at) VALUES(?,?,?,?,?)",
                 (server_id, kind, acct["uuid"], acct["name"], time.time()))
            sync_files(server_id, settings_of(row))
            live = try_rcon(server_id, row, "whitelist reload" if kind == "whitelist" else f"op {acct['name']}")
            db.log(server_id, who, f"{kind} add", acct)
            return live is not None

    @app.post("/api/servers/{server_id}/people")
    def add_person(server_id: str, body: PersonBody, who: str = Depends(user)):
        get_server(server_id)
        try:
            acct = lookup(body.name)
        except mojang.LookupError_ as e:
            raise HTTPException(400, str(e)) from e
        live = grant(server_id, body.kind, acct, who)
        if live is None:
            raise HTTPException(409, f"{acct['name']} is already on the list")
        return {"ok": True, "person": acct, "live": live}

    def ungrant(server_id: str, kind: str, uuid: str, who: str) -> Optional[bool]:
        """Take an account off a server's whitelist/ops. None = wasn't there, else whether it applied live."""
        with operation(server_id, "people") as reservation:
            row = get_server(server_id)
            person = db.one("SELECT name FROM people WHERE server_id=? AND kind=? AND uuid=?", (server_id, kind, uuid))
            if person is None:
                return None
            db.x("DELETE FROM people WHERE server_id=? AND kind=? AND uuid=?", (server_id, kind, uuid))
            sync_files(server_id, settings_of(row))
            live = try_rcon(server_id, row, "whitelist reload" if kind == "whitelist" else f"deop {person['name']}")
            db.log(server_id, who, f"{kind} remove", {"uuid": uuid, "name": person["name"]})
            return live is not None

    @app.delete("/api/servers/{server_id}/people/{kind}/{uuid}")
    def remove_person(server_id: str, kind: str, uuid: str, who: str = Depends(user)):
        if kind not in ("whitelist", "op"):
            raise HTTPException(404, "Unknown list")
        live = ungrant(server_id, kind, uuid, who)
        if live is None:
            raise HTTPException(404, "Not on the list")
        return {"ok": True, "live": live}

    @app.get("/api/servers/{server_id}/history")
    def history(server_id: str, args: dict = Depends(activity_args), paged: bool = False,
                filter: Literal['all', 'changes', 'failed'] = 'all', who: str = Depends(user)):
        get_server(server_id)
        result = activity_paging.page(db, server_id=server_id, filter=filter, **args)
        # Existing callers keep the list shape; the UI opts into continuation metadata.
        return result if paged else result['items']

    # ---- players (admin side) ---------------------------------------------------------
    def new_token(player_id: int, seconds: float = INVITE_DAYS * 86400) -> str:
        """A one-time link: sets up the account, or resets the password if it exists."""
        token = secrets.token_urlsafe(24)
        db.x("UPDATE players SET token_hash=?, token_expires=? WHERE id=?",
             (_hash(token), time.time() + seconds, player_id))
        return token

    def player_row(player_id: int) -> dict:
        r = db.one("SELECT * FROM players WHERE id=?", (player_id,))
        if r is None:
            raise HTTPException(404, "No such player")
        return dict(r)

    def public_player(r: dict) -> dict:
        invite = bool(r["token_hash"]) and (r["token_expires"] or 0) > time.time()
        return {"id": r["id"], "name": r["name"], "mc_name": r["mc_name"], "mc_uuid": r["mc_uuid"], "proven": bool(r["proven_at"]),
                "claim_expires": r["claim_expires"], "claim_error": r["claim_error"],
                "email": r["email"] or "", "username": r["username"] or "", "has_account": bool(r["pw_hash"]),
                "invite_open": invite, "invite_expires": r["token_expires"] if invite else None,
                "disabled": bool(r["revoked"]), "last_seen": r["last_seen"], "created_at": r["created_at"]}

    def mail_ready() -> bool:
        c = mon.notify_cfg()
        return bool(c["smtp_host"] and c["smtp_from"])

    def mail_player_alert(to: list[str], subject: str, text: str, *, body: str,
                         kicker: str = "", title: str = "") -> None:
        """Optional/community alerts share one settings link, never an auth token.
        Use only the saved address, not a request Host header. A deployment without
        an address gets navigation instructions rather than a broken relative link.
        Account invitations/password notices remain separate transactional mail.
        """
        base = db.get_meta("public_url").rstrip("/")
        footer = "Manage alerts in Account &gt; Notifications on your Mudhut player page."
        if base:
            url = base + "/play?alerts=1"
            text += f"\n\nManage alerts: {url}"
            footer = (f"<a href='{html_escape(url, quote=True)}' style='color:{emails.MUTED}'>Manage alerts</a>"
                      " in Account &gt; Notifications. Sign in if asked.")
        else:
            text += "\n\nManage alerts in Account > Notifications on your Mudhut player page."
        send_mail(mon.notify_cfg(), to, subject, text, emails.layout(
            title=title or subject, body=body, kicker=kicker, footer=footer))

    def mail_player(p: dict, kind: str, token: str = "", lifetime: str = "") -> None:
        """Email one player. kind: invite | reset | forgot | changed. Raises mailer.MailError.
        Links always use the saved player page address - never the request's Host, which
        anyone can set (a reset link pointing at their site would hand them the token)."""
        base = db.get_meta("public_url")
        if token and not base:
            raise mailer.MailError("set the Player page address in Settings first - emailed links need it")
        url = f"{base}/join/{token}" if token else ""
        name, login = p["name"], p["username"] or ""
        h = html_escape
        foot = "You're getting this because the admin added you to their Mudhut."
        if kind == "invite":
            mine = assigned_ids(p["id"])
            visible = [settings_of(dict(r)).name for r in db.q("SELECT * FROM servers ORDER BY created_at")
                       if r["id"] in mine]
            subject = "You're invited to play on our Minecraft servers"
            text = "\n".join([
                f"Hi {name},", "",
                "You've been added to Mudhut - the page with our Minecraft servers, who's on, and how to join.", "",
                "Open this link to pick a username and password:", url, "",
                *([f"Servers waiting for you: {', '.join(visible)}", ""] if visible else []),
                f"The link works once and runs out in {lifetime}."])
            body = (emails.p(f"Hi <b>{h(name)}</b> - you've been added to <b>Mudhut</b>, the page for our Minecraft "
                             "servers. It shows who's on, the address to join, and exactly what to install.")
                    + emails.button(url, "Create my account")
                    + emails.fallback_link(url)
                    + (f"<h2 style='margin:26px 0 8px;font-size:16px;color:{emails.INK}'>Servers waiting for you</h2>"
                       + emails.chips(visible) if visible else "")
                    + f"<h2 style='margin:24px 0 4px;font-size:16px;color:{emails.INK}'>What happens next</h2>"
                    + emails.steps(["Open the link and <b>pick a username and password</b>.",
                                    "You'll see the servers, who's playing, and a <b>Copy</b> button for each address.",
                                    "Follow the short <b>How to join</b> steps on each server - then jump in."])
                    + emails.callout("info", f"This link works once and runs out in {lifetime}.",
                                     "After that, just sign in with your username and password on any device."))
            html_ = emails.layout(title=f"Come and play, {name}!", kicker="You're invited", body=body,
                                  preheader="Pick a username and password to see our Minecraft servers.", footer=foot)
        elif kind in ("reset", "forgot"):
            subject = "Choose a new Mudhut password"
            why = ("You (or someone who knows your username or email) asked to reset your password."
                   if kind == "forgot" else "The admin sent you a link to choose a new password.")
            text = "\n".join([
                f"Hi {name},", "", why, "", f"Choose a new password for {login}:", url, "",
                f"It works once and runs out in {lifetime}. Your other devices will be signed out.",
                *(["Didn't ask for this? Ignore this email - your password stays the same."] if kind == "forgot" else [])])
            body = (emails.p(f"Hi <b>{h(name)}</b> - {h(why[0].lower() + why[1:])}")
                    + emails.keybox("Your username", login)
                    + emails.button(url, "Choose a new password")
                    + emails.fallback_link(url)
                    + emails.callout("warn" if kind == "forgot" else "info", f"This link runs out in {lifetime}.",
                                     "It works once. Once you've saved a new password, your other devices are signed out.")
                    + (emails.p("Didn't ask for this? <b>Just ignore this email</b> - your password stays the same "
                                "and nobody can get in without this link.", muted=True, size=14) if kind == "forgot" else ""))
            html_ = emails.layout(title="Choose a new password", kicker="Password reset", body=body,
                                  preheader=f"A link to set a new password for {login}. It runs out in {lifetime}.",
                                  footer="You're getting this because a password reset was asked for on your Mudhut account.")
        else:
            subject = "Your Mudhut password was changed"
            when = dt.datetime.now(mon.tz).strftime("%A %d %B, %H:%M")
            text = "\n".join([
                f"Hi {name},", "", f"The password for {login} was just changed ({when}) and your other devices "
                "were signed out.", "", "If this wasn't you, tell the admin straight away."])
            body = (emails.p(f"Hi <b>{h(name)}</b> - the password for your Mudhut account was just changed.")
                    + emails.stat_grid([("Account", login), ("When", when)], cols=2)
                    + emails.p("Any other phones or computers you were signed in on have been signed out.", size=15,
                               margin="14px 0 0")
                    + emails.callout("bad", "Wasn't you?", "Tell the admin straight away - they can switch your account "
                                     "off and send you a fresh link.")
                    + (emails.button(f"{base}/play", "Open Mudhut", color=emails.BRAND) if base else ""))
            html_ = emails.layout(title="Your password was changed", kicker="Security notice", tone="warn", body=body,
                                  preheader=f"The password for {login} was changed {when}.", footer=foot)
        send_mail(mon.notify_cfg(), [p["email"]], subject, text, html_)

    def emailed(p: dict, kind: str, token: str) -> dict:
        """Admin-made link: email it if asked. The link is still shown, so a failure isn't fatal."""
        if not p["email"]:
            return {"emailed": None, "email_error": "they have no email address"}
        try:
            mail_player(p, kind, token, f"{INVITE_DAYS} days")
        except mailer.MailError as e:
            return {"emailed": None, "email_error": str(e)}
        return {"emailed": p["email"], "email_error": None}

    @app.get("/api/players")
    def list_players(who: str = Depends(user)):
        on_now: dict[str, list[str]] = {}   # lower-case MC name -> servers they're playing on now
        for r in db.q("SELECT * FROM servers ORDER BY created_at"):
            row = dict(r)
            if dk.status(row["id"]).get("state") == "running":
                for n in (online(row["id"], row) or {}).get("players", []):
                    on_now.setdefault(n.lower(), []).append(row["id"])
        lists: dict[tuple[str, str], list[str]] = {}
        for r in db.q("SELECT server_id, kind, uuid FROM people"):
            lists.setdefault((r["kind"], r["uuid"]), []).append(r["server_id"])
        out = []
        for r in db.q("SELECT * FROM players ORDER BY lower(name)"):
            p = public_player(dict(r))
            p["whitelisted_on"] = lists.get(("whitelist", p["mc_uuid"]), []) if p["mc_uuid"] else []
            p["op_on"] = lists.get(("op", p["mc_uuid"]), []) if p["mc_uuid"] else []
            p["online_on"] = on_now.get(p["mc_name"].lower(), []) if p["mc_name"] else []
            p["assigned_to"] = sorted(assigned_ids(p["id"]))
            p["manager_on"] = sorted(manager_service.managed_ids(db, p["id"]))
            p['access_states']={row['id']:access_service.status(dict(r),row['id']) for row in server_rows()}
            out.append(p)
        return out

    @app.post("/api/players")
    def add_player(body: PlayerBody, who: str = Depends(user)):
        email = _clean_email(body.email)
        mc = {"uuid": "", "name": ""}
        if body.mc_name.strip():
            try:
                mc = lookup(body.mc_name)
            except mojang.LookupError_ as e:
                raise HTTPException(400, str(e)) from e
        pid = db.insert("INSERT INTO players(name, mc_name, mc_uuid, email, created_at) VALUES(?,?,?,?,?)",
                        (body.name.strip(), mc["name"], mc["uuid"], email, time.time()))
        access_service.reopen(pid)
        token = new_token(pid)
        out = {"player": public_player(player_row(pid)), "link_path": f"/join/{token}", "days": INVITE_DAYS}
        if body.send_email:
            out.update(emailed(player_row(pid), "invite", token))
        return out

    @app.put("/api/players/{player_id}")
    def edit_player(player_id: int, body: PlayerBody, who: str = Depends(user)):
        old = player_row(player_id)
        email = old["email"] if body.email is None else _clean_email(body.email)
        mc = {"uuid": old["mc_uuid"], "name": old["mc_name"]}
        if body.mc_name.strip().lower() != (old["mc_name"] or "").lower():   # only ask Mojang about a new name
            mc = {"uuid": "", "name": ""}
            if body.mc_name.strip():
                try:
                    mc = lookup(body.mc_name)
                except mojang.LookupError_ as e:
                    raise HTTPException(400, str(e)) from e
        if old['proven_at'] and mc['uuid'] != old['mc_uuid']:
            raise HTTPException(409, "A proven Minecraft identity cannot be replaced")
        db.x("UPDATE players SET name=?, mc_name=?, mc_uuid=?, email=? WHERE id=?",
             (body.name.strip(), mc["name"], mc["uuid"], email, player_id))
        if not old['proven_at'] and mc['name'].lower() != old['mc_name'].lower():
            access_service.reopen(player_id)
        return public_player(player_row(player_id))

    @app.post("/api/players/{player_id}/link")
    def new_link(player_id: int, body: Optional[LinkBody] = None, who: str = Depends(user)):
        """A fresh invite (no account yet) or password-reset link. Any older link stops working."""
        p = player_row(player_id)
        if p["revoked"]:
            raise HTTPException(409, "Their account is switched off - switch it on first")
        token = new_token(player_id)
        kind = "reset" if p["pw_hash"] else "invite"
        out = {"link_path": f"/join/{token}", "kind": kind, "days": INVITE_DAYS}
        if body and body.send_email:
            out.update(emailed(p, kind, token))
        return out

    @app.post("/api/players/{player_id}/cancel-link")
    def cancel_link(player_id: int, who: str = Depends(user)):
        player_row(player_id)
        db.x("UPDATE players SET token_hash=NULL, token_expires=NULL WHERE id=?", (player_id,))
        return {"ok": True}

    @app.post("/api/players/{player_id}/signout")
    def sign_out_player(player_id: int, who: str = Depends(user)):
        """Sign them out on every device (lost phone, shared computer). Password unchanged."""
        player_row(player_id)
        db.x("UPDATE players SET session_ver=session_ver+1 WHERE id=?", (player_id,))
        return {"ok": True}

    @app.post("/api/players/{player_id}/revoke")
    def disable_player(player_id: int, who: str = Depends(user)):
        """Switch the account off: signed out everywhere, open link cancelled."""
        p = player_row(player_id)
        remove_assignments(p, who)
        db.x("UPDATE players SET revoked=1, token_hash=NULL, token_expires=NULL, "
             "session_ver=session_ver+1 WHERE id=?", (player_id,))
        pushsvc.forget_user(f"player:{player_id}")
        return {"ok": True}

    @app.post("/api/players/{player_id}/enable")
    def enable_player(player_id: int, who: str = Depends(user)):
        player_row(player_id)
        db.x("UPDATE players SET revoked=0 WHERE id=?", (player_id,))
        return {"ok": True}

    @app.delete("/api/players/{player_id}")
    def delete_player(player_id: int, who: str = Depends(user)):
        p = player_row(player_id)
        remove_assignments(p, who)
        db.x("DELETE FROM players WHERE id=?", (player_id,))
        pushsvc.forget_user(f"player:{player_id}")
        return {"ok": True}

    @app.post("/api/players/{player_id}/whitelist-all")
    def whitelist_everywhere(player_id: int, who: str = Depends(user)):
        p = player_row(player_id)
        for row in server_rows():
            access_service.assign(player_id,row['id'],True,who)
        return {'ok':True,'added_to':sorted(assigned_ids(player_id)), 'pending_name':not bool(p['proven_at'])}

    @app.post("/api/players/{player_id}/access")
    def player_access(player_id: int, body: AccessBody, who: str = Depends(user)):
        p=player_row(player_id);get_server(body.server_id)
        if body.kind=='whitelist':
            access_service.assign(player_id,body.server_id,body.on,who)
            return {'ok':True,'changed':True,'pending_name':not bool(p['proven_at']),
                    'status':access_service.status(player_row(player_id),body.server_id)}
        if body.kind=='manager':
            with access_service.lock:
                p=player_row(player_id)
                if body.on and (p['revoked'] or body.server_id not in assigned_ids(player_id)):
                    raise HTTPException(409,'Give Access before making someone a manager')
                if body.on and not p['proven_at']:
                    raise HTTPException(409,'Prove the Minecraft name before making someone a manager')
                db.x('UPDATE player_servers SET manager=? WHERE player_id=? AND server_id=?',(int(body.on),player_id,body.server_id))
                db.log(body.server_id,who,'server manager '+('on' if body.on else 'off'),{'player_id':player_id})
                return {'ok':True,'changed':True}
        with access_service.lock:
            p=player_row(player_id)
            if body.on and (p['revoked'] or body.server_id not in assigned_ids(player_id)):
                raise HTTPException(409,'Give Access before granting Admin')
            if not p['proven_at']:
                raise HTTPException(409,'Prove the Minecraft name before granting operator access')
            live=grant(body.server_id,body.kind,{'uuid':p['mc_uuid'],'name':p['mc_name']},who) if body.on else ungrant(body.server_id,body.kind,p['mc_uuid'],who)
            return {'ok':True,'changed':live is not None,'live':bool(live)}

    # ---- access: who belongs on which server --------------------------------------------
    # An ASSIGNMENT is the admin saying "this player belongs on this server". It whitelists
    # them as soon as they have a Minecraft account on file - now, or the moment they
    # confirm one on the player page - and shows them the server even if it's hidden.

    def server_rows() -> list[dict]:
        return [dict(r) for r in db.q("SELECT * FROM servers ORDER BY created_at")]

    def assigned_ids(player_id: int) -> set[str]:
        return {r["server_id"] for r in db.q("SELECT server_id FROM player_servers WHERE player_id=?", (player_id,))}

    def assign(player_id: int, server_id: str) -> None:
        db.x("INSERT OR IGNORE INTO player_servers(player_id, server_id, assigned_at) VALUES(?,?,?)",
             (player_id, server_id, time.time()))

    def apply_assignments(p: dict, who: str) -> list[str]:
        """Whitelist a player on every server they're assigned to. Returns the names of
        the servers they were newly added to."""
        return access_service.apply(p,who)

    def remove_access(sid,p,who):
        with operation(sid,'people'):
            row=get_server(sid)
            if p['mc_uuid']:
                db.x("DELETE FROM people WHERE server_id=? AND uuid=? AND kind IN ('whitelist','op')",(sid,p['mc_uuid']))
                sync_files(sid,live_settings(row))
                if dk.status(sid).get('state')=='running':
                    if mojang.NAME_RE.fullmatch(p['mc_name']):
                        try_rcon(sid,row,f"kick {p['mc_name']} Server access removed")
                        try_rcon(sid,row,f"deop {p['mc_name']}")
                    try_rcon(sid,row,'whitelist reload')

    def remove_assignments(p,who):
        for sid in sorted(assigned_ids(p['id'])):
            access_service.assign(p['id'],sid,False,who)

    def rename_access(uuid,name):
        old=db.one('SELECT mc_name FROM players WHERE lower(mc_uuid)=lower(?) AND proven_at IS NOT NULL',(uuid,))
        for alias in [old['mc_name'] if old else '',name]:
            if alias:db.x('INSERT OR IGNORE INTO player_names(uuid,name) VALUES(?,?)',(uuid.lower(),alias))
        for row in server_rows():
            sid=row['id']
            if db.one('SELECT 1 FROM people WHERE server_id=? AND uuid=?',(sid,uuid)):
                with operation(sid,'people'):
                    db.x('UPDATE people SET name=? WHERE server_id=? AND uuid=?',(name,sid,uuid))
                    sync_files(sid,live_settings(row))
                    if dk.status(sid).get('state')=='running':try_rcon(sid,row,'whitelist reload')

    access_service=access.Access(db,server_rows,grant,remove_access,rename_access,
        notify=lambda p,added:background(mail_named,p,added,""))
    app.state.access=access_service

    @app.get('/api/servers/{server_id}/access')
    def server_access(server_id: str,who: str=Depends(user)):
        row=get_server(server_id)
        last_on={r['name'].lower():r['last_seen'] for r in db.q('SELECT name,last_seen FROM player_seen WHERE server_id=?',(server_id,))}
        return {'online_mode':access.online(row),'claim_days':access_service.days(),'last_on':last_on,
                'players':[{**public_player(dict(p)), 'status':access_service.status(dict(p),server_id),
                'assigned':server_id in assigned_ids(p['id'])} for p in db.q('SELECT * FROM players ORDER BY lower(name)')]}

    @app.post('/api/servers/{server_id}/access/all')
    def server_access_all(server_id: str,body: dict,who: str=Depends(user)):
        get_server(server_id)
        if not isinstance(body.get('on'),bool):raise HTTPException(400,'Choose assign or remove')
        for p in db.q('SELECT id FROM players WHERE revoked=0'):
            access_service.assign(p['id'],server_id,body['on'],who)
        return {'ok':True}

    @app.put('/api/access/claims')
    def claim_config(body: dict,who: str=Depends(user)):
        days=body.get('days')
        if type(days) is not int or not 1<=days<=365:raise HTTPException(400,'Claim lifetime must be 1-365 days')
        db.set_meta('claim_days',str(days));return {'days':days}

    @app.post('/api/players/{player_id}/claim')
    def reopen_claim(player_id: int,who: str=Depends(user)):
        player_row(player_id);access_service.reopen(player_id)
        db.log('',who,'Minecraft claim reopened',{'player_id':player_id})
        return public_player(player_row(player_id))

    def poll_access(sid,row,now):
        if not db.one('SELECT 1 FROM player_servers a JOIN players p ON p.id=a.player_id WHERE a.server_id=? AND p.revoked=0',(sid,)):
            return
        state=dk.status(sid)
        if state.get('state')!='running':return
        # Start at the first observation, not historic logs from before ownership claims.
        key='access_cursor:'+sid
        cursor=float(db.get_meta(key) or now)
        text=dk.logs_since(sid,cursor)
        access_service.consume(sid,row,text,now)
        db.set_meta(key,str(now))
        for p in db.q('SELECT * FROM players WHERE proven_at IS NOT NULL AND revoked=0'):
            access_service.apply(dict(p))

    def background(fn, *args) -> None:
        """Emails go out on their own thread: a slow mail server never holds up a click."""
        def go():
            try:
                fn(*args)
            except Exception as e:   # noqa: BLE001
                log.warning("background email failed: %s", e)
        threading.Thread(target=go, name="mail", daemon=True).start()

    def mail_admin(subject: str, text: str, title: str, body: str, kicker: str, preheader: str,
                   anchor: str = "#requests", label: str = "Open Players") -> None:
        """Access emails to the admin(s), unless switched off in Settings > Email."""
        to = mon.recipients()
        if not to or db.get_meta("access_emails") == "0" or not mail_ready():
            return
        admin_url = db.get_meta("admin_url")
        if admin_url:
            body += emails.button(f"{admin_url}/{anchor}", label)
        send_mail(mon.notify_cfg(), to, subject, text, emails.layout(
            title=title, kicker=kicker, body=body, preheader=preheader,
            footer="You're getting these because access emails are on in Mudhut &rsaquo; Settings &rsaquo; Email."))

    def mail_named(p: dict, added: list[str], old_name: str) -> None:
        h = html_escape
        what = f"changed their Minecraft account from {old_name} to {p['mc_name']}" if old_name else \
            f"{'proved' if p.get('proven_at') else 'saved (not yet proven)'} their Minecraft name: {p['mc_name']}"
        lines = [f"{p['name']} {what}.", f"UUID: {p['mc_uuid']}"]
        body = (emails.p(f"<b>{h(p['name'])}</b> {h(what)}.")
                + emails.stat_grid([("Player", p["name"]), ("Minecraft", p["mc_name"])], cols=2)
                + emails.p(f"UUID <span style='font-family:{emails.MONO};font-size:13px'>{h(p['mc_uuid'])}</span>",
                           muted=True, size=13, margin="6px 0 0"))
        if added:
            lines.append("Whitelisted automatically (they're assigned to): " + ", ".join(added))
            body += emails.callout("ok", "Whitelisted automatically", "They're assigned to " + ", ".join(
                f"<b>{h(n)}</b>" for n in added) + ", so they can join now.")
        else:
            lines.append("A saved name is not ownership proof. Try an assigned online-mode server; if asleep, try again in a minute.")
            body += emails.callout("info", "Waiting for first join",
                                   "An authenticated join attempt on an assigned online-mode server proves the name.")
        if old_name:
            body += emails.callout("warn", "A different account",
                                   "Their old account keeps any whitelist spots it had - remove those if they shouldn't stay.")
        mail_admin(f"[Mudhut] {p['name']} {'changed' if old_name else 'added'} their Minecraft name ({p['mc_name']})",
                   "\n".join(lines), f"{p['name']} is ready to play" if not old_name else f"{p['name']} switched accounts",
                   body, "Minecraft name", f"{p['name']} = {p['mc_name']}")

    def refresh_names() -> int:
        """Daily: names can change, UUIDs can't. Bring every stored name up to date so a
        renamed player still shows up as themselves. Returns how many changed."""
        uuids = {r["mc_uuid"] for r in db.q("SELECT mc_uuid FROM players WHERE mc_uuid!=''")}
        uuids |= {r["uuid"] for r in db.q("SELECT DISTINCT uuid FROM people")}
        changed = 0
        touched: set[str] = set()
        for u in sorted(uuids):
            try:
                name = name_lookup(u)
            except mojang.LookupError_:
                continue
            db.x("INSERT OR IGNORE INTO player_names(uuid,name) SELECT lower(mc_uuid),mc_name FROM players WHERE lower(mc_uuid)=lower(?) AND mc_name!=''",(u,))
            db.x('INSERT OR IGNORE INTO player_names(uuid,name) VALUES(?,?)',(u.lower(),name))
            if db.x("UPDATE players SET mc_name=? WHERE mc_uuid=? AND mc_name!=?", (name, u, name)):
                changed += 1
            for r in db.q("SELECT server_id FROM people WHERE uuid=? AND name!=?", (u, name)):
                touched.add(r["server_id"])
            db.x("UPDATE people SET name=? WHERE uuid=? AND name!=?", (name, u, name))
        for row in server_rows():
            if row["id"] in touched:
                try:
                    sync_files(row["id"], settings_of(row))
                except Exception as e:   # noqa: BLE001 - a name is cosmetic; never fail the job
                    log.warning("name refresh: couldn't rewrite lists for %s: %s", row["id"], e)
        return changed

    app.state.refresh_names = refresh_names

    # ---- player page ------------------------------------------------------------------
    def player(request: Request) -> dict:
        """The logged-in player - or the admin, who may preview the player page."""
        pid = request.session.get("player_id")
        if pid:
            r = db.one("SELECT * FROM players WHERE id=? AND revoked=0 AND pw_hash IS NOT NULL", (pid,))
            # session_ver changes on password change/reset or disable: every other device is signed out.
            # created_at pins the session to this player: SQLite reuses the id of a deleted
            # newest row, so a deleted player's cookie would otherwise match the next player.
            if (r is not None and request.session.get("player_ver") == r["session_ver"]
                    and request.session.get("player_since") == r["created_at"]):
                if not r["last_seen"] or time.time() - r["last_seen"] > 300:
                    db.x("UPDATE players SET last_seen=? WHERE id=?", (time.time(), pid))
                return dict(r)
        name = session_user(request)
        # Only a full admin previews the player page with every power: player-page and manager routes trust
        # me["admin"] outright. A moderator's limits live on the admin routes, so on the player page they are
        # nobody until they sign in with a player account (before 0.49.2 they got full admin powers here).
        if name and staff_of(name)["role"] == "admin":
            return {"id": 0, "name": name, "username": name, "mc_name": "", "mc_uuid": "", "admin": True}
        if name:
            raise HTTPException(401, "Moderators see the player page with a player account - sign in with yours")
        raise HTTPException(401, "Sign in to see the servers")

    def visible_to(me: dict, server_id: str, s: ServerSettings) -> bool:
        """A player sees only the worlds an admin gave them (an admin previewing sees all). Nothing else makes a
        world visible: not asking for it, not `show_to_players`."""
        return bool(me.get("admin")) or server_id in assigned_ids(me["id"])

    def seen_server(me: dict, server_id: str) -> dict:
        """The server row for someone who may see it. A world they cannot see answers exactly like one that does
        not exist, so a guessed id never confirms a name."""
        row = server_or_none(server_id)
        if row is None or not visible_to(me, server_id, settings_of(row)):
            raise HTTPException(404, "No such server")
        return row

    def sign_in_player(request: Request, player_id: int, identity: Optional[dict] = None) -> None:
        r = identity or db.one("SELECT session_ver, created_at FROM players WHERE id=?", (player_id,))
        request.session["player_id"] = player_id
        request.session["player_ver"] = r["session_ver"]
        request.session["player_since"] = r["created_at"]

    def invite_row(token: str) -> dict:
        r = db.one("SELECT * FROM players WHERE token_hash=? AND revoked=0 AND token_expires > ?",
                   (_hash(token), time.time()))
        if r is None:
            raise HTTPException(404, "This link has expired or was already used - ask the admin for a new one")
        return dict(r)

    @app.get("/join/{token}", include_in_schema=False)
    def join(token: str):
        if db.one("SELECT 1 FROM players WHERE token_hash=? AND revoked=0 AND token_expires > ?",
                  (_hash(token), time.time())) is None:
            return page("play.html", status_code=404)
        # The fragment never reaches a server or proxy log.
        return RedirectResponse(f"/play#invite={token}", status_code=303)

    @app.post("/api/play/invite")
    def invite_info(body: InviteBody):
        r = invite_row(body.token)
        return {"name": r["name"], "username": r["username"] or "", "reset": bool(r["pw_hash"])}

    @app.post("/api/play/setup")
    def setup_account(body: SetupAccountBody, request: Request):
        """Finish an invite (choose username + password) or a password reset."""
        r = invite_row(body.token)
        username = r["username"]
        if not r["pw_hash"]:
            username = body.username.strip()
            if not PLAYER_USERNAME.match(username):
                raise HTTPException(400, "Username: 3-20 letters, numbers, _ . or -")
            clash = db.one("SELECT 1 FROM players WHERE lower(username)=? AND id!=?", (username.lower(), r["id"]))
            if clash or db.one("SELECT 1 FROM users WHERE lower(username)=?", (username.lower(),)):
                raise HTTPException(409, "That username is taken - try another")
        changed = db.x("UPDATE players SET username=?, pw_hash=?, token_hash=NULL, token_expires=NULL, "
                       "session_ver=session_ver+1 WHERE id=? AND created_at=? AND token_hash=? "
                       "AND token_expires>? AND revoked=0",
                       (username, auth.hash_password(body.password), r["id"], r["created_at"], _hash(body.token), time.time()))
        if changed != 1:
            raise HTTPException(409, "This link was already used, expired or revoked")
        sign_in_player(request, r["id"], {**r, "session_ver": r["session_ver"] + 1})
        if r["pw_hash"]:
            notify_changed({**r, "username": username})
        return {"ok": True, "username": username}

    @app.post("/api/play/login")
    def play_login(body: LoginBody, request: Request):
        key = "player:" + body.username.strip().lower()
        if player_throttle.blocked(key):
            raise HTTPException(429, "Too many attempts - wait 10 minutes")
        r = db.one("SELECT * FROM players WHERE lower(username)=? AND pw_hash IS NOT NULL",
                   (body.username.strip().lower(),))
        if r is None or not auth.check_password(body.password, r["pw_hash"]):
            player_throttle.fail(key)
            raise HTTPException(401, "Wrong username or password")
        player_throttle.clear(key)
        if r["revoked"]:
            raise HTTPException(403, "Your account is switched off - ask the admin")
        sign_in_player(request, r["id"], dict(r))
        return {"ok": True}

    @app.post("/api/play/password")
    def play_password(body: PasswordBody, request: Request, me: dict = Depends(player)):
        if me.get("admin"):
            raise HTTPException(400, "Change the admin password from the admin page")
        if not auth.check_password(body.current, me["pw_hash"]):
            raise HTTPException(400, "Your current password is wrong")
        # Hashing is slow: only change the row if it's still this exact account and
        # nothing changed meanwhile (deleted + id reused, reset, other device's change).
        changed = db.x("UPDATE players SET pw_hash=?, session_ver=session_ver+1 WHERE id=? AND created_at=? "
                       "AND session_ver=? AND pw_hash=? AND revoked=0",
                       (auth.hash_password(body.new), me["id"], me["created_at"], me["session_ver"], me["pw_hash"]))
        if changed != 1:
            raise HTTPException(409, "Your account changed while saving - sign in again and retry")
        # Stay signed in here, everywhere else is signed out.
        sign_in_player(request, me["id"], {**me, "session_ver": me["session_ver"] + 1})
        notify_changed(me)
        return {"ok": True}

    mc_throttle = auth.Throttle(limit=20)

    def player_lookup(me: dict, name: str) -> dict:
        if me.get("admin"):
            raise HTTPException(400, "The admin preview has no player account")
        key = f"mc:{me['id']}"
        if mc_throttle.blocked(key):
            raise HTTPException(429, "Too many lookups - wait 10 minutes")
        mc_throttle.fail(key)   # every lookup counts: it costs a call to Mojang
        try:
            return lookup(name)
        except mojang.LookupError_ as e:
            raise HTTPException(400, str(e)) from e

    @app.post("/api/play/mc/check")
    def play_mc_check(body: McNameBody, me: dict = Depends(player)):
        """Find the account so the player can see its head and say 'that's me'."""
        acct = player_lookup(me, body.name)
        return {"name": acct["name"], "uuid": acct["uuid"]}

    @app.post("/api/play/mc")
    def play_mc_set(body: McNameBody, me: dict = Depends(player)):
        """The player confirms their Minecraft account. They're whitelisted at once on
        every server they're assigned to, and the admin gets an email."""
        acct=player_lookup(me,body.name)
        if me['proven_at'] and acct['uuid']!=me['mc_uuid']:
            raise HTTPException(409,'A proven Minecraft identity cannot be replaced')
        if db.one('SELECT 1 FROM players WHERE lower(mc_uuid)=lower(?) AND id!=? AND proven_at IS NOT NULL',(acct['uuid'],me['id'])):
            db.x('UPDATE players SET claim_error=? WHERE id=?',('Minecraft identity already proven by another player',me['id']))
            db.log('','Mudhut','Minecraft claim refused',{'player_id':me['id']})
            raise HTTPException(409,'That Minecraft account is already proven by another player')
        changed=acct['uuid']!=me['mc_uuid'] or not me['mc_name']
        if not me['proven_at']:
            db.x('UPDATE players SET mc_name=?,mc_uuid=? WHERE id=?',(acct['name'],acct['uuid'],me['id']))
            if changed or me['claim_expires']<time.time():access_service.reopen(me['id'])
        if changed:
            background(mail_named,player_row(me['id']),[],me['mc_name'])
        return {'ok':True,'mc_name':acct['name'],'changed':changed,'whitelisted_on':[], 'proven':bool(me['proven_at'])}

    @app.post('/api/play/mc/claim')
    def play_reopen_claim(me: dict=Depends(player)):
        if me.get('admin'):raise HTTPException(400,'Use a player account')
        access_service.reopen(me['id']);return {'ok':True}

    @app.post("/api/play/{server_id}/request")
    def play_request(server_id: str, me: dict = Depends(player)):
        raise HTTPException(410, "Ask on the Requests page")

    # ---- requests: "can we have this mod / a new server?" -----------------------------
    SUGGEST_WAITING_MAX = 5   # open requests per player, so one account can't flood the admin
    OPEN = "('waiting','planned')"   # a planned request is still open: it can be backed, replied to and withdrawn
    REPLIES_MAX = 30

    def server_or_none(server_id: str):
        r = db.one("SELECT * FROM servers WHERE id=?", (server_id,)) if server_id else None
        return dict(r) if r else None

    def vote_names(suggestion_id: int) -> list[str]:
        return [v["name"] for v in db.q("SELECT p.name FROM suggestion_votes v JOIN players p ON p.id=v.player_id "
                                        "WHERE v.suggestion_id=? ORDER BY v.created_at", (suggestion_id,))]

    def replies_of(suggestion_id: int) -> list[dict]:
        return [{"author": x["author"], "admin": x["player_id"] is None, "body": x["body"], "at": x["created_at"]}
                for x in db.q("SELECT * FROM suggestion_replies WHERE suggestion_id=? ORDER BY created_at, id", (suggestion_id,))]

    def suggestion_view(r) -> dict:
        row = server_or_none(r["server_id"])
        return {"id": r["id"], "kind": r["kind"], "server_id": r["server_id"], "votes": len(vote_names(r["id"])) + 1,
                "server": settings_of(row).name if row else "", "title": r["title"], "link": r["link"],
                "note": r["note"], "state": r["state"], "reason": r["reason"], "project": r["project"],
                "created_at": r["created_at"], "decided_at": r["decided_at"], "replies": replies_of(r["id"])}

    def mod_link(link: str) -> tuple[str, str]:
        """(site, slug) for a Modrinth or CurseForge mod page, else ('', '')."""
        m = re.match(r"^https?://(?:www\.)?modrinth\.com/(?:mod|plugin|datapack)/([A-Za-z0-9_.-]{2,64})/?", link or "")
        if m:
            return "modrinth", m.group(1)
        m = re.match(r"^https?://(?:www\.)?curseforge\.com/minecraft/mc-mods/([A-Za-z0-9_-]{2,80})/?", link or "")
        return ("curseforge", m.group(1)) if m else ("", "")

    @app.post("/api/play/suggestions")
    def play_suggest(body: SuggestBody, me: dict = Depends(player)):
        if me.get("admin"):
            raise HTTPException(400, "The admin preview has no player account")
        title = " ".join(body.title.split())
        server_id = ""
        if body.kind in ("mod", "problem"):
            row = server_or_none(body.server_id)
            if row is None or not visible_to(me, row["id"], settings_of(row)):
                raise HTTPException(404, "Pick the server you want the mod on" if body.kind == "mod" else "Pick the server with the problem")
            server_id = row["id"]
        dup = db.one(f"SELECT * FROM suggestions WHERE kind=? AND server_id=? AND lower(title)=lower(?) AND state IN {OPEN} "
                     "ORDER BY id LIMIT 1", (body.kind, server_id, title))
        if dup:
            if dup["player_id"] != me["id"]:       # someone already asked: count this as a "me too" instead of a second row
                db.x("INSERT OR IGNORE INTO suggestion_votes(suggestion_id, player_id, created_at) VALUES(?,?,?)",
                     (dup["id"], me["id"], time.time()))
            return {"ok": True, "id": dup["id"], "state": "waiting", "joined": dup["player_id"] != me["id"]}
        waiting = db.one(f"SELECT count(*) AS n FROM suggestions WHERE player_id=? AND state IN {OPEN}", (me["id"],))["n"]
        if waiting >= SUGGEST_WAITING_MAX:
            raise HTTPException(429, f"You already have {SUGGEST_WAITING_MAX} requests waiting - give the admin a chance first")
        site, slug = mod_link(body.link) if body.kind == "mod" else ("", "")
        rid = db.insert("INSERT INTO suggestions(player_id, kind, server_id, title, link, note, created_at, project) VALUES(?,?,?,?,?,?,?,?)",
                        (me["id"], body.kind, server_id, title, body.link, body.note.strip(), time.time(),
                         slug if site == "modrinth" else ""))
        db.log(server_id, f"player:{me['name']}", "request made", {"kind": body.kind, "title": title})
        background(mail_suggestion, dict(me), body.kind, title, server_id)
        return {"ok": True, "id": rid, "state": "waiting"}

    @app.get("/api/play/suggestions")
    def play_suggestions(me: dict = Depends(player)):
        if me.get("admin"):
            return []
        return [{**suggestion_view(r), "mine": r["player_id"] == me["id"]} for r in db.q(
            "SELECT * FROM suggestions WHERE (player_id=? OR id IN (SELECT suggestion_id FROM suggestion_votes WHERE player_id=?)) "
            "AND state!='withdrawn' ORDER BY id DESC LIMIT 30", (me["id"], me["id"]))]

    @app.get("/api/play/wanted")
    def play_wanted(me: dict = Depends(player)):
        """Other people's waiting requests I could back: new servers, and mods for servers I can see."""
        if me.get("admin"):
            return []
        out = []
        for r in db.q(f"SELECT * FROM suggestions WHERE state IN {OPEN} AND player_id!=? ORDER BY id DESC LIMIT 60", (me["id"],)):
            if r["kind"] in ("mod", "problem"):
                row = server_or_none(r["server_id"])
                if row is None or not visible_to(me, row["id"], settings_of(row)):
                    continue
            v = suggestion_view(r)
            names = vote_names(r["id"])
            out.append({"id": v["id"], "kind": v["kind"], "title": v["title"], "server": v["server"], "votes": len(names) + 1,
                        "voted": me["name"] in names, "state": v["state"]})
        return out[:30]

    def vote_target(suggestion_id: int, me: dict):
        if me.get("admin"):
            raise HTTPException(400, "The admin preview has no player account")
        r = db.one(f"SELECT * FROM suggestions WHERE id=? AND state IN {OPEN}", (suggestion_id,))
        if r is None:
            raise HTTPException(404, "That request isn't waiting any more")
        if r["player_id"] == me["id"]:
            raise HTTPException(409, "That one is yours already")
        if r["kind"] in ("mod", "problem"):
            row = server_or_none(r["server_id"])
            if row is None or not visible_to(me, row["id"], settings_of(row)):
                raise HTTPException(404, "That request isn't waiting any more")
        return r

    @app.post("/api/play/suggestions/{suggestion_id}/vote")
    def play_vote(suggestion_id: int, me: dict = Depends(player)):
        vote_target(suggestion_id, me)
        db.x("INSERT OR IGNORE INTO suggestion_votes(suggestion_id, player_id, created_at) VALUES(?,?,?)",
             (suggestion_id, me["id"], time.time()))
        return {"ok": True, "votes": len(vote_names(suggestion_id)) + 1}

    @app.delete("/api/play/suggestions/{suggestion_id}/vote")
    def play_unvote(suggestion_id: int, me: dict = Depends(player)):
        vote_target(suggestion_id, me)
        db.x("DELETE FROM suggestion_votes WHERE suggestion_id=? AND player_id=?", (suggestion_id, me["id"]))
        return {"ok": True, "votes": len(vote_names(suggestion_id)) + 1}

    @app.delete("/api/play/suggestions/{suggestion_id}")
    def play_withdraw(suggestion_id: int, me: dict = Depends(player)):
        n = db.x(f"UPDATE suggestions SET state='withdrawn', decided_at=?, decided_by='player' "
                 f"WHERE id=? AND player_id=? AND state IN {OPEN}", (time.time(), suggestion_id, me["id"]))
        if not n:
            raise HTTPException(404, "That request isn't waiting any more")
        return {"ok": True}

    def mail_suggestion(p: dict, kind: str, title: str, server_id: str) -> None:
        h = html_escape
        row = server_or_none(server_id)
        where = settings_of(row).name if row else ""
        what = (f"the mod <b>{h(title)}</b> on <b>{h(where)}</b>" if kind == "mod"
                else f"you to look at a problem on <b>{h(where)}</b>: <b>{h(title)}</b>" if kind == "problem"
                else f"a new server or modpack: <b>{h(title)}</b>")
        mail_admin(f"[Mudhut] {p['name']} " + ("reported a problem" if kind == "problem" else "made a request"),
                   f"{p['name']} asked for {title}" + (f" on {where}" if where else "") + ".\nSee it under Requests.",
                   f"{p['name']} made a request", emails.p(f"<b>{h(p['name'])}</b> would like {what}."), "Request",
                   f"{p['name']} asked for {title}", anchor="#suggestions", label="Open Requests")

    def mail_suggestion_decision(p: dict, title: str, state: str, reason: str, kind: str = "mod", backer: bool = False) -> None:
        if not p.get("email") or not mail_ready():
            return
        h = html_escape
        whose = "The request you backed" if backer else "Your request"
        what = {"done": "has been fixed." if kind == "problem" else "has been taken care of.",
                "declined": "isn't going ahead right now.",
                "planned": "is planned - the admin is on it."}[state]
        tail = {"done": " - fixed!" if kind == "problem" else " - done!", "declined": " - not this time", "planned": " - planned"}[state]
        subject = f"{whose}: {title}{tail}"
        text = (f"Hi {p['name']},\n\n{whose} for {title} {what}"
                + (f"\n\n{reason}" if reason else "") + f"\n\nSee your requests: {db.get_meta('public_url')}/play")
        body = emails.p(f"{whose} for <b>{h(title)}</b> {h(what)}") + (emails.p(h(reason)) if reason else "")
        mail_player_alert([p["email"]], subject, text, body=body)

    def tell_everyone(r, state: str, reason: str) -> None:
        """The asker and everyone who backed the request hear the answer."""
        asker = db.one("SELECT * FROM players WHERE id=?", (r["player_id"],))
        if asker:
            mail_suggestion_decision(dict(asker), r["title"], state, reason, r["kind"])
        for b in db.q("SELECT p.* FROM suggestion_votes v JOIN players p ON p.id=v.player_id WHERE v.suggestion_id=?", (r["id"],)):
            mail_suggestion_decision(dict(b), r["title"], state, reason, r["kind"], backer=True)

    def mail_reply(r, to: dict, author: str, text_body: str) -> None:
        if not to.get("email") or not mail_ready():
            return
        h = html_escape
        subject = f"{author} replied about {r['title']}"
        mail_player_alert([to["email"]], subject,
                          f"{author} wrote about {r['title']}:\n\n{text_body}\n\nAnswer on the player page: {db.get_meta('public_url')}/play",
                          body=emails.p(f"<b>{h(author)}</b> wrote about <b>{h(r['title'])}</b>:")
                          + emails.p(h(text_body))
                          + (emails.button(db.get_meta("public_url") + "/play#requests", "Open Requests") if db.get_meta("public_url") else ""))

    @app.get("/api/suggestions")
    def list_suggestions(who: str = Depends(user)):
        out = []
        for r in db.q("SELECT s.*, p.name AS player FROM suggestions s JOIN players p ON p.id=s.player_id "
                      f"WHERE s.state!='withdrawn' ORDER BY (s.state IN {OPEN}) DESC, COALESCE(s.decided_at, s.created_at) DESC LIMIT 200"):
            v = suggestion_view(r)
            row = server_or_none(r["server_id"])
            v["player"] = r["player"]
            v["backers"] = vote_names(r["id"])
            v["pack"] = bool(row and settings_of(row).pack_source == "custom")
            out.append(v)
        return out

    @app.post("/api/suggestions/{suggestion_id}/decide")
    def decide_suggestion(suggestion_id: int, body: SuggestDecideBody, who: str = Depends(user)):
        r = db.one("SELECT * FROM suggestions WHERE id=?", (suggestion_id,))
        if r is None or r["state"] == "withdrawn":
            raise HTTPException(404, "No such request")
        db.x("UPDATE suggestions SET state=?, reason=?, decided_at=?, decided_by=? WHERE id=?",
             (body.state, body.reason.strip(), time.time(), who, suggestion_id))
        db.log(r["server_id"], who, "request " + body.state, {"title": r["title"]})
        if body.state != r["state"] and r["state"] in ("waiting", "planned"):
            background(tell_everyone, dict(r), body.state, body.reason.strip())
        return {"ok": True}

    def add_reply(r, me_id, author: str, text_body: str) -> None:
        if r["state"] == "withdrawn":
            raise HTTPException(404, "No such request")
        if db.one("SELECT count(*) AS n FROM suggestion_replies WHERE suggestion_id=?", (r["id"],))["n"] >= REPLIES_MAX:
            raise HTTPException(429, "This request has a lot of replies already - talk it over in your group chat")
        db.insert("INSERT INTO suggestion_replies(suggestion_id, player_id, author, body, created_at) VALUES(?,?,?,?,?)",
                  (r["id"], me_id, author, " ".join(text_body.split())[:500], time.time()))

    @app.post("/api/suggestions/{suggestion_id}/replies")
    def admin_reply(suggestion_id: int, body: ReplyBody, who: str = Depends(user)):
        r = db.one("SELECT * FROM suggestions WHERE id=?", (suggestion_id,))
        if r is None:
            raise HTTPException(404, "No such request")
        add_reply(r, None, who, body.body)
        asker = db.one("SELECT * FROM players WHERE id=?", (r["player_id"],))
        if asker:
            background(mail_reply, dict(r), dict(asker), who, body.body)
        return {"ok": True, "replies": replies_of(suggestion_id)}

    @app.post("/api/play/suggestions/{suggestion_id}/replies")
    def player_reply(suggestion_id: int, body: ReplyBody, me: dict = Depends(player)):
        if me.get("admin"):
            raise HTTPException(400, "Answer from the admin page")
        r = db.one("SELECT * FROM suggestions WHERE id=?", (suggestion_id,))
        backed = r and db.one("SELECT 1 FROM suggestion_votes WHERE suggestion_id=? AND player_id=?", (suggestion_id, me["id"]))
        if r is None or (r["player_id"] != me["id"] and not backed):
            raise HTTPException(404, "No such request")
        add_reply(r, me["id"], me["name"], body.body)
        background(lambda: mail_admin(f"[Mudhut] {me['name']} replied about {r['title']}", f"{me['name']}: {body.body}",
                                      f"{me['name']} replied", emails.p(f"<b>{html_escape(me['name'])}</b> wrote about "
                                      f"<b>{html_escape(r['title'])}</b>:") + emails.p(html_escape(body.body)),
                                      "Request", body.body[:80], anchor="#suggestions", label="Open Requests"))
        return {"ok": True, "replies": replies_of(suggestion_id)}

    MODCHECK: dict = {}      # (server, link) -> (when, answer): players type and retype links

    @app.get("/api/play/modcheck")
    def play_modcheck(server_id: str, link: str, me: dict = Depends(player)):
        """Before asking: is this mod real, and does it have a version for this server's Minecraft + loader?"""
        row = server_or_none(server_id)
        if row is None or not visible_to(me, row["id"], settings_of(row)):
            raise HTTPException(404, "Pick a server first")
        site, slug = mod_link(link.strip())
        if not site:
            return {"ok": False, "message": "Paste a Modrinth or CurseForge mod page to check it."}
        s = live_settings(row)
        key = (row["id"], s.version, s.type, site, slug.lower())
        hit = MODCHECK.get(key)
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        if site == "curseforge":
            out = {"ok": True, "site": site, "slug": slug, "title": slug.replace("-", " ").title(), "icon": None, "fits": None,
                   "message": "CurseForge mods are checked by the admin."}
        else:
            try:
                proj = mods._project(slug, mods._get)
                try:
                    mods.loaders_for(s.type)
                    plain = False
                except mods.ModError:
                    plain = True        # a vanilla/Paper server can't take a mod at all
                fits = False if plain else bool(mods.versions_of(proj["id"], s.version, s.type))
                out = {"ok": True, "site": site, "slug": proj["slug"], "title": proj["title"], "icon": proj.get("icon_url"),
                       "summary": (proj.get("description") or "")[:200], "fits": fits,
                       "message": (f"{s.name} runs plain Minecraft, which can't take mods. Ask for a modded server instead." if plain
                                   else f"Has a version for {s.name} (Minecraft {s.version}, {s.type.title()})." if fits
                                   else f"No version for Minecraft {s.version} on {s.type.title()} yet, so it can't be added to {s.name} right now.")}
            except mods.ModError as e:
                out = {"ok": False, "message": str(e)}
            except Exception:   # noqa: BLE001 - Modrinth down or the slug doesn't exist
                out = {"ok": False, "message": "Couldn't find that mod on Modrinth. Check the link."}
        if len(MODCHECK) > 500:
            MODCHECK.clear()
        MODCHECK[key] = (time.time(), out)
        return out

    # ---- events and news on the player page -------------------------------------------
    EVENT_KEEP = 6 * 3600          # an event stays up this long after it starts
    NEWS_KEEP = 14 * 86400         # news (no date) shows for two weeks

    def event_view(e, me: Optional[dict] = None) -> dict:
        going = db.q("SELECT p.id, p.name, p.mc_name FROM event_rsvps r JOIN players p ON p.id=r.player_id "
                     "WHERE r.event_id=? ORDER BY r.created_at", (e["id"],))
        row = server_or_none(e["server_id"])
        return {"id": e["id"], "title": e["title"], "body": e["body"], "server_id": e["server_id"],
                "server": settings_of(row).name if row else "", "starts_at": e["starts_at"], "created_at": e["created_at"],
                "going": [{"name": g["name"], "mc_name": g["mc_name"]} for g in going],
                "me_going": bool(me and any(g["id"] == me.get("id") for g in going)), "mailed": bool(e["mailed_at"])}

    def events_for(me: dict) -> list[dict]:
        now = time.time()
        out = []
        for e in db.q("SELECT * FROM events WHERE (starts_at IS NULL AND created_at > ?) OR (starts_at > ?) "
                      "ORDER BY COALESCE(starts_at, created_at)", (now - NEWS_KEEP, now - EVENT_KEEP)):
            row = server_or_none(e["server_id"])
            if e["server_id"] and (row is None or not visible_to(me, row["id"], settings_of(row))):
                continue
            out.append(event_view(e, me))
        # dated events soonest first, then news newest first
        return sorted([x for x in out if x["starts_at"]], key=lambda x: x["starts_at"]) + \
            sorted([x for x in out if not x["starts_at"]], key=lambda x: -x["created_at"])

    def mail_event(event_id: int) -> None:
        e = db.one("SELECT * FROM events WHERE id=?", (event_id,))
        if e is None or not mail_ready():
            return
        h = html_escape
        when = (dt.datetime.fromtimestamp(e["starts_at"], mon.tz).strftime("%A %d %B, %H:%M") if e["starts_at"] else "")
        url = db.get_meta("public_url")
        for p in db.q("SELECT * FROM players WHERE revoked=0 AND email!='' AND pw_hash IS NOT NULL"):
            if e["server_id"] and e["server_id"] not in assigned_ids(p["id"]):
                continue
            subject = e["title"] + (f" - {when}" if when else "")
            mail_player_alert([p["email"]], subject,
                              f"{e['title']}\n{when}\n\n{e['body']}\n\n{url}/play",
                              title=e["title"], kicker="Event" if when else "News",
                              body=(emails.p(f"<b>{h(when)}</b>") if when else "") + emails.p(h(e["body"]).replace("\n", "<br>"))
                              + (emails.button(url + "/play", "Open the player page") if url else ""))

    def save_event(body: EventBody, who: str, event_id: Optional[int] = None) -> int:
        if body.server_id and server_or_none(body.server_id) is None:
            raise HTTPException(404, "No such server")
        title, text = " ".join(body.title.split()), body.body.strip()
        # Check email works BEFORE saving: refusing after the save left the post live, and pressing Publish
        # again (after seeing the error) posted it twice.
        already_mailed = event_id is not None and (db.one("SELECT mailed_at FROM events WHERE id=?", (event_id,)) or {"mailed_at": 1})["mailed_at"]
        if body.email and not already_mailed and not mail_ready():
            raise HTTPException(400, "Email isn't set up yet, so nothing was posted. Set up email in Settings, or untick \"Email the players too\" to post without it.")
        is_new = event_id is None
        if is_new:
            event_id = db.insert("INSERT INTO events(title, body, server_id, starts_at, created_at, created_by) VALUES(?,?,?,?,?,?)",
                                 (title, text, body.server_id, body.starts_at, time.time(), who))
        else:
            if not db.x("UPDATE events SET title=?, body=?, server_id=?, starts_at=? WHERE id=?",
                        (title, text, body.server_id, body.starts_at, event_id)):
                raise HTTPException(404, "No such event")
        db.log(body.server_id, who, "event posted" if is_new else "event changed", {"title": title})
        if body.email and not db.one("SELECT mailed_at FROM events WHERE id=?", (event_id,))["mailed_at"]:
            db.x("UPDATE events SET mailed_at=? WHERE id=?", (time.time(), event_id))
            background(mail_event, event_id)
        return event_id

    @app.get("/api/events")
    def list_events(who: str = Depends(user)):
        return [event_view(e) for e in db.q("SELECT * FROM events ORDER BY COALESCE(starts_at, created_at) DESC LIMIT 100")]

    @app.post("/api/events")
    def create_event(body: EventBody, who: str = Depends(user)):
        return {"ok": True, "id": save_event(body, who)}

    @app.put("/api/events/{event_id}")
    def update_event(event_id: int, body: EventBody, who: str = Depends(user)):
        return {"ok": True, "id": save_event(body, who, event_id)}

    @app.delete("/api/events/{event_id}")
    def delete_event(event_id: int, who: str = Depends(user)):
        if not db.x("DELETE FROM events WHERE id=?", (event_id,)):
            raise HTTPException(404, "No such event")
        return {"ok": True}

    def rsvp_target(event_id: int, me: dict):
        if me.get("admin"):
            raise HTTPException(400, "The admin preview has no player account")
        e = next((x for x in events_for(me) if x["id"] == event_id), None)
        if e is None or not e["starts_at"]:
            raise HTTPException(404, "No such event")
        return e

    @app.post("/api/play/events/{event_id}/rsvp")
    def rsvp(event_id: int, me: dict = Depends(player)):
        rsvp_target(event_id, me)
        db.x("INSERT OR IGNORE INTO event_rsvps(event_id, player_id, created_at) VALUES(?,?,?)", (event_id, me["id"], time.time()))
        return {"ok": True}

    @app.delete("/api/play/events/{event_id}/rsvp")
    def unrsvp(event_id: int, me: dict = Depends(player)):
        rsvp_target(event_id, me)
        db.x("DELETE FROM event_rsvps WHERE event_id=? AND player_id=?", (event_id, me["id"]))
        return {"ok": True}

    # ---- people: profiles, and "email me when a friend joins / a server is back" -----------
    def my_server_ids(me: dict) -> set[str]:
        if me.get("admin"):
            return {r["id"] for r in db.q("SELECT id FROM servers")}
        return assigned_ids(me["id"])

    def people_for(me: dict) -> list[dict]:
        """Players with a proven Minecraft name who share a server with me. Someone who hides their
        statistics is left out (except to themselves)."""
        mine = my_server_ids(me)
        out = []
        for p in db.q("SELECT * FROM players WHERE revoked=0 AND proven_at IS NOT NULL AND mc_name!='' ORDER BY lower(name)"):
            self_ = p["id"] == me.get("id")
            if p["stats_hidden"] and not self_:
                continue
            shared = assigned_ids(p["id"]) & mine
            if not shared and not self_:
                continue
            out.append({"p": dict(p), "shared": shared, "self": self_})
        return out

    def week_day(days_back: int) -> str:
        return (dt.datetime.now(mon.tz).date() - dt.timedelta(days=days_back)).isoformat()

    def online_now(names_lower: set[str]) -> dict[str, list[str]]:
        """lower name -> ids of the servers they're on right now (from the monitor's last look)."""
        out: dict[str, list[str]] = {}
        for sid, names in getattr(mon, "_online", {}).items():
            for n in names or ():
                if n.lower() in names_lower:
                    out.setdefault(n.lower(), []).append(sid)
        return out

    def person_card(x: dict, me: dict, online: dict) -> dict:
        p, shared = x["p"], x["shared"]
        marks = ",".join("?" * len(shared)) or "''"
        week = db.one(f"SELECT COALESCE(sum(seconds),0) AS n FROM playtime WHERE lower(name)=lower(?) AND day>=? AND server_id IN ({marks})",
                      (p["mc_name"], week_day(6), *shared))["n"]
        seen = db.one(f"SELECT max(last_seen) AS t FROM player_seen WHERE lower(name)=lower(?) AND server_id IN ({marks})",
                      (p["mc_name"], *shared))["t"]
        names = sorted(settings_of(server_or_none(sid)).name for sid in shared if server_or_none(sid))
        return {"id": p["id"], "name": p["name"], "mc_name": p["mc_name"], "you": x["self"], "servers": names,
                "week_seconds": week, "last_seen": seen,
                # only servers we share: someone on a server I can't see just looks offline to me
                "online_on": sorted(settings_of(server_or_none(sid)).name for sid in online.get(p["mc_name"].lower(), [])
                                    if sid in shared and server_or_none(sid))}

    @app.get("/api/play/people")
    def play_people(me: dict = Depends(player)):
        people = people_for(me)
        online = online_now({x["p"]["mc_name"].lower() for x in people})
        watching = {r["target"] for r in db.q("SELECT target FROM watches WHERE player_id=? AND kind='friend'", (me.get("id") or 0,))}
        return [{**person_card(x, me, online), "watching": x["p"]["mc_name"].lower() in watching} for x in people]

    BADGES = [  # (key, title, why, test(totals, extra))
        ("regular", "Regular", "Played on 5 of the last 7 days", lambda t, x: x["days7"] >= 5),
        ("century", "Centurion", "100 hours played", lambda t, x: t["play_seconds"] >= 100 * 3600),
        ("veteran", "Old hand", "Has been playing for 6 months", lambda t, x: x["first_day"] and x["first_day"] <= week_day(182)),
        ("miner", "Deep miner", "10,000 blocks mined", lambda t, x: t["blocks_mined"] >= 10000),
        ("hunter", "Monster hunter", "1,000 mobs defeated", lambda t, x: t["mobs_killed"] >= 1000),
        ("crafter", "Crafter", "5,000 items crafted", lambda t, x: t["items_crafted"] >= 5000),
        ("explorer", "Explorer", "Travelled 100 km", lambda t, x: t["distance_m"] >= 100000),
        ("careful", "Careful", "10 hours played without dying", lambda t, x: x["worlds"] and t["play_seconds"] >= 36000 and t["deaths"] == 0),
        ("worlds", "World hopper", "Plays on 3 or more servers", lambda t, x: x["worlds"] >= 3),
        ("ideas", "Ideas person", "A request of theirs was done", lambda t, x: x["requests_done"] >= 1),
    ]

    @app.get("/api/play/people/{player_id}")
    def play_person(player_id: int, me: dict = Depends(player)):
        x = next((x for x in people_for(me) if x["p"]["id"] == player_id), None)
        if x is None:
            raise HTTPException(404, "No such player, or they keep their statistics private")
        p = x["p"]
        card = person_card(x, me, online_now({p["mc_name"].lower()}))
        totals = {k: 0 for k in ("play_seconds", "deaths", "mobs_killed", "blocks_mined", "items_crafted", "distance_m", "advancement_count")}
        worlds = []
        for sid in sorted(x["shared"]):
            row = server_or_none(sid)
            if row is None or not stats_allowed(me, sid):
                continue
            try:
                view = stats_view(sid, me)
            except Exception:   # noqa: BLE001 - one unreadable world must not hide the rest
                continue
            st = next((q for q in view["players"] if q["name"].lower() == p["mc_name"].lower()), None)
            if st is None:
                continue
            for k in totals:
                totals[k] += st.get(k) or 0
            worlds.append({"server": settings_of(row).name, "play_seconds": st.get("play_seconds") or 0,
                           "deaths": st.get("deaths") or 0, "blocks_mined": st.get("blocks_mined") or 0,
                           "mobs_killed": st.get("mobs_killed") or 0, "last_seen": st.get("last_seen")})
        marks = ",".join("?" * len(x["shared"])) or "''"
        days = {r["day"]: r["s"] for r in db.q(
            f"SELECT day, sum(seconds) AS s FROM playtime WHERE lower(name)=lower(?) AND day>=? AND server_id IN ({marks}) GROUP BY day",
            (p["mc_name"], week_day(13), *x["shared"]))}
        series = [{"day": week_day(i), "seconds": days.get(week_day(i), 0)} for i in range(13, -1, -1)]
        first = db.one(f"SELECT min(day) AS d FROM playtime WHERE lower(name)=lower(?)", (p["mc_name"],))["d"]
        # Mudhut's own minute-by-minute count, for worlds whose stats files are missing or older than Mudhut
        counted = db.one(f"SELECT COALESCE(sum(seconds),0) AS n FROM playtime WHERE lower(name)=lower(?) AND server_id IN ({marks})",
                         (p["mc_name"], *x["shared"]))["n"]
        totals["play_seconds"] = max(totals["play_seconds"], counted)
        extra = {"days7": sum(1 for d in series[-7:] if d["seconds"] >= 60), "first_day": first, "worlds": len(worlds),
                 "requests_done": db.one("SELECT count(*) AS n FROM suggestions WHERE player_id=? AND state='done'", (p["id"],))["n"]}
        badges = [{"key": k, "title": t, "why": w} for k, t, w, test in BADGES if test(totals, extra)]
        watching = bool(db.one("SELECT 1 FROM watches WHERE player_id=? AND kind='friend' AND target=?",
                               (me.get("id") or 0, p["mc_name"].lower())))
        return {**card, "totals": totals, "worlds": worlds, "days": series, "first_day": first, "badges": badges,
                "watching": watching, "can_watch": not x["self"] and not me.get("admin")}

    @app.post("/api/play/watch")
    def play_watch(body: WatchBody, me: dict = Depends(player)):
        if me.get("admin"):
            raise HTTPException(400, "The admin preview has no player account")
        target = body.target.strip()
        if body.kind == "online":
            row = server_or_none(target)
            if row is None or not visible_to(me, row["id"], settings_of(row)):
                raise HTTPException(404, "No such server")
            target = row["id"]
        else:
            if not any(x["p"]["mc_name"].lower() == target.lower() and not x["self"] for x in people_for(me)):
                raise HTTPException(404, "You can only follow people who share a server with you")
            target = target.lower()
        if body.on:
            email_enabled = me.get('email') and (body.kind != 'friend' or me['email_friend_alerts'])
            if not email_enabled and not pushsvc.mine(player_push_key(me)):
                raise HTTPException(400, "Turn on notifications on this device (Account > Notifications) or add an email address first, so Mudhut can tell you")
            if body.kind == 'friend':
                # Claim only while the person is still public. If privacy changed
                # after visibility was checked, a late insert cannot restore a follow.
                db.x("INSERT OR IGNORE INTO watches(player_id,kind,target,created_at) "
                     "SELECT ?,?,?,? WHERE EXISTS(SELECT 1 FROM players WHERE lower(mc_name)=? AND revoked=0 AND stats_hidden=0)",
                     (me['id'], body.kind, target, time.time(), target))
                if not db.one("SELECT 1 FROM players WHERE lower(mc_name)=? AND revoked=0 AND stats_hidden=0", (target,)):
                    raise HTTPException(404, 'You can only follow public people who share a server with you')
            else:
                db.x("INSERT OR IGNORE INTO watches(player_id,kind,target,created_at) VALUES(?,?,?,?)",
                     (me['id'], body.kind, target, time.time()))
        else:
            db.x("DELETE FROM watches WHERE player_id=? AND kind=? AND target=?", (me["id"], body.kind, target))
        return {"ok": True, "on": body.on}

    def player_push_key(me: dict) -> str:
        return f"player:{me['id']}"

    def real_player(me: dict) -> dict:
        if me.get("admin") or not me.get("id"):
            raise HTTPException(400, "The admin preview has no player account")
        return me

    @app.get("/api/play/push")
    def play_push_info(me: dict = Depends(player)):
        """This player's notification devices and the people they follow."""
        real_player(me)
        follows = []
        for w in db.q("SELECT w.target, p.name FROM watches w JOIN players p ON lower(p.mc_name)=w.target "
                      "WHERE w.player_id=? AND w.kind='friend' AND p.revoked=0 AND p.stats_hidden=0 ORDER BY w.target", (me["id"],)):
            follows.append({"mc_name": w["target"], "name": w["name"]})
        allowed = assigned_ids(me['id'])
        servers = [{'id': r['id'], 'name': settings_of(dict(r)).name,
                    'pack_email': bool(db.one("SELECT 1 FROM watches WHERE player_id=? AND kind='pack' AND target=?", (me['id'], r['id'])))}
                   for r in db.q('SELECT * FROM servers ORDER BY id') if r['id'] in allowed]
        return {"public_key": pushsvc.public_key(), "devices": pushsvc.mine(player_push_key(me)),
                "following": follows, "email": bool(me.get("email")),
                "email_friends": bool(me['email_friend_alerts']), 'mail_ready': mail_ready(), 'servers': servers}

    @app.post('/api/play/notifications')
    def play_notification_preferences(body: PlayerNotificationBody, me: dict = Depends(player)):
        real_player(me)
        if (body.email_friends is True or body.pack_email is True) and not me.get('email'):
            raise HTTPException(400, 'Add an email address in Account first')
        if body.pack_email is not None:
            row = server_or_none(body.pack_server)
            if row is None or not visible_to(me, row['id'], settings_of(row)):
                raise HTTPException(404, 'No such server')
        if body.email_friends is not None:
            db.x('UPDATE players SET email_friend_alerts=? WHERE id=?', (int(body.email_friends), me['id']))
        if body.pack_email is True:
            db.x("INSERT OR IGNORE INTO watches(player_id,kind,target,created_at) VALUES(?,'pack',?,?)", (me['id'], body.pack_server, time.time()))
        elif body.pack_email is False:
            db.x("DELETE FROM watches WHERE player_id=? AND kind='pack' AND target=?", (me['id'], body.pack_server))
        return {'ok': True}

    @app.post("/api/play/push/subscribe")
    def play_push_subscribe(body: PushSubscribeBody, request: Request, me: dict = Depends(player)):
        real_player(me)
        try:
            pushsvc.subscribe(player_push_key(me), body.endpoint, body.p256dh, body.auth, [], request.headers.get("user-agent", ""))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ok": True}

    @app.post("/api/play/push/unsubscribe")
    def play_push_unsubscribe(body: PushEndpointBody, me: dict = Depends(player)):
        real_player(me)
        pushsvc.unsubscribe(player_push_key(me), body.endpoint)
        return {"ok": True}

    @app.post("/api/play/push/test")
    def play_push_test(me: dict = Depends(player)):
        real_player(me)
        if not pushsvc.mine(player_push_key(me)):
            raise HTTPException(400, "Turn notifications on for this device first")
        reached = pushsvc.send_to(player_push_key(me), "Mudhut", "Notifications are working on this device.", url="/play")
        if not reached:
            raise HTTPException(400, "No device could be reached - turn notifications on again and retry")
        return {"reached": reached}

    FRIEND_COOLDOWN = 3 * 3600

    def notify_friend_joined(sid: str, server_name: str, names: list[str]) -> None:
        url = db.get_meta("public_url")
        on_now = {n.lower() for n in (getattr(mon, "_online", {}).get(sid) or ())}
        can_mail = mail_ready()
        for n in names:
            if db.one("SELECT 1 FROM players WHERE lower(mc_name)=? AND stats_hidden=1", (n.lower(),)):
                continue  # privacy applies at event time, including watches made before it was enabled
            for w in db.q("SELECT w.*, p.email, p.email_friend_alerts, p.name AS pname, p.mc_name AS pmc FROM watches w JOIN players p ON p.id=w.player_id "
                          "WHERE w.kind='friend' AND w.target=? AND p.revoked=0", (n.lower(),)):
                if time.time() - w["last_sent"] < FRIEND_COOLDOWN or (w["pmc"] or "").lower() in on_now:
                    continue
                if sid not in assigned_ids(w["player_id"]):
                    continue
                mail_to = w["email"] if can_mail and w["email"] and w['email_friend_alerts'] else ""
                devices = pushsvc.mine(f"player:{w['player_id']}")
                if not mail_to and not devices:
                    continue
                now = time.time()
                if not db.x("UPDATE watches SET last_sent=? WHERE player_id=? AND kind='friend' AND target=? AND last_sent<=?",
                            (now, w["player_id"], w["target"], now - FRIEND_COOLDOWN)):
                    continue  # another simultaneous join already claimed this notification
                subject = f"{n} just joined {server_name}"
                if devices:
                    pushsvc.send(f"player:{w['player_id']}", subject, "Open the player page to see who else is on.",
                                 url="/play", tag=f"friend:{n.lower()}")
                if mail_to:
                    mail_player_alert([mail_to], subject,
                                      f"Hi {w['pname']},\n\n{n} is playing on {server_name} right now.\n\n{url}/play",
                                      kicker="Friend online",
                                      body=emails.p(f"<b>{html_escape(n)}</b> is playing on <b>{html_escape(server_name)}</b> right now.")
                                      + (emails.button(url + "/play", "Open the player page") if url else "")
                                      + emails.p("You asked to hear when they join. Change this in Account > Notifications.", muted=True, size=13))

    def notify_back_online(sid: str, server_name: str) -> None:
        url = db.get_meta("public_url")
        can_mail = mail_ready()
        for w in db.q("SELECT w.*, p.email, p.name AS pname FROM watches w JOIN players p ON p.id=w.player_id "
                      "WHERE w.kind='online' AND w.target=? AND p.revoked=0", (sid,)):
            mail_to = w["email"] if can_mail and w["email"] else ""
            devices = pushsvc.mine(f"player:{w['player_id']}")
            if not mail_to and not devices:
                continue
            if not db.x("DELETE FROM watches WHERE player_id=? AND kind='online' AND target=?", (w["player_id"], sid)):
                continue  # one-shot, including simultaneous server-online events
            subject = f"{server_name} is back online"
            if devices:
                pushsvc.send(f"player:{w['player_id']}", subject, "Come and play!", url="/play", tag=f"online:{sid}")
            if mail_to:
                mail_player_alert([mail_to], subject, f"Hi {w['pname']},\n\n{server_name} is running again.\n\n{url}/play",
                                  kicker="Server online",
                                  body=emails.p(f"<b>{html_escape(server_name)}</b> is running again. Come and play!")
                                  + (emails.button(url + "/play", "Open the player page") if url else ""))

    def notify_pack_applied(sid: str, name: str) -> None:
        if not mail_ready():
            return
        base = db.get_meta('public_url')
        subject = f'{name} has been updated'
        for w in db.q("SELECT w.player_id,p.email,p.name FROM watches w JOIN players p ON p.id=w.player_id "
                      "WHERE w.kind='pack' AND w.target=? AND p.revoked=0 AND p.email!=''", (sid,)):
            if sid not in assigned_ids(w['player_id']):
                continue
            text = f"Hi {w['name']},\n\n{name}'s changed pack or game version has finished applying and the server is running. Check its setup page before joining.\n\n{base}/play"
            mail_player_alert([w['email']], subject, text, kicker='Server updated',
                              body=emails.p(f'<b>{html_escape(name)}</b> has finished applying its changed pack or game version and is running. Check its setup page before joining.')
                              + (emails.button(base + '/play', 'Open the player page') if base else ''))

    def player_pack_applied(sid: str, settings: ServerSettings) -> None:
        key = 'player_pack_ready:' + sid
        previous, current = db.get_meta(key), pack_fingerprint(settings)
        db.set_meta(key, current)  # claim before scheduling work; unchanged re-applies stay quiet
        if previous and previous != current:
            background(notify_pack_applied, sid, settings.name)

    forgot_throttle = auth.Throttle(limit=5)

    @app.post("/api/play/forgot")
    def forgot(body: ForgotBody):
        """Email a reset link to the account(s) with this username or email address. The
        answer is always the same and the email goes out in the background, so nobody
        can use this to find out who has an account."""
        who_ = body.who.strip().lower()
        key = "forgot:" + who_
        if forgot_throttle.blocked(key):
            raise HTTPException(429, "Too many tries - wait 10 minutes")
        forgot_throttle.fail(key)   # every request counts, not just failures
        now = time.time()
        # One email address can belong to several players (a parent with two kids).
        rows = [dict(r) for r in db.q(
            "SELECT * FROM players WHERE (lower(username)=? OR lower(email)=?) AND pw_hash IS NOT NULL "
            "AND revoked=0 AND email!='' AND (reset_mailed_at IS NULL OR reset_mailed_at<?)",
            (who_, who_, now - FORGOT_COOLDOWN))]

        def send_all():
            for r in rows:
                try:
                    token = new_token(r["id"], FORGOT_MINUTES * 60)
                    db.x("UPDATE players SET reset_mailed_at=? WHERE id=?", (now, r["id"]))
                    mail_player(r, "forgot", token, f"{FORGOT_MINUTES} minutes")
                except Exception as e:   # noqa: BLE001 - background: log, never raise
                    log.warning("forgot-password email to player %s failed: %s", r["id"], e)
        threading.Thread(target=send_all, name="forgot-mail", daemon=True).start()
        return {"ok": True}

    def notify_changed(p: dict) -> None:
        """Tell the player their password changed - the only warning if it wasn't them."""
        if not p.get("email"):
            return

        def go():
            try:
                mail_player(p, "changed")
            except Exception as e:   # noqa: BLE001
                log.warning("password-changed email to player %s failed: %s", p["id"], e)
        threading.Thread(target=go, name="changed-mail", daemon=True).start()

    @app.post("/api/play/email")
    def play_email(body: PlayerEmailBody, me: dict = Depends(player)):
        """A player sets their own email (for "Forgot password?"). Needs their password,
        so a borrowed signed-in phone can't point resets at someone else's inbox."""
        if me.get("admin"):
            raise HTTPException(400, "The admin preview has no player account")
        email = _clean_email(body.email)
        if not auth.check_password(body.password, me["pw_hash"]):
            raise HTTPException(400, "Your password is wrong")
        db.x("UPDATE players SET email=? WHERE id=? AND created_at=?", (email, me["id"], me["created_at"]))
        return {"ok": True, "email": email}

    @app.get("/play", include_in_schema=False)
    def play_page():
        return page("play.html")

    SUGGEST_TTL = 86400            # how long a resolved set of suggestions is kept
    SUGGEST_RETRY = 600            # an outage (nothing resolved) is looked at again after this
    suggest_running: set[str] = set()
    suggest_lock = threading.Lock()
    SUGGEST_GROUPS = {"shader_support": "Shader packs", "shader_pack": "Shader packs", "renderer": "Performance",
                      "animation": "Looks", "animation_support": "Looks", "sound": "Handy", "keybinds": "Handy"}
    EXTRA_GROUPS = {"shader": "Shader packs", "resourcepack": "Resource packs", "mod": "Mods"}

    def suggest_loader(s: ServerSettings) -> Optional[str]:
        t = s.type.lower()
        return t if t in suggest.ALL_LOADERS else None

    def suggest_key(sid: str, s: ServerSettings) -> str:
        return f"suggested:{sid}:{s.pack_snapshot}"

    def suggest_eligible(want: ServerSettings, live: ServerSettings) -> bool:
        return bool(want.suggest_extras and live.pack_source == "custom" and live.pack_snapshot and suggest_loader(live))

    def suggest_cached(sid: str, live: ServerSettings) -> Optional[dict]:
        """The resolved suggestions for this exact pack snapshot, or None when there are none yet or they are old."""
        try:
            data = json.loads(db.get_meta(suggest_key(sid, live)) or "null")
            if not isinstance(data, dict) or time.time() - float(data["at"]) > SUGGEST_TTL:
                return None
            return {"items": [extras.Extra.model_validate(x) for x in data["items"]], "needs": dict(data.get("needs") or {})}
        except (ValueError, KeyError, TypeError):
            return None

    def suggest_warm(sid: str) -> None:
        """Resolve this world's suggestions on Modrinth and keep them. Runs on its own thread: a player's page
        never waits for it. Anything that does not resolve is skipped."""
        row = server_or_none(sid)
        if row is None:
            return
        live, want = live_settings(row), settings_of(row)
        if not suggest_eligible(want, live):
            return
        loader = suggest_loader(live)
        pack_ids = {m.project_id for m in live.custom_mods}
        admin_ids = {x.id for x in extras.load(db, sid)}
        wanted = suggest.offer(live.version, loader, pack_ids, admin_ids)
        got: dict[str, extras.Extra] = {}
        for e in wanted:
            try:
                x = extras.resolve(e.id, e.kind, live.version, live.type, live.custom_mods)
            except Exception as ex:   # noqa: BLE001 - one entry that will not resolve must not stop the others
                log.debug("suggestion %s skipped: %s", e.title, ex)
                continue
            got[e.id] = x.model_copy(update={"note": e.note})
        keep, needs_of = [], {}
        for e in wanted:
            need = suggest.needs(e, live.version, loader, pack_ids)
            if e.id in got and all(n in got or n in admin_ids for n in need):
                keep.append(got[e.id])
                needs_of[e.id] = need
        # an outage keeps nothing: look again in a few minutes instead of showing nothing for a day
        at = time.time() if keep or not wanted else time.time() - SUGGEST_TTL + SUGGEST_RETRY
        db.set_meta(suggest_key(sid, live), json.dumps({"at": at, "items": [x.model_dump() for x in keep], "needs": needs_of}))

    def suggest_start(sid: str) -> None:
        with suggest_lock:
            if sid in suggest_running:
                return
            suggest_running.add(sid)

        def run() -> None:
            try:
                suggest_warm(sid)
            except Exception as e:   # noqa: BLE001
                log.warning("suggestions for %s failed: %s", sid, e)
            finally:
                with suggest_lock:
                    suggest_running.discard(sid)
        try:
            if app.state.suggest_spawn(run) is False:
                with suggest_lock:
                    suggest_running.discard(sid)
        except Exception:   # noqa: BLE001
            with suggest_lock:
                suggest_running.discard(sid)

    def default_spawn(fn) -> None:
        threading.Thread(target=fn, daemon=True, name="suggest-extras").start()

    app.state.suggest_spawn = default_spawn
    app.state.suggest_warm = suggest_warm

    def extras_offered(sid: str, row: dict, live: ServerSettings) -> list[extras.Extra]:
        """Everything a player may tick on this world: the admin's extras and the cached suggestions."""
        items = extras.load(db, sid)
        if suggest_eligible(settings_of(row), live):
            hit = suggest_cached(sid, live)
            if hit:
                items = items + [x for x in hit["items"] if x.id not in {y.id for y in items}]
        return items

    def extras_for_join(s: ServerSettings, sid: Optional[str], base: Optional[str], snap: Optional[str],
                        warm: bool = False) -> dict:
        """What a player can add to their own download, plus the pack's client-side mods they must not add twice."""
        out: dict = {"client_mods": sorted(m.title for m in s.custom_mods if m.client != "unsupported" and m.server == "unsupported"),
                     "pack_mods": client_mods(s), "suggested": [], "tip": None}
        if not (sid and snap and base):
            return out
        admin_items = extras.load(db, sid)
        if admin_items:
            out["extras"] = [{**extras.view(x), "group": EXTRA_GROUPS[x.kind]} for x in admin_items]
        if s.pack_source == "custom" and s.pack_snapshot and s.suggest_extras and suggest_loader(s):
            hit = suggest_cached(sid, s)
            if hit is None and warm:
                suggest_start(sid)
            if hit:
                by_id = {e.id: e for e in suggest.CATALOGUE}
                out["suggested"] = [{**extras.view(x), "group": SUGGEST_GROUPS.get(by_id[x.id].role, "Handy") if x.id in by_id else "Handy",
                                     "needs": hit["needs"].get(x.id, [])} for x in hit["items"]]
                out["tip"] = suggest.tip(s.name, s.version, suggest_loader(s), {m.project_id for m in s.custom_mods},
                                         [by_id[x.id] for x in hit["items"] if x.id in by_id])
        if admin_items or out["suggested"]:
            out["extras_url"] = f"{base}/api/play/{sid}/custom.mrpack"
        return out

    def join_info(s: ServerSettings, sid: Optional[str] = None, warm: bool = False) -> dict:
        """How a player gets the right client for this server."""
        if s.pack_source == "modrinth":
            return {"kind": "modrinth", "label": s.pack_label or s.modrinth_project,
                    "download": packs.modrinth_mrpack_url(s.modrinth_version),
                    "page": f"https://modrinth.com/modpack/{s.modrinth_project}/version/{s.modrinth_version}"}
        if s.pack_source == "curseforge":
            return {"kind": "curseforge", "label": s.pack_label or s.cf_slug, "download": None,
                    "page": f"https://www.curseforge.com/minecraft/modpacks/{s.cf_slug}/files/{s.cf_file_id}"}
        if s.pack_source == "custom":
            base = db.get_meta("public_url")
            snap = f"{base}/api/play/packs/{s.pack_snapshot}" if base and s.pack_snapshot else None
            if not snap:                                    # no public address or no snapshot yet: there is nothing to download
                return {"kind": "custom", "loader": None, "label": s.pack_label or f"{s.name} pack", "download": None, "page": None}
            return {"kind": "modrinth", "label": s.pack_label or f"{s.name} pack",
                    "download": f"{snap}/{custom_pack.mrpack_name(s)}" if snap else None,
                    "packwiz": f"{snap}/pack.toml" if snap else None, "page": None,
                    "manual": f"{snap}/manual-install.txt" if snap and custom_pack.manual_list(s) else None,
                    **extras_for_join(s, sid, base, snap, warm)}
        if s.pack_source == "packwiz":
            return {"kind": "packwiz", "label": s.pack_label or "Custom pack", "download": None,
                    "page": (db.get_meta("public_url") + f"/api/play/packs/{s.pack_snapshot}/pack.toml") if s.pack_snapshot and db.get_meta("public_url") else None}
        if s.type == "CUSTOM":
            return {"kind": "custom", "loader": None, "label": f"Custom pack · Minecraft {s.version}",
                    "download": None, "page": None}
        loader = s.type.lower() if s.type not in ("VANILLA", "PAPER") else None
        return {"kind": "vanilla" if not loader else "loader", "loader": loader, "label": None,
                "download": None, "page": None}

    online_cache: dict[str, tuple[float, Optional[dict]]] = {}

    def online(server_id: str, row: dict) -> Optional[dict]:
        hit = online_cache.get(server_id)
        if hit and time.time() - hit[0] < 15:
            return hit[1]
        reply = try_rcon(server_id, row, "list", timeout=2)
        val = rcon.parse_list(reply) if reply is not None else None
        online_cache[server_id] = (time.time(), val)
        return val

    @app.get("/api/play/packs/{identity}/{filename:path}")
    def pack_file(identity: str, filename: str):
        if not re.fullmatch(r"[a-f0-9]{64}", identity):
            raise HTTPException(404, "No such pack")
        try:
            filename = pack_snapshots.relative(filename)
        except ValueError as e:
            raise HTTPException(404, "No such pack file") from e
        root = cfg.data_dir / "pack-snapshots" / identity
        path = root / filename
        if not inside_root(str(path), str(root)) or not path.is_file():
            raise HTTPException(404, "No such pack file")
        # A pack is someone else's files served from our origin: never let one run as a
        # page (an .html in a pack could call the admin API with the admin's cookie).
        # packwiz reads these as plain bytes, so the type doesn't matter to it.
        text = path.suffix.lower() in (".toml", ".txt", ".md", ".json")
        return FileResponse(
            path, media_type="text/plain; charset=utf-8" if text else "application/octet-stream",
            content_disposition_type="inline" if text else "attachment",
            filename=None if text else path.name,
            headers={"Cache-Control": "public, max-age=31536000, immutable",
                     "X-Content-Type-Options": "nosniff",
                     "Content-Security-Policy": "default-src 'none'; sandbox"})

    # ---- server pictures for the player page --------------------------------------------
    # Two kinds: a wide banner the admin uploads, and the world's own server-icon.png (the
    # 64x64 picture Minecraft shows in its server list), if the world has one.
    PICTURE_MAX = 1_000_000
    PICTURE_EXT = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}

    def sniff_image(data: bytes) -> Optional[str]:
        """The file's real type from its first bytes - never trust a name or header."""
        if data[:3] == b"\xff\xd8\xff":
            return "jpg"
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return "png"
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "webp"
        return None

    def pictures_dir() -> Path:
        return cfg.data_dir / "pictures"

    def uploaded_picture(server_id: str) -> Optional[Path]:
        for ext in PICTURE_EXT:
            f = pictures_dir() / f"{server_id}.{ext}"
            if f.is_file():
                return f
        return None

    def world_icon(row: dict) -> Optional[Path]:
        f = Path(settings_of(row).data_path) / "server-icon.png"
        try:
            # A link could point anywhere on the host: only a real file inside the world.
            if f.is_symlink() or not f.is_file() or f.stat().st_size > PICTURE_MAX:
                return None
            with f.open("rb") as fh:
                return f if sniff_image(fh.read(12)) == "png" else None
        except OSError:
            return None

    def picture_urls(row: dict) -> dict:
        out = {}
        f = uploaded_picture(row["id"])
        if f:
            out["banner"] = f"/api/play/{row['id']}/picture/banner?v={int(f.stat().st_mtime)}"
        i = world_icon(row)
        if i:
            out["icon"] = f"/api/play/{row['id']}/picture/icon?v={int(i.stat().st_mtime)}"
        return out

    @app.get("/api/play/{server_id}/picture/{which}")
    def play_picture(server_id: str, which: str, me: dict = Depends(player)):
        row = seen_server(me, server_id)
        f = uploaded_picture(server_id) if which == "banner" else world_icon(row) if which == "icon" else None
        if f is None:
            raise HTTPException(404, "No such picture")
        return FileResponse(f, media_type=PICTURE_EXT[f.suffix.lstrip(".")],
                            headers={"Cache-Control": "private, max-age=86400",   # URLs carry ?v=<mtime>
                                     "X-Content-Type-Options": "nosniff",
                                     "Content-Security-Policy": "default-src 'none'; sandbox"})

    @app.put("/api/servers/{server_id}/picture")
    async def upload_picture(server_id: str, request: Request, who: str = Depends(user)):
        """The banner players see. The admin page shrinks photos before sending them."""
        get_server(server_id)
        data = await request.body()
        if len(data) > PICTURE_MAX:
            raise HTTPException(413, "That picture is too big - under 1 MB please")
        ext = sniff_image(data)
        if ext is None:
            raise HTTPException(400, "Use a JPEG, PNG or WebP picture")
        pictures_dir().mkdir(parents=True, exist_ok=True)
        old = uploaded_picture(server_id)
        tmp = pictures_dir() / f".{server_id}.{ext}.part"
        tmp.write_bytes(data)
        if old is not None:
            old.unlink()
        tmp.replace(pictures_dir() / f"{server_id}.{ext}")
        db.log(server_id, who, "player page picture changed")
        return {"ok": True, "pictures": picture_urls(get_server(server_id))}

    @app.delete("/api/servers/{server_id}/picture")
    def delete_picture(server_id: str, who: str = Depends(user)):
        get_server(server_id)
        f = uploaded_picture(server_id)
        if f is not None:
            f.unlink()
            db.log(server_id, who, "player page picture removed")
        return {"ok": True}

    def stats_allowed(me,sid):
        return bool(me.get('admin')) or access_service.status(me,sid)=='active'

    def stats_view(server_id,me):
        row=seen_server(me,server_id)
        if not stats_allowed(me,server_id):raise HTTPException(403,'Active server access is required for statistics')
        return player_stats.view(stats_reader,db,server_id,live_settings(row).data_path,admin=bool(me.get('admin')))

    def stats_summary(view):
        return {**view,'players':[{k:p[k] for k in ['id','name','play_seconds','last_seen','hidden']} for p in view['players']]}

    @app.get('/api/play/{server_id}/stats')
    def public_world_stats(server_id: str,me: dict=Depends(player)):
        return stats_summary(stats_view(server_id,me))

    @app.get('/api/play/{server_id}/stats/players/{player_id}')
    def public_person_stats(server_id: str,player_id: str,me: dict=Depends(player)):
        view=stats_view(server_id,me)
        found=next((p for p in view['players'] if p['id']==player_id),None)
        if found is None:raise HTTPException(404,'No visible player statistics')
        return {**found,'notes':view['notes'],'exploration_note':view['exploration_note']}

    @app.get('/api/servers/{server_id}/world-stats')
    def admin_world_stats(server_id: str,who: str=Depends(user)):
        row=get_server(server_id)
        return stats_summary(player_stats.view(stats_reader,db,server_id,live_settings(row).data_path,admin=True))

    @app.post('/api/play/stats-privacy')
    def stats_privacy(body: dict,me: dict=Depends(player)):
        if me.get('admin'):raise HTTPException(400,'Use your player account to set privacy')
        if type(body.get('hidden')) is not bool:raise HTTPException(400,'Choose whether to hide your statistics')
        db.x('UPDATE players SET stats_hidden=? WHERE id=?',(int(body['hidden']),me['id']))
        if body['hidden'] and me.get('mc_name'):
            db.x("DELETE FROM watches WHERE kind='friend' AND target=?", (me['mc_name'].lower(),))
        return {'hidden':body['hidden']}

    def play_board(row: dict, me: dict) -> dict:
        """Weekly samples share the new reader's cache/privacy, with no extra file reads."""
        if not stats_allowed(me,row['id']):return {'top_week':[],'you':None}
        visible=stats_view(row['id'],me)['players']
        names={p['name'].lower():p['name'] for p in visible}
        canonical={p['mc_uuid'].lower():p['mc_name'] for p in db.q("SELECT mc_uuid,mc_name FROM players WHERE proven_at IS NOT NULL")}
        aliases={p['name'].lower():canonical.get(p['uuid'],p['name']) for p in db.q('SELECT uuid,name FROM player_names')}
        since=(dt.datetime.now(mon.tz).date()-dt.timedelta(days=6)).isoformat()
        week={}
        for p in db.q('SELECT name,sum(seconds) AS seconds FROM playtime WHERE server_id=? AND day>=? GROUP BY lower(name)',(row['id'],since)):
            name=aliases.get(p['name'].lower(),p['name'])
            if name.lower() in names:week[name]=week.get(name,0)+p['seconds']
        mine=next((p for p in visible if p['name'].lower()==me.get('mc_name','').lower()),None)
        return {'top_week':[{'name':name,'seconds':round(seconds)} for name,seconds in sorted(week.items(),key=lambda p:(-p[1],p[0])) if seconds>=60][:5],
                'you':{'week':round(week.get(mine['name'],0)),'all_time':round(mine['play_seconds'])} if mine else None}

    busy_cache: dict[str, tuple[float, Optional[dict]]] = {}

    def busy_hours(server_id: str) -> Optional[dict]:
        """When a server is usually busy: the average number of players in each hour of the day over the last week,
        in Mudhut's time zone. None until there are about two days of samples. Counts only, never names."""
        hit = busy_cache.get(server_id)
        now = time.time()
        if hit and now - hit[0] < 600:
            return hit[1]
        tz = mon.tz
        total = [0.0] * 24
        n = [0] * 24
        rows = db.q("SELECT at, players FROM metrics WHERE server_id=? AND at>=? AND players IS NOT NULL", (server_id, now - 7 * 86400))
        for r in rows:
            h = dt.datetime.fromtimestamp(r["at"], tz).hour
            total[h] += r["players"]
            n[h] += 1
        out = None
        if len(rows) >= 100 and max(r["at"] for r in rows) - min(r["at"] for r in rows) >= 2 * 86400:      # a pattern needs about two days
            avg = [round(total[h] / n[h], 2) if n[h] else 0.0 for h in range(24)]
            if max(avg) > 0:
                out = {"hours": avg, "peak": avg.index(max(avg))}
        busy_cache[server_id] = (now, out)
        return out

    def lately(visible: list[str], limit: int = 10) -> list[dict]:
        if not visible:
            return []
        marks = ",".join("?" * len(visible))
        names = {r["id"]: settings_of(dict(r)).name for r in db.q(f"SELECT * FROM servers WHERE id IN ({marks})", tuple(visible))}
        hide = {n.lower() for n in mon._hidden([r["name"] for r in db.q(f"SELECT DISTINCT name FROM activity_log WHERE server_id IN ({marks})", tuple(visible))])}   # someone who hides their stats later disappears from the list too
        return [{"server": names.get(r["server_id"], ""), "kind": r["kind"], "name": r["name"], "at": r["at"], "seconds": r["seconds"]}
                for r in db.q(f"SELECT * FROM activity_log WHERE server_id IN ({marks}) ORDER BY at DESC LIMIT ?", (*visible, limit + 40)) if r["name"].lower() not in hide][:limit]

    class NoticeBody(BaseModel):
        text: str = Field("", max_length=280)

    @app.get("/api/play-notice")
    def get_play_notice(who: str = Depends(user)):
        return {"text": db.get_meta("play_notice") or ""}

    @app.put("/api/play-notice")
    def set_play_notice(body: NoticeBody, who: str = Depends(user)):
        text = " ".join(body.text.split())                    # one tidy paragraph: no stray line breaks or runs of spaces
        db.set_meta("play_notice", text)
        db.log("", who, "player notice changed", {"set": bool(text)})
        return {"text": text}

    def bar_world(me: dict, servers: list[dict]) -> Optional[dict]:
        """The world the bottom bar points at: the one they played last, else the featured one, else the first."""
        if not servers:
            return None
        if me.get("mc_name") and not me.get("admin"):
            ids = [x["id"] for x in servers]
            last = db.one(f"SELECT server_id FROM player_seen WHERE lower(name)=lower(?) AND server_id IN ({','.join('?' * len(ids))}) "
                          "ORDER BY last_seen DESC LIMIT 1", (me["mc_name"], *ids))
            if last:
                return {"server_id": last["server_id"], "label": "Last played"}
        pick = next((x for x in servers if x.get("featured")), servers[0])
        return {"server_id": pick["id"], "label": "Start here"}

    def favourites_of(me: dict, visible: set) -> list[str]:
        if me.get("admin"):
            return []
        return [r["server_id"] for r in db.q("SELECT server_id FROM player_favourites WHERE player_id=? "
                                             "ORDER BY added_at, server_id", (me["id"],)) if r["server_id"] in visible]

    def favourite_target(me: dict, server_id: str) -> None:
        if me.get("admin"):
            raise HTTPException(400, "The admin preview has no player account")
        seen_server(me, server_id)

    @app.put("/api/play/favourites/{server_id}")
    def favourite_add(server_id: str, me: dict = Depends(player)):
        favourite_target(me, server_id)
        db.x("INSERT OR IGNORE INTO player_favourites(player_id, server_id, added_at) VALUES(?,?,?)",
             (me["id"], server_id, time.time()))
        return {"favourites": favourites_of(me, assigned_ids(me["id"]))}

    @app.delete("/api/play/favourites/{server_id}")
    def favourite_remove(server_id: str, me: dict = Depends(player)):
        if me.get("admin"):
            raise HTTPException(400, "The admin preview has no player account")
        db.x("DELETE FROM player_favourites WHERE player_id=? AND server_id=?", (me["id"], server_id))
        return {"favourites": favourites_of(me, assigned_ids(me["id"]))}

    def client_mods(s: ServerSettings) -> list[str]:
        """Titles of the pack's mods a player installs (the ones that run on their side)."""
        return sorted(m.title for m in s.custom_mods if m.client != "unsupported")

    def server_facts(sid: str, s: ServerSettings, full: dict, names: list[str]) -> dict:
        """Small facts the player pages show next to a world: how many mods, the loader version, when someone was last
        on, how long each person online has been on, when it started, and the hours played in total."""
        last = db.one("SELECT max(last_seen) AS t FROM player_seen WHERE server_id=?", (sid,))["t"]
        total = db.one("SELECT COALESCE(sum(seconds),0) AS n FROM playtime WHERE server_id=?", (sid,))["n"]
        since = {}
        for n in names:
            j = db.one("SELECT max(at) AS t FROM activity_log WHERE server_id=? AND kind='join' AND lower(name)=lower(?)", (sid, n))["t"]
            if j:
                since[n] = j
        return {"mods": len(client_mods(s)) if s.pack_source == "custom" else None, "loader_version": s.loader_version,
                "last_on": last, "played_total": round(total), "online_since": since,
                "started_at": _docker_time(full.get("started_at")) if full.get("state") == "running" else None}

    @app.get("/api/play/state")
    def play_state(me: dict = Depends(player)):
        servers = []
        mine = set() if me.get("admin") else assigned_ids(me["id"])
        managed = set() if me.get("admin") else manager_service.managed_ids(db, me["id"])
        for r in db.q("SELECT * FROM servers ORDER BY created_at"):
            row = dict(r)
            # Visibility + wake are Mudhut-side and take effect at once; everything about
            # joining must describe what is actually running, not a pending edit.
            want = settings_of(row)
            if not visible_to(me, row["id"], want):
                continue
            s = live_settings(row).model_copy(update={k: getattr(want, k) for k in MUDHUT_ONLY})
            full = status_of(row["id"], row)
            st = full.get("state")
            wl = db.people(row["id"], "whitelist")
            servers.append({
                "id": row["id"], "name": s.name, "motd": s.motd, "address": address(s),
                "state": st if st in ("running", "exited", "missing", "restarting", "created") else "unknown",
                "phase": full["phase"],
                "players": online(row["id"], row) if st == "running" else None,
                "version": s.version, "type": s.type, "gamemode": s.gamemode, "difficulty": s.difficulty,
                "hidden": False,          # everything a player sees is a server they have access to
                "can_wake": s.players_can_wake and st == "exited" and not crashguard.get(db, row["id"])["held"],
                "held": crashguard.get(db, row["id"])["held"],
                "whitelist_on": s.whitelist_enabled,
                "you_whitelisted": (not s.whitelist_enabled) or any(p["uuid"] == me["mc_uuid"] for p in wl),
                "assigned": row["id"] in mine,
                "manager": bool(me.get("admin")) or row["id"] in managed,
                "access_status": "admin" if me.get("admin") else access_service.status(me,row["id"]),
                "stats_available": stats_allowed(me,row["id"]),
                "personal_extras": bool(want.player_extras and not me.get("admin") and row["id"] in mine),
                "chat": s.web_chat and (bool(me.get("admin")) or row["id"] in mine),
                "places": s.places and (bool(me.get("admin")) or row["id"] in mine),
                "shots": s.screenshots and (bool(me.get("admin")) or row["id"] in mine),
                "online_mode": access.online(row),
                "description": s.description, "featured": s.featured, "max_players": s.max_players,
                "pictures": picture_urls(row),
                "map": f"/map/{row['id']}/" if s.live_map and maps.has_map(s.data_path) else None,
                "playtime": play_board(row, me),
                "map_live": s.live_map and maps.mode(s) == "mod",
                "join": join_info(s, row["id"], warm=True),
                "busy": busy_hours(row["id"]),
                **server_facts(row["id"], s, full, (online(row["id"], row) or {}).get("players", []) if st == "running" else []),
            })
        return {"me": {"name": me["name"], "username": me["username"], "mc_name": me["mc_name"],
                       "favourites": favourites_of(me, {x["id"] for x in servers}),
                       "mc_uuid": me["mc_uuid"], "proven": bool(me.get("proven_at")),
                       "claim_expires": me.get("claim_expires"), "claim_error": me.get("claim_error", ""),
                       "stats_hidden": bool(me.get("stats_hidden")),
                       "email": me.get("email") or "", "admin": bool(me.get("admin"))},
                "notice": db.get_meta("play_notice") or "", "now": time.time(), "tz": mon.tz_name,
                "bar": bar_world(me, servers),
                "lately": lately([x["id"] for x in servers]),
                "events": events_for(me),
                "watching_online": [] if me.get("admin") else [r["target"] for r in db.q(
                    "SELECT target FROM watches WHERE player_id=? AND kind='online'", (me["id"],))],
                "servers": servers}

    # ---- personal extras and the private Prism link (0.53, personal.py) ------------------------------------------------
    # A player searches Modrinth for their own mods, shaders and resource packs, keeps them on their account for one world,
    # and gets them in their own download. Switched on per world by an admin (player_extras); only that player and staff
    # can see the list; nothing is sent anywhere when it changes.
    personal_store = personal.Personal(db)
    app.state.personal = personal_store
    app.state.personal_search_limit = chat.Limiter((30, 60))          # searches per player per minute: each one calls Modrinth
    app.state.personal_link_limit = chat.Limiter((10, 60))            # new links per player per minute
    app.state.personal_download_limit = chat.Limiter((3, 60))
    personal_download_slots = threading.BoundedSemaphore(2)
    app.state.pack_link_limit = chat.Limiter((600, 60))               # requests per link per minute (a launch fetches ~one per mod)
    app.state.pack_link_bad = auth.Throttle(limit=60, window=600)     # wrong tokens tried, whoever is trying

    class PersonalAdd(BaseModel):
        project: str = Field(min_length=2, max_length=100, pattern=r"^[A-Za-z0-9._-]+$")
        kind: Literal["mod", "resourcepack", "shader"] = "mod"

    class PersonalTicks(BaseModel):
        ids: list[str] = Field(max_length=100)

    def personal_world(me: dict, server_id: str) -> tuple[dict, ServerSettings, ServerSettings]:
        """(row, desired settings, live settings) for a signed-in player who may use personal extras on this world."""
        if me.get("admin"):
            raise HTTPException(400, "The admin preview has no player account to keep extras on")
        row = server_or_none(server_id)
        if row is None or not member(me, server_id):
            raise HTTPException(404, "No such server")
        want = settings_of(row)
        if not want.player_extras:
            raise HTTPException(403, "Personal extras aren't switched on for this world")
        live = live_settings(row)
        try:
            client = personal_clients.settings_for(db, me["id"], server_id, live)
        except extras.ExtraError as e:
            raise HTTPException(409, str(e)) from e
        return row, want, client

    def personal_error(e: Exception) -> HTTPException:
        if isinstance(e, personal.Conflict):
            return HTTPException(409, str(e))
        if isinstance(e, personal.Unreachable):
            return HTTPException(502, str(e))
        return HTTPException(400, str(e))

    @app.get("/api/play/{server_id}/mine")
    def personal_list(server_id: str, me: dict = Depends(player)):
        row, want, live = personal_world(me, server_id)
        personal_store.refresh(me["id"], server_id, live)
        offered = extras_offered(server_id, row, live)
        n, size = personal_store.usage(me["id"], server_id, live, offered)
        return {"enabled": True, "items": personal_store.own_items(me["id"], server_id, live),
                "ticks": personal_store.ticks(me["id"], server_id, offered), "ticks_saved": personal_store.ticks_saved(me["id"], server_id),
                "used": n, "bytes": size,
                "max": want.player_extras_max, "mb": want.player_extras_mb, "link": personal_store.link_state(me["id"], server_id),
                "client": personal_clients.description(live_settings(row), live)}

    class PersonalClient(BaseModel):
        loader: Literal["FABRIC", "FORGE", "QUILT", "NEOFORGE", "VANILLA"]

    @app.put("/api/play/{server_id}/mine/client")
    def personal_client(server_id: str, body: PersonalClient, me: dict = Depends(player)):
        row, want, client = personal_world(me, server_id)
        try:
            personal_clients.save_choice(db, me["id"], server_id, live_settings(row), body.loader)
        except extras.ExtraError as e:
            raise personal_error(e) from e
        db.log(server_id, me["name"], "personal client loader changed", {"loader": body.loader})
        return {"ok": True}

    @app.get("/api/play/{server_id}/mine/search")
    def personal_search(server_id: str, q: str = Query(min_length=2, max_length=100),
                        kind: Literal["mod", "resourcepack", "shader"] = "mod", me: dict = Depends(player)):
        row, want, live = personal_world(me, server_id)
        if not app.state.personal_search_limit.allow(me["id"]):
            raise HTTPException(429, "Slow down a little - a few searches at a time")
        have = {r["project_id"] for r in personal_store.rows(me["id"], server_id, "own")}
        try:
            return {"results": personal.search(q, kind, live.version, live.type, personal.pack_ids_of(live), have)}
        except extras.ExtraError as e:
            raise personal_error(e) from e

    @app.post("/api/play/{server_id}/mine")
    def personal_add(server_id: str, body: PersonalAdd, me: dict = Depends(player)):
        row, want, live = personal_world(me, server_id)
        try:
            got = personal_store.add(me["id"], server_id, body.project, body.kind, live, extras_offered(server_id, row, live),
                                     want.player_extras_max, want.player_extras_mb)
        except extras.ExtraError as e:
            raise personal_error(e) from e
        db.log(server_id, me["name"], "personal extra added", {"extra": got["added"]})
        return got

    @app.delete("/api/play/{server_id}/mine/{project}")
    def personal_remove(server_id: str, project: str, me: dict = Depends(player)):
        row, want, live = personal_world(me, server_id)
        title = personal_store.remove(me["id"], server_id, project) if extras.ID_RE.match(project) else None
        if title is None:
            raise HTTPException(404, "That isn't one of your extras")
        db.log(server_id, me["name"], "personal extra removed", {"extra": title})
        return {"items": personal_store.own_items(me["id"], server_id, live)}

    @app.put("/api/play/{server_id}/mine/ticks")
    def personal_ticks(server_id: str, body: PersonalTicks, me: dict = Depends(player)):
        row, want, live = personal_world(me, server_id)
        if not all(extras.ID_RE.match(i) for i in body.ids):
            raise HTTPException(400, "Those extras are not valid")
        try:
            return {"ticks": personal_store.set_ticks(me["id"], server_id, body.ids, live, extras_offered(server_id, row, live),
                                                      want.player_extras_max, want.player_extras_mb)}
        except extras.ExtraError as e:
            raise personal_error(e) from e

    @app.get("/api/play/{server_id}/mine.mrpack")
    def personal_mrpack(server_id: str, me: dict = Depends(player)):
        """The world's pack plus this player's own and ticked extras. Needs their sign-in: it lists their choices."""
        row, want, live = personal_world(me, server_id)
        if not personal_clients.full_pack(live):
            raise HTTPException(409, "Install this world's original pack or client first, then download your extras ZIP.")
        personal_store.refresh(me["id"], server_id, live)
        path = cfg.data_dir / "pack-snapshots" / live.pack_snapshot / custom_pack.mrpack_name(live)
        if not path.is_file():
            raise HTTPException(404, "The pack file is not ready yet")
        picked = personal_store.picked(me["id"], server_id, live, extras_offered(server_id, row, live))
        data = extras.extend_mrpack(path.read_bytes(), picked)
        stem = custom_pack.file_stem((live.pack_label or live.name) + (" extras" if picked else ""))
        return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{stem}.mrpack"',
                                                                     "Cache-Control": "private, no-store"})

    @app.post("/api/play/{server_id}/mine/link")
    def personal_link(server_id: str, me: dict = Depends(player)):
        """Make this player's private Prism link, or replace it (the old one stops at once). The token is shown here once."""
        row, want, live = personal_world(me, server_id)
        if not personal_clients.full_pack(live):
            raise HTTPException(409, "Keep this world's original pack or client and use your extras ZIP. Automatic links need a complete custom pack.")
        base = db.get_meta("public_url")
        if not base:
            raise HTTPException(409, "Mudhut doesn't have a public address yet, so there is nothing to link to. Ask an admin.")
        if not app.state.personal_link_limit.allow(me["id"]):
            raise HTTPException(429, "Slow down a little - a few links at a time")
        token, again = personal_store.make_link(me["id"], server_id)
        db.log(server_id, me["name"], "prism link regenerated" if again else "prism link made", {})
        return {"url": f"{base}/api/play/pl/{token}/pack.toml", "made_at": time.time(), "regenerated": again}

    class PersonalZipResponse(FileResponse):
        async def __call__(self, scope, receive, send):
            try:
                await super().__call__(scope, receive, send)
            finally:
                try:
                    Path(self.path).unlink(missing_ok=True)
                finally:
                    personal_download_slots.release()

    @app.get("/api/play/{server_id}/mine.zip")
    def personal_zip(server_id: str, me: dict = Depends(player)):
        row, want, live = personal_world(me, server_id)
        if not app.state.personal_download_limit.allow(me["id"]):
            raise HTTPException(429, "A few downloads at a time. Try again in a minute.")
        if not personal_download_slots.acquire(blocking=False):
            raise HTTPException(429, "Two extras downloads are already running. Try again shortly.")
        try:
            personal_store.refresh(me["id"], server_id, live)
            picked = personal_store.picked(me["id"], server_id, live, extras_offered(server_id, row, live))
            path = personal_clients.build_zip(picked, cfg.data_dir / "personal-downloads", want.player_extras_mb)
            return PersonalZipResponse(path, media_type="application/zip", filename=custom_pack.file_stem(live.name) + '-extras.zip',
                                       headers={"Cache-Control": "private, no-store"})
        except Exception as e:
            personal_download_slots.release()
            if isinstance(e, extras.ExtraError):
                raise personal_error(e) from e
            raise

    def link_world(link: dict):
        """(row, live settings) when this link may serve its pack right now, else None (the caller says nothing about why)."""
        pid, sid = link["player_id"], link["server_id"]
        who = db.one("SELECT revoked FROM players WHERE id=?", (pid,))
        row = server_or_none(sid)
        if who is None or who["revoked"] or row is None or sid not in assigned_ids(pid):
            return None
        if not settings_of(row).player_extras:
            return None
        live = live_settings(row)
        return (row, live) if live.pack_source == "custom" and live.pack_snapshot else None

    @app.get("/api/play/pl/{token}/{filename:path}")
    def pack_link_file(token: str, filename: str):
        """A player's private packwiz link, read by Prism. Public (Prism cannot sign in) but only by a long random token:
        every way of being refused is the same plain 404, and it serves only the pack files, nothing else."""
        link = personal_store.find_link(token)
        target = link_world(link) if link else None
        if target is None:
            if app.state.pack_link_bad.blocked("guess"):
                raise HTTPException(429, "Slow down")
            app.state.pack_link_bad.fail("guess")
            raise HTTPException(404, "Not Found")
        if not app.state.pack_link_limit.allow(link["token_hash"]):
            raise HTTPException(429, "Slow down")
        row, live = target
        picked = personal_store.picked(link["player_id"], link["server_id"], live, extras_offered(link["server_id"], row, live))
        data = personal.link_files(live, picked).get(filename)
        if data is None:
            raise HTTPException(404, "Not Found")
        personal_store.touch_link(link["token_hash"])
        return Response(data, media_type="text/plain; charset=utf-8",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'none'; sandbox"})

    # -- staff: see what each player keeps for a world, take one thing out, turn a link off --------------------------------
    def staff_item(r: dict, offered: list) -> dict:
        title = next((x.title for x in offered if x.id == r["project_id"]), r["project_id"]) if r["source"] == "offered" else personal.title_of(r)
        x = personal.extra_of(r) if r["source"] == "own" else next((y for y in offered if y.id == r["project_id"]), None)
        return {"id": r["project_id"], "kind": r["kind"], "title": title, "version": x.version_number if x else "",
                "state": r["state"] if x is not None else "unusable", "source": r["source"], "added_at": r["added_at"]}

    @app.get("/api/servers/{server_id}/player-extras")
    def personal_staff_list(server_id: str, who: str = Depends(user)):
        row = get_server(server_id)
        offered = extras_offered(server_id, row, live_settings(row))
        ids = ({r["player_id"] for r in db.q("SELECT player_id FROM player_extras WHERE server_id=?", (server_id,))}
               | {r["player_id"] for r in db.q("SELECT player_id FROM player_pack_links WHERE server_id=?", (server_id,))})
        players = []
        for pid in sorted(ids):
            p = db.one("SELECT name FROM players WHERE id=?", (pid,))
            if p is not None:
                players.append({"id": pid, "name": p["name"], "link": personal_store.link_state(pid, server_id),
                                "extras": [staff_item(r, offered) for r in personal_store.rows(pid, server_id)]})
        return {"enabled": settings_of(row).player_extras, "players": players}

    @app.delete("/api/servers/{server_id}/player-extras/{player_id}/{project}")
    def personal_staff_remove(server_id: str, player_id: int, project: str, who: str = Depends(user)):
        row = get_server(server_id)
        p = db.one("SELECT name FROM players WHERE id=?", (player_id,))
        title = (personal_store.staff_remove(player_id, server_id, project, extras_offered(server_id, row, live_settings(row)))
                 if p is not None and extras.ID_RE.match(project) else None)
        if title is None:
            raise HTTPException(404, "That player has no such extra")
        db.log(server_id, who, "personal extra removed by staff", {"player": p["name"], "extra": title})
        return {"ok": True}

    @app.post("/api/servers/{server_id}/player-extras/{player_id}/link/revoke")
    def personal_staff_revoke(server_id: str, player_id: int, who: str = Depends(user)):
        get_server(server_id)
        p = db.one("SELECT name FROM players WHERE id=?", (player_id,))
        if p is None or not personal_store.revoke_link(player_id, server_id, "staff"):
            raise HTTPException(404, "That player has no live link on this world")
        db.log(server_id, who, "prism link revoked by staff", {"player": p["name"]})
        return {"ok": True}

    @app.get("/api/players/{player_id}/personal-extras")
    def personal_staff_player(player_id: int, who: str = Depends(user)):
        """What one player keeps for their own game, world by world (the admin Players page). A moderator sees only their worlds."""
        p = db.one("SELECT name FROM players WHERE id=?", (player_id,))
        if p is None:
            raise HTTPException(404, "No such player")
        allowed = staff_servers(who)
        ids = ({r["server_id"] for r in db.q("SELECT server_id FROM player_extras WHERE player_id=?", (player_id,))}
               | {r["server_id"] for r in db.q("SELECT server_id FROM player_pack_links WHERE player_id=?", (player_id,))})
        worlds = []
        for sid in sorted(ids):
            row = server_or_none(sid)
            if row is None or (allowed is not None and sid not in allowed):
                continue
            offered = extras_offered(sid, row, live_settings(row))
            worlds.append({"server_id": sid, "name": settings_of(row).name, "enabled": settings_of(row).player_extras,
                           "link": personal_store.link_state(player_id, sid),
                           "extras": [staff_item(r, offered) for r in personal_store.rows(player_id, sid)]})
        return {"name": p["name"], "worlds": worlds}

    # ---- chat, places and screenshots on the player page -----------------------------------------
    # Only people with access to a server (and the admin) see these; each has its own switch per server,
    # and a server's managers can tidy them up as the admin can.
    def member(me: dict, server_id: str) -> bool:
        return bool(me.get("admin")) or server_id in assigned_ids(me["id"])

    def moderator(me: dict, server_id: str) -> bool:
        return bool(me.get("admin")) or server_id in manager_service.managed_ids(db, me["id"])

    def feature_server(me: dict, server_id: str, feature: str) -> tuple[dict, ServerSettings]:
        row = server_or_none(server_id)
        if row is None or not member(me, server_id):
            raise HTTPException(404, "No such server")
        s = settings_of(row)
        if not getattr(s, feature):
            raise HTTPException(403, "The admin has switched that off for this server")
        return row, s

    def shown_name(me: dict) -> str:
        return (me.get("mc_name") or me.get("name") or "player")[:32]

    chat_locks: dict[str, threading.Lock] = {}
    chat_read_at: dict[str, float] = {}
    chat_limit = chat.Limiter()

    def chat_pull(server_id: str, min_gap: float = 3.0) -> None:
        """Read new chat lines from the server's log into chat_messages. Called by the monitor every minute and by
        the player page while someone has the chat open (at most every few seconds per server)."""
        lock = chat_locks.setdefault(server_id, threading.Lock())
        if not lock.acquire(blocking=False):
            return
        try:
            now = time.time()
            if now - chat_read_at.get(server_id, 0) < min_gap:
                return
            chat_read_at[server_id] = now
            if dk.status(server_id).get("state") in ("missing", "unknown", None):
                return
            cursor = db.get_meta(f"chat_cursor:{server_id}") or ""
            since = (chat._epoch(cursor) - 1) if cursor else now - 3 * 86400   # first look: the last few days
            text = dk.chat_logs(server_id, since)
            lines, new_cursor = chat.parse(text, cursor)
            for m in lines:
                db.x("INSERT INTO chat_messages(server_id, at, name, body, kind) VALUES(?,?,?,?,?)",
                     (server_id, m["at"], m["name"], m["body"], m["kind"]))
            if new_cursor != cursor:
                db.set_meta(f"chat_cursor:{server_id}", new_cursor)
        except DockerUnavailable:
            pass
        finally:
            lock.release()

    @app.get("/api/play/{server_id}/chat")
    def play_chat(server_id: str, after: int = 0, me: dict = Depends(player)):
        feature_server(me, server_id, "web_chat")
        chat_pull(server_id)
        if after > 0:
            rows = db.q("SELECT * FROM chat_messages WHERE server_id=? AND id>? AND hidden=0 ORDER BY id LIMIT ?",
                        (server_id, after, chat.PAGE))
        else:
            rows = list(reversed(db.q("SELECT * FROM chat_messages WHERE server_id=? AND hidden=0 ORDER BY id DESC LIMIT ?",
                                      (server_id, chat.PAGE))))
        running = dk.status(server_id).get("state") == "running"
        last = db.one("SELECT max(id) AS n FROM chat_messages WHERE server_id=?", (server_id,))["n"] or 0
        return {"running": running, "can_send": running and bool(me.get("admin") or me.get("mc_name")),
                "moderator": moderator(me, server_id), "last": last,
                "messages": chat.rows_out([dict(r) for r in rows], {shown_name(me).lower()})}

    @app.post("/api/play/{server_id}/chat")
    def play_chat_send(server_id: str, body: ChatBody, me: dict = Depends(player)):
        row, _ = feature_server(me, server_id, "web_chat")
        if not me.get("admin") and not me.get("mc_name"):
            raise HTTPException(400, "Add your Minecraft name first, so people know who's talking")
        text = chat.clean(body.body)
        if not text:
            raise HTTPException(422, "Type a message first")
        if dk.status(server_id).get("state") != "running":
            raise HTTPException(409, "It's asleep, so nobody is in the game to read it")
        if not chat_limit.allow(("chat", me.get("id") or 0, server_id)):
            raise HTTPException(429, "Slow down a little - a few messages at a time")
        name = shown_name(me)
        if try_rcon(server_id, row, chat.tellraw(name, text), timeout=4) is None:
            raise HTTPException(502, "The server didn't take the message - try again in a moment")
        db.x("INSERT INTO chat_messages(server_id, at, name, body, kind, player_id) VALUES(?,?,?,?,?,?)",
             (server_id, time.time(), name, text, "web", me.get("id") or None))
        return {"ok": True}

    @app.delete("/api/play/{server_id}/chat/{message_id}")
    def play_chat_hide(server_id: str, message_id: int, me: dict = Depends(player)):
        feature_server(me, server_id, "web_chat")
        if not moderator(me, server_id):
            raise HTTPException(403, "Only the admin or this server's managers can remove messages")
        r = db.one("SELECT * FROM chat_messages WHERE id=? AND server_id=?", (message_id, server_id))
        if r is None:
            raise HTTPException(404, "No such message")
        db.x("UPDATE chat_messages SET hidden=1 WHERE id=?", (message_id,))
        db.log(server_id, me.get("name") or "admin", "chat message removed", {"name": r["name"], "body": r["body"][:120]})
        return {"ok": True}

    # places
    PLACES_PER_PLAYER = 100

    def place_out(r: dict, me: dict, mod: bool) -> dict:
        mine = bool(r["player_id"]) and r["player_id"] == me.get("id") and not me.get("admin")
        out = {"id": r["id"], "name": r["name"], "note": r["note"], "dim": r["dim"], "dim_label": places.dim_label(r["dim"]),
               "x": r["x"], "y": r["y"], "z": r["z"], "shared": bool(r["shared"]), "owner": r["owner"],
               "mine": mine, "can_delete": mine or mod, "at": r["created_at"]}
        # The same spot through a portal: the Nether is 8 times smaller.
        if r["dim"] == "minecraft:overworld":
            out["other"] = {"label": "Nether", "x": r["x"] // 8, "z": r["z"] // 8}
        elif r["dim"] == "minecraft:the_nether":
            out["other"] = {"label": "Overworld", "x": r["x"] * 8, "z": r["z"] * 8}
        return out

    def shared_places(server_id: str) -> list[dict]:
        return [dict(r) for r in db.q("SELECT * FROM places WHERE server_id=? AND shared=1 ORDER BY name", (server_id,))]

    def where_is(server_id: str, row: dict, mc_name: str, uuid: str) -> dict:
        """Where a player is standing now. The command first (1.13+), then the save file (every version)."""
        if not chat.NAME.fullmatch(mc_name or ""):
            raise HTTPException(400, "That isn't a Minecraft name Mudhut can look up")
        if dk.status(server_id).get("state") != "running":
            raise HTTPException(409, "The server is asleep - join it first, then press this")
        listing = rcon.parse_list(try_rcon(server_id, row, "list", timeout=3) or "")
        on = {n.lower() for n in (listing.get("players") or [])}
        if listing.get("online") is not None and mc_name.lower() not in on:
            raise HTTPException(409, f"{mc_name} isn't on the server right now - join it, stand at the spot, then press this")
        pos = places.parse_pos_reply(try_rcon(server_id, row, f"data get entity {mc_name} Pos", timeout=3) or "")
        if pos:
            dim = places.parse_dim_reply(try_rcon(server_id, row, f"data get entity {mc_name} Dimension", timeout=3) or "")
            return {"x": pos[0], "y": pos[1], "z": pos[2], "dim": dim or "minecraft:overworld"}
        data = live_settings(row).data_path
        f = places.save_file(data, places.uuid_for(data, mc_name, uuid))
        before = f.stat().st_mtime if f else 0
        try_rcon(server_id, row, "save-all", timeout=10)
        for _ in range(20):                       # the save is written a moment later
            f = f or places.save_file(data, places.uuid_for(data, mc_name, uuid))
            if f and f.stat().st_mtime > before:
                break
            time.sleep(0.25)
        got = places.position_from_file(f) if f else None
        if not got:
            raise HTTPException(409, "Mudhut couldn't read where you are - type the coordinates instead (F3 shows them)")
        return got

    @app.get("/api/play/{server_id}/places")
    def play_places(server_id: str, me: dict = Depends(player)):
        feature_server(me, server_id, "places")
        mod = moderator(me, server_id)
        if me.get("admin"):
            rows = db.q("SELECT * FROM places WHERE server_id=? ORDER BY dim, lower(name)", (server_id,))
        else:
            rows = db.q("SELECT * FROM places WHERE server_id=? AND (shared=1 OR player_id=?) ORDER BY dim, lower(name)",
                        (server_id, me["id"]))
        return [place_out(dict(r), me, mod) for r in rows]

    @app.post("/api/play/{server_id}/places")
    def play_place_add(server_id: str, body: PlaceBody, me: dict = Depends(player)):
        row, _ = feature_server(me, server_id, "places")
        name = places.clean_name(body.name)
        if not name:
            raise HTTPException(422, "Give the place a name")
        if not me.get("admin"):
            n = db.one("SELECT count(*) AS n FROM places WHERE server_id=? AND player_id=?", (server_id, me["id"]))["n"]
            if n >= PLACES_PER_PLAYER:
                raise HTTPException(409, f"You have {PLACES_PER_PLAYER} places here already - remove one first")
        if body.here:
            if not me.get("mc_name"):
                raise HTTPException(400, "The admin preview isn't in the game - type the coordinates"
                                    if me.get("admin") else "Add your Minecraft name first")
            got = where_is(server_id, row, me["mc_name"], me.get("mc_uuid") or "")
            x, y, z, dim = got["x"], got["y"], got["z"], got["dim"]
        else:
            if body.x is None or body.y is None or body.z is None:
                raise HTTPException(422, "Fill in X, Y and Z (F3 in the game shows them), or use where you're standing")
            x, y, z = body.x, body.y, body.z
            dim = places.dim_id(body.dim)
            if dim is None:
                raise HTTPException(422, "Pick a dimension")
        try:
            x, y, z = places.check_coords(x, y, z)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        pid = db.insert("INSERT INTO places(server_id, player_id, owner, name, note, dim, x, y, z, shared, created_at) "
                   "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (server_id, None if me.get("admin") else me["id"], shown_name(me), name,
                    places.clean_name(body.note, places.NOTE_MAX), dim, x, y, z, int(body.shared), time.time()))
        return place_out(dict(db.one("SELECT * FROM places WHERE id=?", (pid,))), me, moderator(me, server_id))

    @app.delete("/api/play/{server_id}/places/{place_id}")
    def play_place_delete(server_id: str, place_id: int, me: dict = Depends(player)):
        feature_server(me, server_id, "places")
        r = db.one("SELECT * FROM places WHERE id=? AND server_id=?", (place_id, server_id))
        if r is None or not place_out(dict(r), me, moderator(me, server_id))["can_delete"]:
            raise HTTPException(404, "No such place")
        db.x("DELETE FROM places WHERE id=?", (place_id,))
        return {"ok": True}

    # screenshots
    SHOT_MAX = 4 * 1024 * 1024        # the page shrinks pictures first, so this is plenty
    THUMB_MAX = 400 * 1024
    SHOTS_PER_DAY = 30
    SHOT_PAGE = 48

    def shots_dir(server_id: str) -> Path:
        return cfg.data_dir / "screenshots" / server_id

    def shot_file(r: dict, thumb: bool = False) -> Path:
        return shots_dir(r["server_id"]) / f"{r['id']}{'.t' if thumb else ''}.{r['ext']}"

    def shot_out(r: dict, me: dict, mod: bool) -> dict:
        mine = bool(r["player_id"]) and r["player_id"] == me.get("id") and not me.get("admin")
        base = f"/api/play/{r['server_id']}/shots/{r['id']}"
        # SQLite can hand a deleted newest picture's id to the next upload, and the files are cached as immutable:
        # the upload time in the address keeps a new picture from showing the old one's cached copy.
        v = f"?v={int(r['created_at'] * 1000)}"
        return {"id": r["id"], "author": r["author"], "caption": r["caption"], "at": r["created_at"],
                "full": base + "/full" + v, "thumb": base + ("/thumb" if r["thumb"] else "/full") + v,
                "event_id": r["event_id"], "mine": mine, "can_delete": mine or mod}

    @app.get("/api/play/{server_id}/shots")
    def play_shots(server_id: str, before: int = 0, me: dict = Depends(player)):
        feature_server(me, server_id, "screenshots")
        mod = moderator(me, server_id)
        if before > 0:
            rows = db.q("SELECT * FROM screenshots WHERE server_id=? AND id<? ORDER BY id DESC LIMIT ?", (server_id, before, SHOT_PAGE + 1))
        else:
            rows = db.q("SELECT * FROM screenshots WHERE server_id=? ORDER BY id DESC LIMIT ?", (server_id, SHOT_PAGE + 1))
        events = [{"id": e["id"], "title": e["title"]} for e in db.q(
            "SELECT id, title FROM events WHERE (server_id='' OR server_id=?) AND (starts_at IS NULL OR starts_at > ?) "
            "ORDER BY id DESC LIMIT 20", (server_id, time.time() - 30 * 86400))]
        return {"shots": [shot_out(dict(r), me, mod) for r in rows[:SHOT_PAGE]], "more": len(rows) > SHOT_PAGE, "events": events}

    @app.post("/api/play/{server_id}/shots")
    async def play_shot_add(server_id: str, request: Request, caption: str = "", event_id: int = 0, me: dict = Depends(player)):
        feature_server(me, server_id, "screenshots")
        if not me.get("admin"):
            n = db.one("SELECT count(*) AS n FROM screenshots WHERE server_id=? AND player_id=? AND created_at>?",
                       (server_id, me["id"], time.time() - 86400))["n"]
            if n >= SHOTS_PER_DAY:
                raise HTTPException(429, f"That's {SHOTS_PER_DAY} pictures today - more tomorrow")
        data = await request.body()
        if len(data) > SHOT_MAX:
            raise HTTPException(413, "That picture is too big")
        ext = sniff_image(data)
        if ext is None:
            raise HTTPException(400, "Use a JPEG, PNG or WebP picture")
        ev = db.one("SELECT id FROM events WHERE id=? AND (server_id='' OR server_id=?)", (event_id, server_id)) if event_id else None
        new_id = db.insert("INSERT INTO screenshots(server_id, player_id, author, caption, ext, size, event_id, created_at) VALUES(?,?,?,?,?,?,?,?)",
                      (server_id, None if me.get("admin") else me["id"], shown_name(me),
                       places.clean_name(caption, 140), ext, len(data), ev["id"] if ev else None, time.time()))
        r = dict(db.one("SELECT * FROM screenshots WHERE id=?", (new_id,)))
        shots_dir(server_id).mkdir(parents=True, exist_ok=True)
        tmp = shot_file(r).with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(shot_file(r))
        return shot_out(r, me, moderator(me, server_id))

    @app.put("/api/play/{server_id}/shots/{shot_id}/thumb")
    async def play_shot_thumb(server_id: str, shot_id: int, request: Request, me: dict = Depends(player)):
        feature_server(me, server_id, "screenshots")
        r = db.one("SELECT * FROM screenshots WHERE id=? AND server_id=?", (shot_id, server_id))
        own = r is not None and (shot_out(dict(r), me, False)["mine"] or (me.get("admin") and r["player_id"] is None))
        if not own or time.time() - r["created_at"] > 600:
            raise HTTPException(404, "No such picture")
        data = await request.body()
        if len(data) > THUMB_MAX or sniff_image(data) != r["ext"]:
            raise HTTPException(400, "That small copy doesn't match the picture")
        shot_file(dict(r), thumb=True).write_bytes(data)
        db.x("UPDATE screenshots SET thumb=1 WHERE id=?", (shot_id,))
        return {"ok": True}

    @app.get("/api/play/{server_id}/shots/{shot_id}/{which}")
    def play_shot_file(server_id: str, shot_id: int, which: str, me: dict = Depends(player)):
        feature_server(me, server_id, "screenshots")
        r = db.one("SELECT * FROM screenshots WHERE id=? AND server_id=?", (shot_id, server_id))
        if r is None or which not in ("full", "thumb"):
            raise HTTPException(404, "No such picture")
        f = shot_file(dict(r), thumb=which == "thumb" and bool(r["thumb"]))
        if not f.is_file():
            raise HTTPException(404, "No such picture")
        return FileResponse(f, media_type=PICTURE_EXT[r["ext"]],
                            headers={"Cache-Control": "private, max-age=604800, immutable",   # never changes once uploaded
                                     "X-Content-Type-Options": "nosniff",
                                     "Content-Security-Policy": "default-src 'none'; sandbox"})

    @app.delete("/api/play/{server_id}/shots/{shot_id}")
    def play_shot_delete(server_id: str, shot_id: int, me: dict = Depends(player)):
        feature_server(me, server_id, "screenshots")
        r = db.one("SELECT * FROM screenshots WHERE id=? AND server_id=?", (shot_id, server_id))
        if r is None or not shot_out(dict(r), me, moderator(me, server_id))["can_delete"]:
            raise HTTPException(404, "No such picture")
        db.x("DELETE FROM screenshots WHERE id=?", (shot_id,))
        for thumb in (False, True):
            shot_file(dict(r), thumb).unlink(missing_ok=True)
        return {"ok": True}

    # ---- live maps (BlueMap) -------------------------------------------------------------
    # The renderer runs in its own container, one server at a time, outside the
    # per-server job lock: a first render can take an hour and must not block Apply
    # or backups. Restore and Remove kill it before they touch the world instead.
    map_wake = threading.Event()
    map_wanted: dict[str, bool] = {}      # server id -> full re-render asked for
    map_busy: dict[str, float] = {}       # server id -> when its render started
    map_waiting: dict[str, str] = {}
    map_lock = threading.Lock()
    map_pass_lock = threading.Lock()
    live_cache: dict[tuple, tuple[float, bytes]] = {}

    def owner_of(path: str) -> Optional[tuple[int, int]]:
        try:
            st = os.stat(path)
        except OSError:
            return None
        return st.st_uid, st.st_gid

    def map_info(server_id: str) -> dict:
        try:
            return json.loads(db.get_meta(f"map:{server_id}") or "{}")
        except ValueError:
            return {}

    def save_map_info(server_id: str, **kw) -> None:
        db.set_meta(f"map:{server_id}", json.dumps({**map_info(server_id), **kw}))

    def stop_map_render(server_id: str) -> None:
        """Before a restore or remove swaps the world out from under the renderer."""
        with map_lock:
            map_wanted.pop(server_id, None)
        map_waiting.pop(server_id, None)
        if dk.enabled:
            try:
                dk.kill_named(f"mudhut-{server_id}_map")
            except DockerUnavailable:
                pass

    def render_map(server_id: str, full: bool = False) -> None:
        row = get_server(server_id)
        s = live_settings(row)
        if not (s.live_map and maps.mode(s) == "render") or not Path(s.data_path).is_dir():
            return
        started = time.time()
        save_map_info(server_id, started=started, error="")
        try:
            owner = owner_of(s.data_path) or (0, 0)
            maps.ensure_cli(cfg.data_dir, s, owner, fetch=app.state.download)
            maps.prepare_render(s, owner)
            level = maps.level_name(s.data_path)
            mc = importer.world_version(Path(s.data_path) / level / "level.dat")
            if not mc and s.version and s.version.upper() != "LATEST":
                mc = s.version
            code, tail = dk.run_once(
                f"mudhut-{server_id}_map", maps.RENDER_IMAGE, maps.render_command(s, mc, full=full),
                user=f"{owner[0]}:{owner[1]}", binds={s.data_path: "/data"}, mem_mb=maps.RENDER_MEMORY_MB,
                cpus=maps.RENDER_CPUS, labels={"mudhut.map": server_id}, timeout=maps.RENDER_TIMEOUT,
                may_run=lambda: map_idle(server_id))
        except (DockerUnavailable, OSError, RuntimeError) as e:
            code, tail = -1, str(e)
        ok = code == 0 and "There is a problem with your BlueMap setup" not in tail
        lines = [ln for ln in tail.splitlines() if ln.strip()]
        save_map_info(server_id, finished=time.time(), ok=ok, took=round(time.time() - started),
                      error="" if ok else (lines[-1] if lines else f"renderer exited {code}")[-300:],
                      rendered_change=started if ok else map_info(server_id).get("rendered_change", 0))

    def map_due(server_id: str, s: ServerSettings, now: float) -> bool:
        if not (s.live_map and maps.mode(s) == "render") or jobs.active(server_id):
            return False
        info = map_info(server_id)
        if not info.get("finished") and not info.get("started"):
            return True                                   # never drawn
        if now - (info.get("finished") or 0) < maps.RENDER_EVERY:
            return False
        return maps.world_changed_at(s) > (info.get("rendered_change") or 0)

    def map_idle(server_id: str) -> bool:
        """Background work yields to every managed game, not just the mapped world.

        Do not use the UI's cached count: stale zero is unsafe during a new join.
        Unknown counts also defer work. These are read-only list queries, never starts.
        """
        reason = ""
        try:
            for entry in db.q("SELECT * FROM servers WHERE applied IS NOT NULL"):
                row = dict(entry)
                state = dk.status(row['id']).get('state')
                if state in ('exited', 'missing', 'dead'):
                    continue
                if state != 'running':
                    reason = "Waiting to check player counts before rendering."
                    break
                reply = try_rcon(row['id'], row, 'list', timeout=2)
                count = rcon.parse_list(reply) if reply is not None else None
                if count is None or count['online'] is None:
                    reason = "Waiting to check player counts before rendering."
                    break
                if count['online']:
                    reason = "Players are online; map rendering waits until everyone has left."
                    break
        except DockerUnavailable:
            reason = "Waiting to check player counts before rendering."
        if reason:
            map_waiting[server_id] = reason
            return False
        map_waiting.pop(server_id, None)
        return True

    def map_pass(now: Optional[float] = None) -> None:
        # A manual/test pass must not start a second renderer alongside the loop.
        if not map_pass_lock.acquire(blocking=False):
            return
        try:
            _map_pass(now)
        finally:
            map_pass_lock.release()

    def _map_pass(now: Optional[float] = None) -> None:
        """One look at every server: render the ones asked for, then any that are due."""
        now = now or time.time()
        with map_lock:
            asked = dict(map_wanted)
            map_wanted.clear()
        todo = list(asked.items())
        for r in db.q("SELECT * FROM servers ORDER BY created_at"):
            row = dict(r)
            if row["id"] not in asked and row["applied"] and map_due(row["id"], live_settings(row), now):
                todo.append((row["id"], False))
        for sid, full in todo:
            if jobs.active(sid) or not map_idle(sid):
                with map_lock:
                    map_wanted[sid] = full or map_wanted.get(sid, False)
                continue
            map_busy[sid] = time.time()
            try:
                render_map(sid, full)
            finally:
                map_busy.pop(sid, None)

    def map_loop() -> None:
        while True:
            map_wake.wait(60)
            map_wake.clear()
            try:
                map_pass()
            except Exception:  # noqa: BLE001 - the renderer must never die
                logging.getLogger("mudhut").exception("map renderer")

    app.state.map_pass = map_pass
    if cfg.scheduler:
        threading.Thread(target=map_loop, name="maps", daemon=True).start()

    def map_status(server_id: str, row: dict) -> dict:
        want, live = settings_of(row), live_settings(row)
        info = map_info(server_id)
        shown = live if live.live_map else want
        return {
            "enabled": want.live_map, "applied": live.live_map, "mode": maps.mode(shown),
            "how": maps.describe(shown),
            "ready": live.live_map and maps.has_map(live.data_path),
            "rendering": server_id in map_busy, "queued": server_id in map_wanted,
            "waiting": map_waiting.get(server_id, ""),
            "last": info, "url": f"/map/{server_id}/", "every_minutes": maps.RENDER_EVERY // 60,
            "unsupported": custom_server.unsupported(want.type, want.version).get("live_map", ""),
        }

    def playtime_rows(server_id: str, row: dict) -> list[dict]:
        people_ = db.people(server_id, "whitelist") + db.people(server_id, "op")
        return playtime.summary(db, server_id, live_settings(row).data_path, time.time(), mon.tz, people_)

    @app.get("/api/servers/{server_id}/playtime")
    def server_playtime(server_id: str, who: str = Depends(user)):
        return {"players": playtime_rows(server_id, get_server(server_id)), "tz": mon.tz_name}

    @app.get("/api/servers/{server_id}/map")
    def server_map(server_id: str, who: str = Depends(user)):
        return map_status(server_id, get_server(server_id))

    class MapRenderBody(BaseModel):
        full: bool = False

    @app.post("/api/servers/{server_id}/map/render")
    def server_map_render(server_id: str, body: MapRenderBody, who: str = Depends(user)):
        row = get_server(server_id)
        s = live_settings(row)
        if not s.live_map:
            raise HTTPException(409, "Switch the live map on and press Apply first")
        if maps.mode(s) != "render":
            raise HTTPException(409, "This server draws its own map as the world changes")
        with map_lock:
            map_wanted[server_id] = body.full or map_wanted.get(server_id, False)
        map_wake.set()
        db.log(server_id, who, "map render asked for", {"full": body.full})
        return map_status(server_id, row)

    # The viewer: Mudhut's own copy of the BlueMap web app + the world's map data.
    VIEWER_CSP = ("default-src 'self'; script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
                  "img-src 'self' data: blob:; worker-src 'self' blob:; connect-src 'self'; font-src 'self' data:; "
                  "object-src 'none'; base-uri 'none'; frame-ancestors 'self'; form-action 'none'")
    VIEWER_TYPES = {".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".svg": "image/svg+xml",
                    ".ttf": "font/ttf", ".webmanifest": "application/manifest+json",
                    ".conf": "text/plain; charset=utf-8", ".json": "application/json"}
    DATA_HEADERS = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox"}

    def map_server(request: Request, server_id: str) -> tuple[dict, ServerSettings]:
        me = player(request)
        row = db.one("SELECT * FROM servers WHERE id=?", (server_id,))
        if row is None:
            raise HTTPException(404, "No map for this server")
        row = dict(row)
        s = live_settings(row)
        if not visible_to(me, server_id, settings_of(row)) or not s.live_map:
            raise HTTPException(404, "No map for this server")
        return row, s

    def map_page(title: str, text: str, status_code: int = 200) -> HTMLResponse:
        t, x = html.escape(title), html.escape(text)
        return HTMLResponse(
            f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{t}</title>
<link rel="stylesheet" href="/static/play.css?v={STATIC_VERSION}">
<body class="map-wait"><main class="map-wait-box"><h1>{t}</h1><p>{x}</p>
<p><a class="btn" href="/play">Back to the servers</a></p></main></body></html>""",
            status_code=status_code, headers={"Cache-Control": "no-store"})

    @app.get("/map/{server_id}", include_in_schema=False)
    def map_root(server_id: str):
        return RedirectResponse(f"/map/{server_id}/", status_code=302)

    @app.get("/map/{server_id}/", include_in_schema=False)
    def map_index(server_id: str, request: Request):
        try:
            _, s = map_server(request, server_id)
        except HTTPException as e:
            if e.status_code == 401:
                return RedirectResponse("/play", status_code=302)
            return map_page("No map here", "This server doesn't have a map.", 404)
        if not maps.has_map(s.data_path):
            how = ("It appears a few minutes after the server next starts." if maps.mode(s) == "mod"
                   else "Mudhut is drawing it. Big worlds take a while the first time.")
            return map_page(f"{s.name}: map coming soon", how)
        try:
            index = (maps.webapp_dir(cfg.data_dir) / "index.html").read_text(encoding="utf-8")
        except (OSError, RuntimeError, ValueError) as e:
            return map_page("The map viewer isn't ready", f"Mudhut couldn't fetch the map viewer ({e}). Try again later.", 503)
        index = index.replace("<title>BlueMap</title>", f"<title>{html.escape(s.name)} - map</title>")
        return HTMLResponse(index, headers={"Cache-Control": "no-cache", "Content-Security-Policy": VIEWER_CSP,
                                            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin"})

    @app.get("/map/{server_id}/settings.json", include_in_schema=False)
    def map_settings(server_id: str, request: Request):
        _, s = map_server(request, server_id)
        out = maps.viewer_settings(s.data_path)
        if out is None:
            raise HTTPException(404, "No map yet")
        return JSONResponse(out, headers={"Cache-Control": "no-cache", **DATA_HEADERS})

    @app.get("/map/{server_id}/{area}/{rel:path}", include_in_schema=False)
    def map_file(server_id: str, area: str, rel: str, request: Request):
        row, s = map_server(request, server_id)
        if area in ("assets", "lang"):
            try:
                root = (maps.webapp_dir(cfg.data_dir) / area).resolve()
            except (OSError, RuntimeError, ValueError) as e:
                raise HTTPException(503, "The map viewer isn't ready") from e
            f = (root / rel).resolve()
            if not f.is_relative_to(root) or not f.is_file() or f.suffix not in VIEWER_TYPES:
                raise HTTPException(404, "Not found")
            return FileResponse(f, media_type=VIEWER_TYPES[f.suffix],
                                headers={"Cache-Control": "public, max-age=604800", "X-Content-Type-Options": "nosniff"})
        if area != "maps":
            raise HTTPException(404, "Not found")
        m = re.fullmatch(r"([A-Za-z0-9_-]{1,64})/live/(players\.json|markers\.json|sse)", rel)
        if m and m.group(2) == "markers.json" and settings_of(row).places and member(player(request), server_id):
            return place_markers(server_id, s, m.group(1), rel)
        if m and (m.group(2) == "sse" or maps.mode(s) == "mod"):
            return live_data(server_id, s, m.group(1), m.group(2))
        hit = maps.data_file(s.data_path, rel)
        if hit is None:
            if "/tiles/" in f"/{rel}":
                return Response(status_code=204)      # not drawn yet: the viewer leaves it blank
            raise HTTPException(404, "Not found")
        f, gz = hit
        kind = ("image/png" if rel.endswith(".png") else "application/json" if rel.endswith(".json")
                else "application/octet-stream")
        headers = {"Cache-Control": "private, max-age=60", **DATA_HEADERS}
        if gz:
            headers["Content-Encoding"] = "gzip"
        return FileResponse(f, media_type=kind, headers=headers)

    def place_markers(server_id: str, s: ServerSettings, map_id: str, rel: str):
        """BlueMap's own markers for this map with the shared places added as pins."""
        conf = ""
        if maps.mode(s) == "mod":
            base = live_data(server_id, s, map_id, "markers.json").body
            try:
                conf = (maps.config_dir(s) / "maps" / f"{map_id}.conf").read_text(encoding="utf-8", errors="replace")[:20000]
            except OSError:
                pass
        else:
            base = b"{}"
            hit = maps.data_file(s.data_path, rel)
            if hit:
                try:
                    raw = hit[0].read_bytes()
                    base = gzip.decompress(raw) if hit[1] else raw
                except (OSError, EOFError, gzip.BadGzipFile):
                    pass
        body = places.merge_markers(base, shared_places(server_id), places.map_dimension(map_id, conf))
        return Response(body, media_type="application/json", headers={"Cache-Control": "no-store", **DATA_HEADERS})

    def live_data(server_id: str, s: ServerSettings, map_id: str, name: str):
        """Where everyone is right now, from BlueMap inside the server. The viewer polls
        this every second per open map, so one answer is shared for a second."""
        if name == "sse":
            return Response(status_code=204)      # the viewer then falls back to polling
        empty = b'{"players":[]}' if name == "players.json" else b"{}"
        body = empty
        if dk.status(server_id).get("state") == "running":
            key = (server_id, map_id, name)
            hit = live_cache.get(key)
            if hit and time.time() - hit[0] < 1:
                body = hit[1]
            else:
                try:
                    body = (app.state.live_fetch or _http_get)(f"http://mudhut-{server_id}:{maps.LIVE_PORT}/maps/{map_id}/live/{name}")
                    json.loads(body)                     # only ever pass on JSON
                except (OSError, ValueError):
                    body = empty
                live_cache[key] = (time.time(), body)
        return Response(body, media_type="application/json", headers={"Cache-Control": "no-store", **DATA_HEADERS})

    # ---- monitor: graphs, health, email --------------------------------------------------
    def reapply_all() -> None:
        """Daily: whitelist assigned players on any server that was busy at the time."""
        for r in db.q("SELECT * FROM players WHERE mc_uuid!='' AND revoked=0"):
            apply_assignments(dict(r), "Mudhut")

    def check_updates_available() -> None:
        """Daily, read-only: which servers have a newer loader or mod, for the dot in the server list."""
        for r in db.q("SELECT * FROM servers"):
            row = dict(r)
            if not row["applied"]:
                continue
            try:
                s = live_settings(row)
                if updates.supported(s):
                    updates.clear_available(db, row["id"])
                    continue
                updates.save_available(db, row["id"], update_svc.compute(s, UpdateBody()))
            except Exception:  # noqa: BLE001 - one server's lookup failing must not stop the others
                continue

    def drift_check() -> list:
        """Read-only: which running game servers differ from what Apply last wrote, and whether an Apply is safe now.
        Mudhut never recreates a server by itself on start-up; this only says so, in the log and on Health."""
        def render(sid, row):
            return render_for(sid, row, live_settings(row))["services"]["server"]

        def players(sid):
            m = db.one("SELECT at, players FROM metrics WHERE server_id=? ORDER BY at DESC LIMIT 1", (sid,))
            return m["players"] if m and time.time() - m["at"] < 300 and m["players"] is not None else None

        servers = [{**dict(r), "name": settings_of(dict(r)).name} for r in db.q("SELECT * FROM servers")]
        return drift.check_all(db, servers=servers, render=render, inspect=dk.inspect, status=dk.status, players=players,
                               job_active=lambda sid: bool(jobs.active(sid)),
                               pregen=lambda sid: __import__("mudhut.worldplans", fromlist=["Store"]).Store(db).get(sid).get("state") == "running", log=log)

    app.state.drift_check = drift_check
    mon = Monitor(db, dk, cfg, players_online=online, send_mail=send_mail,
                  daily=(refresh_names, reapply_all, check_updates_available, drift_check), world_command=try_rcon, access_poll=poll_access, stats_invalidate=stats_reader.invalidate)
    app.state.monitor = mon
    mon.on_joined = lambda sid, st, names: background(notify_friend_joined, sid, st.name, names)
    mon.chat_poll = lambda sid: chat_pull(sid, min_gap=0)
    mon.on_online = lambda sid, st: background(notify_back_online, sid, st.name)
    mon.browser_push = lambda kind, title, body, server_id=None: push_event(kind, title, body, server_id=server_id)

    recover_world_builds()

    def monitor_loop() -> None:
        while True:
            recover_world_builds()
            time.sleep(60)
            mon.tick()   # guards every step itself

    if cfg.scheduler:
        threading.Thread(target=monitor_loop, name="monitor", daemon=True).start()

    def warm_stats() -> None:
        """Read every world's stats once at start, so the first player page after a restart doesn't wait on the disk."""
        for r in db.q("SELECT * FROM servers ORDER BY created_at"):
            try:
                stats_reader.get(live_settings(dict(r)).data_path)
            except Exception:  # noqa: BLE001 - a bad world only means its first page load reads it itself
                logging.getLogger("mudhut").exception("warming stats for %s", r["id"])

    if cfg.scheduler:
        threading.Thread(target=warm_stats, name="stats-warm", daemon=True).start()

    def drift_at_start() -> None:
        try:
            drift_check()
        except Exception:  # noqa: BLE001 - a report that cannot be made must never stop start-up
            log.exception("start-up drift check failed")

    if cfg.scheduler:
        threading.Thread(target=drift_at_start, name="drift-check", daemon=True).start()

    @app.get("/api/servers/{server_id}/health")
    def server_health(server_id: str, who: str = Depends(user)):
        row = get_server(server_id)
        return mon.server_health(server_id, settings_of(row))

    @app.get('/api/servers/{server_id}/health/events')
    def server_health_events(server_id: str, args: dict = Depends(activity_args), who: str = Depends(user)):
        get_server(server_id)
        return activity_paging.page(db, 'health', server_id=server_id, **args)

    @app.get("/api/servers/{server_id}/metrics")
    def server_metrics(server_id: str, range: str = "24h", who: str = Depends(user)):
        get_server(server_id)
        if range not in RANGES:
            raise HTTPException(400, f"range must be one of {', '.join(RANGES)}")
        return mon.series(server_id, range)

    # ---- the optional local AI helper: explains a crash in plain words ------------------------------------------------
    ai_lock = threading.Lock()                       # one question at a time: it is one GPU, and one admin

    class AIBody(BaseModel):
        enabled: Optional[bool] = None
        url: Optional[str] = Field(None, max_length=300, description="None = leave unchanged, empty = forget it")
        model: Optional[str] = Field(None, max_length=80, pattern=r"^[\w.:/-]*$")

    def ai_state() -> dict:
        url = db.get_meta("ai_url")
        return {"enabled": db.get_meta("ai_enabled") == "1" and bool(url), "url": url, "host": push.host_of(url) if url else "",
                "model": db.get_meta("ai_model") or ai.DEFAULT_MODEL, "default_model": ai.DEFAULT_MODEL}

    @app.get("/api/ai")
    def ai_get(who: str = Depends(user)):
        return ai_state()

    @app.put("/api/ai")
    def ai_put(body: AIBody, who: str = Depends(user)):
        if body.url is not None:
            if body.url.strip():
                try:
                    db.set_meta("ai_url", ai.valid_url(body.url))
                except ai.AIError as e:
                    raise HTTPException(400, str(e)) from e
            else:
                db.set_meta("ai_url", "")
        if body.model is not None:
            db.set_meta("ai_model", body.model.strip())
        if body.enabled is not None:
            if body.enabled and not db.get_meta("ai_url"):
                raise HTTPException(400, "Give the address of the computer running Ollama first")
            db.set_meta("ai_enabled", "1" if body.enabled else "0")
        db.log("", who, "ai helper settings changed", {"enabled": ai_state()["enabled"], "host": ai_state()["host"], "model": ai_state()["model"]})
        return ai_state()

    @app.post("/api/ai/test")
    def ai_test(body: AIBody, who: str = Depends(user)):
        """Ask the address (the one typed, or the saved one) which models it has. Nothing is saved."""
        url = (body.url or db.get_meta("ai_url") or "").strip()
        if not url:
            raise HTTPException(400, "Type the address first, for example http://192.168.1.50:11434")
        try:
            found = ai.models(url)
        except ai.AIError as e:
            raise HTTPException(502, str(e)) from e
        wanted = (body.model or db.get_meta("ai_model") or ai.DEFAULT_MODEL).strip()
        return {"ok": True, "host": push.host_of(url), "models": found, "model": wanted,
                "model_ok": wanted in found or any(m.split(":")[0] == wanted for m in found)}

    class ExplainBody(BaseModel):
        crash: str = Field("", max_length=160, pattern=r"^[\w.\- ]*$")

    def known_names(server_id: str) -> set[str]:
        names = set()
        for r in db.q("SELECT name, mc_name, username FROM players"):
            names |= {r["name"], r["mc_name"], r["username"]}
        for kind in ("whitelist", "op"):
            names |= {p["name"] for p in db.people(server_id, kind)}
        return {n for n in names if n}

    def recent_changes(server_id: str) -> list[str]:
        interesting = ("mods added", "mods removed", "mods updated", "applied", "settings changed", "mod side changed",
                       "stopped after repeated crashes", "update applied", "world plan")
        out, now = [], time.time()
        for h in db.history(server_id, limit=80):
            if now - h["at"] > 3 * 86400 or not any(h["action"].startswith(i) for i in interesting):
                continue
            d = h["detail"] if isinstance(h["detail"], dict) else {}
            what = ", ".join(str(n.get("title", n)) if isinstance(n, dict) else str(n) for k in ("added", "removed", "updated")
                             for n in (d.get(k) if isinstance(d.get(k), list) else []))
            mins = int((now - h["at"]) / 60)
            ago = f"{mins} min ago" if mins < 90 else f"{mins // 60} h ago" if mins < 2880 else f"{mins // 1440} days ago"
            out.append(f"{ago}: {h['action']}" + (f" ({what[:160]})" if what else ""))
        return out

    def explain_evidence(server_id: str, s: ServerSettings, crash: str) -> tuple[str, str, str]:
        """(kind, text, label) for the newest thing worth explaining: a crash report, else the end of the log."""
        folder = Path(s.data_path) / "crash-reports"
        failure = json.loads(db.get_meta("start_failure:" + server_id, "null") or "null") or {}
        wanted = Path(crash or failure.get("crash") or "").name
        files = []
        if folder.is_dir() and not folder.is_symlink():
            files = [f for f in folder.glob("*.txt") if f.is_file() and not f.is_symlink() and f.stat().st_size <= 4 * 1024**2]
        pick = next((f for f in files if wanted and f.name == wanted), None) or (max(files, key=lambda f: f.stat().st_mtime) if files else None)
        if pick is not None:
            return "crash", pick.read_text(encoding="utf-8", errors="replace")[:300_000], f"crash report {pick.name}"
        try:
            logs = dk.logs(server_id, tail=600)
        except DockerUnavailable:
            logs = ""
        if logs.strip():
            return "log", logs, "the end of the server log"
        raise HTTPException(409, "There is nothing to explain yet - no crash report and no log.")

    @app.post("/api/servers/{server_id}/explain")
    def explain(server_id: str, body: ExplainBody, who: str = Depends(user)):
        state = ai_state()
        if not state["enabled"]:
            raise HTTPException(409, "The AI helper is off. Set it up in Mudhut settings (top right) > AI helper.")
        row = get_server(server_id)
        s = settings_of(row)
        kind, raw, label = explain_evidence(server_id, s, body.crash)
        evidence = ai.scrub(ai.condense(raw), known_names(server_id))
        msgs = ai.messages(s.name, s.version, f"{s.type.title()}{' ' + s.loader_version if s.loader_version else ''}",
                           [ai.scrub(c, known_names(server_id)) for c in recent_changes(server_id)], evidence, kind)
        key = ai.cache_key(state["model"], msgs)
        try:
            last = json.loads(db.get_meta("ai_last:" + server_id) or "null")
        except ValueError:
            last = None
        if isinstance(last, dict) and last.get("key") == key:
            return {**last, "cached": True}
        if not ai_lock.acquire(timeout=1):
            raise HTTPException(409, "The AI helper is busy with another question - try again in a moment.")
        began = time.time()
        try:
            text = ai.ask(state["url"], state["model"], msgs)
        except ai.AIError as e:
            raise HTTPException(502, str(e)) from e
        finally:
            ai_lock.release()
        out = {"key": key, "text": text, "model": state["model"], "source": label, "seconds": round(time.time() - began, 1), "at": time.time()}
        db.set_meta("ai_last:" + server_id, json.dumps(out))
        db.log(server_id, who, "ai explained", {"source": label, "model": state["model"], "seconds": out["seconds"]})
        return {**out, "cached": False}

    @app.get("/api/notify")
    def notify_get(who: str = Depends(user)):
        c = mon.notify_cfg()
        return {"smtp_host": c["smtp_host"], "smtp_port": int(c["smtp_port"] or 587),
                "smtp_security": c["smtp_security"] or "starttls", "smtp_username": c["smtp_username"],
                "has_password": bool(c["smtp_password"]), "smtp_from": c["smtp_from"], "email_to": c["email_to"],
                "alerts": c["alerts"] != "0", "report_every": c["report_every"] or "off",
                "report_hour": int(c["report_hour"] or 8), "tz": mon.tz_name,
                "access_emails": c["access_emails"] != "0",
                "has_push": mon.pushing(), "push_host": push.host_of(db.get_meta("push_url") or ""),
                "push_format": db.get_meta("push_format") or "ntfy",
                "has_activity": mon.activity_on(), "activity_host": push.host_of(db.get_meta("activity_url") or ""),
                "activity_format": db.get_meta("activity_format") or "discord",
                "activity_joins": db.get_meta("activity_joins") != "0", "activity_leaves": db.get_meta("activity_leaves") != "0",
                "last_report_at": float(db.get_meta("last_report_at") or 0) or None}

    @app.put("/api/notify")
    def notify_set(body: NotifyBody, who: str = Depends(user)):
        # Mail servers reject a From without an address ("Mudhut" alone) - say so here,
        # not as a 501 on the test email.
        if body.smtp_from.strip() and not EMAIL_RE.match(parseaddr(body.smtp_from)[1]):
            raise HTTPException(400, "From needs an email address, e.g. Mudhut <mudhut@example.com>")
        for k, v in body.model_dump().items():
            if k in ("push_url", "activity_url"):
                if v is not None:
                    try:
                        db.set_meta(k, push.valid(v) if v.strip() else "")
                    except push.PushError as e:
                        raise HTTPException(400, str(e)) from e
            elif k == "smtp_password":
                if v is not None:
                    db.set_meta(k, v)
            elif isinstance(v, bool):
                db.set_meta(k, "1" if v else "0")
            else:
                db.set_meta(k, str(v).strip())
        if body.report_every == "off":
            db.set_meta("last_report_at", "")   # the next switch-on starts counting afresh
        return notify_get(who)

    @app.post("/api/notify/test")
    def notify_test(who: str = Depends(user)):
        try:
            c = mon.notify_cfg()
            mon.mail("[Mudhut] Test email", "Email from Mudhut works.", emails.layout(
                title="Email works!", kicker="Test email", preheader="Mudhut can send you email.",
                footer="You're getting this because someone pressed Send test email in Mudhut.",
                body=emails.p("If you're reading this, Mudhut can send email. Health alerts, reports and players' "
                              "invites and password links will all arrive looking like this.")
                + emails.stat_grid([("Server", f"{c['smtp_host']}:{c['smtp_port'] or 587}"),
                                    ("Security", (c["smtp_security"] or "starttls").upper()),
                                    ("From", parseaddr(c["smtp_from"])[1] or c["smtp_from"])])
                + emails.callout("ok", "All set", "Nothing else to do.")))
        except mailer.MailError as e:
            # Not 502: Cloudflare swaps a 502 for its own error page, hiding the reason.
            raise HTTPException(400, f"Email {e}") from e
        return {"ok": True, "to": mon.recipients()}

    @app.post("/api/notify/push-test")
    def notify_push_test(who: str = Depends(user)):
        if not mon.pushing():
            raise HTTPException(400, "Add the phone alert address first")
        try:
            mon.send_push(db.get_meta("push_url"), db.get_meta("push_format") or "ntfy", "Mudhut test", "Phone alerts from Mudhut work.", "warn")
        except push.PushError as e:
            raise HTTPException(400, str(e)) from e
        return {"ok": True, "host": push.host_of(db.get_meta("push_url"))}

    @app.post("/api/notify/activity-test")
    def notify_activity_test(who: str = Depends(user)):
        if not mon.activity_on():
            raise HTTPException(400, "Add the activity channel address first")
        try:
            mon.send_push(db.get_meta("activity_url"), db.get_meta("activity_format") or "discord", "Mudhut test",
                          "Player join and leave posts will appear here.", "info")
        except push.PushError as e:
            raise HTTPException(400, str(e)) from e
        return {"ok": True, "host": push.host_of(db.get_meta("activity_url"))}

    @app.post("/api/notify/report")
    def notify_report_now(who: str = Depends(user)):
        now = time.time()
        since = float(db.get_meta("last_report_at") or 0) or now - 86400
        try:
            mon.send_report(since, now)
        except mailer.MailError as e:
            # Not 502: Cloudflare swaps a 502 for its own error page, hiding the reason.
            raise HTTPException(400, f"Email {e}") from e
        return {"ok": True, "to": mon.recipients()}

    @app.get("/api/notify/report-preview", response_class=HTMLResponse)
    def notify_preview(who: str = Depends(user)):
        now = time.time()
        since = float(db.get_meta("last_report_at") or 0) or now - 86400
        return mon.build_report(since, now)[2]

    wake_times: dict[str, float] = {}

    @app.post("/api/play/{server_id}/wake")
    def wake(server_id: str, me: dict = Depends(player)):
        seen_server(me, server_id)          # before anything else: a hidden world must not show a pending job
        with operation(server_id, "wake") as reservation:
            row = seen_server(me, server_id)
            s = settings_of(row)
            if not s.players_can_wake and not me.get("admin"):
                raise HTTPException(403, "This server can't be started from here - ask the admin")
            if crashguard.get(db, server_id)["held"] and not me.get("admin"):
                raise HTTPException(409, "This server is switched off while the admin fixes a problem - try again later")
            if time.time() - wake_times.get(server_id, 0) < WAKE_COOLDOWN:
                return {"ok": True, "note": "already waking up"}
            if jobs.active(server_id):
                raise HTTPException(409, "The admin is working on this server right now - try again in a few minutes")
            if dk.status(server_id).get("state") == "running":
                return {"ok": True, "note": "already running"}
            try:
                check_world_free(server_id, row)
            except HTTPException as e:
                if me.get("admin"):
                    raise
                raise HTTPException(409, "Something else is using this server's world - tell the admin") from e
            try:
                dk.start(server_id)
            except DockerUnavailable as e:
                raise HTTPException(502, "Couldn't start it - tell the admin") from e
            wake_times[server_id] = time.time()
            db.log(server_id, f"player:{me['name']}", "woken from player page")
            return {"ok": True, "note": "waking up - give it a minute"}

    @app.post("/api/play/logout")
    def play_logout(request: Request):
        for k in ("player_id", "player_ver", "player_since"):
            request.session.pop(k, None)
        return {"ok": True}

    # ---- static admin page ----------------------------------------------------
    app.mount("/static", VersionedStatic(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return page("index.html")

    # ---- install as an app (PWA): two manifests (admin, player page), the service worker, an offline note ----
    def manifest(app_id: str, name: str, start: str, scope: str, description: str) -> JSONResponse:
        icon = lambda f, size, purpose: {"src": f"/static/{f}", "sizes": size, "type": "image/png", "purpose": purpose}
        return JSONResponse({"id": app_id, "name": name, "short_name": "Mudhut", "description": description, "start_url": start, "scope": scope,
                             "display": "standalone", "orientation": "any", "background_color": "#f5f0e8", "theme_color": "#3b2a1d",
                             "icons": [icon("icon-192.png", "192x192", "any"), icon("icon-512.png", "512x512", "any"),
                                       icon("icon-maskable-512.png", "512x512", "maskable")]},
                            media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def admin_manifest():
        return manifest("/", "Mudhut server admin", "/", "/", "Run your Minecraft servers: start, stop, mods, backups and players.")

    @app.get("/play.webmanifest", include_in_schema=False)
    def player_manifest():
        return manifest("/play", "Mudhut servers", "/play", "/play", "See which Minecraft servers are online, copy their address and join.")

    @app.get("/sw.js", include_in_schema=False)
    def service_worker():
        code = (STATIC / "sw.js").read_text(encoding="utf-8").replace("__VERSION__", STATIC_VERSION)
        # no-cache: the browser re-checks this file every time, so a new Mudhut replaces the old worker at once
        return Response(code, media_type="text/javascript", headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})

    @app.get("/offline.html", include_in_schema=False)
    def offline_page():
        return page("offline.html")

    @app.exception_handler(ValidationError)
    async def _validation(request: Request, exc: ValidationError):
        return JSONResponse({"detail": exc.errors()}, status_code=422)

    @asynccontextmanager
    async def lifespan(application):
        yield
        import asyncio
        await asyncio.to_thread(jobs.shutdown)

    app.router.lifespan_context = lifespan
    # ---- server managers (player page: Manage panel for servers an admin handed over) ----
    manager_service.install(app, manager_service.Deps(
        db=db, player=player, get_server=get_server, settings_of=settings_of,
        status=lambda sid: dk.status(sid), online=online, logs=lambda sid, tail: dk.logs(sid, tail=tail),
        power=lambda sid, action, who: power(sid, action, who),
        backup=lambda sid, who: start_job(sid, "backup", lambda p: run_backup(sid, "manual", p), who),
        health=lambda sid, s: mon.server_health(sid, s),
        lookup=lambda name: lookup(name), grant=grant, ungrant=ungrant,
        active_job=lambda sid: public_job(jobs.active(sid)), pending=pending,
        apply=lambda sid, who: apply(sid, override_dependencies=False, set_aside_old=False, who=who),
        save_settings=lambda sid, new, who: update(sid, new, who),
        mc_versions=lambda t: versions.minecraft_versions(t.upper()),
        loader_versions=lambda t, mc: versions.loader_versions(t.upper(), mc),
        pack_view=pack_view, pack_search=lambda sid, q, source: pack_mod_search(sid, q, source, "manager"),
        pack_cf_files=lambda sid, project: cf_mod_files(sid, project, "manager"),
        pack_add=lambda sid, source, project, file_id, version_id, who: pack_add(
            sid, ModAddBody(source=source, project=project, file_id=file_id, version_id=version_id), who),
        pack_versions=lambda sid, project, source: pack_mod_versions(sid, project, source, "manager"),
        pack_preview=lambda sid, project, version, source: pack_mod_preview(sid, project, version, source, "manager"),
        pack_version=lambda sid, pid, version_id, who: pack_mod_version(sid, pid, ModVersionBody(version_id=version_id), who),
        pack_pin=lambda sid, pid, pinned, who: pack_mod_pin(sid, pid, ModPinBody(pinned=pinned), who),
        pack_remove=lambda sid, pid, who: pack_remove(sid, pid, who),
        pack_side=lambda sid, pid, client_only, who: pack_side(sid, pid, ModSideBody(client_only=client_only), who),
        pack_update=lambda sid, who: pack_update(sid, who=who),
        adopt_preview=lambda sid: pack_adopt_preview(sid, "manager"),
        adopt_apply=lambda sid, digest, who: pack_adopt(sid, AdoptBody(digest=digest), who), updates=update_svc))

    return app
