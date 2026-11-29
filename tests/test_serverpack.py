"""Installing a server pack (zip) from a link into a CUSTOM server's folder."""
import hashlib
import io
import json
import stat
import zipfile
from pathlib import Path

import pytest

from conftest import wait_job
from mudhut import serverpack
from mudhut.serverpack import ServerPackError
from test_api import create

PUBLIC = lambda host: ["93.184.216.34"]          # noqa: E731 - what a name resolves to in these tests
URL = "https://downloads.example.org/packs/GT_New_Horizons_2.8.0_Server.zip"


def make_zip(files, *, wrap=None, symlink=None, extra=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            info = zipfile.ZipInfo((wrap + "/" if wrap else "") + name)
            info.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
            z.writestr(info, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, "/etc/passwd")
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


PACK = {"lwjgl3ify-forgePatches.jar": b"jar", "java9args.txt": b"-Dfoo=1", "start.sh": b"#!/bin/sh",
        "mods/GregTech.jar": b"new", "config/gt.cfg": b"new-config", "libraries/lib.jar": b"lib",
        "server.properties": b"motd=from-pack", "world/level.dat": b"pack-world"}


class FakeResponse:
    def __init__(self, body=b"", status=200, headers=None):
        self.body, self.status_code, self.headers = body, status, {"Content-Length": str(len(body)), **(headers or {})}

    def iter_content(self, n):
        for i in range(0, len(self.body), n):
            yield self.body[i:i + n]

    def close(self):
        pass


def fake_get(body, calls=None, redirects=()):
    hops = list(redirects)

    def get(url, **kw):
        if calls is not None:
            calls.append(url)
        if hops:
            return FakeResponse(status=302, headers={"Location": hops.pop(0), "Content-Length": "0"})
        return FakeResponse(body)
    return get


def sha(b):
    return hashlib.sha256(b).hexdigest()


def run_install(live, data, tmp_path, **kw):
    return serverpack.install(live, url=URL, sha256=kw.pop("digest", sha(data)), label=kw.pop("label", "2.8.0"),
                              work=tmp_path / "work", progress=lambda m: None, get=kw.pop("get", None) or fake_get(data),
                              resolve=PUBLIC, **kw)


# ---- the link ------------------------------------------------------------------------------
@pytest.mark.parametrize("url", ["http://x.example.org/a.zip", "https://user:pw@x.example.org/a.zip",
                                 "https://x.example.org:8443/a.zip", "ftp://x.example.org/a.zip",
                                 "file:///etc/passwd", "https:///a.zip", ""])
def test_only_plain_https_links_to_a_host_name_are_accepted(url):
    with pytest.raises(ServerPackError):
        serverpack.check_url(url, PUBLIC)


@pytest.mark.parametrize("addr", ["127.0.0.1", "10.1.2.3", "192.168.1.22", "169.254.169.254", "::1", "0.0.0.0"])
def test_a_link_that_points_at_a_private_address_is_refused(addr):
    with pytest.raises(ServerPackError, match="forbidden"):
        serverpack.check_url(URL, lambda host: [addr])
    with pytest.raises(ServerPackError):
        serverpack.check_url(URL, lambda host: ["93.184.216.34", addr])             # one bad address is enough


def test_every_redirect_is_checked_again(tmp_path):
    data = make_zip(PACK)
    hosts = {"downloads.example.org": ["93.184.216.34"], "cdn.example.org": ["93.184.216.35"], "internal.example.org": ["10.0.0.5"]}
    resolve = lambda h: hosts[h]          # noqa: E731
    calls = []
    got = serverpack.download(URL, tmp_path / "p.zip", progress=print, resolve=resolve,
                              get=fake_get(data, calls, redirects=["https://cdn.example.org/real.zip"]))
    assert got == sha(data) and calls == [URL, "https://cdn.example.org/real.zip"]
    with pytest.raises(ServerPackError, match="forbidden"):
        serverpack.download(URL, tmp_path / "q.zip", progress=print, resolve=resolve,
                            get=fake_get(data, redirects=["https://internal.example.org/x.zip"]))
    with pytest.raises(ServerPackError, match="https"):
        serverpack.download(URL, tmp_path / "r.zip", progress=print, resolve=resolve,
                            get=fake_get(data, redirects=["http://cdn.example.org/x.zip"]))
    with pytest.raises(ServerPackError, match="too many times"):
        serverpack.download(URL, tmp_path / "s.zip", progress=print, resolve=resolve,
                            get=fake_get(data, redirects=["https://cdn.example.org/x.zip"] * 9))
    assert not list(tmp_path.glob("*.partial"))


def test_the_download_is_capped_by_size_and_time(tmp_path):
    big = b"x" * (3 * 1024 * 1024)
    with pytest.raises(ServerPackError, match="limit"):
        serverpack.download(URL, tmp_path / "a.zip", progress=print, resolve=PUBLIC, get=fake_get(big), max_bytes=1024 * 1024)
    lying = lambda url, **kw: FakeResponse(big, headers={"Content-Length": "10"})        # noqa: E731
    with pytest.raises(ServerPackError, match="larger than"):
        serverpack.download(URL, tmp_path / "b.zip", progress=print, resolve=PUBLIC, get=lying, max_bytes=1024 * 1024)
    ticks = iter(range(0, 10_000, 1000))
    with pytest.raises(ServerPackError, match="too long"):
        serverpack.download(URL, tmp_path / "c.zip", progress=print, resolve=PUBLIC, get=fake_get(big), clock=lambda: next(ticks), seconds=1500)
    assert not list(tmp_path.glob("*"))                                                    # nothing left behind
    assert serverpack.download(URL, tmp_path / "ok.zip", progress=print, resolve=PUBLIC, get=lambda u, **k: FakeResponse(b"abc")) == sha(b"abc")


def test_a_non_200_answer_is_an_error(tmp_path):
    with pytest.raises(ServerPackError, match="404"):
        serverpack.download(URL, tmp_path / "a.zip", progress=print, resolve=PUBLIC, get=lambda u, **k: FakeResponse(b"", 404))


# ---- checksum and label --------------------------------------------------------------------
def test_a_checksum_is_required_and_must_match(tmp_path):
    live = tmp_path / "srv"
    live.mkdir()
    data = make_zip(PACK)
    for bad in ("", "abc", "G" * 64):
        with pytest.raises(ServerPackError, match="SHA-256"):
            run_install(live, data, tmp_path, digest=bad)
    with pytest.raises(ServerPackError, match="Nothing was installed"):
        run_install(live, data, tmp_path, digest=sha(b"something else"))
    assert list(live.iterdir()) == []                                                    # the server folder is untouched
    assert run_install(live, data, tmp_path, digest=sha(data).upper())["files"] == len(PACK)    # case does not matter


@pytest.mark.parametrize("label", ["", "../x", "a b", "x" * 41, "-a", "a/b"])
def test_the_version_name_is_restricted_because_it_names_folders(label):
    with pytest.raises(ServerPackError):
        serverpack.check_label(label)


# ---- the zip itself ------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["../evil.txt", "mods/../../evil.txt", "/etc/cron.d/x", "C:/x.txt"])
def test_unsafe_names_stop_everything_before_anything_is_written(tmp_path, name):
    live = tmp_path / "srv"
    live.mkdir()
    data = make_zip({"ok.txt": b"x"}, extra={name: b"bad"})
    with pytest.raises(ServerPackError):
        run_install(live, data, tmp_path)
    assert list(live.iterdir()) == [] and not (tmp_path / "evil.txt").exists()
    assert not (live / serverpack.STAGE).exists()


def test_a_backslash_in_a_name_is_refused():
    with pytest.raises(ServerPackError):
        serverpack._clean_name("mods\..\..\evil.txt")


def test_links_special_files_and_encrypted_members_are_refused(tmp_path):
    live = tmp_path / "srv"
    live.mkdir()
    with pytest.raises(ServerPackError, match="link or special"):
        run_install(live, make_zip({"ok.txt": b"x"}, symlink="mods/link"), tmp_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a.txt", "x")
    raw = bytearray(buf.getvalue())
    raw[raw.index(b"PK\x01\x02") + 8] |= 1                                        # mark the member encrypted
    with zipfile.ZipFile(io.BytesIO(bytes(raw))) as z, pytest.raises(ServerPackError, match="password"):
        serverpack.entries_of(z)


def test_a_zip_that_unpacks_far_bigger_than_it_claims_is_stopped(tmp_path):
    live = tmp_path / "srv"
    live.mkdir()
    data = make_zip({"a.bin": b"\0" * 5_000_000})
    with pytest.raises(ServerPackError, match="size limit"):
        run_install(live, data, tmp_path, max_unpacked=1_000_000)
    assert list(live.iterdir()) == []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        entries = serverpack.entries_of(z)
        with pytest.raises(ServerPackError, match="size limit"):
            serverpack.extract(z, entries, tmp_path / "stage", max_unpacked=1_000)


def test_file_count_and_empty_or_broken_zips(tmp_path):
    live = tmp_path / "srv"
    live.mkdir()
    with zipfile.ZipFile(io.BytesIO(make_zip({f"f{i}.txt": b"x" for i in range(20)}))) as z, pytest.raises(ServerPackError, match="more than"):
        serverpack.entries_of(z, max_files=10)
    junk = b"this is not a zip"
    with pytest.raises(ServerPackError, match="not a zip"):
        run_install(live, junk, tmp_path)
    empty = io.BytesIO()
    zipfile.ZipFile(empty, "w").close()
    with pytest.raises(ServerPackError, match="no files"):
        run_install(live, empty.getvalue(), tmp_path)


def test_one_wrapping_folder_is_looked_inside(tmp_path):
    live = tmp_path / "srv"
    live.mkdir()
    out = run_install(live, make_zip(PACK, wrap="GT_New_Horizons_2.8.0_Server_Java_17-25"), tmp_path)
    assert (live / "lwjgl3ify-forgePatches.jar").is_file() and (live / "mods" / "GregTech.jar").read_bytes() == b"new"
    assert not (live / "GT_New_Horizons_2.8.0_Server_Java_17-25").exists() and out["moved_aside"] == []


# ---- merging into a server that already has things -----------------------------------------
def test_an_update_keeps_the_world_and_lists_and_moves_old_mods_and_config_aside(tmp_path):
    live = tmp_path / "srv"
    for name, data in {"world/level.dat": b"MY-WORLD", "server.properties": b"motd=mine", "whitelist.json": b"[]",
                       "mods/Old.jar": b"old", "config/gt.cfg": b"my-config", "config/mine.cfg": b"x",
                       "lwjgl3ify-forgePatches.jar": b"old-launcher", "extras/keep.txt": b"keep", "logs/latest.log": b"log"}.items():
        (live / name).parent.mkdir(parents=True, exist_ok=True)
        (live / name).write_bytes(data)
    out = run_install(live, make_zip(PACK), tmp_path)
    assert (live / "world" / "level.dat").read_bytes() == b"MY-WORLD"              # the world is never replaced
    assert (live / "server.properties").read_bytes() == b"motd=mine"
    assert (live / "mods" / "GregTech.jar").read_bytes() == b"new" and not (live / "mods" / "Old.jar").exists()
    assert (live / "mods.before-2.8.0" / "Old.jar").read_bytes() == b"old"          # nothing deleted
    assert (live / "config.before-2.8.0" / "mine.cfg").read_bytes() == b"x"
    assert (live / "config" / "gt.cfg").read_bytes() == b"new-config"
    assert (live / "lwjgl3ify-forgePatches.jar").read_bytes() == b"jar"            # loose launcher files are replaced
    assert (live / "extras" / "keep.txt").read_bytes() == b"keep" and (live / "logs" / "latest.log").exists()
    assert {m["name"] for m in out["moved_aside"]} == {"mods", "config"}
    assert {"world", "server.properties"} <= set(out["kept"]) and "lwjgl3ify-forgePatches.jar" in out["replaced"]
    assert not (live / serverpack.STAGE).exists() and not (tmp_path / "work").exists()


def test_installing_the_same_version_twice_never_overwrites_an_earlier_aside(tmp_path):
    live = tmp_path / "srv"
    (live / "mods").mkdir(parents=True)
    (live / "mods" / "A.jar").write_bytes(b"1")
    data = make_zip(PACK)
    run_install(live, data, tmp_path)
    (live / "mods" / "Extra.jar").write_bytes(b"2")
    out = run_install(live, data, tmp_path)
    assert (live / "mods.before-2.8.0" / "A.jar").exists() and (live / "mods.before-2.8.0-2" / "Extra.jar").exists()
    assert {m["name"]: m["to"] for m in out["moved_aside"]}["mods"] == "mods.before-2.8.0-2"


def test_the_level_name_from_server_properties_is_preserved_too(tmp_path):
    live = tmp_path / "srv"
    (live / "Foundry").mkdir(parents=True)
    (live / "Foundry" / "level.dat").write_bytes(b"mine")
    (live / "server.properties").write_text("level-name=Foundry\n")
    run_install(live, make_zip({**PACK, "Foundry/level.dat": b"pack"}), tmp_path)
    assert (live / "Foundry" / "level.dat").read_bytes() == b"mine"


def test_a_failed_download_leaves_the_server_folder_exactly_as_it_was(tmp_path):
    live = tmp_path / "srv"
    (live / "mods").mkdir(parents=True)
    (live / "mods" / "A.jar").write_bytes(b"1")
    before = sorted(p.relative_to(live).as_posix() for p in live.rglob("*"))

    def boom(url, **kw):
        raise serverpack.requests.ConnectionError("no route")
    with pytest.raises(ServerPackError, match="Couldn't download"):
        run_install(live, b"x", tmp_path, get=boom)
    assert sorted(p.relative_to(live).as_posix() for p in live.rglob("*")) == before


# ---- suggestions from the unpacked pack ----------------------------------------------------
def test_the_launcher_the_pack_ships_is_suggested_only_where_nothing_valid_is_set(tmp_path):
    from mudhut.models import ServerSettings
    live = tmp_path / "srv"
    live.mkdir()
    (live / "lwjgl3ify-forgePatches.jar").write_bytes(b"j")
    (live / "java9args.txt").write_text("-Xss4m")
    base = dict(name="G", subdomain="g", data_path="/srv/g", type="CUSTOM", version="1.7.10", java="21", memory_gb=6)
    s = ServerSettings(**base, custom_jar="missing-launcher.jar")
    assert serverpack.suggested_settings(live, s) == {"custom_jar": "lwjgl3ify-forgePatches.jar",
                                                      "jvm_args": "-Dfml.readTimeout=180 @java9args.txt"}
    mine = ServerSettings(**{**base, "java": "17"}, custom_jar="lwjgl3ify-forgePatches.jar", jvm_args="-Dmine=1")
    assert serverpack.suggested_settings(live, mine) == {}
    (live / "lwjgl3ify-forgePatches.jar").unlink()
    assert serverpack.suggested_settings(live, s) == {}


# ---- through the HTTP routes and the job --------------------------------------------------
@pytest.fixture
def pack_net(monkeypatch):
    state = {"body": make_zip(PACK, wrap="GTNH"), "calls": []}
    monkeypatch.setattr(serverpack, "_resolve", PUBLIC)
    monkeypatch.setattr(serverpack.outbound, "get", lambda url, **kw: (state["calls"].append(url), FakeResponse(state["body"]))[1])
    return state


def custom_server(admin, sub="gtnh", **kw):
    return create(admin, sub, type="CUSTOM", version="1.7.10", java="21", custom_jar="missing-launcher.jar", memory_gb=6, **kw)


def test_the_route_installs_the_pack_suggests_settings_and_records_it(admin, pack_net):
    sid = custom_server(admin)
    live = admin.root / "gtnh"
    assert admin.c.get(f"/api/servers/{sid}/serverpack").json() == {"available": True, "reason": "", "last": None, "zips": [], "max_upload": serverpack.MAX_DOWNLOAD}
    body = {"url": URL, "sha256": sha(pack_net["body"]), "label": "2.8.0"}
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/serverpack", json=body).json()["id"])
    assert j["state"] == "ok", j
    assert (live / "mods" / "GregTech.jar").read_bytes() == b"new" and (live / "world" / "level.dat").read_bytes() == b"level"
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert s["custom_jar"] == "/data/lwjgl3ify-forgePatches.jar" and s["jvm_args"] == "-Dfml.readTimeout=180 @java9args.txt"
    rec = admin.c.get(f"/api/servers/{sid}/serverpack").json()["last"]
    assert rec["label"] == "2.8.0" and rec["sha256"] == body["sha256"] and rec["url"] == URL and "custom_jar" in rec["suggested"]
    assert "pending" in admin.c.get(f"/api/servers/{sid}").json() and admin.c.get(f"/api/servers/{sid}").json()["pending"]
    assert "server pack installed" in [h["action"] for h in admin.c.get(f"/api/servers/{sid}/history").json()]
    backups = admin.c.get(f"/api/servers/{sid}/backups").json()["backups"]
    assert any(b["kind"] == "pre-serverpack" for b in backups)                    # backed up first (the folder was not empty)


def test_the_route_checks_before_starting_anything(admin, pack_net):
    sid = custom_server(admin)
    good = {"url": URL, "sha256": sha(pack_net["body"]), "label": "2.8.0"}
    for patch in ({"url": "http://x.example.org/a.zip"}, {"sha256": "nope"}, {"label": "../x"}):
        r = admin.c.post(f"/api/servers/{sid}/serverpack", json={**good, **patch})
        assert r.status_code == 400, (patch, r.text)
    assert pack_net["calls"] == []                                                 # nothing was downloaded
    admin.dk.state[sid] = "running"
    r = admin.c.post(f"/api/servers/{sid}/serverpack", json=good)
    assert r.status_code == 409 and "Stop the server" in r.json()["detail"]
    other = create(admin, "plain")                                                  # an ordinary server
    assert admin.c.get(f"/api/servers/{other}/serverpack").json()["available"] is False
    r = admin.c.post(f"/api/servers/{other}/serverpack", json=good)
    assert r.status_code == 409 and "Custom server type" in r.json()["detail"]


def test_a_wrong_checksum_fails_the_job_and_changes_nothing(admin, pack_net):
    sid = custom_server(admin)
    live = admin.root / "gtnh"
    before = sorted(p.relative_to(live).as_posix() for p in live.rglob("*"))
    body = {"url": URL, "sha256": sha(b"other"), "label": "2.8.0"}
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/serverpack", json=body).json()["id"])
    assert j["state"] == "failed" and "Nothing was installed" in json.dumps(j)
    assert sorted(p.relative_to(live).as_posix() for p in live.rglob("*")) == before
    assert admin.c.get(f"/api/servers/{sid}/serverpack").json()["last"] is None


def test_the_pack_is_not_installed_if_the_server_starts_during_the_download(admin, pack_net, monkeypatch):
    sid = custom_server(admin)
    live = admin.root / "gtnh"
    before = sorted(p.relative_to(live).as_posix() for p in live.rglob("*"))
    body = {"url": URL, "sha256": sha(pack_net["body"]), "label": "2.8.0"}

    def start_then_serve(url, **kw):
        admin.dk.state[sid] = "running"                      # someone pressed Start mid-download
        return FakeResponse(pack_net["body"])
    monkeypatch.setattr(serverpack.outbound, "get", start_then_serve)
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/serverpack", json=body).json()["id"])
    assert j["state"] == "failed" and "was started while the pack was being prepared" in json.dumps(j)
    assert sorted(p.relative_to(live).as_posix() for p in live.rglob("*")) == before


def test_server_pack_tab_ui_smoke():
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node UI smoke runner is not installed")
    root = Path(__file__).resolve().parents[1]
    r = subprocess.run([node, str(root / "tests/serverpack_ui_smoke.cjs"), str(root / "mudhut/static/app.js")],
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stdout + r.stderr


# ---- review findings ----------------------------------------------------------------------
def test_a_zip_whose_only_folder_is_content_is_not_treated_as_a_wrapper(tmp_path):
    live = tmp_path / "srv"
    (live / "mods").mkdir(parents=True)
    (live / "mods" / "Old.jar").write_bytes(b"old")
    out = run_install(live, make_zip({"mods/New.jar": b"new"}), tmp_path)
    assert (live / "mods" / "New.jar").exists() and (live / "mods.before-2.8.0" / "Old.jar").exists()      # replaced, not mixed in
    assert [m["name"] for m in out["moved_aside"]] == ["mods"]


def test_duplicate_names_and_file_folder_clashes_are_refused_with_a_plain_message(tmp_path):
    live = tmp_path / "srv"
    live.mkdir()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("config", "a file")
        z.writestr("config/x.cfg", "inside")
    with pytest.raises(ServerPackError, match="both a file and a folder"):
        run_install(live, buf.getvalue(), tmp_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Mods/a.jar", "1")
        z.writestr("mods/a.jar", "2")
    with pytest.raises(ServerPackError, match="twice"):
        run_install(live, buf.getvalue(), tmp_path)
    assert list(live.iterdir()) == []


def test_a_failure_part_way_through_the_merge_puts_everything_back(tmp_path, monkeypatch):
    live = tmp_path / "srv"
    for name, data in {"mods/Old.jar": b"old", "config/c.cfg": b"cfg", "lwjgl3ify-forgePatches.jar": b"old-launcher",
                       "world/level.dat": b"w"}.items():
        (live / name).parent.mkdir(parents=True, exist_ok=True)
        (live / name).write_bytes(data)
    snapshot = {p.relative_to(live).as_posix(): p.read_bytes() for p in live.rglob("*") if p.is_file()}
    real, count = serverpack.os.replace, [0]

    def flaky(a, b):
        count[0] += 1
        if count[0] == 6:
            raise PermissionError(13, "Permission denied")
        return real(a, b)
    monkeypatch.setattr(serverpack.os, "replace", flaky)
    with pytest.raises(ServerPackError, match="put back as it was"):
        run_install(live, make_zip(PACK), tmp_path)
    monkeypatch.setattr(serverpack.os, "replace", real)
    assert {p.relative_to(live).as_posix(): p.read_bytes() for p in live.rglob("*") if p.is_file()} == snapshot
    assert not (live / serverpack.STAGE).exists() and not (live / (serverpack.STAGE + "-old")).exists()


def test_a_redirect_with_no_destination_is_named_as_such(tmp_path):
    with pytest.raises(ServerPackError, match="no destination"):
        serverpack.download(URL, tmp_path / "a.zip", progress=print, resolve=PUBLIC,
                            get=lambda u, **k: FakeResponse(b"", 302, {"Content-Length": "0"}))


def test_scripts_stay_runnable_even_when_the_zip_carries_no_unix_modes(tmp_path):
    live = tmp_path / "srv"
    live.mkdir()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("startserver.sh", "#!/bin/sh")            # no external_attr: a Windows-made zip
        z.writestr("readme.txt", "x")
    run_install(live, buf.getvalue(), tmp_path)
    if hasattr(serverpack.os, "getuid"):
        assert (live / "startserver.sh").stat().st_mode & 0o111 and not (live / "readme.txt").stat().st_mode & 0o111


@pytest.mark.parametrize("jar,expect", [("/data/./lwjgl3ify-forgePatches.jar", {}), ("https://example.org/x.jar", {}),
                                        ("/data/gone.jar", {"custom_jar": "lwjgl3ify-forgePatches.jar"})])
def test_a_jar_setting_that_points_somewhere_valid_is_never_overwritten(tmp_path, jar, expect):
    from mudhut.models import ServerSettings
    live = tmp_path / "srv"
    live.mkdir()
    (live / "lwjgl3ify-forgePatches.jar").write_bytes(b"j")
    s = ServerSettings(name="G", subdomain="g", data_path="/srv/g", type="CUSTOM", version="1.7.10", java="21", memory_gb=6,
                       custom_jar=jar, jvm_args="-Dmine=1")
    assert serverpack.suggested_settings(live, s) == expect


def test_set_aside_folders_are_not_part_of_later_backups():
    from mudhut import backups
    for top in ("mods.before-2.8.0", "config.before-2.8.0-2", ".mudhut-serverpack-stage"):
        assert backups._skip(top) and backups._skip(top + "/x/y.jar", keep_launcher=True)
    assert not backups._skip("mods") and not backups._skip("config/a.cfg")


def test_a_settings_problem_after_the_merge_does_not_hide_that_files_changed(admin, pack_net, monkeypatch):
    sid = custom_server(admin)
    from mudhut import serverpack_service
    monkeypatch.setattr(serverpack, "suggested_settings", lambda live, cur: (_ for _ in ()).throw(ValueError("odd")))
    body = {"url": URL, "sha256": sha(pack_net["body"]), "label": "2.8.0"}
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/serverpack", json=body).json()["id"])
    assert j["state"] == "ok" and "launcher settings could not be filled in" in j["message"]
    assert (admin.root / "gtnh" / "mods" / "GregTech.jar").exists()
    assert admin.c.get(f"/api/servers/{sid}/serverpack").json()["last"]["trouble"]


# ---- a zip dropped into the folder, or uploaded from the browser --------------------------------
def test_a_zip_already_in_the_server_folder_is_listed_and_can_be_installed(admin):
    sid = custom_server(admin)
    live = admin.root / "gtnh"
    (live / "GTNH_2.8.0_Server.zip").write_bytes(make_zip(PACK, wrap="GTNH"))
    (live / "notes.txt").write_text("x")
    st = admin.c.get(f"/api/servers/{sid}/serverpack").json()
    assert [z["name"] for z in st["zips"]] == ["GTNH_2.8.0_Server.zip"]
    for bad in ("notes.txt", "../x.zip", "missing.zip", "sub/x.zip"):
        r = admin.c.post(f"/api/servers/{sid}/serverpack/file", json={"name": bad, "label": "2.8.0"})
        assert r.status_code == 404, (bad, r.status_code)
    assert admin.c.post(f"/api/servers/{sid}/serverpack/file", json={"name": "GTNH_2.8.0_Server.zip", "label": "../x"}).status_code == 400
    j = wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/serverpack/file", json={"name": "GTNH_2.8.0_Server.zip", "label": "2.8.0"}).json()["id"])
    assert j["state"] == "ok", j
    assert (live / "mods" / "GregTech.jar").read_bytes() == b"new" and (live / "GTNH_2.8.0_Server.zip").exists()   # the admin's zip is left alone
    rec = admin.c.get(f"/api/servers/{sid}/serverpack").json()["last"]
    assert rec["file"] == "GTNH_2.8.0_Server.zip" and len(rec["sha256"]) == 64


def test_a_browser_upload_installs_and_is_cleaned_up(admin):
    sid = custom_server(admin)
    live = admin.root / "gtnh"
    data = make_zip(PACK, wrap="GTNH")
    url = f"/api/servers/{sid}/serverpack/upload"
    r = admin.c.post(url, params={"label": "2.8.0", "name": "../GT New Horizons <b>.zip"}, content=data)
    assert r.status_code == 200, r.text
    j = wait_job(admin.c, r.json()["id"])
    assert j["state"] == "ok", j
    assert (live / "mods" / "GregTech.jar").exists() and not (admin.cfg.data_dir / "serverpack" / sid).exists()
    rec = admin.c.get(f"/api/servers/{sid}/serverpack").json()["last"]
    assert rec["upload"] == "GT New Horizons b.zip" and rec["sha256"] == sha(data)       # the shown name is cleaned


def test_a_bad_upload_changes_nothing_and_leaves_no_file_behind(admin):
    sid = custom_server(admin)
    live = admin.root / "gtnh"
    before = sorted(p.relative_to(live).as_posix() for p in live.rglob("*"))
    url = f"/api/servers/{sid}/serverpack/upload"
    assert admin.c.post(url, params={"label": "../x"}, content=b"zip").status_code == 400
    assert admin.c.post(url, params={"label": "2.8.0"}, content=b"").status_code == 400
    j = wait_job(admin.c, admin.c.post(url, params={"label": "2.8.0"}, content=b"not a zip").json()["id"])
    assert j["state"] == "failed" and "not a zip" in json.dumps(j)
    admin.dk.state[sid] = "running"
    assert admin.c.post(url, params={"label": "2.8.0"}, content=make_zip(PACK)).status_code == 409
    assert sorted(p.relative_to(live).as_posix() for p in live.rglob("*")) == before
    assert not (admin.cfg.data_dir / "serverpack" / sid).exists()


def test_the_upload_size_limit_is_enforced_while_streaming(admin, monkeypatch):
    sid = custom_server(admin)
    monkeypatch.setattr(serverpack, "MAX_DOWNLOAD", 1000)
    r = admin.c.post(f"/api/servers/{sid}/serverpack/upload", params={"label": "2.8.0"}, content=b"x" * 5000)
    assert r.status_code == 413
    assert not (admin.cfg.data_dir / "serverpack" / sid / "upload.zip").exists()


def test_the_zip_install_helpers_work_on_a_local_file(tmp_path):
    live = tmp_path / "srv"
    live.mkdir()
    z = tmp_path / "pack.zip"
    z.write_bytes(make_zip(PACK))
    out = serverpack.install_file(live, z, label="2.8.0", work=tmp_path / "work", progress=lambda m: None)
    assert out["sha256"] == sha(z.read_bytes()) and (live / "mods" / "GregTech.jar").exists() and z.exists()
    with pytest.raises(ServerPackError):
        serverpack.install_file(live, z, label="bad label", work=tmp_path / "work", progress=lambda m: None)
    gone = tmp_path / "gone.zip"
    gone.write_bytes(make_zip(PACK))
    serverpack.install_file(live, gone, label="2.9.0", work=tmp_path / "work2", progress=lambda m: None, delete_archive=True)
    assert not gone.exists()


def test_switching_a_build_your_own_pack_server_to_custom_just_works(admin):
    sid = create(admin, "gtnh2", type="FORGE", loader_version="52.0.1", pack_source="custom")
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert s["pack_source"] == "custom"
    r = admin.c.put(f"/api/servers/{sid}", json={**s, "type": "CUSTOM", "version": "1.7.10", "java": "21",
                                                  "custom_jar": "lwjgl3ify-forgePatches.jar", "memory_gb": 6})
    assert r.status_code == 200, r.text
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert s["type"] == "CUSTOM" and s["pack_source"] == "none"
    assert admin.c.get(f"/api/servers/{sid}/serverpack").json()["available"] is True


def test_the_main_area_keeps_its_bottom_room_outside_the_padding_so_the_save_bar_can_stick():
    css = (Path(__file__).parent.parent / "mudhut" / "static" / "style.css").read_text(encoding="utf-8")
    main = next(l for l in css.splitlines() if l.startswith(".main {"))
    assert "padding: 24px 28px 0;" in main and ".main::after" in css
    assert "position: sticky; bottom: 0" in next(l for l in css.splitlines() if l.startswith(".form-actions"))
