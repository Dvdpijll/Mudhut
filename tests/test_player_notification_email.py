"""Email preferences and pack notices are gated on a changed, successfully running pack."""
import threading

import pytest

from conftest import wait_job
from mudhut import main, pack_snapshots, versions
from mudhut.models import ServerSettings
from test_api import create
from test_community import player
from test_player_email import mail_on
from test_player_push import finish_notifications, subscribe
from test_webpush import Sender

PREFS='/api/play/notifications'
DONE='[Server thread/INFO]: Done (1.2s)!'


def preference(client,**body):return client.post(PREFS,json=body)


def fixture_pack(admin,monkeypatch):
    monkeypatch.setattr(versions,'minecraft_versions',lambda _:['1.21.1'])
    monkeypatch.setattr(versions,'loader_versions',lambda *_:[{'id':'0.16.0','label':'0.16.0','recommended':True}])
    snapshot={'id':'a'*64}
    def freeze(url,root):
        folder=root/snapshot['id']
        folder.mkdir(parents=True,exist_ok=True)
        (folder/'pack.toml').write_text('name="Test pack"\npack-format="packwiz:1.1.0"\n')
        return snapshot['id']
    monkeypatch.setattr(pack_snapshots,'freeze',freeze)
    sid=create(admin,type='FABRIC',loader_version='0.16.0',pack_source='packwiz',
               pack_url='https://packs.example.com/pack.toml',backup_before_apply=False)
    job=wait_job(admin.c,admin.c.post(f'/api/servers/{sid}/apply').json()['id'])
    assert job['state']=='ok',job
    mail_on(admin)
    pid,client=player(admin,sid,email='josh@example.com')
    assert preference(client,pack_server=sid,pack_email=True).status_code==200
    return sid,pid,client,snapshot


def apply(admin,sid):
    response=admin.c.post(f'/api/servers/{sid}/apply')
    assert response.status_code==200,response.text
    return wait_job(admin.c,response.json()['id'])


def test_pack_email_waits_for_ready_and_is_not_repeated_on_unchanged_apply(admin,monkeypatch):
    sid,pid,client,snapshot=fixture_pack(admin,monkeypatch)
    assert client.get('/api/play/push').json()['servers'][0]['pack_email'] is True
    snapshot['id']='b'*64
    ready,waiting=threading.Event(),threading.Event()
    original=main.wait_for_start
    def held(*args,**kwargs):
        waiting.set()
        assert ready.wait(5)
        return original(*args,**kwargs)
    monkeypatch.setattr(main,'wait_for_start',held)
    response=admin.c.post(f'/api/servers/{sid}/apply')
    assert waiting.wait(5)
    try:
        assert admin.c.get(f"/api/jobs/{response.json()['id']}").json()['state']=='running'
        finish_notifications()
        assert admin.mail.sent==[]
    finally:ready.set()
    assert wait_job(admin.c,response.json()['id'])['state']=='ok'
    finish_notifications()
    assert len(admin.mail.sent)==1
    message=admin.mail.sent[0]
    assert message['to']==['josh@example.com'] and 'updated' in message['subject'].lower()
    assert 'running' in message['text'].lower() and '/play' in message['text']
    assert apply(admin,sid)['state']=='ok'
    finish_notifications()
    assert len(admin.mail.sent)==1
    # A settings-only reapply isn't a changed pack/version.
    settings=admin.c.get(f'/api/servers/{sid}').json()['settings']
    assert admin.c.put(f'/api/servers/{sid}',json={**settings,'view_distance':7}).status_code==200
    assert apply(admin,sid)['state']=='ok'
    finish_notifications()
    assert len(admin.mail.sent)==1


def test_failed_apply_sends_no_pack_email_but_successful_retry_does(admin,monkeypatch):
    sid,_,client,snapshot=fixture_pack(admin,monkeypatch)
    snapshot['id']='c'*64
    admin.dk.boot_text[sid]='[Server thread/ERROR]: Failed to start the minecraft server'
    assert apply(admin,sid)['state']=='failed'
    finish_notifications()
    assert admin.mail.sent==[]
    admin.dk.boot_text[sid]=DONE
    assert apply(admin,sid)['state']=='ok'
    finish_notifications()
    assert len(admin.mail.sent)==1


@pytest.mark.parametrize('excluded',['off','unassigned','revoked','deleted'])
def test_pack_mail_respects_opt_out_and_current_access(admin,monkeypatch,excluded):
    sid,pid,client,snapshot=fixture_pack(admin,monkeypatch)
    if excluded=='off':assert preference(client,pack_server=sid,pack_email=False).status_code==200
    elif excluded=='unassigned':admin.app.state.db.x('DELETE FROM player_servers WHERE player_id=?',(pid,))
    elif excluded=='revoked':admin.c.post(f'/api/players/{pid}/revoke')
    else:admin.c.delete(f'/api/players/{pid}')
    snapshot['id']='d'*64
    assert apply(admin,sid)['state']=='ok'
    finish_notifications()
    assert admin.mail.sent==[]


def test_email_preferences_validate_address_and_server_ownership(admin):
    a,b=create(admin),create(admin,'creative')
    pid,client=player(admin,a)
    assert preference(client,pack_server=a,pack_email=True).status_code==400
    admin.app.state.db.x("UPDATE players SET email='josh@example.com' WHERE id=?",(pid,))
    assert preference(client,pack_server=b,pack_email=True).status_code==404
    assert preference(client,pack_server=a,pack_email=True).status_code==200
    info=client.get('/api/play/push').json()
    assert [s['id'] for s in info['servers']]==[a]
    assert admin.c.post(PREFS,json={'email_friends':False}).status_code==400


def test_email_friend_opt_out_keeps_push_and_privacy_unchanged(admin):
    sid=create(admin)
    mail_on(admin)
    sender=Sender();admin.app.state.webpush._send=sender;admin.app.state.webpush.inline=True
    _,client=player(admin,sid,email='josh@example.com')
    player(admin,sid,name='Sam',mc='SamMC',username='sam')
    assert subscribe(client).status_code==200
    assert client.post('/api/play/watch',json={'kind':'friend','target':'SamMC'}).status_code==200
    assert preference(client,email_friends=False).status_code==200
    assert client.get('/api/play/push').json()['email_friends'] is False
    settings=ServerSettings.model_validate(admin.c.get(f'/api/servers/{sid}').json()['settings'])
    admin.app.state.monitor.on_joined(sid,settings,['SamMC'])
    finish_notifications()
    assert len(sender.sent)==1 and admin.mail.sent==[]
    assert preference(client,email_friends=True).status_code==200
    assert client.get('/api/play/push').json()['email_friends'] is True
