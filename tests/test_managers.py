"""Server managers: a player an admin trusts with one server can look after it from the player page,
and can do nothing else."""
import pytest

from test_access import new_player, prove, server
from test_join_proof import assign


def setup(admin):
    sid = server(admin)
    pid, pc = new_player(admin, mc='JoshMC')
    assign(admin, pid, sid)
    prove(admin, sid, pid)
    return sid, pid, pc


def make_manager(admin, pid, sid, on=True):
    return admin.c.post(f'/api/players/{pid}/access', json={'server_id': sid, 'kind': 'manager', 'on': on})


def test_only_assigned_proven_players_can_be_made_managers(admin):
    sid = server(admin)
    pid, pc = new_player(admin, mc='JoshMC')
    assert make_manager(admin, pid, sid).status_code == 409            # no access yet
    assign(admin, pid, sid)
    assert make_manager(admin, pid, sid).status_code == 409            # name not proven
    prove(admin, sid, pid)
    assert make_manager(admin, pid, sid).status_code == 200


def test_a_normal_player_cannot_manage(admin):
    sid, pid, pc = setup(admin)
    assert pc.get(f'/api/play/{sid}/manage').status_code == 403
    assert pc.post(f'/api/play/{sid}/manage/backup').status_code == 403
    card = next(s for s in pc.get('/api/play/state').json()['servers'] if s['id'] == sid)
    assert card['manager'] is False


def test_manager_sees_overview_and_the_panel_flag(admin):
    sid, pid, pc = setup(admin)
    assert make_manager(admin, pid, sid).status_code == 200
    card = next(s for s in pc.get('/api/play/state').json()['servers'] if s['id'] == sid)
    assert card['manager'] is True
    m = pc.get(f'/api/play/{sid}/manage')
    assert m.status_code == 200, m.text
    body = m.json()
    assert body['server']['id'] == sid and 'recommendations' in body['health'] and 'whitelist' in body
    assert 'patch' not in str(body['health'])                                  # nothing that edits settings is exposed
    assert pc.get('/api/players').status_code in (401, 403)                    # still no admin API
    assert body['settings']['backup_before_apply'] is True                      # the panel's Apply button says whether it backs up first


def test_manager_of_one_server_cannot_touch_another(admin):
    sid, pid, pc = setup(admin)
    other = server(admin, 'creative')
    assign(admin, pid, other)
    make_manager(admin, pid, sid)
    assert pc.get(f'/api/play/{sid}/manage').status_code == 200
    assert pc.get(f'/api/play/{other}/manage').status_code == 403
    assert pc.post(f'/api/play/{other}/manage/whitelist', json={'name': 'Bob'}).status_code == 403
    assert pc.post(f'/api/play/{other}/manage/power/restart', json={'confirm': True}).status_code == 403


def test_switching_manager_off_works_at_once(admin):
    sid, pid, pc = setup(admin)
    make_manager(admin, pid, sid)
    assert pc.get(f'/api/play/{sid}/manage').status_code == 200
    make_manager(admin, pid, sid, False)
    assert pc.get(f'/api/play/{sid}/manage').status_code == 403
    make_manager(admin, pid, sid)
    assign(admin, pid, sid, False)                                             # removing access removes the role too
    assert pc.get(f'/api/play/{sid}/manage').status_code == 404                # and the world looks like it is not there
    assign(admin, pid, sid)
    assert pc.get(f'/api/play/{sid}/manage').status_code == 403                # and it does not come back by itself


def test_manager_whitelist_add_remove_and_never_operator(admin):
    sid, pid, pc = setup(admin)
    make_manager(admin, pid, sid)
    r = pc.post(f'/api/play/{sid}/manage/whitelist', json={'name': 'Newbie'})
    assert r.status_code == 200, r.text
    uuid = r.json()['person']['uuid']
    assert 'Newbie' in [p['name'] for p in pc.get(f'/api/play/{sid}/manage').json()['whitelist']]
    assert pc.post(f'/api/play/{sid}/manage/whitelist', json={'name': 'Newbie'}).status_code == 409
    assert pc.delete(f'/api/play/{sid}/manage/whitelist/{uuid}').status_code == 200
    ops = [p['name'] for p in admin.c.get(f'/api/servers/{sid}').json()['ops']]
    assert 'Newbie' not in ops
    assert pc.post(f'/api/play/{sid}/manage/whitelist', json={'name': 'nobody'}).status_code == 400   # Mojang says no such account
    history = admin.c.get(f'/api/servers/{sid}/history').json()
    assert any('(manager)' in str(h) for h in history)                                              # attributed in the audit log


