# Candidate image security assessment

The build uses digest-pinned Docker CLI 29.9.3 and Python 3.12.16 bases, a separately
checksum-pinned official Compose 5.7.1 binary, and complete hash-locked Python
dependencies. Builder-only setuptools/wheel are not copied to runtime. Runtime
pip and ensurepip are removed. zlib1g is upgraded from Debian's security repository;
the tested package is `1:1.3.dfsg+really1.3.1-1+deb13u1`, a backport whose upstream
runtime version still reports 1.3.1. Licence/notice files are copied into the image.
The current Python lock and Compose binary are for Linux/amd64 only.

The rc.2 runtime removes unused util-linux executables/libraries, Perl and infocmp,
then copies the reduced filesystem into a scratch stage. The retained dpkg package
inventory and licences are copied too; this does not hide installed dependencies
from the scanner. Python's runtime libraries, apt/coreutils and their required
systemd/udev libraries remain. Removed tools are checked absent at runtime.

The current Python 3.12-slim-trixie registry digest is unchanged from rc.1. An
actual Debian upgrade rehearsal remained on 13.7 with zero available package
upgrades and the same 48 High matches. The reduced runtime measured 14 instead;
the working image filesystem size fell from 101,796,263 to 92,957,000 bytes. Final
release evidence records the final size and scan, rather than extrapolating from
these evaluation builds. No newer base or Debian point release is claimed.

The 11 November 2026 rc.2 scan found **0 Critical, 14 High** package/advisory
matches in Mudhut, with **0 Python dependency findings**. The pinned mc-router
1.56.1 companion also found **0 Critical, 3 High**. Its new manifest is digest-pinned;
the upgrade updates dependencies but does not eliminate those findings. Counts
include the same advisory repeated across multiple OS binary packages. Consult
the final release evidence for exact image IDs, archive hashes, scanner/database
versions and refreshed counts. No advisory is suppressed from the scan output.

The notes below are source/configuration-based applicability assessments, not
exploit tests or assertions that the installed packages are fixed. Retain the
findings until a patched package/binary is incorporated and rescanned. These
notes do not remove the Docker-host authority inherent in this deployment.

| Advisory | Affected component(s) | Applicability and remaining risk |
|---|---|---|
| CVE-2026-76642 | retained libuuid1 from the util-linux source package | Advisory concerns privileged external mount-helper post-hooks. mount/util-linux executables are removed; libuuid remains for Python's UUID extension. No affected mount workflow is exposed by Mudhut. Retain this source-package inventory match pending a vendor fix; it is not an exploit proof against libuuid. |
| CVE-2026-78408 | libuuid1 source-package match | Advisory requires nsenter --join-cgroup. nsenter is removed and Mudhut does not call it. libuuid remains; no complete call-graph/exploit proof was performed. |
| CVE-2026-78409 | libuuid1 source-package match | Advisory concerns fstab-authorized mount subdirectories and intermediate symlinks. The image's mount executable is removed, and Mudhut sets no fstab/X-mount workflow. Keep the inventory match until the vendor package is fixed. |
| CVE-2026-78410 | libuuid1 source-package match | Advisory concerns restricted bind-mount source races in mount(8). That executable is removed. Mudhut delegates game mounts to the separate host daemon; host patching remains independent. |
| CVE-2026-54369 | libacl1 | Path-based ACL functions can follow replaced intermediate symlinks. App code uses ordinary ownership/mode operations, not libacl ACL calls. No privileged ACL workflow is exposed by Mudhut; use by added tooling would require reassessment. |
| CVE-2025-69720 | ncurses-base, libncursesw6, libtinfo6 | The reported overflow is in infocmp's analyze_string. ncurses-bin/infocmp are removed; Python's retained terminal/readline libraries still match the source-package advisory. This is not evidence each library exports that tool routine. Retain the inventory finding. |
| CVE-2026-119373 | libsqlite3-0 | FTS5 detail=none prefix MATCH with attacker-populated negative rowids. Mudhut's fixed schema has no FTS5 tables or MATCH queries; web inputs are bound parameters, not arbitrary SQL. A changed schema or attacker-supplied app database would change applicability. |
| CVE-2026-119374 | libsqlite3-0 | Corrupted FTS5 index combined with secure-delete. Mudhut does not import external app databases through its web API or create FTS5 tables. App-state recovery is an operator operation using trusted, checksummed snapshots; an attacker-controlled snapshot is not safe. |
| CVE-2026-119379 | libsqlite3-0 | Crafted session-extension changesets passed to sqlite3changeset_apply. Mudhut uses Python sqlite3 and does not expose or call that extension/API. Ordinary session cookies are unrelated to SQLite changesets. The library remains affected in inventory. |
| CVE-2026-16742 | libsystemd0, libudev1 | Advisory concerns systemd-homed signature verification and group addition. The image does not run a systemd/homed daemon or manage homed users. The scanner matches shared source-package libraries; this is not a demonstrated app entry point. |
| CVE-2026-78661 | Compose 5.7.1 x/net v0.60.0; mc-router 1.56.1 x/net v0.61.0 | Quadratic HTML text-node coalescing; scanner lists v0.62.0 as fixed. Official release APIs were rechecked: Compose 5.7.1 and router 1.56.1 are the current reviewed releases and do not include that fix. Mudhut uses generated local YAML/controlled Compose commands, and the router serves Minecraft protocol traffic. No complete call-graph/exploit proof of parser unreachability was performed. Retain the High finding and replace the official binaries when patched releases are available. Docker CLI 29.9.3 has no matching High/Critical in this scan. |
| CVE-2026-97045 (Medium) | Compose's golang.org/x/net/html | Incorrect namespace handling when rendering HTML can enable XSS. The embedded Compose binary is used for generated YAML/project operations and does not serve rendered HTML into Mudhut's browser origin. This is a source/use assessment, not call-graph proof; retain the finding until upstream x/net is updated. |
| CVE-2026-41567 | mc-router's Moby/Docker client dependency inventory | Vulnerable operation is the Docker **daemon** decompressing an archive uploaded into an attacker-controlled container. mc-router is a Docker API client, not dockerd, and does not implement that daemon endpoint. This dependency match does not establish that the host daemon is patched: require a patched host separately. The lab uses Engine 29.9.3. |
| CVE-2026-42306 | mc-router's Moby/Docker client dependency inventory | Vulnerable docker-cp mount setup is daemon-side. The router is not the daemon and does not provide a docker-cp endpoint. Host Engine patching is separate from the router image; the client dependency remains in the scan. |

Upstream references: [Compose 5.7.1 release](https://github.com/docker/compose/releases/tag/v5.7.1),
[mc-router 1.56.1 release](https://github.com/itzg/mc-router/releases/tag/v1.56.1),
[Go HTML parser advisory issue](https://github.com/golang/go/issues/82224),
[Docker Engine release/security notes](https://docs.docker.com/engine/release-notes/29/).
Each scan record also retains its advisory description, vendor status and source links.

Rebuild/rescan on upstream security updates; digest pinning does not replace that
maintenance. This candidate has remaining High findings with the assessments
above, rather than a claim of a clean vulnerability scan.
