import datetime as dt
import gzip
import json
import struct
import threading
import time
import zipfile
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest
import yaml
from mudhut import dimensions,worldplans,worlds,compose
from mudhut.models import ServerSettings
from test_api import create


def test_discovery_sources_and_limits(tmp_path):
    root=tmp_path;w=root/'world';(w/'dimensions/demo/empty').mkdir(parents=True)
    p=w/'datapacks/demo/data/space/dimension/moon.json';p.parent.mkdir(parents=True);p.write_text('{}')
    mods=root/'mods';mods.mkdir()
    with zipfile.ZipFile(mods/'mod.jar','w') as z:
        z.writestr('data/aether/dimension/the_aether.json','{}')
        z.writestr('data/evil/dimension/../escape.json','{}')
        z.writestr('data/demo/dimension/bad.json','not JSON')
        z.writestr('data/demo/dimension/huge.json',' '* (dimensions.MAX_MEMBER+1))
    (mods/'corrupt.jar').write_bytes(b'broken')
    result,notes=dimensions.candidates(root)
    names={v['dimension'] for v in result}
    assert {'minecraft:overworld','minecraft:the_nether','minecraft:the_end','aether:the_aether','space:moon','demo:empty'}<=names
    assert 'evil:../escape' not in names and 'demo:huge' not in names
    assert not any(v['confirmed'] for v in result) and notes
    checked=dimensions.confirm(result,lambda c:'The time is 123' if 'space:moon ' in c else 'Unknown dimension')
    assert [v['dimension'] for v in checked if v['confirmed']]==['space:moon']


def test_bounded_nbt(tmp_path):
    def st(s):return struct.pack('>H',len(s))+s.encode()
    def compound(name,payload):return b'\x0a'+st(name)+payload+b'\x00'
    data=compound('',compound('Data',compound('WorldGenSettings',compound('dimensions',compound('ad_astra:moon',b'')))))
    assert dimensions.nbt_dimensions(data)==['ad_astra:moon']
    p=tmp_path/'world/level.dat';p.parent.mkdir();p.write_bytes(gzip.compress(data))
    assert 'ad_astra:moon' in {d['dimension'] for d in dimensions.candidates(tmp_path)[0]}
    for bad in [b'',b'\x0a\x00\x00\x09\x00\x00\x01\xff\xff\xff\xff']:
        with pytest.raises((ValueError,struct.error)):dimensions.nbt_dimensions(bad)
    p.write_bytes(gzip.compress(b'x'*(dimensions.MAX_NBT+1)))
    assert dimensions.candidates(tmp_path)[1]


def test_symlinks_refused(tmp_path):
    external=tmp_path/'outside';external.mkdir();target=tmp_path/'server';target.mkdir()
    try:(target/'world').symlink_to(external,target_is_directory=True)
    except OSError:pytest.skip('Windows symlink privilege unavailable')
    assert dimensions.candidates(target)[1]==['Unsafe world path; passive scan refused']


def test_schedule_dst():
    zone='Europe/London'
    day=dt.date(2026,3,29)
    stamp=worldplans.wall(day,'01:30',zone)
    assert dt.datetime.fromtimestamp(stamp,ZoneInfo(zone)).strftime('%H:%M')=='02:00'
    fall=worldplans.wall(dt.date(2026,10,25),'01:30',zone)
    assert dt.datetime.fromtimestamp(fall,ZoneInfo(zone)).fold==0
    spec={'mode':'daily','time':'02:00','end':'06:00'}
    start=worldplans.next_time(spec,zone,dt.datetime(2026,3,28,12,tzinfo=dt.timezone.utc).timestamp())
    assert worldplans.window_end(spec,zone,start)-start==4*3600
    overnight={**spec,'end':'01:00'}
    assert worldplans.window_end(overnight,zone,start)>start
    spec={'mode':'weekly','time':'02:00','weekday':0}
    t=worldplans.next_time(spec,zone,start)
    assert dt.datetime.fromtimestamp(t,ZoneInfo(zone)).weekday()==0
    assert worldplans.next_time({'mode':'once','at':'2026-10-20T02:00'},zone,0)>0
    with pytest.raises(ValueError):worldplans.next_time({'mode':'once','at':'2026-10-20T02:00Z'},zone,0)


