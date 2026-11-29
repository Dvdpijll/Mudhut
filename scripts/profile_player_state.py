"""Read-only timing of /api/play/state against live data. No background threads are started.

Recovered 2026-11-18 from /opt/stacks/mudhut/.perf on core (written there 2026-11-14 by an unknown session).
Needs the Mudhut package on its path: docker cp it into the container, then docker exec mudhut python /tmp/profile_player_state.py [username|ADMIN]"""
import cProfile, pstats, sys, threading, time, io
from mudhut import main
from mudhut.config import load
import dataclasses; cfg = dataclasses.replace(load(), scheduler=False)
real_start = threading.Thread.start
threading.Thread.start = lambda self: None          # no sweeps/monitors from this copy
app = main.create_app(cfg)
threading.Thread.start = real_start
route = next(r for r in app.routes if getattr(r, "path", "") == "/api/play/state")
dep = route.dependant.dependencies[0].call
import sqlite3
con = sqlite3.connect(f"file:{cfg.data_dir}/mudhut.db?mode=ro", uri=True); con.row_factory = sqlite3.Row
who = sys.argv[1] if len(sys.argv) > 1 else None
row = con.execute("SELECT * FROM players WHERE revoked=0 AND pw_hash IS NOT NULL " + ("AND username=?" if who and who != "ADMIN" else "ORDER BY last_seen DESC LIMIT 1"), (who,) if who and who != "ADMIN" else ()).fetchone()
me = {"id": 0, "name": "admin", "username": "admin", "mc_name": "", "mc_uuid": "", "admin": True} if who == "ADMIN" else dict(row); print("as", me["username"])
import json
for label in ("cold", "warm", "warm2", "stale"):
    if label == "stale":
        for k, (t, v) in list(app.state.stats_reader.cache.items()): app.state.stats_reader.cache[k] = (0, v)
    pr = cProfile.Profile(); t = time.perf_counter(); pr.enable()
    r = route.endpoint(me=me); pr.disable()
    print(f"{label}: {len(json.dumps(r, default=str))}B {time.perf_counter()-t:.3f}s servers={len(r['servers'])}")
    if label in ("cold", "stale"):
        s = io.StringIO(); pstats.Stats(pr, stream=s).sort_stats("cumulative").print_stats(22); print(s.getvalue()[:9000])
