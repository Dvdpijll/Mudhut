import json

import pytest

from conftest import wait_job
from mudhut import updates, versions
from mudhut.models import CustomMod, ServerSettings
from test_api import create

FATAL = '[Server thread/ERROR]: Failed to start the minecraft server'
DONE = '[Server thread/INFO]: Done (1.2s)! For help, type "help"'


def builds(newest):
    return lambda t, mc: [{'id': newest, 'label': newest, 'recommended': True}, {'id': '0.1.0', 'label': '0.1.0', 'recommended': False}]


def empty_server(monkeypatch, admin):
    original = type(admin.rcon).__call__

    def call(self, host, port, password, cmd, timeout=5):
        if cmd == 'list':
            return 'There are 0 of a max of 10 players online:'
        return original(self, host, port, password, cmd, timeout)
    monkeypatch.setattr(type(admin.rcon), '__call__', call)


def fabric(admin, monkeypatch, loader='0.15.0', newest='0.16.0'):
    monkeypatch.setattr(versions, 'loader_versions', builds(newest))
    monkeypatch.setattr(versions, 'minecraft_versions', lambda t: ['1.21.2', '1.21.1'])
    sid = create(admin, type='FABRIC', loader_version=loader)
    job = admin.c.post(f'/api/servers/{sid}/apply')
    assert job.status_code == 200, job.text
    assert wait_job(admin.c, job.json()['id'])['state'] == 'ok'
    empty_server(monkeypatch, admin)
    return sid


def check(admin, sid, **body):
    r = admin.c.post(f'/api/servers/{sid}/updates/check', json=body)
    assert r.status_code == 200, r.text
    return r.json()


def apply_update(admin, sid, plan, **body):
    return admin.c.post(f'/api/servers/{sid}/updates/apply', json={'digest': plan['digest'], **body})


def boots(admin, sid, results):
    """Each Apply (container start) consumes the next outcome: 'ok', 'fail', or ('world', bytes) for an upgrade
    that also touches the world before failing."""
    state = {'n': 0}
    original = admin.dk.apply

    def apply(path):
        outcome = results[min(state['n'], len(results) - 1)]
        state['n'] += 1
        if isinstance(outcome, tuple):
            (admin.root / 'survival' / 'world' / 'level.dat').write_bytes(outcome[1])
            outcome = 'fail'
        admin.dk.boot_text[sid] = DONE if outcome == 'ok' else FATAL
        return original(path)
    admin.dk.apply = apply
    return state


# ---- planning -----------------------------------------------------------------
def settings(**kw):
    base = dict(name='T', subdomain='t', data_path='/x', version='1.21.1', type='FABRIC', loader_version='0.15.0')
    return ServerSettings(**{**base, **kw})


def test_plan_loader_and_digest_stable():
    p = updates.compute(settings(), loaders=builds('0.16.0'), update_mods=lambda m, mc, t: (m, []))
    assert p['new_loader'] == '0.16.0' and p['has_changes']
    assert p['digest'] == updates.compute(settings(), loaders=builds('0.16.0'), update_mods=lambda m, mc, t: (m, []))['digest']
    same = updates.compute(settings(loader_version='0.16.0'), loaders=builds('0.16.0'), update_mods=lambda m, mc, t: (m, []))
    assert not same['has_changes'] and same['new_loader'] is None


def test_plan_published_modpack_and_vanilla_not_supported():
    s = settings(pack_source='modrinth', modrinth_project='x', modrinth_version='y')
    assert not updates.compute(s, loaders=builds('1'), update_mods=None)['supported']
    v = ServerSettings(name='T', subdomain='t', data_path='/x', version='1.21.1', type='VANILLA')
    assert not updates.compute(v, loaders=builds('1'), update_mods=None)['supported']


