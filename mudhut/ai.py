"""An optional AI helper (Ollama): explains a crash in plain words.

Off until the admin gives it an address. Public HTTPS is the default; local services need a deployment allowlist. What is sent is a
short, cleaned extract of one crash report or log - player names, IP addresses, UUIDs and e-mail addresses are
replaced first - plus the server's version and the last few changes made to it. The answer is advice for the admin,
never an action: nothing here changes a server."""
import hashlib
import re
import socket
from typing import Callable, Iterable

import requests

from . import push, outbound

TIMEOUT = 170                # a 14B model on a home GPU can take a while to read a long report
MAX_EVIDENCE = 6500          # characters of crash report / log sent
MAX_ANSWER = 2500
DEFAULT_MODEL = "qwen3:14b"

IPV4 = re.compile(r"\b(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}(?::\d{1,5})?\b")
IPV6 = re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){3,7}[0-9a-fA-F]{1,4}\b")
UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
CLUES = re.compile(r"requires|missing|mandatory|unsupported|incompatible|failure message|caused by|exception|error|fatal|"
                   r"mod file|could not|cannot|failed|outofmemory|crash|watchdog|not found|invalid", re.I)


class AIError(Exception):
    """Something the admin can act on, in plain words."""


def scrub(text: str, names: Iterable[str] = ()) -> str:
    """Remove what must not leave this machine: addresses, ids, e-mails and the people's names."""
    text = EMAIL.sub("[email]", text or "")
    text = UUID.sub("[id]", text)
    text = IPV6.sub("[address]", text)
    text = IPV4.sub("[address]", text)                        # three-part versions (1.20.1) are not addresses and stay
    for name in sorted({n for n in names if n and len(n) >= 3}, key=len, reverse=True):
        text = re.sub(r"(?<![\w])" + re.escape(name) + r"(?![\w])", "[player]", text, flags=re.I)
    return text


def condense(raw: str, limit: int = MAX_EVIDENCE) -> str:
    """The part of a long report that explains it: the head, then the lines that name a cause, in order."""
    lines = [l.rstrip() for l in (raw or "").replace("\r", "").split("\n")]
    keep, seen = [], set()
    for i, l in enumerate(lines):
        if re.match(r"^\s+at [\w.$<>]+\(", l):
            continue
        if i < 14 or CLUES.search(l):
            key = re.sub(r"\d+", "#", l)
            if l.strip() and key not in seen:
                seen.add(key)
                keep.append(l[:400])
        if len(keep) > 90:
            break
    out = "\n".join(keep)
    return out[:limit]


def messages(server: str, mc: str, loader: str, changes: list[str], evidence: str, kind: str) -> list[dict]:
    system = (
        "You help the admin of a small Minecraft server that is run with an app called Mudhut. You are shown part of a "
        f"{'crash report' if kind == 'crash' else 'server log'}. Explain it in plain everyday words, in at most 6 short lines:\n"
        "1. What went wrong.\n2. Which mod or setting is responsible - name it exactly as it appears, or say you cannot tell.\n"
        "3. What to do, using Mudhut's own names: the Modpack tab (remove a mod, Check for updates, add a mod), the Settings tab "
        "(Minecraft version, memory) and the Test first button next to Apply.\n"
        "Never invent a mod, a version or a file. If the text does not show the cause, say what is missing instead of guessing. "
        "No code blocks, no headings, under 150 words.")
    recent = ("Recent changes to this server (newest first):\n- " + "\n- ".join(changes[:8])) if changes else "No recent changes are recorded."
    user = f"Server: {server}\nMinecraft {mc}, {loader}.\n{recent}\n\n--- extract ---\n{evidence}\n--- end ---"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def cache_key(model: str, msgs: list[dict]) -> str:
    return hashlib.sha256((model + "\n" + "\n".join(m["content"] for m in msgs)).encode("utf-8")).hexdigest()[:20]


def valid_url(url: str) -> str:
    """Public HTTPS by default; local AI needs an explicit deployment allowlist entry."""
    try:
        clean = push.valid(url)
    except push.PushError as e:
        raise AIError(str(e)) from None
    return clean.rstrip("/")


def _post(url: str, path: str, body: dict, post=None, resolve=None) -> dict:
    post = post or outbound.post
    base = valid_url(url)
    try:
        r = post(base + path, json=body, timeout=TIMEOUT, allow_redirects=False)
    except outbound.PolicyError as e:
        raise AIError(str(e)) from None
    except push.PushError as e:
        raise AIError(str(e)) from None
    except requests.Timeout:
        raise AIError(f"{push.host_of(base)} took too long to answer. A big model may still be loading - try again in a minute.") from None
    except requests.RequestException as e:
        raise AIError(f"Could not reach {push.host_of(base)}. Is the computer on, and is Ollama running and set to listen on the network?") from None
    if r.status_code == 404 and "model" in (r.text or "").lower():
        raise AIError(f"{push.host_of(base)} does not have the model \"{body.get('model')}\". Pick one it has, or run: ollama pull {body.get('model')}")
    if r.status_code >= 400:
        raise AIError(f"{push.host_of(base)} answered {r.status_code}")
    if 300 <= r.status_code < 400:
        raise AIError("The AI address redirected; configure its final allowed address")
    try:
        return r.json()
    except ValueError:
        raise AIError(f"{push.host_of(base)} did not answer like Ollama") from None


def ask(url: str, model: str, msgs: list[dict], post=None, resolve=None) -> str:
    doc = _post(url, "/api/chat", {"model": model, "messages": msgs, "stream": False, "think": False,
                                   "options": {"temperature": 0.2, "num_ctx": 8192, "num_predict": 600}}, post, resolve)
    text = ((doc.get("message") or {}).get("content") or "").strip()
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()       # some models show their reasoning
    if not text:
        raise AIError("The AI answered with nothing. Try again, or pick another model.")
    return text[:MAX_ANSWER]


def models(url: str, get=None, resolve=None) -> list[str]:
    get = get or outbound.get
    base = valid_url(url)
    try:
        r = get(base + "/api/tags", timeout=10, allow_redirects=False)
        r.raise_for_status()
        if 300 <= r.status_code < 400:
            raise AIError("The AI address redirected; configure its final allowed address")
        return sorted(m["name"] for m in r.json().get("models", []) if m.get("name"))
    except outbound.PolicyError as e:
        raise AIError(str(e)) from None
    except push.PushError as e:
        raise AIError(str(e)) from None
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise AIError(f"Could not reach {push.host_of(base)}. Is the computer on, and is Ollama running and set to listen on the network?") from None
