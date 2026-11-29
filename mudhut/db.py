"""SQLite storage. Small on purpose: settings are JSON blobs validated by
ServerSettings, so adding a setting never needs a migration."""
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Optional

from . import private_state

SCHEMA = """
CREATE TABLE IF NOT EXISTS world_plans (
 server_id TEXT PRIMARY KEY REFERENCES servers(id) ON DELETE CASCADE, document TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS world_discovery (
 server_id TEXT PRIMARY KEY REFERENCES servers(id) ON DELETE CASCADE, document TEXT NOT NULL, at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS world_schedules (
 server_id TEXT PRIMARY KEY REFERENCES servers(id) ON DELETE CASCADE,
 spec TEXT NOT NULL, zone TEXT NOT NULL, next_run REAL, retry_at REAL NOT NULL DEFAULT 0,
 enabled INTEGER NOT NULL DEFAULT 1, running INTEGER NOT NULL DEFAULT 0,
 last_result TEXT NOT NULL DEFAULT '', last_run REAL
);
CREATE TABLE IF NOT EXISTS world_plan_runs (
 id INTEGER PRIMARY KEY, server_id TEXT NOT NULL, job_id INTEGER, started REAL NOT NULL,
 finished REAL, state TEXT NOT NULL, message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS world_plan_runs_server ON world_plan_runs(server_id,id DESC);
CREATE TABLE IF NOT EXISTS built_areas (
 server_id TEXT NOT NULL REFERENCES servers(id) ON DELETE CASCADE,
 dimension TEXT NOT NULL, x REAL NOT NULL, z REAL NOT NULL, radius REAL NOT NULL,
 shape TEXT NOT NULL, source TEXT NOT NULL, at REAL NOT NULL,
 PRIMARY KEY(server_id,dimension)
);
CREATE TABLE IF NOT EXISTS exploration (
 server_id TEXT NOT NULL REFERENCES servers(id) ON DELETE CASCADE,
 dimension TEXT NOT NULL, player TEXT NOT NULL, distance REAL NOT NULL, at REAL NOT NULL,
 PRIMARY KEY(server_id,dimension,player)
);
CREATE TABLE IF NOT EXISTS world_positions (
 server_id TEXT NOT NULL REFERENCES servers(id) ON DELETE CASCADE,
 player TEXT NOT NULL, dimension TEXT NOT NULL, x REAL NOT NULL, z REAL NOT NULL, at REAL NOT NULL,
 PRIMARY KEY(server_id,player)
);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS restore_staging (
    path TEXT PRIMARY KEY, device INTEGER NOT NULL, inode INTEGER NOT NULL,
    parent_device INTEGER NOT NULL, parent_inode INTEGER NOT NULL,
    owner_pid INTEGER NOT NULL, owner_start TEXT NOT NULL,
    world_path TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id         INTEGER PRIMARY KEY,
    username   TEXT NOT NULL UNIQUE,
    pw_hash    TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS servers (
    id            TEXT PRIMARY KEY,
    settings      TEXT NOT NULL,          -- desired settings (JSON)
    applied       TEXT,                   -- settings as last applied to the container (JSON)
    rcon_password TEXT NOT NULL,
    created_at    REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS people (
    server_id TEXT NOT NULL REFERENCES servers(id) ON DELETE CASCADE,
    kind      TEXT NOT NULL CHECK (kind IN ('whitelist', 'op')),
    uuid      TEXT NOT NULL,
    name      TEXT NOT NULL,
    added_at  REAL NOT NULL,
    PRIMARY KEY (server_id, kind, uuid)
);
CREATE TABLE IF NOT EXISTS history (
    id        INTEGER PRIMARY KEY,
    server_id TEXT NOT NULL,
    at        REAL NOT NULL,
    actor     TEXT NOT NULL,
    action    TEXT NOT NULL,
    detail    TEXT NOT NULL               -- JSON
);
CREATE INDEX IF NOT EXISTS history_server ON history(server_id, at DESC);
CREATE INDEX IF NOT EXISTS history_activity ON history(at DESC, id DESC);
CREATE TABLE IF NOT EXISTS backups (
    id         INTEGER PRIMARY KEY,
    server_id  TEXT NOT NULL,
    file       TEXT NOT NULL,             -- absolute path of the archive
    size       INTEGER,
    kind       TEXT NOT NULL,             -- scheduled | manual | pre-apply | pre-restore
    state      TEXT NOT NULL,             -- running | ok | failed | deleted
    note       TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS backups_server ON backups(server_id, created_at DESC);
CREATE TABLE IF NOT EXISTS jobs (                -- background jobs, kept so a restart can't lose one
    id        INTEGER PRIMARY KEY,
    server_id TEXT NOT NULL,
    kind      TEXT NOT NULL,
    actor     TEXT NOT NULL,
    state     TEXT NOT NULL,                     -- running | ok | failed | interrupted
    message   TEXT NOT NULL DEFAULT '',
    started   REAL NOT NULL,
    finished  REAL,
    recovery  TEXT NOT NULL DEFAULT '',          -- what to do after an interruption
    dismissed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS jobs_server ON jobs(server_id, started DESC);
CREATE TABLE IF NOT EXISTS players (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,             -- display name on the player page
    mc_name    TEXT NOT NULL DEFAULT '',  -- Minecraft account (optional)
    mc_uuid    TEXT NOT NULL DEFAULT '',
    token_hash TEXT,                      -- sha256 of their one-time invite/reset link; NULL = none
    created_at REAL NOT NULL,
    last_seen  REAL,
    revoked    INTEGER NOT NULL DEFAULT 0 -- 1 = account switched off
);
CREATE UNIQUE INDEX IF NOT EXISTS players_token ON players(token_hash);
CREATE TABLE IF NOT EXISTS metrics (          -- one row per server per minute, kept 14 days
    server_id TEXT NOT NULL,
    at        REAL NOT NULL,
    running   INTEGER NOT NULL,
    cpu       REAL,                           -- cores in use (1.0 = one full core)
    mem_mb    INTEGER,
    limit_mb  INTEGER,
    rx_bps    REAL,                           -- network bytes/second
    tx_bps    REAL,
    players   INTEGER,
    disk      INTEGER                         -- world folder bytes (sampled every 30 min)
);
CREATE INDEX IF NOT EXISTS metrics_server ON metrics(server_id, at);
CREATE TABLE IF NOT EXISTS host_metrics (
 at REAL PRIMARY KEY,
 cpu_pct REAL,
 load1 REAL,
 ram_used REAL,
 ram_available REAL,
 ram_total REAL,
 swap_used REAL,
 swap_total REAL,
 servers_free REAL,
 servers_total REAL,
 backups_free REAL,
 backups_total REAL,
 rx_bps REAL,
 tx_bps REAL
);
CREATE TABLE IF NOT EXISTS health_events (
    id        INTEGER PRIMARY KEY,
    server_id TEXT NOT NULL,
    at        REAL NOT NULL,
    kind      TEXT NOT NULL,                  -- lag | watchdog | oom | java | deps | crash | errors | stopped
    severity  TEXT NOT NULL,                  -- info | warn | bad
    title     TEXT NOT NULL,
    detail    TEXT NOT NULL DEFAULT '{}'      -- JSON
);
CREATE INDEX IF NOT EXISTS health_server ON health_events(server_id, at DESC);
CREATE TABLE IF NOT EXISTS player_servers (   -- the servers a player belongs on (the admin's choice)
    player_id   INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    server_id   TEXT NOT NULL,
    assigned_at REAL NOT NULL,
    PRIMARY KEY (player_id, server_id)
);
CREATE TABLE IF NOT EXISTS player_favourites (   -- the worlds a player starred
    player_id INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    server_id TEXT NOT NULL,
    added_at  REAL NOT NULL,
    PRIMARY KEY (player_id, server_id)
);
CREATE TABLE IF NOT EXISTS suggestions (     -- "can we have this mod / a new server" from the player page
    id         INTEGER PRIMARY KEY,
    player_id  INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,                  -- mod | server | problem
    server_id  TEXT NOT NULL DEFAULT '',       -- the server a mod is wanted on ('' for a new server)
    title      TEXT NOT NULL,                  -- the mod's name, or the idea for a server/modpack
    link       TEXT NOT NULL DEFAULT '',
    note       TEXT NOT NULL DEFAULT '',
    state      TEXT NOT NULL DEFAULT 'waiting', -- waiting | planned | done | declined | withdrawn
    reason     TEXT NOT NULL DEFAULT '',       -- what the admin tells the player
    created_at REAL NOT NULL,
    decided_at REAL,
    decided_by TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS suggestions_state ON suggestions(state, created_at);
CREATE TABLE IF NOT EXISTS suggestion_votes (  -- "me too" on someone else's request (the asker counts as the first)
    suggestion_id INTEGER NOT NULL REFERENCES suggestions(id) ON DELETE CASCADE,
    player_id     INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    created_at    REAL NOT NULL,
    PRIMARY KEY (suggestion_id, player_id)
);
CREATE TABLE IF NOT EXISTS suggestion_replies (  -- a short back-and-forth on one request
    id            INTEGER PRIMARY KEY,
    suggestion_id INTEGER NOT NULL REFERENCES suggestions(id) ON DELETE CASCADE,
    player_id     INTEGER REFERENCES players(id) ON DELETE CASCADE,   -- NULL = the admin wrote it
    author        TEXT NOT NULL,
    body          TEXT NOT NULL,
    created_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS suggestion_replies_s ON suggestion_replies(suggestion_id, created_at);
CREATE TABLE IF NOT EXISTS watches (           -- "email me when ...": a server comes back (one-shot) or a friend joins
    player_id  INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,                  -- online | friend
    target     TEXT NOT NULL,                  -- server id, or the friend's Minecraft name in lower case
    created_at REAL NOT NULL,
    last_sent  REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (player_id, kind, target)
);
CREATE INDEX IF NOT EXISTS watches_target ON watches(kind, target);
CREATE TABLE IF NOT EXISTS events (            -- news and events the admin posts on the player page
    id         INTEGER PRIMARY KEY,
    title      TEXT NOT NULL,
    body       TEXT NOT NULL DEFAULT '',
    server_id  TEXT NOT NULL DEFAULT '',       -- '' = everyone
    starts_at  REAL,                           -- NULL = news (no date)
    created_at REAL NOT NULL,
    created_by TEXT NOT NULL DEFAULT '',
    mailed_at  REAL
);
CREATE TABLE IF NOT EXISTS event_rsvps (       -- "I'm coming"
    event_id   INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    player_id  INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    created_at REAL NOT NULL,
    PRIMARY KEY (event_id, player_id)
);
CREATE TABLE IF NOT EXISTS chat_messages (     -- the in-game chat (read from the log) and what was sent from the web
    id        INTEGER PRIMARY KEY,
    server_id TEXT NOT NULL,
    at        REAL NOT NULL,
    name      TEXT NOT NULL,                   -- Minecraft name, or the web sender's shown name
    body      TEXT NOT NULL,
    kind      TEXT NOT NULL,                   -- game | emote | join | leave | web
    player_id INTEGER,                         -- web messages: who sent it (NULL = the admin)
    hidden    INTEGER NOT NULL DEFAULT 0       -- removed by the admin
);
CREATE INDEX IF NOT EXISTS chat_messages_s ON chat_messages(server_id, id);
CREATE TABLE IF NOT EXISTS places (            -- named spots players save ("Dave's base"); shared ones are map pins
    id         INTEGER PRIMARY KEY,
    server_id  TEXT NOT NULL,                  -- no cascade: a removed server can come back with its places
    player_id  INTEGER REFERENCES players(id) ON DELETE CASCADE,   -- NULL = the admin
    owner      TEXT NOT NULL,
    name       TEXT NOT NULL,
    note       TEXT NOT NULL DEFAULT '',
    dim        TEXT NOT NULL,
    x          INTEGER NOT NULL,
    y          INTEGER NOT NULL,
    z          INTEGER NOT NULL,
    shared     INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS places_s ON places(server_id, dim);
CREATE TABLE IF NOT EXISTS screenshots (       -- the per-server picture gallery on the player page
    id         INTEGER PRIMARY KEY,
    server_id  TEXT NOT NULL,                  -- no cascade: a removed server can come back with its pictures
    player_id  INTEGER REFERENCES players(id) ON DELETE SET NULL,  -- NULL = the admin, or a removed player
    author     TEXT NOT NULL,
    caption    TEXT NOT NULL DEFAULT '',
    ext        TEXT NOT NULL,
    size       INTEGER NOT NULL,
    thumb      INTEGER NOT NULL DEFAULT 0,     -- a small copy was uploaded too
    event_id   INTEGER REFERENCES events(id) ON DELETE SET NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS screenshots_s ON screenshots(server_id, id DESC);
CREATE TABLE IF NOT EXISTS playtime (         -- seconds online per player per local day, from the monitor
    server_id TEXT NOT NULL,
    name      TEXT NOT NULL,
    day       TEXT NOT NULL,                   -- YYYY-MM-DD in Mudhut's time zone
    seconds   REAL NOT NULL,
    PRIMARY KEY (server_id, name, day)
);
CREATE TABLE IF NOT EXISTS activity_log (      -- who joined and left, for the "Lately" list on the player page (kept 14 days)
    server_id TEXT NOT NULL,
    at        REAL NOT NULL,
    kind      TEXT NOT NULL,                   -- join | leave
    name      TEXT NOT NULL,
    seconds   INTEGER                          -- how long the session was, on a leave
);
CREATE INDEX IF NOT EXISTS activity_log_at ON activity_log(server_id, at);
CREATE TABLE IF NOT EXISTS player_seen (
    server_id TEXT NOT NULL,
    name      TEXT NOT NULL,
    last_seen REAL NOT NULL,
    PRIMARY KEY (server_id, name)
);
CREATE TABLE IF NOT EXISTS player_names (
 uuid TEXT NOT NULL, name TEXT NOT NULL,
 PRIMARY KEY(uuid,name)
);
CREATE TABLE IF NOT EXISTS removed_servers (  -- taken out of Mudhut; files kept, so it can be brought back
    id            TEXT PRIMARY KEY,
    settings      TEXT NOT NULL,
    applied       TEXT,
    rcon_password TEXT NOT NULL,
    created_at    REAL NOT NULL,
    people        TEXT NOT NULL DEFAULT '[]', -- whitelist + ops (JSON)
    removed_at    REAL NOT NULL,
    removed_by    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scheduled_tasks (  -- timed restarts / messages / commands / backups (tasks.py)
    id          INTEGER PRIMARY KEY,
    server_id   TEXT NOT NULL,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL,
    arg         TEXT NOT NULL DEFAULT '',
    days        INTEGER NOT NULL,                 -- bit 0 = Monday ... bit 6 = Sunday
    at_time     TEXT NOT NULL,                    -- HH:MM in Mudhut's time zone
    warn        TEXT NOT NULL DEFAULT '[]',       -- minutes before to warn players
    enabled     INTEGER NOT NULL DEFAULT 1,
    next_run    REAL NOT NULL DEFAULT 0,
    tz          TEXT NOT NULL DEFAULT '',         -- the zone next_run was worked out in
    warned      TEXT NOT NULL DEFAULT '{}',       -- warnings already sent for the run due at next_run
    last_run    REAL,
    last_result TEXT NOT NULL DEFAULT '',
    created_by  TEXT NOT NULL DEFAULT '',
    created_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS push_subscriptions (   -- one row per browser that turned notifications on (push.py)
    endpoint   TEXT PRIMARY KEY,
    username   TEXT NOT NULL,
    p256dh     TEXT NOT NULL,
    auth       TEXT NOT NULL,
    events     TEXT NOT NULL DEFAULT '[]',          -- push.EVENTS keys this device wants
    agent      TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    last_ok    REAL,
    fails      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS staff_servers (   -- the servers a moderator may use (all_servers=1 on the user = every server)
    username  TEXT NOT NULL,
    server_id TEXT NOT NULL,
    PRIMARY KEY(username, server_id)
);
CREATE TABLE IF NOT EXISTS player_extras (   -- 0.53: what a player keeps for their own game, per world (personal.py). Additive only.
    player_id     INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    server_id     TEXT NOT NULL,                -- no link to servers: removing a world and bringing it back keeps these
    project_id    TEXT NOT NULL,                -- the Modrinth project
    source        TEXT NOT NULL,                -- 'own' (they searched for it) or 'offered' (they ticked an admin's/suggested one)
    kind          TEXT NOT NULL,                -- mod / resourcepack / shader
    resolved      TEXT NOT NULL DEFAULT '',     -- own rows: the extras.Extra as JSON (files, addresses, checksums)
    warn          TEXT NOT NULL DEFAULT '',     -- the plain reason Modrinth's side fields were unclear
    for_minecraft TEXT NOT NULL DEFAULT '',
    for_loader    TEXT NOT NULL DEFAULT '',
    state         TEXT NOT NULL DEFAULT 'ready',   -- ready / waiting (no build for this version yet)
    added_at      REAL NOT NULL,
    checked_at    REAL NOT NULL,
    PRIMARY KEY (player_id, server_id, project_id)
);
CREATE TABLE IF NOT EXISTS player_pack_links (   -- 0.53: the private Prism link. Only the hash of the token is kept.
    token_hash TEXT PRIMARY KEY,
    player_id  INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    server_id  TEXT NOT NULL,
    created_at REAL NOT NULL,
    last_used  REAL,
    revoked_at REAL,
    revoked_by TEXT                             -- 'player' (Regenerate) or 'staff'
);
CREATE INDEX IF NOT EXISTS player_pack_links_owner ON player_pack_links(player_id, server_id);
"""


