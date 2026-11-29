import hashlib
import json
import tarfile
import threading
from pathlib import Path

import bcrypt
import pytest
import yaml
from fastapi.testclient import TestClient

from conftest import wait_job
from test_api import create
from mudhut import auth, backups, pack_snapshots, rcon
from mudhut.compose import render
from mudhut.docker_ctl import DockerUnavailable
from mudhut.main import create_app
from mudhut.models import ServerSettings


def applied(admin):
    sid = create(admin)
    assert wait_job(admin.c, admin.c.post(f'/api/servers/{sid}/apply').json()['id'])['state'] == 'ok'
    return sid


@pytest.mark.parametrize('command', ['save-off', 'save-all flush', 'save-on'])
def test_backup_refuses_unconfirmed_commands(admin, monkeypatch, command):
    sid = applied(admin)
    original = type(admin.rcon).__call__
    def failure(self, host, port, password, cmd, timeout=5):
        if cmd == command:
            raise rcon.RconError('timeout')
        return original(self, host, port, password, cmd, timeout)
    monkeypatch.setattr(type(admin.rcon), '__call__', failure)
    job = wait_job(admin.c, admin.c.post(f'/api/servers/{sid}/backups').json()['id'])
    assert job['state'] == 'failed'
    assert not admin.app.state.db.one("SELECT 1 FROM backups WHERE server_id=? AND kind='manual' AND state='ok'", (sid,))
    assert bool(admin.app.state.db.get_meta('save_pause:' + sid)) == (command == 'save-on')


def test_restart_recovers_disabled_saves(admin):
    sid = applied(admin)
    admin.app.state.db.set_meta('save_pause:' + sid, 'interrupted')
    app = create_app(admin.cfg, docker=admin.dk, rcon_cmd=admin.rcon)
    assert 'save-on' in admin.rcon.sent
    assert not app.state.db.get_meta('save_pause:' + sid)


def test_restore_uses_archived_runtime_and_no_newer_jars(admin):
    sid = applied(admin)
    folder = admin.root / sid
    (folder / 'server.jar').write_text('old jar')
    wait_job(admin.c, admin.c.post(f'/api/servers/{sid}/backups').json()['id'])
    bid = admin.c.get(f'/api/servers/{sid}/backups').json()['backups'][0]['id']
    old = admin.c.get(f'/api/servers/{sid}').json()['settings']
    admin.c.put(f'/api/servers/{sid}', json={**old, 'version': '1.21.2'})
    wait_job(admin.c, admin.c.post(f'/api/servers/{sid}/apply').json()['id'])
    (folder / 'server.jar').write_text('new jar')
    job = wait_job(admin.c, admin.c.post(f'/api/backups/{bid}/restore').json()['id'])
    assert job['state'] == 'ok', job
    doc = yaml.safe_load((admin.cfg.stacks_dir / f'{sid}.yml').read_text())
    assert doc['services']['server']['environment']['VERSION'] == old['version']
    assert admin.c.get(f'/api/servers/{sid}').json()['settings']['version'] == old['version']
    assert not (folder / 'server.jar').exists()
    assert any(p.joinpath('server.jar').read_text() == 'new jar' for p in admin.root.glob(sid+'.before-restore-*'))


def test_restore_refuses_legacy_backup_without_runtime(admin):
    sid = applied(admin)
    wait_job(admin.c, admin.c.post(f'/api/servers/{sid}/backups').json()['id'])
    bid = admin.c.get(f'/api/servers/{sid}/backups').json()['backups'][0]['id']
    admin.app.state.db.x('UPDATE backups SET runtime=NULL WHERE id=?', (bid,))
    assert admin.c.post(f'/api/backups/{bid}/restore').status_code == 409


def test_pre_import_backup_does_not_claim_target_runtime(admin):
    sid = applied(admin)
    r = admin.app.state.db.one("SELECT runtime FROM backups WHERE server_id=? AND kind='pre-apply'", (sid,))
    assert r['runtime'] is None


