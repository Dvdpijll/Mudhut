"""Player push, ownership and staff isolation; the sender is local and deterministic."""
import time
import threading

import pytest
from fastapi.testclient import TestClient

from mudhut.main import player_only
from mudhut.models import ServerSettings
from test_api import create
from test_community import player
from test_webpush import AUTH, GOOD, KEY, pushed  # noqa: F401 - shared fixture


def subscribe(client, endpoint=GOOD, **extra):
    return client.post('/api/play/push/subscribe', json={
        'endpoint': endpoint, 'p256dh': KEY, 'auth': AUTH, **extra})


def finish_notifications():
    # Monitor callbacks enqueue the community notification work on named threads.
    # Join that work rather than asserting before the fake sender has run.
    for worker in threading.enumerate():
        if worker.name == 'mail':
            worker.join(5)
            assert not worker.is_alive()


def test_player_subscribes_tests_and_unsubscribes_without_email(pushed):
    pid, client = player(pushed.env, None)
    assert client.post('/api/play/push/test').status_code == 400
    assert subscribe(client).status_code == 200
    info = client.get('/api/play/push').json()
    assert len(info['public_key']) > 80
    assert info['email'] is False and info['following'] == []
    assert [d['endpoint'] for d in info['devices']] == [GOOD]
    assert pushed.app.state.webpush.mine(f'player:{pid}')[0]['events'] == []
    response = client.post('/api/play/push/test')
    assert response.status_code == 200
    assert response.json() == {'reached': 1}
    assert pushed.sender.sent[-1][1]['url'] == '/play'
    assert client.post('/api/play/push/unsubscribe', json={'endpoint':GOOD}).status_code == 200
    assert client.get('/api/play/push').json()['devices'] == []


def test_player_test_reports_a_dead_device_instead_of_success(pushed):
    _, client = player(pushed.env, None)
    assert subscribe(client).status_code == 200
    pushed.sender.gone.add(GOOD)
    response = client.post('/api/play/push/test')
    assert response.status_code == 400
    assert client.get('/api/play/push').json()['devices'] == []


def test_friend_push_without_mail_has_three_hour_cooldown(pushed, monkeypatch):
    sid = create(pushed.env)
    pid, client = player(pushed.env, sid)
    player(pushed.env, sid, name='Sam', mc='SamMC', username='sam')
    assert subscribe(client).status_code == 200
    assert client.post('/api/play/watch', json={'kind':'friend','target':'SamMC'}).status_code == 200
    assert client.get('/api/play/push').json()['following'] == [{'mc_name':'sammc','name':'Sam'}]
    settings = ServerSettings.model_validate(pushed.c.get(f'/api/servers/{sid}').json()['settings'])
    now = time.time()
    monkeypatch.setattr('mudhut.main.time.time', lambda:now)
    mon = pushed.app.state.monitor
    mon.on_joined(sid, settings, ['SamMC'])
    finish_notifications()
    assert pushed.sender.titles() == [f'SamMC just joined {settings.name}']
    now += 3 * 3600 - 1
    mon.on_joined(sid, settings, ['SamMC'])
    finish_notifications()
    assert len(pushed.sender.sent) == 1
    now += 1
    mon.on_joined(sid, settings, ['SamMC'])
    finish_notifications()
    assert len(pushed.sender.sent) == 2
    assert pushed.app.state.db.one('SELECT email FROM players WHERE id=?',(pid,))['email'] == ''
    assert client.post('/api/play/watch', json={'kind':'friend','target':'SamMC','on':False}).status_code == 200
    assert client.get('/api/play/push').json()['following'] == []


def test_back_online_push_is_one_shot_without_mail(pushed):
    sid = create(pushed.env)
    _, client = player(pushed.env, sid)
    assert subscribe(client).status_code == 200
    assert client.post('/api/play/watch', json={'kind':'online','target':sid}).status_code == 200
    settings = ServerSettings.model_validate(pushed.c.get(f'/api/servers/{sid}').json()['settings'])
    for _ in range(2):pushed.app.state.monitor.on_online(sid,settings)
    finish_notifications()
    assert pushed.sender.titles() == [f'{settings.name} is back online']
    assert client.get('/api/play/state').json()['watching_online'] == []


@pytest.mark.parametrize('kind',['friend','online'])
def test_simultaneous_events_claim_the_cooldown_or_one_shot_once(pushed,monkeypatch,kind):
    sid=create(pushed.env)
    _,client=player(pushed.env,sid)
    if kind=='friend':player(pushed.env,sid,name='Sam',mc='SamMC',username='sam')
    subscribe(client)
    assert client.post('/api/play/watch',json={'kind':kind,'target':'SamMC' if kind=='friend' else sid}).status_code==200
    settings=ServerSettings.model_validate(pushed.c.get(f'/api/servers/{sid}').json()['settings'])
    original=pushed.app.state.db.q
    barrier=threading.Barrier(2,timeout=5)
    def both_read_before_claim(sql,params=()):
        rows=original(sql,params)
        if sql.startswith('SELECT w.*'):barrier.wait()
        return rows
    monkeypatch.setattr(pushed.app.state.db,'q',both_read_before_claim)
    mon=pushed.app.state.monitor
    for _ in range(2):
        if kind=='friend':mon.on_joined(sid,settings,['SamMC'])
        else:mon.on_online(sid,settings)
    finish_notifications()
    assert len(pushed.sender.sent)==1


