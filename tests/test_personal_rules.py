"""0.53 personal extras: the rules, on their own. What Modrinth's side fields allow, which download addresses are
trusted, and how link tokens are made. (The routes that use them are in test_personal_extras.py / test_personal_links.py.)"""
import hashlib

import pytest

from mudhut import personal


def p(client="required", server="unsupported", **kw):
    out = {"id": "ABCDEF", "title": "Thing"}
    if client is not None:
        out["client_side"] = client
    if server is not None:
        out["server_side"] = server
    return {**out, **kw}


# ---- Modrinth's "client side" / "server side" decide; nothing is guessed --------------------------------------
@pytest.mark.parametrize("client,server", [("required", "unsupported"), ("optional", "unsupported"),
                                           ("required", "optional"), ("optional", "optional")])
def test_a_clean_client_mod_is_allowed(client, server):
    assert personal.side_verdict(p(client, server))[0] == "ok"


@pytest.mark.parametrize("client", ["required", "optional", "unsupported"])
def test_a_mod_the_server_needs_is_refused_whatever_the_client_says(client):
    verdict, why = personal.side_verdict(p(client, "required"))
    assert verdict == "refuse" and "server" in why.lower()


@pytest.mark.parametrize("server", ["optional"])
def test_a_server_side_only_mod_is_refused_because_there_is_nothing_to_install(server):
    verdict, why = personal.side_verdict(p("unsupported", server))
    assert verdict == "refuse" and "server" in why.lower()


@pytest.mark.parametrize("client,server", [
    (None, None), ("required", None), (None, "unsupported"),            # a field missing
    ("unknown", "unknown"), ("required", "unknown"), ("", ""), ("maybe", "optional"),   # empty or not one of the three
    ("unsupported", "unsupported"),                                       # contradictory: not for the client, not for the server
])
def test_missing_or_contradictory_sides_are_unclear_and_never_guessed_as_client_only(client, server):
    verdict, why = personal.side_verdict(p(client, server))
    assert verdict == "unclear"
    assert why and "stop you joining" in why


def test_the_side_fields_are_read_as_given_not_through_the_pack_builders_guess():
    """mods._side turns a missing field into "required"; here a missing field must stay missing."""
    assert personal.side_verdict({"id": "ABCDEF", "title": "No Sides"})[0] == "unclear"


# ---- only Modrinth's CDN, only over HTTPS --------------------------------------------------------------------
@pytest.mark.parametrize("url", ["https://cdn.modrinth.com/data/AAAAAA/versions/x/file.jar",
                                 "https://cdn.modrinth.com:443/data/x.jar"])
def test_modrinths_cdn_is_trusted(url):
    assert personal.trusted_cdn(url)


@pytest.mark.parametrize("url", [
    "http://cdn.modrinth.com/data/x.jar",                       # not HTTPS
    "https://evil.example/data/x.jar",
    "https://cdn.modrinth.com.evil.example/x.jar",              # look-alike host
    "https://evilcdn.modrinth.com/x.jar", "https://modrinth.com/x.jar", "https://api.modrinth.com/v2/x",
    "https://cdn.modrinth.com@evil.example/x.jar",              # credentials trick
    "https://user:pw@cdn.modrinth.com/x.jar",
    "https://cdn.modrinth.com:8443/x.jar",                      # another port
    "https://evil.example/cdn.modrinth.com/x.jar",
    "//cdn.modrinth.com/x.jar", "ftp://cdn.modrinth.com/x.jar", "file:///etc/passwd", "", "cdn.modrinth.com/x.jar",
    "https://cdn.modrinth.com\\@evil.example/x.jar", "https://cdn.modrinth.com/x.jar\n", " https://cdn.modrinth.com/x.jar",
])
def test_anything_else_is_refused(url):
    assert not personal.trusted_cdn(url)


# ---- link tokens --------------------------------------------------------------------------------------------
def test_a_token_has_at_least_32_bytes_of_randomness_and_no_structure():
    seen = {personal.new_token() for _ in range(200)}
    assert len(seen) == 200
    for t in seen:
        assert len(t) >= 43                       # 32 bytes in URL-safe base64, no padding
        assert all(c.isalnum() or c in "-_" for c in t)


def test_only_a_hash_is_ever_kept():
    t = personal.new_token()
    h = personal.hash_token(t)
    assert h == hashlib.sha256(t.encode()).hexdigest() and t not in h and len(h) == 64
    assert personal.hash_token(t + "x") != h


@pytest.mark.parametrize("bad", ["", "short", "a" * 10, "a" * 200, "../etc/passwd", "a b" + "c" * 50, "é" * 50, "%2e%2e" + "a" * 40])
def test_a_malformed_token_is_never_looked_up(bad):
    assert not personal.token_shape_ok(bad)


def test_a_made_token_has_the_right_shape():
    assert personal.token_shape_ok(personal.new_token())