def test_restart_with_players_online_needs_confirmation(admin, monkeypatch):
    sid, pid, pc = setup(admin)
    make_manager(admin, pid, sid)
    state = admin.app.state
    monkeypatch.setattr(type(admin.rcon), '__call__',
                        lambda self, host, port, pw, cmd, timeout=5: 'There are 2 of a max of 10 players online: A, B' if cmd == 'list' else '')
    admin.dk.state[sid] = 'running'
    r = pc.post(f'/api/play/{sid}/manage/power/restart', json={})
    assert r.status_code == 409 and 'Confirm to continue' in r.json()['detail']
    assert pc.post(f'/api/play/{sid}/manage/power/restart', json={'confirm': True}).status_code == 200
    assert pc.post(f'/api/play/{sid}/manage/power/explode', json={'confirm': True}).status_code == 404


def test_manager_can_back_up_but_not_restore_or_change_settings(admin):
    sid, pid, pc = setup(admin)
    make_manager(admin, pid, sid)
    assert pc.post(f'/api/play/{sid}/manage/backup').status_code == 200
    assert pc.delete('/api/backups/1').status_code in (401, 403)
    assert pc.post('/api/backups/1/restore', json={}).status_code in (401, 403)
    assert pc.put(f'/api/servers/{sid}', json={}).status_code in (401, 403)
    assert pc.post(f'/api/servers/{sid}/apply').status_code in (401, 403)


def test_logs_hide_player_addresses(admin):
    sid, pid, pc = setup(admin)
    make_manager(admin, pid, sid)
    admin.dk.logs = lambda sid, tail=300: '[12:00:00] [Server thread/INFO]: Josh[/203.0.113.7:51234] logged in with entity id 5\n'
    text = pc.get(f'/api/play/{sid}/manage/logs').json()['text']
    assert 'logged in' in text and '203.0.113.7' not in text


# ---- operators, versions, updates, mods -------------------------------------------
from conftest import wait_job
from mudhut import versions
from test_updates import boots, check as update_check, fabric


def fabric_manager(admin, monkeypatch):
    sid = fabric(admin, monkeypatch)
    pid, pc = new_player(admin, mc='JoshMC')
    assign(admin, pid, sid)
    prove(admin, sid, pid)
    assert make_manager(admin, pid, sid).status_code == 200
    return sid, pid, pc


def test_manager_can_add_and_remove_operators(admin):
    sid, pid, pc = setup(admin)
    make_manager(admin, pid, sid)
    r = pc.post(f'/api/play/{sid}/manage/ops', json={'name': 'Helper'})
    assert r.status_code == 200, r.text
    uuid = r.json()['person']['uuid']
    assert 'Helper' in [p['name'] for p in pc.get(f'/api/play/{sid}/manage').json()['ops']]
    assert pc.post(f'/api/play/{sid}/manage/ops', json={'name': 'Helper'}).status_code == 409
    assert pc.delete(f'/api/play/{sid}/manage/ops/{uuid}').status_code == 200
    assert pc.delete(f'/api/play/{sid}/manage/ops/{uuid}').status_code == 404


def test_these_powers_still_need_the_manager_role(admin):
    sid, pid, pc = setup(admin)                                    # a normal player, not a manager
    for method, path, body in [('post', '/manage/ops', {'name': 'Helper'}), ('put', '/manage/version', {'version': '1.21.1'}),
                               ('post', '/manage/apply', {}), ('post', '/manage/updates/check', {}),
                               ('post', '/manage/pack/mods', {'project': 'sodium'}), ('post', '/manage/pack/update', None)]:
        r = getattr(pc, method)(f'/api/play/{sid}{path}', **({} if body is None else {'json': body}))
        assert r.status_code == 403, (path, r.status_code)


