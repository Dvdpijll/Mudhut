"""0.53 the private Prism link: one per player per world, a long random token stored only as a hash, read-only, serving the
world's pack plus that player's saved extras, and stopping (with one identical plain 404) in every case it should."""
import hashlib
import json
import re
import tomllib

import pytest

from conftest import wait_job
from mudhut import main as mudhut_main
from personal_helpers import add_own, bare, make_link, path_of, pm, switch, world      # noqa: F401
from test_community import player
from test_extras import add as admin_offers, ready


def token_of(url):
    return url.split("/api/play/pl/")[1].split("/")[0]


def get(admin, url_or_path, name="pack.toml", client=None):
    base = url_or_path
    path = path_of(base) if base.startswith("http") else base
    path = path.rsplit("/", 1)[0] + "/" + name if name else path
    return (client or bare(admin)).get(path)


def history(admin, sid):
    return [(r["actor"], r["action"], json.loads(r["detail"])) for r in admin.app.state.db.q(
        "SELECT actor, action, detail FROM history WHERE server_id=? ORDER BY id", (sid,))]


def fetch_all(admin, url):
    """pack.toml, index.toml and every file the index lists, as Prism would; returns {name: bytes}."""
    out = {}
    for name in ("pack.toml", "index.toml"):
        r = get(admin, url, name)
        assert r.status_code == 200, (name, r.status_code, r.text)
        out[name] = r.content
    for f in tomllib.loads(out["index.toml"].decode()).get("files", []):
        r = get(admin, url, f["file"])
        assert r.status_code == 200, (f["file"], r.status_code)
        out[f["file"]] = r.content
    return out


# ---- making one ---------------------------------------------------------------------------------------------------
def test_a_player_makes_a_link_that_has_no_name_or_number_in_it(admin, pm):
    sid, pid, josh = world(admin, pm)
    r = josh.post(f"/api/play/{sid}/mine/link")
    assert r.status_code == 200
    url = r.json()["url"]
    assert url.startswith("https://mc.example.com/api/play/pl/") and url.endswith("/pack.toml")
    tail = url.split("https://mc.example.com", 1)[1]
    assert len(token_of(url)) >= 43
    assert "josh" not in tail.lower() and sid not in tail and f"/{pid}/" not in tail
    assert r.json()["regenerated"] is False


def test_the_link_needs_a_public_address_to_build_and_says_so(admin, pm):
    sid, pid, josh = world(admin, pm)
    admin.app.state.db.x("DELETE FROM meta WHERE key='public_url'")
    r = josh.post(f"/api/play/{sid}/mine/link")
    assert r.status_code == 409 and "address" in r.json()["detail"]


def test_only_a_hash_of_the_token_is_stored_anywhere_in_the_database(admin, pm):
    sid, pid, josh = world(admin, pm)
    token = token_of(make_link(josh, sid))
    db = admin.app.state.db
    row = db.one("SELECT * FROM player_pack_links")
    assert row["token_hash"] == hashlib.sha256(token.encode()).hexdigest()
    everything = ""
    for t in db.q("SELECT name FROM sqlite_master WHERE type='table'"):
        everything += json.dumps([dict(r) for r in db.q(f"SELECT * FROM {t['name']}")], default=str)
    assert token not in everything
    assert token not in json.dumps(josh.get(f"/api/play/{sid}/mine").json())     # and never shown again by the page


def test_a_second_press_regenerates_and_the_old_link_stops_at_once(admin, pm):
    sid, pid, josh = world(admin, pm)
    old = make_link(josh, sid)
    assert get(admin, old).status_code == 200
    r = josh.post(f"/api/play/{sid}/mine/link")
    new = r.json()["url"]
    assert r.json()["regenerated"] is True and token_of(new) != token_of(old)
    assert get(admin, old).status_code == 404 and get(admin, new).status_code == 200
    db = admin.app.state.db
    assert db.one("SELECT count(*) AS n FROM player_pack_links WHERE revoked_at IS NULL")["n"] == 1
    h = history(admin, sid)
    assert ("Josh", "prism link made", {}) in h and ("Josh", "prism link regenerated", {}) in h


def test_the_page_reports_the_link_without_ever_giving_it_back(admin, pm):
    sid, pid, josh = world(admin, pm)
    assert josh.get(f"/api/play/{sid}/mine").json()["link"] == {"exists": False, "made_at": None, "last_used": None, "revoked_by": None}
    url = make_link(josh, sid)
    link = josh.get(f"/api/play/{sid}/mine").json()["link"]
    assert link["exists"] is True and link["made_at"] and link["last_used"] is None and "url" not in link
    get(admin, url)
    assert josh.get(f"/api/play/{sid}/mine").json()["link"]["last_used"]


