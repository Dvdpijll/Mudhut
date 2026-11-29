import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mudhut.config import Config
from mudhut.main import create_app


class FakeDocker:
    """Stands in for DockerCtl: records calls, holds container state in memory."""
    enabled = True

    def __init__(self):
        self.boot_text = {}
        self.state: dict[str, str] = {}      # server_id -> running/exited
        self.finished: dict[str, str] = {}
        self.calls: list[tuple] = []
        self.others: list[dict] = []         # unmanaged containers for all_minecraft()
        self.counters: dict[str, dict] = {}  # server_id -> raw stats for sample()
        self.log_text: dict[str, str] = {}   # server_id -> what logs_since() returns
        self.exit: dict[str, tuple] = {}     # server_id -> (exit_code, oom_killed)
        self.named_logs: dict[str, str] = {} # container name -> what logs_of() returns
        self.restart_counts: dict[str, int] = {}   # server_id -> Docker's automatic restart total
        self.chat_text: dict[str, str] = {}  # server_id -> what chat_logs() returns (all of it, every time)

    def status(self, sid):
        if sid not in self.state:
            return {"state": "missing"}
        code, oom = self.exit.get(sid, (0, False))
        return {"state": self.state[sid], "started_at": "2026-10-13T10:00:00.000Z",
                "finished_at": self.finished.get(sid, "0001-01-01T00:00:00Z"), "image": "x",
                "exit_code": code, "oom_killed": oom,
                "restart_count": self.restart_counts.get(sid, 0)}

    attrs: dict = {}                # server_id -> what inspect() returns (tests that care set it)

    def inspect(self, sid):
        return self.attrs.get(sid)

    def sample(self, sid):
        return self.counters.get(sid) if self.state.get(sid) == "running" else None

    def logs_since(self, sid, since):
        return self.log_text.pop(sid, "")

    def chat_logs(self, sid, since):
        return self.chat_text.get(sid, "")

    def memory(self, sid):
        return {"used_mb": 1500, "limit_mb": 4096} if self.state.get(sid) == "running" else None

    def image_reference(self, sid):
        return "itzg/minecraft-server@sha256:" + "a" * 64 if sid in self.state else None

    def memory_of(self, name):
        return {"used_mb": 1000, "limit_mb": 2048}

    def logs(self, sid, tail=300):
        return "[Server thread/INFO]: Done (1.2s)!"

    live_text: dict = {}            # server_id -> timestamped docker log text for logs_after()

    def logs_after(self, sid, after_ns, tail):
        self.calls.append(("logs_after", sid, after_ns, tail))
        return self.live_text.get(sid, "")

    def boot_logs(self, sid, since):
        return self.boot_text.get(sid, '[Server thread/INFO]: Done (1.2s)!')

    def start(self, sid):
        self.calls.append(("start", sid)); self.state[sid] = "running"

    def stop(self, sid):
        self.calls.append(("stop", sid)); self.state[sid] = "exited"

    def restart(self, sid):
        self.calls.append(("restart", sid))

    renders: list = []          # (name, command, binds, user) of every run_once
    render_result = (0, "Your maps are now all up-to-date!")

    def run_once(self, name, image, command, *, user, binds, mem_mb, cpus, labels, timeout, may_run=None):
        self.renders = [*self.renders, (name, command, binds, user)]
        return self.render_result

    def kill_named(self, name):
        self.killed = [*getattr(self, "killed", []), name]
        return False

    def apply(self, path: Path):
        sid = path.stem
        self.calls.append(("apply", sid, path.read_text()))
        self.state[sid] = "running"
        return "Container started"

    def remove(self, path: Path):
        sid = path.stem
        self.calls.append(("remove", sid))
        self.state.pop(sid, None)
        return "removed"

    def state_of(self, name):
        other = next((c for c in self.others if c["name"] == name), None)
        return other["state"] if other else self.state.get(name.removeprefix("mudhut-"))

    def power_named(self, name, action):
        self.calls.append(("power_named", name, action))
        for c in self.others:
            if c["name"] == name:
                c["state"] = "exited" if action == "stop" else "running"

    def logs_of(self, name, tail=200):
        return self.named_logs.get(name, '[Server thread/INFO]: Done (1.2s)! For help, type "help"')

    def used_ports(self):
        return {25592: "minecraft-ml-1", 8080: "something-else"}

    def all_minecraft(self):
        mine = [{"name": f"mudhut-{s}", "role": "server", "state": st, "data_path": None, "managed_by": s}
                for s, st in self.state.items()]
        return mine + self.others


