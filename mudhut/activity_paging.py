"""Bounded, newest-first activity windows shared by admin lists.

The high-water id freezes offset pagination even if a later log is backdated.
Only limit + 1 rows are read; the lookahead is never sent to the browser.
"""
import json
import time


def page(db, kind="history", *, server_id=None, limit=10, offset=0,
         since=None, until=None, before_id=None, filter="all"):
    until = time.time() if until is None else until
    since = max(0, until - 7 * 86400) if since is None else since
    if since > until:
        raise ValueError("Activity start must be before its end")
    table = "health_events" if kind == "health" else "history"
    scope, args = ("server_id=?", [server_id]) if server_id is not None else ("1=1", [])
    if before_id is None:
        before_id = db.one(f"SELECT COALESCE(max(id),0) AS n FROM {table} WHERE {scope}", tuple(args))["n"]
    where = scope + " AND at>=? AND at<=? AND id<=?"
    args += [since, until, before_id]
    if kind == "history" and filter != "all":
        where += " AND " + ("action='settings changed'" if filter == "changes" else "instr(action,'failed')>0")
    fields = "id,server_id,at,kind,severity,title,detail" if kind == "health" else "id,server_id,at,actor,action,detail"
    rows = db.q(f"SELECT {fields} FROM {table} WHERE {where} ORDER BY at DESC,id DESC LIMIT ? OFFSET ?",
                (*args, limit + 1, offset))
    return {"items": [{**dict(r), "detail": json.loads(r["detail"])} for r in rows[:limit]],
            "more": len(rows) > limit, "limit": limit, "offset": offset,
            "since": since, "until": until, "before_id": before_id}


def health_summary(db, sid, window):
    args = (sid, window["since"], window["until"], window["before_id"])
    row = db.one("SELECT count(*) AS n,max(at) AS last FROM health_events WHERE server_id=? "
                 "AND at>=? AND at<=? AND id<=? AND severity!='info'", args)
    today = db.q("SELECT kind,count(*) AS n FROM health_events WHERE server_id=? "
                 "AND at>=? AND at<=? AND id<=? AND severity!='info' GROUP BY kind",
                 (sid, max(window["since"], window["until"] - 86400), window["until"], window["before_id"]))
    return {"week_problems": row["n"], "last_problem": row["last"], "today": {r["kind"]: r["n"] for r in today}}
