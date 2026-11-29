"""The optional local AI helper: explains a crash in plain words, and never sends anything private."""
import json

import pytest
import requests

from mudhut import ai
from test_api import create


@pytest.fixture(autouse=True)
def allow_test_ollama(monkeypatch):
    monkeypatch.setenv("MUDHUT_OUTBOUND_ALLOWLIST", "http://192.168.1.50:11434")

CRASH = (
    "---- Minecraft Crash Report ----\n// Oh - I know what I did wrong!\n\nTime: 2026-10-27 07:23:46\n"
    "Description: Mod loading error has occurred\n\n"
    "java.lang.Exception: Mod Loading has failed\n"
    "\tat net.minecraftforge.logging.CrashReportExtender.dumpModLoadingCrashReport(CrashReportExtender.java:60)\n"
    "\tat net.minecraftforge.server.loading.ServerModLoader.load(ServerModLoader.java:37)\n"
    "Failure message: Mod ultimine_rewind requires ftbultimine 2001.1.0 or above\n"
    "Player Steve was last seen at 192.168.1.77:25565 (uuid 069a79f4-44e9-4726-a5be-fca90e38aaf5)\n")


class Fake:
    """Stands in for requests.post/get against Ollama."""
    def __init__(self, reply="Ultimine Rewind needs FTB Ultimine. Remove it in the Modpack tab.", status=200, raises=None):
        self.reply, self.status, self.raises, self.calls = reply, status, raises, []

    def post(self, url, json=None, **kw):
        self.calls.append((url, json))
        if self.raises:
            raise self.raises
        return type("R", (), {"status_code": self.status, "text": "model not found" if self.status == 404 else "",
                              "json": lambda s: {"message": {"content": self.reply}}})()

    def get(self, url, **kw):
        self.calls.append((url, None))
        return type("R", (), {"status_code": 200, "raise_for_status": lambda s: None,
                              "json": lambda s: {"models": [{"name": "qwen3:14b"}, {"name": "llama3.1:8b"}]}})()


def test_scrub_removes_addresses_ids_mail_and_names_but_keeps_versions():
    out = ai.scrub("Steve joined from 192.168.1.5:25565 and fe80:0:0:0:1:2:3:4 uuid 069a79f4-44e9-4726-a5be-fca90e38aaf5 "
                   "mail a@b.co Forge 47.4.10 on 1.20.1, mod 2001.1.0, Steveville stays", ["Steve"])
    assert "Steve " not in out and "192.168" not in out and "fe80" not in out and "069a79f4" not in out and "a@b.co" not in out
    assert "47.4.10" in out and "1.20.1" in out and "2001.1.0" in out and "Steveville" in out      # whole words only


def test_condense_keeps_the_head_and_the_lines_that_name_a_cause_and_drops_stack_frames():
    noise = "\n".join(f"Some boring detail number {i}" for i in range(400))
    out = ai.condense(CRASH + noise)
    assert "Failure message: Mod ultimine_rewind requires ftbultimine" in out and "Mod loading error" in out
    assert "CrashReportExtender" not in out and "boring detail number 350" not in out and len(out) <= ai.MAX_EVIDENCE


def test_ask_strips_thinking_and_explains_failures_in_plain_words():
    assert ai.ask("http://192.168.1.50:11434", "qwen3:14b", [], post=Fake("<think>hmm</think>It is X.").post, resolve=lambda *a: []) == "It is X."
    with pytest.raises(ai.AIError, match="Could not reach 192.168.1.50"):
        ai.ask("http://192.168.1.50:11434", "m", [], post=Fake(raises=requests.ConnectionError()).post, resolve=lambda *a: [])
    with pytest.raises(ai.AIError, match="took too long"):
        ai.ask("http://192.168.1.50:11434", "m", [], post=Fake(raises=requests.Timeout()).post, resolve=lambda *a: [])
    with pytest.raises(ai.AIError, match="does not have the model"):
        ai.ask("http://192.168.1.50:11434", "nope", [], post=Fake(status=404).post, resolve=lambda *a: [])
    with pytest.raises(ai.AIError, match="nothing"):
        ai.ask("http://192.168.1.50:11434", "m", [], post=Fake(reply="  ").post, resolve=lambda *a: [])


def test_addresses_pointing_back_at_mudhut_or_with_passwords_are_refused():
    for bad in ("http://localhost:11434", "http://127.0.0.1:11434", "ftp://pc:11434", "http://user:pw@pc:11434", "not a url", "http://169.254.169.254"):
        with pytest.raises(ai.AIError):
            ai.valid_url(bad)
    assert ai.valid_url("http://192.168.1.50:11434/") == "http://192.168.1.50:11434"


