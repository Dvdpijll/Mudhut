"""The CUSTOM server type: a server pack the admin unzipped into the server folder,
started by its own launcher jar (e.g. GregTech New Horizons: Minecraft 1.7.10 on Forge,
`lwjgl3ify-forgePatches.jar` + `@java9args.txt`, Java 17+).

Pure helpers only (strings in, strings out) so models.py, compose.py and main.py can share them.
Research and sources: docs/CUSTOM-SERVER-RESEARCH.md.
"""
import re
from pathlib import Path
from typing import Optional

JAVA_CHOICES = ("8", "11", "17", "21", "25")
DATA = "/data"

_JAR_NAME = re.compile(r"^[A-Za-z0-9._+\-]{1,100}\.jar$")
_JAR_PATH = re.compile(r"^/data/(?:[A-Za-z0-9._+\-]{1,100}/){0,4}[A-Za-z0-9._+\-]{1,100}\.jar$")
_JAR_URL = re.compile(r"^https://[A-Za-z0-9.\-]+(?::\d+)?/[A-Za-z0-9._+\-/%]{1,300}\.jar$")
_ARG = re.compile(r"^(?:-|@)[A-Za-z0-9_@=.:,/+%\-]*$")
MAX_ARGS_LEN = 1000

# The memory advice shown next to the setting lives in static/app.js (CUSTOM_MEMORY_HINT).
_HEAP = ("-xmx", "-xms", "-xmn", "-xx:maxram", "-xx:initialram", "-xx:maxheapsize", "-xx:initialheapsize", "-xx:minheapsize",
         "-xx:maxrampercentage", "-xx:initialrampercentage", "-xx:minrampercentage")


def is_heap_flag(tok: str) -> bool:
    return tok.lower().startswith(_HEAP)


def normalise_jar(jar: str) -> str:
    """The launcher as the image wants it: a /data path or an https URL. A bare file name means 'in the server folder'."""
    jar = (jar or "").strip()
    if not jar:
        raise ValueError("Custom server: say which jar to run, e.g. lwjgl3ify-forgePatches.jar")
    if _JAR_NAME.match(jar) and ".." not in jar:
        return f"{DATA}/{jar}"
    if _JAR_PATH.match(jar) and ".." not in jar:
        return jar
    if _JAR_URL.match(jar):
        return jar
    raise ValueError("Custom server jar: a file name in the server folder (like lwjgl3ify-forgePatches.jar), "
                     "a path starting /data/, or an https:// link ending .jar")


def check_jvm_args(text: str) -> str:
    """Validate the extra Java arguments; returns them tidied (single spaces)."""
    text = (text or "").strip()
    if len(text) > MAX_ARGS_LEN:
        raise ValueError("Java arguments are too long")
    out = []
    for tok in text.split():
        if not _ARG.match(tok) or ".." in tok:
            raise ValueError(f"Java argument '{tok[:40]}': start with - (an option) or @ (an arguments file); "
                             "letters, numbers and . : , / = + % _ - only, no quotes or spaces")
        low = tok.lower()
        if is_heap_flag(tok):
            raise ValueError(f"{tok}: leave the heap size to the Memory setting")
        if low in ("-jar", "-cp", "-classpath") or low.startswith("--class-path"):
            raise ValueError(f"{tok}: Mudhut chooses the jar to run - use the 'Jar to run' setting")
        out.append(tok)
    return " ".join(out)


def split_jvm_args(text: str) -> tuple[str, str]:
    """(JVM_OPTS, JVM_XX_OPTS): the image wants -XX flags in their own variable."""
    toks = (text or "").split()
    return " ".join(t for t in toks if not t.startswith("-XX")), " ".join(t for t in toks if t.startswith("-XX"))


def mc_minor(version: str) -> Optional[int]:
    """The 'N' in 1.N[.x]; None for a snapshot, 26.x or anything unrecognised."""
    m = re.fullmatch(r"1\.(\d+)(?:\.\d+)?", (version or "").strip())
    return int(m[1]) if m else None


def launcher_problem(data_path: str, jar: str, jvm_args: str) -> Optional[str]:
    """Plain-words reason the server cannot start yet (missing launcher or arguments file), else None.
    URLs are not checked: the image downloads them."""
    try:
        target = normalise_jar(jar)
    except ValueError as e:
        return str(e)
    root = Path(data_path)
    if target.startswith(DATA + "/") and not (root / target[len(DATA) + 1:]).is_file():
        try:
            zips = sorted(p.name for p in root.glob("*.zip") if p.is_file())
        except OSError:
            zips = []
        if zips:      # the usual case: the pack was copied in but not unpacked yet - the Server pack tab does that safely
            return (f"The jar '{target[len(DATA) + 1:]}' isn't in the server folder yet, but {zips[0]} is. Open the "
                    "Server pack tab and press Install next to it: it unpacks the pack, keeps your whitelist, ops and world, "
                    "and fills in the launcher settings.")
        return (f"The jar '{target[len(DATA) + 1:]}' is not in the server folder. Install the server pack from the "
                f"Server pack tab (a download link or an upload), or unzip it into {data_path} yourself.")
    for tok in jvm_args.split():
        if tok.startswith("@"):
            name = tok[1:]
            rel = name[len(DATA) + 1:] if name.startswith(DATA + "/") else name
            if not rel.startswith("/") and not (root / rel).is_file():
                return f"The arguments file '{rel}' is not in the server folder. It ships inside the server pack."
    return None


def unsupported(server_type: str, version: str) -> dict[str, str]:
    """feature -> why it cannot work. Empty = nothing is hidden. Only the CUSTOM type is judged here."""
    if server_type != "CUSTOM":
        return {}
    old = "Custom servers usually run old Minecraft versions, which these tools do not support."
    return {
        "chunky": "World building uses Chunky, which Mudhut can only install for Paper and the Fabric/Quilt/NeoForge/Forge "
                  "types. " + old,
        "live_map": "Live maps need a modern Minecraft world. " + old,
        "updates": "There is no loader or mod list for Mudhut to update; replace the server pack yourself.",
        "dimensions": "Player position tracking needs Minecraft 1.13 or newer.",
    }
