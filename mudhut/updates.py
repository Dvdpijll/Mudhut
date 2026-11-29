"""One-button server updates with automatic rollback.

Pure planning and orchestration live here; the app injects Docker, backups and Apply.
Nothing updates by itself: an admin asks for a check, confirms the change list, and
the job either ends with a server that reached Done or puts the old runtime back.
"""
import hashlib
import json
import time
from typing import Callable, Optional

from . import versions
from .models import LOADER_ENV, ServerSettings

KEY = 'update_last:'
AVAILABLE = 'update_avail:'
AUTO = 'update_auto:'


class UpdateRolledBack(RuntimeError):
    """The updated server did not start and the previous runtime is running again."""


def supported(s: ServerSettings) -> Optional[str]:
    """None when this server can be updated here, else a plain-words reason."""
    if s.type not in LOADER_ENV:
        return 'Only Fabric, Quilt, NeoForge and Forge servers have a loader to update.'
    if s.pack_source in ('modrinth', 'curseforge', 'packwiz'):
        return 'This server follows a published modpack. Change its version in the Modpack tab; the pack decides the loader and mods.'
    if not s.version or s.version.upper() == 'LATEST':
        return 'Pick a Minecraft version in Settings first.'
    return None


def newer_minecraft(current: str, known: list[str], limit: int = 6) -> list[str]:
    """The stable versions above this server's one, newest first, so an admin never has to know what came out."""
    ahead = sorted({v for v in known if versions._sort_key(v) > versions._sort_key(current)}, key=versions._sort_key, reverse=True)
    return ahead[:limit]


def recommended_loader(builds: list[dict]) -> Optional[str]:
    pick = next((b for b in builds if b.get('recommended')), builds[0] if builds else None)
    return pick['id'] if pick else None


def digest(plan: dict) -> str:
    """Identifies the change list an admin confirmed, so a later check can't slip in different changes."""
    core = {'loader': plan.get('new_loader'), 'minecraft': plan.get('new_minecraft'),
            'mods': [(m['title'], m['from'], m['to']) for m in plan.get('mods', [])]}
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()[:16]


def compute(s: ServerSettings, *, loaders: Callable, update_mods: Callable,
            minecraft: Optional[str] = None, want_loader: bool = True, want_mods: bool = True) -> dict:
    """Read-only. update_mods(mods, mc, type) -> (new_mods, report) for the pack's mods."""
    plan = {'supported': True, 'reason': '', 'loader': None, 'new_loader': None, 'minecraft': s.version,
            'new_minecraft': minecraft if minecraft and minecraft != s.version else None,
            'mods': [], 'mod_errors': [], 'new_mods': None, 'notes': [], 'has_changes': False}
    why = supported(s)
    if why:
        return {**plan, 'supported': False, 'reason': why}
    mc = plan['new_minecraft'] or s.version
    if want_loader:
        builds = loaders(s.type, mc)
        best = recommended_loader(builds)
        if best is None:
            plan['notes'].append(f'No {s.type.lower()} loader is listed for Minecraft {mc}.')
            if plan['new_minecraft']:
                plan['supported'], plan['reason'] = False, f'No {s.type.lower()} loader exists for Minecraft {mc} yet.'
        elif best != s.loader_version:
            plan['loader'] = {'current': s.loader_version or '(newest on each start)', 'new': best}
            plan['new_loader'] = best
    if s.pack_source == 'custom' and want_mods and s.custom_mods:
        new, report = update_mods(s.custom_mods, mc, s.type)
        plan['new_mods'] = new
        plan['mods'] = [r for r in report if r.get('to')]
        plan['mod_errors'] = [r for r in report if r.get('error')]
        if plan['new_minecraft'] and plan['mod_errors']:
            plan['supported'] = False
            names = ', '.join(r['title'] for r in plan['mod_errors'][:6])
            plan['reason'] = f'Some mods have no file for Minecraft {mc}: {names}. Remove them or stay on {s.version}.'
    elif s.pack_source == 'none':
        plan['notes'].append('Mods you placed by hand are not managed by Mudhut and are not changed.')
    if plan['new_minecraft']:
        plan['notes'].append('Changing the Minecraft version upgrades the world. If the server fails to start, '
                             'the world is restored from the backup taken first.')
    plan['has_changes'] = bool(plan['new_loader'] or plan['new_minecraft'] or plan['mods'])
    plan['digest'] = digest(plan)
    return plan


def updated_settings(s: ServerSettings, plan: dict) -> ServerSettings:
    change = {}
    if plan.get('new_minecraft'):
        change['version'] = plan['new_minecraft']
    if plan.get('new_loader'):
        change['loader_version'] = plan['new_loader']
    elif plan.get('new_minecraft'):
        change['loader_version'] = ''
    if plan.get('new_mods') is not None and (plan.get('mods') or plan.get('new_minecraft')):
        change['custom_mods'] = plan['new_mods']
    return s.model_copy(update=change)


def public_plan(plan: dict) -> dict:
    """What the page gets: no model objects."""
    return {k: v for k, v in plan.items() if k != 'new_mods'}


def load(db, sid: str) -> Optional[dict]:
    raw = db.get_meta(KEY + sid)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def save(db, sid: str, rec: dict) -> None:
    db.set_meta(KEY + sid, json.dumps(rec))