def setup_ai(admin, fake, monkeypatch):
    monkeypatch.setattr(ai.outbound, "post", fake.post)
    monkeypatch.setattr(ai.outbound, "get", fake.get)
    monkeypatch.setattr(ai.socket, "getaddrinfo", lambda *a, **k: [])
    r = admin.c.put("/api/ai", json={"url": "http://192.168.1.50:11434", "model": "qwen3:14b", "enabled": True})
    assert r.status_code == 200, r.text
    return r.json()


def crash_file(admin, sid, text=CRASH, name="crash-2026-10-27_07.23.46-fml.txt"):
    s = admin.c.get(f"/api/servers/{sid}").json()["settings"]
    folder = __import__("pathlib").Path(s["data_path"]) / "crash-reports"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


def test_the_helper_is_off_until_it_is_set_up(admin):
    sid = create(admin)
    assert admin.c.get("/api/ai").json()["enabled"] is False
    r = admin.c.post(f"/api/servers/{sid}/explain", json={})
    assert r.status_code == 409 and "AI helper is off" in r.json()["detail"]
    assert admin.c.put("/api/ai", json={"enabled": True}).status_code == 400           # needs an address first
    assert admin.c.put("/api/ai", json={"url": "http://localhost:11434"}).status_code == 400


def test_explaining_a_crash_sends_only_a_cleaned_extract_and_the_recent_changes(admin, monkeypatch):
    sid = create(admin)
    fake = Fake()
    setup_ai(admin, fake, monkeypatch)
    admin.c.post("/api/players", json={"name": "Steve", "mc_name": "Steve"})
    crash_file(admin, sid)
    admin.app.state.db.log(sid, "admin", "mods added", {"added": ["Ultimine Rewind"]})
    r = admin.c.post(f"/api/servers/{sid}/explain", json={})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["text"].startswith("Ultimine Rewind needs FTB Ultimine") and out["cached"] is False and "crash report crash-2026" in out["source"]
    [(url, sent)] = fake.calls
    assert url == "http://192.168.1.50:11434/api/chat" and sent["model"] == "qwen3:14b" and sent["stream"] is False
    prompt = "\n".join(m["content"] for m in sent["messages"])
    assert "requires ftbultimine 2001.1.0" in prompt and "mods added (Ultimine Rewind)" in prompt
    assert "Steve" not in prompt and "192.168.1.77" not in prompt and "069a79f4" not in prompt         # nothing private leaves
    assert "Never invent a mod" in prompt


def test_the_same_question_is_answered_from_memory_and_a_failure_reads_clearly(admin, monkeypatch):
    sid = create(admin)
    fake = Fake()
    setup_ai(admin, fake, monkeypatch)
    crash_file(admin, sid)
    assert admin.c.post(f"/api/servers/{sid}/explain", json={}).json()["cached"] is False
    assert admin.c.post(f"/api/servers/{sid}/explain", json={}).json()["cached"] is True
    assert len(fake.calls) == 1                                                                         # the GPU is not asked twice
    crash_file(admin, sid, CRASH + "Failure message: Mod other requires another 1.0\n", "crash-2026-10-27_08.00.00-fml.txt")
    fake.raises = requests.ConnectionError()
    r = admin.c.post(f"/api/servers/{sid}/explain", json={})
    assert r.status_code == 502 and "Is the computer on" in r.json()["detail"]


def test_it_falls_back_to_the_log_and_says_when_there_is_nothing(admin, monkeypatch):
    sid = create(admin)
    setup_ai(admin, Fake(), monkeypatch)
    admin.dk.state[sid] = "running"
    admin.dk.logs = lambda sid_, tail=300: ""
    assert admin.c.post(f"/api/servers/{sid}/explain", json={}).status_code == 409
    admin.dk.logs = lambda sid_, tail=300: "[main/ERROR] Something failed for 10.0.0.9\n"
    r = admin.c.post(f"/api/servers/{sid}/explain", json={}).json()
    assert r["source"] == "the end of the server log"


def test_the_connection_test_lists_models_and_flags_a_missing_one(admin, monkeypatch):
    setup_ai(admin, Fake(), monkeypatch)
    ok = admin.c.post("/api/ai/test", json={}).json()
    assert ok["models"] == ["llama3.1:8b", "qwen3:14b"] and ok["model_ok"] is True
    missing = admin.c.post("/api/ai/test", json={"model": "mistral"}).json()
    assert missing["model_ok"] is False
    assert admin.c.post("/api/ai/test", json={"url": "http://127.0.0.1:11434"}).status_code == 502


def test_only_admins_can_use_it(admin, monkeypatch):
    from test_players import add_player, player_client
    sid = create(admin)
    setup_ai(admin, Fake(), monkeypatch)
    p = add_player(admin)
    pc = player_client(admin, p["link_path"])
    for method, path in (("get", "/api/ai"), ("put", "/api/ai"), ("post", "/api/ai/test"), ("post", f"/api/servers/{sid}/explain")):
        assert getattr(pc, method)(path, **({"json": {}} if method != "get" else {})).status_code == 401
