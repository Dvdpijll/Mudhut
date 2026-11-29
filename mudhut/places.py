"""Places: named spots players save on a server ("Dave's base", "Nether hub"), listed on the player page and
pinned on the live map.

Works on every server Mudhut runs, whatever the version or loader:

* "Where I'm standing" first asks the server (``data get entity``, Minecraft 1.13 and later). Older servers
  don't have that command, so Mudhut saves the world and reads the player's own save file instead, which every
  version since 1.7.6 writes (``<world>/playerdata/<uuid>.dat``, ``<world>/players/data/<uuid>.dat`` on 26.x).
* The map pins are added to BlueMap's ``live/markers.json`` as Mudhut serves it, so they need no BlueMap
  config and no re-render, and they show at once.
"""
import gzip
import html
import json
import re
import struct
from pathlib import Path
from typing import Optional

NAME_MAX = 40
NOTE_MAX = 200
COORD_MAX = 30_000_000          # the world border's furthest reach
SET_ID = "mudhut-places"

# Dimension ids as players see them; old worlds store a number instead of a name.
DIMS = {"minecraft:overworld": "Overworld", "minecraft:the_nether": "Nether", "minecraft:the_end": "End"}
OLD_DIMS = {0: "minecraft:overworld", -1: "minecraft:the_nether", 1: "minecraft:the_end"}
DIM_RE = re.compile(r"^[a-z0-9_.-]{1,64}:[a-z0-9_./-]{1,64}$")


def dim_id(value) -> Optional[str]:
    """'minecraft:the_nether' from a save file, a command reply or a form (also 'nether', -1)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return OLD_DIMS.get(value, f"modded:dim{value}" if -10**6 < value < 10**6 else None)
    if not isinstance(value, str):
        return None
    v = value.strip().strip('"').lower()
    short = {"overworld": "minecraft:overworld", "nether": "minecraft:the_nether", "the_nether": "minecraft:the_nether",
             "end": "minecraft:the_end", "the_end": "minecraft:the_end"}
    if v in short:
        return short[v]
    if re.fullmatch(r"-?\d{1,6}", v):
        return dim_id(int(v))
    return v if DIM_RE.fullmatch(v) else None


def dim_label(dim: str) -> str:
    if dim in DIMS:
        return DIMS[dim]
    tail = dim.split(":", 1)[-1].replace("_", " ").replace("/", " ")
    return tail[:1].upper() + tail[1:]


def clean_name(text: str, limit: int = NAME_MAX) -> str:
    """One line of plain text: no control characters or Minecraft colour codes."""
    text = re.sub(r"§.?", "", str(text or ""))
    text = "".join(ch for ch in text if ch.isprintable())
    return re.sub(r"\s+", " ", text).strip()[:limit]


def check_coords(x: float, y: float, z: float) -> tuple[int, int, int]:
    vals = []
    for v in (x, y, z):
        if not isinstance(v, (int, float)) or v != v or abs(v) > COORD_MAX:   # v != v: NaN
            raise ValueError("Those coordinates are outside the world")
        vals.append(int(v // 1))
    if not -2048 <= vals[1] <= 2048:
        raise ValueError("The height (Y) must be between -2048 and 2048")
    return vals[0], vals[1], vals[2]


# ---- reading a position ------------------------------------------------------------------------------------
_POS_RE = re.compile(r"\[\s*(-?[\d.]+)d?\s*,\s*(-?[\d.]+)d?\s*,\s*(-?[\d.]+)d?\s*\]")


def parse_pos_reply(reply: str) -> Optional[tuple[float, float, float]]:
    """'Steve has the following entity data: [12.5d, 64.0d, -30.2d]' -> (12.5, 64.0, -30.2)."""
    if not reply or "following entity data" not in reply:
        return None
    m = _POS_RE.search(reply)
    return (float(m[1]), float(m[2]), float(m[3])) if m else None


def parse_dim_reply(reply: str) -> Optional[str]:
    if not reply or "following entity data" not in reply:
        return None
    return dim_id(reply.rsplit(":", 1)[-1] if '"' not in reply else reply.split('"')[1])


def read_nbt(raw: bytes):
    """A whole NBT file (gzipped or not) as Python values. Small and strict: only for player save files."""
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    buf = memoryview(raw)

    def payload(tag: int, pos: int, depth: int):
        if depth > 64:
            raise ValueError("NBT nested too deep")
        if tag == 1:
            return struct.unpack_from(">b", buf, pos)[0], pos + 1
        if tag == 2:
            return struct.unpack_from(">h", buf, pos)[0], pos + 2
        if tag == 3:
            return struct.unpack_from(">i", buf, pos)[0], pos + 4
        if tag == 4:
            return struct.unpack_from(">q", buf, pos)[0], pos + 8
        if tag == 5:
            return struct.unpack_from(">f", buf, pos)[0], pos + 4
        if tag == 6:
            return struct.unpack_from(">d", buf, pos)[0], pos + 8
        if tag in (7, 11, 12):
            (n,) = struct.unpack_from(">i", buf, pos)
            size = {7: 1, 11: 4, 12: 8}[tag]
            if n < 0 or pos + 4 + n * size > len(buf):
                raise ValueError("bad NBT array")
            return None, pos + 4 + n * size          # never needed here
        if tag == 8:
            (n,) = struct.unpack_from(">H", buf, pos)
            return bytes(buf[pos + 2:pos + 2 + n]).decode("utf-8", "replace"), pos + 2 + n
        if tag == 9:
            inner, n = struct.unpack_from(">bi", buf, pos)
            pos += 5
            out = []
            for _ in range(max(n, 0)):
                v, pos = payload(inner, pos, depth + 1)
                out.append(v)
            return out, pos
        if tag == 10:
            out = {}
            while True:
                t = buf[pos]
                pos += 1
                if t == 0:
                    return out, pos
                name, pos = payload(8, pos, depth + 1)
                out[name], pos = payload(t, pos, depth + 1)
        raise ValueError(f"bad NBT tag {tag}")

    if not buf or buf[0] != 10:
        raise ValueError("not an NBT compound")
    (n,) = struct.unpack_from(">H", buf, 1)
    value, _ = payload(10, 3 + n, 0)
    return value


def level_name(data_path: str) -> str:
    try:
        for line in (Path(data_path) / "server.properties").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("level-name="):
                name = line.split("=", 1)[1].strip()
                if name and "/" not in name and "\\" not in name and name not in (".", ".."):
                    return name
    except OSError:
        pass
    return "world"


def uuid_for(data_path: str, mc_name: str, fallback: str = "") -> str:
    """The UUID this server knows the player by: usercache.json first (right for offline-mode servers too)."""
    for f in (Path(data_path) / "usercache.json", Path(data_path) / level_name(data_path) / "usercache.json"):
        try:
            for e in json.loads(f.read_text(encoding="utf-8")):
                if isinstance(e, dict) and str(e.get("name", "")).lower() == mc_name.lower():
                    return str(e.get("uuid", ""))
        except (OSError, ValueError, TypeError):
            continue
    return fallback


def _dashed(uuid: str) -> str:
    u = uuid.replace("-", "").lower()
    return f"{u[:8]}-{u[8:12]}-{u[12:16]}-{u[16:20]}-{u[20:]}" if re.fullmatch(r"[0-9a-f]{32}", u) else ""


def save_file(data_path: str, uuid: str) -> Optional[Path]:
    u = _dashed(uuid)
    if not u:
        return None
    world = Path(data_path) / level_name(data_path)
    for folder in (world / "players" / "data", world / "playerdata"):
        f = folder / f"{u}.dat"
        try:
            if f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(Path(data_path).resolve()):
                return f
        except OSError:
            continue
    return None


def position_from_file(f: Path) -> Optional[dict]:
    """{'x','y','z','dim','saved_at'} from a player save file, or None if it can't be read."""
    try:
        if f.stat().st_size > 8 * 1024 * 1024:
            return None
        doc = read_nbt(f.read_bytes())
        pos = doc.get("Pos")
        if not (isinstance(pos, list) and len(pos) == 3 and all(isinstance(v, (int, float)) for v in pos)):
            return None
        dim = dim_id(doc.get("Dimension", doc.get("dimension", 0)))
        return {"x": pos[0], "y": pos[1], "z": pos[2], "dim": dim or "minecraft:overworld", "saved_at": f.stat().st_mtime}
    except (OSError, ValueError, EOFError, struct.error, IndexError, TypeError, AttributeError):
        return None


