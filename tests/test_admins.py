"""More than one admin: invite links, reset links, sign out everywhere, removal rules."""
from fastapi.testclient import TestClient

from mudhut.main import player_only


def token_of(link_path):
    return link_path.rsplit("/", 1)[1]


def accept(admin, link_path, password="a brand new pw"):
    c = TestClient(admin.app, headers={"X-Mudhut": "1"})
    r = c.get(link_path, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/#admin-invite={token_of(link_path)}"
    r = c.post("/api/admin-invite", json={"token": token_of(link_path), "password": password})
    assert r.status_code == 200, r.text
    return c


def test_invite_a_second_admin(admin):
    r = admin.c.post("/api/admins", json={"username": "sam"})
    assert r.status_code == 200, r.text
    link = r.json()["link_path"]
    rows = {a["username"]: a for a in admin.c.get("/api/admins").json()}
    assert rows["sam"]["has_password"] is False and rows["sam"]["link_open"] and rows["sam"]["added_by"] == "admin"
    assert rows["admin"]["you"] is True
    # nobody can sign in as a pending admin
    anon = TestClient(admin.app, headers={"X-Mudhut": "1"})
    assert anon.post("/api/login", json={"username": "sam", "password": ""}).status_code == 422
    assert anon.post("/api/login", json={"username": "sam", "password": "x"}).status_code == 401
    peek = anon.post("/api/admin-invite", json={"token": token_of(link)}).json()
    assert peek == {"username": "sam", "reset": False}
    sam = accept(admin, link)
    assert sam.get("/api/state").json()["user"] == "sam"
    assert sam.get("/api/servers").status_code == 200
    # the link works once
    again = TestClient(admin.app, headers={"X-Mudhut": "1"})
    assert again.post("/api/admin-invite", json={"token": token_of(link), "password": "another pw 123"}).status_code == 404
    assert again.post("/api/login", json={"username": "Sam", "password": "a brand new pw"}).status_code == 200


def test_reset_link_and_sign_out_everywhere(admin):
    sam = accept(admin, admin.c.post("/api/admins", json={"username": "sam"}).json()["link_path"])
    link = admin.c.post("/api/admins/sam/link").json()["link_path"]
    assert sam.get("/api/servers").status_code == 200            # old password/sessions work until it's used
    other = accept(admin, link, "second password")
    assert sam.get("/api/servers").status_code == 401            # using the reset signs out the rest
    assert other.get("/api/servers").status_code == 200
    admin.c.post("/api/admins/sam/sign-out")
    assert other.get("/api/servers").status_code == 401
    # signing yourself out everywhere keeps this browser in
    assert admin.c.post("/api/admins/admin/sign-out").status_code == 200
    assert admin.c.get("/api/servers").status_code == 200


def test_removal_rules(admin):
    assert admin.c.delete("/api/admins/admin").status_code == 400          # not yourself
    admin.c.post("/api/admins", json={"username": "sam"})                  # pending, can't sign in
    sam_link = admin.c.post("/api/admins/sam/link").json()["link_path"]
    assert admin.c.delete("/api/admins/sam").status_code == 200
    anon = TestClient(admin.app, headers={"X-Mudhut": "1"})
    assert anon.post("/api/admin-invite", json={"token": token_of(sam_link)}).status_code == 404
    kim = accept(admin, admin.c.post("/api/admins", json={"username": "kim"}).json()["link_path"])
    assert kim.delete("/api/admins/admin").status_code == 200
    assert admin.c.get("/api/servers").status_code == 401                 # removed = signed out
    kim.post("/api/admins", json={"username": "pending1"})
    # kim is now the only admin who can sign in: the pending one doesn't count
    assert kim.delete("/api/admins/pending1").status_code == 200
    kim2 = kim.post("/api/admins", json={"username": "solo"})
    assert kim2.status_code == 200


def test_names_and_the_player_port(admin):
    assert admin.c.post("/api/admins", json={"username": "ADMIN"}).status_code == 409
    assert admin.c.post("/api/admins", json={"username": "bad name!"}).status_code == 400
    link = admin.c.post("/api/admins", json={"username": "sam"}).json()["link_path"]
    pub = TestClient(player_only(admin.app), headers={"X-Mudhut": "1"})
    assert pub.get(link, follow_redirects=False).status_code == 404        # admin links never on the public port
    assert pub.post("/api/admins", json={"username": "x"}).status_code == 404


def test_wrong_tokens_are_throttled(admin):
    anon = TestClient(admin.app, headers={"X-Mudhut": "1"})
    codes = [anon.post("/api/admin-invite", json={"token": "x" * 20}).status_code for _ in range(12)]
    assert codes[0] == 404 and codes[-1] == 429