def test_store_order_persistence(admin):
    sid=create(admin);store=worldplans.Store(admin.app.state.db)
    a={'dimension':'minecraft:overworld','radius':100};b={'dimension':'minecraft:the_nether','radius':200}
    store.save(sid,[a,b]);store.checkpoint(sid,a['dimension'],'done',100,'done')
    store.save(sid,[b,a]);assert store.get(sid)['targets'][0]['dimension']==b['dimension']
    assert store.get(sid)['progress'][a['dimension']]['state']=='done'
    store.save(sid,[{**a,'radius':201}]);assert not store.get(sid)['progress']
    with pytest.raises(ValueError):store.save(sid,[a,a])
    for v in [{'dimension':'a:../bad','radius':1},{'dimension':'a:x','radius':1,'x':float('nan')},{'dimension':'a:x','radius':1,'shape':'circle'}]:
        with pytest.raises(ValueError):worldplans.targets([v])


@pytest.mark.parametrize('outcome',['complete','failure','cancel','window','guard','flush','restore-failure'])
def test_multi_restore_paths(admin,outcome):
    sid=create(admin);db=admin.app.state.db;dk=admin.dk
    s=ServerSettings(name='Test',subdomain='test',data_path=(admin.root/'test').as_posix())
    normal=compose.render(sid,s,rcon_password='test',network='test',domain='',eula=True)
    values=[dict(dimension=d,x=0,z=0,radius=100,shape='square') for d in ['minecraft:overworld','minecraft:the_nether']]
    commands=[];backups=[];flags=threading.Event();checks=[];count=[0];now=[100];current=[''];original=dk.apply
    def apply(path):
        if outcome=='restore-failure' and yaml.safe_load(path.read_text())==normal:raise RuntimeError('Docker unavailable')
        return original(path)
    dk.apply=apply
    def command(cmd):
        commands.append(cmd)
        if cmd=='chunky help':return 'Chunky commands'
        if cmd.startswith('chunky world '):current[0]=cmd.split()[-1]
        if cmd=='chunky start' and current[0].endswith('the_nether'):
            if outcome=='cancel':flags.set()
            if outcome=='window':now[0]=200
        if cmd=='chunky progress':
            if outcome=='failure' and current[0].endswith('the_nether'):raise RuntimeError('Server crashed')
            return 'Task finished: 100.0%'
        if cmd=='save-all flush':return 'failed' if outcome=='flush' else 'Saved the game'
        return 'ok'
    def guard():
        count[0]+=1
        return 'pressure' if outcome=='guard' and count[0]<4 else None
    kw=dict(db=db,sid=sid,areas=values,normal=normal,write=lambda d:compose.write(admin.cfg.stacks_dir,sid,d),docker=dk,
            command=command,backup=lambda p:backups.append(1),cancelled=flags,progress=lambda m:None,
            checkpoint=lambda *a:checks.append(a),deadline=150 if outcome=='window' else None,now=lambda:now[0],guard=guard,sleep=lambda s:None)
    if outcome in ('failure','flush','restore-failure'):
        with pytest.raises(RuntimeError):worlds.run_plan(**kw)
    else:result=worlds.run_plan(**kw)
    assert len(backups)==1
    assert yaml.safe_load((admin.cfg.stacks_dir/f'{sid}.yml').read_text())==normal
    assert bool(db.get_meta('world_build:'+sid))==(outcome=='restore-failure')
    done=[a for a in worlds.rows(db,sid) if a.get('radius')]
    if outcome in ('window','cancel','failure'):assert len(done)==1 and any(c[1]=='partial' for c in checks)
    if outcome=='complete':assert len(done)==2 and result=='complete'
    if outcome=='guard':assert 'chunky pause' in commands and 'chunky continue' in commands
    assert not any('border' in c for c in commands)


