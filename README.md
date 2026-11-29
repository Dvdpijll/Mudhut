# Mudhut

**Self-hosted modpack publishing for Minecraft servers.**
Update the pack once — the server and every player are on it the next time they press Play.

> **Status: local release candidate preparation.** See the verification evidence and remaining security findings before distributing this build.

## The problem

Running a few Minecraft servers for friends gets messy fast:

- Modpack updates mean re-downloading packs on the server, then getting every player to update by hand — and anyone who misses it can't connect.
- Server settings (RAM, version, whitelist, ops, backups) end up scattered across compose files, `server.properties` and memory.
- Every server needs its own port, and players have to remember which is which.

## What Mudhut does

- **Modpacks from CurseForge, Modrinth or packwiz.** Search, pick a version from the list, press **Apply**. Every pack is pinned, so nothing upgrades behind your back, and the world is backed up before each change.
- **One page for every setting.** RAM, version, loader, game mode, difficulty, PvP, view distance, whitelist, ops and backups, with a history of every change.
- **Backups built in.** Scheduled, manual, and automatic before every apply or restore. Retention is last N + daily + weekly. Download or restore with a click; a restore never deletes the world it replaces.
- **No ports for players.** Every server gets its own address (`survival.mc.example.com`) on the standard port, via mc-router.
- **Servers sleep when empty** and wake when someone joins, so idle servers don't hold RAM.
- **See everything.** A monitor of every Minecraft container on the host, including ones Mudhut doesn't manage yet, with one-click import that keeps the world, settings, whitelist and ops.
- **Health checks with real advice.** Every 5 minutes Mudhut reads each server's log and crash reports: missed ticks,
  freezes, crashes (with the suspected mod), out-of-memory, wrong Java, missing mods, unexpected stops. It turns them
  into concrete fixes ("view distance 16 → 10", "add FerriteCore") with a one-click *Use these settings*.
- **Graphs for every server.** CPU, memory against its cap, players online, network and world size, sampled every
  minute and kept for 14 days.
- **Email alerts and reports** through any SMTP server: an alert when something breaks, and a daily or weekly report
  with health, play time, peak players, backups and disk space.
- **Console and logs** in the browser, and a **file editor** for each server's config files: you see a diff before
  you save, JSON is checked, a save is refused if the file changed meanwhile, and every old version is kept.
- **Timed tasks.** Restart a server every night at 04:00 with a warning to players 10, 5 and 1 minutes before; send a
  message, run a command or take a backup on the days you choose.
- **Staff with their own permissions.** Give someone a Moderator account for just the servers you pick, and tick
  exactly what they may do (run the server, whitelist, backups, settings, versions and packs, files, timed tasks...).
  Add a RAM cap if you like. Every change they make is in History with their name.
- **Notifications in the browser**, with no app: a pop-up when a server has a problem, a backup fails, a task goes
  wrong or someone asks to join. Moderators only hear about their own servers.
- **Optional two-factor sign-in** (scan a QR code) and optional **sign-in through Authelia** or another proxy.
- **Tells you when a new version is out**, with the commands to update.

## Install and update this local candidate