def test_plan_minecraft_change_blocked_when_a_mod_has_no_file():
    mod = CustomMod(project_id='abcdef01', slug='abc', title='Abc', version_id='abcdef02', version_number='1', filename='a.jar',
                    url='https://cdn.modrinth.com/data/abc/a.jar', sha1='a' * 40, sha512='b' * 128,
                    game_versions=['1.21.1'], loaders=['fabric'])
    s = settings(pack_source='custom', custom_mods=[mod])
    plan = updates.compute(s, loaders=builds('0.16.0'), minecraft='1.21.2',
                           update_mods=lambda m, mc, t: (m, [{'title': 'Abc', 'from': '1', 'to': None, 'error': 'no file'}]))
    assert not plan['supported'] and 'Abc' in plan['reason']


def test_updated_settings_changes_only_what_was_asked():
    s = settings()
    plan = updates.compute(s, loaders=builds('0.16.0'), update_mods=lambda m, mc, t: (m, []), minecraft='1.21.2')
    new = updates.updated_settings(s, plan)
    assert (new.version, new.loader_version) == ('1.21.2', '0.16.0') and new.memory_gb == s.memory_gb


def test_newer_minecraft_spans_both_numbering_schemes():
    known = ['26.3', '26.2', '26.1.2', '1.21.11', '1.21.10', '1.21.9', '1.20.1']
    assert updates.newer_minecraft('1.21.10', known) == ['26.3', '26.2', '26.1.2', '1.21.11']
    assert updates.newer_minecraft('1.21.10', known, limit=2) == ['26.3', '26.2']
    assert updates.newer_minecraft('26.3', known) == []


