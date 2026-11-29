# Custom server type: research notes (GTNH and itzg/minecraft-server)

Researched 2026-10-25 from the pages listed at the bottom. Nothing here was run against a real container
unless the "Verified" section says so. Treat every row marked **(unverified)** as a claim to test on first use.

## What GregTech: New Horizons (GTNH) is

- Minecraft **1.7.10** on Forge, shipped as a ready-made **server pack zip** (not a modpack you install with a
  launcher). Current packs are named like `GT_New_Horizons_2.8.0_Server_Java_17-25.zip`
  (older ones: `..._Server_Java_17-21`, and a separate Java 8 pack). The pack's Java build must match the Java
  the server runs on.
- The pack contains its own start scripts. On Java 17+ they run
  `java -Dfml.readTimeout=180 @java9args.txt -jar lwjgl3ify-forgePatches.jar` (`startserver-java9.sh` /
  `.bat`). `java9args.txt` is a JVM **argument file** (`--add-opens ...`, `-Dfile.encoding=UTF-8` and similar)
  that ships in the pack. `lwjgl3ify-forgePatches.jar` is the launcher: it patches 1.7.10 Forge so it runs on
  modern Java. It is **not** a vanilla `server.jar`.
- The script (not the pack) adds the heap and GC flags (`-Xms/-Xmx`, and on Java 25 `-XX:+UseZGC`).
- Sizing from the GTNH/itzg docs: **at least 6 GB** heap, +0.5 GB per extra player early game, +1 GB per
  extra player around UV tier and up. 2-4 CPU cores, 20 GB+ disk, SSD preferred.
- First start is slow (the Forge/mod load alone takes several minutes). GTNH's own flag
  `-Dfml.readTimeout=180` exists because the FML handshake is slow on big packs.
- Default `server.properties` for a fresh GTNH world: `level-type=rwg`, `difficulty=hard`,
  `allow-flight=true`, `enable-command-block=true`, `spawn-protection=1`, `view-distance=8`, `gamemode=0`.
- Changing the mod list removes blocks/items from the world: FML asks "confirm" at start
  (`-Dfml.queryResult=confirm` answers yes, **and permanently deletes** the missing things). Never default it on.

## What itzg/minecraft-server offers for this

| Need | itzg setting | Note |
|---|---|---|
| Run a jar the image doesn't know | `TYPE=CUSTOM`, `CUSTOM_SERVER=<url or container path>` | "It can either be a URL or a container path to an existing JAR file." A URL is downloaded into /data once and then reused. |
| The launcher jar in the unzipped pack | `CUSTOM_SERVER=/data/lwjgl3ify-forgePatches.jar` | Same folder the user unzipped the pack into. |
| Pack arguments file | `JVM_OPTS="-Dfml.readTimeout=180 @java9args.txt"` | The java launcher expands `@file` itself; the image only passes the string through. Path is relative to the working dir, which is `/data`. |
| Unzip a pack for us | `GENERIC_PACK=<zip>` / `GENERIC_PACKS`, `SKIP_GENERIC_PACK_UPDATE_CHECK=true` | **Not used in this step** (see the follow-up in DESIGN.md). Without the skip flag the image re-downloads every start. |
| Heap | `MEMORY` (or `INIT_MEMORY`/`MAX_MEMORY`) | Heap only. Reserve ~25% of container memory for non-heap. Mudhut already sets a container cap of heap + max(1 GB, 25%). |
| `-XX` flags | `JVM_XX_OPTS` | The docs say `-XX` options go here instead of `JVM_OPTS`; `-D` and `@argfile` go in `JVM_OPTS`. |
| Aikar's GC flags | `USE_AIKAR_FLAGS` | Off by default in the image. Mudhut turns them on for everything else; for CUSTOM they must be off (pack/GTNH choose their own GC, ZGC on Java 25). |
| Java version | image tag `java8`, `java11`, `java17`, `java21`, `java25` (+ `-jdk`, `-alpine`, `-graalvm` variants) | "Make sure the image's Java version matches the pack's Java version." The itzg example uses `java25`; the GTNH wiki's manual example uses `java21`. |
| Dedicated GTNH installer | `TYPE=GTNH`, `GTNH_PACK_VERSION` (image 2025.12.0+) | Exists, but this task is the generic CUSTOM route (other packs need it too). Worth a look as a later "GTNH" convenience type. |
| Console | `mc-send-to-console` / attach | The GTNH wiki advises against RCON "for security reasons". Mudhut keeps RCON on the private Docker network only; nothing is published. |

Reference compose (itzg `examples/gtnh`, paraphrased): image `itzg/minecraft-server:java25`, `TYPE: CUSTOM`,
`GENERIC_PACKS` + prefix/suffix pointing at the zip, `SKIP_GENERIC_PACK_UPDATE_CHECK: "true"`, `MEMORY: 6G`,
`JVM_OPTS: "-Dfml.readTimeout=180 @java9args.txt"`, `CUSTOM_SERVER` = the lwjgl3ify forgePatches jar,
`MODE: 0`, `DIFFICULTY: hard`, `LEVEL_TYPE: rwg`, `ALLOW_FLIGHT: TRUE`.

## Consequences for Mudhut

1. The Java version can't be derived from the Minecraft version. `compose.java_tag` maps 1.7.10 to `java8`,
   which is wrong for the Java 17-25 packs. For CUSTOM the admin must choose 8/11/17/21/25. Java 25 is a new
   choice for every type (the image has `java25`).
