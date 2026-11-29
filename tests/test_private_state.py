"""POSIX state permissions, migration and separation from game data."""
import os
import stat
from dataclasses import replace

import pytest

from mudhut import auth
from mudhut.db import DB
from mudhut.main import create_app
from mudhut.webpush import Push

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX permission enforcement")


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_private_files_and_sqlite_sidecars(env):
    db = env.app.state.db
    db.set_meta("sensitive", "a secret")
    Push(env.cfg.data_dir, db, contact=lambda: "mailto:test@example.com").public_key()
    assert mode(env.cfg.data_dir) == 0o700
    for name in ("mudhut.db", "mudhut.db-wal", "mudhut.db-shm", "session.key", "setup-code", "vapid-private.pem"):
        assert mode(env.cfg.data_dir / name) == 0o600, name
    # SQLite rollback journals inherit the database mode too.
    db._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db._conn.execute("PRAGMA journal_mode=DELETE")
    db._conn.execute("BEGIN IMMEDIATE")
    try:
        db._conn.execute("UPDATE meta SET value='changed' WHERE key='sensitive'")
        assert mode(env.cfg.data_dir / "mudhut.db-journal") == 0o600
    finally:
        db._conn.rollback()


def test_existing_permissions_migrate_without_changing_secrets_or_worlds(env):
    root = env.cfg.data_dir
    key = auth.load_secret(root)
    db = env.app.state.db
    Push(root, db, contact=lambda: "mailto:test@example.com").public_key()
    pem = (root / "vapid-private.pem").read_bytes()
    env.cfg.backups_dir.mkdir(exist_ok=True)
    roots = (env.root, env.cfg.backups_dir)
    before = [(mode(p), p.stat().st_uid, p.stat().st_gid) for p in roots]
    root.chmod(0o755)
    for name in ("mudhut.db", "mudhut.db-wal", "mudhut.db-shm", "session.key", "setup-code", "vapid-private.pem"):
        (root / name).chmod(0o644)
    other = create_app(env.cfg, docker=env.dk, rcon_cmd=env.rcon)
    assert mode(root) == 0o700
    for name in ("mudhut.db", "mudhut.db-wal", "mudhut.db-shm", "session.key", "setup-code", "vapid-private.pem"):
        assert mode(root / name) == 0o600, name
    assert auth.load_secret(root) == key
    assert (root / "vapid-private.pem").read_bytes() == pem
    assert [(mode(p), p.stat().st_uid, p.stat().st_gid) for p in roots] == before
    other.state.db._conn.close()


@pytest.mark.parametrize("which", ["world", "backup"])
def test_refuses_private_state_overlapping_game_roots_before_chmod(env, which):
    path = env.root if which == "world" else env.cfg.backups_dir
    path.mkdir(exist_ok=True)
    before = mode(path)
    with pytest.raises(ValueError, match="separate"):
        create_app(replace(env.cfg, data_dir=path), docker=env.dk, rcon_cmd=env.rcon)
    assert mode(path) == before


def test_state_symlink_is_refused_without_chmod_of_target(env):
    link = env.tmp / "linked-data"
    link.symlink_to(env.root, target_is_directory=True)
    before = mode(env.root)
    with pytest.raises((ValueError, OSError)):
        DB(link / "mudhut.db")
    assert mode(env.root) == before
