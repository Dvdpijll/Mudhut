import json
import time

import pytest

from test_access import new_player,server,prove,whitelist


def assign(admin,pid,sid,on=True):
    r=admin.c.post(f'/api/players/{pid}/access',json={'server_id':sid,'kind':'whitelist','on':on})
    assert r.status_code==200,r.text
    return r.json()


def row(admin,sid):return dict(admin.app.state.db.one('SELECT * FROM servers WHERE id=?',(sid,)))


def lines(name,uuid,ip='[2001:db8::1]:54321'):
    return f'[12:00:00] [User Authenticator #1/INFO]: UUID of player {name} is {uuid}\n[12:00:00] [Server thread/INFO]: Disconnecting {name} (/{ip}): You are not white-listed on this server!'


def test_lookup_never_proves_and_both_assignment_views_match(admin):
    sid=server(admin);pid,pc=new_player(admin,mc='JoshMC')
    assert assign(admin,pid,sid)['status']=='waiting for first join'
    assert whitelist(admin,sid)==[]
    view=admin.c.get(f'/api/servers/{sid}/access').json()
    assert view['players'][0]['assigned'] and not view['players'][0]['proven']
    assert pc.get('/api/play/state').json()['servers'][0]['access_status']=='waiting for first join'
    assert prove(admin,sid,pid)==[pid]
    assert admin.c.get(f'/api/servers/{sid}/access').json()['players'][0]['status']=='active'
    assert admin.c.get('/api/players').json()[0]['access_states'][sid]=='active'
    assign(admin,pid,sid,False)
    assert admin.c.get('/api/players').json()[0]['access_states'][sid]=='removed'


@pytest.mark.parametrize('mode',['settings','properties'])
def test_offline_mode_refuses_proof_and_later_auto_grant(admin,mode):
    sid=server(admin);pid,_=new_player(admin,mc='JoshMC');assign(admin,pid,sid)
    if mode=='settings':
        r=row(admin,sid);s=json.loads(r['applied']);s['online_mode']=False
        admin.app.state.db.x('UPDATE servers SET applied=? WHERE id=?',(json.dumps(s),sid))
    else:(admin.root/sid/'server.properties').write_text('online-mode=false\n')
    assert prove(admin,sid,pid)==[] and not whitelist(admin,sid)
    assert not admin.c.get(f'/api/servers/{sid}/access').json()['online_mode']


def test_proof_whitelists_only_assigned_and_adding_later_is_immediate(admin):
    a,b,c=server(admin),server(admin,'creative'),server(admin,'other')
    pid,_=new_player(admin,mc='JoshMC');assign(admin,pid,a)
    prove(admin,b,pid);assert whitelist(admin,a)==[]
    prove(admin,a,pid);assert whitelist(admin,a)==['JoshMC'] and not whitelist(admin,b)
    assign(admin,pid,b);assert whitelist(admin,b)==['JoshMC']
    assign(admin,pid,a,False)
    assert not whitelist(admin,a) and whitelist(admin,b)==['JoshMC'] and not whitelist(admin,c)
    assert 'kick JoshMC Server access removed' in admin.rcon.sent


@pytest.mark.parametrize('action',['delete','revoke'])
def test_removing_player_removes_assigned_access_and_kicks(admin,action):
    sid=server(admin);pid,_=new_player(admin,mc='JoshMC');assign(admin,pid,sid);prove(admin,sid,pid)
    r=admin.c.delete(f'/api/players/{pid}') if action=='delete' else admin.c.post(f'/api/players/{pid}/revoke')
    assert r.status_code==200 and not whitelist(admin,sid)
    assert 'kick JoshMC Server access removed' in admin.rcon.sent


def test_expiry_config_reopen_and_stale_logs(admin):
    sid=server(admin);pid,pc=new_player(admin,mc='JoshMC');assign(admin,pid,sid)
    admin.app.state.db.x('UPDATE players SET claim_expires=1 WHERE id=?',(pid,))
    assert prove(admin,sid,pid)==[]
    assert admin.c.put('/api/access/claims',json={'days':2}).status_code==200
    assert admin.c.put('/api/access/claims',json={'days':0}).status_code==400
    assert pc.post('/api/play/mc/claim').status_code==200
    p=admin.app.state.db.one('SELECT * FROM players WHERE id=?',(pid,))
    assert 172799<p['claim_expires']-time.time()<172801
    stale=lines(p['mc_name'],p['mc_uuid']).replace('[12:', '2020-01-01T00:00:00Z [12:')
    assert admin.app.state.access.consume(sid,row(admin,sid),stale)==[]
    assert prove(admin,sid,pid)==[pid]
    assert pc.post('/api/play/mc',json={'name':'JoshAlt'}).status_code==409
    assert admin.c.put(f'/api/players/{pid}',json={'name':'Josh','mc_name':'JoshAlt'}).status_code==409


