#!/usr/bin/env python3
"""Fold the cutover override into the main Compose file, so a plain `docker compose up` can no longer revert Mudhut.

Why: after the rc cutover the live Compose file still said `build: .` (the OLD code in ./mudhut), and the running image
only came from an override file. On 2026-11-13 11:21 a plain `docker compose up -d --build mudhut` rebuilt the old code
and silently replaced 0.52.3-rc.4. This script rewrites ONE service of that file so that
  * `build:` is gone (there is nothing left to rebuild from, `--build` does nothing for this service),
  * `image:` names the release image (a local tag you load with `docker load`), and
  * the override's environment entries are part of the file.

It only touches the Compose file (never starts or stops anything), keeps a dated backup, and refuses unless
`docker compose config` shows the same effective service before (original + override) and after (folded file),
apart from the image reference and the removed build section.

    python3 scripts/fold_override.py --directory /opt/stacks/mudhut --override /opt/stacks/mudhut-cutover-20261112/scheduler-enabled-override.json \\
        --image mudhut-local:0.52.4            # prints the plan and the proof, writes nothing
    ... --write                                # backs up the old file and installs the folded one

Standard library only (core's host Python has no PyYAML). The edit is line-based and only understands the simple layout
Mudhut's own Compose files use; anything else makes it stop with a message rather than guess.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

SERVICE = "mudhut"


class FoldError(Exception):
    pass


def fold_text(text: str, image: str, environment: dict, service: str = SERVICE) -> str:
    """The Compose text with `build:` replaced by `image:` and `environment` entries added/replaced in `service`."""
    lines = text.split("\n")
    top = next((i for i, l in enumerate(lines) if re.fullmatch(r"services:\s*", l)), None)
    if top is None:
        raise FoldError("No top-level 'services:' section")
    top_end = next((i for i in range(top + 1, len(lines)) if re.match(r"[A-Za-z]", lines[i])), len(lines))   # the next top-level key
    start = next((i for i in range(top + 1, top_end) if re.fullmatch(rf"  {re.escape(service)}:\s*", lines[i])), None)
    if start is None:
        raise FoldError(f"No '{service}:' service at two spaces of indentation")
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"  \S", lines[i]) or re.match(r"\S", lines[i])), len(lines))
    block = lines[start + 1:end]
    if any(re.match(r"    image:", l) for l in block):
        raise FoldError("The service already has an image: line; nothing to fold (restore the old file if you meant to redo it)")
    builds = [i for i, l in enumerate(block) if re.fullmatch(r"    build:.*", l)]
    if len(builds) != 1 or block[builds[0]].strip() != "build: .":
        raise FoldError("Expected exactly one line '    build: .' in the service; this file is not the layout the script understands")
    block[builds[0]] = f"    image: {image}"
    env_at = next((i for i, l in enumerate(block) if re.fullmatch(r"    environment:\s*", l)), None)
    if env_at is None:
        raise FoldError("The service has no 'environment:' block")
    env_end = next((i for i in range(env_at + 1, len(block)) if re.match(r"    \S", block[i])), len(block))
    keep = []
    for line in block[env_at + 1:env_end]:
        m = re.match(r"      ([A-Z0-9_]+):", line)
        if m and m.group(1) in environment:
            raise FoldError(f"{m.group(1)} is already set in the file; remove it there or from the override first")
        keep.append(line)
    # new entries go right after the existing ones, quoted so true/false and empty values stay strings
    add = [f"      {k}: {json.dumps(str(v))}" for k, v in environment.items()]
    comment = ["      # Folded in from the rc cutover override by scripts/fold_override.py (2026-11): same values, no override file."]
    # keep any trailing blank/comment-only lines at the end of the env block after our additions
    tail = 0
    while keep and not keep[-1].strip():
        keep.pop()
        tail += 1
    block[env_at + 1:env_end] = keep + comment + add + [""] * tail
    lines[start + 1:end] = block
    return "\n".join(lines)


def compose_json(directory: Path, files: list[Path]) -> dict:
    cmd = ["docker", "compose", "--project-directory", str(directory)]
    for f in files:
        cmd += ["-f", str(f)]
    cmd += ["config", "--format", "json"]
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=directory)
    if p.returncode != 0:
        raise FoldError("docker compose config failed: " + (p.stderr or p.stdout).strip()[:500])
    return json.loads(p.stdout)


def effective(doc: dict, service: str = SERVICE) -> dict:
    svc = dict(doc["services"][service])
    svc.pop("image", None)
    svc.pop("build", None)
    return svc


def prove(directory: Path, original: Path, override: Path, folded: Path) -> list[str]:
    """Differences between the effective service before and after, other than image and build. Empty = same."""
    before = effective(compose_json(directory, [original, override]))
    after = effective(compose_json(directory, [folded]))
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--directory", required=True, type=Path, help="the Mudhut folder holding docker-compose.yml, e.g. /opt/stacks/mudhut")
    ap.add_argument("--override", required=True, type=Path, help="the override JSON the app is running with")
    ap.add_argument("--image", required=True, help="the release image tag the file should name, e.g. mudhut-local:0.52.4")
    ap.add_argument("--write", action="store_true", help="install the folded file (a backup of the old one is kept)")
    a = ap.parse_args(argv)
    original = a.directory / "docker-compose.yml"
    try:
        ov = json.loads(a.override.read_text(encoding="utf-8"))
        env = (ov.get("services", {}).get(SERVICE, {}) or {}).get("environment", {})
        if not env or not isinstance(env, dict):
            raise FoldError("The override has no environment entries for the service")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", a.image) or a.image.startswith("sha256:"):
            raise FoldError("--image must be a tag like mudhut-local:0.52.4 (the image ID in the override is a local build detail)")
        text = original.read_text(encoding="utf-8")
        new = fold_text(text, a.image, env)
        folded = a.directory / "docker-compose.yml.folded"
        folded.write_text(new, encoding="utf-8")
        loaded = subprocess.run(["docker", "image", "inspect", a.image, "--format", "{{.Id}}"], capture_output=True, text=True)
        ov_image = (ov["services"][SERVICE] or {}).get("image", "")
        if loaded.returncode != 0:
            raise FoldError(f"The image {a.image} is not loaded on this Docker host; run `docker load` for the release first")
        if ov_image and loaded.stdout.strip() != ov_image and not loaded.stdout.strip().endswith(ov_image.removeprefix("sha256:")):
            print(f"note: {a.image} is image {loaded.stdout.strip()[:19]}, the override pins {ov_image[:19]}: the folded file will "
                  "run the tagged image (that is the point when you are moving to a new release)")
        different = prove(a.directory, original, a.override, folded)
        if different:
            raise FoldError("The folded file does not produce the same service as original + override. Differs in: " + ", ".join(different))
        print(f"OK: with {a.image}, the folded file gives the same service as docker-compose.yml + {a.override.name} (apart from image/build).")
        print(f"Folded file: {folded}")
        if not a.write:
            print("Nothing was installed. Re-run with --write to keep a backup and install it.")
            return 0
        backup = a.directory / f"docker-compose.yml.pre-fold-{time.strftime('%Y%m%d-%H%M%S')}"
        shutil.copy2(original, backup)
        shutil.move(str(folded), str(original))
        print(f"Installed. Old file kept as {backup}. Nothing was restarted; the running container is unchanged until you recreate it.")
        return 0
    except (FoldError, OSError, ValueError, KeyError) as e:
        print("Stopped: " + str(e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
