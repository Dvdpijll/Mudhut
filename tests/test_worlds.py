import json
import threading
from pathlib import Path

import pytest
import yaml

from mudhut import compose, worlds
from mudhut.db import DB
from mudhut.models import ServerSettings
from test_api import create


@pytest.mark.parametrize('text,expected', [('Steve has the following entity data: [1.25d, 64.0d, -9.5d]', (1.25,64,-9.5)), ('§aSteve: [ -1e3d, 6.4E1d, +2.0d ]',(-1000,64,2)), ('[NaN, 4d, 5d]',None), ('unknown entity',None)])
def test_positions(text, expected):
    assert worlds.parse_pos(text) == expected


def test_dimension_distance():
    assert worlds.parse_dimension('Steve: "example:moon/caves"') == 'example:moon/caves'
    assert worlds.parse_dimension('Steve: 0') is None
    assert worlds.distance(-20, 18, 10, 10) == 30
    for bad in ('../foo', 'a:../b', 'a:b;stop', 'a:/b'):
        with pytest.raises(ValueError): worlds.dimension(bad)
    assert not worlds.tracking_supported('1.12.2')
    assert worlds.tracking_supported('1.13')


def test_filenames_only(tmp_path):
    for f in ('region/r.-1.0.mca','region/r.1.2.mca','DIM-1/region/r.0.0.mca','DIM1/region/r.2.2.mca','dimensions/a/moon/deep/region/r.-2.-3.mca'):
        p=tmp_path/f; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(b'not a region file')
    result = {a['dimension']:a for a in worlds.detect(tmp_path)}
    assert result['minecraft:overworld']['bounds'] == [-512,0,1024,1536]
    assert result['a:moon/deep']['radius'] == 256
    assert len(result) == 4


def test_maximum_and_centers(admin):
    sid=create(admin); db=admin.app.state.db
    worlds.set_area(db,sid,'minecraft:overworld',-56,-88,200)
    worlds.record(db,sid,'minecraft:overworld','Steve',144,-88,100)
    worlds.record(db,sid,'minecraft:overworld','Steve',-56,-88,200)
    a=worlds.rows(db,sid)[0]
    assert a['furthest']['distance']==200 and a['furthest']['at']==100 and a['percentage']==100
    worlds.set_area(db,sid,'minecraft:overworld',-56,-88,1200)
    assert worlds.rows(db,sid)[0]['percentage']==16.7
    worlds.set_area(db,sid,'minecraft:overworld',0,0,1200)
    assert 'furthest' not in worlds.rows(db,sid)[0]


@pytest.mark.parametrize('outcome', ['ok','failure','cancel','flush-failure','apply-failure'])
def test_restore_all_paths(admin, outcome):
    sid=create(admin); db=admin.app.state.db; dk=admin.dk
    s=ServerSettings(name='Test',subdomain='test',data_path=str(admin.root/'survival'),version='1.21.1')
    normal=compose.render(sid,s,rcon_password='test',network='test',domain='',eula=True)
    flag=threading.Event(); commands=[]
    original=dk.apply
    def apply(path):
        if outcome=='apply-failure' and '8192m' in path.read_text():
            raise RuntimeError('cannot create build')
        return original(path)
    dk.apply=apply
    def command(cmd):
        commands.append(cmd)
        if cmd=='chunky help': return 'Chunky commands'
        if cmd=='chunky start':
            if outcome=='cancel': flag.set()
            return 'Task started'
        if cmd=='chunky progress':
            if outcome=='failure': raise RuntimeError('crash')
            return 'Task finished: 100.00%'
        if cmd=='save-all flush': return 'error' if outcome=='flush-failure' else 'Saved the game'
        return 'ok'
    fn=lambda: worlds.run_build(db=db,sid=sid,area=dict(dimension='minecraft:overworld',x=0,z=0,radius=200),normal=normal,
        write=lambda doc:compose.write(admin.cfg.stacks_dir,sid,doc),docker=dk,command=command,backup=lambda p:None,
        cancelled=flag,progress=lambda msg:None,sleep=lambda t:None)
    if outcome in ('failure','flush-failure','apply-failure'):
        with pytest.raises(RuntimeError): fn()
    else: fn()
    restored=yaml.safe_load((admin.cfg.stacks_dir/f'{sid}.yml').read_text())
    assert restored==normal
    assert not db.get_meta('world_build:'+sid)
    assert bool(worlds.rows(db,sid)) == (outcome=='ok')
    if outcome in ('cancel','failure','flush-failure','apply-failure'): assert 'chunky cancel' in commands


