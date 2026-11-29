"""Container readiness: every enabled web listener must answer locally."""
import os
import sys
import urllib.request


def check(open_url=None) -> int:
    open_url = open_url or urllib.request.build_opener(urllib.request.ProxyHandler({})).open
    host = os.environ.get("MUDHUT_HOST", "0.0.0.0")
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1" if host == "0.0.0.0" else "[::1]"
    elif ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        ports = [(int(os.environ.get("MUDHUT_PORT", "8080")), "/api/state"),
                 (int(os.environ.get("MUDHUT_PLAYER_PORT", "8081")), "/play")]
        if not 1 <= ports[0][0] <= 65535 or not 0 <= ports[1][0] <= 65535:
            return 1
        for port, path in ports:
            if port:
                with open_url(f"http://{host}:{port}{path}", timeout=2) as response:
                    if response.status != 200:
                        return 1
        return 0
    except Exception:
        return 1


if __name__ == "__main__":
    sys.exit(check())
