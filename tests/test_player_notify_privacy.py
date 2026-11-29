"""Private players cannot be followed or generate join alerts, including old watches."""
from mudhut.models import ServerSettings
from concurrent.futures import ThreadPoolExecutor
import threading
from test_api import create
from test_community import player
from test_player_email import mail_on
from test_player_push import finish_notifications, subscribe
from test_webpush import Sender


def followers(admin):
    sid=create(admin)
    sender=Sender()
    admin.app.state.webpush._send=sender
    admin.app.state.webpush.inline=True
    mail_on(admin)
    pid,josh=player(admin,sid,email='josh@example.com')
    sam_id,sam=player(admin,sid,name='Sam',mc='SamMC',username='sam')
    assert subscribe(josh).status_code==200
    assert josh.post('/api/play/watch',json={'kind':'friend','target':'SamMC'}).status_code==200
    settings=ServerSettings.model_validate(admin.c.get(f'/api/servers/{sid}').json()['settings'])
    return sid,pid,josh,sam_id,sam,sender,settings


def test_privacy_toggle_removes_follows_and_never_silently_restores_them(admin):
    sid,pid,josh,sam_id,sam,sender,settings=followers(admin)
    assert sam.post('/api/play/stats-privacy',json={'hidden':True}).status_code==200
    assert josh.get(f'/api/play/people/{sam_id}').status_code==404
    assert josh.get('/api/play/push').json()['following']==[]
    assert not admin.app.state.db.one("SELECT 1 FROM watches WHERE player_id=? AND kind='friend'",(pid,))
    assert josh.post('/api/play/watch',json={'kind':'friend','target':'SamMC'}).status_code==404
    admin.app.state.monitor.on_joined(sid,settings,['SamMC'])
    finish_notifications()
    assert sender.sent==[] and admin.mail.sent==[]
    assert sam.post('/api/play/stats-privacy',json={'hidden':False}).status_code==200
    assert josh.get('/api/play/push').json()['following']==[]
    admin.app.state.monitor.on_joined(sid,settings,['SamMC'])
    finish_notifications()
    assert sender.sent==[] and admin.mail.sent==[]
    assert josh.post('/api/play/watch',json={'kind':'friend','target':'SamMC'}).status_code==200
    admin.app.state.monitor.on_joined(sid,settings,['SamMC'])
    finish_notifications()
    assert len(sender.sent)==1 and len(admin.mail.sent)==1


def test_old_watch_cannot_report_a_now_private_player(admin):
    sid,pid,josh,sam_id,sam,sender,settings=followers(admin)
    admin.app.state.db.x('UPDATE players SET stats_hidden=1 WHERE id=?',(sam_id,))
    admin.app.state.monitor.on_joined(sid,settings,['sAMmc'])
    finish_notifications()
    assert sender.sent==[] and admin.mail.sent==[]
    assert josh.get('/api/play/push').json()['following']==[]


def test_privacy_wins_over_an_in_flight_follow_request(admin,monkeypatch):
    sid,pid,josh,sam_id,sam,sender,settings=followers(admin)
    db=admin.app.state.db
    db.x("DELETE FROM watches WHERE player_id=? AND kind='friend'",(pid,))
    original=db.x
    inserting,proceed=threading.Event(),threading.Event()
    def pause_before_insert(sql,args=()):
        if sql.startswith('INSERT OR IGNORE INTO watches'):
            inserting.set()
            assert proceed.wait(5)
        return original(sql,args)
    monkeypatch.setattr(db,'x',pause_before_insert)
    with ThreadPoolExecutor(max_workers=1) as pool:
        request=pool.submit(josh.post,'/api/play/watch',json={'kind':'friend','target':'SamMC'})
        assert inserting.wait(5)
        try:assert sam.post('/api/play/stats-privacy',json={'hidden':True}).status_code==200
        finally:proceed.set()
        assert request.result().status_code==404
    assert not db.one("SELECT 1 FROM watches WHERE kind='friend' AND player_id=?",(pid,))
