"""The operator cutover pack fails closed before any app/game mutation."""
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


def module():
    spec = importlib.util.spec_from_file_location('live_cutover', ROOT/'scripts/live_cutover.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_allowlist_is_explicit_origins_only_and_refuses_metadata():
    m = module()
    assert m.allow_origins(['http://ollama:11434', 'https://ntfy.lan:8443','http://127.0.0.1']) == ['http://ollama:11434','https://ntfy.lan:8443','http://127.0.0.1']
    for value in ['http://169.254.169.254','http://[fd00:ec2::254]','http://localhost/path',
                  'http://u:p@ollama:11434','http://ollama:11434/?secret=token']:
        with pytest.raises(ValueError): m.allow_origins([value])


def test_snapshot_uses_sqlite_backup_and_preserves_matching_key_and_stacks(tmp_path):
    m = module()
    live = tmp_path/'live'; (live/'data').mkdir(parents=True); (live/'stacks').mkdir()
    with sqlite3.connect(live/'data/mudhut.db') as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('CREATE TABLE marker(value TEXT)');db.execute("INSERT INTO marker VALUES('before')")
        db.commit()
        (live/'data/session.key').write_text('original-key')
        (live/'data/settings.json').write_text('{"keep":true}')
        (live/'stacks/one.yml').write_text('original stack')
        for f in ['docker-compose.yml','.env']:(live/f).write_text('operator-owned '+f)
        m.copy_state(live, tmp_path/'snapshot')
    assert (tmp_path/'snapshot/data/session.key').read_text() == 'original-key'
    assert (tmp_path/'snapshot/stacks/one.yml').read_text() == 'original stack'
    with sqlite3.connect(tmp_path/'snapshot/data/mudhut.db') as db:
        assert db.execute('SELECT value FROM marker').fetchone()[0]=='before'
    assert not list((tmp_path/'snapshot/data').glob('*-wal'))


def test_tampered_recovery_is_rejected_before_app_stop(tmp_path):
    m = module(); root=tmp_path/'snapshot';root.mkdir()
    (root/'state.txt').write_text('before');m.seal(root)
    (root/'state.txt').write_text('tampered')
    with pytest.raises(ValueError, match='checksum'):m.verify_state(root)


def test_shadow_and_cutover_overrides_do_not_rewrite_original_compose():
    m = module()
    doc=m.cutover_override('sha256:'+'a'*64,['http://ollama:11434'])
    service=doc['services']['mudhut']
    assert 'ports' not in service and 'volumes' not in service
    assert service['environment']=={'MUDHUT_OUTBOUND_ALLOWLIST':'http://ollama:11434',
                                   'MUDHUT_DOCKER':'false','MUDHUT_SCHEDULER':'false'}


def test_scripts_never_exec_or_copy_into_live_container_or_target_router():
    text=(ROOT/'scripts/live_cutover.py').read_text()
    assert 'sqlite3' in text and '.backup(' in text
    assert 'down -v' not in text and "'down'" not in text
    assert "'stop', 'router'" not in text
    shadow=(ROOT/'scripts/shadow_mudhut_rc.ps1').read_text()
    assert 'live_cutover.py' in shadow
    assert 'docker exec mudhut' not in shadow and 'docker cp mudhut:' not in shadow


def test_shadow_relay_forwards_binary_bytes_without_giving_the_shadow_a_network():
    import socket,sys,threading
    m=module();client,server=socket.socketpair();client.settimeout(5)
    worker=threading.Thread(target=m.bridge,args=(server,[sys.executable,'-u','-c',
        'import os\nwhile data := os.read(0,8192): os.write(1,data)']),daemon=True)
    worker.start()
    payload=bytes(range(256))*31
    client.sendall(payload)
    received=b''
    while len(received)<len(payload):received+=client.recv(8192)
    assert received==payload
    client.close();worker.join(5)
    assert not worker.is_alive()


def test_pending_or_changed_game_inventory_requires_new_shadow():
    m=module()
    old={'one':{'Id':'id1','StartedAt':'old'}}
    assert m.same_games(old, old)
    assert not m.same_games(old, {'one':{'Id':'id2','StartedAt':'new'}})


def test_resolved_compose_port_change_is_refused_before_service_changes(tmp_path):
    from types import SimpleNamespace
    m=module();s=m.Session(SimpleNamespace(directory=tmp_path/'live',state=tmp_path/'work'))
    s.info={'app':{'HostConfig':{'PortBindings':{'8080/tcp':[{'HostIp':'127.0.0.1','HostPort':'8098'}]}}}}
    calls=[]
    def compose(*args):
        calls.append(args)
        return json.dumps({'services':{'mudhut':{'ports':[{'target':8080,'published':'9999','host_ip':'127.0.0.1'}]}}})
    s.compose=compose
    with pytest.raises(ValueError,match='ports'):s.verify_ports(tmp_path/'override.json')
    assert len(calls)==1 and calls[0][1:] == ('config','--format','json')


def test_comparison_uses_canonical_generation_and_does_not_report_secrets(tmp_path):
    from mudhut import compose, cutover_compare
    from mudhut.models import ServerSettings
    settings=ServerSettings(name='One',subdomain='one',data_path=tmp_path.as_posix(),version='1.20.1',memory_gb=4,
                            view_distance=10,simulation_distance=8)
    (tmp_path/'server.properties').write_text('view-distance=10\nsimulation-distance=8\n')
    secret='secret$rcon'
    service=compose.plan('one',settings,data_dir=tmp_path,internal_url='http://mudhut:8080',rcon_password=secret,
        network='test-network',domain='mc.test',eula=True,owner=(1000,1000))['services']['server']
    image='sha256:'+'a'*64
    runtime={'Image':image,'Config':{'Env':[k+'='+v.replace('$$','$') for k,v in service['environment'].items()],
        'Labels':service['labels'],'StopTimeout':90,'Tty':True,'OpenStdin':True},
        'HostConfig':{'Memory':int(service['mem_limit'][:-1])*1024**2,'RestartPolicy':{'Name':'unless-stopped'},'PortBindings':{}},
        'Mounts':[{'Source':tmp_path.as_posix(),'Destination':'/data','RW':True}],
        'NetworkSettings':{'Networks':{'test-network':{}}}}
    desired=settings.model_copy(update={'memory_gb':8})
    [result]=cutover_compare.review({'servers':[{'id':'one','settings':desired.model_dump_json(),'applied':settings.model_dump_json(),
        'rcon_password':secret}], 'meta':{'domain':'mc.test','eula_accepted_at':'yes'},
        'config':{'network':'test-network','internal_url':'http://mudhut:8080'},'owners':{'one':[1000,1000]},
        'containers':{'one':runtime},'image_ids':{service['image']:image}})
    assert result['pending_settings']==['memory_gb']
    assert result['applied_vs_running']==[]
    assert 'memory limit' in result['desired_vs_running']
    assert secret not in json.dumps(result)


def test_packaging_includes_cutover_scripts_and_checklist(tmp_path):
    source=(ROOT/'scripts/make_release.py').read_text()
    for f in ['scripts/live_cutover.py','scripts/shadow_mudhut_rc.ps1','docs/live-cutover.md']:
        assert f in source and (ROOT/f).is_file()


@pytest.mark.parametrize('store', ['classic', 'containerd'])
def test_loaded_candidate_resolves_verified_config_or_manifest_digest(tmp_path, store):
    import hashlib, io, tarfile
    from types import SimpleNamespace
    m=module()
    config=json.dumps({'os':'linux','architecture':'amd64'}).encode()
    expected='sha256:'+hashlib.sha256(config).hexdigest()
    manifest=json.dumps({'schemaVersion':2,'config':{'digest':expected},'layers':[]}).encode()
    manifest_id='sha256:'+hashlib.sha256(manifest).hexdigest()
    index=json.dumps({'manifests':[{'digest':manifest_id}]}).encode()
    with tarfile.open(tmp_path/'mudhut-image.tar','w') as archive:
        for name,data in [('index.json',index),('blobs/sha256/'+manifest_id[7:],manifest),
                          ('blobs/sha256/'+expected[7:],config)]:
            entry=tarfile.TarInfo(name);entry.size=len(data);archive.addfile(entry,io.BytesIO(data))
    s=m.Session(SimpleNamespace(directory=tmp_path/'live',state=tmp_path/'state'))
    calls=[]
    resolved=expected if store=='classic' else manifest_id
    def docker(*args, **kwargs):
        calls.append(args)
        assert args[:2]==('image','inspect')
        if args[2]!=resolved:
            return SimpleNamespace(returncode=1,stdout='',stderr='not found')
        return SimpleNamespace(returncode=0,stdout=json.dumps([{'Id':resolved,'Os':'linux','Architecture':'amd64'}]),stderr='')
    s.docker=docker
    assert s.loaded_image(tmp_path,expected)==resolved
    assert calls[0]==('image','inspect',expected)


@pytest.mark.parametrize('failure', ['unrelated', 'tampered', 'missing'])
def test_loaded_candidate_rejects_unrelated_or_tampered_oci_manifest(tmp_path, failure):
    import hashlib, io, tarfile
    from types import SimpleNamespace
    m=module();expected='sha256:'+'a'*64
    config=b'{}'
    if failure!='unrelated':expected='sha256:'+hashlib.sha256(config).hexdigest()
    unrelated=json.dumps({'config':{'digest':expected if failure!='unrelated' else 'sha256:'+'b'*64}}).encode()
    manifest_id='sha256:'+hashlib.sha256(unrelated).hexdigest()
    index=json.dumps({'manifests':[{'digest':manifest_id}]}).encode()
    with tarfile.open(tmp_path/'mudhut-image.tar','w') as archive:
        for name,data in [('index.json',index),('blobs/sha256/'+manifest_id[7:],unrelated+(b' ' if failure=='tampered' else b'')),
                          ('blobs/sha256/'+expected[7:],config)]:
            entry=tarfile.TarInfo(name);entry.size=len(data);archive.addfile(entry,io.BytesIO(data))
    s=m.Session(SimpleNamespace(directory=tmp_path/'live',state=tmp_path/'state'))
    calls=[]
    def docker(*args,**kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=1,stdout='',stderr='not found')
    s.docker=docker
    with pytest.raises(ValueError,match='verified candidate'):s.loaded_image(tmp_path,expected)
    assert calls==[('image','inspect',expected)]+([('image','inspect',manifest_id)] if failure=='missing' else [])


@pytest.mark.parametrize('recovery_marker', [False, True])
def test_docker_enabled_startup_only_applies_explicit_world_recovery(env, monkeypatch, recovery_marker):
    import threading, time
    from mudhut import compose
    from mudhut.main import create_app
    from mudhut.models import ServerSettings
    db=env.app.state.db
    before={}
    for n in range(21):
        sid='proof'+str(n)
        applied=ServerSettings(name='Proof '+str(n),subdomain=sid,
            data_path=(env.root/sid).as_posix(),version='1.20.1',memory_gb=5)
        desired=applied.model_copy(update={'memory_gb':6})
        before[sid]=(desired.model_dump_json(),applied.model_dump_json())
        db.x('INSERT INTO servers(id,settings,applied,rcon_password,created_at) VALUES(?,?,?,?,?)',
             (sid,*before[sid],'synthetic-only',time.time()))
        env.cfg.stacks_dir.mkdir(exist_ok=True)
        (env.cfg.stacks_dir/(sid+'.yml')).write_text('# existing stack without SKIP_CHOWN_DATA\n')
        env.dk.state[sid]='running'
    db.set_meta('apply_queue:proof0',json.dumps({'who':'synthetic','at':time.time(),
        'quiet_minutes':1,'override_dependencies':False,'set_aside_old':False}))
    if recovery_marker:
        db.set_meta('world_build:proof0',json.dumps(compose.render('proof0',applied,
            rcon_password='synthetic-only',network='test',domain='',eula=True)))
    files={p.name:p.read_text() for p in env.cfg.stacks_dir.glob('*.yml')}
    threads=[];start=threading.Thread.start
    def record(thread):
        threads.append(thread);return start(thread)
    monkeypatch.setattr(threading.Thread,'start',record)
    app=create_app(env.cfg,docker=env.dk)
    for thread in threads:
        thread.join(5)
        assert not thread.is_alive()
    assert [t.name for t in threads]==['testboot-sweep']
    assert {r['id']:(r['settings'],r['applied']) for r in db.q('SELECT * FROM servers')}==before
    if recovery_marker:
        # proof0 is running and nothing can say it is empty (no console answers): since 0.52.4 it is LEFT ALONE and the
        # reason is recorded, instead of being stopped and recreated under whoever is on it (Foundry, 2026-10-28).
        assert env.dk.calls==[]
        assert app.state.db.get_meta('world_build:proof0')
        assert 'console is not answering' in json.loads(app.state.db.get_meta('world_build_hold:proof0'))['why']
    else:
        assert env.dk.calls==[]
        assert {p.name:p.read_text() for p in env.cfg.stacks_dir.glob('*.yml')}==files
    app.state.db._conn.close()
