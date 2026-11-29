# Security

**Mudhut and mc-router have host-level authority through the Docker socket. Use a
dedicated host or VM. A compromised app/router or trusted administrator can
compromise that host; a read-only socket mount is not an API permission boundary.**

## Running it safely

- Keep admin bound to **localhost** by default. Use an SSH tunnel, private VPN or private HTTPS proxy.
  Put the separate player listener behind public HTTPS; do not forward raw admin HTTP.
- `MUDHUT_SECURE_COOKIES=true` affects **both** listeners. Admin must also use HTTPS
  once enabled; ordinary HTTP admin sessions can stop working. See [installation](docs/install-release.md).
- Turn on **two-factor sign-in** (Settings), or put the admin page behind a proxy that already does it
  (Authelia, Authentik...) and use **Sign in through a proxy**.
- Give other people the **Moderator** role with only the permissions they need. Host-level settings,
  file editing and "players" permissions are the powerful ones.
- Mudhut asks GitHub's public releases page for new versions. Nothing about your install is sent, and it can be
  switched off in Settings > Updates.
- App-managed HTTP requests use the [outbound policy](docs/outbound-policy.md).
  Install only trusted game packs/mods; their containers have separate network clients.
- The image has remaining High advisory matches with written [applicability notes](docs/image-security.md).
  Update the host Engine independently and retain private, off-host app-state and world backups.

## Reporting a vulnerability

This local candidate has no chosen public repository or reporting endpoint. Report
findings privately to the project owner through the channel used to obtain the
candidate, including the exact build and reproduction steps. Before public release,
the owner must configure and verify a private reporting channel and update this policy.