class DB:
    def __init__(self, path: Path):
        private_state.directory(path.parent)
        private_state.file(path)
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = path.with_name(path.name + suffix)
            if sidecar.exists() or sidecar.is_symlink():
                private_state.file(sidecar)
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)
        self._migrate()
        self._lock = threading.Lock()

    def _migrate(self) -> None:
        """Columns added after the first release. ADD COLUMN is cheap and idempotent here."""
        if self._conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='access_requests'").fetchone():
            # 0.51.0 removed access requests. Close the waiting ones quietly (no emails) and note it once.
            closed = self._conn.execute("SELECT count(*) FROM access_requests WHERE state='waiting'").fetchone()[0]
            self._conn.execute("INSERT INTO history(server_id, at, actor, action, detail) VALUES('', ?, 'mudhut', ?, '{}')",
                               (time.time(), f"access requests removed ({closed} closed)"))
            self._conn.execute("DROP TABLE access_requests")
        have = {r["name"] for r in self._conn.execute("PRAGMA table_info(players)")}
        for col, ddl in (("username", "TEXT"),                          # login name, chosen by the player
                         ("pw_hash", "TEXT"),                           # bcrypt; NULL = not set up yet
                         ("session_ver", "INTEGER NOT NULL DEFAULT 0"), # bump = log out every device
                         ("token_expires", "REAL"),
                         ("email", "TEXT NOT NULL DEFAULT ''"),          # optional: emailed links + "Forgot password?"
                         ("reset_mailed_at", "REAL")):                  # last self-service reset email (cooldown)
            if col not in have:
                self._conn.execute(f"ALTER TABLE players ADD COLUMN {col} {ddl}")
        for col,ddl in (("proven_at","REAL"),("claim_started","REAL NOT NULL DEFAULT 0"),
                        ("claim_expires","REAL NOT NULL DEFAULT 0"),("claim_error","TEXT NOT NULL DEFAULT ''")):
            if col not in have:
                self._conn.execute(f"ALTER TABLE players ADD COLUMN {col} {ddl}")
        if 'claim_started' not in have:
            now=time.time()
            self._conn.execute('UPDATE players SET claim_started=?,claim_expires=?',(now,now+14*86400))
        self._conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS players_proven_uuid ON players(lower(mc_uuid)) WHERE proven_at IS NOT NULL")
        if 'manager' not in {r['name'] for r in self._conn.execute('PRAGMA table_info(player_servers)')}:
            self._conn.execute('ALTER TABLE player_servers ADD COLUMN manager INTEGER NOT NULL DEFAULT 0')   # 1 = may manage this server from the player page
        if 'stats_hidden' not in have:
            self._conn.execute('ALTER TABLE players ADD COLUMN stats_hidden INTEGER NOT NULL DEFAULT 0')
        if 'email_friend_alerts' not in have:
            # Following someone already opts into email on existing installs.
            self._conn.execute('ALTER TABLE players ADD COLUMN email_friend_alerts INTEGER NOT NULL DEFAULT 1')
        self._conn.execute("INSERT OR IGNORE INTO player_names(uuid,name) SELECT lower(mc_uuid),mc_name FROM players WHERE mc_uuid!='' AND mc_name!=''")
        self._conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS players_username ON players(lower(username))")
        have = {r["name"] for r in self._conn.execute("PRAGMA table_info(users)")}
        if "session_ver" not in have:  # bump = sign the admin out everywhere
            self._conn.execute("ALTER TABLE users ADD COLUMN session_ver INTEGER NOT NULL DEFAULT 0")
        for col, ddl in (("invite_hash", "TEXT"),       # one-time link to choose a password (new admin / reset)
                         ("invite_expires", "REAL"),
                         ("last_login", "REAL"),
                         ("added_by", "TEXT NOT NULL DEFAULT ''"),
                         ("role", "TEXT NOT NULL DEFAULT 'admin'"),       # 'admin' or 'moderator' (see staff.py)
                         ("all_servers", "INTEGER NOT NULL DEFAULT 0"),   # moderator: every server, now and later
                         ("perms", "TEXT NOT NULL DEFAULT '[]'"),         # moderator: JSON list of staff.PERMS keys
                         ("max_memory_gb", "REAL NOT NULL DEFAULT 0"),    # moderator: most RAM they may give a server; 0 = no cap
                         ("totp_secret", "TEXT NOT NULL DEFAULT ''"),     # set while setting up and once on
                         ("totp_enabled", "INTEGER NOT NULL DEFAULT 0"),
                         ("totp_last", "INTEGER NOT NULL DEFAULT 0"),     # last time step used, so a code can't be replayed
                         ("recovery_codes", "TEXT NOT NULL DEFAULT '[]'")):  # JSON list of sha256 hashes
            if col not in have:
                self._conn.execute(f"ALTER TABLE users ADD COLUMN {col} {ddl}")
        if "project" not in {r["name"] for r in self._conn.execute("PRAGMA table_info(suggestions)")}:
            self._conn.execute("ALTER TABLE suggestions ADD COLUMN project TEXT NOT NULL DEFAULT ''")   # Modrinth slug from the link
        have = {r["name"] for r in self._conn.execute("PRAGMA table_info(backups)")}
        if "runtime" not in have:
            self._conn.execute("ALTER TABLE backups ADD COLUMN runtime TEXT")
        for col, ddl in (("checked_at", "REAL"), ("check_ok", "INTEGER"), ("check_note", "TEXT"),    # archive read through
                         ("booted_at", "REAL"), ("boot_ok", "INTEGER"), ("boot_note", "TEXT")):      # test boot
            if col not in have:
                self._conn.execute(f"ALTER TABLE backups ADD COLUMN {col} {ddl}")

    def q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, args).fetchall()

    def one(self, sql: str, args: tuple = ()) -> Optional[sqlite3.Row]:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql: str, args: tuple = ()) -> int:
        with self._lock:
            return self._conn.execute(sql, args).rowcount

    def insert(self, sql: str, args: tuple = ()) -> int:
        with self._lock:
            return self._conn.execute(sql, args).lastrowid

    def claim_setup(self, username: str, pw_hash: str, settings: dict[str, str]) -> bool:
        """Claim first-run setup across connections and commit account/settings together."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                if self._conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None:
                    self._conn.rollback()
                    return False
                self._conn.execute("INSERT INTO users(username,pw_hash,created_at) VALUES(?,?,?)",
                                   (username, pw_hash, time.time()))
                self._conn.executemany("INSERT INTO meta(key,value) VALUES(?,?) "
                                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value", settings.items())
                self._conn.commit()
                return True
            except BaseException:
                self._conn.rollback()
                raise

    # ---- meta -------------------------------------------------------------
    def get_meta(self, key: str, default: str = "") -> str:
        row = self.one("SELECT value FROM meta WHERE key=?", (key,))
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        self.x("INSERT INTO meta(key, value) VALUES(?, ?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # ---- history ----------------------------------------------------------
    def log(self, server_id: str, actor: str, action: str, detail: Any = None) -> None:
        self.x("INSERT INTO history(server_id, at, actor, action, detail) VALUES(?,?,?,?,?)",
               (server_id, time.time(), actor, action, json.dumps(detail or {})))

    def history(self, server_id: str, limit: int = 200) -> list[dict]:
        rows = self.q("SELECT id, at, actor, action, detail FROM history WHERE server_id=? "
                      "ORDER BY at DESC, id DESC LIMIT ?", (server_id, limit))
        return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]

    # ---- people -----------------------------------------------------------
    def people(self, server_id: str, kind: str) -> list[dict]:
        return [dict(r) for r in self.q(
            "SELECT uuid, name, added_at FROM people WHERE server_id=? AND kind=? ORDER BY lower(name)",
            (server_id, kind))]
