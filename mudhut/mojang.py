"""Look up a Minecraft (Java) account by name, so whitelists hold real accounts."""
import re

import requests

from . import outbound

NAME_RE = re.compile(r"^[A-Za-z0-9_]{3,16}$")


class LookupError_(Exception):
    pass


def dashed(hex32: str) -> str:
    h = hex32.replace("-", "").lower()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def lookup(name: str, session: requests.Session | None = None) -> dict:
    """Return {"uuid": dashed uuid, "name": canonical name}."""
    name = name.strip()
    if not NAME_RE.match(name):
        raise LookupError_("Minecraft names are 3-16 letters, numbers or _")
    http = session or outbound
    try:
        r = http.get(f"https://api.mojang.com/users/profiles/minecraft/{name}", timeout=8)
    except requests.RequestException as e:
        raise LookupError_(f"couldn't reach Mojang: {e}") from e
    if r.status_code in (204, 404):
        raise LookupError_(f"no Minecraft account called {name}")
    if r.status_code != 200:
        raise LookupError_(f"Mojang lookup failed (HTTP {r.status_code})")
    data = r.json()
    return {"uuid": dashed(data["id"]), "name": data["name"]}


def name_of(uuid: str, session: requests.Session | None = None) -> str:
    """The account's current name. UUIDs never change; names can, so whitelists are
    keyed on the UUID and the name is refreshed from it now and then."""
    http = session or outbound
    hex32 = uuid.replace("-", "").lower()
    if not re.fullmatch(r"[0-9a-f]{32}", hex32):
        raise LookupError_("not a Minecraft UUID")
    try:
        r = http.get(f"https://sessionserver.mojang.com/session/minecraft/profile/{hex32}", timeout=8)
    except requests.RequestException as e:
        raise LookupError_(f"couldn't reach Mojang: {e}") from e
    if r.status_code in (204, 404):
        raise LookupError_("no Minecraft account with that UUID")
    if r.status_code != 200:
        raise LookupError_(f"Mojang lookup failed (HTTP {r.status_code})")
    return r.json()["name"]
