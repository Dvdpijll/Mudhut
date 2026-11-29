"""One-button server updates: routes, rollback and the wiring between `updates` (pure planning and
orchestration) and the app's Docker, backup and Apply machinery.

Everything the app owns is passed in through `Deps`, so this module does not reach into main.py."""
import html
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import backups, cfmods, custom_pack, emails, mods, packs, rcon, updates, versions
from .models import ServerSettings


class UpdateBody(BaseModel):
    loader: bool = True
    mods: bool = True
    minecraft: str = Field('', max_length=40, pattern=r'^[0-9A-Za-z._+-]*$')
    digest: str = Field('', max_length=64)
    override_dependencies: bool = False


class UpdateRollbackBody(BaseModel):
    confirm_world: bool = False
    restore_world: bool = False   # also put the world back from the pre-update backup (always the case for a Minecraft change)


class UpdateAutoBody(BaseModel):
    enabled: bool = False
    hour: int = Field(4, ge=0, le=23)


@dataclass
class Deps:
    db: object
    dk: object
    cfg: object
    user: Callable
    get_server: Callable
    live_settings: Callable
    pending: Callable
    known_status: Callable
    try_rcon: Callable
    check_world_free: Callable
    operation: Callable
    start_job: Callable
    run_backup: Callable
    make_apply_work: Callable
    stop_map_render: Callable            # may be defined after install(): pass a late-binding lambda
    alert_recipients: Callable           # () -> list of addresses
    alert_mail: Callable                 # (subject, text, html) -> None


