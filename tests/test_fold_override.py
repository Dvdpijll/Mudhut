"""The reversion trap (2026-11-13): a plain `docker compose up --build` rebuilt the OLD code over the rc image.
scripts/fold_override.py folds the override into the main Compose file so that can no longer happen."""
import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fold_override", ROOT.parent / "scripts" / "fold_override.py")
fold = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fold)

CORE = (ROOT / "fixtures" / "core-docker-compose-20261118.yml").read_text(encoding="utf-8")
ENV = {"MUDHUT_OUTBOUND_ALLOWLIST": "", "MUDHUT_DOCKER": "true", "MUDHUT_SCHEDULER": "true"}


def test_the_real_core_file_loses_build_and_gains_image_and_the_override_environment():
    out = fold.fold_text(CORE, "mudhut-local:0.52.4", ENV)
    assert "build:" not in out
    assert "    image: mudhut-local:0.52.4\n" in out
    for k, v in ENV.items():
        assert f'      {k}: "{v}"\n' in out
    assert 'MUDHUT_DOCKER: "true"' in out and "MUDHUT_SCHEDULER: \"true\"" in out
    # the router, ports, volumes and the other environment lines are untouched
    for needle in ("image: itzg/mc-router:${MC_ROUTER_TAG:-latest}", '- "25565:25565"', "MUDHUT_SERVERS_ROOT: ${SERVERS_ROOT:?set SERVERS_ROOT in .env}",
                   "      - ./data:/data", "  router:", "networks:\n  mudhut:\n    name: mudhut"):
        assert needle in out
    assert out.count(chr(10)) == CORE.count(chr(10)) + 4      # image replaces build; +1 comment, +3 env lines


def test_folding_twice_or_a_file_it_does_not_understand_stops_instead_of_guessing():
    once = fold.fold_text(CORE, "mudhut-local:0.52.4", ENV)
    with pytest.raises(fold.FoldError, match="already has an image"):
        fold.fold_text(once, "mudhut-local:0.52.4", ENV)
    with pytest.raises(fold.FoldError, match="build: ."):
        fold.fold_text(CORE.replace("    build: .", "    build:\n      context: ."), "mudhut-local:0.52.4", ENV)
    with pytest.raises(fold.FoldError, match="No 'mudhut:' service"):
        fold.fold_text(CORE.replace("  mudhut:\n", "  other:\n", 1), "mudhut-local:0.52.4", ENV)
    with pytest.raises(fold.FoldError, match="already set"):
        fold.fold_text(CORE.replace("      TZ: ${TZ:-UTC}", "      TZ: ${TZ:-UTC}\n      MUDHUT_DOCKER: \"false\""), "mudhut-local:0.52.4", ENV)


def test_the_folded_file_cannot_rebuild_old_code():
    out = fold.fold_text(CORE, "mudhut-local:0.52.4", ENV)
    mudhut_block = out.split("  router:")[0]
    assert not re.search(r"(?m)^\s+(build|context):", mudhut_block)


def have_docker():
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "compose", "version"], capture_output=True).returncode == 0 \
        and subprocess.run(["docker", "info"], capture_output=True).returncode == 0


@pytest.mark.skipif(not have_docker(), reason="needs the docker CLI, the compose plugin and a daemon")
def test_docker_compose_says_the_folded_file_is_the_same_service_as_original_plus_override(tmp_path):
    local = subprocess.run(["docker", "image", "ls", "-q"], capture_output=True, text=True).stdout.split()
    if not local:
        pytest.skip("no local image to tag for the proof")
    tag = "mudhut-local:fold-test"
    subprocess.run(["docker", "tag", local[0], tag], check=True, capture_output=True)
    try:
        (tmp_path / "docker-compose.yml").write_text(CORE, encoding="utf-8")
        (tmp_path / ".env").write_text("SERVERS_ROOT=/srv/servers\nBACKUPS_ROOT=/srv/backups\n", encoding="utf-8")
        override = tmp_path / "override.json"
        override.write_text(json.dumps({"services": {"mudhut": {"image": "sha256:" + "0" * 64, "environment": ENV}}}), encoding="utf-8")
        rc = fold.main(["--directory", str(tmp_path), "--override", str(override), "--image", tag])
        assert rc == 0 and (tmp_path / "docker-compose.yml.folded").is_file()
        assert (tmp_path / "docker-compose.yml").read_text(encoding="utf-8") == CORE        # no --write: nothing installed
        assert fold.prove(tmp_path, tmp_path / "docker-compose.yml", override, tmp_path / "docker-compose.yml.folded") == []
        rc = fold.main(["--directory", str(tmp_path), "--override", str(override), "--image", tag, "--write"])
        assert rc == 0
        installed = (tmp_path / "docker-compose.yml").read_text(encoding="utf-8")
        assert not re.search(r"(?m)^    build:", installed) and f"image: {tag}" in installed
        assert len(list(tmp_path.glob("docker-compose.yml.pre-fold-*"))) == 1 and not (tmp_path / "docker-compose.yml.folded").exists()
        eff = fold.compose_json(tmp_path, [tmp_path / "docker-compose.yml"])["services"]["mudhut"]
        assert eff["image"] == tag and "build" not in eff and eff["environment"]["MUDHUT_SCHEDULER"] == "true"
    finally:
        subprocess.run(["docker", "rmi", tag], capture_output=True)


def test_the_script_refuses_an_unloaded_image_and_an_image_id(tmp_path, capsys):
    (tmp_path / "docker-compose.yml").write_text(CORE, encoding="utf-8")
    override = tmp_path / "o.json"
    override.write_text(json.dumps({"services": {"mudhut": {"environment": ENV}}}), encoding="utf-8")
    assert fold.main(["--directory", str(tmp_path), "--override", str(override), "--image", "sha256:" + "a" * 64]) == 1
    assert "must be a tag" in capsys.readouterr().err