def test_unknown_docker_state_never_swaps_world(admin):
    sid = applied(admin)
    wait_job(admin.c, admin.c.post(f'/api/servers/{sid}/backups').json()['id'])
    bid = admin.c.get(f'/api/servers/{sid}/backups').json()['backups'][0]['id']
    admin.dk.status = lambda sid: {'state': 'unknown', 'detail': 'timeout'}
    assert admin.c.post(f'/api/backups/{bid}/restore').status_code == 503
    job = wait_job(admin.c, admin.c.post(f'/api/servers/{sid}/backups').json()['id'])
    assert job['state'] == 'failed'
    assert not list(admin.root.glob(sid+'.before-restore-*'))


def test_failed_docker_ownership_check_blocks_apply(admin):
    sid = create(admin)
    def unavailable():
        raise DockerUnavailable('socket timeout')
    admin.dk.all_minecraft = unavailable
    assert admin.c.post(f'/api/servers/{sid}/apply').status_code == 503


def test_unreadable_file_does_not_become_good_archive(tmp_path, monkeypatch):
    src = tmp_path / 'world'; src.mkdir(); (src / 'region.mca').write_text('chunks')
    def denied(*args, **kwargs):
        raise PermissionError('unreadable chunks')
    monkeypatch.setattr(tarfile.TarFile, 'add', denied)
    with pytest.raises(PermissionError):
        backups.create(str(src), tmp_path / 'backups', 'world', 'manual', lambda p: None)
    assert not list((tmp_path / 'backups').glob('*.tar.gz*'))


def test_symlink_world_subdirectory_is_rejected(tmp_path):
    src = tmp_path / 'server'; src.mkdir()
    target = tmp_path / 'world'; target.mkdir(); (target / 'level.dat').write_text('world')
    try:
        (src / 'world').symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip('Symlinks require platform privileges')
    with pytest.raises(OSError, match='symlink'):
        backups.create(str(src), tmp_path / 'backups', 'server', 'manual', lambda p: None)


def test_restore_never_deletes_existing_scratch_named_world(tmp_path):
    live = tmp_path / 'server'; live.mkdir(); (live / 'level.dat').write_text('one')
    other = tmp_path / 'server.mudhut-restore'; other.mkdir(); (other / 'level.dat').write_text('two')
    archive, _ = backups.create(str(live), tmp_path / 'backups', 'one', 'manual', lambda p: None)
    backups.restore(archive, str(live), lambda p: None)
    assert (other / 'level.dat').read_text() == 'two'


def test_failed_second_rename_restores_original_folder(tmp_path, monkeypatch):
    live = tmp_path / 'server'; live.mkdir(); (live / 'level.dat').write_text('old')
    archive, _ = backups.create(str(live), tmp_path / 'backups', 'server', 'manual', lambda p: None)
    original = backups.os.replace
    def failure(src, dest):
        if Path(src).name.startswith('.mudhut-restore-'):
            raise OSError('rename failed')
        return original(src, dest)
    monkeypatch.setattr(backups.os, 'replace', failure)
    with pytest.raises(OSError):
        backups.restore(archive, str(live), lambda p: None)
    assert (live / 'level.dat').read_text() == 'old'


def test_power_lock_blocks_world_jobs_and_settings(admin):
    sid = applied(admin)
    entered, release = threading.Event(), threading.Event()
    def stop(sid):
        entered.set(); release.wait(5)
    admin.dk.stop = stop
    client = TestClient(admin.app, headers={'X-Mudhut':'1'}); client.cookies.update(admin.c.cookies)
    thread = threading.Thread(target=lambda: client.post(f'/api/servers/{sid}/power/stop'))
    thread.start(); assert entered.wait(5)
    try:
        assert admin.c.post(f'/api/servers/{sid}/backups').status_code == 409
        settings = admin.c.get(f'/api/servers/{sid}').json()['settings']
        assert admin.c.put(f'/api/servers/{sid}', json={**settings, 'memory_gb':4}).status_code == 409
        assert admin.c.post(f'/api/play/{sid}/wake').status_code == 409
    finally:
        release.set(); thread.join(5)