# ---- what it serves -------------------------------------------------------------------------------------------------
def test_it_serves_the_pack_plus_the_players_own_and_ticked_extras_as_packwiz(admin, pm):
    sid, pid, josh = world(admin, pm)
    admin_offers(admin, sid, "RRRRRR", "resourcepack")
    add_own(josh, sid, "minimap")
    add_own(josh, sid, "complementary", "shader")
    josh.put(f"/api/play/{sid}/mine/ticks", json={"ids": ["RRRRRR"]})
    files = fetch_all(admin, make_link(josh, sid))
    names = set(files)
    assert {"pack.toml", "index.toml"} <= names
    assert any(n.startswith("mods/lithium") for n in names)                           # the world's pack
    assert any(n.startswith("mods/cccccc") for n in names) and any(n.startswith("mods/aaaaaa") for n in names)
    assert any(n.startswith("shaderpacks/") for n in names) and any(n.startswith("resourcepacks/") for n in names)
    for n, data in files.items():
        if n.endswith(".pw.toml") and not n.startswith("mods/lithium"):
            meta = tomllib.loads(data.decode())
            assert meta["side"] == "client" and meta["download"]["url"].startswith("https://cdn.modrinth.com/")
            assert meta["download"]["hash-format"] == "sha512" and len(meta["download"]["hash"]) == 128