class UpdateService:
    def __init__(self, app: FastAPI, d: Deps):
        self.d = d
        self._routes(app)

    # ---- planning -----------------------------------------------------------------
    def _update_mods(self, mod_list, mc, server_type):
        new, report = mods.update_all([m for m in mod_list if m.source == 'modrinth'], mc, server_type)
        if any(m.source == 'curseforge' for m in mod_list):
            new, cf_report = cfmods.update_all(new + [m for m in mod_list if m.source == 'curseforge'], mc, server_type,
                                               self.d.db.get_meta('cf_api_key'))
            report += cf_report
        return new, report

    def compute(self, s: ServerSettings, body: UpdateBody) -> dict:
        if body.minecraft:
            try:
                known = versions.minecraft_versions(s.type)
            except versions.VersionError as e:
                raise HTTPException(502, f"Couldn't look up Minecraft versions ({e})") from e
            if body.minecraft not in known:
                raise HTTPException(400, f"Minecraft {body.minecraft} is not available for {s.type.lower()}")
        try:
            return updates.compute(s, loaders=versions.loader_versions, update_mods=self._update_mods,
                                   minecraft=body.minecraft or None, want_loader=body.loader, want_mods=body.mods)
        except (versions.VersionError, mods.ModError, packs.PackError) as e:
            raise HTTPException(502, f"Couldn't check for updates: {e}") from e

    def newer(self, s: ServerSettings) -> list[dict]:
        """Every newer Minecraft version and whether this server's loader and mods are ready for it. Read-only."""
        try:
            ahead = updates.newer_minecraft(s.version, versions.minecraft_versions(s.type))
        except versions.VersionError:
            return []

        def one(mc):
            try:
                p = self.compute(s, UpdateBody(minecraft=mc))
            except HTTPException as e:
                return {'version': mc, 'ready': False, 'reason': str(e.detail), 'blocked_by': []}
            if p['supported'] and s.pack_source == 'custom':
                new = updates.updated_settings(s, p)       # the same pack check Apply runs, so "ready" never meets a refusal
                try:
                    bad = mods.problems(new.custom_mods, mc, new.type, new.loader_version)
                except Exception:
                    bad = []
                if bad:
                    names = ', '.join(dict.fromkeys(str(b.get('title') or b.get('mod') or '') for b in bad[:6]))
                    return {'version': mc, 'ready': False, 'reason': 'Pack problems after the move: ' + names, 'blocked_by': [], 'mods': len(p['mods'])}
            return {'version': mc, 'ready': bool(p['supported']), 'reason': '' if p['supported'] else p['reason'],
                    'blocked_by': [r['title'] for r in p['mod_errors']], 'mods': len(p['mods'])}
        with ThreadPoolExecutor(max_workers=4) as pool:
            return list(pool.map(one, ahead))

    def preconditions(self, server_id: str, row: dict, s: ServerSettings) -> None:
        d = self.d
        if not row['applied'] or d.pending(row):
            raise HTTPException(409, 'Apply pending settings before updating')
        why = updates.supported(s)
        if why:
            raise HTTPException(409, why)
        d.check_world_free(server_id, row)
        if s.pack_source == 'custom' and custom_pack.stale_mods(s):
            raise HTTPException(409, 'There are mod files on the server that the pack does not list. Review them in the Modpack tab and press Apply '
                                     'once before updating, so an update never changes what the world was built with.')
        self._require_empty(server_id, row, 'Updating needs an empty server; try again when nobody is online')

    def _require_empty(self, server_id: str, row: dict, message: str) -> None:
        if self.d.known_status(server_id)['state'] == 'running':
            players = rcon.parse_list(self.d.try_rcon(server_id, row, 'list', timeout=5) or '')
            if not players or players.get('online') != 0:
                raise HTTPException(409, message)

    # ---- events -------------------------------------------------------------------
    def event(self, sid: str, state: str, message: str) -> None:
        d = self.d
        message = message[:1500]
        if state == 'updated':
            updates.clear_available(d.db, sid)
        d.db.log(sid, 'mudhut', 'update ' + state, {'message': message})
        d.db.x('INSERT INTO health_events(server_id,at,kind,severity,title,detail) VALUES(?,?,?,?,?,?)',
               (sid, time.time(), 'update', 'info' if state == 'updated' else 'bad', 'Update ' + state + ': ' + message, '{}'))
        if d.db.get_meta('alerts') != '1' or not d.alert_recipients():
            return
        try:
            d.alert_mail('[Mudhut] Update ' + state, message, emails.layout(
                title='Update ' + state, kicker='Server update', preheader=message,
                body=emails.p(html.escape(message)), footer='Open Mudhut > the server page for details.'))
        except Exception:
            d.db.log(sid, 'system', 'update email failed')

    # ---- doing it -----------------------------------------------------------------
    def rollback_to(self, server_id: str, rec: dict, who: str, progress) -> None:
        """Back to the settings that were running before the update, proven by a real start."""
        d = self.d
        old = ServerSettings.model_validate_json(rec['old'])
        compose_file = d.cfg.stacks_dir / f"{server_id}.yml"
        if compose_file.exists():
            progress('stopping the server')
            d.dk.remove(compose_file)
        if rec.get('mc_changed') or rec.get('restore_world'):
            b = d.db.one("SELECT * FROM backups WHERE id=? AND state='ok'", (rec.get('backup_id'),))
            if not b or not Path(b['file']).is_file():
                raise RuntimeError('The backup taken before the update is missing, so the world cannot be restored')
            d.stop_map_render(server_id)
            kept = backups.restore(Path(b['file']), old.data_path, progress, staging_db=d.db)
            rec.update(world_restored=True, kept=kept.name)
            updates.save(d.db, server_id, rec)
        d.db.x('UPDATE servers SET settings=? WHERE id=?', (old.model_dump_json(), server_id))
        cur = d.get_server(server_id)
        d.make_apply_work(server_id, cur, old, who, False, [], take_backup=False)(progress)

    def work(self, server_id: str, row: dict, s: ServerSettings, plan: dict, who: str, override: bool):
        d = self.d
        new_s = updates.updated_settings(s, plan)
        old_json = row['applied']
        changes = updates.public_plan(plan)

        def run(progress):
            def backup() -> int:
                d.run_backup(server_id, 'pre-update', progress)
                self._require_empty(server_id, d.get_server(server_id), 'Players joined before the update; nothing was changed')
                r = d.db.one("SELECT id FROM backups WHERE server_id=? AND kind='pre-update' AND state='ok' "
                             "ORDER BY created_at DESC, id DESC LIMIT 1", (server_id,))
                if not r:
                    raise RuntimeError('The backup was not saved; nothing was changed')
                return r['id']

            def apply_new(p):
                d.db.x('UPDATE servers SET settings=? WHERE id=?', (new_s.model_dump_json(), server_id))
                cur = d.get_server(server_id)
                d.make_apply_work(server_id, cur, new_s, who, override, d.pending(cur), take_backup=False)(p)

            return updates.run_update(db=d.db, sid=server_id, old_json=old_json, changes=changes,
                mc_changed=bool(plan['new_minecraft']), backup=backup, apply_new=apply_new,
                restore_old=lambda rec, p: self.rollback_to(server_id, rec, who, p), progress=progress,
                notify=lambda state, text: self.event(server_id, state, text))
        return run

    # ---- operations (shared by the admin routes and the server-manager routes) ------------
    def last(self, server_id: str) -> dict:
        d = self.d
        d.get_server(server_id)
        rec = updates.load(d.db, server_id)
        if rec:
            rec = {k: v for k, v in rec.items() if k != 'old'}
        return {'last': rec, 'available': updates.available(d.db, server_id), 'auto': updates.auto_get(d.db, server_id)}

    def check(self, server_id: str, body: UpdateBody) -> dict:
        d = self.d
        row = d.get_server(server_id)
        s = d.live_settings(row)
        plan = self.compute(s, body)
        newer = []
        if not body.minecraft:
            updates.save_available(d.db, server_id, plan)
            if plan['supported']:
                newer = self.newer(s)
        return {**updates.public_plan(plan), 'newer': newer, 'pending': bool(d.pending(row)), 'applied': bool(row['applied'])}

    def apply(self, server_id: str, body: UpdateBody, who: str):
        d = self.d
        with d.operation(server_id, 'update') as reservation:
            row = d.get_server(server_id)
            s = d.live_settings(row)
            self.preconditions(server_id, row, s)
            if not body.digest:
                raise HTTPException(400, 'Check for updates first, then confirm the list you were shown')
            plan = self.compute(s, body)
            if not plan['supported']:
                raise HTTPException(409, plan['reason'])
            if not plan['has_changes']:
                raise HTTPException(409, 'Already up to date')
            if body.digest != plan['digest']:
                raise HTTPException(409, 'The available updates changed since you checked. Check again.')
            return d.start_job(server_id, 'update', self.work(server_id, row, s, plan, who, body.override_dependencies), who,
                               reservation=reservation)

    def rollback(self, server_id: str, body: UpdateRollbackBody, who: str):
        d = self.d
        with d.operation(server_id, 'update rollback') as reservation:
            row = d.get_server(server_id)
            rec = updates.load(d.db, server_id)
            if not rec or rec.get('state') not in updates.ROLLBACKABLE:
                raise HTTPException(409, 'There is no update to roll back')
            restore = bool(rec.get('mc_changed') or body.restore_world)
            if restore and not body.confirm_world:
                raise HTTPException(409, ('Rolling back a Minecraft version change' if rec.get('mc_changed') else 'Restoring the world')
                                    + ' puts the world back as it was before the update, so progress since then is lost. Confirm to continue.')
            rec['restore_world'] = restore
            d.check_world_free(server_id, row)
            self._require_empty(server_id, row, 'Rolling back needs an empty server; try again when nobody is online')

            def run(progress):
                if restore:
                    progress('backing up the current world first')
                    d.run_backup(server_id, 'pre-restore', progress, do_prune=False)
                self.rollback_to(server_id, rec, who, progress)
                rec.update(state='rolled back by admin')
                updates.save(d.db, server_id, rec)
                d.db.log(server_id, who, 'update rolled back by admin', {'backup_id': rec.get('backup_id')})
                return 'rolled back'
            return d.start_job(server_id, 'update rollback', run, who, reservation=reservation)

    # ---- routes -------------------------------------------------------------------
    def _routes(self, app: FastAPI) -> None:
        d, svc, user = self.d, self, self.d.user

        @app.get('/api/servers/{server_id}/updates')
        def updates_last(server_id: str, who: str = Depends(user)):
            return svc.last(server_id)

        @app.put('/api/servers/{server_id}/updates/auto')
        def updates_auto(server_id: str, body: UpdateAutoBody, who: str = Depends(user)):
            s = d.live_settings(d.get_server(server_id))
            why = updates.supported(s)
            if body.enabled and why:
                raise HTTPException(409, why)
            rec = updates.auto_set(d.db, server_id, body.enabled, body.hour)
            d.db.log(server_id, who, 'automatic updates ' + ('on' if body.enabled else 'off'), {'hour': rec['hour']})
            return rec

        @app.post('/api/servers/{server_id}/updates/check')
        def updates_check(server_id: str, body: UpdateBody, who: str = Depends(user)):
            return svc.check(server_id, body)

        @app.post('/api/servers/{server_id}/updates/apply')
        def updates_apply(server_id: str, body: UpdateBody, who: str = Depends(user)):
            return svc.apply(server_id, body, who)

        @app.post('/api/servers/{server_id}/updates/rollback')
        def updates_rollback(server_id: str, body: UpdateRollbackBody, who: str = Depends(user)):
            return svc.rollback(server_id, body, who)