def test_applied_world_path_cannot_change(admin):
    sid = applied(admin)
    settings = admin.c.get(f'/api/servers/{sid}').json()['settings']
    assert admin.c.put(f'/api/servers/{sid}', json={**settings, 'data_path':str(admin.root/'other')}).status_code == 400


def test_backup_rejects_external_power_changes(admin, monkeypatch):
    sid = applied(admin)
    original = backups.create
    def change(*args, **kwargs):
        result = original(*args, **kwargs); admin.dk.state[sid] = 'exited'; return result
    monkeypatch.setattr(backups, 'create', change)
    assert wait_job(admin.c, admin.c.post(f'/api/servers/{sid}/backups').json()['id'])['state'] == 'failed'


def test_invite_is_consumed_once_under_concurrency(admin, monkeypatch):
    info = admin.c.post('/api/players', json={'name':'Review'}).json()
    token = info['link_path'].rsplit('/',1)[-1]
    gate = threading.Barrier(2); original = auth.hash_password
    def paused(pw):
        gate.wait(5); return original(pw)
    monkeypatch.setattr(auth, 'hash_password', paused)
    statuses = []
    def use(pw):
        client = TestClient(admin.app, headers={'X-Mudhut':'1'})
        statuses.append(client.post('/api/play/setup', json={'token':token,'username':'review','password':pw}).status_code)
    threads = [threading.Thread(target=use,args=(pw,)) for pw in ['firstpass123','secondpass123']]
    for thread in threads: thread.start()
    for thread in threads: thread.join(8)
    assert sorted(statuses) == [200,409]


def test_throttle_expires_and_has_a_global_budget(monkeypatch):
    t = auth.Throttle(window=1, max_keys=100)
    for i in range(1000): t.fail('unknown-'+str(i))
    assert len(t._fails) <= 100 and len(t._global) <= 256
    assert t.blocked('another')
    monkeypatch.setattr(auth.time, 'time', lambda: 10**12)
    assert not t.blocked('another') and not t._fails


def test_long_unicode_password_and_legacy_hash_both_work():
    password = '🌲' * 100
    value = auth.hash_password(password)
    assert auth.check_password(password, value) and not auth.check_password(password+'x', value)
    legacy = bcrypt.hashpw(b'old password', bcrypt.gensalt()).decode()
    assert auth.check_password('old password', legacy)


def test_login_length_is_bounded(admin):
    assert admin.c.post('/api/play/login', json={'username':'x'*1000,'password':'password'}).status_code == 422


@pytest.mark.parametrize('chunked', [False, True])
def test_public_body_size_is_bounded(admin, chunked):
    payload = b'{"username":"' + b'x' * 70000 + b'","password":"password"}'
    content = iter([payload[:35000], payload[35000:]]) if chunked else payload
    assert admin.c.post('/api/play/login', content=content, headers={'Content-Type':'application/json'}).status_code == 413


def test_public_throttle_cannot_lock_out_admin(admin, monkeypatch):
    monkeypatch.setattr(auth, 'check_password', lambda pw, hashed: False)
    for i in range(256):
        admin.c.post('/api/play/login', json={'username':'unknown'+str(i),'password':'password'})
    assert admin.c.post('/api/play/login', json={'username':'another','password':'password'}).status_code == 429
    monkeypatch.setattr(auth, 'check_password', lambda pw, hashed: True)
    assert admin.c.post('/api/login', json={'username':'admin','password':'correct horse 1'}).status_code == 200


