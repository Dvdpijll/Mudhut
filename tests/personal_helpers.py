"""Shared set-up for the personal-extras tests (0.53): a fake Modrinth with mods of every kind of "side" answer, a world
with a custom pack and the switch on, and signed-in players."""
import pytest
from fastapi.testclient import TestClient

from mudhut import mods
from conftest import wait_job
from test_community import player
from test_custom_pack import MC, ver
from test_extras import FakeWithExtras, PACK_URL, pack_ver, ready


def mod(pid, slug, title, client, server, **kw):
    p = {"id": pid, "slug": slug, "title": title, "project_type": "mod", "icon_url": f"https://cdn.modrinth.com/data/{pid}/icon.png"}
    if client is not None:
        p["client_side"] = client
    if server is not None:
        p["server_side"] = server
    p.update(kw)
    return p


class PersonalFake(FakeWithExtras):
    """Modrinth with: a good client mod (Minimap, from the base fake), one the server also needs, a server-only one, three kinds
    of unclear, ones with problem dependencies, a huge one and one whose file lives somewhere that isn't Modrinth's CDN."""

    def __init__(self):
        super().__init__()
        add = lambda p, *vs: (self.projects.__setitem__(p["id"], p), self.versions.__setitem__(p["id"], list(vs)))
        add(mod("SRVREQ", "bigcontent", "Big Content", "required", "required"), ver("SRVREQ", 1))
        add(mod("SRVONL", "servertool", "Server Tool", "unsupported", "required"), ver("SRVONL", 1))
        add(mod("UNCLR1", "mystery", "Mystery Mod", None, None), ver("UNCLR1", 1))
        add(mod("UNCLR2", "weird", "Weird Mod", "unsupported", "unsupported"), ver("UNCLR2", 1))
        add(mod("UNCLR3", "oldmod", "Old Mod", "unknown", "unknown"), ver("UNCLR3", 1))
        add(mod("UNCLR4", "halfmod", "Half Mod", "required", None), ver("UNCLR4", 1))
        add(mod("DEPSRV", "needsbig", "Needs Big", "required", "unsupported"), ver("DEPSRV", 1, deps=["SRVREQ"]))
        add(mod("DEPUNC", "needsmystery", "Needs Mystery", "required", "unsupported"), ver("DEPUNC", 1, deps=["UNCLR1"]))
        add(mod("OPTOPT", "bothoptional", "Both Optional", "optional", "optional"), ver("OPTOPT", 1))
        huge = ver("HUGEMD", 1)
        huge["files"][0]["size"] = 300 * 1024 * 1024
        add(mod("HUGEMD", "hugemod", "Huge Mod", "required", "unsupported"), huge)
        bad = ver("BADCDN", 1)
        bad["files"][0]["url"] = "https://evil.example/data/BADCDN/badcdn-1.jar"
        add(mod("BADCDN", "sketchy", "Sketchy", "required", "unsupported"), bad)
        self.down = False

    def __call__(self, path, params=None):
        if self.down:
            raise mods.ModError("couldn't reach Modrinth: pretend outage")
        out = super().__call__(path, params)
        if path == "/search":                     # the real search hits say which sides a mod is for; the older fake left them out
            for h in out["hits"]:
                p = self.projects[h["project_id"]]
                h.update({k: p[k] for k in ("client_side", "server_side") if k in p})
        return out


@pytest.fixture
def pm(monkeypatch):
    fake = PersonalFake()
    monkeypatch.setattr(mods, "_get", fake)
    return fake


def world(admin, pm, on=True, **limits):
    """A custom-pack world (Lithium in the pack, applied) with the personal-extras switch on, and one assigned player, Josh."""
    sid = ready(admin, pm)
    if on:
        switch(admin, sid, True, **limits)
    pid, josh = player(admin, sid)
    return sid, pid, josh


def switch(admin, sid, on=True, **limits):
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    r = admin.c.put(f"/api/servers/{sid}", json={**s, "player_extras": on, **limits})
    assert r.status_code == 200, r.text


def add_own(josh, sid, project, kind="mod"):
    return josh.post(f"/api/play/{sid}/mine", json={"project": project, "kind": kind})


def anon(admin):
    """Someone with no sign-in at all: what Prism is."""
    return TestClient(admin.app, headers={"X-Mudhut": "1"})


def make_link(josh, sid):
    r = josh.post(f"/api/play/{sid}/mine/link")
    assert r.status_code == 200, r.text
    return r.json()["url"]


def path_of(url):
    return "/" + url.split("/", 3)[3]


def bare(admin):
    """What Prism is: no cookies, no Mudhut header, nothing but a URL."""
    return TestClient(admin.app)