def test_profile_and_memory(tmp_path):
    s=ServerSettings(name='Test',subdomain='test',data_path='/servers/test',memory_gb=4)
    normal=compose.render('test',s,rcon_password='x',network='test',domain='',eula=True)
    built=worlds.build_profile(normal)['services']['server']
    assert built['mem_limit']=='8192m'
    assert built['environment']['MAX_MEMORY']=='4G'
    assert built['environment']['MALLOC_ARENA_MAX']=='2'
    assert built['labels']['mc-router.auto-scale-down']=='false'
    assert 'MaxDirectMemorySize=512m' in built['environment']['JVM_OPTS']
    assert 'MALLOC_ARENA_MAX' not in normal['services']['server']['environment']
    assert worlds.memory_required(5120)==7*1024**3
    p=tmp_path/'meminfo'; p.write_text('MemAvailable:       8388608 kB\n')
    assert worlds.available_memory(p)==8*1024**3


def test_world_api_and_busy(admin):
    sid=create(admin)
    assert admin.c.get(f'/api/servers/{sid}/world').json()['supported'] is False
    assert admin.c.post(f'/api/servers/{sid}/world/area',json={'radius':200}).status_code==200
    with admin.app.state.jobs.guard(sid,'other'):
        assert admin.c.post(f'/api/servers/{sid}/world/detect').status_code==409
    assert admin.c.post(f'/api/servers/{sid}/world/area',json={'dimension':'a:../bad'}).status_code==400


def test_tracking_empty_and_old(admin):
    sid=create(admin,version='1.21.1'); db=admin.app.state.db; mon=admin.app.state.monitor
    row=dict(db.one('SELECT * FROM servers WHERE id=?',(sid,)))
    s=ServerSettings.model_validate_json(row['settings']); admin.dk.state[sid]='running'
    calls=[]
    mon.players_online=lambda *a:{'online':0,'players':[]}
    mon.world_command=lambda *a: calls.append(a) or ''
    mon.sample(sid,row,s,100)
    assert not calls
    mon.players_online=lambda *a:{'online':1,'players':['Steve']}
    old_row={**row,'applied':s.model_copy(update={'version':'1.12.2'}).model_dump_json()}
    mon.sample(sid,old_row,s,160)
    assert not calls
    def cmd(sid,row,cmd):
        calls.append(cmd)
        return 'Steve: "minecraft:overworld"' if cmd.endswith('Dimension') else 'Steve: [150d,64d,0d]'
    mon.world_command=cmd
    worlds.set_area(db,sid,'minecraft:overworld',0,0,200)
    mon.sample(sid,row,s,220)
    assert len(calls)==2 and worlds.rows(db,sid)[0]['percentage']==75
    assert mon.server_health(sid,s,220)['recommendations'][-1]['build_more']['radius']==1200


def test_crossing_mail_once(admin):
    sid=create(admin); db=admin.app.state.db; mon=admin.app.state.monitor
    s=ServerSettings.model_validate_json(db.one('SELECT settings FROM servers WHERE id=?',(sid,))['settings'])
    db.set_meta('alerts','1'); db.set_meta('email_to','owner@example.com')
    worlds.set_area(db,sid,'minecraft:overworld',0,0,200)
    worlds.record(db,sid,'minecraft:overworld','Steve',150,0,100)
    mon.world_alerts(sid,s,100000); mon.world_alerts(sid,s,200000)
    assert len(admin.mail.sent)==1
    worlds.set_area(db,sid,'minecraft:overworld',0,0,1200)
    mon.world_alerts(sid,s,300000)
    worlds.record(db,sid,'minecraft:overworld','Steve',1000,0,300000)
    mon.world_alerts(sid,s,300001)
    assert len(admin.mail.sent)==2