def test_restore_ownership_failure_keeps_live_world_and_cleans_stage(tmp_path, monkeypatch):
    live = tmp_path / 'world'
    live.mkdir()
    (live / 'level.dat').write_bytes(b'original')
    archive, _ = backups.create(str(live), tmp_path/'archives', 'world', 'manual', lambda _: None)
    def refused(*args):
        raise PermissionError('root-squashed filesystem')
    monkeypatch.setattr(backups, 'chown_tree', refused)
    with pytest.raises(PermissionError):
        backups.restore(archive, str(live), lambda _: None)
    assert (live/'level.dat').read_bytes() == b'original'
    assert not list(tmp_path.glob('.mudhut-restore-*'))
    assert not list(tmp_path.glob('world.before-restore-*'))


def test_bind_path_uses_long_syntax_and_preserves_dollars():
    s = ServerSettings(name='World', subdomain='world', data_path='/servers/cash$NAME:world')
    doc = render('world',s,rcon_password='secret',network='mudhut',domain='example.com',eula=True)
    mount = doc['services']['server']['volumes'][0]
    assert mount['source'] == '/servers/cash$$NAME:world' and mount['target'] == '/data'
    assert mount['bind']['create_host_path'] is False


def pack_files(content=b'first'):
    mod = content
    index = ('hash-format = "sha256"\n[[files]]\nfile="mods/test.pw.toml"\nhash="'+hashlib.sha256(mod).hexdigest()+'"\nmetafile=true\n').encode()
    manifest = ('name="Test"\npack-format="packwiz:1.1.0"\n[index]\nfile="index.toml"\nhash-format="sha256"\nhash="'+hashlib.sha256(index).hexdigest()+'"\n').encode()
    return {'pack.toml':manifest,'index.toml':index,'mods/test.pw.toml':mod}


def test_pack_snapshot_is_immutable_and_hash_checked(tmp_path, monkeypatch):
    files = pack_files()
    monkeypatch.setattr(pack_snapshots, '_fetch', lambda url: files[url.removeprefix('https://example.com/')])
    root = tmp_path / 'snapshots'
    first = pack_snapshots.freeze('https://example.com/pack.toml', root)
    files = pack_files(b'second')
    second = pack_snapshots.freeze('https://example.com/pack.toml', root)
    assert first != second and (root/first/'mods/test.pw.toml').read_bytes() == b'first'
    files['mods/test.pw.toml'] = b'tampered'
    with pytest.raises(ValueError, match='hash'):
        pack_snapshots.freeze('https://example.com/pack.toml', root)


def test_packwiz_apply_and_restore_keep_pinned_metadata(admin, monkeypatch):
    files = pack_files()
    monkeypatch.setattr(pack_snapshots, '_fetch', lambda url: files[url.removeprefix('https://example.com/')])
    sid = create(admin, pack_source='packwiz', pack_url='https://example.com/pack.toml')
    assert wait_job(admin.c,admin.c.post(f'/api/servers/{sid}/apply').json()['id'])['state'] == 'ok'
    first = admin.c.get(f'/api/servers/{sid}').json()['settings']['pack_snapshot']
    wait_job(admin.c,admin.c.post(f'/api/servers/{sid}/backups').json()['id'])
    bid = admin.c.get(f'/api/servers/{sid}/backups').json()['backups'][0]['id']
    files = pack_files(b'updated')
    wait_job(admin.c,admin.c.post(f'/api/servers/{sid}/apply').json()['id'])
    assert admin.c.get(f'/api/servers/{sid}').json()['settings']['pack_snapshot'] != first
    assert wait_job(admin.c,admin.c.post(f'/api/backups/{bid}/restore').json()['id'])['state'] == 'ok'
    assert admin.c.get(f'/api/servers/{sid}').json()['settings']['pack_snapshot'] == first
    public = TestClient(__import__('mudhut.main',fromlist=['player_only']).player_only(admin.app))
    assert public.get(f'/api/play/packs/{first}/mods/test.pw.toml').content == b'first'
    assert public.get('/api/play/packs/'+first+'/../../session.key').status_code == 404