class FakeRcon:
    def __init__(self):
        self.sent: list[str] = []
        self.up = True
        self.old = False        # reply the way Minecraft 1.7.10 does

    def __call__(self, host, port, password, cmd, timeout=5):
        from mudhut.rcon import RconError
        if not self.up:
            raise RconError("connection refused")
        self.sent.append(cmd)
        if self.old:
            return {"list": "There are 1/10 players online:\nSteve", "save-off": "Turned off world auto-saving",
                    "save-all flush": "Saving...\nSaved the world", "save-on": "Turned on world auto-saving"}.get(cmd, "")
        if cmd == "list":
            return "There are 1 of a max of 10 players online: Steve"
        if cmd == "save-off":
            return "Automatic saving is now disabled"
        if cmd == "save-all flush":
            return "Saving the game (this may take a moment!)\nSaved the game"
        if cmd == "save-on":
            return "Automatic saving is now enabled"
        return ""


class FakeMail:
    def __init__(self):
        self.sent: list[dict] = []
        self.fail = None

    def __call__(self, cfg, to, subject, text, html=""):
        from mudhut.mailer import MailError
        if self.fail:
            raise MailError(self.fail)
        self.sent.append({"to": to, "subject": subject, "text": text, "html": html, "cfg": cfg})


def fake_lookup(name):
    from mudhut.mojang import LookupError_
    if name.lower() == "nobody":
        raise LookupError_("no Minecraft account called nobody")
    return {"uuid": f"00000000-0000-0000-0000-{abs(hash(name.lower())) % 10**12:012d}", "name": name}


RENAMED: dict[str, str] = {}   # uuid -> new name, for the daily name refresh


def fake_names(uuid):
    from mudhut.mojang import LookupError_
    if uuid in RENAMED:
        return RENAMED[uuid]
    raise LookupError_("unknown")


@pytest.fixture
def env(tmp_path):
    RENAMED.clear()
    root = tmp_path / "servers"
    root.mkdir()
    cfg = Config(data_dir=tmp_path / "data", stacks_dir=tmp_path / "stacks", servers_root=str(root).replace("\\", "/"),
                 backups_dir=tmp_path / "backups", network="mudhut", docker_enabled=True,
                 secure_cookies=False, scheduler=False)
    dk, rc, mail = FakeDocker(), FakeRcon(), FakeMail()
    app = create_app(cfg, docker=dk, lookup=fake_lookup, rcon_cmd=rc, send_mail=mail, name_lookup=fake_names)
    app.state.mod_download = lambda mod, limit: None
    app.state.suggest_spawn = lambda fn: False        # no background resolves unless a test asks for one
    client = TestClient(app, headers={"X-Mudhut": "1"})
    return type("Env", (), {"cfg": cfg, "dk": dk, "rcon": rc, "app": app, "c": client, "root": root, "mail": mail,
                            "tmp": tmp_path})


@pytest.fixture
def admin(env):
    r = env.c.post("/api/setup", json={"code": env.app.state.setup_code, "username": "admin", "password": "correct horse 1",
                                       "domain": "mc.example.com", "eula": True})
    assert r.status_code == 200, r.text
    return env


def wait_job(client, job_id, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"/api/jobs/{job_id}").json()
        if j["state"] != "running":
            return j
        time.sleep(0.05)
    raise AssertionError("job didn't finish")
