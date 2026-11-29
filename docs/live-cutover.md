# Owner-run cutover from live 0.51.1

This pack does not authorise an agent to run a production cutover. The owner runs
each stage. Original Compose and port bindings are preserved; the router is not
an update target. Docker socket access grants host-level authority: use a
dedicated host/VM and keep the admin listener private.

## Before the shadow

- Retain the old local image ID; do not prune images or recovery state.
- Extract the supplied Linux/amd64 bundle locally. Do not build from a mutable
  remote branch or pull an image for the cutover.
- Confirm the real installation directory and app container name. The script
  requires `docker-compose.yml`, bind-mounted `data/` and `stacks/` under that
  directory. It stops if the live layout differs; adapt and review the pack
  rather than guessing paths or moving live data.
- Obtain the **exact origins** of the live Ollama and alert/activity webhooks.
  Include scheme, hostname and non-default port, not topic paths, credentials or
  query tokens. Nothing is automatically added to the allowlist. Origins must be
  reachable from the Mudhut container; its localhost is not the Docker host.
- Keep production HTTPS/DNS and SMTP/browser-push delivery as separate owner
  tests. `MUDHUT_SECURE_COOKIES=true` also requires HTTPS for admin; plain HTTP
  admin cannot keep that secure cookie. Use an SSH tunnel/VPN for private admin.

## 1. Start the shadow first

Use the revised `D:\Projects\shadow-mudhut-rc.ps1`, which is a copy of the bundled
`scripts/shadow_mudhut_rc.ps1`. It accepts `-BundleDirectory`, `-State`, `-Directory`,
`-App` and repeatable `-AllowOrigin` values. Supply the actual extracted bundle
folder and a new, separate state path. The wrapper copies files to a unique
temporary directory on core and invokes **only** `shadow`.

The cutover helper accepts both classic and containerd image stores. If the
daemon exposes the archive's OCI manifest ID rather than its config ID, it
verifies the manifest/config hash relationship and selects that immutable ID.
It never falls back to a mutable image tag. Both IDs are retained in the shadow
state; the application image and its contents remain the supplied candidate.

The equivalent command, run by the owner in the extracted bundle on core, is:

```sh
python3 scripts/live_cutover.py shadow --bundle . --directory /opt/stacks/mudhut --state /opt/stacks/mudhut-cutover-20261112 --app mudhut
```

Add one `--allow-origin` for each intentionally trusted LAN/HTTP service. The
script reports configured origins requiring review without printing webhook
paths or secrets. If entries are missing, start a new shadow with the correct
explicit list before cutover. The initial command with no entries does not
silently permit anything.

The shadow reads a consistent SQLite backup from the host bind mount; it does
**not** exec into live Mudhut or create scratch files in live `/data`. It copies
the private state and stacks, keeps the original DB/key together in private
backup, and gives the shadow a new session key. It clears outgoing mail/webhook
settings and device subscriptions. The shadow has no Docker socket, Docker
actions/scheduling disabled, networking disabled, and a host-side loopback relay
for ports 8198/8199 by default. The relay uses fixed Docker exec calls only into
the recorded shadow, and the script checks both HTTP listeners through it before
reporting success. It executes no command in live Mudhut. Worlds are not
mounted into the browser shadow.

Use an SSH tunnel from the PC, then visit localhost on the PC:

```sh
ssh -N -L 8198:127.0.0.1:8198 -L 8199:127.0.0.1:8199 root@<docker-host>
```

Review:

- Admin and player sign-in, account-only sheet and Manage server access link.
- Account notification/privacy/email controls and Manage alerts links.
- Graph ordering and paged Health/History/Lately lists.
- The explicit outbound-policy upgrade notice. Shadow integration delivery is
  intentionally unavailable; it has no external route.
