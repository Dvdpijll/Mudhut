"""Server health: read what a server has logged since the last look, turn it into
events, and turn recent events into concrete recommendations.

Pure functions only (text in, dicts out) so every rule is unit-tested; main.py
does the Docker/file reading and storage.
"""
import datetime as dt
import re
from pathlib import Path
from typing import Optional

# How long after a start to ignore "Can't keep up!" - world loading and the
# first chunk generation always lag, and that's not worth an alert.
STARTUP_GRACE = 180  # seconds

# 1.8+: "Running 2000ms or 40 ticks behind"   1.7: "Running 2000ms behind, skipping 40 tick(s)"
LAG_RE = re.compile(r"Can't keep up!.*?Running (\d+)ms (?:or (\d+) ticks? behind|behind, skipping (\d+) ticks?)")
WATCHDOG_RE = re.compile(r"A single server tick took ([\d.]+) seconds")
OOM_RE = re.compile(r"java\.lang\.OutOfMemoryError(?::\s*([^\r\n]*))?")
# The runtime is too OLD for the server/mods: "compiled by a more recent version ... class file version 65.0"
NEEDS_NEWER_RE = re.compile(r"class file version (\d+)\.\d+\), this version of the Java Runtime only "
                            r"recognizes class file versions up to (\d+)")
# The runtime is too NEW for an old loader (ASM can't read it).
TOO_NEW_RE = re.compile(r"Unsupported class file major version (\d+)")
DEPS_RE = re.compile(r"(Missing or unsupported mandatory dependencies|Missing mandatory dependencies|"
                     r"Incompatible mods? found|Mod resolution failed|requires .{1,120}? which is missing|"
                     r"Mod .{1,80}? requires )", re.I)
LOADER_TOO_OLD_RE = re.compile(r"requires (?:version )?\S+ or later of (?:mod )?'?(?:Fabric Loader|Quilt Loader|NeoForge|Forge)\b|"
                               r"requires .{0,40}\b(?:fabricloader|quilt_loader|neoforge|forge)\b.{0,40}(?:>=|or later)", re.I)
TICK_LOOP_RE = re.compile(r"Encountered an unexpected exception|Exception in server tick loop")
ERROR_RE = re.compile(r"[/ ]ERROR\]:?\s*(?:\[[^\]]*\]:?\s*)?(.*)")
# Lines that name the mod behind a failure (Forge/NeoForge and Fabric/Quilt wording).
CULPRIT_RES = (
    re.compile(r"Failed to create mod instance\. ModID: ([A-Za-z0-9_.-]+)"),
    re.compile(r"Mixin apply for mod ([A-Za-z0-9_.-]+) failed"),
    re.compile(r"Could not execute entrypoint stage '[^']*' due to errors, provided by '([A-Za-z0-9_.-]+)'"),
    re.compile(r"Exception caught from mod '?([A-Za-z0-9_.-]+)'?"),
)
TS_RE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?Z\s?")

# Server-side performance mods worth suggesting per loader (jar name fragment -> label).
PERF_MODS = {
    "FABRIC": [("lithium", "Lithium", "https://modrinth.com/mod/lithium"),
               ("ferritecore", "FerriteCore", "https://modrinth.com/mod/ferrite-core")],
    "QUILT": [("lithium", "Lithium", "https://modrinth.com/mod/lithium"),
              ("ferritecore", "FerriteCore", "https://modrinth.com/mod/ferrite-core")],
    "NEOFORGE": [("modernfix", "ModernFix", "https://modrinth.com/mod/modernfix"),
                 ("ferritecore", "FerriteCore", "https://modrinth.com/mod/ferrite-core")],
    "FORGE": [("modernfix", "ModernFix", "https://modrinth.com/mod/modernfix"),
              ("ferritecore", "FerriteCore", "https://modrinth.com/mod/ferrite-core")],
}
SPARK = ("spark", "spark", "https://spark.lucko.me/download")


def _ts(line: str) -> tuple[Optional[float], str]:
    """Split Docker's timestamp prefix (logs fetched with timestamps=True) off a line."""
    m = TS_RE.match(line)
    if not m:
        return None, line
    t = dt.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()
    return t, line[m.end():]


def _norm(msg: str) -> str:
    """Group repeated errors: numbers, coordinates and ids differ, the message doesn't."""
    msg = re.sub(r"\b[0-9a-f]{8}-[0-9a-f-]{27}\b", "<id>", msg)
    msg = re.sub(r"-?\d+(\.\d+)?", "#", msg)
    return msg.strip()[:160]