def test_guard_fixture():
    assert worldplans.guard_state('MemAvailable: 99999999 kB\n','0.1 0 0') is None
    assert 'memory' in worldplans.guard_state('MemAvailable: 1 kB\n','0')
    assert 'load' in worldplans.guard_state('MemAvailable: 99999999 kB\n','99',max_load=10)
    assert 'cannot' in worldplans.guard_state('broken','broken')


def test_plan_api_validation(admin):
    sid=create(admin)
    assert admin.c.get(f'/api/servers/{sid}/world/plan').status_code==200
    assert admin.c.put(f'/api/servers/{sid}/world/plan',json={'targets':[{'radius':100}]}).status_code==409
    assert admin.c.post(f'/api/servers/{sid}/world/schedule',json={'time':'25:00'}).status_code==422
    assert admin.c.post(f'/api/servers/{sid}/world/schedule',json={'mode':'daily'}).status_code==409
    assert admin.c.put(f'/api/servers/{sid}/world/plan',json={'targets':[]}).status_code==200
    assert admin.c.get(f'/api/servers/{sid}/world/plan').json()['plan']['targets']==[]
    admin.c.post('/api/logout')
    assert admin.c.get(f'/api/servers/{sid}/world/plan').status_code==401
    assert admin.c.post(f'/api/servers/{sid}/world/discover').status_code==401

def prepare_plan(admin):
    sid=create(admin,type='FABRIC');db=admin.app.state.db
    row=db.one('SELECT settings FROM servers WHERE id=?',(sid,));db.x('UPDATE servers SET applied=settings WHERE id=?',(sid,))
    (admin.root/'survival/mods').mkdir();(admin.root/'survival/mods/chunky.jar').write_bytes(b'fixture')
    admin.dk.state[sid]='running'
    worldplans.Store(db).save(sid,[{'dimension':'minecraft:overworld','radius':100}])
    db.x('INSERT INTO world_discovery VALUES(?,?,?)',(sid,json.dumps({'dimensions':[{'dimension':'minecraft:overworld','confirmed':True}],'notes':[]}),time.time()))
    return sid


@pytest.mark.parametrize('reason',['players','memory','busy'])
def test_scheduler_precondition_retry_and_cooldown(admin,monkeypatch,reason):
    sid=prepare_plan(admin);db=admin.app.state.db;now=time.time()
    db.set_meta('alerts','1');db.set_meta('email_to','owner@example.com')
    spec={'mode':'once','at':dt.datetime.now().isoformat(),'time':'02:00','end':None,'guard':False,'email_start':False}
    db.x('INSERT INTO world_schedules(server_id,spec,zone,next_run) VALUES(?,?,?,?)',(sid,json.dumps(spec),'UTC',now-10))
    monkeypatch.setattr(worlds,'available_memory',lambda:0 if reason=='memory' else 100*1024**3)
    if reason!='players':
        original=type(admin.rcon).__call__
        monkeypatch.setattr(type(admin.rcon),'__call__',lambda self,h,p,pw,c,timeout=5:'There are 0 of a max of 10 players online:' if c=='list' else original(self,h,p,pw,c,timeout))
    if reason=='busy':
        with admin.app.state.jobs.guard(sid,'other'):
            admin.app.state.world_plan_tick(now)
            admin.app.state.world_plan_tick(now+181)
    else:
        admin.app.state.world_plan_tick(now);admin.app.state.world_plan_tick(now+181)
    row=db.one('SELECT * FROM world_schedules WHERE server_id=?',(sid,))
    assert row['running']==0 and row['retry_at']>now and 'skipped:' in row['last_result']
    assert len(admin.mail.sent)==1
    assert not db.one('SELECT * FROM world_plan_runs')


