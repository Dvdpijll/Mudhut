"""Is there a newer Mudhut? Asks the project's public GitHub releases page - nothing about your install is sent.

Off with one switch (Settings > Updates, or MUDHUT_UPDATE_REPO empty). Release notes come from a web page we
don't control, so they are only ever shown as plain text.
"""
import json
import re
import time
import urllib.request
from typing import Callable, Optional

CHECK_EVERY = 12 * 3600          # how often the background check asks
RETRY_AFTER_ERROR = 3600
REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}$")


def default_get(url: str, headers: dict) -> bytes:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=6) as r:
        return r.read(1_000_000)


def parse_version(v: str) -> Optional[tuple]:
    m = re.match(r"^v?(\d+(?:\.\d+){0,3})", (v or "").strip())
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def is_newer(latest: str, current: str) -> bool:
    a, b = parse_version(latest), parse_version(current)
    if a is None or b is None:
        return False
    n = max(len(a), len(b))
    left, right = a + (0,) * (n - len(a)), b + (0,) * (n - len(b))
    if left != right:
        return left > right
    def prerelease(v):
        prefix = re.match(r"^v?\d+(?:\.\d+){0,3}", v.strip())
        rest = v.strip()[prefix.end():].split("+", 1)[0]
        if not rest:
            return (1, ())  # a stable version follows every prerelease of the same base
        return (0, tuple((0, int(part)) if part.isdecimal() else (1, part)
                         for part in rest.removeprefix("-").split(".")))
    return prerelease(latest) > prerelease(current)


def fetch_latest(repo: str, current: str, get: Callable[[str, dict], bytes] = default_get) -> dict:
    """The newest published release: {version, name, url, notes, published}. Raises ValueError/OSError on trouble."""
    if not REPO_RE.match(repo or "") or any(part.strip(".") == "" for part in repo.split("/")):
        raise ValueError("The update source isn't set up")
    raw = get(f"https://api.github.com/repos/{repo}/releases/latest",
              {"Accept": "application/vnd.github+json", "User-Agent": f"Mudhut/{current}"})
    data = json.loads(raw)
    tag = str(data.get("tag_name") or "")
    if parse_version(tag) is None:
        raise ValueError("The latest release has no version number")
    url = str(data.get("html_url") or "")
    if not url.startswith(f"https://github.com/{repo}/"):
        url = f"https://github.com/{repo}/releases"
    return {"version": tag.lstrip("vV"), "name": str(data.get("name") or tag)[:120], "url": url,
            "notes": str(data.get("body") or "")[:3000], "published": str(data.get("published_at") or "")[:20]}


def due(checked_at: float, had_error: bool, now: Optional[float] = None) -> bool:
    now = time.time() if now is None else now
    return now - checked_at >= (RETRY_AFTER_ERROR if had_error else CHECK_EVERY)