def analyze_logs(text: str, started_at: Optional[float] = None) -> dict:
    """Everything worth knowing in a slice of server log."""
    out: dict = {"lag": {"count": 0, "ticks": 0, "max_ms": 0, "large_count": 0}, "watchdog": [], "oom": [],
                 "java_needs": None, "java_too_new": None, "deps": [], "mods": [], "tick_crash": False,
                 "errors": {"count": 0, "top": []}}
    errors: dict[str, int] = {}
    for raw in text.splitlines():
        at, line = _ts(raw)
        m = LAG_RE.search(line)
        if m:
            if started_at and at and at - started_at < STARTUP_GRACE:
                continue
            lag = out["lag"]
            lag["count"] += 1
            lag["ticks"] += int(m.group(2) or m.group(3))
            lag["max_ms"] = max(lag["max_ms"], int(m.group(1)))
            lag["large_count"] += int(int(m.group(1)) > 10000)
            continue
        m = WATCHDOG_RE.search(line)
        if m:
            out["watchdog"].append(float(m.group(1)))
            continue
        m = OOM_RE.search(line)
        if m:
            out["oom"].append((m.group(1) or "").strip() or "heap")
            continue
        m = NEEDS_NEWER_RE.search(line)
        if m:
            out["java_needs"] = int(m.group(1)) - 44   # class file 65 = Java 21
            continue
        m = TOO_NEW_RE.search(line)
        if m:
            out["java_too_new"] = int(m.group(1)) - 44
            continue
        for rx in CULPRIT_RES:
            c = rx.search(line)
            if c and c.group(1) not in out["mods"] and len(out["mods"]) < 5:
                out["mods"].append(c.group(1))
        if TICK_LOOP_RE.search(line):
            out["tick_crash"] = True
        if DEPS_RE.search(line) and len(out["deps"]) < 8:
            out["deps"].append(line.strip()[:300])
            continue
        m = ERROR_RE.search(line)
        if m:
            out["errors"]["count"] += 1
            key = _norm(m.group(1))
            if key:
                errors[key] = errors.get(key, 0) + 1
    out["errors"]["top"] = sorted(errors.items(), key=lambda kv: -kv[1])[:3]
    return out


def read_crash_report(path: Path) -> dict:
    """Description, cause and (Forge/NeoForge) suspected mods from a crash report."""
    info = {"file": path.name, "description": "", "cause": "", "suspected": []}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return info
    for i, line in enumerate(lines[:400]):
        s = line.strip()
        if s.startswith("Description:") and not info["description"]:
            info["description"] = s.split(":", 1)[1].strip()[:200]
            # the exception is the first non-blank line after the description
            for nxt in lines[i + 1:i + 6]:
                if nxt.strip():
                    info["cause"] = nxt.strip()[:300]
                    break
        elif s.startswith("Suspected Mod"):
            rest = s.split(":", 1)[1].strip() if ":" in s else ""
            if rest and rest.upper() != "NONE":
                info["suspected"].append(rest[:120])
            for nxt in lines[i + 1:i + 6]:
                n = nxt.strip()
                if not n or n.startswith(("Stacktrace", "--", "at ")):
                    break
                if n.upper() != "NONE":
                    info["suspected"].append(n[:120])
    return info


def new_crash_reports(data_path: str, since: float) -> list[dict]:
    folder = Path(data_path) / "crash-reports"
    if not folder.is_dir():
        return []
    found = [p for p in folder.glob("crash-*.txt") if p.stat().st_mtime > since]
    return [read_crash_report(p) for p in sorted(found, key=lambda p: p.stat().st_mtime)[-3:]]


