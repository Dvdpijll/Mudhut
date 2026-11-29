"""The Getting started checklist on the Overview page: what a new install still needs before friends can join.

Each step is worked out from what Mudhut already knows (domain, servers, players, backups) plus two live checks:
- DNS: does a made-up name under the domain resolve? That only works with the wildcard record players need.
- From the internet (only when the admin presses the button): mcsrvstat.us, a free public status checker, is asked
  to connect to one server's address. That is the only way to see past the home router; nothing else is sent.
"""
from __future__ import annotations

import ipaddress
import json
import socket
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

STATUS_API = "https://api.mcsrvstat.us/3/"
DNS_PROBE = "mudhut-dns-check"          # any name works with a wildcard record, and no real server is called this
DNS_TTL = 300                           # the Overview refreshes often; DNS is asked at most every 5 minutes
# What the internet sees can differ from this host's own resolver (a home DNS override, a stale cache), so the
# answer is also asked of two public resolvers over HTTPS. Only the made-up probe name is sent.
PUBLIC_DNS = ("https://cloudflare-dns.com/dns-query", "https://dns.google/resolve")

_dns_cache: dict[str, tuple[float, dict]] = {}


def default_resolve(host: str) -> list[str]:
    return sorted({ai[4][0] for ai in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)})


def default_public_resolve(host: str) -> dict[str, Optional[list[str]]]:
    """resolver -> its A/AAAA answers ([] = the name doesn't exist there), or None when it couldn't be asked."""
    def ask(url: str) -> Optional[list[str]]:
        ips: set[str] = set()
        try:
            for rtype in ("A", "AAAA"):
                req = urllib.request.Request(f"{url}?name={urllib.parse.quote(host)}&type={rtype}",
                                             headers={"accept": "application/dns-json"})
                with urllib.request.urlopen(req, timeout=4) as r:
                    data = json.loads(r.read(100_000))
                ips |= {a["data"] for a in data.get("Answer") or [] if a.get("type") in (1, 28)}
        except Exception:  # noqa: BLE001 - offline, blocked or slow: this resolver just doesn't count
            return None
        return sorted(ips)
    with ThreadPoolExecutor(max_workers=len(PUBLIC_DNS)) as ex:
        return dict(zip(PUBLIC_DNS, ex.map(ask, PUBLIC_DNS)))