- `game-comparison.json` in the selected state directory. It compares **each
  registered game server**, both last-applied and desired settings, against its
  inspected container: environment, image, memory, restart/grace policy, mounts,
  networks and ports, plus selected saved server.properties fields. The
  candidate's comparison uses the same `compose.plan` as Apply. Changed field
  names are reported, not secret values. Missing containers/images or incomplete
  previews are findings, not passes. Properties on disk do not prove all mods
  have reloaded them in memory.

**Any later Apply can recreate/restart a game server.** A pending difference is
not applied during the shadow or cutover. Review UID/GID/SKIP_CHOWN_DATA,
pack/loader versions, memory and port changes particularly carefully. Record
owner decisions before enabling game control. No game restart is needed merely
to read the comparison.

## 2. Cut over Mudhut only, initially frozen

Run from the same preserved bundle and use the exact directory/state paths from
the shadow. The command is deliberately gated on the owner's completed review:

```sh
python3 scripts/live_cutover.py cutover --directory /opt/stacks/mudhut --state /opt/stacks/mudhut-cutover-20261112 --shadow-reviewed
```

If the comparison contains differences, also pass
`--accept-pending-game-differences` **after reviewing them**. This acknowledges
the later Apply risk; it does not apply settings now.

The script rejects changed generation inputs, changed app/game/router identities
or start times, changed Compose/environment, missing allowlist origins, modified
proof, and an effective Compose port mapping different from the running app.
Before starting the candidate it stops **only Mudhut**, backs up the current DB,
session key, other private settings and stacks together, and seals checksums.
It uses an additional JSON Compose override with the immutable candidate image
ID and explicit `MUDHUT_OUTBOUND_ALLOWLIST`. It never rewrites the original
Compose file or its port mapping. The initial override sets
`MUDHUT_DOCKER=false` and `MUDHUT_SCHEDULER=false` so queued operations cannot
restart games during validation. Failure after the sealed backup triggers an
app-only rollback; success is reported only after readiness and identity/port
checks pass.

Do not use plain `docker compose up` afterwards: the original file deliberately
still names its original image. Retain and use the exact saved
`candidate-override.json` with the same project and original Compose file.

## 3. Rollback before activation if needed

```sh
python3 scripts/live_cutover.py rollback --directory /opt/stacks/mudhut --state /opt/stacks/mudhut-cutover-20261112
```

Rollback verifies all sealed recovery files and the retained old image **before
stopping Mudhut**. It restores the matching database and session key and stacks,
then starts only Mudhut with the old immutable image ID. Old sessions and the
old schema belong with that old key/database; do not restore just one file or
run the older app against a migrated DB. Game data is outside this snapshot and
is never restored by this script. No volume-removal command is used.

## 4. Owner activation and final acceptance

The initial cutover intentionally leaves game controls and automatic work off.
This is not a complete read-only mode: `MUDHUT_DOCKER=false` refuses Docker
SDK/Compose operations, but does not disable every file edit or direct RCON
route. Do not use Apply, the console or world-changing controls during review.
Mudhut's manual world backup also needs Docker status and is unavailable with
Docker disabled; use a server-consistent external backup procedure meanwhile.

There is no general startup Apply loop that compares generated settings with
running containers. However, `recover_world_builds()` runs once during app
construction even with scheduling off: each `world_build:<server>` marker can
write its recorded normal Compose, stop the game and Apply it. **Since 0.52.4 a
server that is running is left alone** while players are on it, Chunky is still
working, or its console does not answer (unknown never counts as empty); the
reason is kept in `world_build_hold:<server>`, shown on its Health tab, and the
check repeats every minute once scheduling is on. A stopped server is put back at once. Docker-enabled
startup also sweeps leftover `*_testboot.yml` and `*_findmod.yml` work. Scheduling
off alone does not hold those recovery paths. See `mudhut/main.py`, specifically
`recover_world_builds`, its call before `monitor_loop`, and `sweep_testboots`.

Use two activation stages; do not change stored `applied` JSON merely to conceal
the reported differences:

1. Choose a maintenance window and take a fresh app backup. Confirm no active
   jobs/backups, world-build or save-pause recovery markers, restore staging,
   renderer/test containers or orphan test stack files. Investigate any finding;
   do not delete a recovery marker to bypass a real interrupted operation.
2. Copy the saved candidate override to a **new** reviewed override, setting
   `MUDHUT_DOCKER=true` while retaining `MUDHUT_SCHEDULER=false`. Keep its immutable
   image and allowlist unchanged. Recreate **only Mudhut** with the same project
   and original Compose plus that override and `--no-deps --no-build --pull never`.
   This restarts Mudhut. Do not run game Apply. Recheck all game/router identities
   and start times, saved settings and stack files. With the recovery preflight
   clear, settings drift alone does not trigger startup Apply. Manual backups
   and intentional game controls become available; the scheduler remains held.
3. Review queued Apply, daily restarts, automatic updates, timed tasks, world
   schedules, due backups and map renders before enabling scheduling separately.
   Enabling it may start due work and recreate/restart games through those paths:
   **warn players and review the queue first**. Monitoring/metrics and automatic
   alerts/reports also resume with this flag. Retain both prior overrides.

A future explicit or queued Apply regenerates the game Compose. The game's
`up --pull missing` uses an already-present mutable tag even when its image has
changed since the existing container was created; it can pull if absent. It is
not an immutable game-image pin. Resolve image pinning or accept a reviewed
image change in a maintenance window before using Apply on affected servers.
Keep the original reviewed override and sealed recovery unchanged.

This activation is an owner step, separate from the frozen rehearsal. Check live
admin/player HTTPS, server status, privacy, identity proof, actual SMTP and push
delivery, real client join/wake, and unchanged game/router IDs. Do not describe
headless permission mocks as real push delivery. After game settings/worlds have
changed, the pre-cutover app-only rollback is no longer a complete recovery plan;
take a new consistent app backup and matching world backups before such changes.

Remove only the recorded shadow container and loopback relay with `remove-shadow` using the
same arguments. The command retains private evidence and backups; it does not
recursively delete a host path. Keep recovery files private because they contain
credentials, keys and user data.


## 5. After the cutover: moving to a new release, and the reversion trap

**What went wrong on 2026-11-13.** The rc cutover left core's `docker-compose.yml` as it was (`build: .`, old code in
`./mudhut`) and ran the app from an override file. A plain `docker compose up -d --build mudhut` (the old
`deploy.sh`) rebuilt the old code and silently replaced the rc.4 image. Nothing warned; the version just read 0.52.2.

**The fix (0.52.4).** `scripts/fold_override.py` rewrites that one service in the main Compose file: `build:` goes,
`image:` names the release image, and the override's environment entries become part of the file. It first proves with
`docker compose config` that the folded file gives the same service as original + override (apart from image and
build), keeps a dated backup, and never starts or stops anything. `scripts/deploy_image.sh` does the whole move in
order and, before it ends, compares every game container's ID and start time to what they were:

1. run from the release folder on core: `./deploy_image.sh mudhut-0.52.4.tar mudhut-local:0.52.4 0.52.4`
2. it lists what is running and who is on, and waits for you to type `yes`;
3. it backs up Compose, the database (consistent copy), the session key and `stacks/` to `releases/before-0.52.4-<stamp>/`;
4. it loads the image, folds the override in, retires the old `deploy.sh` (a stub that refuses and says why) and moves
   the old `./mudhut` source folder into the backup, so nothing is left to rebuild from;
5. it recreates **only the Mudhut app** (`up -d --no-deps --no-build --pull never mudhut`), waits for healthy and the
   right version, and prints how to go back.

Game servers and the router are not touched; players who are connected stay connected. The admin and player pages are
down for about 20 seconds. Later releases: `docker load` the new image, run the script again with the new tag.