@pytest.mark.parametrize('action',['revoke','delete'])
def test_removed_player_devices_are_deleted_and_session_is_rejected(pushed,action):
    pid,client = player(pushed.env,None)
    subscribe(client)
    response = (pushed.c.delete(f'/api/players/{pid}') if action=='delete'
                else pushed.c.post(f'/api/players/{pid}/revoke'))
    assert response.status_code == 200
    assert pushed.app.state.webpush.mine(f'player:{pid}') == []
    assert client.get('/api/play/push').status_code == 401
    assert subscribe(client).status_code == 401


@pytest.mark.parametrize('method,path,body',[
    ('GET','/api/play/push',None), ('POST','/api/play/push/test',None),
    ('POST','/api/play/push/subscribe',{'endpoint':GOOD,'p256dh':KEY,'auth':AUTH}),
    ('POST','/api/play/push/unsubscribe',{'endpoint':GOOD}),
    ('POST','/api/play/notifications',{'email_friends':False})])
def test_admin_preview_has_no_player_push_account(pushed,method,path,body):
    assert pushed.c.request(method,path,json=body).status_code == 400


def test_player_cannot_choose_another_recipient_or_staff_events(pushed):
    pid,client = player(pushed.env,None)
    other_id,other = player(pushed.env,None,name='Sam',mc='SamMC',username='sam')
    response=subscribe(client,username=f'player:{other_id}',player_id=other_id,events=['update'])
    assert response.status_code == 200
    assert pushed.app.state.webpush.mine(f'player:{other_id}') == []
    assert pushed.app.state.webpush.mine(f'player:{pid}')[0]['events'] == []
    assert other.post('/api/play/push/unsubscribe',json={'endpoint':GOOD}).status_code == 200
    assert len(client.get('/api/play/push').json()['devices']) == 1
    assert other.post('/api/play/push/test').status_code == 400


def test_staff_notify_never_targets_player_rows_even_with_legacy_events(pushed):
    pid,client = player(pushed.env,None)
    subscribe(client)
    # Defensive boundary: imported/stale/malformed events cannot opt players into staff broadcasts.
    pushed.app.state.db.x("UPDATE push_subscriptions SET events='[\"update\",\"server_problem\"]' WHERE username=?",(f'player:{pid}',))
    pushed.app.state.webpush.notify('update','Private host update','not player news')
    pushed.app.state.push_event('server_problem','Private crash','not player news')
    assert pushed.sender.sent == []


def test_staff_usernames_cannot_collide_with_player_keys(pushed):
    for username in ['player:1','PLAYER:1','player:001']:
        assert pushed.c.post('/api/admins',json={'username':username}).status_code == 400
    assert not pushed.app.state.db.one("SELECT 1 FROM users WHERE username LIKE 'player:%'")


def test_setup_usernames_cannot_collide_with_player_keys(env):
    for username in ['player:1','PLAYER:1','player:001']:
        assert env.c.post('/api/setup',json={'code':env.app.state.setup_code,'username':username,
            'password':'correct horse 1','domain':'mc.example.com','eula':True}).status_code == 400


@pytest.mark.parametrize('endpoint',[
    'http://fcm.googleapis.com/x','https://evil.example/x','https://fcm.googleapis.com.evil.example/x',
    'https://evilgoogleapis.com/x','https://127.0.0.1/x','https://169.254.169.254/latest/meta-data',
    'https://fcm.googleapis.com:8443/x','https://user:pw@fcm.googleapis.com/x'])
def test_player_subscribe_keeps_the_push_endpoint_allowlist(pushed,endpoint):
    _,client = player(pushed.env,None)
    assert subscribe(client,endpoint).status_code == 400
    assert client.get('/api/play/push').json()['devices'] == []


def test_public_player_listener_serves_push_routes_and_worker(pushed):
    _,client = player(pushed.env,None)
    public = TestClient(player_only(pushed.app),headers={'X-Mudhut':'1'})
    public.cookies.update(client.cookies)
    assert public.get('/api/play/push').status_code == 200
    assert subscribe(public).status_code == 200
    assert public.post('/api/play/notifications',json={'email_friends':False}).status_code==200
    assert public.post('/api/play/push/test').status_code == 200
    assert public.post('/api/play/push/unsubscribe',json={'endpoint':GOOD}).status_code == 200
    worker = public.get('/sw.js')
    assert worker.status_code == 200 and 'javascript' in worker.headers['content-type']
    assert worker.headers['service-worker-allowed'] == '/'
    assert 'showNotification' in worker.text
    assert public.get('/api/push').status_code == 404


def test_push_requires_player_sign_in(pushed):
    client = TestClient(player_only(pushed.app),headers={'X-Mudhut':'1'})
    assert client.get('/api/play/push').status_code == 401
    assert subscribe(client).status_code == 401
    assert client.post('/api/play/push/test').status_code == 401
    assert client.post('/api/play/notifications',json={'email_friends':False}).status_code==401