def test_manager_changes_version_then_applies(admin, monkeypatch):
    sid, pid, pc = fabric_manager(admin, monkeypatch)
    lst = pc.get(f'/api/play/{sid}/manage/versions').json()
    assert '1.21.2' in lst['minecraft']
    assert pc.put(f'/api/play/{sid}/manage/version', json={'version': '9.9.9'}).status_code == 400
    assert pc.put(f'/api/play/{sid}/manage/version', json={'version': '1.21.1'}).status_code == 409       # unchanged
    r = pc.put(f'/api/play/{sid}/manage/version', json={'version': '1.21.2', 'loader_version': '0.16.0'})
    assert r.status_code == 200, r.text
    assert 'version' in pc.get(f'/api/play/{sid}/manage').json()['settings']['pending']
    boots(admin, sid, ['ok'])
    job = pc.post(f'/api/play/{sid}/manage/apply', json={})
    assert job.status_code == 200, job.text
    assert wait_job(admin.c, job.json()['id'])['state'] == 'ok'
    s = admin.c.get(f'/api/servers/{sid}').json()['settings']
    assert (s['version'], s['loader_version']) == ('1.21.2', '0.16.0')
    assert not pc.get(f'/api/play/{sid}/manage').json()['settings']['pending']


def test_manager_cannot_change_other_settings_through_the_version_route(admin, monkeypatch):
    sid, pid, pc = fabric_manager(admin, monkeypatch)
    before = admin.c.get(f'/api/servers/{sid}').json()['settings']
    pc.put(f'/api/play/{sid}/manage/version', json={'version': '1.21.2', 'memory_gb': 60, 'type': 'VANILLA', 'data_path': '/x'})
    after = admin.c.get(f'/api/servers/{sid}').json()['settings']
    assert {k for k in after if after[k] != before[k]} <= {'version', 'loader_version'}


def test_manager_runs_an_update_with_rollback_available(admin, monkeypatch):
    sid, pid, pc = fabric_manager(admin, monkeypatch)
    plan = pc.post(f'/api/play/{sid}/manage/updates/check', json={})
    assert plan.status_code == 200 and plan.json()['new_loader'] == '0.16.0'
    boots(admin, sid, ['ok'])
    job = pc.post(f'/api/play/{sid}/manage/updates/apply', json={'digest': plan.json()['digest']})
    assert job.status_code == 200, job.text
    assert wait_job(admin.c, job.json()['id'])['state'] == 'ok'
    assert pc.get(f'/api/play/{sid}/manage/updates').json()['last']['state'] == 'updated'
    r = pc.post(f'/api/play/{sid}/manage/updates/rollback', json={})
    assert r.status_code == 200, r.text
    assert wait_job(admin.c, r.json()['id'])['state'] == 'ok'
    assert admin.c.get(f'/api/servers/{sid}').json()['settings']['loader_version'] == '0.15.0'


def test_apply_with_players_online_needs_confirmation(admin, monkeypatch):
    sid, pid, pc = setup(admin)
    make_manager(admin, pid, sid)
    monkeypatch.setattr(type(admin.rcon), '__call__',
                        lambda self, host, port, pw, cmd, timeout=5: 'There are 3 of a max of 10 players online: A, B, C' if cmd == 'list' else '')
    admin.dk.state[sid] = 'running'
    r = pc.post(f'/api/play/{sid}/manage/apply', json={})
    assert r.status_code == 409 and 'Confirm to continue' in r.json()['detail']


def test_mod_editing_is_limited_to_build_your_own_packs(admin):
    sid, pid, pc = setup(admin)
    make_manager(admin, pid, sid)
    assert pc.get(f'/api/play/{sid}/manage/pack').status_code == 200
    r = pc.post(f'/api/play/{sid}/manage/pack/mods', json={'project': 'sodium'})
    assert r.status_code == 409 and 'Build my own' in r.json()['detail']
    assert pc.post(f'/api/play/{sid}/manage/pack/mods', json={'project': '../bad'}).status_code == 422   # validated before it gets near Modrinth
