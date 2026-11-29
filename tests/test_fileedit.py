"""The safe file editor: path safety, conflict detection, history, warnings."""
import os

import pytest

from mudhut import fileedit
from test_api import create


@pytest.fixture
def srv(admin):
    sid = create(admin, "files")
    root = admin.root / "files"
    (root / "config").mkdir(exist_ok=True)
    (root / "server.properties").write_text("motd=Hello\nmax-players=20\n", encoding="utf-8")
    (root / "config" / "mod.json").write_text('{"a": 1}\n', encoding="utf-8")
    (root / "ops.json").write_text("[]\n", encoding="utf-8")
    (root / "crlf.txt").write_bytes(b"one\r\ntwo\r\n")
    (root / "mod.jar").write_bytes(b"PK\x00\x01binary")
    return type("S", (), {"env": admin, "c": admin.c, "id": sid, "root": root})


def open_file(s, path):
    return s.c.get(f"/api/servers/{s.id}/file", params={"path": path})


def save(s, path, text, etag):
    return s.c.put(f"/api/servers/{s.id}/file", json={"path": path, "text": text, "etag": etag})


def test_list_marks_what_is_editable(srv):
    r = srv.c.get(f"/api/servers/{srv.id}/files").json()
    by = {e["name"]: e for e in r["entries"]}
    assert by["server.properties"]["editable"] and not by["mod.jar"]["editable"]
    assert by["config"]["dir"] and r["entries"][0]["dir"]            # folders first
    assert not any(e["name"].startswith(".mudhut") for e in r["entries"])


def test_open_edit_and_keep_the_old_version(srv):
    f = open_file(srv, "server.properties").json()
    assert f["text"] == "motd=Hello\nmax-players=20\n" and f["warnings"]
    r = save(srv, "server.properties", "motd=Hi\nmax-players=20\n", f["etag"])
    assert r.status_code == 200 and r.json()["changed"] is True
    assert (srv.root / "server.properties").read_text() == "motd=Hi\nmax-players=20\n"
    hist = r.json()["history"]
    assert len(hist) == 1
    old = srv.c.get(f"/api/servers/{srv.id}/file/version", params={"path": "server.properties", "version": hist[0]["id"]}).json()
    assert old["text"] == "motd=Hello\nmax-players=20\n"


def test_no_change_makes_no_history(srv):
    f = open_file(srv, "server.properties").json()
    r = save(srv, "server.properties", f["text"], f["etag"])
    assert r.json()["changed"] is False
    assert open_file(srv, "server.properties").json()["history"] == []


def test_stale_save_is_refused(srv):
    f = open_file(srv, "server.properties").json()
    (srv.root / "server.properties").write_text("motd=Changed by the game\n")
    r = save(srv, "server.properties", "motd=Mine\n", f["etag"])
    assert r.status_code == 409
    assert (srv.root / "server.properties").read_text() == "motd=Changed by the game\n"


