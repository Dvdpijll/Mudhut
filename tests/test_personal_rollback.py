"""0.53 rollback safety: the new tables are additive only, so going back to 0.52.4 must work on a database that already has
them. This runs the PREVIOUS release's own code (taken from git) against a copy of a database made by this release."""
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from mudhut.db import DB
from personal_helpers import add_own, make_link, pm, world      # noqa: F401
from test_extras import add as admin_offers

ROOT = Path(__file__).resolve().parents[1]
PREVIOUS = os.environ.get("MUDHUT_PREVIOUS_REF", "release/0.52.4")
NEW_TABLES = {"player_extras", "player_pack_links"}

RUNNER = r'''
import json, sys
from pathlib import Path
spec = json.load(open(sys.argv[1]))
sys.path.insert(0, spec["tests"])
sys.path.insert(0, spec["code"])                      # the old release comes first: everything below imports IT
import mudhut
out = {"version": mudhut.__version__}

if spec["mode"] == "schema":
    from mudhut.db import DB
    db = DB(Path(spec["db"]))
    conn = db._conn
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    out["tables"] = {t: {"columns": [list(r) for r in conn.execute(f"PRAGMA table_info({t})")],
                         "fks": [list(r) for r in conn.execute(f"PRAGMA foreign_key_list({t})")],
                         "indexes": sorted(r[0] or "" for r in conn.execute(
                             "SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL", (t,)))} for t in tables}
    print(json.dumps(out)); sys.exit(0)

from fastapi.testclient import TestClient
from conftest import FakeDocker, FakeRcon, FakeMail, fake_lookup, fake_names
from mudhut.config import Config
from mudhut.main import create_app
cfg = Config(data_dir=Path(spec["data"]), stacks_dir=Path(spec["stacks"]), servers_root=spec["servers_root"],
             backups_dir=Path(spec["backups"]), network="mudhut", docker_enabled=True, secure_cookies=False, scheduler=False)
app = create_app(cfg, docker=FakeDocker(), lookup=fake_lookup, rcon_cmd=FakeRcon(), send_mail=FakeMail(), name_lookup=fake_names)
admin = TestClient(app, headers={"X-Mudhut": "1"})
out["login"] = admin.post("/api/login", json={"username": "admin", "password": "correct horse 1"}).status_code
out["state"] = admin.get("/api/state").status_code
out["servers"] = [s["id"] for s in admin.get("/api/servers").json()]
sid = spec["sid"]
one = admin.get(f"/api/servers/{sid}")
out["server"] = one.status_code
settings = one.json()["settings"]
out["edit"] = admin.put(f"/api/servers/{sid}", json=settings).status_code          # saving settings with the old model
out["players"] = [p["name"] for p in admin.get("/api/players").json()]
out["history"] = admin.get(f"/api/servers/{sid}/history").status_code
josh = TestClient(app, headers={"X-Mudhut": "1"})
out["player_login"] = josh.post("/api/play/login", json={"username": "josh", "password": "diamonds123"}).status_code
st = josh.get("/api/play/state")
out["player_state"] = st.status_code
out["player_servers"] = [s["id"] for s in st.json()["servers"]]
out["player_join"] = [s["join"]["kind"] for s in st.json()["servers"]]
c = app.state.db._conn
out["integrity"] = c.execute("PRAGMA integrity_check").fetchone()[0]
out["new_rows"] = {t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in spec["new_tables"]}
print(json.dumps(out))
'''


def previous_code(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git is not available")
    ok = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--verify", f"{PREVIOUS}^{{commit}}"], capture_output=True)
    if ok.returncode:
        pytest.skip(f"the previous release ({PREVIOUS}) is not in this checkout; set MUDHUT_PREVIOUS_REF")
    arch = subprocess.run(["git", "-C", str(ROOT), "archive", PREVIOUS, "mudhut"], capture_output=True, check=True)
    dest = tmp_path / "previous"
    dest.mkdir()
    with tarfile.open(fileobj=io.BytesIO(arch.stdout)) as t:
        t.extractall(dest, filter="data")                # our own repository's files
    return dest


def run_previous(tmp_path, code, **spec):
    script = tmp_path / "runner.py"
    script.write_text(RUNNER, encoding="utf-8")
    spec_file = tmp_path / "spec.json"
    spec_file.write_text(json.dumps({**spec, "code": str(code), "tests": str(Path(__file__).parent)}), encoding="utf-8")
    r = subprocess.run([sys.executable, str(script), str(spec_file)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_the_previous_release_opens_a_database_that_already_has_the_new_tables(admin, pm, tmp_path):
    code = previous_code(tmp_path)
    sid, pid, josh = world(admin, pm)
    admin_offers(admin, sid, "RRRRRR", "resourcepack")
    assert add_own(josh, sid, "minimap").status_code == 200
    josh.put(f"/api/play/{sid}/mine/ticks", json={"ids": ["RRRRRR"]})
    make_link(josh, sid)
    # a copy of the whole data folder, with the database taken the safe way (it is open here)
    data = tmp_path / "data-copy"
    shutil.copytree(admin.cfg.data_dir, data, ignore=shutil.ignore_patterns("mudhut.db*"))
    src, dst = sqlite3.connect(admin.cfg.data_dir / "mudhut.db"), sqlite3.connect(data / "mudhut.db")
    src.backup(dst)
    src.close(); dst.close()
    new_rows = {t: sqlite3.connect(data / "mudhut.db").execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in NEW_TABLES}
    assert all(n >= 1 for n in new_rows.values())
    got = run_previous(tmp_path, code, mode="app", data=str(data), stacks=str(admin.cfg.stacks_dir), servers_root=admin.cfg.servers_root,
                       backups=str(admin.cfg.backups_dir), sid=sid, new_tables=sorted(NEW_TABLES))
    assert got["version"] == "0.52.4"
    assert (got["login"], got["state"], got["server"], got["edit"], got["history"]) == (200, 200, 200, 200, 200), got
    assert got["servers"] == [sid] and got["players"] == ["Josh"]
    assert (got["player_login"], got["player_state"]) == (200, 200) and got["player_servers"] == [sid] and got["player_join"] == ["modrinth"]
    assert got["integrity"] == "ok"
    assert got["new_rows"] == new_rows                       # the old code left the new tables alone


def test_the_new_tables_are_the_only_schema_change(tmp_path):
    """Every table the previous release has is byte-for-byte the same columns, keys and indexes in this one."""
    code = previous_code(tmp_path)
    old = run_previous(tmp_path, code, mode="schema", db=str(tmp_path / "old.db"))
    assert old["version"] == "0.52.4"
    mine = DB(tmp_path / "new.db")
    conn = mine._conn
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    new = {t: {"columns": [list(r) for r in conn.execute(f"PRAGMA table_info({t})")],
               "fks": [list(r) for r in conn.execute(f"PRAGMA foreign_key_list({t})")],
               "indexes": sorted(r[0] or "" for r in conn.execute(
                   "SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL", (t,)))} for t in names}
    assert set(new) - set(old["tables"]) == NEW_TABLES
    assert set(old["tables"]) <= set(new)
    for t, shape in old["tables"].items():
        assert new[t] == shape, f"table {t} changed"
    assert not (set(old["tables"]) - set(new))
