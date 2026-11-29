"""Direct, address-pinned outbound HTTP. No ambient proxies, cookies or DNS re-resolution.

Default: public HTTPS on port 443. The deployment administrator can opt exact
origins into internal access via MUDHUT_OUTBOUND_ALLOWLIST (comma separated).
Even an allowlisted name cannot reach link-local/metadata, multicast, unspecified,
translation or other reserved ranges. TLS always verifies the original hostname.
"""
import ipaddress
import os
import re
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import requests
import urllib3
from requests.structures import CaseInsensitiveDict
from urllib3.connection import HTTPConnection, HTTPSConnection


class PolicyError(requests.RequestException, ValueError):
    pass


INTERNAL = tuple(ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "::1/128", "fc00::/7"))
TRANSLATION = tuple(ipaddress.ip_network(n) for n in (
    "::/96", "::ffff:0:0/96", "64:ff9b::/96", "64:ff9b:1::/48", "2001::/32", "2002::/16"))
# Cloud control-plane endpoints are forbidden even when an exact internal origin is opted in.
CLOUD_PLATFORM = tuple(ipaddress.ip_network(n) for n in (
    "fd00:ec2::254/128", "fd20:ce::254/128", "168.63.129.16/32", "100.100.100.200/32"))
MAX_REDIRECTS = 5
MAX_RESPONSE = 8 * 1024 * 1024


def _parts(url):
    try:
        if not isinstance(url, str) or len(url) > 8192 or re.search(r"[\s\x00-\x1f\x7f\\]", url):
            raise ValueError
        u = urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname or u.username is not None or u.password is not None:
            raise ValueError
        if "%" in u.hostname or u.hostname.endswith("."):
            raise ValueError
        host = u.hostname.encode("idna").decode("ascii").lower()
        port = u.port if u.port is not None else (443 if u.scheme == "https" else 80)
        if not 1 <= port <= 65535:
            raise ValueError
        return u, host, port
    except (ValueError, UnicodeError):
        raise PolicyError("Outbound address must be a valid HTTP(S) URL without credentials") from None


def _origin(url):
    u, host, port = _parts(url)
    return u.scheme, host, port


def origin_text(url):
    scheme, host, port = _origin(url)
    host = f'[{host}]' if ':' in host else host
    suffix = '' if port == (443 if scheme == 'https' else 80) else f':{port}'
    return f'{scheme}://{host}{suffix}'


def blocked(url, reason, *, can_allow=True):
    origin = origin_text(url)  # never include webhook paths, query tokens or credentials
    guidance = (f"Set MUDHUT_OUTBOUND_ALLOWLIST='{origin}' in the Mudhut container environment after reviewing this service."
                if can_allow else 'MUDHUT_OUTBOUND_ALLOWLIST cannot authorize this address range; choose a permitted service.')
    return PolicyError(f'Blocked origin {origin}: {reason}. {guidance}')


def _allowlist():
    origins = set()
    for entry in os.environ.get("MUDHUT_OUTBOUND_ALLOWLIST", "").split(","):
        if not entry.strip():
            continue
        u, host, port = _parts(entry.strip())
        if u.path not in ("", "/") or u.query or u.fragment or "*" in host:
            raise PolicyError("MUDHUT_OUTBOUND_ALLOWLIST requires exact origins, without paths or wildcards")
        origins.add((u.scheme, host, port))
    return origins


def _allowed_ip(address, internal):
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified or any(ip in n for n in (*TRANSLATION, *CLOUD_PLATFORM)):
        return False
    if internal and any(ip in n for n in INTERNAL):
        return True
    return ip.is_global and not ip.is_reserved and not ip.is_loopback


def validate_url(url):
    u, host, port = _parts(url)
    internal = (u.scheme, host, port) in _allowlist()
    if not internal and (u.scheme != "https" or port != 443):
        raise blocked(url, 'Outbound requests require public https:// by default')
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host):
            raise PolicyError("Invalid outbound hostname")
        if host in ("localhost", "ip6-localhost") and not internal:
            raise blocked(url, 'Local outbound addresses require an administrator allowlist entry')
    else:
        if not _allowed_ip(host, internal):
            raise blocked(url, 'Outbound address is not permitted by the network policy', can_allow=_allowed_ip(host, True))
    return url


@dataclass(frozen=True)
class Target:
    host: str
    port: int
    scheme: str
    addresses: tuple[str, ...]