def test_missed_and_controls(admin):
    sid=prepare_plan(admin);db=admin.app.state.db;now=time.time()
    spec={'mode':'once','at':'2026-01-01T02:00','time':'02:00','end':None,'guard':True,'email_start':False}
    db.x('INSERT INTO world_schedules(server_id,spec,zone,next_run) VALUES(?,?,?,?)',(sid,json.dumps(spec),'UTC',now-90000))
    admin.app.state.world_plan_tick(now)
    row=db.one('SELECT * FROM world_schedules WHERE server_id=?',(sid,));assert not row['enabled'] and row['last_result'].startswith('missed')
    assert admin.c.put(f'/api/servers/{sid}/world/schedule',json={'enabled':True}).status_code==409
    assert admin.c.put(f'/api/servers/{sid}/world/schedule',json={'enabled':False}).status_code==200
    assert admin.c.delete(f'/api/servers/{sid}/world/schedule').status_code==200
    assert db.one('SELECT * FROM world_schedules') is None


def test_scheduler_double_run_and_finish_mail(admin,monkeypatch):
    sid=prepare_plan(admin);db=admin.app.state.db;now=time.time();calls=[];wait=threading.Event();entered=threading.Event()
    db.set_meta('alerts','1');db.set_meta('email_to','owner@example.com')
    spec={'mode':'daily','time':'02:00','end':None,'guard':False,'email_start':True}
    db.x('INSERT INTO world_schedules(server_id,spec,zone,next_run) VALUES(?,?,?,?)',(sid,json.dumps(spec),'UTC',now-1))
    original=type(admin.rcon).__call__
    monkeypatch.setattr(type(admin.rcon),'__call__',lambda self,h,p,pw,c,timeout=5:'There are 0 of a max of 10 players online:' if c=='list' else original(self,h,p,pw,c,timeout))
    monkeypatch.setattr(worlds,'available_memory',lambda:100*1024**3)
    def run(**kw):calls.append(1);entered.set();wait.wait(3);return 'complete'
    monkeypatch.setattr(worlds,'run_plan',run)
    admin.app.state.world_plan_tick(now);assert entered.wait(3)
    admin.app.state.world_plan_tick(now)
    assert len(calls)==1
    wait.set()
    until=time.time()+4
    while admin.app.state.jobs.active(sid) and time.time()<until:time.sleep(.01)
    assert db.one('SELECT count(*) AS n FROM world_plan_runs')['n']==1
    assert not db.one('SELECT enabled FROM world_schedules')['enabled']
    assert {'[Mudhut] World plan started','[Mudhut] World plan complete'}<=set(m['subject'] for m in admin.mail.sent)


def test_plan_restart_recovery_keeps_partial_and_normal(admin):
    from test_job_history_and_checks import restarted
    sid=prepare_plan(admin);db=admin.app.state.db;store=worldplans.Store(db)
    store.checkpoint(sid,'minecraft:overworld','running',37.5,'building')
    db.x('INSERT INTO world_plan_runs(server_id,started,state,message) VALUES(?,?,?,?)',(sid,time.time(),'running','building'))
    s=ServerSettings.model_validate_json(db.one('SELECT settings FROM servers WHERE id=?',(sid,))['settings'])
    normal=compose.render(sid,s,rcon_password='test',network='test',domain='',eula=True)
    db.set_meta('world_build:'+sid,json.dumps(normal))
    admin.dk.state[sid]='exited'      # a stopped server is put back at once; a running one is left alone (test_world_build_recovery.py)
    app,c=restarted(admin);view=c.get(f'/api/servers/{sid}/world/plan').json()
    assert view['plan']['state']=='paused' and view['plan']['progress']['minecraft:overworld']['state']=='partial'
    assert view['runs'][0]['state']=='interrupted'
    assert not app.state.db.get_meta('world_build:'+sid)
    assert yaml.safe_load((admin.cfg.stacks_dir/f'{sid}.yml').read_text())==normal