2. `JVM_OPTS` carries `@java9args.txt`; `-XX` tokens must be split into `JVM_XX_OPTS`.
3. Heap flags must not be in the arguments (Mudhut owns the Memory setting) and `-jar` must not be either.
4. Old Minecraft prints different console text, which Mudhut parsed assuming modern wording:

   | Thing | 1.13+ | 1.7.10 |
   |---|---|---|
   | `list` | `There are 1 of a max of 20 players online: Bob` | `There are 1/20 players online:` + newline + `Bob` |
   | `save-off` | `Automatic saving is now disabled` | `Turned off world auto-saving` |
   | `save-on` | `Automatic saving is now enabled` | `Turned on world auto-saving` |
   | `save-all` | `Saved the game` | `Saved the world` (up to 1.12) |
   | tick lag | `Can't keep up! ... Running 2000ms or 40 ticks behind` | `Can't keep up! ... Running 2000ms behind, skipping 40 tick(s)` |

   (1.14-1.16 print `of a max 20`, already handled.) Backups refuse to run if the save replies aren't
   recognised, so without a fix **no backup of a GTNH server would ever succeed**.
5. Backups skip top-level `*.jar` and `libraries/`/`versions/` because the image re-downloads them. For
   CUSTOM nothing re-downloads them: the user supplied them. A restore swaps the whole folder, so those
   files must be inside the archive for CUSTOM servers.
6. Features that cannot work: Chunky (needs a 1.8+ mod in a supported loader, and Mudhut's installer only
   knows Fabric/Quilt/NeoForge/Forge/Paper by version), BlueMap live maps (modern chunk format), the
   per-player position/dimension sampling (`data get entity` is 1.13+; already gated by
   `worlds.tracking_supported`), loader/mod updates (no loader to update), and the modern stats file format.
7. Start-up: Mudhut waits for the log line `Done (N.NNNs)!`. 1.7.10 prints the same line
   (`Done (45.2s)! For help, type "help" or "?"`), so the existing regex works. The wait is 10 minutes
   hard-coded; GTNH needs longer on slow disks.

## Verified on the workstation (2026-10-25, throwaway container, not production)

Mudhut's own `compose.render` output for a CUSTOM server (image `itzg/minecraft-server:java17`, `TYPE=CUSTOM`,
`VERSION=1.7.10`, `CUSTOM_SERVER=/data/server-1.7.10.jar`, `JVM_OPTS=-Dfml.readTimeout=180 @args.txt`, `MODE=0`,
`USE_AIKAR_FLAGS=false`, 1 GB heap) was run with `docker-compose` on a spare port, using the **stock vanilla 1.7.10
server.jar as the stand-in launcher** (not GTNH, not Forge). Observed:

- The image ran the jar from the `/data` path; the java command line was
  `java -Xmx1G -Xms1G ... -Dfml.readTimeout=180 @args.txt -jar /data/server-1.7.10.jar` (so `@argfile` works on Java 17 and the
  `-D` option reached the JVM).
- `server.properties` got `gamemode=0`, `difficulty=2` (the image turns `normal` into 2), `white-list=true`, `enable-rcon=true`.
- Start-up ended with `Done (16.452s)! For help, type "help" or "?"`, which Mudhut's `startup.DONE` matches.
- A second run with `-XX:+UseG1GC -XX:MaxGCPauseMillis=100` in the arguments: Mudhut sent them as `JVM_XX_OPTS`, and they appeared on the
  java command line unchanged, before `-Xmx`; the server again reached `Done`.
- Real RCON replies (via `rcon-cli`): `list` -> `There are 0/10 players online:`; `save-off` -> `Turned off world auto-saving`;
  `save-all flush` -> `Saving...commands.save.flushStartcommands.save.flushEndSaved the world`; `save-on` -> `Turned on world auto-saving`.
  All are now recognised (they are fixtures in `tests/test_custom_server.py`).

## Not verified (needs a real container)

- That a **real GTNH pack** starts (Forge 1.7.10, lwjgl3ify patches jar, `java9args.txt`, Java 21/25). Only the generic mechanism above was exercised, with the vanilla jar.
- (Checked above for vanilla 1.7.10: numeric `MODE` and `DIFFICULTY` names are both accepted.)
- That RCON works in a *Forge* GTNH container (vanilla 1.7.10 RCON was verified above).
- The `save-all flush` reply on *Forge* 1.7.10 (vanilla's is above; Mudhut accepts both known wordings).
- Whether `java25` really is the best default; the GTNH wiki itself uses `java21` in one place and `java25` in another.

## Sources

- https://docker-minecraft-server.readthedocs.io/en/latest/types-and-platforms/mod-platforms/gtnh/
- https://wiki.gtnewhorizons.com/wiki/Server_Setup_(Container)
- https://github.com/itzg/docker-minecraft-server/tree/master/examples/gtnh (docker-compose.yaml)
- https://docker-minecraft-server.readthedocs.io/en/latest/configuration/misc-options/ ("Running with a custom server jar")
- https://docker-minecraft-server.readthedocs.io/en/latest/configuration/jvm-options/
- https://github.com/GTNewHorizons/lwjgl3ify (README: forgePatches jar, java9args.txt)
- https://docs.bloom.host/gtnh (Java 17-21 pack, `startserver-java9.sh`)

The itzg docs site itself (docs.itzg.me) was unreachable from the workstation; the readthedocs mirror was used.
Java image tag list: the readthedocs snapshot predates `java25`; the newer mirror and Docker Hub list it.
