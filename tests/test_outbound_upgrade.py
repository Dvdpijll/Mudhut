"""Actionable LAN-policy errors and a private one-time upgrade review."""
import json

import pytest
from fastapi.testclient import TestClient

from mudhut import ai, outbound, push
from mudhut.main import create_app
from test_staff import make_staff


@pytest.mark.parametrize('url',['http://192.168.1.50:11434/api/chat','https://10.20.30.40/topic-secret?token=hidden'])
def test_blocked_origin_names_exact_environment_setting_without_secrets(monkeypatch,url):
    monkeypatch.delenv('MUDHUT_OUTBOUND_ALLOWLIST',raising=False)
    with pytest.raises(outbound.PolicyError) as error:outbound.target(url)
    text=str(error.value)
    assert '192.168.1.50:11434' in text or 'https://10.20.30.40' in text
    assert 'MUDHUT_OUTBOUND_ALLOWLIST' in text
    assert 'topic-secret' not in text and 'hidden' not in text and '/api/chat' not in text


@pytest.mark.parametrize('service',['ai','webhook'])
def test_dns_private_policy_error_survives_integration_wrapper(monkeypatch,service):
    monkeypatch.delenv('MUDHUT_OUTBOUND_ALLOWLIST',raising=False)
    def refused(*args,**kwargs):
        return outbound.target('https://lan-service.example/private-token',resolve=lambda *a,**k:[(2,1,6,'',('10.20.30.40',443))])
    with pytest.raises((ai.AIError,push.PushError)) as error:
        if service=='ai':ai.models('https://lan-service.example',get=refused)
        else:push.send('https://lan-service.example/private-token','json','title','body',post=refused)
    assert 'MUDHUT_OUTBOUND_ALLOWLIST' in str(error.value)
    assert 'https://lan-service.example' in str(error.value)
    assert 'private-token' not in str(error.value)


def test_existing_install_gets_one_admin_notice_and_never_auto_allows(admin,monkeypatch):
    monkeypatch.delenv('MUDHUT_OUTBOUND_ALLOWLIST',raising=False)
    db=admin.app.state.db
    db.x("DELETE FROM meta WHERE key IN ('outbound_policy_reviewed','outbound_policy_notice')")
    for key,value in {'ai_url':'http://192.168.1.50:11434','push_url':'http://10.0.0.50:8080/SECRET-topic',
                      'activity_url':'https://10.0.0.60/SECRET-webhook'}.items():db.set_meta(key,value)
    restarted=create_app(admin.cfg,docker=admin.dk,rcon_cmd=admin.rcon)
    client=TestClient(restarted,headers={'X-Mudhut':'1'});client.cookies.update(admin.c.cookies)
    notice=client.get('/api/state').json()['outbound_upgrade_notice']
    assert len(notice['items'])==3
    assert {x['origin'] for x in notice['items']}=={'http://192.168.1.50:11434','http://10.0.0.50:8080','https://10.0.0.60'}
    assert 'MUDHUT_OUTBOUND_ALLOWLIST' in notice['guidance'] and 'SECRET' not in json.dumps(notice)
    assert all(outbound._origin(item['origin']) not in outbound._allowlist() for item in notice['items'])
    assert TestClient(restarted).get('/api/state').json()['outbound_upgrade_notice'] is None
    moderator=make_staff(admin,'reviewmod',servers=[],all_servers=True)
    assert moderator.get('/api/state').json()['outbound_upgrade_notice'] is None
    assert moderator.post('/api/outbound-policy/notice/dismiss').status_code==403
    assert client.post('/api/outbound-policy/notice/dismiss').status_code==200
    again=create_app(admin.cfg,docker=admin.dk,rcon_cmd=admin.rcon)
    next_client=TestClient(again);next_client.cookies.update(client.cookies)
    assert next_client.get('/api/state').json()['outbound_upgrade_notice'] is None


def test_allowlist_already_configured_is_not_an_upgrade_problem(admin,monkeypatch):
    db=admin.app.state.db
    db.x("DELETE FROM meta WHERE key='outbound_policy_reviewed'")
    db.set_meta('ai_url','http://192.168.1.50:11434')
    monkeypatch.setenv('MUDHUT_OUTBOUND_ALLOWLIST','http://192.168.1.50:11434')
    app=create_app(admin.cfg,docker=admin.dk,rcon_cmd=admin.rcon)
    client=TestClient(app);client.cookies.update(admin.c.cookies)
    assert client.get('/api/state').json()['outbound_upgrade_notice'] is None


def test_installer_update_prints_explicit_allowlist_and_compose_mapping_guidance():
    from test_release_install import installer
    text=installer().UPDATE_POLICY_GUIDANCE
    assert 'MUDHUT_OUTBOUND_ALLOWLIST' in text and '.env alone' in text
    assert 'Compose' in text and 'Ollama' in text and 'ntfy' in text
