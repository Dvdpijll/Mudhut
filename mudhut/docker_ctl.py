"""Everything that touches Docker. Disabled entirely when MUDHUT_DOCKER=false."""
import re
import subprocess
import time
from pathlib import Path
from typing import Optional

from .config import Config


class DockerUnavailable(Exception):
    pass


def _live_health(st: dict) -> Optional[str]:
    """Docker's health check result, but only while the container is running. A stopped container keeps the
    last result it had - usually "unhealthy", because the final check ran while Java was shutting down - so
    every server mc-router put to sleep looked broken."""
    return (st.get("Health") or {}).get("Status") if st.get("Status") == "running" else None


def _health(attrs: dict) -> dict:
    """What the All containers page shows about a container's health, from one inspect."""
    st = attrs.get("State") or {}
    host = attrs.get("HostConfig") or {}
    return {"health": _live_health(st),                                # healthy / unhealthy / starting / None
            "restart_count": attrs.get("RestartCount") or 0,
            "restarting": bool(st.get("Restarting")),
            "exit_code": st.get("ExitCode"), "oom_killed": bool(st.get("OOMKilled")), "error": st.get("Error") or "",
            "mem_limit_mb": round((host.get("Memory") or 0) / 1048576) or None,
            "cpu_limit": round((host.get("NanoCpus") or 0) / 1e9, 2) or None}