def target(url, resolve=None):
    validate_url(url)
    u, host, port = _parts(url)
    internal = (u.scheme, host, port) in _allowlist()
    try:
        literal = ipaddress.ip_address(host)
        addresses = [str(literal)]
    except ValueError:
        try:
            answers = (resolve or socket.getaddrinfo)(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
            addresses = list(dict.fromkeys(a[4][0] for a in answers))
        except OSError:
            raise PolicyError(f"Could not resolve outbound host {host}") from None
    if not addresses or not all(_allowed_ip(a, internal) for a in addresses):
        raise blocked(url, f'Outbound host {host} resolves to a forbidden or unavailable address',
                      can_allow=bool(addresses) and all(_allowed_ip(a, True) for a in addresses))
    addresses.sort(key=lambda a: ipaddress.ip_address(a).version)
    return Target(host, port, u.scheme, tuple(addresses))


class _PinnedSocket:
    def _new_conn(self):
        # self.host is already a validated literal IP. Never resolve the original name again.
        ip = ipaddress.ip_address(self.host)
        sock = socket.socket(socket.AF_INET6 if ip.version == 6 else socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(self.timeout)
            for option in self.socket_options or ():
                sock.setsockopt(*option)
            sock.connect((str(ip), self.port))
            if ipaddress.ip_address(sock.getpeername()[0]) != ip:
                raise PolicyError("Outbound connection peer does not match its validated address")
            return sock
        except BaseException:
            sock.close()
            raise


class PinnedHTTPConnection(_PinnedSocket, HTTPConnection):
    pass


class PinnedHTTPSConnection(_PinnedSocket, HTTPSConnection):
    pass


class _HTTPPool(urllib3.HTTPConnectionPool):
    ConnectionCls = PinnedHTTPConnection


class _HTTPSPool(urllib3.HTTPSConnectionPool):
    ConnectionCls = PinnedHTTPSConnection


def request(method, url, *, headers=None, params=None, data=None, json=None, timeout=15,
            stream=False, allow_redirects=None):
    """Small requests-compatible surface; streaming callers must close the response."""
    method = method.upper()
    validate_url(url)
    follow = method == "GET" if allow_redirects is None else allow_redirects
    prepared = requests.Request(method, url, params=params, headers=headers, data=data, json=json).prepare()
    url, body, headers = prepared.url, prepared.body, dict(prepared.headers)
    if isinstance(body, str):
        body = body.encode("utf-8")
    for hop in range(MAX_REDIRECTS + 1):
        dest = target(url)
        ip = dest.addresses[0]
        host_header = f"[{dest.host}]" if ":" in dest.host else dest.host
        if dest.port != (443 if dest.scheme == "https" else 80):
            host_header += f":{dest.port}"
        headers = {k: v for k, v in headers.items() if k.lower() not in ("host", "proxy-authorization", "cookie")}
        headers["Host"] = host_header
        if isinstance(timeout, tuple):
            timer = urllib3.Timeout(connect=timeout[0], read=timeout[1])
        else:
            timer = urllib3.Timeout(connect=timeout, read=timeout)
        if dest.scheme == "https":
            pool = _HTTPSPool(ip, dest.port, timeout=timer, cert_reqs="CERT_REQUIRED",
                              ca_certs=os.environ.get("MUDHUT_OUTBOUND_CA_FILE") or requests.certs.where(),
                              server_hostname=dest.host, assert_hostname=dest.host)
        else:
            pool = _HTTPPool(ip, dest.port, timeout=timer)
        try:
            raw = pool.urlopen(method, urlsplit(url)._replace(scheme="", netloc="", fragment="").geturl() or "/",
                               body=body, headers=headers, redirect=False, retries=False,
                               preload_content=False, decode_content=False)
        except (urllib3.exceptions.HTTPError, OSError) as e:
            pool.close()
            if isinstance(e, (socket.timeout, urllib3.exceptions.TimeoutError)):
                raise requests.Timeout(f"Outbound host {dest.host} timed out") from None
            raise requests.ConnectionError(f"Could not connect to outbound host {dest.host}") from None
        if follow and raw.status in (301, 302, 303, 307, 308):
            location = raw.headers.get("Location")
            raw.close()
            pool.close()
            if not location or hop == MAX_REDIRECTS:
                raise PolicyError("Outbound redirect has no destination or exceeds the hop limit")
            nxt = urljoin(url, location)
            validate_url(nxt)
            if _origin(nxt) != _origin(url):
                headers = {k: v for k, v in headers.items() if k.lower() != "authorization"}
            url = nxt
            continue
        response = requests.Response()
        response.status_code, response.headers = raw.status, CaseInsensitiveDict(raw.headers)
        response.url, response.raw = url, raw
        response.encoding = requests.utils.get_encoding_from_headers(response.headers)
        original_close = response.close

        def close():
            original_close()
            pool.close()

        response.close = close
        if not stream:
            try:
                chunks, total = [], 0
                for chunk in response.iter_content(65536):
                    total += len(chunk)
                    if total > MAX_RESPONSE:
                        raise PolicyError("Outbound response exceeds the size limit")
                    chunks.append(chunk)
                response._content = b"".join(chunks)
                response._content_consumed = True
            finally:
                response.close()
        return response
    raise PolicyError("Outbound redirect limit exceeded")


def get(url, **kwargs):
    return request("GET", url, **kwargs)


def post(url, **kwargs):
    return request("POST", url, **kwargs)
