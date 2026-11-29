"""Routes and the job for installing a server pack from a link (see serverpack.py for what it does and checks).

Everything the app owns is passed in through `Deps`, so this module does not reach into main.py."""
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from . import backups, serverpack
from .models import ServerSettings

KEY = "serverpack:"


class PackBody(BaseModel):
    url: str = Field(max_length=500)
    sha256: str = Field(max_length=100)
    label: str = Field(max_length=60)


class FileBody(BaseModel):
    name: str = Field(max_length=200)
    label: str = Field(max_length=60)


@dataclass
class Deps:
    db: object
    cfg: object
    user: Callable
    get_server: Callable
    settings_of: Callable
    known_status: Callable
    check_path: Callable
    run_backup: Callable
    start_job: Callable
    get: Callable = None            # tests inject a fake downloader
    resolve: Callable = None


def last(db, sid: str):
    raw = db.get_meta(KEY + sid)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


class ServerPackService:
    def __init__(self, app: FastAPI, d: Deps):
        self.d = d
        self._routes(app)

    def why_not(self, s: ServerSettings) -> str:
        if s.type != "CUSTOM":
            return "Server packs are for the Custom server type (a pack with its own launcher, like GregTech New Horizons). Other types use the Modpack tab."
        return ""

    def _opts(self) -> dict:
        d = self.d
        return {k: v for k, v in (("get", d.get), ("resolve", d.resolve)) if v is not None}

    def preconditions(self, server_id: str, label: str, url: str = "", sha256: str = "") -> ServerSettings:
        d = self.d
        row = d.get_server(server_id)
        s = d.settings_of(row)
        why = self.why_not(s)
        if why:
            raise HTTPException(409, why)
        d.check_path(s)
        if d.known_status(server_id)["state"] == "running":
            raise HTTPException(409, "Stop the server first: its files are about to change.")
        try:
            serverpack.check_label(label)
            if url:
                serverpack.check_sha256(sha256)
                serverpack.check_url(url, **({"resolve": d.resolve} if d.resolve else {}))
        except serverpack.ServerPackError as e:
            raise HTTPException(400, str(e)) from e
        return s

    def zips_in(self, s: ServerSettings) -> list[dict]:
        live = Path(s.data_path)
        out = []
        if live.is_dir():
            for p in sorted(live.glob("*.zip")):
                if p.is_file() and not p.is_symlink():
                    out.append({"name": p.name, "size": p.stat().st_size})
        return out[:30]

    def work(self, server_id: str, s: ServerSettings, label: str, who: str, source: dict, install):
        """`install(live, work_dir, progress, owner, still_stopped)` does the source-specific part and returns the result."""
        d = self.d
        live = Path(s.data_path)

        def run(progress) -> str:
            if live.is_dir() and any(live.iterdir()):
                progress("backing up the server first")
                d.run_backup(server_id, "pre-serverpack", progress)

            def still_stopped():
                if d.known_status(server_id)["state"] == "running":
                    raise serverpack.ServerPackError("The server was started while the pack was being prepared, so nothing was changed. Stop it and try again.")
            still_stopped()
            live.mkdir(parents=True, exist_ok=True)
            st = live.stat()
            try:
                result = install(live, Path(d.cfg.data_dir) / "serverpack" / server_id, progress, (st.st_uid, st.st_gid), still_stopped)
            except serverpack.ServerPackError as e:
                raise RuntimeError(str(e)) from e
            row = d.get_server(server_id)
            cur = d.settings_of(row)
            suggestion, trouble = {}, ""
            try:
                suggestion = serverpack.suggested_settings(live, cur)
                if suggestion:
                    new = ServerSettings.model_validate({**json.loads(cur.model_dump_json()), **suggestion})
                    d.db.x("UPDATE servers SET settings=? WHERE id=?", (new.model_dump_json(), server_id))
            except Exception as e:           # the files are already in place: say so rather than fail the job
                suggestion, trouble = {}, f"The pack was installed but its launcher settings could not be filled in ({e}); set them in Settings."
            rec = {"at": time.time(), "who": who, **source, "sha256": result["sha256"], "label": label,
                   "files": result["files"], "size": result["size"], "moved_aside": result["moved_aside"],
                   "kept": result["kept"], "suggested": suggestion,
                   "memory_note": cur.memory_gb < 6, "trouble": trouble}
            d.db.set_meta(KEY + server_id, json.dumps(rec))
            d.db.log(server_id, who, "server pack installed",
                     {"label": label, **source, "moved_aside": [m["name"] for m in result["moved_aside"]],
                      "suggested": sorted(suggestion)})
            return trouble or "Server pack installed. Check the settings, then press Apply."
        return run

    def _routes(self, app: FastAPI) -> None:
        d, svc, user = self.d, self, self.d.user

        @app.get("/api/servers/{server_id}/serverpack")
        def serverpack_state(server_id: str, who: str = Depends(user)):
            s = d.settings_of(d.get_server(server_id))
            why = svc.why_not(s)
            return {"available": not why, "reason": why, "last": last(d.db, server_id),
                    "zips": [] if why else svc.zips_in(s), "max_upload": serverpack.MAX_DOWNLOAD}

        @app.post("/api/servers/{server_id}/serverpack")
        def serverpack_install(server_id: str, body: PackBody, who: str = Depends(user)):
            """From a link plus its SHA-256."""
            s = svc.preconditions(server_id, body.label, body.url, body.sha256)

            def install(live, work, progress, owner, still_stopped):
                return serverpack.install(live, url=body.url, sha256=body.sha256, label=body.label, work=work, progress=progress,
                                          owner=owner, chown=backups.chown_tree, before_merge=still_stopped, **svc._opts())
            return d.start_job(server_id, "server pack", svc.work(server_id, s, body.label, who, {"url": body.url}, install), who)

        @app.post("/api/servers/{server_id}/serverpack/file")
        def serverpack_from_file(server_id: str, body: FileBody, who: str = Depends(user)):
            """From a .zip already in the server folder (for example copied there over the network share)."""
            s = svc.preconditions(server_id, body.label)
            if body.name not in {z["name"] for z in svc.zips_in(s)}:
                raise HTTPException(404, "There is no such .zip in the server folder")
            archive = Path(s.data_path) / body.name

            def install(live, work, progress, owner, still_stopped):
                return serverpack.install_file(live, archive, label=body.label, work=work, progress=progress, owner=owner,
                                               chown=backups.chown_tree, before_merge=still_stopped)
            return d.start_job(server_id, "server pack", svc.work(server_id, s, body.label, who, {"file": body.name}, install), who)

        @app.post("/api/servers/{server_id}/serverpack/upload")
        async def serverpack_upload(server_id: str, request: Request, label: str, name: str = "", who: str = Depends(user)):
            """From a .zip sent by the browser: the raw file as the request body, streamed to disk."""
            s = svc.preconditions(server_id, label)
            declared = int(request.headers.get("content-length") or 0)
            if declared > serverpack.MAX_DOWNLOAD:
                raise HTTPException(413, f"That file is over the {serverpack.MAX_DOWNLOAD // 1024**2} MB limit")
            work_dir = Path(d.cfg.data_dir) / "serverpack" / server_id
            archive = work_dir / "upload.zip"
            try:
                work_dir.mkdir(parents=True, exist_ok=True)
                total = 0
                with open(archive, "wb") as out:
                    async for chunk in request.stream():
                        total += len(chunk)
                        if total > serverpack.MAX_DOWNLOAD:
                            raise HTTPException(413, f"That file is over the {serverpack.MAX_DOWNLOAD // 1024**2} MB limit")
                        out.write(chunk)
                if not total:
                    raise HTTPException(400, "The upload was empty")
            except BaseException:
                archive.unlink(missing_ok=True)
                raise
            shown = "".join(c for c in Path(name.replace("\\", "/")).name if c.isalnum() or c in "._+- ")[:100]

            def install(live, work, progress, owner, still_stopped):
                return serverpack.install_file(live, archive, label=label, work=work, progress=progress, owner=owner,
                                               chown=backups.chown_tree, before_merge=still_stopped, delete_archive=True)
            try:
                return d.start_job(server_id, "server pack", svc.work(server_id, s, label, who, {"upload": shown}, install), who)
            except BaseException:
                archive.unlink(missing_ok=True)
                raise