class DockerCtl:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._client = None

    @property
    def enabled(self) -> bool:
        return self.cfg.docker_enabled

    def _c(self):
        if not self.enabled:
            raise DockerUnavailable("Docker is disabled (MUDHUT_DOCKER=false)")
        if self._client is None:
            import docker  # imported lazily so dev/test runs don't need it
            try:
                self._client = docker.from_env(timeout=20)
            except Exception as e:  # noqa: BLE001 - docker raises many types
                raise DockerUnavailable(f"can't reach Docker: {e}") from e
        return self._client

    def _container(self, server_id: str):
        return self._get(f"mudhut-{server_id}")

    def _get(self, name: str):
        """Container by name or None. Any other Docker/socket failure becomes
        DockerUnavailable (and drops the cached client so the next call reconnects)."""
        import docker.errors
        try:
            return self._c().containers.get(name)
        except docker.errors.NotFound:
            return None
        except DockerUnavailable:
            raise
        except Exception as e:  # noqa: BLE001 - requests/urllib3/APIError all land here
            self._client = None
            raise DockerUnavailable(f"Docker error: {e}") from e

    def _do(self, fn, *args, **kw):
        try:
            return fn(*args, **kw)
        except DockerUnavailable:
            raise
        except Exception as e:  # noqa: BLE001
            self._client = None
            raise DockerUnavailable(f"Docker error: {e}") from e

    # ---- read ---------------------------------------------------------------
    def inspect(self, server_id: str) -> Optional[dict]:
        """The container's full `docker inspect` document, or None when there is no such container."""
        c = self._container(server_id)
        return c.attrs if c is not None else None

    def status(self, server_id: str) -> dict:
        """state: missing | created | running | exited | paused | restarting | unknown"""
        if not self.enabled:
            return {"state": "unknown", "detail": "Docker disabled"}
        try:
            c = self._container(server_id)
        except DockerUnavailable as e:
            return {"state": "unknown", "detail": str(e)}
        if c is None:
            return {"state": "missing"}
        st = c.attrs.get("State", {})
        health = _live_health(st)
        return {
            "state": st.get("Status", "unknown"),
            "health": health,
            "started_at": st.get("StartedAt"),
            "finished_at": st.get("FinishedAt"),
            "exit_code": st.get("ExitCode"),
            "oom_killed": bool(st.get("OOMKilled")),
            "restart_count": c.attrs.get("RestartCount"),
            "image": c.attrs.get("Config", {}).get("Image"),
        }

    def sample(self, server_id: str) -> Optional[dict]:
        """Raw counters for the graphs: cumulative CPU nanoseconds and network bytes
        (rates are worked out between two samples), plus memory. None unless running."""
        try:
            c = self._container(server_id)
            if c is None or c.status != "running":
                return None
            s = self._do(c.stats, stream=False, one_shot=True)
        except DockerUnavailable:
            return None
        mem = s.get("memory_stats") or {}
        usage = mem.get("usage")
        cache = (mem.get("stats") or {}).get("inactive_file", 0)
        nets = list((s.get("networks") or {}).values())
        return {
            "cpu_ns": ((s.get("cpu_stats") or {}).get("cpu_usage") or {}).get("total_usage"),
            "mem_mb": round((usage - cache) / 1048576) if usage is not None else None,
            "mem_limit_mb": round(mem.get("limit", 0) / 1048576) or None,
            "net_rx": sum(n.get("rx_bytes", 0) for n in nets) if nets else None,
            "net_tx": sum(n.get("tx_bytes", 0) for n in nets) if nets else None,
        }

    def logs_since(self, server_id: str, since: float) -> str:
        """Log lines since a Unix time, each prefixed with Docker's timestamp. '' on any problem."""
        try:
            c = self._container(server_id)
            if c is None:
                return ""
            return self._do(c.logs, since=int(since), timestamps=True, tail=20000).decode("utf-8", errors="replace")
        except DockerUnavailable:
            return ""

    def chat_logs(self, server_id: str, since: float) -> str:
        """Log lines for the web chat. Its own reader with its own cursor (see chat.py)."""
        return self.logs_since(server_id, since)

    def boot_logs(self, server_id: str, since: float) -> str:
        """Current boot only; Docker failures must not masquerade as an empty log."""
        c = self._container(server_id)
        if c is None:
            return ''
        return self._do(c.logs, since=int(since), timestamps=True, tail=20000).decode('utf-8', errors='replace')

    def used_ports(self) -> dict[int, str]:
        """Host ports published by ANY container on this host -> container name."""
        out: dict[int, str] = {}
        for c in self._do(self._c().api.containers, all=True):
            name = (c.get("Names") or ["?"])[0].lstrip("/")
            for p in c.get("Ports") or []:
                if p.get("PublicPort"):
                    out.setdefault(int(p["PublicPort"]), name)
        return out

    def all_minecraft(self) -> list[dict]:
        """Every Minecraft-related container on the host - managed by Mudhut or not."""
        out = []
        client = self._c()
        # One summary call for the whole host, then inspect only the matches -
        # a host with ~100 containers would otherwise mean ~100 inspects.
        for summary in self._do(client.api.containers, all=True):
            image = summary.get("Image", "")
            labels = summary.get("Labels") or {}
            if not ("minecraft-server" in image or "mc-router" in image or "mc-backup" in image
                    or "mudhut.server" in labels):
                continue
            # Only "it was removed between the two calls" is skipped. Anything else
            # (timeout, socket error) raises: the ownership checks read a missing
            # container as "nobody uses that world", so a silent skip fails open.
            c = self._get(summary["Id"])
            if c is None:
                continue
            cfg = c.attrs.get("Config", {})
            image = cfg.get("Image", image)
            labels = cfg.get("Labels") or {}
            mounts = c.attrs.get("Mounts", [])
            data = next((m.get("Source") for m in mounts if m.get("Destination") == "/data"), None)
            env = dict(e.split("=", 1) for e in cfg.get("Env", []) if "=" in e)
            st = c.attrs.get("State", {})
            ports = sorted({f"{b[0]['HostPort']}" for b in (c.attrs.get("NetworkSettings", {}).get("Ports") or {}).values() if b})
            role = ("router" if "mc-router" in image else "backup-sidecar" if "mc-backup" in image else "server")
            out.append({
                "name": c.name, "image": image, "role": role, "state": st.get("Status"),
                "started_at": st.get("StartedAt"), "finished_at": st.get("FinishedAt"),
                "managed_by": labels.get("mudhut.server"),
                "compose_project": labels.get("com.docker.compose.project"),
                "data_path": data, "ports": ports,
                "type": env.get("TYPE", "VANILLA") if role == "server" else None,
                "version": env.get("VERSION") if role == "server" else None,
                "max_memory": env.get("MAX_MEMORY") or env.get("MEMORY") if role == "server" else None,
                "motd": env.get("MOTD") if role == "server" else None,
                **_health(c.attrs),
            })
        return sorted(out, key=lambda x: (x["role"] != "server", x["state"] != "running", x["name"]))

    def helpers(self) -> list[dict]:
        """Mudhut's own containers that all_minecraft() leaves out: the app itself and the map renderers.
        Kept apart on purpose: the world-ownership checks read all_minecraft() and must not see these."""
        out = []
        for summary in self._do(self._c().api.containers, all=True):
            name = ((summary.get("Names") or ["?"])[0]).lstrip("/")
            if name != "mudhut" and not re.fullmatch(r"mudhut-.+_map", name):
                continue
            c = self._get(summary["Id"])
            if c is None:
                continue
            st = c.attrs.get("State", {})
            ports = sorted({f"{b[0]['HostPort']}" for b in (c.attrs.get("NetworkSettings", {}).get("Ports") or {}).values() if b})
            out.append({"name": c.name, "image": (c.attrs.get("Config") or {}).get("Image", ""),
                        "role": "mudhut" if name == "mudhut" else "map-renderer", "state": st.get("Status"),
                        "started_at": st.get("StartedAt"), "finished_at": st.get("FinishedAt"),
                        "managed_by": None, "compose_project": None, "data_path": None, "ports": ports,
                        "type": None, "version": None, "max_memory": None, "motd": None, **_health(c.attrs)})
        return out

    def usage_of(self, name: str) -> Optional[dict]:
        """Memory and CPU of a running container (best effort: None on any problem; it's only a gauge).
        Not one_shot: the CPU figure needs Docker's previous sample, which costs about a second, so callers
        ask for many containers in parallel."""
        try:
            c = self._get(name)
            if c is None or c.status != "running":
                return None
            s = c.stats(stream=False)
        except Exception:  # noqa: BLE001
            return None
        mem = s.get("memory_stats", {})
        out = {"used_mb": None, "limit_mb": None, "cpu": None}
        if mem.get("usage") is not None:
            cache = (mem.get("stats") or {}).get("inactive_file", 0)
            out["used_mb"] = round((mem["usage"] - cache) / 1048576)
            out["limit_mb"] = round(mem.get("limit", 0) / 1048576)
        cpu, pre = s.get("cpu_stats") or {}, s.get("precpu_stats") or {}
        try:
            d_cpu = cpu["cpu_usage"]["total_usage"] - pre["cpu_usage"]["total_usage"]
            d_sys = cpu["system_cpu_usage"] - pre["system_cpu_usage"]
            cores = cpu.get("online_cpus") or len(cpu["cpu_usage"].get("percpu_usage") or []) or 1
            if d_sys > 0 and d_cpu >= 0:
                out["cpu"] = round(d_cpu / d_sys * cores, 2)     # cores in use, like the server graphs (1.0 = one core)
        except (KeyError, TypeError):
            pass
        return out

    def power_named(self, name: str, action: str) -> None:
        """Start, stop or restart any container by name. Stops get Minecraft's 90 s to save, never Docker's 10 s."""
        c = self._get(name)
        if c is None:
            raise DockerUnavailable(f"there is no container called {name}")
        if action == "start":
            self._do(c.start)
        elif action == "stop":
            self._do(c.stop, timeout=90)
        elif action == "restart":
            self._do(c.restart, timeout=90)
        else:
            raise ValueError(action)

    def memory(self, server_id: str) -> Optional[dict]:
        return self.memory_of(f"mudhut-{server_id}")

    def image_reference(self, server_id: str) -> Optional[str]:
        """A pullable digest preserves the image used when the world was saved."""
        c = self._container(server_id)
        if c is None:
            return None
        try:
            attrs = self._do(lambda: c.image.attrs)
        except DockerUnavailable:
            # The container's image was replaced or pruned, so Docker can't describe it any more. That must not
            # block Apply or a backup: fall back to the tag the container was created from (None = keep the compose tag).
            tag = (c.attrs.get("Config") or {}).get("Image") or ""
            return None if not tag or tag.startswith("sha256:") else tag
        digests = attrs.get("RepoDigests") or []
        return digests[0] if digests else attrs["Id"]

    def memory_of(self, container_name: str) -> Optional[dict]:
        """Best effort: None on any problem (it's only a gauge)."""
        try:
            c = self._get(container_name)
            if c is None or c.status != "running":
                return None
            s = c.stats(stream=False, one_shot=True)  # one sample, no 1-2s wait
        except Exception:  # noqa: BLE001
            return None
        mem = s.get("memory_stats", {})
        usage = mem.get("usage")
        if usage is None:
            return None
        # Page cache isn't real pressure; subtract it like `docker stats` does.
        cache = (mem.get("stats") or {}).get("inactive_file", 0)
        return {"used_mb": round((usage - cache) / 1048576), "limit_mb": round(mem.get("limit", 0) / 1048576)}

    def state_of(self, name: str) -> Optional[str]:
        """Docker state of any container by name, None when there's no such container."""
        c = self._get(name)
        return None if c is None else c.attrs.get("State", {}).get("Status", "unknown")

    def logs_of(self, name: str, tail: int = 200) -> str:
        c = self._get(name)
        if c is None:
            return ""
        return self._do(c.logs, tail=tail, timestamps=False).decode("utf-8", errors="replace")

    def logs(self, server_id: str, tail: int = 300) -> str:
        c = self._container(server_id)
        if c is None:
            return ""
        return self._do(c.logs, tail=tail, timestamps=False).decode("utf-8", errors="replace")

    def logs_after(self, server_id: str, after_ns, tail: int) -> str:
        """Timestamped lines for the live console: the last `tail` lines, or with a cursor only those
        from its second on (whole seconds is all Docker filters by; livelog drops the rest)."""
        c = self._container(server_id)
        if c is None:
            return ""
        kw = {"timestamps": True, "tail": tail}
        if after_ns is not None:
            kw["since"] = after_ns // 1_000_000_000
        return self._do(c.logs, **kw).decode("utf-8", errors="replace")

    # ---- one-off containers (the map renderer) ------------------------------------
    def run_once(self, name: str, image: str, command: list[str], *, user: str, binds: dict[str, str],
                 mem_mb: int, cpus: float, labels: dict[str, str], timeout: int,
                 may_run=None) -> tuple[int, str]:
        """Run a container to completion and remove it: (exit code, last log lines).
        A container left by an earlier, interrupted run of the same name is removed first."""
        self.kill_named(name)
        client = self._c()
        c = self._do(client.containers.run, image, command, name=name, user=user, detach=True,
                     volumes={src: {"bind": dst, "mode": "rw"} for src, dst in binds.items()},
                     environment={"HOME": "/tmp"}, mem_limit=f"{mem_mb}m", nano_cpus=int(cpus * 1e9),
                     cpu_shares=128, labels=labels, network_mode="bridge")
        try:
            try:
                if may_run is None:
                    code = int(self._do(c.wait, timeout=timeout).get("StatusCode", 1))
                else:
                    deadline = time.monotonic() + timeout
                    while True:
                        self._do(c.reload)
                        if c.status in ("exited", "dead"):
                            code = int(c.attrs.get("State", {}).get("ExitCode", 1))
                            break
                        allowed = may_run()
                        if not allowed and c.status == "running":
                            self._do(c.pause)
                        elif allowed and c.status == "paused":
                            self._do(c.unpause)
                        if time.monotonic() >= deadline:
                            self._do(c.kill)
                            code = -1
                            break
                        time.sleep(5)
            except DockerUnavailable:
                self._do(c.kill)
                code = -1
            tail = self._do(c.logs, tail=40).decode("utf-8", errors="replace")
            return code, tail
        finally:
            try:
                c.remove(force=True)
            except Exception:  # noqa: BLE001 - already gone is fine
                pass

    def kill_named(self, name: str) -> bool:
        """Remove a container by name if it exists (killing it if it runs)."""
        c = self._get(name)
        if c is None:
            return False
        self._do(c.remove, force=True)
        return True

    # ---- write --------------------------------------------------------------
    def start(self, server_id: str) -> None:
        c = self._require(server_id)
        self._do(c.start)

    def stop(self, server_id: str) -> None:
        # Minecraft needs time to save chunks; never use Docker's 10s default.
        c = self._require(server_id)
        self._do(c.stop, timeout=90)

    def restart(self, server_id: str) -> None:
        c = self._require(server_id)
        self._do(c.restart, timeout=90)

    def _require(self, server_id: str):
        c = self._container(server_id)
        if c is None:
            raise DockerUnavailable("this server has no container yet - press Apply first")
        return c

    def compose(self, compose_file: Path, *args: str, timeout: int = 900) -> str:
        """Run `docker compose -f <file> <args>`; returns combined output, raises on failure."""
        if not self.enabled:
            raise DockerUnavailable("Docker is disabled (MUDHUT_DOCKER=false)")
        cmd = ["docker", "compose", "-f", str(compose_file), *args]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except FileNotFoundError as e:
            raise DockerUnavailable("docker CLI not found in the Mudhut image") from e
        except subprocess.TimeoutExpired as e:
            raise DockerUnavailable(f"docker compose timed out after {timeout}s") from e
        out = (p.stdout + p.stderr).strip()
        if p.returncode != 0:
            raise DockerUnavailable(out or f"docker compose exited {p.returncode}")
        return out

    def apply(self, compose_file: Path) -> str:
        # --pull missing: never surprise-upgrade an image on a settings change.
        return self.compose(compose_file, "up", "-d", "--pull", "missing", "--remove-orphans")

    def remove(self, compose_file: Path) -> str:
        # Never `down -v`: server data is a bind mount, but be explicit anyway.
        return self.compose(compose_file, "down", "--timeout", "90")