# ---- the map --------------------------------------------------------------------------------------------
def map_dimension(map_id: str, conf_text: str = "") -> str:
    """Which dimension a BlueMap map shows: from its config if there is one, else from its id."""
    m = re.search(r'^\s*dimension\s*:\s*"?([a-z0-9_.:/-]+)"?', conf_text or "", re.M)
    if m and dim_id(m[1]):
        return dim_id(m[1])
    mid = map_id.lower()
    if "nether" in mid:
        return "minecraft:the_nether"
    if mid.endswith("end") or "the_end" in mid:
        return "minecraft:the_end"
    return "minecraft:overworld"


def markers(places: list[dict], dim: str) -> dict:
    """A BlueMap marker set holding the shared places in one dimension. Label and detail are HTML to the
    viewer, so everything a player typed is escaped."""
    out = {}
    for p in places:
        if p["dim"] != dim:
            continue
        name, who = html.escape(p["name"]), html.escape(p["owner"])
        note = f"<br><small>{html.escape(p['note'])}</small>" if p.get("note") else ""
        out[f"place-{p['id']}"] = {
            "type": "poi", "label": p["name"], "detail": f"<b>{name}</b><br><small>{who} · {p['x']} {p['y']} {p['z']}</small>{note}",
            "position": {"x": p["x"] + 0.5, "y": p["y"] + 1, "z": p["z"] + 0.5}, "icon": "assets/poi.svg",
            "anchor": {"x": 25, "y": 45}, "sorting": 0, "listed": True, "classes": [],
            "minDistance": 0, "maxDistance": 10_000_000}
    return {"label": "Places", "toggleable": True, "defaultHidden": False, "sorting": 50, "markers": out}


def merge_markers(base: bytes, places: list[dict], dim: str) -> bytes:
    """BlueMap's own markers.json with the places set added (any set of the same id is replaced)."""
    try:
        doc = json.loads(base or b"{}")
    except ValueError:
        doc = {}
    if not isinstance(doc, dict):
        doc = {}
    doc.pop(SET_ID, None)
    mine = markers(places, dim)
    if mine["markers"]:
        doc[SET_ID] = mine
    return json.dumps(doc).encode("utf-8")
