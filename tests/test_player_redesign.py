"""0.51.0 player redesign: who sees which world, access requests gone, favourites, the bar's world."""
import sqlite3

from test_api import create
from test_players import add_player, give_access, player_client


def player(admin, *sids, name="Josh", mc="JoshMC", username="josh"):
    p = add_player(admin, name=name, mc=mc)
    give_access(admin, p, *sids)
    return p["player"]["id"], player_client(admin, p["link_path"], username=username)


def test_unassigned_world_is_invisible_everywhere(admin):
    mine, other = create(admin), create(admin, "other")
    _, josh = player(admin, mine)
    st = josh.get("/api/play/state").json()
    assert [s["id"] for s in st["servers"]] == [mine]
    for path in (f"/api/play/{other}/picture/banner", f"/map/{other}/", f"/api/play/{other}/chat",
                 f"/api/play/{other}/places", f"/api/play/{other}/shots", f"/api/play/{other}/stats"):
        hidden, missing = josh.get(path), josh.get(path.replace(other, "nosuchworld"))
        assert hidden.status_code == missing.status_code and hidden.status_code in (403, 404), path
        assert hidden.text.replace(other, "X") == missing.text.replace("nosuchworld", "X"), path
    assert josh.post(f"/api/play/{other}/wake").status_code == josh.post("/api/play/nosuchworld/wake").status_code
    admin.app.state.db.log(other, "dave", "whitelist add", {})
    assert all(i.get("server_id") != other for i in josh.get("/api/play/state").json().get("lately", []))


def test_asking_to_join_is_gone(admin):
    mine, other = create(admin), create(admin, "other")
    _, josh = player(admin, mine)
    assert josh.post(f"/api/play/{other}/request").status_code == 410
    assert admin.c.post("/api/requests/1/approve").status_code in (404, 405)
    assert admin.c.get("/api/requests").status_code in (404, 405)


def test_startup_closes_waiting_requests_quietly_and_drops_the_table(tmp_path):
    from mudhut.db import DB
    path = tmp_path / "old.db"
    DB(path)
    raw = sqlite3.connect(str(path))
    raw.executescript("""DROP TABLE IF EXISTS access_requests; CREATE TABLE access_requests (id INTEGER PRIMARY KEY, player_id INTEGER NOT NULL,
        server_id TEXT NOT NULL, mc_uuid TEXT NOT NULL, mc_name TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'waiting',
        reason TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL, decided_at REAL, decided_by TEXT NOT NULL DEFAULT '');
        INSERT INTO access_requests(player_id,server_id,mc_uuid,mc_name,state,created_at) VALUES
        (1,'a','u','n','waiting',1),(2,'a','u2','n2','waiting',2),(3,'a','u3','n3','approved',3);""")
    raw.commit()
    raw.close()
    db = DB(path)
    assert not db.one("SELECT 1 FROM sqlite_master WHERE name='access_requests'")
    line = [h for h in db.history("") if h["action"].startswith("access requests removed")]
    assert [h["action"] for h in line] == ["access requests removed (2 closed)"] and line[0]["actor"] == "mudhut"
    DB(path)   # a second start does nothing and does not log again
    assert len([h for h in db.history("") if h["action"].startswith("access requests removed")]) == 1


# ---- favourites ----------------------------------------------------------------------
def favs(c):
    return c.get("/api/play/state").json()["me"]["favourites"]


def test_favourites_idempotent_and_ordered(admin):
    a, b = create(admin), create(admin, "other")
    _, josh = player(admin, a, b)
    assert favs(josh) == []
    for sid in (b, b, a, a):
        assert josh.put(f"/api/play/favourites/{sid}").json() == {"favourites": favs(josh)}
    assert favs(josh) == [b, a]
    assert josh.delete(f"/api/play/favourites/{a}").json() == {"favourites": [b]}
    assert josh.delete(f"/api/play/favourites/{a}").status_code == 200   # not a favourite: still fine
    assert favs(josh) == [b]