@pytest.mark.parametrize('name',['../private','/private','%2e%2e/private','a\\private','https://other/file'])
def test_pack_metadata_cannot_escape_snapshot(name):
    with pytest.raises(ValueError): pack_snapshots.relative(name)


def test_import_backup_restores_world_only_and_leaves_server_stopped(admin):
    # The backup taken before an import's first Apply has no runtime, so it's the one
    # you most need if that Apply goes wrong - it must be restorable from the page.
    sid = create(admin)
    level = admin.root / 'survival' / 'world' / 'level.dat'
    assert wait_job(admin.c, admin.c.post(f'/api/servers/{sid}/apply').json()['id'])['state'] == 'ok'
    first = admin.c.get(f'/api/servers/{sid}/backups').json()['backups'][0]
    assert first['kind'] == 'pre-apply' and not first['restorable']
    level.write_bytes(b'converted by the wrong version')
    r = admin.c.post(f"/api/backups/{first['id']}/restore")
    assert r.status_code == 409 and 'world only' in r.json()['detail']
    j = wait_job(admin.c, admin.c.post(f"/api/backups/{first['id']}/restore?world_only=true").json()['id'])
    assert j['state'] == 'ok', j
    assert level.read_bytes() == b'level'
    assert admin.dk.calls[-1] == ('remove', sid)      # left stopped: nothing starts it on unchecked settings
    assert admin.c.get(f'/api/servers/{sid}').json()['pending'] == ['(never applied)']
    assert list(admin.root.glob('survival.before-restore-*'))


def test_crash_looping_server_says_press_stop(admin):
    sid = applied(admin)
    admin.dk.state[sid] = 'restarting'
    j = wait_job(admin.c, admin.c.post(f'/api/servers/{sid}/apply').json()['id'])
    assert j['state'] == 'failed' and 'Press Stop' in j['message']
    r = admin.c.post(f"/api/backups/{admin.c.get(f'/api/servers/{sid}/backups').json()['backups'][0]['id']}/restore")
    assert r.status_code == 409 and 'Press Stop' in r.json()['detail']


def test_shutdown_during_restore_still_brings_the_server_back(admin, monkeypatch):
    sid = applied(admin)
    assert wait_job(admin.c, admin.c.post(f'/api/servers/{sid}/backups').json()['id'])['state'] == 'ok'
    bid = next(b['id'] for b in admin.c.get(f'/api/servers/{sid}/backups').json()['backups'] if b['restorable'])

    def shutting_down(*a, **k):
        admin.app.state.jobs._closing = True       # Mudhut stopping mid-restore
        raise RuntimeError('Job interrupted by Mudhut shutdown')
    monkeypatch.setattr(backups, 'restore', shutting_down)
    job = admin.c.post(f'/api/backups/{bid}/restore').json()
    end = __import__('time').time() + 10
    while admin.app.state.jobs.get(job['id'])['state'] == 'running' and __import__('time').time() < end:
        __import__('time').sleep(0.05)
    assert admin.dk.calls[-1][0] == 'apply' and admin.dk.state[sid] == 'running'


def test_image_reference_survives_a_pruned_image():
    """The container's image is gone from Docker: backups/Apply fall back to its tag instead of failing."""
    from types import SimpleNamespace
    from mudhut.docker_ctl import DockerCtl

    class Gone:
        attrs = {"Config": {"Image": "itzg/minecraft-server:latest"}}

        @property
        def image(self):
            raise RuntimeError('404 Client Error: No such image: sha256:e94a')

    d = DockerCtl.__new__(DockerCtl)
    d._container = lambda sid: Gone()
    assert d.image_reference("s") == "itzg/minecraft-server:latest"
    Gone.attrs = {"Config": {"Image": "sha256:abc"}}
    assert d.image_reference("s") is None
