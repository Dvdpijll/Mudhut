import json
import socket
import struct
import threading

import pytest

from mudhut import importer, rcon


def fake_rcon_server(password):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def recv(conn):
        (n,) = struct.unpack("<i", conn.recv(4))
        data = b""
        while len(data) < n:
            data += conn.recv(n - len(data))
        rid, kind = struct.unpack("<ii", data[:8])
        return rid, kind, data[8:-2].decode()

    def send(conn, rid, kind, body):
        p = struct.pack("<ii", rid, kind) + body.encode() + b"\x00\x00"
        conn.sendall(struct.pack("<i", len(p)) + p)

    def run():
        conn, _ = srv.accept()
        with conn:
            rid, _, pw = recv(conn)
            send(conn, rid if pw == password else -1, 2, "")
            if pw != password:
                return
            rid, _, cmd = recv(conn)
            send(conn, rid, 0, "§6There are 2 of a max of 5 players online: Alex, Steve" if cmd == "list" else "")

    threading.Thread(target=run, daemon=True).start()
    return srv.getsockname()[1]


def test_rcon_roundtrip_and_colour_strip():
    port = fake_rcon_server("secret")
    reply = rcon.command("127.0.0.1", port, "secret", "list")
    assert reply == "There are 2 of a max of 5 players online: Alex, Steve"
    assert rcon.parse_list(reply) == {"online": 2, "max": 5, "players": ["Alex", "Steve"]}


def test_rcon_bad_password():
    port = fake_rcon_server("secret")
    with pytest.raises(rcon.RconError):
        rcon.command("127.0.0.1", port, "wrong", "list")


def test_rcon_unreachable():
    with pytest.raises(rcon.RconError):
        rcon.command("127.0.0.1", 1, "x", "list", timeout=0.5)


def test_parse_list_nobody():
    assert rcon.parse_list("There are 0 of a max of 20 players online: ") == {"online": 0, "max": 20, "players": []}


def test_inspect_existing_server(tmp_path):
    (tmp_path / "server.properties").write_text(
        "motd=Vanilla Mudhut\\: welcome\ngamemode=creative\ndifficulty=hard\npvp=false\n"
        "view-distance=16\nmax-players=5\nwhite-list=true\nlevel-name=mudhut\n")
    (tmp_path / "mudhut").mkdir()
    (tmp_path / "fabric-server-mc.1.21.10-loader.0.18.5.jar").write_text("")
    (tmp_path / "whitelist.json").write_text(json.dumps([{"uuid": "u1", "name": "Dave"}]))
    (tmp_path / "ops.json").write_text(json.dumps([{"uuid": "u1", "name": "Dave", "level": 4}]))
    r = importer.inspect(str(tmp_path))
    s = r["settings"]
    assert s["type"] == "FABRIC" and s["gamemode"] == "creative" and s["difficulty"] == "hard"
    assert s["pvp"] is False and s["view_distance"] == 16 and s["max_players"] == 5
    assert s["motd"] == "Vanilla Mudhut: welcome"
    assert s["extra_env"] == {"LEVEL": "mudhut"}
    assert r["has_world"] and r["whitelist"] == [{"uuid": "u1", "name": "Dave"}] and len(r["ops"]) == 1


def test_inspect_missing_folder(tmp_path):
    with pytest.raises(FileNotFoundError):
        importer.inspect(str(tmp_path / "nope"))


def test_properties_java_escapes(tmp_path):
    # As Minecraft writes it: colour codes as §, ':' escaped, a literal backslash doubled.
    (tmp_path / "server.properties").write_text(
        r"motd=§6Gold §lBold\: yes\\no" + "\n", encoding="utf-8")
    assert importer.inspect(str(tmp_path))["settings"]["motd"] == "§6Gold §lBold: yes\\no"


def test_unescape_newline_tab():
    assert importer.unescape(r"a\nb\tc\=d") == "a\nb\tc=d"


def _level_dat(path, version_name):
    """A minimal real level.dat: gzip(NBT {"": {Data: {Version: {Id: int, Name: str}, LevelName: str}}})."""
    import gzip

    def name(n):
        b = n.encode()
        return struct.pack(">H", len(b)) + b

    def string(n, v):
        return b"\x08" + name(n) + name(v)

    version = b"\x0a" + name("Version") + b"\x03" + name("Id") + struct.pack(">i", 3955) + string("Name", version_name) + b"\x00"
    data = b"\x0a" + name("Data") + b"\x01" + name("hardcore") + b"\x00" + \
        b"\x09" + name("ServerBrands") + b"\x08" + struct.pack(">i", 1) + name("vanilla") + \
        b"\x0c" + name("Seeds") + struct.pack(">i", 1) + b"\x00" * 8 + version + string("LevelName", "world") + b"\x00"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(b"\x0a" + name("") + data + b"\x00"))


def test_import_reads_the_worlds_version(tmp_path):
    _level_dat(tmp_path / "world" / "level.dat", "1.20.1")
    r = importer.inspect(str(tmp_path))
    assert r["settings"]["version"] == "1.20.1" and r["world_version"] == "1.20.1"


def test_import_unknown_version_is_blank_not_latest(tmp_path):
    (tmp_path / "world").mkdir()
    (tmp_path / "world" / "level.dat").write_bytes(b"not gzip")
    r = importer.inspect(str(tmp_path))
    assert r["settings"]["version"] == "" and r["world_version"] is None