def test_favourites_hidden_world_404_and_not_listed(admin):
    mine, other = create(admin), create(admin, "other")
    pid, josh = player(admin, mine)
    assert josh.put(f"/api/play/favourites/{other}").status_code == 404
    assert josh.put("/api/play/favourites/nosuchworld").status_code == 404
    josh.put(f"/api/play/favourites/{mine}")
    admin.app.state.db.x("INSERT INTO player_favourites(player_id, server_id, added_at) VALUES(?,?,?)", (pid, other, 1.0))
    assert favs(josh) == [mine]                    # a star on a world they can no longer see stays out of sight
    admin.app.state.db.x("DELETE FROM player_servers WHERE player_id=? AND server_id=?", (pid, mine))
    assert favs(josh) == []


def test_favourites_admin_preview_400(admin):
    sid = create(admin)
    assert admin.c.put(f"/api/play/favourites/{sid}").status_code == 400
    assert admin.c.delete(f"/api/play/favourites/{sid}").status_code == 400


def test_favourites_cascade_on_player_delete(admin):
    sid = create(admin)
    pid, josh = player(admin, sid)
    josh.put(f"/api/play/favourites/{sid}")
    admin.c.delete(f"/api/players/{pid}")
    assert admin.app.state.db.one("SELECT count(*) AS n FROM player_favourites")["n"] == 0


def test_favourites_signed_out_401(admin):
    from fastapi.testclient import TestClient
    sid = create(admin)
    anon = TestClient(admin.app, headers={"X-Mudhut": "1"})
    assert anon.put(f"/api/play/favourites/{sid}").status_code == 401
    assert anon.delete(f"/api/play/favourites/{sid}").status_code == 401


# ---- the bar's world -----------------------------------------------------------------
def bar(c):
    return c.get("/api/play/state").json()["bar"]


def test_bar_last_played(admin):
    a, b = create(admin), create(admin, "other")
    _, josh = player(admin, a, b)
    db = admin.app.state.db
    db.x("INSERT INTO player_seen(server_id, name, last_seen) VALUES(?,?,?)", (a, "joshmc", 100.0))
    db.x("INSERT INTO player_seen(server_id, name, last_seen) VALUES(?,?,?)", (b, "JoshMC", 200.0))
    other = create(admin, "third")                       # played most recently, but not theirs to see
    db.x("INSERT INTO player_seen(server_id, name, last_seen) VALUES(?,?,?)", (other, "JoshMC", 300.0))
    assert bar(josh) == {"server_id": b, "label": "Last played"}


def test_bar_start_here_featured(admin):
    a, b = create(admin), create(admin, "other", featured=True)
    _, josh = player(admin, a, b)
    assert bar(josh) == {"server_id": b, "label": "Start here"}
    admin.app.state.db.x("DELETE FROM player_servers WHERE server_id=?", (b,))
    assert bar(josh) == {"server_id": a, "label": "Start here"}      # featured but not theirs: the first one
    assert bar(admin.c) == {"server_id": b, "label": "Start here"}   # admin preview sees the featured world


def test_bar_none_without_worlds(admin):
    create(admin)
    _, josh = player(admin)
    assert bar(josh) is None


# ---- suggestions served to players -----------------------------------------------------
import io
import json
import threading
import time
import zipfile

import pytest

from conftest import wait_job
from mudhut import mods
from test_custom_pack import MC, pack_server, ver
from test_extras import FakeWithExtras, pack_ver

IRIS, SODIUM, COMP = "YL57xq9U", "AANobbMI", "HVnmMxH1"


class SuggestFake(FakeWithExtras):
    """Modrinth with the two pack mods Mudhut recognises, one shader pack and one more client mod."""
    def __init__(self):
        super().__init__()
        for pid, slug, title in ((IRIS, "iris", "Iris Shaders"), (SODIUM, "sodium", "Sodium")):
            self.projects[pid] = {"id": pid, "slug": slug, "title": title, "project_type": "mod",
                                  "client_side": "required", "server_side": "unsupported"}
            self.versions[pid] = [ver(pid, 1)]
        self.projects[COMP] = {"id": COMP, "slug": "complementary-reimagined", "title": "Complementary Reimagined",
                               "project_type": "shader"}
        self.versions[COMP] = [pack_ver(COMP, 1, ["iris"])]


@pytest.fixture
def sg(admin, monkeypatch):
    fake = SuggestFake()
    monkeypatch.setattr(mods, "_get", fake)
    admin.app.state.db.set_meta("public_url", "https://mc.example.com")
    sid = pack_server(admin)
    for project in ("iris", "sodium", "minimap"):
        assert admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": project}).status_code == 200
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    return type("Sg", (), {"admin": admin, "sid": sid, "fake": fake})