@pytest.mark.parametrize('path',['backup','before-cancel','guard-limit','foreign-log','resume'])
def test_plan_extra_safety_paths(admin,path):
    sid=create(admin);db=admin.app.state.db;dk=admin.dk
    normal=compose.render(sid,ServerSettings(name='Test',subdomain='test',data_path=(admin.root/'survival').as_posix()),rcon_password='test',network='test',domain='',eula=True)
    flag=threading.Event();commands=[];t=[0];samples=[0];checkpoints=[]
    if path=='before-cancel':flag.set()
    def backup(p):
        if path=='backup':raise RuntimeError('Backup failed')
    def command(c):
        commands.append(c)
        if c=='chunky help':return 'Chunky commands'
        if c=='chunky progress':
            samples[0]+=1;return '25%' if samples[0]<3 else '100.0%'
        if c=='save-all flush':return 'Saved the game'
        return 'ok'
    dk.logs_since=lambda *a:'[Other mod] 100%\n[Chunky] Task finished for demo:other 100%'
    def sleep(_):t[0]+=10
    fn=lambda:worlds.run_plan(db=db,sid=sid,areas=[dict(dimension='minecraft:overworld',x=0,z=0,radius=100,resume=path=='resume')],normal=normal,
        write=lambda d:compose.write(admin.cfg.stacks_dir,sid,d),docker=dk,command=command,backup=backup,cancelled=flag,
        checkpoint=lambda *a:checkpoints.append(a),progress=lambda m:None,guard=(lambda:'pressure') if path=='guard-limit' else None,
        guard_limit=15,clock=lambda:t[0],sleep=sleep)
    if path=='backup':
        with pytest.raises(RuntimeError):fn()
        assert not commands and not db.get_meta('world_build:'+sid)
    else:
        result=fn()
        if path=='before-cancel':assert result=='cancelled' and not commands
        elif path=='guard-limit':assert result=='guard-paused' and 'chunky pause' in commands and not worlds.rows(db,sid)
        else:
            assert result=='complete' and samples[0]==3
            if path=='resume':assert commands.index('chunky cancel')<commands.index('chunky start')


def test_chunky_cancel_confirmation_handshake():
    calls=[]
    def cmd(c):
        calls.append(c)
        return "type '/chunky confirm'" if c=='chunky cancel' else '[Chunky] Cancelling all tasks.'
    worlds.cancel_task(cmd)
    assert calls==['chunky cancel','chunky confirm']
    with pytest.raises(RuntimeError):worlds.cancel_task(lambda c:"type '/chunky confirm'" if c=='chunky cancel' else None)


def test_pause_must_be_acknowledged():
    with pytest.raises(RuntimeError):worlds.pause_task(lambda c:None)
    with pytest.raises(RuntimeError):worlds.pause_task(lambda c:'Unknown command')
    assert worlds.pause_task(lambda c:'[Chunky] No tasks to pause.')


