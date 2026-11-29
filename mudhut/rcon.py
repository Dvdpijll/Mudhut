"""Minimal Source RCON client (the protocol Minecraft servers speak)."""
import re
import socket
import struct

LOGIN, COMMAND, RESPONSE = 3, 2, 0


class RconError(Exception):
    pass


def _send(sock: socket.socket, req_id: int, kind: int, body: str) -> None:
    payload = struct.pack("<ii", req_id, kind) + body.encode("utf-8") + b"\x00\x00"
    sock.sendall(struct.pack("<i", len(payload)) + payload)


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise RconError("connection closed")
        buf += chunk
    return buf


def _recv(sock: socket.socket) -> tuple[int, int, str]:
    (length,) = struct.unpack("<i", _recv_exact(sock, 4))
    if not 10 <= length <= 1 << 20:
        raise RconError("bad packet length")
    data = _recv_exact(sock, length)
    req_id, kind = struct.unpack("<ii", data[:8])
    return req_id, kind, data[8:-2].decode("utf-8", errors="replace")


def command(host: str, port: int, password: str, cmd: str, timeout: float = 5.0) -> str:
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            _send(sock, 1, LOGIN, password)
            for _ in range(8):
                req_id, kind, _ = _recv(sock)
                if req_id == -1:
                    raise RconError("RCON password rejected")
                if req_id == 1 and kind == COMMAND:
                    break
            else:
                raise RconError("RCON authentication response missing")
            _send(sock, 2, COMMAND, cmd)
            for _ in range(8):
                req_id, kind, body = _recv(sock)
                if req_id == 2 and kind == RESPONSE:
                    return strip_colours(body)
            raise RconError("RCON command response missing")
    except OSError as e:
        raise RconError(str(e)) from e


def strip_colours(text: str) -> str:
    return re.sub(r"§.", "", text)


# 1.13+: "There are 1 of a max of 20 players online: Bob"   1.14-1.16: "... of a max 20 ..."
# 1.7-1.12: "There are 1/20 players online:" then the names on the next line.
_LIST_RE = re.compile(r"There are (\d+)(?:\s+of a max(?: of)?\s+|\s*/\s*)(\d+) players online:?\s*(.*)", re.S)


def parse_list(text: str) -> dict:
    """Parse the reply to `list`."""
    m = _LIST_RE.search(text)
    if not m:
        return {"online": None, "max": None, "players": []}
    # 1.13+ puts the names on the same line; 1.7-1.12 on the next. Only that one line is names.
    first = next((ln for ln in m.group(3).splitlines() if ln.strip()), "")
    names = [n.strip() for n in first.split(",") if n.strip()]
    return {"online": int(m.group(1)), "max": int(m.group(2)), "players": names}


# Replies to save-off / save-on / save-all, modern first, then 1.12 and older.
def saving_disabled(reply: str) -> bool:
    low = (reply or "").lower()
    return any(p in low for p in ("saving is now disabled", "already turned off", "turned off world auto-saving"))


def saving_enabled(reply: str) -> bool:
    low = (reply or "").lower()
    return any(p in low for p in ("saving is now enabled", "already turned on", "turned on world auto-saving"))


def world_saved(reply: str) -> bool:
    low = (reply or "").lower()
    return "saved the game" in low or "saved the world" in low
