"""Background jobs (backups, applies, restores) with one job per server at a time.

Long operations can't run inside an HTTP request - a 16 GB backup takes
minutes. The page starts a job and polls it.

With a store, every job is also written to the database (start, progress every
few seconds, finish), so one cut off by a restart is still on record afterwards
with its last step - see main.recover_jobs.
"""
import itertools
from contextlib import contextmanager
import threading
import time
import traceback
from typing import Callable, Optional, Protocol


class Busy(Exception):
    pass


class JobStore(Protocol):
    def begin(self, job: dict) -> int: ...
    def save(self, job: dict) -> None: ...
    def get(self, job_id: int) -> Optional[dict]: ...
    def recent(self, limit: int) -> list[dict]: ...


PERSIST_EVERY = 3  # seconds between progress writes


class Jobs:
    def __init__(self, on_finish: Optional[Callable[[dict], None]] = None, store: Optional[JobStore] = None):
        self._jobs: dict[int, dict] = {}
        self._busy: dict[str, int] = {}
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self._on_finish = on_finish
        self._labels: dict[str, str] = {}
        self._closing = False
        self._threads: list[threading.Thread] = []
        self._store = store

    @contextmanager
    def guard(self, server_id: str, kind: str):
        token = object()
        with self._lock:
            if self._closing:
                raise Busy("Mudhut is shutting down")
            if server_id in self._busy:
                raise Busy(f"{self._labels[server_id]} already running on this server")
            self._busy[server_id] = token
            self._labels[server_id] = kind
        try:
            yield token
        finally:
            with self._lock:
                if self._busy.get(server_id) is token:
                    self._busy.pop(server_id, None)
                    self._labels.pop(server_id, None)

    def start(self, server_id: str, kind: str, fn: Callable[[Callable[[str], None]], str],
              *, actor: str = "system", wait: bool = False, reservation=None) -> dict:
        """Run fn(progress) in a thread. fn returns a final message or raises."""
        with self._lock:
            if self._closing:
                raise Busy("Mudhut is shutting down")
            if server_id in self._busy and self._busy[server_id] is not reservation:
                raise Busy(f"{self._labels[server_id]} already running on this server")
            job = {"id": None, "server_id": server_id, "kind": kind, "actor": actor,
                   "state": "running", "message": "starting", "started": time.time(), "finished": None}
            job["id"] = self._store.begin(job) if self._store else next(self._ids)
            self._jobs[job["id"]] = job
            self._busy[server_id] = job["id"]
            self._labels[server_id] = kind

        saved = [time.monotonic()]

        def progress(msg: str) -> None:
            if self._closing:
                raise RuntimeError("Job interrupted by Mudhut shutdown")
            job["message"] = msg
            if self._store and time.monotonic() - saved[0] > PERSIST_EVERY:
                saved[0] = time.monotonic()
                self._persist(job)

        def run() -> None:
            try:
                job["message"] = fn(progress) or "done"
                job["state"] = "ok"
            except Exception as e:  # noqa: BLE001 - report every failure to the page
                job["state"], job["message"] = "failed", str(e) or e.__class__.__name__
                job["trace"] = traceback.format_exc()[-3000:]
                if self._closing:
                    job["state"] = "interrupted"   # a shutdown, not the job's own fault
            finally:
                job["finished"] = time.time()
                self._persist(job)
                with self._lock:
                    self._busy.pop(server_id, None)
                    self._labels.pop(server_id, None)
                if self._on_finish:
                    try:
                        self._on_finish(job)
                    except Exception:  # noqa: BLE001
                        pass

        if wait:
            run()
        else:
            thread = threading.Thread(target=run, name=f"job-{job['id']}", daemon=True)
            with self._lock:
                self._threads = [t for t in self._threads if t.is_alive()] + [thread]
            thread.start()
        return job

    def shutdown(self, timeout: float = 160) -> None:
        with self._lock:
            self._closing = True
            threads = list(self._threads)
        until = time.monotonic() + timeout
        for thread in threads:
            if thread.ident is not None:
                thread.join(max(0, until - time.monotonic()))

    def _persist(self, job: dict) -> None:
        if self._store:
            try:
                self._store.save(job)
            except Exception:  # noqa: BLE001 - a failed write must never kill the job
                pass

    def get(self, job_id: int) -> Optional[dict]:
        job = self._jobs.get(job_id)
        if job is None and self._store:
            return self._store.get(job_id)
        return job

    def active(self, server_id: str) -> Optional[dict]:
        jid = self._busy.get(server_id)
        return self._jobs.get(jid) if jid else None

    def recent(self, limit: int = 30) -> list[dict]:
        merged = {j["id"]: j for j in (self._store.recent(limit) if self._store else [])}
        merged.update(self._jobs)   # live ones carry the freshest progress
        return sorted(merged.values(), key=lambda j: j["started"], reverse=True)[:limit]