def events_from(findings: dict, crashes: list[dict], stop: Optional[dict] = None) -> list[dict]:
    """[{kind, severity, title, detail}] - severity: info | warn | bad."""
    ev = []
    lag = findings["lag"]
    if lag["count"]:
        sev = "bad" if lag["ticks"] >= 1200 else "warn" if lag["ticks"] >= 100 or lag["count"] >= 5 else "info"
        ev.append({"kind": "lag", "severity": sev,
                   "title": f"Fell behind {lag['count']}× ({lag['ticks']} ticks behind, worst {lag['max_ms'] / 1000:.1f} s)",
                   "detail": lag})
    for secs in findings["watchdog"][:1]:
        ev.append({"kind": "watchdog", "severity": "bad", "title": f"Froze: one tick took {secs:.0f} s",
                   "detail": {"seconds": secs}})
    if findings["oom"]:
        ev.append({"kind": "oom", "severity": "bad", "title": "Ran out of memory (Java OutOfMemoryError)",
                   "detail": {"what": findings["oom"][0]}})
    if findings["java_needs"]:
        ev.append({"kind": "java", "severity": "bad",
                   "title": f"Needs Java {findings['java_needs']} or newer",
                   "detail": {"needs": findings["java_needs"]}})
    if findings["java_too_new"]:
        ev.append({"kind": "java", "severity": "bad",
                   "title": f"Java {findings['java_too_new']} is too new for this loader",
                   "detail": {"too_new": findings["java_too_new"]}})
    if findings["deps"]:
        ev.append({"kind": "deps", "severity": "bad", "title": "Mods are missing or incompatible",
                   "detail": {"lines": findings["deps"]}})
    if findings.get("mods"):
        names = ", ".join(findings["mods"])
        ev.append({"kind": "mod", "severity": "bad", "title": f"A mod is failing: {names}",
                   "detail": {"mods": findings["mods"]}})
    for c in crashes:
        who = f" - suspected: {', '.join(c['suspected'][:3])}" if c["suspected"] else ""
        ev.append({"kind": "crash", "severity": "bad",
                   "title": f"Crashed: {c['description'] or 'see crash report'}{who}", "detail": c})
    if findings["tick_crash"] and not crashes:
        ev.append({"kind": "crash", "severity": "bad", "title": "Crashed in the server tick loop",
                   "detail": {}})
    errs = findings["errors"]
    if errs["count"] >= 20:
        ev.append({"kind": "errors", "severity": "warn" if errs["count"] >= 200 else "info",
                   "title": f"{errs['count']} errors logged", "detail": errs})
    if stop:
        ev.append(stop)
    return ev


def stop_event(exit_code: Optional[int], oom_killed: bool) -> Optional[dict]:
    """A stop that wasn't a normal shutdown (mc-router sleeping it, or Stop, both exit 0/143)."""
    if oom_killed:
        return {"kind": "oom", "severity": "bad", "title": "Killed for using more memory than its cap",
                "detail": {"exit_code": exit_code, "container": True}}
    if exit_code in (None, 0, 130, 143):
        return None
    if exit_code == 137:
        return {"kind": "stopped", "severity": "warn", "title": "Was force-killed (didn't shut down within 90 s)",
                "detail": {"exit_code": exit_code}}
    return {"kind": "stopped", "severity": "bad", "title": f"Stopped unexpectedly (exit code {exit_code})",
            "detail": {"exit_code": exit_code}}


def _java_option(version: int) -> str:
    for opt in (8, 11, 17, 21, 25):
        if version <= opt:
            return str(opt)
    return "latest"