# ---- API ------------------------------------------------------------------------
def test_check_is_read_only(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    before = admin.c.get(f'/api/servers/{sid}').json()
    plan = check(admin, sid)
    assert plan['new_loader'] == '0.16.0' and plan['digest']
    assert admin.c.get(f'/api/servers/{sid}').json()['settings']['loader_version'] == before['settings']['loader_version']
    assert admin.c.get(f'/api/servers/{sid}/updates').json()['last'] is None


def test_successful_update_backs_up_first_and_records(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    plan = check(admin, sid)
    boots(admin, sid, ['ok'])
    r = apply_update(admin, sid, plan)
    assert r.status_code == 200, r.text
    job = wait_job(admin.c, r.json()['id'])
    assert job['state'] == 'ok', job
    assert admin.c.get(f'/api/servers/{sid}').json()['settings']['loader_version'] == '0.16.0'
    last = admin.c.get(f'/api/servers/{sid}/updates').json()['last']
    assert last['state'] == 'updated' and last['backup_id'] and 'old' not in last
    kinds = [b['kind'] for b in admin.c.get(f'/api/servers/{sid}/backups').json()['backups']]
    assert 'pre-update' in kinds
    assert 'FABRIC_LOADER_VERSION: 0.16.0' in admin.dk.calls[-1][2]


def test_boot_failure_rolls_back_to_the_old_runtime(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    plan = check(admin, sid)
    boots(admin, sid, ['fail', 'ok'])
    r = apply_update(admin, sid, plan)
    job = wait_job(admin.c, r.json()['id'])
    assert job['state'] == 'failed' and 'rolled back' in json.dumps(job)
    detail = admin.c.get(f'/api/servers/{sid}').json()
    assert detail['settings']['loader_version'] == '0.15.0'
    assert not detail.get('pending')
    last = admin.c.get(f'/api/servers/{sid}/updates').json()['last']
    assert last['state'] == 'rolled back' and 'Failed to start' in last['error']
    assert 'FABRIC_LOADER_VERSION: 0.15.0' in admin.dk.calls[-1][2]
    assert admin.dk.state[sid] == 'running'


def test_rollback_that_also_fails_is_loud_and_keeps_backup(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    plan = check(admin, sid)
    boots(admin, sid, ['fail', 'fail'])
    job = wait_job(admin.c, apply_update(admin, sid, plan).json()['id'])
    assert job['state'] == 'failed' and 'rollback failed too' in json.dumps(job)
    last = admin.c.get(f'/api/servers/{sid}/updates').json()['last']
    assert last['state'] == 'rollback failed' and last['rollback_error']
    assert any(b['kind'] == 'pre-update' and b['state'] == 'ok' for b in admin.c.get(f'/api/servers/{sid}/backups').json()['backups'])


def test_minecraft_upgrade_failure_restores_the_world(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    level = admin.root / 'survival' / 'world' / 'level.dat'
    assert level.read_bytes() == b'level'
    plan = check(admin, sid, minecraft='1.21.2')
    assert plan['new_minecraft'] == '1.21.2' and plan['supported']
    boots(admin, sid, [('world', b'upgraded'), 'ok'])
    job = wait_job(admin.c, apply_update(admin, sid, plan, minecraft='1.21.2').json()['id'])
    assert job['state'] == 'failed'
    assert level.read_bytes() == b'level'
    detail = admin.c.get(f'/api/servers/{sid}').json()['settings']
    assert detail['version'] == '1.21.1' and detail['loader_version'] == '0.15.0'
    assert admin.c.get(f'/api/servers/{sid}/updates').json()['last']['world_restored'] is True


def test_refusals(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    plan = check(admin, sid)
    assert admin.c.post(f'/api/servers/{sid}/updates/apply', json={}).status_code == 400          # no digest
    assert apply_update(admin, sid, {**plan, 'digest': 'stale'}).status_code == 409                 # changed since
    monkeypatch.undo()                                                                              # Steve is online again
    monkeypatch.setattr(versions, 'loader_versions', builds('0.16.0'))
    assert apply_update(admin, sid, plan).status_code == 409
    assert admin.c.get(f'/api/servers/{sid}').json()['settings']['loader_version'] == '0.15.0'


def test_up_to_date_and_unsupported(admin, monkeypatch):
    sid = fabric(admin, monkeypatch, loader='0.16.0', newest='0.16.0')
    plan = check(admin, sid)
    assert not plan['has_changes']
    assert apply_update(admin, sid, plan).status_code == 409
    vanilla = create(admin, 'plain', type='VANILLA')
    assert check(admin, vanilla)['supported'] is False


def test_manual_rollback_after_success(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    plan = check(admin, sid)
    boots(admin, sid, ['ok'])
    assert wait_job(admin.c, apply_update(admin, sid, plan).json()['id'])['state'] == 'ok'
    r = admin.c.post(f'/api/servers/{sid}/updates/rollback', json={})
    assert r.status_code == 200, r.text
    assert wait_job(admin.c, r.json()['id'])['state'] == 'ok'
    assert admin.c.get(f'/api/servers/{sid}').json()['settings']['loader_version'] == '0.15.0'
    assert admin.c.get(f'/api/servers/{sid}/updates').json()['last']['state'] == 'rolled back by admin'
    assert admin.c.post(f'/api/servers/{sid}/updates/rollback', json={}).status_code == 409


def test_manual_rollback_of_minecraft_change_needs_confirmation(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    plan = check(admin, sid, minecraft='1.21.2')
    boots(admin, sid, ['ok'])
    assert wait_job(admin.c, apply_update(admin, sid, plan, minecraft='1.21.2').json()['id'])['state'] == 'ok'
    assert admin.c.post(f'/api/servers/{sid}/updates/rollback', json={}).status_code == 409
    r = admin.c.post(f'/api/servers/{sid}/updates/rollback', json={'confirm_world': True})
    assert r.status_code == 200
    assert wait_job(admin.c, r.json()['id'])['state'] == 'ok'
    assert admin.c.get(f'/api/servers/{sid}').json()['settings']['version'] == '1.21.1'
    kinds = [b['kind'] for b in admin.c.get(f'/api/servers/{sid}/backups').json()['backups']]
    assert 'pre-restore' in kinds


def test_update_routes_need_admin(env):
    for path in ('/updates', '/updates/check', '/updates/apply', '/updates/rollback'):
        method = env.c.get if path == '/updates' else env.c.post
        r = method(f'/api/servers/x{path}', **({} if path == '/updates' else {'json': {}}))
        assert r.status_code in (401, 403)


# ---- Mudhut itself dying mid-update ----------------------------------------------
@pytest.mark.parametrize('stage', ['updating', 'rolling back'])
def test_startup_marks_a_cut_off_update_interrupted(admin, monkeypatch, stage):
    sid = fabric(admin, monkeypatch)
    plan = check(admin, sid)
    boots(admin, sid, ['ok'])
    assert wait_job(admin.c, apply_update(admin, sid, plan).json()['id'])['state'] == 'ok'
    rec = updates.load(admin.app.state.db, sid)
    rec.update(state=stage)
    updates.save(admin.app.state.db, sid, rec)
    done = updates.reconcile(admin.app.state.db)
    assert [s for s, _ in done] == [sid]
    last = admin.c.get(f'/api/servers/{sid}/updates').json()['last']
    assert last['state'] == 'interrupted' and last['interrupted_from'] == stage and 'Roll back' in last['note']
    assert updates.reconcile(admin.app.state.db) == []                      # idempotent


def test_reconcile_leaves_finished_records_alone(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    plan = check(admin, sid)
    boots(admin, sid, ['ok'])
    wait_job(admin.c, apply_update(admin, sid, plan).json()['id'])
    assert updates.reconcile(admin.app.state.db) == []
    assert admin.c.get(f'/api/servers/{sid}/updates').json()['last']['state'] == 'updated'


def test_rollback_from_an_interrupted_update(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    plan = check(admin, sid)
    boots(admin, sid, ['ok'])
    wait_job(admin.c, apply_update(admin, sid, plan).json()['id'])
    rec = updates.load(admin.app.state.db, sid)
    rec.update(state='updating')
    updates.save(admin.app.state.db, sid, rec)
    updates.reconcile(admin.app.state.db)
    r = admin.c.post(f'/api/servers/{sid}/updates/rollback', json={})
    assert r.status_code == 200, r.text
    assert wait_job(admin.c, r.json()['id'])['state'] == 'ok'
    assert admin.c.get(f'/api/servers/{sid}').json()['settings']['loader_version'] == '0.15.0'
    assert admin.c.get(f'/api/servers/{sid}/updates').json()['last']['state'] == 'rolled back by admin'


def test_manual_rollback_can_also_restore_the_world_when_asked(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    level = admin.root / 'survival' / 'world' / 'level.dat'
    plan = check(admin, sid)
    boots(admin, sid, ['ok'])
    assert wait_job(admin.c, apply_update(admin, sid, plan).json()['id'])['state'] == 'ok'
    level.write_bytes(b'changed by new mods')
    url = f'/api/servers/{sid}/updates/rollback'
    assert admin.c.post(url, json={'restore_world': True}).status_code == 409        # needs confirmation
    r = admin.c.post(url, json={'restore_world': True, 'confirm_world': True})
    assert r.status_code == 200, r.text
    assert wait_job(admin.c, r.json()['id'])['state'] == 'ok'
    assert level.read_bytes() == b'level'
    assert admin.c.get(f'/api/servers/{sid}/updates').json()['last']['world_restored'] is True


def test_manual_rollback_keeps_the_world_by_default(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    level = admin.root / 'survival' / 'world' / 'level.dat'
    plan = check(admin, sid)
    boots(admin, sid, ['ok'])
    wait_job(admin.c, apply_update(admin, sid, plan).json()['id'])
    level.write_bytes(b'changed by new mods')
    assert wait_job(admin.c, admin.c.post(f'/api/servers/{sid}/updates/rollback', json={}).json()['id'])['state'] == 'ok'
    assert level.read_bytes() == b'changed by new mods'
    assert not admin.c.get(f'/api/servers/{sid}/updates').json()['last'].get('world_restored')


def test_check_lists_newer_minecraft_and_whether_mods_are_ready(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    monkeypatch.setattr(versions, 'minecraft_versions', lambda t: ['1.21.3', '1.21.2', '1.21.1'])
    monkeypatch.setattr(versions, 'loader_versions', lambda t, mc: [] if mc == '1.21.3' else builds('0.16.0')(t, mc))
    plan = check(admin, sid)
    assert [(v['version'], v['ready']) for v in plan['newer']] == [('1.21.3', False), ('1.21.2', True)]
    assert 'No fabric loader' in plan['newer'][0]['reason']
    assert check(admin, sid, minecraft='1.21.2')['newer'] == []      # only the plain check looks ahead