def test_duplicate_proven_identity_is_flagged(admin):
    sid=server(admin);pid,_=new_player(admin,mc='JoshMC');assign(admin,pid,sid);prove(admin,sid,pid)
    second,pc=new_player(admin,name='Sam',mc='JoshMC',username='sam');assign(admin,second,sid)
    assert prove(admin,sid,second)==[]
    p=admin.app.state.db.one('SELECT * FROM players WHERE id=?',(second,))
    assert p['proven_at'] is None and p['claim_error']
    assert pc.post('/api/play/mc',json={'name':'JoshMC'}).status_code==409
    assert any('refused' in r['action'] for r in admin.app.state.db.history(sid))


def test_ambiguous_pending_names_refused(admin):
    sid=server(admin);a,_=new_player(admin,mc='JoshMC');b,_=new_player(admin,name='Sam',mc='JoshMC',username='sam')
    assign(admin,a,sid);assign(admin,b,sid);assert prove(admin,sid,a)==[]
    assert all(p['claim_error'] for p in admin.c.get('/api/players').json())


def test_split_modded_lines_ipv6_case_repeat_and_uuid_rename(admin):
    sid=server(admin);pid,_=new_player(admin,mc='JoshMC');assign(admin,pid,sid)
    p=admin.app.state.db.one('SELECT * FROM players WHERE id=?',(pid,));svc=admin.app.state.access
    text=lines('jOsHmC',p['mc_uuid']).replace('/INFO]:','/INFO] [minecraft/ServerLoginPacketListenerImpl]:')
    auth,reject=text.splitlines()
    assert svc.consume(sid,row(admin,sid),auth)==[]
    assert svc.consume(sid,row(admin,sid),'[12:00:00] [Server thread/INFO]: unrelated\n'+reject)==[pid]
    assert svc.consume(sid,row(admin,sid),text)==[]
    assert svc.consume(sid,row(admin,sid),lines('JoshRenamed',p['mc_uuid']))==[]
    assert whitelist(admin,sid)==['JoshRenamed']
    assert 'JoshRenamed' in (admin.root/sid/'whitelist.json').read_text()


def test_authlib_profile_disconnect(admin):
    sid=server(admin);pid,_=new_player(admin,mc='JoshMC');assign(admin,pid,sid)
    p=admin.app.state.db.one('SELECT * FROM players WHERE id=?',(pid,))
    auth=lines('JoshMC',p['mc_uuid']).splitlines()[0]
    reject=f"[12:00:00] [Server thread/INFO]: Disconnecting com.mojang.authlib.GameProfile@abc[id={p['mc_uuid']},name=JoshMC,properties={{}}] (/[::1]:123): You are not white-listed on this server!"
    assert admin.app.state.access.consume(sid,row(admin,sid),auth+'\n'+reject)==[pid]


def test_chat_cannot_spoof_proof(admin):
    sid=server(admin);pid,_=new_player(admin,mc='JoshMC');assign(admin,pid,sid)
    p=admin.app.state.db.one('SELECT * FROM players WHERE id=?',(pid,))
    spoof=lines('JoshMC',p['mc_uuid']).replace(']: ',']: <Mallory> ')
    assert admin.app.state.access.consume(sid,row(admin,sid),spoof)==[]
    assert not whitelist(admin,sid)


def test_server_assign_all_remove_all_and_permissions(admin):
    sid=server(admin);pid,pc=new_player(admin,mc='JoshMC');other,_=new_player(admin,name='Sam',username='sam')
    assert pc.post(f'/api/servers/{sid}/access/all',json={'on':True}).status_code==401
    assert admin.c.post(f'/api/servers/{sid}/access/all',json={'on':True}).status_code==200
    assert len(admin.app.state.db.q('SELECT * FROM player_servers'))==2
    prove(admin,sid,pid)
    assert admin.c.post(f'/api/servers/{sid}/access/all',json={'on':False}).status_code==200
    assert not whitelist(admin,sid) and not admin.app.state.db.q('SELECT * FROM player_servers')


def test_unticking_unassigned_player_preserves_manual_access(admin):
    sid=server(admin);pid,_=new_player(admin,mc='JoshMC')
    r=admin.c.post(f'/api/servers/{sid}/people',json={'kind':'whitelist','name':'JoshMC'})
    assert r.status_code==200
    assign(admin,pid,sid,False)
    assert whitelist(admin,sid)==['JoshMC']
    admin.c.post(f'/api/servers/{sid}/access/all',json={'on':False})
    assert whitelist(admin,sid)==['JoshMC']


def test_monitor_proves_after_wake_and_keeps_other_servers_untouched(admin):
    sid=server(admin);pid,_=new_player(admin,mc='JoshMC');assign(admin,pid,sid)
    p=admin.app.state.db.one('SELECT * FROM players WHERE id=?',(pid,))
    admin.dk.state[sid]='exited';admin.app.state.monitor.tick()
    assert not admin.app.state.db.one('SELECT proven_at FROM players WHERE id=?',(pid,))['proven_at']
    admin.dk.state[sid]='running';admin.dk.log_text[sid]=lines('JoshMC',p['mc_uuid'])
    admin.app.state.monitor.tick()
    assert admin.app.state.db.one('SELECT proven_at FROM players WHERE id=?',(pid,))['proven_at']
    assert whitelist(admin,sid)==['JoshMC']