def test_interrupted_build_restores_normal(admin):
    from test_job_history_and_checks import restarted
    import time
    sid=create(admin); db=admin.app.state.db
    s=ServerSettings.model_validate_json(db.one('SELECT settings FROM servers WHERE id=?',(sid,))['settings'])
    normal=compose.render(sid,s,rcon_password='test',network='test',domain='',eula=True)
    compose.write(admin.cfg.stacks_dir,sid,worlds.build_profile(normal))
    db.set_meta('world_build:'+sid,json.dumps(normal))
    jid=db.insert('INSERT INTO jobs(server_id,kind,actor,state,message,started) VALUES(?,?,?,?,?,?)',
                  (sid,'world build','admin','running','Building chunks',time.time()))
    app,c=restarted(admin)
    job=c.get(f'/api/jobs/{jid}').json()
    assert job['state']=='interrupted' and 'normal profile' in job['recovery']
    assert yaml.safe_load((admin.cfg.stacks_dir/f'{sid}.yml').read_text())==normal
    assert not app.state.db.get_meta('world_build:'+sid)


def test_restore_failure_retains_marker_and_normal_compose(admin):
    sid=create(admin); db=admin.app.state.db
    s=ServerSettings.model_validate_json(db.one('SELECT settings FROM servers WHERE id=?',(sid,))['settings'])
    normal=compose.render(sid,s,rcon_password='test',network='test',domain='',eula=True)
    calls=[]
    def fail(path):
        calls.append(path.read_text())
        raise RuntimeError('Docker unavailable')
    admin.dk.apply=fail
    with pytest.raises(RuntimeError):
        worlds.run_build(db=db,sid=sid,area={},normal=normal,write=lambda d:compose.write(admin.cfg.stacks_dir,sid,d),
            docker=admin.dk,command=lambda cmd:None,backup=lambda p:None,cancelled=threading.Event(),progress=lambda m:None)
    assert db.get_meta('world_build:'+sid)
    assert yaml.safe_load((admin.cfg.stacks_dir/f'{sid}.yml').read_text())==normal

def test_build_api_preflight_players_and_memory(admin, monkeypatch):
    from conftest import wait_job
    from mudhut import main
    sid=create(admin,type='PAPER')
    job=admin.c.post(f'/api/servers/{sid}/apply').json()
    assert wait_job(admin.c,job['id'])['state']=='ok'
    plugins=admin.root/'survival'/'plugins'; plugins.mkdir(); (plugins/'Chunky.jar').write_bytes(b'fake')
    body={'radius':200}
    # Default fake has Steve online.
    assert admin.c.post(f'/api/servers/{sid}/world/build',json=body).status_code==409
    old=admin.app.state.monitor.world_command
    # App captures the same callable object, so replace its class method for this test.
    original=type(admin.rcon).__call__
    def empty(self,host,port,password,cmd,timeout=5):
        if cmd=='list': return 'There are 0 of a max of 10 players online:'
        return original(self,host,port,password,cmd,timeout)
    monkeypatch.setattr(type(admin.rcon),'__call__',empty)
    monkeypatch.setattr(worlds,'available_memory',lambda:0)
    r=admin.c.post(f'/api/servers/{sid}/world/build',json=body)
    assert r.status_code==409 and 'memory' in r.json()['detail']
    monkeypatch.setattr(worlds,'available_memory',lambda:100*1024**3)
    def build(**kw):
        assert kw['area']['radius']==200
        assert kw['normal']['services']['server']['mem_limit']=='3072m'
        return 'built'
    monkeypatch.setattr(worlds,'run_build',build)
    r=admin.c.post(f'/api/servers/{sid}/world/build',json=body)
    assert r.status_code==200, r.text
    assert wait_job(admin.c,r.json()['id'])['state']=='ok'


def test_warning_setting_is_immediate(admin):
    from conftest import wait_job
    sid=create(admin)
    assert wait_job(admin.c,admin.c.post(f'/api/servers/{sid}/apply').json()['id'])['state']=='ok'
    settings=admin.c.get(f'/api/servers/{sid}').json()['settings']
    settings['world_warning_pct']=90
    assert admin.c.put(f'/api/servers/{sid}',json=settings).status_code==200
    assert 'world_warning_pct' not in admin.c.get(f'/api/servers/{sid}').json()['pending']