def default_status(address: str, version: str) -> dict:
    req = urllib.request.Request(STATUS_API + urllib.parse.quote(address, safe=".-:"),
                                 headers={"User-Agent": f"Mudhut/{version} (getting-started check)"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read(1_000_000))


def _is_private(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    return not a.is_global          # home networks and carrier-grade NAT (where port forwarding can't work)


_dns_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="dns-check")   # bounded: stuck lookups queue, never pile up


def check_dns(domain: str, resolve: Callable[[str], list[str]] = default_resolve, *, fresh: bool = False,
              now: Optional[float] = None, timeout: float = 4,
              public_resolve: Optional[Callable[[str], dict]] = None) -> dict:
    """{state, detail, ips} for the wildcard record. Never raises; a slow resolver counts as 'no answer'.
    public_resolve (see default_public_resolve) gives the internet's view; without it only this host's is used."""
    now = time.time() if now is None else now
    hit = _dns_cache.get(domain)
    if hit and not fresh and now - hit[0] < DNS_TTL:
        return hit[1]
    host = f"{DNS_PROBE}.{domain}"
    try:   # a shared, small pool: a stuck lookup is left behind instead of holding the page past `timeout`
        ips = _dns_pool.submit(resolve, host).result(timeout=timeout)
    except Exception:  # noqa: BLE001 - NXDOMAIN, timeouts and resolver errors all mean "not set up yet"
        ips = []
    public: dict = {}
    if public_resolve:
        try:
            public = {k: v for k, v in public_resolve(host).items() if v is not None}
        except Exception:  # noqa: BLE001
            public = {}
    outside = sorted({ip for v in public.values() for ip in v})
    if public and outside and not all(_is_private(ip) for ip in outside):
        missing = [k.split("/")[2] for k, v in public.items() if not v]
        if missing:     # one public resolver finds it, another says it doesn't exist: friends will see it come and go
            out = {"state": "warn", "ips": outside,
                   "detail": f"*.{domain} only works some of the time from the internet: {', '.join(missing)} says "
                             f"it doesn't exist, others find {', '.join(outside)}. This usually means a CNAME to a "
                             "dynamic-DNS name (like tplinkdns.com or no-ip) whose provider isn't answering reliably. "
                             f"Pointing *.{domain} straight at your public IP (an A record, kept up to date by a DDNS "
                             "updater at your DNS provider) fixes it."}
        elif ips and all(_is_private(ip) for ip in ips):
            out = {"state": "done", "ips": outside,
                   "detail": f"*.{domain} points at {', '.join(outside)} from the internet. Inside your network it "
                             f"points at {', '.join(ips)} (a local DNS override), which is fine."}
        else:
            out = {"state": "done", "ips": outside, "detail": f"*.{domain} points at {', '.join(outside)}."}
    elif public and not outside and ips:
        out = {"state": "warn", "ips": ips,
               "detail": f"*.{domain} points at {', '.join(ips)} on your network, but public DNS doesn't know it, so "
                         f"friends elsewhere can't find your servers. Add the *.{domain} record at your DNS provider, "
                         "pointing at your public IP address."}
    elif not ips:
        out = {"state": "todo", "ips": [],
               "detail": f"Nothing answers for *.{domain} yet. At your DNS provider, add an A record named "
                         f"*.{domain} (a wildcard) pointing at your public IP address. It can take a few minutes to work."}
    elif all(_is_private(ip) for ip in ips):
        out = {"state": "warn", "ips": ips,
               "detail": f"*.{domain} points at {', '.join(ips)}, a home-network address. That works for people in "
                         "your house; for friends elsewhere, point it at your public IP instead."}
    else:
        out = {"state": "done", "ips": ips, "detail": f"*.{domain} points at {', '.join(ips)}."}
    _dns_cache[domain] = (now, out)
    return out


def outside_check(address: str, version: str, status: Callable[[str, str], dict] = default_status,
                  asleep: bool = False) -> dict:
    """Ask the public checker to reach address on the Minecraft port. {ok, detail, address, at}."""
    at = time.time()
    try:
        r = status(address, version)
    except Exception as e:  # noqa: BLE001
        return {"ok": None, "address": address, "at": at,
                "detail": f"Couldn't ask the checker ({type(e).__name__}). Try again in a minute."}
    if r.get("online"):
        pl = r.get("players") or {}
        who = f", {pl.get('online', 0)}/{pl.get('max', '?')} players" if pl else ""
        return {"ok": True, "address": address, "at": at,
                "detail": f"Reached {address} from the internet{(' - ' + str(r['version'])) if r.get('version') else ''}{who}."}
    dns_err = next((e.get("message", "") for e in r.get("debug", {}).get("errors") or []
                    if e.get("type") == "ip"), "") if isinstance(r.get("debug"), dict) else ""
    if dns_err:
        return {"ok": False, "address": address, "at": at,
                "detail": f"The checker couldn't look up {address}: public DNS didn't return an address for it. "
                          "That's a DNS problem, not your router - see the step above."}
    hint = (" The server is asleep, and a sleeping server can look offline to a checker even when everything is fine:"
            " start it and check again." if asleep else "")
    return {"ok": False, "address": address, "at": at,
            "detail": f"The checker couldn't reach {address} from the internet. Usually port 25565 isn't forwarded "
                      "to this host on your home router, or the address points somewhere else." + hint}


def build(*, domain: str, dns: Optional[dict], router_state: Optional[str], servers: list[dict], players: int,
          backups_ok: int, alerts_on: bool, public_url: str, outside: Optional[dict]) -> list[dict]:
    """The steps in order. servers: [{id, name, address, created}] where created = its container exists."""
    first = servers[0] if servers else None
    created = [s for s in servers if s["created"]]
    steps = []

    def step(key, title, state, detail, action=None, optional=False):
        steps.append({"key": key, "title": title, "state": state, "detail": detail, "action": action, "optional": optional})

    step("domain", "Choose a domain for server addresses", "done" if domain else "todo",
         f"Servers get addresses like survival.{domain}." if domain else
         "Each server gets its own address under one domain, e.g. survival.mc.example.com. Set it in Mudhut settings.",
         None if domain else {"kind": "settings"})
    if domain:
        step("dns", "Point the domain at this host", dns["state"], dns["detail"], {"kind": "recheck"})
    else:
        step("dns", "Point the domain at this host", "todo", "Choose a domain first.")
    step("router", "Player router is running",
         "done" if router_state == "running" else "todo",
         "mc-router sends each player to the right server on port 25565 and wakes sleeping ones." if router_state == "running" else
         ("mc-router isn't running, so nobody can join. On the host, in Mudhut's folder, run: docker compose up -d"
          if router_state else "Mudhut can't see mc-router (the container called mudhut-router). Start it with: docker compose up -d"))
    step("server", "Add your first server", "done" if servers else "todo",
         f"{len(servers)} server{'s' if len(servers) != 1 else ''} so far." if servers else
         "Start a fresh world, pick a modpack, or import a world you already have.",
         None if servers else {"kind": "add"})
    step("started", "Start it", "done" if created else "todo",
         "It has been created and started." if created else
         "Open the server and press Apply & start. The first start downloads Minecraft, so give it a few minutes.",
         {"kind": "server", "id": first["id"]} if first and not created else None)
    if not created:
        step("outside", "Check that friends can reach it", "todo", "Start a server first.")
    elif outside is None or outside.get("ok") is None:
        step("outside", "Check that friends can reach it", "todo",
             (outside["detail"] + " " if outside else "") +
             "Press the button to ask mcsrvstat.us, a free public checker, to connect to your server from the internet.",
             {"kind": "outside"})
    else:
        step("outside", "Check that friends can reach it", "done" if outside["ok"] else "warn", outside["detail"], {"kind": "outside"})
    https = public_url.startswith("https://")
    step("https", "Put the player page online with HTTPS",
         "done" if https else ("warn" if public_url else "todo"),
         f"Friends sign in at {public_url}." if https else
         (f"{public_url} isn't HTTPS. Browsers only allow installing the app and notifications on HTTPS pages."
          if public_url else
          "The player page (sign-in, server list, wake button) is the part that's safe to put online. Put it behind a "
          "reverse proxy with HTTPS (Caddy, Nginx Proxy Manager, a Cloudflare tunnel), then add its address in settings."),
         None if https else {"kind": "settings"})
    step("invite", "Invite a friend", "done" if players else "todo",
         f"{players} player{'s' if players != 1 else ''} added." if players else
         "Add a player and send them their link. They sign in, see your servers and can wake one up.",
         None if players else {"kind": "players"})
    step("backup", "Take a first backup", "done" if backups_ok else "todo",
         "Backups are working." if backups_ok else
         "Backups run on a schedule once a server is up; take one now from its Backups tab to see it work.",
         {"kind": "server", "id": created[0]["id"], "tab": "backups"} if created and not backups_ok else None)
    step("alerts", "Get told when something goes wrong", "done" if alerts_on else "todo",
         "Alerts are on." if alerts_on else
         "Turn on email, phone (ntfy or Discord) or browser notifications in settings, so a crash or a failed backup "
         "doesn't go unnoticed.", None if alerts_on else {"kind": "settings"}, optional=True)
    return steps
