# Local release-candidate installation and recovery

This bundle is for **Linux/amd64** with Docker Engine, the Docker Compose plugin
and Python 3.12 or newer already installed. It contains a versioned image archive, the installer,
Compose and a SHA-256 manifest. It does not download scripts or install Docker.
The complete candidate bundle also contains the pinned amd64 router archive.
Fresh installation loads both supplied images and forbids registry pulls. Its
manifest records the reviewed router registry digest and the immutable local
config ID used by classic Docker; the installer accepts only an already-loaded
identity. Updates still preserve the existing Compose and router.
Use the bundle from a trusted local source; checksums detect changes, but an
unsigned manifest is not independent proof of publisher identity.

**Alpha support status:** CurseForge pack installation is untested in this alpha
without a supplied test API key. Missing-key handling is tested and returns a
clear configuration message; that does not prove a pack can be installed. No
CurseForge account or API key is created by this installer. Real Minecraft client
join/identity and login auto-wake, an independent VM installation, production
TLS/DNS, SMTP delivery and real browser push delivery remain owner verification.

**Docker socket access gives Mudhut and mc-router host-level authority. A
compromised app, router or trusted administrator can compromise the Docker host.
Use a dedicated host or VM, with no unrelated workloads or sensitive mounts. A
read-only socket mount does not restrict Docker API operations.**

## Install

Copy the entire bundle onto the dedicated host. The default `/opt` and `/srv`
paths require root: run the following from a root shell in the bundle directory.
An operator using other paths needs permission to create those paths and access Docker.

```sh
SERVERS_ROOT=/srv/minecraft/servers BACKUPS_ROOT=/srv/minecraft/backups \
  sh install.sh install --directory /opt/mudhut
```

The installer verifies all manifest checksums, loads the exact local image ID,
validates paths/ports, creates separate private state and stacks, renders Compose,
and waits for Mudhut's health check. Both enabled web listeners must answer.
The router must be running too. A failure exits nonzero without a success message.
Read the setup code on the host in `/opt/mudhut/data/setup-code`; do not publish it.

Defaults: admin `127.0.0.1:8080`, player `127.0.0.1:8081`, game TCP `25565`, project
`mudhut`. To use a distinct instance set `MUDHUT_PROJECT`, `MUDHUT_PORT`, `PLAYER_PORT`,
`GAME_PORT`, separate app/world/backup paths, and any needed bind addresses before
installation. Do not run a second router on a shared production Docker daemon;
its Docker discovery can see other Minecraft containers. Use a separate daemon.

Paths are absolute, non-overlapping and never filesystem roots. Existing world
and backup permissions/owners are left unchanged. The generated `.env` uses
literal single-quoted values; newlines, control characters and backslashes are
refused. It is never sourced as shell code. The release image is pinned by ID;
the companion router is pinned by digest in Compose.

## Private admin and player HTTPS

For a remote host, open an SSH tunnel from your workstation:

```sh
ssh -N -L 18080:127.0.0.1:8080 minecraft-host
```

Here `minecraft-host` is an SSH host alias you configure for your own server.
Open `http://127.0.0.1:18080` locally. A private VPN address is another option:
bind admin specifically to that interface and restrict the firewall to the VPN.
Never forward the admin port from the internet.

Terminate public player HTTPS at a reverse proxy, forwarding to the player
listener only. Configure the actual player URL in Mudhut and verify certificates,
firewall rules and IPv4/IPv6 exposure. A host-based proxy can reach the default
loopback bind. A proxy container needs an explicit shared-network route or a
private host bind/firewall arrangement; its own localhost is not the Docker host.

`SECURE_COOKIES=true` sets `MUDHUT_SECURE_COOKIES` for **both** interfaces. Once
enabled, use HTTPS for admin as well: ordinary HTTP access through a LAN/VPN/SSH
tunnel can fail to retain the session because browsers restrict Secure cookies.
Keep it false only during isolated HTTP setup/private testing. For production,
provide private admin HTTPS and public player HTTPS, enable it, and test sign-in
on both addresses. Browser localhost exceptions are not a deployment guarantee.