def join_of(client, sid):
    return next(s for s in client.get("/api/play/state").json()["servers"] if s["id"] == sid)["join"]


def mrpack_files(client, sid, x):
    r = client.get(f"/api/play/{sid}/custom.mrpack?x={x}")
    assert r.status_code == 200, r.text
    return [f["path"] for f in json.loads(zipfile.ZipFile(io.BytesIO(r.content)).read("modrinth.index.json"))["files"]]


def test_state_never_waits_on_modrinth(sg, monkeypatch):
    admin, sid = sg.admin, sg.sid
    _, josh = player(admin, sid)
    release, threads = threading.Event(), []

    def slow(path, params=None):
        release.wait(10)
        raise mods.ModError("down")
    monkeypatch.setattr(mods, "_get", slow)

    def spawn(fn):
        t = threading.Thread(target=fn, daemon=True)
        threads.append(t)
        t.start()
    admin.app.state.suggest_spawn = spawn
    t0 = time.time()
    first = join_of(josh, sid)
    join_of(josh, sid)                                   # a second look while the first resolve is still running
    assert time.time() - t0 < 1.0
    assert first["suggested"] == [] and first["tip"] is None
    assert len(threads) == 1
    release.set()
    for t in threads:
        t.join(5)
    assert not any(t.is_alive() for t in threads)


def test_suggested_listed_after_warm(sg):
    admin, sid = sg.admin, sg.sid
    _, josh = player(admin, sid)
    assert join_of(josh, sid)["suggested"] == []         # cold cache: admin extras only, nothing to wait for
    admin.app.state.suggest_warm(sid)
    j = join_of(josh, sid)
    titles = [x["title"] for x in j["suggested"]]
    assert "Complementary Shaders - Reimagined" in titles or "Complementary Reimagined" in titles
    assert not {"Iris Shaders", "Sodium"} & set(titles)  # the pack already has support and a renderer
    comp = next(x for x in j["suggested"] if x["kind"] == "shader")
    assert comp["group"] == "Shader packs" and comp["needs"] == []
    assert j["tip"]["text"].startswith("Shaders are ready to go.") and j["tip"]["add"] == [comp["id"]]
    assert j["extras_url"].endswith(f"/api/play/{sid}/custom.mrpack")


def test_client_mods_listed(sg):
    _, josh = player(sg.admin, sg.sid)
    assert join_of(josh, sg.sid)["client_mods"] == ["Iris Shaders", "Minimap", "Sodium"]
    assert join_of(josh, sg.sid)["pack_mods"] == sorted(join_of(josh, sg.sid)["pack_mods"]) and len(join_of(josh, sg.sid)["pack_mods"]) == 4


def test_custom_mrpack_accepts_suggestion_ids(sg):
    admin, sid = sg.admin, sg.sid
    _, josh = player(admin, sid)
    admin.app.state.suggest_warm(sid)
    comp = next(x for x in join_of(josh, sid)["suggested"] if x["kind"] == "shader")
    assert [p for p in mrpack_files(josh, sid, comp["id"]) if p.startswith("shaderpacks/")]


def test_stale_suggestion_id_after_new_snapshot(sg):
    admin, sid = sg.admin, sg.sid
    _, josh = player(admin, sid)
    admin.app.state.suggest_warm(sid)
    comp = next(x for x in join_of(josh, sid)["suggested"] if x["kind"] == "shader")["id"]
    assert admin.c.post(f"/api/servers/{sid}/pack/mods", json={"project": "lithium"}).status_code == 200
    assert wait_job(admin.c, admin.c.post(f"/api/servers/{sid}/apply").json()["id"])["state"] == "ok"
    r = josh.get(f"/api/play/{sid}/custom.mrpack?x={comp}")
    assert r.status_code == 404 and "That extra is not offered" in r.json()["detail"]
    assert join_of(josh, sid)["suggested"] == []        # and the page stops listing it until the new resolve is done