def test_the_hashes_in_the_index_and_in_pack_toml_are_right(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    files = fetch_all(admin, make_link(josh, sid))
    pack = tomllib.loads(files["pack.toml"].decode())
    assert pack["index"]["hash"] == hashlib.sha256(files["index.toml"]).hexdigest()
    for f in tomllib.loads(files["index.toml"].decode())["files"]:
        assert f["hash"] == hashlib.sha256(files[f["file"]]).hexdigest() and f["metafile"] is True
    assert pack["versions"]["minecraft"] and pack["name"] == "Our Pack"


def test_a_new_extra_shows_up_on_the_next_launch_with_the_same_link(admin, pm):
    sid, pid, josh = world(admin, pm)
    url = make_link(josh, sid)
    assert not any("cccccc" in n for n in fetch_all(admin, url))
    add_own(josh, sid, "minimap")
    assert any("cccccc" in n for n in fetch_all(admin, url))
    josh.delete(f"/api/play/{sid}/mine/CCCCCC")
    assert not any("cccccc" in n for n in fetch_all(admin, url))


def test_it_does_not_need_modrinth_to_be_up_and_never_asks_it(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    url = make_link(josh, sid)
    pm.down = True
    assert any("cccccc" in n for n in fetch_all(admin, url))


def test_what_is_waiting_or_now_in_the_pack_is_left_out(admin, pm):
    sid, pid, josh = world(admin, pm)
    add_own(josh, sid, "minimap")
    url = make_link(josh, sid)
    saved = pm.versions["CCCCCC"]
    pm.versions["CCCCCC"] = []
    admin.app.state.db.x("UPDATE player_extras SET checked_at=0")
    josh.get(f"/api/play/{sid}/mine")                                       # the page re-checks and finds no build
    assert not any("cccccc" in n for n in fetch_all(admin, url))
    pm.versions["CCCCCC"] = saved


def test_it_serves_nothing_but_the_pack_files(admin, pm):
    sid, pid, josh = world(admin, pm)
    url = make_link(josh, sid)
    base = path_of(url).rsplit("/", 1)[0]
    for bad in ("", "/", "secret.txt", "../pack.toml", "..%2fpack.toml", "%2e%2e/pack.toml", "mods/", "mods/../../etc/passwd",
                "mods/nothing.pw.toml", "index.toml/x", "a/b/c.toml", "..\\pack.toml", "pack.toml%00.png", "manual-install.txt"):
        r = bare(admin).get(f"{base}/{bad}")
        assert r.status_code == 404, (bad, r.status_code)


def test_it_is_read_only(admin, pm):
    sid, pid, josh = world(admin, pm)
    url = path_of(make_link(josh, sid))
    c = bare(admin)
    for call in (c.post, c.put, c.delete, c.patch):
        assert call(url).status_code in (403, 404, 405)


def test_it_is_reachable_on_the_player_port_like_the_other_public_pack_files(admin, pm):
    sid, pid, josh = world(admin, pm)
    path = path_of(make_link(josh, sid))
    assert mudhut_main.PLAYER_PATHS.match(path)


def test_it_reveals_nothing_about_other_players_other_worlds_or_the_server(admin, pm):
    sid, pid, josh = world(admin, pm)
    from test_api import create
    other = create(admin, "bravo")
    _, sam = player(admin, sid, name="Sam", mc="SamMC", username="sam")
    add_own(sam, sid, "bothoptional")                                         # Sam's extra, same world
    add_own(josh, sid, "minimap")
    files = fetch_all(admin, make_link(josh, sid))
    blob = b"\n".join(files.values()).decode()
    for secret in ("Both Optional", "bothoptional", "Sam", "SamMC", "JoshMC", "Josh", "bravo", other, "example.com", "rcon", "password",
                   admin.cfg.servers_root, str(admin.cfg.data_dir)):
        assert secret not in blob, secret
    assert sid not in blob.replace("survival", "") or sid == "survival"


# ---- it stops, always with the same plain 404 -------------------------------------------------------------------------
def revoked_by_player(admin, sid, pid, josh, url):
    josh.post(f"/api/play/{sid}/mine/link")


def staff_revoked(admin, sid, pid, josh, url):
    assert admin.c.post(f"/api/servers/{sid}/player-extras/{pid}/link/revoke").status_code == 200


def switch_off(admin, sid, pid, josh, url):
    switch(admin, sid, False)


def player_switched_off(admin, sid, pid, josh, url):
    assert admin.c.post(f"/api/players/{pid}/revoke").status_code == 200


def player_deleted(admin, sid, pid, josh, url):
    assert admin.c.delete(f"/api/players/{pid}").status_code == 200


def player_unassigned(admin, sid, pid, josh, url):
    admin.app.state.db.x("DELETE FROM player_servers WHERE player_id=? AND server_id=?", (pid, sid))


def world_removed(admin, sid, pid, josh, url):
    r = admin.c.post(f"/api/servers/{sid}/remove", json={})
    assert r.status_code == 200, r.text
    wait_job(admin.c, r.json()["id"])


def world_deleted_for_good(admin, sid, pid, josh, url):
    world_removed(admin, sid, pid, josh, url)
    assert admin.c.delete(f"/api/removed/{sid}").status_code == 200


STOPS = [revoked_by_player, staff_revoked, switch_off, player_switched_off, player_deleted, player_unassigned, world_removed,
         world_deleted_for_good]


@pytest.mark.parametrize("stop", STOPS, ids=[f.__name__ for f in STOPS])
def test_the_link_stops_working_when(admin, pm, stop):
    sid, pid, josh = world(admin, pm)
    url = make_link(josh, sid)
    assert get(admin, url).status_code == 200
    stop(admin, sid, pid, josh, url)
    for name in ("pack.toml", "index.toml"):
        assert get(admin, url, name).status_code == 404


def test_every_kind_of_dead_link_gets_the_identical_404(admin, pm):
    """Unknown, malformed, revoked by the player, revoked by staff, switch off, player off: same status, body and headers."""
    answers = {}

    def snapshot(label, url):
        r = get(admin, url)
        answers[label] = (r.status_code, r.content, dict(r.headers))

    sid, pid, josh = world(admin, pm)
    _, sam = player(admin, sid, name="Sam", mc="SamMC", username="sam")
    _, kim = player(admin, sid, name="Kim", mc="KimMC", username="kim")
    snapshot("unknown", f"https://mc.example.com/api/play/pl/{'A' * 43}/pack.toml")
    snapshot("malformed", "https://mc.example.com/api/play/pl/short/pack.toml")
    snapshot("empty", "https://mc.example.com/api/play/pl//pack.toml")
    one = make_link(josh, sid)
    josh.post(f"/api/play/{sid}/mine/link")
    snapshot("regenerated", one)
    two = make_link(sam, sid)
    sam_id = admin.app.state.db.one("SELECT id FROM players WHERE name='Sam'")["id"]
    admin.c.post(f"/api/servers/{sid}/player-extras/{sam_id}/link/revoke")
    snapshot("staff", two)
    three = make_link(kim, sid)
    kim_id = admin.app.state.db.one("SELECT id FROM players WHERE name='Kim'")["id"]
    admin.c.post(f"/api/players/{kim_id}/revoke")
    snapshot("player off", three)
    live = make_link(josh, sid)
    switch(admin, sid, False)
    snapshot("switch off", live)
    first = next(iter(answers.values()))
    assert first[0] == 404
    for label, got in answers.items():
        assert got == first, label


def test_the_link_comes_back_when_the_switch_does_and_nothing_else_changed(admin, pm):
    sid, pid, josh = world(admin, pm)
    url = make_link(josh, sid)
    switch(admin, sid, False)
    assert get(admin, url).status_code == 404
    switch(admin, sid, True)
    assert get(admin, url).status_code == 200


def test_a_revoked_link_stays_dead_even_when_the_switch_goes_off_and_on(admin, pm):
    sid, pid, josh = world(admin, pm)
    url = make_link(josh, sid)
    admin.c.post(f"/api/servers/{sid}/player-extras/{pid}/link/revoke")
    switch(admin, sid, False)
    switch(admin, sid, True)
    assert get(admin, url).status_code == 404


# ---- staff revoking -------------------------------------------------------------------------------------------------------
def test_staff_revoke_is_in_the_history_with_who_and_the_player_is_told_in_words(admin, pm):
    sid, pid, josh = world(admin, pm)
    make_link(josh, sid)
    assert admin.c.post(f"/api/servers/{sid}/player-extras/{pid}/link/revoke").status_code == 200
    assert ("admin", "prism link revoked by staff", {"player": "Josh"}) in history(admin, sid)
    link = josh.get(f"/api/play/{sid}/mine").json()["link"]
    assert link["exists"] is False and link["revoked_by"] == "staff"
    assert admin.c.post(f"/api/servers/{sid}/player-extras/{pid}/link/revoke").status_code == 404      # nothing live to revoke
    assert make_link(josh, sid)                                                                          # and they can make a new one
    assert josh.get(f"/api/play/{sid}/mine").json()["link"]["revoked_by"] is None


def test_a_moderator_with_the_players_permission_can_revoke_on_their_own_worlds_only(admin, pm):
    from test_api import create
    from test_staff import make_staff
    sid, pid, josh = world(admin, pm)
    b = create(admin, "bravo")
    mod = make_staff(admin, "sam", servers=[sid], perms=["players"])
    make_link(josh, sid)
    assert mod.post(f"/api/servers/{b}/player-extras/{pid}/link/revoke").status_code == 403
    assert mod.post(f"/api/servers/{sid}/player-extras/{pid}/link/revoke").status_code == 200
    assert ("sam", "prism link revoked by staff", {"player": "Josh"}) in history(admin, sid)


# ---- rate limits -----------------------------------------------------------------------------------------------------------
def test_one_link_cannot_be_hammered(admin, pm):
    sid, pid, josh = world(admin, pm)
    _, sam = player(admin, sid, name="Sam", mc="SamMC", username="sam")
    mine_url, sams_url = make_link(josh, sid), make_link(sam, sid)
    admin.app.state.pack_link_limit.n = 4
    codes = [get(admin, mine_url).status_code for _ in range(6)]
    assert codes == [200, 200, 200, 200, 429, 429]
    assert get(admin, sams_url).status_code == 200                           # another player's link is not slowed


def test_a_real_launch_fits_inside_the_limit(admin, pm):
    """Prism fetches every file in one go: a 100-mod pack must not trip the guard."""
    sid, pid, josh = world(admin, pm)
    url = make_link(josh, sid)
    assert admin.app.state.pack_link_limit.n >= 600


def test_guessing_tokens_gets_slowed_down_but_real_links_keep_working(admin, pm):
    sid, pid, josh = world(admin, pm)
    url = make_link(josh, sid)
    admin.app.state.pack_link_bad.limit = 3
    guesses = [bare(admin).get(f"/api/play/pl/{chr(65 + i) * 43}/pack.toml").status_code for i in range(6)]
    assert guesses[:3] == [404, 404, 404] and guesses[3:] == [429, 429, 429]
    assert get(admin, url).status_code == 200


def test_a_switched_off_account_stops_the_link_even_if_the_world_is_still_given_to_it(admin, pm):
    """Switching an account off also takes its worlds away; this proves the link checks the account itself as well."""
    sid, pid, josh = world(admin, pm)
    url = make_link(josh, sid)
    admin.app.state.db.x("UPDATE players SET revoked=1 WHERE id=?", (pid,))
    assert admin.app.state.db.one("SELECT 1 FROM player_servers WHERE player_id=? AND server_id=?", (pid, sid))
    assert get(admin, url).status_code == 404