def recommend(s, events: list[dict], *, mem_pct: Optional[int], mods: list[str],
              play_minutes_14d: Optional[int] = None, days_tracked: int = 0, failed_backups: int = 0) -> list[dict]:
    """Recommendations from the last day of events + current settings.
    s: ServerSettings. events: recent [{kind, severity, detail}]. mods: lower-case jar names.
    Each: {id, severity, title, why, steps: [str], links: [[label, url]], patch: {setting: value}}."""
    recs = []
    by = lambda k: [e for e in events if e["kind"] == k]   # noqa: E731
    has_mod = lambda frag: any(frag in m for m in mods)   # noqa: E731
    modded = s.type in PERF_MODS or s.pack_source != "none"

    lag = by("lag")
    ticks = sum(e["detail"].get("ticks", 0) for e in lag)
    episodes = sum(e["detail"].get("count", 0) for e in lag)
    large = sum(e["detail"].get("large_count", 0) for e in lag)
    if large >= 2:
        worst = max(e['detail'].get('max_ms', 0) for e in lag) / 1000
        recs.append({'id': 'lag-stalls', 'severity': 'bad',
                     'title': 'Players are seeing repeated long server stalls',
                     'why': f'{large} warnings reported more than 10 seconds behind in the last day '
                            f'(worst {worst:.1f} seconds). An average of 20 TPS can still hide these stalls.',
                     'steps': [
                         'Take a Spark profile while the lag happens. If installed Spark supports local saving, '
                         'use /spark profiler start --timeout 120 --save-to-file; ask before uploading a profile.',
                         'Check the Map tab: background rendering must wait or pause while people are playing. '
                         'Also check any map mod running inside the game server.',
                         'Check World and whether players are far from spawn or exploring separate new areas. '
                         'Use a planned world border and bounded off-peak generation if exploration is the cause.',
                         'Compare the slow ticks with CPU, disk waits and garbage-collection pauses before changing memory or mods.'
                     ], 'links': [['Spark profiling', 'https://spark.lucko.me/docs/Command-Usage']], 'patch': {}})
    if large < 2 and (ticks >= 200 or episodes >= 10):
        steps, patch, links = [], {}, []
        if mem_pct is not None and mem_pct >= 95:  # Java keeps its heap, so only near the cap means pressure
            new = min(64.0, s.memory_gb + 2)
            steps.append(f"Memory is at {mem_pct}% of its cap - raise it from {s.memory_gb:g} GB to {new:g} GB.")
            patch["memory_gb"] = new
        if s.view_distance > 10:
            steps.append(f"Lower view distance from {s.view_distance} to 10 - players see a little less far, "
                         "the server loads far fewer chunks.")
            patch["view_distance"] = 10
        target_sim = 6 if modded else 8
        if s.simulation_distance > target_sim:
            steps.append(f"Lower simulation distance from {s.simulation_distance} to {target_sim} "
                         "(how far away farms and mobs keep running).")
            patch["simulation_distance"] = target_sim
        if s.pack_source == "none" and s.type in PERF_MODS:
            missing = [(label, url) for frag, label, url in PERF_MODS[s.type] if not has_mod(frag)]
            if missing:
                steps.append("Add the server-side performance mods " + " and ".join(l for l, _ in missing)
                             + " to the mods folder (players don't need them).")
                links += [[l, u] for l, u in missing]
        if s.type == "VANILLA" and s.pack_source == "none":
            steps.append("Consider switching the type to Paper - same game, much faster server. "
                         "(It fixes a few vanilla duplication glitches, which some farms rely on.)")
        if s.type not in ("VANILLA", "CUSTOM") and not has_mod("spark"):
            steps.append("Install spark and run /spark profiler during the lag to see exactly which mod, "
                         "entity or farm is slow.")
            links.append([SPARK[1], SPARK[2]])
        if s.type != "CUSTOM":
            steps.append("Pre-generate the world with Chunky so exploring doesn't create chunks live.")
        recs.append({"id": "lag", "severity": "bad" if ticks >= 2400 else "warn",
                     "title": "The server is falling behind (missed ticks)",
                     "why": f"{episodes} lag warnings and {ticks} missed ticks in the last day - "
                            "players feel this as rubber-banding and slow blocks.",
                     "steps": steps, "links": links, "patch": patch})

    if by("oom"):
        new = min(64.0, s.memory_gb + 2)
        recs.append({"id": "oom", "severity": "bad", "title": "Give it more memory",
                     "why": "It ran out of memory in the last day. A crash or freeze usually follows.",
                     "steps": [f"Raise memory from {s.memory_gb:g} GB to {new:g} GB.",
                               "If it keeps happening at any size, a mod is leaking memory - check its crash reports."],
                     "links": [], "patch": {"memory_gb": new}})
    elif mem_pct is not None and mem_pct >= 95 and not any(r["id"] == "lag" for r in recs):
        new = min(64.0, s.memory_gb + 1)
        recs.append({"id": "mem", "severity": "warn", "title": "Memory is nearly full",
                     "why": f"It's using {mem_pct}% of its hard memory cap - over the cap, Docker kills it.",
                     "steps": [f"Raise memory from {s.memory_gb:g} GB to {new:g} GB if this stays high."],
                     "links": [], "patch": {"memory_gb": new}})

    for e in by("java")[:1]:
        d = e["detail"]
        if d.get("needs"):
            opt = _java_option(d["needs"])
            recs.append({"id": "java", "severity": "bad", "title": f"Switch to Java {opt}",
                         "why": f"The server or a mod is built for Java {d['needs']}, newer than the one it runs on.",
                         "steps": [f"Set Java to {opt} in Settings, then Apply."], "links": [],
                         "patch": {"java": opt}})
        elif d.get("too_new"):
            recs.append({"id": "java", "severity": "bad", "title": "Use an older Java",
                         "why": f"This loader can't run on Java {d['too_new']}.",
                         "steps": (["Pick an older Java in Settings (the one your server pack asks for), then Apply."]
                                   if s.type == "CUSTOM" else
                                   ["Set Java to auto (picks from the Minecraft version) - or 8 for 1.16 and older, "
                                    "17 for 1.17-1.20.4 - then Apply."]), "links": [],
                         "patch": {"java": "auto"} if s.java != "auto" and s.type != "CUSTOM" else {}})

    for e in by("deps")[:1]:
        lines = e["detail"].get("lines", [])
        if s.loader_version and any(LOADER_TOO_OLD_RE.search(ln) for ln in lines):
            # A mod added later needs a newer loader than the one locked in at the first Apply.
            recs.append({"id": "loader", "severity": "bad", "title": "Use a newer loader",
                         "why": f"A mod needs a newer {s.type.title()} loader than {s.loader_version}.",
                         "steps": ["What it said:"] + lines[:3]
                         + ["Clear the loader version: the next Apply locks in today's recommended one."],
                         "links": [], "patch": {"loader_version": ""}})
            continue
        recs.append({"id": "deps", "severity": "bad", "title": "Fix missing or clashing mods",
                     "why": "The loader refused to start because of mod dependencies.",
                     "steps": ["What it said:"] + e["detail"].get("lines", [])[:5]
                     + ["Add the missing mod (same Minecraft + loader version) or remove the one that needs it."],
                     "links": [], "patch": {}})

    crashes = by("crash")
    if crashes:
        suspected = sorted({m for e in crashes for m in e["detail"].get("suspected", [])})
        steps = []
        if suspected:
            steps.append("The crash report points at: " + ", ".join(suspected[:4])
                         + " - update it to the newest version for this Minecraft version, or remove it.")
        cause = next((e["detail"].get("cause") for e in crashes if e["detail"].get("cause")), "")
        if cause:
            steps.append(f"Error: {cause}")
        steps.append("The full report is in the server's crash-reports folder.")
        recs.append({"id": "crash", "severity": "bad",
                     "title": f"It crashed {len(crashes)}× in the last day",
                     "why": crashes[0]["title"], "steps": steps, "links": [], "patch": {}})

    if by("watchdog") and not crashes:
        recs.append({"id": "watchdog", "severity": "bad", "title": "It froze",
                     "why": "A single tick took a minute or more - usually a mod stuck in a loop, or a huge "
                            "pile of entities or items in one place.",
                     "steps": ["Check the log just before the freeze for the mod or position involved.",
                               "spark's /spark profiler shows what was running."],
                     "links": [[SPARK[1], SPARK[2]]], "patch": {}})

    stops = [e for e in by("stopped") if e["severity"] == "bad"]
    if stops and not crashes:
        recs.append({"id": "stopped", "severity": "bad", "title": "It stopped by itself",
                     "why": stops[0]["title"] + ".",
                     "steps": ["Open Console & logs - the last lines before it stopped say why."],
                     "links": [], "patch": {}})

    errs = by("errors")
    if errs and sum(e["detail"].get("count", 0) for e in errs) >= 500:
        top = errs[0]["detail"].get("top", [])
        recs.append({"id": "errors", "severity": "warn", "title": "Lots of errors in the log",
                     "why": f"{sum(e['detail'].get('count', 0) for e in errs)} errors in the last day.",
                     "steps": ["Most common:"] + [f"{n}× {msg}" for msg, n in top]
                     + ["Repeating errors often come from one mod - updating it usually stops them."],
                     "links": [], "patch": {}})

    if failed_backups >= 2:
        recs.append({"id": "backups", "severity": "bad", "title": "Backups are failing",
                     "why": f"The last {failed_backups} backups failed.",
                     "steps": ["Open Backups and History to see why (often a full disk)."],
                     "links": [], "patch": {}})

    # Not with a direct port: sleep stays off there anyway (see ServerSettings.sleeps).
    if (not s.auto_sleep and not s.publish_port and play_minutes_14d == 0 and days_tracked >= 7):
        recs.append({"id": "sleep", "severity": "info", "title": "Let it sleep when nobody's on",
                     "why": f"Nobody has played in the last {min(days_tracked, 14)} days, but it's always running.",
                     "steps": ["Turn on 'Sleep when empty' - it wakes the moment someone joins."],
                     "links": [], "patch": {"auto_sleep": True}})

    order = {"bad": 0, "warn": 1, "info": 2}
    return sorted(recs, key=lambda r: order[r["severity"]])


def overall(recs: list[dict]) -> str:
    sev = {r["severity"] for r in recs}
    return "bad" if "bad" in sev else "warn" if "warn" in sev else "ok"


def world_warning(area):
    return {"id": "world:" + area['dimension'], "severity": "warn",
            "title": "Players are near the edge of what's built in " + area['dimension'] + ": build more",
            "why": f"Furthest exploration is {area['percentage']}% of the recorded radius.",
            "steps": ["Open World and build more before players explore further."], "links": [], "patch": {},
            "build_more": {"dimension": area['dimension'], "x": area['x'], "z": area['z'], "radius": area['radius'] + 1000}}