For an internal Ollama, ntfy or pack service, explicitly configure the exact
origin allowlist described in [outbound-policy.md](outbound-policy.md).

## State backup

```sh
sh install.sh backup --directory /opt/mudhut
```

This briefly stops **Mudhut only** to capture a consistent app-state archive,
then starts it and verifies health. It includes the database and any SQLite
sidecars, session key, other keys/settings in `data`, generated `stacks`, `.env`,
Compose and release manifest. Archives and recovery metadata are private and
checksummed under the installation's `recovery` directory. Copy them to protected
storage away from the host. Retain the prior release image archive as well.

These state archives do not include Minecraft world directories or world-backup
archives. Create and verify those separately in Mudhut, and keep off-host copies.
The installer never stops or recreates generated game-server projects. Router
idle behavior continues independently, so schedule maintenance deliberately.

## Upgrade and rollback

Copy the next verified bundle to a separate directory, then run its installer:

```sh
sh install.sh update --directory /opt/mudhut
```

It loads/verifies the candidate, makes a state snapshot before upgrading, changes
only `MUDHUT_IMAGE` in the existing `.env`, and recreates only the Mudhut service.
Your existing Compose file is preserved byte-for-byte; it does not automatically
adopt new router or Compose configuration. Review such changes separately. The
installer reports the exact recovery snapshot path after health passes.

**Review LAN integrations before upgrading.** Public HTTPS is now the default.
An existing HTTP/LAN Ollama, ntfy or activity webhook can be blocked until an
administrator explicitly sets `MUDHUT_OUTBOUND_ALLOWLIST`. The admin upgrade notice
lists affected origins, with webhook paths/tokens omitted. Errors also name the
blocked origin and setting. Nothing is automatically allowed.

Set the value to the comma-separated exact origins you have reviewed, such as
`http://192.168.1.50:11434,http://10.0.0.50:8080`. In an older installation,
adding it to `.env` alone is insufficient: existing Compose must explicitly map
`MUDHUT_OUTBOUND_ALLOWLIST` into the Mudhut service environment. Add that mapping
without replacing the file or changing its existing ports. Recreate only Mudhut
with `docker compose up -d --no-deps mudhut` after reviewing the setting. The
router and game projects do not need to be recreated for this policy setting.
Metadata/link-local destinations remain forbidden even when allowlisted. See
[outbound-policy.md](outbound-policy.md) for the full policy.

Server-list pings do not wake sleeping games. The router returns the sleeping
MOTD for status requests; a Minecraft login attempt includes Login Start before
the wake path runs. See [router-wake.md](router-wake.md) for the versioned source
review and the distinction between a scripted probe and owner client testing.

To roll back, use `rollback --directory /opt/mudhut --snapshot` followed by that
reported directory. The old image must still exist locally; reload its retained
archive first if necessary. The installer verifies the snapshot checksum and
project, stages safe regular files, retains current state under recovery,
restores the matching DB/key/settings/stacks/configuration, and checks health.
State after the snapshot will be replaced by the restored state. World data is
not rolled back by this command. The router is not recreated.

Do not remove volumes as part of update or recovery. If health fails, retain the
logs and recovery directory and use the recorded old image and matching state.
An app restart is not evidence that a cross-version upgrade or rollback passed;
consult the candidate's verification report for the exact rehearsals performed.

Interrupted rc.2 restores record their scratch-directory identity in the private
database before extraction. Startup removes only a recorded directory whose owner
process has ended and whose filesystem identity still matches, then records its
path in the activity history. Configured worlds/adoption paths and replacement or
symlink paths are protected. Unrecorded legacy rc.1 folders are left for operator
review; a `.mudhut-restore-` name alone is not permission to delete a directory.
