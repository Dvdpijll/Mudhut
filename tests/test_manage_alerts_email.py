"""Every player alert offers the same authenticated settings destination."""
from html.parser import HTMLParser

import pytest

from mudhut.models import ServerSettings
from test_api import create
from test_community import player
from test_player_email import PUBLIC, mail_on
from test_player_notification_email import apply, fixture_pack
from test_player_push import finish_notifications


class Links(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.links.append(dict(attrs).get('href'))


@pytest.mark.parametrize('kind', ['friend', 'online', 'pack', 'news', 'event', 'decision', 'reply'])
def test_player_alert_contains_manage_link_in_both_mail_parts(admin, monkeypatch, kind):
    if kind == 'pack':
        sid, _, client, snapshot = fixture_pack(admin, monkeypatch)
        snapshot['id'] = 'e' * 64
        assert apply(admin, sid)['state'] == 'ok'
    else:
        sid = create(admin)
        mail_on(admin, public_url=PUBLIC + '/')
        _, client = player(admin, sid, email='josh@example.com')
        if kind == 'friend':
            player(admin, sid, name='Sam', mc='SamMC', username='sam')
            assert client.post('/api/play/watch', json={'kind': 'friend', 'target': 'SamMC'}).status_code == 200
            settings = ServerSettings.model_validate(admin.c.get(f'/api/servers/{sid}').json()['settings'])
            admin.app.state.monitor.on_joined(sid, settings, ['SamMC'])
        elif kind == 'online':
            assert client.post('/api/play/watch', json={'kind': 'online', 'target': sid}).status_code == 200
            settings = ServerSettings.model_validate(admin.c.get(f'/api/servers/{sid}').json()['settings'])
            admin.app.state.monitor.on_online(sid, settings)
        elif kind in ('news', 'event'):
            body = {'title': 'Come and play', 'body': 'An update', 'email': True}
            if kind == 'event':
                body['starts_at'] = 2000000000
            assert admin.c.post('/api/events', json=body).status_code == 200
        else:
            rid = client.post('/api/play/suggestions', json={'kind': 'server', 'title': 'Skyblock'}).json()['id']
            if kind == 'decision':
                response = admin.c.post(f'/api/suggestions/{rid}/decide', json={'state': 'planned', 'reason': 'Soon'})
            else:
                response = admin.c.post(f'/api/suggestions/{rid}/replies', json={'body': 'Which pack?'})
            assert response.status_code == 200
    finish_notifications()
    messages = [m for m in admin.mail.sent if m['to'] == ['josh@example.com']]
    assert len(messages) == 1
    message = messages[0]
    url = PUBLIC + '/play?alerts=1'
    assert f'Manage alerts: {url}' in message['text']
    assert 'Manage alerts</a>' in message['html']
    assert url in Links(message['html']).links
    # No recipient identifier or bearer token in the settings URL.
    assert client.get('/play?alerts=1').status_code == 200


def test_unconfigured_player_address_gives_instructions_not_a_relative_email_link(admin):
    sid = create(admin)
    mail_on(admin, public_url='')
    _, client = player(admin, sid, email='josh@example.com')
    assert client.post('/api/play/watch', json={'kind': 'online', 'target': sid}).status_code == 200
    settings = ServerSettings.model_validate(admin.c.get(f'/api/servers/{sid}').json()['settings'])
    admin.app.state.monitor.on_online(sid, settings)
    finish_notifications()
    message = admin.mail.sent[-1]
    assert 'Manage alerts in Account > Notifications' in message['text']
    assert 'Manage alerts in Account &gt; Notifications' in message['html']
    assert not any('alerts=1' in (url or '') for url in Links(message['html']).links)
