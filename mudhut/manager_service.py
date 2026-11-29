"""Server managers: players an admin trusts with ONE server.

A manager signs in on the player page like anyone else and gets a Manage panel for the servers
they were given. They can look (stats, health, logs, backup list) and look after the server:
start/stop/restart, back up, manage the whitelist and operators, change
the Minecraft/loader version, edit the mod list of a "build your own" pack, run updates (with the
same automatic rollback the admin has), and Apply. Memory and other settings, restoring or
deleting backups and other servers stay with the admin. Every call re-checks the flag the admin
set (player_servers.manager), so switching it off works at once.
"""
import re
from dataclasses import dataclass
from typing import Callable, Literal

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import adopt, mojang
from . import updates
from .models import LOADER_ENV, ServerSettings
from .update_service import UpdateBody, UpdateRollbackBody

IPV4 = re.compile(r'\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b')


class PowerBody(BaseModel):
    confirm: bool = False


class NameBody(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class ReasonBody(BaseModel):
    reason: str = Field('', max_length=300)


class VersionBody(BaseModel):
    version: str = Field(min_length=1, max_length=40, pattern=r'^[0-9A-Za-z._+-]+$')
    loader_version: str = Field('', max_length=40, pattern=r'^[0-9A-Za-z._+-]*$')


class ModAddBody(BaseModel):
    source: Literal['modrinth', 'curseforge'] = 'modrinth'
    file_id: str = Field('', pattern=r'^(?:[0-9]{1,12})?$')
    version_id: str = Field('', pattern=r'^(?:[A-Za-z0-9]{6,12})?$')
    project: str = Field(min_length=2, max_length=100, pattern=r'^[A-Za-z0-9._-]+$')


class ModSideBody(BaseModel):
    client_only: bool


class ModVersionBody(BaseModel):
    version_id: str = Field(pattern=r'^(?:[A-Za-z0-9]{6,12}|[0-9]{1,12})$')


class ModPinBody(BaseModel):
    pinned: bool


class AdoptBody(BaseModel):
    digest: str = Field(pattern=r'^[a-f0-9]{32}$')


@dataclass
class Deps:
    db: object
    player: Callable                 # FastAPI dependency: the signed-in player (or the admin previewing)
    get_server: Callable
    settings_of: Callable
    status: Callable                 # (sid) -> {'state': ...}
    online: Callable                 # (sid, row) -> {'online': n, 'players': [...]} | None
    logs: Callable                   # (sid, tail) -> str
    power: Callable                  # (sid, action, who)
    backup: Callable                 # (sid, who) -> job
    health: Callable                 # (sid, settings) -> dict
    lookup: Callable                 # (name) -> {'uuid', 'name'}
    grant: Callable                  # (sid, kind, acct, who)
    ungrant: Callable                # (sid, kind, uuid, who)
    active_job: Callable             # (sid) -> job | None
    pending: Callable                # (row) -> list of settings waiting for Apply
    apply: Callable                  # (sid, who) -> job
    save_settings: Callable          # (sid, ServerSettings, who)
    mc_versions: Callable            # (type) -> [versions]
    loader_versions: Callable        # (type, mc) -> [{id, label, recommended}]
    pack_view: Callable              # (sid)
    pack_search: Callable            # (sid, q, source)
    pack_cf_files: Callable          # (sid, project)
    pack_add: Callable               # (sid, source, project, file_id, version_id, who)
    pack_versions: Callable          # (sid, project, source)
    pack_preview: Callable           # (sid, project, version, source)
    pack_version: Callable           # (sid, project_id, version_id, who)
    pack_pin: Callable               # (sid, project_id, pinned, who)
    pack_remove: Callable            # (sid, project_id, who)
    pack_side: Callable              # (sid, project_id, client_only, who)
    pack_update: Callable            # (sid, who)
    adopt_preview: Callable          # (sid) -> what the mods folder holds and what is recognised
    adopt_apply: Callable            # (sid, digest, who)
    updates: object                  # UpdateService


def managed_ids(db, player_id: int) -> set[str]:
    return {r['server_id'] for r in db.q('SELECT server_id FROM player_servers WHERE player_id=? AND manager=1', (player_id,))}


def assigned_ids(db, player_id: int) -> set[str]:
    return {r['server_id'] for r in db.q('SELECT server_id FROM player_servers WHERE player_id=?', (player_id,))}


def install(app: FastAPI, d: Deps) -> None:
    def manager(server_id: str, me: dict = Depends(d.player)) -> dict:
        d.get_server(server_id)
        if me.get('admin'):
            return me
        # A world they cannot see answers like one that does not exist; only a world they can see but do not manage says no.
        if me.get('revoked') or server_id not in assigned_ids(d.db, me['id']):
            raise HTTPException(404, 'No such server')
        if server_id not in managed_ids(d.db, me['id']):
            raise HTTPException(403, 'You are not a manager of this server')
        return me

    def who_of(me: dict) -> str:
        return me['name'] if me.get('admin') else f"{me['name']} (manager)"

    @app.get('/api/play/{server_id}/manage')
    def overview(server_id: str, me: dict = Depends(manager)):
        row = d.get_server(server_id)
        s = d.settings_of(row)
        health = d.health(server_id, s)
        state = d.status(server_id).get('state')
        live = d.online(server_id, row) if state == 'running' else None
        backups = [dict(r) for r in d.db.q(
            "SELECT id, size, kind, state, created_at, check_ok FROM backups WHERE server_id=? AND state != 'deleted' "
            'ORDER BY created_at DESC LIMIT 15', (server_id,))]
        return {
            'server': {'id': server_id, 'name': s.name, 'state': state, 'version': s.version, 'type': s.type,
                       'online': live, 'job': d.active_job(server_id)},
            'health': {'status': health['status'], 'mem_pct': health.get('mem_pct'),
                       'recommendations': [{k: r.get(k) for k in ('id', 'severity', 'title', 'why', 'steps')} for r in health['recommendations']],
                       'events': [{k: e[k] for k in ('at', 'kind', 'severity', 'title')} for e in health['events'][:20]]},
            'backups': backups,
            'settings': {'type': s.type, 'version': s.version, 'loader_version': s.loader_version, 'pack_source': s.pack_source,
                         'custom_pack': s.pack_source == 'custom', 'adopt': {'available': not adopt.blocker(s), 'reason': adopt.blocker(s)},
                         'pending': d.pending(row),
                         'backup_before_apply': s.backup_before_apply,
                         'update_note': updates.supported(s) or ''},
            'ops': [{'uuid': p['uuid'], 'name': p['name']} for p in d.db.people(server_id, 'op')],
            'whitelist': [{'uuid': p['uuid'], 'name': p['name']} for p in d.db.people(server_id, 'whitelist')],
            'whitelist_on': s.whitelist_enabled,
        }

    @app.get('/api/play/{server_id}/manage/logs')
    def logs(server_id: str, tail: int = 200, me: dict = Depends(manager)):
        text = d.logs(server_id, max(10, min(tail, 1000)))
        return {'text': IPV4.sub('x.x.x.x', text)}      # players' addresses are private

    @app.post('/api/play/{server_id}/manage/power/{action}')
    def power(server_id: str, action: str, body: PowerBody, me: dict = Depends(manager)):
        if action not in ('start', 'stop', 'restart'):
            raise HTTPException(404, 'Unknown action')
        if action != 'start':
            row = d.get_server(server_id)
            live = d.online(server_id, row) if d.status(server_id).get('state') == 'running' else None
            n = (live or {}).get('online') or 0
            if n and not body.confirm:
                raise HTTPException(409, f"{n} player{'s are' if n != 1 else ' is'} online and will be disconnected. Confirm to continue.")
        return d.power(server_id, action, who_of(me))

    @app.post('/api/play/{server_id}/manage/backup')
    def backup(server_id: str, me: dict = Depends(manager)):
        return d.backup(server_id, who_of(me))

    @app.post('/api/play/{server_id}/manage/whitelist')
    def whitelist_add(server_id: str, body: NameBody, me: dict = Depends(manager)):
        try:
            acct = d.lookup(body.name.strip())
        except mojang.LookupError_ as e:
            raise HTTPException(400, str(e)) from e
        live = d.grant(server_id, 'whitelist', acct, who_of(me))     # whitelist only: never operator rights
        if live is None:
            raise HTTPException(409, f"{acct['name']} is already on the list")
        return {'ok': True, 'person': acct, 'live': live}

    @app.delete('/api/play/{server_id}/manage/whitelist/{uuid}')
    def whitelist_remove(server_id: str, uuid: str, me: dict = Depends(manager)):
        live = d.ungrant(server_id, 'whitelist', uuid, who_of(me))
        if live is None:
            raise HTTPException(404, 'Not on the list')
        return {'ok': True, 'live': live}

    # ---- operators ------------------------------------------------------------------
    @app.post('/api/play/{server_id}/manage/ops')
    def op_add(server_id: str, body: NameBody, me: dict = Depends(manager)):
        try:
            acct = d.lookup(body.name.strip())
        except mojang.LookupError_ as e:
            raise HTTPException(400, str(e)) from e
        live = d.grant(server_id, 'op', acct, who_of(me))
        if live is None:
            raise HTTPException(409, f"{acct['name']} is already an operator")
        return {'ok': True, 'person': acct, 'live': live}

    @app.delete('/api/play/{server_id}/manage/ops/{uuid}')
    def op_remove(server_id: str, uuid: str, me: dict = Depends(manager)):
        live = d.ungrant(server_id, 'op', uuid, who_of(me))
        if live is None:
            raise HTTPException(404, 'Not an operator')
        return {'ok': True, 'live': live}

    # ---- versions, updates and Apply ------------------------------------------------
    def row_settings(server_id: str):
        row = d.get_server(server_id)
        return row, d.settings_of(row)

    @app.get('/api/play/{server_id}/manage/versions')
    def versions_list(server_id: str, mc: str = '', me: dict = Depends(manager)):
        _, s = row_settings(server_id)
        if mc:
            if not re.fullmatch(r'[0-9A-Za-z._-]{1,20}', mc):
                raise HTTPException(400, 'bad version')
            return {'loaders': d.loader_versions(s.type, mc) if s.type in LOADER_ENV else []}
        return {'minecraft': d.mc_versions(s.type)}

    @app.put('/api/play/{server_id}/manage/version')
    def version_set(server_id: str, body: VersionBody, me: dict = Depends(manager)):
        _, s = row_settings(server_id)
        if s.pack_source in ('modrinth', 'curseforge', 'packwiz'):
            raise HTTPException(409, 'This server follows a published modpack, which decides its version. Ask an admin to change the pack.')
        if body.version not in d.mc_versions(s.type):
            raise HTTPException(400, f'Minecraft {body.version} is not available for {s.type.lower()}')
        change = {'version': body.version}
        if s.type in LOADER_ENV:
            # A loader build belongs to one Minecraft version: a new version with no loader chosen gets one pinned on Apply.
            change['loader_version'] = body.loader_version if (body.version != s.version or body.loader_version) else s.loader_version
        elif body.loader_version:
            raise HTTPException(400, 'This server type has no separate loader version')
        if all(getattr(s, k) == v for k, v in change.items()):
            raise HTTPException(409, 'That is already the current version')
        new = ServerSettings.model_validate({**s.model_dump(), **change})
        d.save_settings(server_id, new, who_of(me))
        return {'ok': True, 'pending': d.pending(d.get_server(server_id))}

    @app.get('/api/play/{server_id}/manage/updates')
    def updates_last(server_id: str, me: dict = Depends(manager)):
        out = d.updates.last(server_id)
        out.pop('auto', None)
        return out

    @app.post('/api/play/{server_id}/manage/updates/check')
    def updates_check(server_id: str, body: UpdateBody, me: dict = Depends(manager)):
        return d.updates.check(server_id, body)

    @app.post('/api/play/{server_id}/manage/updates/apply')
    def updates_apply(server_id: str, body: UpdateBody, me: dict = Depends(manager)):
        return d.updates.apply(server_id, body, who_of(me))

    @app.post('/api/play/{server_id}/manage/updates/rollback')
    def updates_rollback(server_id: str, body: UpdateRollbackBody, me: dict = Depends(manager)):
        return d.updates.rollback(server_id, body, who_of(me))

    @app.post('/api/play/{server_id}/manage/apply')
    def apply_changes(server_id: str, body: PowerBody, me: dict = Depends(manager)):
        row = d.get_server(server_id)
        live = d.online(server_id, row) if d.status(server_id).get('state') == 'running' else None
        n = (live or {}).get('online') or 0
        if n and not body.confirm:
            raise HTTPException(409, f"{n} player{'s are' if n != 1 else ' is'} online and will be disconnected while it restarts. Confirm to continue.")
        return d.apply(server_id, who_of(me))

    # ---- mods (a "build your own" pack) ---------------------------------------------
    @app.get('/api/play/{server_id}/manage/pack')
    def pack_get(server_id: str, me: dict = Depends(manager)):
        return d.pack_view(server_id)

    @app.get('/api/play/{server_id}/manage/pack/search')
    def pack_search(server_id: str, q: str, source: Literal['modrinth', 'curseforge'] = 'modrinth', me: dict = Depends(manager)):
        return d.pack_search(server_id, q, source)

    @app.get('/api/play/{server_id}/manage/pack/curseforge/{project}/files')
    def pack_cf(server_id: str, project: str, me: dict = Depends(manager)):
        return d.pack_cf_files(server_id, project)

    @app.post('/api/play/{server_id}/manage/pack/mods')
    def pack_mod_add(server_id: str, body: ModAddBody, me: dict = Depends(manager)):
        return d.pack_add(server_id, body.source, body.project, body.file_id, body.version_id, who_of(me))

    @app.get('/api/play/{server_id}/manage/pack/mods/{project}/versions')
    def pack_mod_versions(server_id: str, project: str, source: Literal['modrinth', 'curseforge'] = 'modrinth', me: dict = Depends(manager)):
        return d.pack_versions(server_id, project, source)

    @app.get('/api/play/{server_id}/manage/pack/mods/{project}/preview')
    def pack_mod_preview(server_id: str, project: str, version: str, source: Literal['modrinth', 'curseforge'] = 'modrinth', me: dict = Depends(manager)):
        return d.pack_preview(server_id, project, version, source)

    @app.post('/api/play/{server_id}/manage/pack/mods/{project_id}/version')
    def pack_mod_version(server_id: str, project_id: str, body: ModVersionBody, me: dict = Depends(manager)):
        return d.pack_version(server_id, project_id, body.version_id, who_of(me))

    @app.post('/api/play/{server_id}/manage/pack/mods/{project_id}/pin')
    def pack_mod_pin(server_id: str, project_id: str, body: ModPinBody, me: dict = Depends(manager)):
        return d.pack_pin(server_id, project_id, body.pinned, who_of(me))

    @app.delete('/api/play/{server_id}/manage/pack/mods/{project_id}')
    def pack_mod_remove(server_id: str, project_id: str, me: dict = Depends(manager)):
        return d.pack_remove(server_id, project_id, who_of(me))

    @app.post('/api/play/{server_id}/manage/pack/mods/{project_id}/side')
    def pack_mod_side(server_id: str, project_id: str, body: ModSideBody, me: dict = Depends(manager)):
        return d.pack_side(server_id, project_id, body.client_only, who_of(me))

    @app.post('/api/play/{server_id}/manage/pack/update')
    def pack_mods_update(server_id: str, me: dict = Depends(manager)):
        return d.pack_update(server_id, who_of(me))

    # ---- the mods already on the server ---------------------------------------------
    @app.get('/api/play/{server_id}/manage/pack/adopt/preview')
    def pack_adopt_preview(server_id: str, me: dict = Depends(manager)):
        return d.adopt_preview(server_id)

    @app.post('/api/play/{server_id}/manage/pack/adopt')
    def pack_adopt(server_id: str, body: AdoptBody, me: dict = Depends(manager)):
        return d.adopt_apply(server_id, body.digest, who_of(me))
