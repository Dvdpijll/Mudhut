# Personal client extras across server types (0.54.0)

Approved scope, 20 November 2026: the owner wants personal extras on every server
where possible, especially client-side mods and shaders. The switch is already
enabled on all 21 live records. Existing per-world limits remain 20 / 250 MB.

Implementation approach:

- Preserve custom-pack combined MRPACK downloads and private Prism links.
- Offer account-saved extras on vanilla, Paper, loader-only and imported packs.
  Keep the original pack installation instructions and required files intact.
- Non-custom worlds deliver an extras-only ZIP of verified Modrinth files for
  the player to merge into their existing Minecraft instance. Never label that
  ZIP a complete server pack or a Prism-importable instance. It must not contain
  world data, account details or server configuration. Explain that existing
  files should be kept when a filename conflicts.
- Known modded worlds use their applied client loader. Vanilla/Paper players
  choose a client loader (Fabric initially); unknown custom jars initially offer
  resource/shader packs and require a client-loader choice before adding mods.
  These choices belong to the player, not server settings. Changing one makes
  old incompatible selections wait for revalidation.
- Resolve floating Minecraft versions from the world's saved version or its
  own last Minecraft startup-version marker, never
  today's latest upstream version. If unknown, explain why search is unavailable.
- Shader packs need a compatible shader renderer in the client's instance; say
  this plainly. A shader ZIP alone does not install Iris/Oculus/OptiFine.
- Non-custom worlds do not get an incomplete private auto-update pack. Retain
  the custom-pack-only private-link guard and existing revocation/security rules.
- Verify file lengths, SHA-1/SHA-512 and exact trusted HTTPS CDN addresses while
  building ZIPs. Bound request concurrency, size and time; clean up temp files.
- Keep switch/limits/staff management available for every world. No game Apply,
  restart, settings migration, new dependency or upstream push is required.

Tests first: pack types, actual loader/version, per-player isolation, ZIP contents
and checksums, malicious URLs/redirects, permission/switch limits, retained private
link guards, UI instructions and original pack links. Build and deploy a tagged
image only after tests and isolated live-copy smoke checks pass. Back up first;
recreate only Mudhut and compare all game/router identities before/after.