def test_suggest_extras_off_offers_none(sg):
    admin, sid = sg.admin, sg.sid
    _, josh = player(admin, sid)
    admin.app.state.suggest_warm(sid)
    comp = next(x for x in join_of(josh, sid)["suggested"] if x["kind"] == "shader")["id"]
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    assert admin.c.put(f"/api/servers/{sid}", json={**s, "suggest_extras": False}).status_code == 200
    j = join_of(josh, sid)
    assert j["suggested"] == [] and j["tip"] is None
    assert josh.get(f"/api/play/{sid}/custom.mrpack?x={comp}").status_code == 404


def test_unresolvable_entry_skipped(sg):
    admin, sid = sg.admin, sg.sid
    _, josh = player(admin, sid)
    admin.app.state.suggest_warm(sid)                    # the fake knows one shader pack; BSL, Fresh Animations... do not resolve
    titles = {x["title"] for x in join_of(josh, sid)["suggested"]}
    assert len(titles) == 1 and "BSL Shaders" not in titles


def test_an_outage_is_retried_soon_not_cached_for_a_day(sg, monkeypatch):
    admin, sid = sg.admin, sg.sid
    monkeypatch.setattr(mods, "_get", lambda path, params=None: (_ for _ in ()).throw(mods.ModError("down")))
    admin.app.state.suggest_warm(sid)
    key = next(r["key"] for r in admin.app.state.db.q("SELECT key FROM meta WHERE key LIKE 'suggested:%'"))
    saved = json.loads(admin.app.state.db.get_meta(key))
    assert saved["items"] == [] and time.time() - saved["at"] > 86400 - 3600      # expires within the hour


# ---- facts the new pages show ----------------------------------------------------------
def card_of(c, sid):
    return next(s for s in c.get("/api/play/state").json()["servers"] if s["id"] == sid)


def test_state_carries_the_facts_the_pages_show(sg):
    admin, sid = sg.admin, sg.sid
    pid, josh = player(admin, sid)
    db = admin.app.state.db
    admin.dk.state[sid] = "exited"
    c = card_of(josh, sid)
    assert c["mods"] == 4 and c["loader_version"] == "0.17.2"          # Iris, Sodium, Minimap and the Fabric API it needs
    assert c["last_on"] is None and c["played_total"] == 0 and c["started_at"] is None and c["online_since"] == {}
    db.x("INSERT INTO player_seen(server_id, name, last_seen) VALUES(?,?,?)", (sid, "Steve", 1700000000.0))
    db.x("INSERT INTO playtime(server_id, name, day, seconds) VALUES(?,?,?,?)", (sid, "Steve", "2026-11-01", 5400))
    db.x("INSERT INTO activity_log(server_id, at, kind, name, seconds) VALUES(?,?,?,?,NULL)", (sid, 1700000100.0, "join", "Steve"))
    admin.dk.state[sid] = "running"
    c = card_of(josh, sid)
    assert c["last_on"] == 1700000000.0 and c["played_total"] == 5400
    assert c["started_at"] and c["online_since"] == {"Steve": 1700000100.0}


# ---- review fixes ---------------------------------------------------------------------
def test_public_port_serves_every_script_the_player_page_loads(admin):
    import re

    from fastapi.testclient import TestClient

    from mudhut.main import player_only
    pub = TestClient(player_only(admin.app))
    html = pub.get("/play").text
    srcs = re.findall(r'(?:src|href)="(/static/[^"]+)"', html)
    assert any("play-shell.js" in s for s in srcs) and any("play-setup.js" in s for s in srcs)
    for s in srcs:
        assert pub.get(s).status_code == 200, s


def test_manage_and_wake_do_not_tell_a_hidden_world_from_a_missing_one(admin):
    mine, other = create(admin), create(admin, "other")
    _, josh = player(admin, mine)
    for suffix in ("manage", "manage/logs"):
        hidden, missing = josh.get(f"/api/play/{other}/{suffix}"), josh.get(f"/api/play/nosuchworld/{suffix}")
        assert (hidden.status_code, hidden.json()["detail"]) == (missing.status_code, missing.json()["detail"]) == (404, "No such server")
    admin.app.state.db.set_meta(f"world_build:{other}", "x")           # something pending on the hidden world must not show either
    hidden, missing = josh.post(f"/api/play/{other}/wake"), josh.post("/api/play/nosuchworld/wake")
    assert (hidden.status_code, hidden.text.replace(other, "X")) == (missing.status_code, missing.text.replace("nosuchworld", "X"))
