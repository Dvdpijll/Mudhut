"""Outbound policy regression and transport tests; no public network required."""
import io
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from mudhut import ai, pack_snapshots, push


@pytest.fixture
def local_http():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append((self.path, self.headers.get("Host")))
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    yield f"http://127.0.0.1:{server.server_port}", calls
    server.shutdown()
    server.server_close()
    worker.join()


def test_original_loopback_packwiz_probe_is_blocked(local_http, monkeypatch):
    monkeypatch.delenv("MUDHUT_OUTBOUND_ALLOWLIST", raising=False)
    url, calls = local_http
    with pytest.raises((ValueError, requests.RequestException)):
        pack_snapshots._fetch(url + "/pack.toml")
    assert not calls


@pytest.mark.parametrize("url", ["http://192.168.1.5:8080/x", "https://10.1.2.3/x", "http://example.com/x"])
@pytest.mark.parametrize("valid,error", [(push.valid, push.PushError), (ai.valid_url, ai.AIError)])
def test_webhook_and_ai_defaults_refuse_http_or_internal(valid, error, url, monkeypatch):
    monkeypatch.delenv("MUDHUT_OUTBOUND_ALLOWLIST", raising=False)
    with pytest.raises(error):
        valid(url)


def test_explicit_internal_origin_and_redirect_are_rechecked(local_http, monkeypatch):
    from mudhut import outbound
    url, calls = local_http
    monkeypatch.setenv("MUDHUT_OUTBOUND_ALLOWLIST", url)
    assert outbound.get(url + "/file").json() == {"ok": True}
    assert pack_snapshots._fetch(url + "/pack.toml") == b'{"ok":true}'
    assert calls[-1][1] == url.removeprefix("http://")
    with pytest.raises(outbound.PolicyError):
        outbound.get(url + "/redirect")
    assert len(calls) == 3  # no request to metadata


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.1", "172.16.1.1", "192.168.1.1", "169.254.169.254",
                               "100.100.100.200", "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fc00::1",
                               "::ffff:127.0.0.1", "64:ff9b::7f00:1"])
def test_dns_private_and_translation_addresses_are_denied(ip):
    from mudhut import outbound
    with pytest.raises(outbound.PolicyError):
        outbound.target("https://packs.example/pack.toml", resolve=lambda *a, **kw: [(socket.AF_INET, 1, 6, "", (ip, 443))])


def test_mixed_dns_answers_fail_closed_and_resolution_failure_is_not_ignored():
    from mudhut import outbound
    with pytest.raises(outbound.PolicyError):
        outbound.target("https://packs.example/x", resolve=lambda *a, **kw: [
            (socket.AF_INET, 1, 6, "", ("8.8.8.8", 443)), (socket.AF_INET, 1, 6, "", ("127.0.0.1", 443))])
    with pytest.raises(outbound.PolicyError):
        outbound.target("https://packs.example/x", resolve=lambda *a, **kw: [])


def test_dns_rebinding_cannot_change_the_connection_and_peer_is_checked(monkeypatch):
    from mudhut import outbound
    resolutions, connects = [], []

    def resolve(*a, **kw):
        resolutions.append(a)
        ip = "8.8.8.8" if len(resolutions) == 1 else "127.0.0.1"
        return [(socket.AF_INET, 1, 6, "", (ip, 443))]

    class Sock:
        def settimeout(self, value): pass
        def setsockopt(self, *args): pass
        def connect(self, address): connects.append(address)
        def getpeername(self): return ("8.8.8.8", 443)
        def close(self): pass

    monkeypatch.setattr(outbound.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(outbound.socket, "socket", lambda *a, **kw: Sock())
    dest = outbound.target("https://packs.example/file")
    conn = outbound.PinnedHTTPSConnection(dest.addresses[0], port=443, timeout=1)
    conn._new_conn().close()
    assert len(resolutions) == 1
    assert connects == [("8.8.8.8", 443)]
    monkeypatch.setattr(Sock, "getpeername", lambda self: ("127.0.0.1", 443))
    with pytest.raises(outbound.PolicyError):
        conn._new_conn()


@pytest.mark.parametrize("entry", ["*", "http://internal/path", "http://user:pw@internal", "http://internal?x=1"])
def test_allowlist_has_exact_origins_only(entry, monkeypatch):
    from mudhut import outbound
    monkeypatch.setenv("MUDHUT_OUTBOUND_ALLOWLIST", entry)
    with pytest.raises(outbound.PolicyError):
        outbound.validate_url("https://example.com/x")


def test_tls_verifies_original_name_and_chain_with_a_pinned_address(tmp_path, monkeypatch):
    import datetime
    import ssl
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    from mudhut import outbound

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "packs.internal")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("packs.internal")]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True).sign(key, hashes.SHA256()))
    cert_path, key_path = tmp_path / "ca.pem", tmp_path / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers["Host"])
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"verified")
        def log_message(self, *a): pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_path, key_path)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"https://packs.internal:{server.server_port}"
    wrong = f"https://wrong.internal:{server.server_port}"
    monkeypatch.setenv("MUDHUT_OUTBOUND_ALLOWLIST", f"{origin},{wrong}")
    monkeypatch.setenv("MUDHUT_OUTBOUND_CA_FILE", str(cert_path))
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    monkeypatch.setattr(outbound.socket, "getaddrinfo", lambda *a, **kw: [
        (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", server.server_port))])
    try:
        assert outbound.get(origin + "/file", headers={"Host": "wrong.internal"}).content == b"verified"
        assert seen == [f"packs.internal:{server.server_port}"]
        with pytest.raises(requests.ConnectionError):
            outbound.get(wrong + "/file")
        monkeypatch.delenv("MUDHUT_OUTBOUND_CA_FILE")
        with pytest.raises(requests.ConnectionError):
            outbound.get(origin + "/file")
        assert len(seen) == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_allowlisting_does_not_enable_metadata(monkeypatch):
    from mudhut import outbound
    monkeypatch.setenv("MUDHUT_OUTBOUND_ALLOWLIST", "http://169.254.169.254")
    with pytest.raises(outbound.PolicyError):
        outbound.target("http://169.254.169.254/latest/meta-data/")


@pytest.mark.parametrize("address", ["fd00:ec2::254", "fd20:ce::254", "168.63.129.16"])
def test_cloud_platform_endpoints_are_denied_even_when_allowlisted(address, monkeypatch):
    from mudhut import outbound
    host = f"[{address}]" if ":" in address else address
    monkeypatch.setenv("MUDHUT_OUTBOUND_ALLOWLIST", f"https://{host}")
    with pytest.raises(outbound.PolicyError):
        outbound.target(f"https://{host}/")
    monkeypatch.setenv("MUDHUT_OUTBOUND_ALLOWLIST", "https://internal.example")
    with pytest.raises(outbound.PolicyError):
        outbound.target("https://internal.example/", resolve=lambda *a, **kw: [
            (socket.AF_INET6 if ":" in address else socket.AF_INET, 1, 6, "", (address, 443))])