def test_paths_cannot_escape_the_server_folder(srv):
    for bad in ("../secret.txt", "config/../../x", "..", "/etc/passwd", "C:/Windows/win.ini", "a\\..\\..\\b"):
        assert open_file(srv, bad).status_code in (400, 404), bad
        assert save(srv, bad, "x", "abc").status_code in (400, 404), bad
    assert srv.c.get(f"/api/servers/{srv.id}/files", params={"path": "../"}).status_code in (400, 404)


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="no symlinks")
def test_symlinks_are_refused(srv, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    try:
        os.symlink(outside, srv.root / "link.txt")
    except OSError:
        pytest.skip("can't make symlinks here")
    assert open_file(srv, "link.txt").status_code == 400
    assert save(srv, "link.txt", "x", "abc").status_code == 400
    assert outside.read_text() == "secret"


def test_binary_and_huge_files_are_not_opened(srv):
    assert open_file(srv, "mod.jar").status_code == 400
    (srv.root / "big.txt").write_text("x" * (fileedit.MAX_BYTES + 1))
    assert open_file(srv, "big.txt").status_code == 400
    (srv.root / "latin.txt").write_bytes("caf\xe9".encode("latin-1"))
    assert open_file(srv, "latin.txt").status_code == 400


def test_windows_line_endings_are_kept(srv):
    f = open_file(srv, "crlf.txt").json()
    assert f["text"] == "one\ntwo\n" and f["crlf"]
    save(srv, "crlf.txt", "one\nthree\n", f["etag"])
    assert (srv.root / "crlf.txt").read_bytes() == b"one\r\nthree\r\n"


def test_json_is_checked_before_saving(srv):
    f = open_file(srv, "config/mod.json").json()
    r = save(srv, "config/mod.json", '{"a": 1,}', f["etag"])
    assert r.status_code == 400 and "JSON" in r.json()["detail"]
    assert (srv.root / "config" / "mod.json").read_text() == '{"a": 1}\n'
    d = srv.c.post(f"/api/servers/{srv.id}/file/diff", json={"path": "config/mod.json", "text": '{"a": 1,}'}).json()
    assert d["problem"]


def test_diff_shows_the_change(srv):
    d = srv.c.post(f"/api/servers/{srv.id}/file/diff",
                   json={"path": "server.properties", "text": "motd=Hi\nmax-players=20\n"}).json()
    assert d["changed"] and "-motd=Hello" in d["diff"] and "+motd=Hi" in d["diff"]
    same = srv.c.post(f"/api/servers/{srv.id}/file/diff",
                      json={"path": "server.properties", "text": "motd=Hello\nmax-players=20\n"}).json()
    assert same["changed"] is False and same["diff"] == ""


def test_managed_files_carry_a_warning(srv):
    assert "Settings" in open_file(srv, "server.properties").json()["warnings"][0]
    assert "Players" in open_file(srv, "ops.json").json()["warnings"][0]
    assert open_file(srv, "crlf.txt").json()["warnings"] == []


def test_history_is_trimmed(srv):
    f = open_file(srv, "crlf.txt").json()
    etag = f["etag"]
    for i in range(fileedit.HISTORY_KEEP + 5):
        etag = save(srv, "crlf.txt", f"v{i}\n", etag).json()["etag"]
    assert len(open_file(srv, "crlf.txt").json()["history"]) == fileedit.HISTORY_KEEP


def test_history_folder_is_off_limits(srv):
    f = open_file(srv, "server.properties").json()
    save(srv, "server.properties", "motd=X\n", f["etag"])
    assert open_file(srv, ".mudhut-history/server.properties/anything").status_code == 400


def test_login_required(srv):
    srv.c.post("/api/logout")
    assert srv.c.get(f"/api/servers/{srv.id}/files").status_code == 401
    assert srv.c.put(f"/api/servers/{srv.id}/file", json={"path": "a", "text": "b", "etag": "c"}).status_code == 401


# ---- downloads ------------------------------------------------------------------------------------------------
def test_any_file_can_be_downloaded_but_only_inside_the_folder(srv):
    r = srv.c.get(f"/api/servers/{srv.id}/file/download", params={"path": "mod.jar"})
    assert r.status_code == 200 and r.content == b"PK\x00\x01binary"          # binary files too, byte for byte
    assert 'filename="mod.jar"' in r.headers["content-disposition"]
    for bad in ("../secret.txt", "config/../../x", "C:/Windows/win.ini", "config", ".mudhut-history/x", "nope.txt"):
        assert srv.c.get(f"/api/servers/{srv.id}/file/download", params={"path": bad}).status_code in (400, 404), bad


def test_a_folder_downloads_as_a_zip_without_history_or_links(srv):
    import io
    import zipfile
    (srv.root / ".mudhut-history").mkdir(exist_ok=True)
    (srv.root / ".mudhut-history" / "old.txt").write_text("kept by mudhut")
    big = os.urandom(3 * 1024 * 1024)                                        # bigger than one read chunk
    (srv.root / "world").mkdir(exist_ok=True)
    (srv.root / "world" / "r.0.0.mca").write_bytes(big)
    try:
        os.symlink(srv.root.parent, srv.root / "escape")
    except (OSError, NotImplementedError):
        pass                                                                  # Windows without the right: nothing to test
    r = srv.c.get(f"/api/servers/{srv.id}/files/download")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "files.zip" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.testzip() is None
    names = set(z.namelist())
    assert {"files/server.properties", "files/config/mod.json", "files/world/r.0.0.mca"} <= names
    assert not any(".mudhut-history" in n or n.startswith("files/escape") for n in names)
    assert z.read("files/world/r.0.0.mca") == big
    sub = zipfile.ZipFile(io.BytesIO(srv.c.get(f"/api/servers/{srv.id}/files/download", params={"path": "config"}).content))
    assert sub.namelist() == ["config/mod.json"]
    assert srv.c.get(f"/api/servers/{srv.id}/files/download", params={"path": "../"}).status_code == 400


def test_downloads_follow_the_files_permission(srv):
    from test_staff import make_staff
    can = make_staff(srv.env, "sam", servers=[srv.id], perms=["files"])
    cannot = make_staff(srv.env, "kim", servers=[srv.id], perms=["run"])
    for url, q in ((f"/api/servers/{srv.id}/file/download", {"path": "ops.json"}), (f"/api/servers/{srv.id}/files/download", {})):
        assert can.get(url, params=q).status_code == 200
        assert cannot.get(url, params=q).status_code == 403