def run_update(*, db, sid: str, old_json: str, changes: dict, mc_changed: bool,
               backup: Callable[[], int], apply_new: Callable, restore_old: Callable,
               progress: Callable, notify: Callable = lambda state, text: None, now=time.time) -> str:
    """backup() -> backup id. apply_new(progress) must return only when Minecraft reached Done
    and raise otherwise. restore_old(rec, progress) must bring the old runtime back to Done."""
    progress('Backing up before the update')
    backup_id = backup()
    rec = {'at': now(), 'state': 'updating', 'changes': changes, 'mc_changed': mc_changed,
           'backup_id': backup_id, 'old': old_json, 'error': '', 'world_restored': False}
    save(db, sid, rec)
    try:
        apply_new(progress)
    except Exception as exc:
        rec.update(state='rolling back', error=str(exc)[:600])
        save(db, sid, rec)
        progress('The updated server did not start - putting the old version back')
        try:
            restore_old(rec, progress)
        except Exception as bad:
            rec.update(state='rollback failed', rollback_error=str(bad)[:600])
            save(db, sid, rec)
            notify('rollback failed', 'The update failed to start and the automatic rollback also failed. '
                   'The server is left stopped; a backup taken just before the update is kept. ' + rec['rollback_error'])
            raise RuntimeError('Update failed and the rollback failed too: ' + rec['rollback_error']) from bad
        rec.update(state='rolled back')
        save(db, sid, rec)
        notify('rolled back', 'The update did not start, so the previous version was put back and is running. ' + rec['error'])
        raise UpdateRolledBack('Update failed to start and was rolled back: ' + rec['error'])
    rec.update(state='updated')
    save(db, sid, rec)
    notify('updated', 'Updated and running: ' + summary(changes))
    return 'updated'


IN_FLIGHT = ('updating', 'rolling back')
# States the admin can roll back from: the update finished, or Mudhut was cut off mid-way, or the automatic rollback failed.
ROLLBACKABLE = ('updated', 'interrupted', 'rollback failed')


def interrupted_note(rec: dict) -> str:
    """Plain words for an update that Mudhut itself did not live to finish."""
    stage = 'putting the old version back' if rec.get('interrupted_from') == 'rolling back' else 'updating'
    world = (' The world was upgraded or may have been, so rolling back also restores it from the backup taken '
             'just before the update (progress since then is lost).') if rec.get('mc_changed') else ''
    return (f'Mudhut stopped while {stage}, so nobody knows whether the server came up on the new or the old version. '
            'Check the server, then either press "Roll back" to return to the version from before the update, '
            f'or leave it if it is running as you want. A backup from just before the update is kept.{world}')


def reconcile(db, now=time.time) -> list[tuple[str, dict]]:
    """Startup: an update record still 'updating' or 'rolling back' was cut off by a crash or restart.
    Mark it so the page tells the truth instead of showing an update in progress forever."""
    out = []
    for r in db.q('SELECT key FROM meta WHERE key LIKE ?', (KEY + '%',)):
        sid = r['key'][len(KEY):]
        rec = load(db, sid)
        if not rec or rec.get('state') not in IN_FLIGHT:
            continue
        rec.update(interrupted_from=rec['state'], state='interrupted', interrupted_at=now())
        rec['note'] = interrupted_note(rec)
        save(db, sid, rec)
        out.append((sid, rec))
    return out


def summary(changes: dict) -> str:
    bits = []
    if changes.get('loader'):
        bits.append(f"loader {changes['loader']['current']} to {changes['loader']['new']}")
    if changes.get('new_minecraft'):
        bits.append(f"Minecraft {changes.get('minecraft')} to {changes['new_minecraft']}")
    if changes.get('mods'):
        bits.append(f"{len(changes['mods'])} mod(s)")
    return ', '.join(bits) or 'no changes'


# ---- "updates available" (checked daily) and the optional overnight update ---------------
def _json(raw, default):
    try:
        return json.loads(raw) if raw else default
    except ValueError:
        return default


def available(db, sid: str) -> Optional[dict]:
    return _json(db.get_meta(AVAILABLE + sid), None)


def save_available(db, sid: str, plan: dict, now=time.time) -> dict:
    """Remember what a read-only check found, so the server list can show a dot without asking Modrinth each time."""
    rec = {'at': now(), 'has': bool(plan.get('supported') and plan.get('has_changes')),
           'loader': plan.get('new_loader'), 'mods': len(plan.get('mods', []))}
    db.set_meta(AVAILABLE + sid, json.dumps(rec))
    return rec


def clear_available(db, sid: str) -> None:
    db.x('DELETE FROM meta WHERE key=?', (AVAILABLE + sid,))


def auto_get(db, sid: str) -> dict:
    rec = _json(db.get_meta(AUTO + sid), {})
    return {'enabled': bool(rec.get('enabled')), 'hour': int(rec.get('hour', 4)), 'last_day': rec.get('last_day', '')}


def auto_set(db, sid: str, enabled: bool, hour: int) -> dict:
    rec = auto_get(db, sid)
    rec.update(enabled=bool(enabled), hour=max(0, min(23, int(hour))))
    db.set_meta(AUTO + sid, json.dumps(rec))
    return rec


def auto_due(rec: dict, local) -> bool:
    """True during the chosen hour, once per day. `local` is a datetime in the admin's time zone."""
    return rec['enabled'] and local.hour == rec['hour'] and rec['last_day'] != local.strftime('%Y-%m-%d')


def auto_mark(db, sid: str, local) -> None:
    rec = auto_get(db, sid)
    rec['last_day'] = local.strftime('%Y-%m-%d')
    db.set_meta(AUTO + sid, json.dumps(rec))
