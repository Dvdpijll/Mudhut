"""0.50.3: fixes from the 0.50.2 review (file-editing safety first, then setup, imports and accessibility)."""
import os
import threading
import zipfile
from pathlib import Path

import pytest

from mudhut import fileedit, serverpack
from test_fileedit import open_file, save, srv  # noqa: F401  (srv is a fixture)

STATIC = Path(__file__).resolve().parents[1] / "mudhut" / "static"


def _can_symlink(tmp_path) -> bool:
    try:
        (tmp_path / "probe-link").symlink_to(tmp_path, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        return False


# ---- 1. history never follows a link out of the server folder --------------------------------------------------
def test_a_linked_history_folder_is_refused_not_followed(tmp_path):
    if not _can_symlink(tmp_path):
        pytest.skip("this machine can't make symlinks")
    root, outside = tmp_path / "srv", tmp_path / "outside"
    root.mkdir(); outside.mkdir()
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    key = fileedit._history_key("a.txt")
    (outside / key).mkdir()
    (outside / key / "20260101-000000").write_text("secret", encoding="utf-8")
    (root / fileedit.HISTORY_DIR).symlink_to(outside, target_is_directory=True)
    with pytest.raises(fileedit.FileEditError, match="link"):
        fileedit.history(str(root), "a.txt")
    with pytest.raises(fileedit.FileEditError, match="link"):
        fileedit.history_text(str(root), "a.txt", "20260101-000000")
    etag = fileedit.read_text(str(root), "a.txt")["etag"]
    with pytest.raises(fileedit.FileEditError, match="link"):
        fileedit.save(str(root), "a.txt", "two\n", etag)
    assert sorted(p.name for p in (outside / key).iterdir()) == ["20260101-000000"]       # nothing written out there


def test_a_linked_version_file_is_not_read(tmp_path):
    if not _can_symlink(tmp_path):
        pytest.skip("this machine can't make symlinks")
    root = tmp_path / "srv"
    root.mkdir()
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    (tmp_path / "secret").write_text("secret", encoding="utf-8")
    d = root / fileedit.HISTORY_DIR / fileedit._history_key("a.txt")
    d.mkdir(parents=True)
    (d / "20260101-000000").symlink_to(tmp_path / "secret")
    assert fileedit.history(str(root), "a.txt") == []
    with pytest.raises(fileedit.FileEditError):
        fileedit.history_text(str(root), "a.txt", "20260101-000000")


# ---- 2. two saves at once: exactly one wins ---------------------------------------------------------------------
def test_simultaneous_saves_cannot_both_succeed(tmp_path, monkeypatch):
    root = tmp_path / "srv"
    root.mkdir()
    (root / "a.txt").write_text("base\n", encoding="utf-8")
    etag = fileedit.read_text(str(root), "a.txt")["etag"]
    # Hold each save inside the critical section long enough for the other to try.
    real = fileedit._render
    gate = threading.Barrier(2, timeout=2)

    def slow(old, text):
        try:
            gate.wait()
        except threading.BrokenBarrierError:
            pass
        return real(old, text)
    monkeypatch.setattr(fileedit, "_render", slow)
    results = []

    def go(text):
        try:
            results.append(fileedit.save(str(root), "a.txt", text, etag)["changed"])
        except fileedit.FileEditError as e:
            results.append(e.status)
    ts = [threading.Thread(target=go, args=(t,)) for t in ("alice\n", "bob\n")]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(results, key=str) == sorted([True, 409], key=str)
    assert (root / "a.txt").read_text(encoding="utf-8") in ("alice\n", "bob\n")


# ---- 3. the review is of what gets written -----------------------------------------------------------------------
def test_diff_is_against_the_opened_version(srv):  # noqa: F811
    f = open_file(srv, "server.properties").json()
    (srv.root / "server.properties").write_text("motd=Changed by the game\n", encoding="utf-8")
    r = srv.c.post(f"/api/servers/{srv.id}/file/diff", json={"path": "server.properties", "text": "motd=Mine\n", "etag": f["etag"]})
    assert r.status_code == 409


def test_diff_shows_a_line_ending_only_change(tmp_path):
    root = tmp_path / "srv"
    root.mkdir()
    (root / "mixed.txt").write_bytes(b"one\r\ntwo\nthree\r\n")
    f = fileedit.read_text(str(root), "mixed.txt")
    r = fileedit.preview(str(root), "mixed.txt", f["text"], f["etag"])
    assert r["changed"] and r["note"] == "Only the line endings change."
    assert "\r" not in r["diff"]


def test_save_writes_what_preview_described(tmp_path):
    root = tmp_path / "srv"
    root.mkdir()
    (root / "w.txt").write_bytes(b"a\r\nb\r\n")
    f = fileedit.read_text(str(root), "w.txt")
    p = fileedit.preview(str(root), "w.txt", "a\nB\n", f["etag"])
    fileedit.save(str(root), "w.txt", "a\nB\n", f["etag"])
    assert (root / "w.txt").read_bytes() == b"a\r\nB\r\n" and p["size"] == len(b"a\r\nB\r\n")


def test_files_ui_saves_the_reviewed_text_and_registers_unsaved_edits():
    js = (STATIC / "files-ui.js").read_text(encoding="utf-8")
    assert "await put(reviewed)" in js and "text: ta.value, etag })" not in js
    assert 'ta.addEventListener("input", closeReview)' in js
    assert "S.unsaved = mine" in js                     # 4. tab switches go through Save / Discard / Stay
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "if (full && sameServer && holdsEdits()) renderOverviewInPlace();" in app      # unsaved editor text is never redrawn over


# ---- 6. empty JSON ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["", "   \n"])
def test_empty_json_is_not_valid(text):
    assert fileedit.validate("config/mod.json", text)


def test_empty_json_is_refused_on_save(srv):  # noqa: F811
    f = open_file(srv, "config/mod.json").json()
    assert save(srv, "config/mod.json", "", f["etag"]).status_code == 400
    assert (srv.root / "config" / "mod.json").read_text(encoding="utf-8") == '{"a": 1}\n'


# ---- 7. files near the limit save ---------------------------------------------------------------------------------
def test_a_file_just_under_the_limit_full_of_quotes_saves(srv):  # noqa: F811
    body = ('"x"\n' * (fileedit.MAX_BYTES // 4 - 10))
    (srv.root / "big.txt").write_bytes(body.encode("utf-8"))
    f = open_file(srv, "big.txt").json()
    r = save(srv, "big.txt", body.replace("x", "y", 1), f["etag"])
    assert r.status_code == 200, r.text[:200]


def test_a_save_that_grows_past_the_limit_with_crlf_is_refused(tmp_path):
    root = tmp_path / "srv"
    root.mkdir()
    (root / "w.txt").write_bytes(b"a\r\n")
    etag = fileedit.read_text(str(root), "w.txt")["etag"]
    with pytest.raises(fileedit.FileEditError, match="Too big"):
        fileedit.save(str(root), "w.txt", "\n" * (fileedit.MAX_BYTES // 2 + 10), etag)


# ---- 5. setup username --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["   ", "  a ", "a b", "x" * 33])
def test_setup_refuses_a_blank_or_odd_username(env, name):
    r = env.c.post("/api/setup", json={"code": env.app.state.setup_code, "username": name,
                                       "password": "correct horse 1", "eula": True})
    assert r.status_code in (400, 422)
    assert env.c.get("/api/state").json().get("user") is None


def test_login_with_a_blank_username_is_refused(admin):
    admin.c.post("/api/logout")
    assert admin.c.post("/api/login", json={"username": "   ", "password": "correct horse 1"}).status_code == 401


# ---- 9. launch scripts stay runnable ------------------------------------------------------------------------------
def _info(name, mode=None):
    i = zipfile.ZipInfo(name)
    if mode is not None:
        i.create_system = 3
        i.external_attr = mode << 16
    return i


@pytest.mark.parametrize("name,mode,body,want", [
    ("start.sh", 0o100644, b"#!/bin/sh", True),           # Unix zip that stored the script as 644
    ("Start.SH", None, b"echo", True),                     # Windows zip, capitals
    ("run", None, b"#!/bin/bash\n", True),                 # no extension, shebang
    ("launch", 0o100755, b"x", True),                      # the zip says executable
    ("readme.txt", None, b"#!/bin/sh", False),             # text files are never made runnable
    ("server.jar", None, b"PK", False),
])
def test_launch_scripts_are_made_runnable(tmp_path, name, mode, body, want):
    dest = tmp_path / name
    dest.write_bytes(body)
    assert serverpack._executable(_info(name, mode), dest) is want


# ---- 8. contrast and player cards -----------------------------------------------------------------------------------
def _lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _ratio(a, b):
    a, b = _lum(a), _lum(b)
    return (max(a, b) + .05) / (min(a, b) + .05)


def test_light_theme_text_colours_pass_aa():
    import re
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    root = css[css.index(":root {"):css.index("}", css.index(":root {"))]
    tok = dict(re.findall(r"--([a-z0-9-]+):\s*(#[0-9a-f]{6})", root))
    for fg in ("muted", "ok", "warn", "bad", "sleep", "accent"):
        for bg in ("bg", "panel", "panel-2"):
            assert _ratio(tok[fg], tok[bg]) >= 4.5, (fg, bg, round(_ratio(tok[fg], tok[bg]), 2))
    for fg, bg in (("ok", "ok-soft"), ("warn", "warn-soft"), ("bad", "bad-soft"), ("sleep", "sleep-soft")):
        assert _ratio(tok[fg], tok[bg]) >= 4.5, (fg, bg)


def test_faint_is_never_used_for_text_labels():
    import re
    for name in ("style.css", "play.css"):
        css = (STATIC / name).read_text(encoding="utf-8")
        for rule in re.findall(r"[^{}]+\{[^}]*(?<![-\w])color:\s*var\(--faint\)[^}]*\}", css):
            sel = rule.split("{")[0]
            assert ".ico" in sel or ".arrow" in sel, f"{name}: {sel.strip()} uses --faint for text"


def test_player_cards_keep_their_states_audible():
    js = (STATIC / "access-ui.js").read_text(encoding="utf-8")
    assert 'class="au-cell" data-cell="${p.id}:${esc(server.id)}" aria-label' not in js
    assert '<span class="sr-only">Change permissions for' in js
    assert 'class="au-player-card" data-player-row="${p.id}" aria-label="${esc(p.name)}"' in js