@pytest.mark.parametrize('runner', ['build', 'plan'])
@pytest.mark.parametrize('failure', ['restart', 'task-lost'])
def test_lost_chunky_task_fails_fast_and_restores_normal(admin, runner, failure):
    """A crash plus Docker's automatic restart leaves a 'running' container with no Chunky task. The build must
    notice within minutes, not wait for a finish line that cannot come, and leave nothing recorded as built."""
    sid = create(admin); db = admin.app.state.db; dk = admin.dk
    s = ServerSettings(name='Test', subdomain='test', data_path=(admin.root / 'test').as_posix())
    normal = compose.render(sid, s, rcon_password='test', network='test', domain='', eula=True)
    polls = [0]; flag = threading.Event(); commands = []
    status = dk.status
    def moving_status(x):
        st = dict(status(x))
        if failure == 'restart' and polls[0] >= 2:
            st['started_at'] = '2026-10-18T22:45:52.000Z'   # the container was started again by Docker
        return st
    dk.status = moving_status
    dk.logs_since = lambda *a, **k: '[10:00:00] [Server thread/INFO]: [Chunky] Task running for minecraft:overworld. Processed: 5 chunks (0.10%)'
    def command(cmd):
        commands.append(cmd)
        if cmd == 'chunky help': return 'Chunky commands'
        if cmd == 'chunky progress':
            polls[0] += 1
            return '[Chunky] No tasks running.' if failure == 'task-lost' else 'Task running: 1.0%'
        if cmd == 'save-all flush': return 'Saved the game'
        return 'ok'
    common = dict(db=db, sid=sid, normal=normal, write=lambda d: compose.write(admin.cfg.stacks_dir, sid, d), docker=dk,
                  command=command, backup=lambda p: None, cancelled=flag, progress=lambda m: None, sleep=lambda t: None)
    with pytest.raises(RuntimeError) as err:
        if runner == 'build':
            worlds.run_build(area=dict(dimension='minecraft:overworld', x=0, z=0, radius=100), **common)
        else:
            worlds.run_plan(areas=[dict(dimension='minecraft:overworld', x=0, z=0, radius=100, shape='square')],
                            checkpoint=lambda *a: None, deadline=None, now=lambda: 100, guard=None, **common)
    message = str(err.value)
    assert ('restarted' in message) if failure == 'restart' else ('no running task' in message)
    assert polls[0] < 30                                    # failed in a handful of polls, not 24 hours
    assert 'save-all flush' not in commands                  # never treated as finished
    assert not worlds.rows(db, sid)                          # nothing recorded as built
    assert yaml.safe_load((admin.cfg.stacks_dir / f'{sid}.yml').read_text()) == normal
    assert not db.get_meta('world_build:' + sid)


def test_discovery_does_not_report_everything_unconfirmed_when_the_console_is_down():
    items = [{'dimension': 'minecraft:overworld'}, {'dimension': 'minecraft:the_nether'}]
    with pytest.raises(dimensions.ServerNotAnswering):
        dimensions.confirm([dict(i) for i in items], lambda c: None)
    mixed = dimensions.confirm([dict(i) for i in items], lambda c: 'The time is 5\n' if 'overworld' in c else None)
    assert [(i['confirmed'], i['status']) for i in mixed] == [(True, 'confirmed'), (False, 'server not answering')]
    real = dimensions.confirm([dict(items[0])], lambda c: 'The time is 980921\n')   # what the real server sends
    assert real[0]['confirmed']


def test_discover_needs_a_running_server(admin):
    sid = create(admin)
    r = admin.c.post(f'/api/servers/{sid}/world/discover')
    assert r.status_code == 409 and 'Start the server' in r.json()['detail']


def test_a_sleeping_server_is_woken_for_the_build_and_a_busy_one_is_still_refused(admin,monkeypatch):
    from conftest import wait_job
    sid=prepare_plan(admin)
    monkeypatch.setattr(worlds,'available_memory',lambda:100*1024**3)
    seen={}
    def run(**kw):
        try:kw['backup'](lambda m:None)           # the first thing a real plan does: wake, check, back up
        except RuntimeError:pass                  # (the fake console cannot confirm dimensions; the wake is what we test)
        seen['state']=admin.dk.state[sid]
        return 'complete'
    monkeypatch.setattr(worlds,'run_plan',run)
    original=type(admin.rcon).__call__
    monkeypatch.setattr(type(admin.rcon),'__call__',lambda self,h,p,pw,c,timeout=5:'There are 0 of a max of 10 players online:' if c=='list' else original(self,h,p,pw,c,timeout))
    admin.dk.state[sid]='exited'                  # auto-sleep stopped the container
    r=admin.c.post(f'/api/servers/{sid}/world/plan/run')
    assert r.status_code==200,r.text              # used to be: players online or player count unavailable
    assert wait_job(admin.c,r.json()['id'])['state']=='ok'
    assert ('start',sid) in admin.dk.calls and seen['state']=='running'
    # a running server with someone on it is still refused
    monkeypatch.undo()
    monkeypatch.setattr(worlds,'available_memory',lambda:100*1024**3)
    admin.dk.state[sid]='running'
    assert admin.c.post(f'/api/servers/{sid}/world/plan/run').status_code==409
