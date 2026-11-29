"""Phone alerts: send Mudhut's alerts to a webhook (Discord, ntfy, or any URL that takes JSON).

The address of a webhook is a password (anyone holding it can post as Mudhut), so it is never put in an error
message, a log line or an API answer: only its host is shown."""
import ipaddress
import re
import socket
from urllib.parse import urlsplit

import requests

from . import outbound

FORMATS = ("ntfy", "discord", "json")
TIMEOUT = 6


class PushError(ValueError):
    pass


def host_of(url: str) -> str:
    return urlsplit(url).hostname or ""


BACK = "That address points back at this machine or a reserved range"


def _ip(text: str):
    """The address object when `text` is an IP address, else None (a host name)."""
    try:
        return ipaddress.ip_address(text.split("%")[0].strip("[]"))
    except ValueError:
        return None


def _reserved(a) -> bool:
    return a.is_loopback or a.is_link_local or a.is_unspecified or a.is_multicast or a.is_reserved


def check_target(host: str, resolve=socket.getaddrinfo) -> None:
    try:
        outbound.target(f"https://[{host}]/" if ":" in host else f"https://{host}/", resolve=resolve)
    except outbound.PolicyError as e:
        raise PushError(str(e)) from None


def valid(url: str) -> str:
    """Public HTTPS by default; exact internal origins require the deployment allowlist."""
    url = (url or "").strip()
    if len(url) > 500:
        raise PushError("That address is too long")
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise PushError("The address must start with https://")
    if u.username or u.password:
        raise PushError("Put the access token in the path or as part of the topic, not as a user name and password")
    if re.search(r"[\s\x00-\x1f]", url):
        raise PushError("The address cannot contain spaces")
    try:
        outbound.validate_url(url)
    except outbound.PolicyError as e:
        raise PushError(str(e)) from None
    return url


def _ascii(text: str) -> str:
    """A header value: plain printable ASCII on one line (a line break would make the request fail)."""
    return re.sub(r"[^\x20-\x7e]", "", text).strip()[:200] or "Mudhut"


def build(fmt: str, title: str, text: str, level: str = "warn") -> dict:
    """The keyword arguments for requests.post for this format."""
    if fmt == "discord":
        # allowed_mentions empty: a server called "@everyone" must not ping everyone
        return {"json": {"content": f"**{title}**\n{text}"[:1900], "allowed_mentions": {"parse": []}}}
    if fmt == "json":
        return {"json": {"title": title, "message": text, "level": level}}
    return {"data": text[:1900].encode("utf-8"),
            "headers": {"Title": _ascii(title), "Priority": "high" if level == "bad" else "low" if level == "info" else "default",
                        "Tags": "rotating_light" if level == "bad" else "video_game" if level == "info" else "warning"}}


def send(url: str, fmt: str, title: str, text: str, level: str = "warn", post=None, resolve=None) -> None:
    if fmt not in FORMATS:
        raise PushError("Unknown format")
    url = valid(url)
    try:
        if post is not None and resolve is not None:
            check_target(urlsplit(url).hostname, resolve)
        r = (post or outbound.post)(url, timeout=TIMEOUT, allow_redirects=False, **build(fmt, title, text, level))
    except outbound.PolicyError as e:
        raise PushError(str(e)) from None
    except requests.RequestException as e:
        raise PushError(f"Could not reach {host_of(url)} ({type(e).__name__})") from None      # never the URL itself
    if r.status_code >= 400:
        raise PushError(f"{host_of(url)} answered {r.status_code}")
    if 300 <= r.status_code < 400:
        raise PushError(f"{host_of(url)} sent us somewhere else; use its final address")
