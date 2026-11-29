import datetime as dt
import tarfile

from mudhut import backups


def make_server(root):
    (root / "world" / "region").mkdir(parents=True)
    (root / "world" / "region" / "r.0.0.mca").write_bytes(b"x" * 5000)
    (root / "world" / "session.lock").write_text("lock")
    (root / "mods").mkdir()
    (root / "mods" / "lithium.jar").write_bytes(b"mod")
    (root / "logs").mkdir()
    (root / "logs" / "latest.log").write_text("log")
    (root / "libraries").mkdir()
    (root / "libraries" / "big.jar").write_bytes(b"lib")
    (root / "fabric-server.jar").write_bytes(b"server")
    (root / "server.properties").write_text("motd=hi")


def test_create_skips_rebuildable_files_but_keeps_mods(tmp_path):
    src = tmp_path / "srv"
    make_server(src)
    path, size = backups.create(str(src), tmp_path / "b", "srv", "manual", lambda m: None)
    assert path.name.startswith("srv-") and "-manual" in path.name and size > 0
    with tarfile.open(path) as t:
        names = set(t.getnames())
    assert "world/region/r.0.0.mca" in names
    assert "mods/lithium.jar" in names          # mods are needed to restore a modded world
    assert "server.properties" in names
    assert not any(n.startswith(("logs", "libraries")) for n in names)
    assert "fabric-server.jar" not in names
    assert "world/session.lock" not in names
    assert not list((tmp_path / "b").glob("*.partial"))


def test_restore_swaps_and_keeps_previous(tmp_path):
    src = tmp_path / "srv"
    make_server(src)
    archive, _ = backups.create(str(src), tmp_path / "b", "srv", "manual", lambda m: None)
    (src / "world" / "region" / "r.0.0.mca").write_bytes(b"griefed")
    kept = backups.restore(archive, str(src), lambda m: None, reuse_runtime=True)
    assert (src / "world" / "region" / "r.0.0.mca").read_bytes() == b"x" * 5000
    assert kept.exists() and (kept / "world" / "region" / "r.0.0.mca").read_bytes() == b"griefed"
    # skipped-but-needed files come back so the server starts without re-downloading
    assert (src / "fabric-server.jar").exists() and (src / "libraries" / "big.jar").exists()


def test_restore_without_libraries_drops_the_loader_installed_marker(tmp_path):
    # Foundry 2026-11-07: the archive kept .forge-manifest.json but not libraries/, so the image
    # said "already installed" and every start failed on libraries/.../unix_args.txt.
    src = tmp_path / "srv"
    make_server(src)
    (src / ".forge-manifest.json").write_text("{}")
    archive, _ = backups.create(str(src), tmp_path / "b", "srv", "manual", lambda m: None)
    backups.restore(archive, str(src), lambda m: None)
    assert not (src / "libraries").exists()
    assert not (src / ".forge-manifest.json").exists()      # the image reinstalls Forge
    # with the runtime reused, libraries/ comes back and the marker stays true
    (src / "libraries").mkdir()
    (src / "libraries" / "big.jar").write_bytes(b"lib")
    (src / ".forge-manifest.json").write_text("{}")
    archive, _ = backups.create(str(src), tmp_path / "b2", "srv", "manual", lambda m: None)
    backups.restore(archive, str(src), lambda m: None, reuse_runtime=True)
    assert (src / ".forge-manifest.json").exists() and (src / "libraries" / "big.jar").exists()


def test_restore_refuses_path_traversal(tmp_path):
    import io
    import pytest
    evil = tmp_path / "evil.tar.gz"
    with tarfile.open(evil, "w:gz") as t:
        info = tarfile.TarInfo("../escaped.txt")
        data = b"pwned"
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    target = tmp_path / "srv"
    target.mkdir()
    with pytest.raises(tarfile.FilterError):
        backups.restore(evil, str(target), lambda m: None)
    assert not (tmp_path / "escaped.txt").exists()
    assert target.exists()  # live folder untouched when extraction fails


def _b(i, days_ago, kind="scheduled", hours=0):
    t = dt.datetime(2026, 10, 13, 12) - dt.timedelta(days=days_ago, hours=hours)
    return {"id": i, "created_at": t.timestamp(), "kind": kind, "state": "ok"}


def test_retention_last_daily_weekly():
    # 4 backups/day for 30 days
    items = [_b(d * 4 + h, d, hours=h * 6) for d in range(30) for h in range(4)]
    keep = backups.choose_keep(items, keep_last=6, keep_daily=7, keep_weekly=4)
    newest6 = {b["id"] for b in sorted(items, key=lambda b: -b["created_at"])[:6]}
    assert newest6 <= keep
    days = {dt.datetime.fromtimestamp(b["created_at"]).date() for b in items if b["id"] in keep}
    assert len(days) >= 7
    assert len(keep) <= 6 + 7 + 4
    # something from ~3 weeks ago survives (weekly)
    assert any(b["id"] in keep and b["created_at"] < _b(0, 14)["created_at"] for b in items)


def test_manual_and_pre_restore_never_pruned():
    items = [_b(i, i) for i in range(20)] + [_b(100, 60, "manual"), _b(101, 90, "pre-restore")]
    keep = backups.choose_keep(items, 1, 0, 0)
    assert {100, 101} <= keep and len(keep) == 3


def test_failed_backups_ignored():
    items = [_b(1, 0), {**_b(2, 0, hours=1), "state": "failed"}]
    assert backups.choose_keep(items, 5, 0, 0) == {1}