Mudhut is published as [`dvdpijll/mudhut`](https://hub.docker.com/r/dvdpijll/mudhut) for **Linux/amd64**.
Native ARM/Raspberry Pi support is unverified.

**Mudhut and mc-router control Docker through its socket, which gives them
host-level authority. Use a dedicated host or VM.** Admin binds to localhost by
default; the player listener also defaults to localhost for an HTTPS proxy.

### From Docker Hub

Download `docker-compose.hub.yml` and `.env.example` from this repository into an empty folder, then:

```sh
mv docker-compose.hub.yml docker-compose.yml
cp .env.example .env        # set SERVERS_ROOT and BACKUPS_ROOT; pin MUDHUT_TAG=<version> if you like
docker compose pull && docker compose up -d
```

### From a release bundle

Use a verified local release bundle containing the image archive, checksum
manifest, Compose and installer. From its directory on the dedicated Linux host:

```sh
SERVERS_ROOT=/srv/minecraft/servers BACKUPS_ROOT=/srv/minecraft/backups \
  sh install.sh install --directory /opt/mudhut
```

Docker, Compose and Python 3.12+ are prerequisites; use a root shell for the default
`/opt` and `/srv` paths. The installer validates inputs,
verifies the bundle, loads its exact image ID and waits for app health. It does not
download remote scripts or install Docker. Existing Compose is preserved on update.

Read [installation, HTTPS/cookie setup, state backup, upgrade and rollback](docs/install-release.md)
before use. `SECURE_COOKIES` affects both listeners: private admin HTTP also needs
HTTPS once Secure cookies are enabled. The [outbound policy](docs/outbound-policy.md)
requires an explicit deployment allowlist for internal HTTP/HTTPS services.

For a local source build on a separate development Docker host, copy `.env.example`
to `.env`, select and create separate world and backup directories, then run:

```sh
docker compose up -d --build
```

Open `http://127.0.0.1:8080` locally, read `data/setup-code` privately, create the
admin and configure the intended domain. Game TCP defaults to 25565. The detailed
guide covers remote private admin access and public player HTTPS.

Update from the next verified bundle with `sh install.sh update --directory /opt/mudhut`.
It first snapshots the database, session key, other private state, settings and
stacks, then replaces only the Mudhut service image. Keep world backups separately.
The final candidate report records exactly which installation and recovery paths
were verified; a successful app restart is not a general compatibility guarantee.

### Staff, two-factor and notifications

- **Settings > Admins** adds people. A *Moderator* sees only the servers you tick and can do only what you tick (the permission
  list has presets). They can never add or remove servers, manage admins or change Mudhut's own settings.
- **Settings > Two-factor sign-in** adds an authenticator-app code to your login. Lost your phone? Another admin can reset it, or
  `docker compose exec mudhut python -m mudhut reset-password` clears it for the account it resets.
- **Settings > Sign in through Authelia...** lets a reverse proxy you trust tell Mudhut who is signed in. Trust only the
  proxy's own address, and make sure people can't reach Mudhut except through it.
- **Settings > Notifications on this device** needs the page to be opened over **HTTPS** (browsers only allow notifications there);
  on an iPhone, add the page to the Home Screen first.

### Forgotten admin password

```bash
docker compose exec mudhut python -m mudhut reset-password
```

prints a new random password and signs out every admin session.

## Development

### Backup compatibility

Version 0.1.1 records the applied server runtime alongside each new backup and restores it with the world.
Older archives, and the archive taken before an imported world's first Apply, remain downloadable but need
manual recovery with a known compatible Minecraft version and modpack. Their Restore button is disabled
because Mudhut cannot safely infer that runtime.

Backups refuse symlinks and unreadable files rather than silently losing them. Restore needs an ordinary
directory, not a filesystem mount point, and must be able to preserve its owner's permissions. Keep backup
storage outside world directories.

Packwiz packs are frozen and hash-checked on Apply. Restarting keeps that snapshot; Apply fetches an update.
The public player address must be configured to offer players the matching snapshot link. Metadata limits
and supported hashes are described in [the design decisions](docs/DESIGN.md).

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
MUDHUT_DOCKER=false MUDHUT_SECURE_COOKIES=false MUDHUT_DATA_DIR=./dev/data \
  MUDHUT_STACKS_DIR=./dev/stacks MUDHUT_BACKUPS_DIR=./dev/backups MUDHUT_SERVERS_ROOT=$PWD/dev/servers \
  .venv/bin/python -m mudhut
```

## Security

Mudhut controls Docker on its host, so the admin page is effectively root on that machine: keep it on your own network and
put anything public behind HTTPS. See [SECURITY.md](SECURITY.md) for the details and how to report a problem.

## License

[MIT](LICENSE).

## Built on

- [itzg/minecraft-server](https://github.com/itzg/docker-minecraft-server) — the server containers
- [packwiz](https://github.com/packwiz/packwiz) — pack format and client auto-update
- [mc-router](https://github.com/itzg/mc-router) — hostname routing and auto-sleep
- [Prism Launcher](https://prismlauncher.org/) — the player side

## Not affiliated with Mojang

Mudhut is not an official Minecraft product and is not approved by or associated with Mojang or Microsoft.
Running a Minecraft server requires accepting the [Minecraft EULA](https://www.minecraft.net/eula).