def test_add_chunky_keeps_plain_server_pack_source(admin,monkeypatch):
    from mudhut import mods
    from mudhut.models import CustomMod
    sid=create(admin,type='FORGE',loader_version='52.0.1')
    m=CustomMod(project_id='chunky00',version_id='chunky01',slug='chunky',title='Chunky',filename='chunky.jar',
                url='https://cdn.modrinth.com/data/chunky/chunky.jar',sha1='a'*40,sha512='b'*128,
                game_versions=['1.21.1'],loaders=['forge'])
    monkeypatch.setattr(mods,'add',lambda *args:([m],['Chunky']))
    assert admin.c.post(f'/api/servers/{sid}/world/chunky').status_code==200
    s=admin.c.get(f'/api/servers/{sid}').json()['settings']
    assert s['pack_source']=='none'
    assert s['extra_env']['MODRINTH_PROJECTS']=='chunky00:chunky01'


def test_unrelated_100_percent_log_does_not_finish_build(admin):
    sid=create(admin); db=admin.app.state.db; dk=admin.dk
    s=ServerSettings(name='Test',subdomain='test',data_path=str(admin.root/'survival'),version='1.21.1')
    normal=compose.render(sid,s,rcon_password='test',network='test',domain='',eula=True)
    polls=[]; commands=[]
    dk.logs_since=lambda *a,**k:('[10:00:00] [Server thread/INFO]: [SomeMod] Downloading assets 100%\n'
        '[10:00:01] [Server thread/INFO]: [Chunky] Task running for minecraft:overworld. Processed: 10 chunks (1.20%)')
    def command(cmd):
        commands.append(cmd)
        if cmd=='chunky help': return 'Chunky commands'
        if cmd=='chunky start': return 'Task started'
        if cmd=='chunky progress':
            polls.append(1)
            return 'Task finished: 100.00%' if len(polls)>=3 else 'Task running: 1.20%'
        if cmd=='save-all flush': return 'Saved the game'
        return 'ok'
    worlds.run_build(db=db,sid=sid,area=dict(dimension='minecraft:overworld',x=0,z=0,radius=200),normal=normal,
        write=lambda doc:compose.write(admin.cfg.stacks_dir,sid,doc),docker=dk,command=command,backup=lambda p:None,
        cancelled=threading.Event(),progress=lambda msg:None,sleep=lambda t:None)
    assert len(polls)>=3
    assert commands.index('save-all flush')>commands.index('chunky start')


def test_install_chunky_then_apply_leaves_the_server_ready_to_build(admin,monkeypatch):
    """What the World tab's 'Install Chunky and apply' button does: pin Chunky, then Apply."""
    from conftest import wait_job
    from mudhut import mods
    from mudhut.models import CustomMod
    sid=create(admin,type='FORGE',loader_version='52.0.1')
    wait_job(admin.c,admin.c.post(f'/api/servers/{sid}/apply').json()['id'])
    assert admin.c.get(f'/api/servers/{sid}/world').json()['chunky'] is False
    r=admin.c.post(f'/api/servers/{sid}/world/build',json={'dimension':'minecraft:overworld','x':0,'z':0,'radius':500,'shape':'square'})
    assert r.status_code==409 and 'Install Chunky and apply' in r.json()['detail']
    m=CustomMod(project_id='chunky00',version_id='chunky01',slug='chunky',title='Chunky',filename='chunky.jar',
                url='https://cdn.modrinth.com/data/chunky/chunky.jar',sha1='a'*40,sha512='b'*128,
                game_versions=['1.21.1'],loaders=['forge'])
    monkeypatch.setattr(mods,'add',lambda *args:([m],['Chunky']))
    assert admin.c.post(f'/api/servers/{sid}/world/chunky').status_code==200
    assert 'extra_env' in ' '.join(admin.c.get(f'/api/servers/{sid}').json()['pending'])
    j=wait_job(admin.c,admin.c.post(f'/api/servers/{sid}/apply').json()['id'])
    assert j['state']=='ok',j
    assert admin.c.get(f'/api/servers/{sid}').json()['pending']==[]
