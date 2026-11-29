import json
import subprocess
import shutil
from pathlib import Path
from types import SimpleNamespace

from mudhut.hostmetrics import parse, Sampler, FIELDS
from mudhut.db import DB
from mudhut.monitor import KEEP_METRICS


def test_proc_parsing_and_missing():
    p=parse('cpu 10 20 30 40 5 6 7 8 100 200', '1.25 0 0 1/9',
            'MemTotal: 100 kB\nMemAvailable: 40 kB\nSwapTotal: 20 kB\nSwapFree: 15 kB',
            'lo: 999 0 0 0 0 0 0 0 888\neth0: 100 0 0 0 0 0 0 0 200')
    assert p['cpu_counter']==(126,45)
    assert p['ram_used']==60*1024 and p['swap_used']==5*1024
    assert p['net_counter']==(100,200) and p['load1']==1.25
    assert parse()=={}
    assert parse('broken','nan','MemTotal: bad kB','eth0: bad')=={}
    assert 'ram_used' not in parse(mem='MemTotal: 10 kB\nMemAvailable: 11 kB')
    assert 'swap_used' not in parse(mem='SwapTotal: 1 kB\nSwapFree: 2 kB')


def test_rates_reset_gaps_and_unsupported_disk(tmp_path, monkeypatch):
    (tmp_path/'net').mkdir()
    (tmp_path/'stat').write_text('cpu 10 0 0 90 0 0 0 0')
    (tmp_path/'net/dev').write_text('eth0: 60 0 0 0 0 0 0 0 120')
    monkeypatch.setattr('mudhut.hostmetrics.os.statvfs',lambda p:SimpleNamespace(f_bavail=5,f_blocks=10,f_frsize=4096),raising=False)
    s=Sampler(tmp_path); a=s.read(100,tmp_path,tmp_path)
    assert a['cpu_pct'] is None and a['rx_bps'] is None
    assert a['servers_free']==20480
    (tmp_path/'stat').write_text('cpu 60 0 0 140 0 0 0 0')
    (tmp_path/'net/dev').write_text('eth0: 180 0 0 0 0 0 0 0 360')
    a=s.read(160,tmp_path,tmp_path)
    assert a['cpu_pct']==50 and a['rx_bps']==2 and a['tx_bps']==4
    (tmp_path/'stat').write_text('cpu 1 0 0 9')
    (tmp_path/'net/dev').write_text('eth0: 0 0 0 0 0 0 0 0 0')
    a=s.read(220,tmp_path,tmp_path)
    assert a['cpu_pct'] is None and a['rx_bps'] is None
    assert s.read(500,tmp_path,tmp_path)['cpu_pct'] is None
    def unavailable(p): raise OSError('no mount')
    monkeypatch.setattr('mudhut.hostmetrics.os.statvfs',unavailable)
    assert s.read(560,tmp_path,tmp_path)['backups_free'] is None


def test_migration_retention_throttle_and_api(admin):
    db=admin.app.state.db;mon=admin.app.state.monitor
    db._conn.executescript(__import__('mudhut.db',fromlist=['SCHEMA']).SCHEMA)
    db._migrate()
    now=1800000000
    mon.host_sampler.read=lambda *args:{k: (42 if k=='cpu_pct' else None) for k in FIELDS}
    mon.sample_host(now);mon.sample_host(now+15)
    assert db.one('SELECT count(*) AS n FROM host_metrics')['n']==1
    db.x('INSERT INTO host_metrics(at) VALUES(?)',(now-KEEP_METRICS-1,))
    mon.tick(now+60)
    assert db.one('SELECT min(at) AS at FROM host_metrics')['at']==now
    h=mon.host_series('14d',now+60)
    assert h['latest']['cpu_pct']==42 and h['latest']['ram_used'] is None
    assert len(h['series']['t'])==1
    assert mon.host_series('1h',now+1000)['latest'] is None
    r=admin.c.get('/api/dashboard/metrics?range=1h');assert r.status_code==200
    assert set(r.json())=={'host','servers'}
    assert r.json()['servers']==[]
    assert admin.c.get('/api/dashboard/metrics?range=wrong').status_code==400
    from mudhut.models import ServerSettings
    setting=ServerSettings(name='Test server',subdomain='test',data_path=(admin.root/'test').as_posix())
    db.x('INSERT INTO servers VALUES(?,?,?,?,?)',('test',setting.model_dump_json(),None,'test-only',now))
    db.x('INSERT INTO metrics VALUES(?,?,?,?,?,?,?,?,?,?)',('test',__import__('time').time(),1,1.5,2048,5120,None,None,3,12345))
    server=admin.c.get('/api/dashboard/metrics?range=24h').json()['servers'][0]
    assert server['name']=='Test server' and server['metrics']['players']==[3]
    admin.c.post('/api/logout')
    assert admin.c.get('/api/dashboard/metrics').status_code==401


def test_dashboard_dom_smoke():
    import pytest
    if not shutil.which('node'):pytest.skip('Node not installed')
    root=Path(__file__).resolve().parents[1]
    r=subprocess.run(['node',str(root/'tests/dashboard_smoke.cjs'),str(root/'mudhut/static/dashboard.js')],capture_output=True,text=True,timeout=20)
    assert r.returncode==0,r.stdout+r.stderr



def test_dashboard_attention_uses_cached_health_jobs_claims_disks(admin):
    import time
    from mudhut.models import ServerSettings
    now=time.time();db=admin.app.state.db;mon=admin.app.state.monitor
    setting=ServerSettings(name='Workshop',subdomain='workshop',data_path=(admin.root/'workshop').as_posix(),backup_every_hours=1)
    db.x('INSERT INTO servers VALUES(?,?,?,?,?)',('workshop',setting.model_dump_json(),setting.model_dump_json(),'local-only',now-10000))
    db.x("INSERT INTO jobs(server_id,kind,actor,state,started) VALUES(?,?,?,?,?)",('workshop','build','test','running',now))
    db.x("INSERT INTO players(name,mc_name,created_at) VALUES(?,?,?)",('Pending','Pending',now))
    db.x('INSERT INTO host_metrics(at,servers_free,servers_total) VALUES(?,?,?)',(now,5,100))
    mon.server_health=lambda *args:{'status':'warn','recommendations':[{'title':'Give the server more memory'}]}
    sent=list(admin.rcon.sent)
    response=admin.c.get('/api/home');assert response.status_code==200
    items=response.json()['attention'];assert {'health','claims','job','backup','disk'}<=set(a['kind'] for a in items)
    assert any('Give the server more memory' in a['text'] for a in items)
    assert admin.rcon.sent==sent


def test_dashboard_reports_mudhut_backup_size_not_pool_free_space(admin):
    db=admin.app.state.db
    db.x("INSERT INTO backups(server_id,file,size,kind,state,note,created_at) VALUES('a','/x/a.tgz',1000,'manual','ok','',1)")
    db.x("INSERT INTO backups(server_id,file,size,kind,state,note,created_at) VALUES('a','/x/b.tgz',500,'manual','ok','',2)")
    db.x("INSERT INTO backups(server_id,file,size,kind,state,note,created_at) VALUES('a','/x/c.tgz',9999,'manual','failed','',3)")
    assert admin.c.get('/api/dashboard/metrics?range=1h').json()['host']['backups_used']==1500
