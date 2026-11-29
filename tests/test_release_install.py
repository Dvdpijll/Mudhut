import importlib.util
import json
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[1]


def installer():
    spec = importlib.util.spec_from_file_location("release_installer", ROOT / "scripts" / "install.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_new_compose_defaults_are_private_and_pinned():
    for filename in ("docker-compose.yml", "docker-compose.hub.yml"):
        text = (ROOT / filename).read_text()
        doc = yaml.safe_load(text)
        assert "${ADMIN_BIND:-127.0.0.1}" in doc["services"]["mudhut"]["ports"][0]
        assert "@sha256:" in doc["services"]["router"]["image"]
        assert all("container_name" not in value for value in doc["services"].values())
        assert "Docker socket" in text and "host" in text


def test_installer_has_no_mutable_remote_script_or_fixed_temp_path():
    text = (ROOT / "install.sh").read_text()
    assert "raw.githubusercontent.com" not in text and "get.docker.com" not in text
    assert "/tmp/get-docker.sh" not in text
    assert "scripts/install.py" in text


def test_update_screen_points_to_the_supported_local_bundle_path():
    source = (ROOT / "mudhut" / "static" / "app.js").read_text(encoding="utf-8")
    assert "sh install.sh update --directory /opt/mudhut" in source
    assert "docker compose pull && docker compose up -d" not in source


@pytest.mark.parametrize("value", ["/srv/worlds", "/srv/friends' worlds", "/srv/$HOME;$(touch nope)"])
def test_environment_encoding_round_trips_without_evaluation(value):
    mod = installer()
    encoded = mod.env_quote(value)
    assert mod.env_unquote(encoded) == value
    assert encoded.startswith("'") and encoded.endswith("'")


@pytest.mark.parametrize("value", ["x\nEVIL=1", "x\rEVIL=1", "bad\x00value", "bad\\escape"])
def test_unsafe_environment_characters_are_refused(value):
    with pytest.raises(ValueError):
        installer().env_quote(value)


@pytest.mark.parametrize("ports", [("0", "8081", "25565"), ("65536", "8081", "25565"),
                                   ("8080", "8080", "25565"), ("$(id)", "8081", "25565")])
def test_invalid_or_colliding_ports_are_refused(tmp_path, ports):
    with pytest.raises(ValueError):
        installer().validate_settings({"MUDHUT_DIR": str(tmp_path / "app"), "SERVERS_ROOT": str(tmp_path / "worlds"),
            "BACKUPS_ROOT": str(tmp_path / "backups"), "MUDHUT_PORT": ports[0], "PLAYER_PORT": ports[1],
            "GAME_PORT": ports[2], "MUDHUT_PROJECT": "mudhut-test"})


def test_update_replaces_only_image_and_keeps_user_compose(tmp_path):
    mod = installer()
    env = tmp_path / ".env"
    env.write_text("# operator comment\nMUDHUT_IMAGE='sha256:" + "a" * 64 + "'\nTZ='Europe/London'\n")
    compose = tmp_path / "docker-compose.yml"
    compose.write_text("custom operator compose\n")
    before = compose.read_bytes()
    mod.replace_image(env, "sha256:" + "b" * 64)
    assert compose.read_bytes() == before
    assert "# operator comment" in env.read_text() and "TZ='Europe/London'" in env.read_text()
    assert mod.read_env(env)["MUDHUT_IMAGE"] == "sha256:" + "b" * 64


def test_realistic_existing_bindings_and_stack_files_are_not_update_inputs(tmp_path):
    mod=installer()
    folder=tmp_path/'existing';folder.mkdir()
    values={
        'MUDHUT_PROJECT':'rc2-existing', 'ADMIN_BIND':'192.0.2.25', 'MUDHUT_PORT':'18098',
        'PLAYER_BIND':'127.0.0.1', 'PLAYER_PORT':'18099', 'GAME_BIND':'127.0.0.1','GAME_PORT':'19598',
        'SERVERS_ROOT':(tmp_path/'worlds').as_posix(),'BACKUPS_ROOT':(tmp_path/'backups').as_posix(),
        'MUDHUT_IMAGE':'sha256:'+'a'*64}
    env=folder/'.env';env.write_text('\n'.join(k+'='+mod.env_quote(v) for k,v in values.items())+'\n')
    compose=folder/'docker-compose.yml'
    compose.write_text('services:\n  mudhut:\n    image: ${MUDHUT_IMAGE}\n    ports:\n      - "${ADMIN_BIND}:${MUDHUT_PORT}:8080"\n      - "${PLAYER_BIND}:${PLAYER_PORT}:8081"\n')
    stacks=folder/'stacks';stacks.mkdir()
    for i in range(4):(stacks/f'world-{i}.yml').write_text(f'operator stack {i}\n')
    unchanged={str(f.relative_to(folder)):f.read_bytes() for f in [compose,*stacks.iterdir()]}
    mod.replace_image(env,'sha256:'+'b'*64)
    after=mod.read_env(env)
    assert {k:v for k,v in after.items() if k!='MUDHUT_IMAGE'}=={k:v for k,v in values.items() if k!='MUDHUT_IMAGE'}
    assert all((folder/name).read_bytes()==data for name,data in unchanged.items())


def test_tampered_rollback_archive_is_rejected_before_stopping_any_service(tmp_path):
    import hashlib
    mod=installer()
    app=tmp_path/'app';saved=tmp_path/'saved';app.mkdir();saved.mkdir()
    (app/'.env').write_text("MUDHUT_PROJECT='rc2-existing'\n")
    (saved/'state.tar.gz').write_bytes(b'tampered')
    (saved/'snapshot.json').write_text(json.dumps({'image':'sha256:'+'a'*64,'project':'rc2-existing',
        'sha256':hashlib.sha256(b'original').hexdigest()}))
    commands=[]
    with pytest.raises(ValueError,match='checksum'):
        mod.restore_snapshot(app,lambda args:commands.append(args),saved)
    assert commands==[]


def test_failed_health_never_reports_success():
    mod = installer()
    commands = []
    def docker(args, **kw):
        commands.append(args)
        return "container-id" if args[:2] == ["compose", "ps"] else json.dumps([{"State": {"Status": "running", "Health": {"Status": "unhealthy"}}}])
    with pytest.raises(RuntimeError, match="healthy"):
        mod.wait_healthy(docker, timeout=0)
    assert commands


def test_upgrade_snapshot_does_not_restart_the_old_app(tmp_path):
    import tarfile
    mod = installer()
    (tmp_path / "data").mkdir()
    (tmp_path / "stacks").mkdir()
    (tmp_path / "data" / "mudhut.db").write_bytes(b"database")
    (tmp_path / "data" / "mudhut.db-wal").write_bytes(b"wal")
    (tmp_path / "data" / "session.key").write_bytes(b"session-key")
    (tmp_path / "stacks" / "server.yml").write_text("stack")
    (tmp_path / ".env").write_text("MUDHUT_PROJECT='qa'\n")
    (tmp_path / "docker-compose.yml").write_text("compose")
    commands = []
    def docker(args):
        commands.append(args)
        return "app-id" if args[:2] == ["compose", "ps"] else json.dumps([
            {"Image": "sha256:" + "a" * 64, "State": {"Status": "running"}}])
    saved = mod.snapshot(tmp_path, docker, restart=False)
    assert ["compose", "stop", "mudhut"] in commands
    assert not any(args[:2] == ["compose", "up"] for args in commands)
    with tarfile.open(saved / "state.tar.gz") as archive:
        assert {"data/mudhut.db", "data/mudhut.db-wal", "data/session.key", "stacks/server.yml", ".env",
                "docker-compose.yml"} <= set(archive.getnames())
    info = json.loads((saved / "snapshot.json").read_text())
    assert info["sha256"] == mod.sha256(saved / "state.tar.gz")


@pytest.mark.skipif(__import__("os").name != "posix", reason="POSIX symlink rehearsal")
@pytest.mark.parametrize("name", ["data", "stacks", "recovery"])
def test_installer_refuses_private_directory_links_before_changing_permissions(tmp_path, name):
    mod = installer()
    app, worlds, backups = [tmp_path / item for item in ("app", "worlds", "backups")]
    for path in (app, worlds, backups):
        path.mkdir()
    (app / name).symlink_to(worlds, target_is_directory=True)
    before = worlds.stat().st_mode
    with pytest.raises(ValueError, match="symlink"):
        mod.validate_settings({"MUDHUT_DIR": str(app), "SERVERS_ROOT": str(worlds), "BACKUPS_ROOT": str(backups)})
    assert worlds.stat().st_mode == before


def test_failed_rollback_stops_the_app_before_putting_current_state_back(tmp_path, monkeypatch):
    mod = installer()
    commands = []
    def docker(args):
        commands.append(args)
        if args[:2] == ["compose", "ps"]:
            return "app-id"
        return json.dumps([{"Image": "sha256:" + "a" * 64, "State": {"Status": "exited"}}])
    def seed(folder, value, image):
        (folder / "data").mkdir(parents=True)
        (folder / "data" / "mudhut.db").write_bytes(value)
        (folder / "data" / "session.key").write_bytes(value)
        (folder / "stacks").mkdir()
        (folder / "recovery").mkdir()
        (folder / "stacks" / "world.yml").write_bytes(value)
        (folder / ".env").write_text("MUDHUT_PROJECT='qa'\nMUDHUT_IMAGE='" + image + "'\n")
        (folder / "docker-compose.yml").write_bytes(value)
    old, current = tmp_path / "old", tmp_path / "current"
    seed(old, b"old state", "sha256:" + "a" * 64)
    seed(current, b"current state", "sha256:" + "b" * 64)
    saved = mod.snapshot(old, docker)
    commands.clear()
    def unhealthy(*args, **kw):
        raise RuntimeError("health failed")
    monkeypatch.setattr(mod, "wait_healthy", unhealthy)
    with pytest.raises(RuntimeError, match="health failed"):
        mod.restore_snapshot(current, docker, saved)
    assert commands.count(["compose", "stop", "mudhut"]) == 2
    assert (current / "data" / "mudhut.db").read_bytes() == b"current state"
    assert (current / "data" / "session.key").read_bytes() == b"current state"
    assert (current / "stacks" / "world.yml").read_bytes() == b"current state"
    assert mod.read_env(current / ".env")["MUDHUT_IMAGE"] == "sha256:" + "b" * 64
