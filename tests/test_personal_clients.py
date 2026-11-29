"""Client extras outside custom packs; required packs and server settings stay intact."""
import hashlib
import io
import json
import zipfile

import pytest

from mudhut import personal, personal_clients
from mudhut.extras import Extra, ExtraFile, ExtraError
from mudhut.models import ServerSettings
from personal_helpers import pm, add_own, switch  # noqa: F401
from test_api import create
from test_community import player
from test_custom_pack import MC


def settings(**kwargs):
    return ServerSettings(name='Test', subdomain='test', data_path='/data/test', version=MC, **kwargs)


@pytest.mark.parametrize('kind', ['VANILLA', 'PAPER'])
def test_plain_worlds_use_a_client_loader_not_server_plugins(kind):
    live = settings(type=kind)
    client = personal_clients.context(live)
    assert client.type == 'FABRIC'
    assert live.type == kind
    assert personal_clients.context(live, 'FORGE').type == 'FORGE'


def test_modded_worlds_keep_their_actual_loader():
    live = settings(type='FORGE', loader_version='47.4.10')
    assert personal_clients.context(live).type == 'FORGE'
    with pytest.raises(ExtraError):
        personal_clients.context(live, 'FABRIC')


def test_floating_version_is_read_from_world_not_current_upstream(monkeypatch):
    live = settings().model_copy(update={'version': 'LATEST'})
    monkeypatch.setattr(personal_clients.importer, 'inspect', lambda _: {'world_version': '1.20.1'})
    assert personal_clients.context(live).version == '1.20.1'
    monkeypatch.setattr(personal_clients.importer, 'inspect', lambda _: {'world_version': None})
    with pytest.raises(ExtraError, match='version'):
        personal_clients.context(live)


def test_floating_version_can_use_the_actual_minecraft_startup_marker(tmp_path, monkeypatch):
    monkeypatch.setattr(personal_clients.importer, 'inspect', lambda _: {'world_version': None})
    (tmp_path / 'logs').mkdir()
    log = tmp_path / 'logs/latest.log'
    log.write_text('[16:28:18] [Server thread/INFO]: Starting minecraft server version 1.21.10\n')
    live = settings().model_copy(update={'version':'LATEST','data_path':str(tmp_path)})
    assert personal_clients.context(live).version == '1.21.10'
    log.write_text('[16:28:18] [Server thread/INFO]: <Player> Starting minecraft server version 99.99\n')
    with pytest.raises(ExtraError):
        personal_clients.context(live)


def item(data=b'correct payload'):
    return Extra(id='AAAAAA', kind='mod', slug='client', title='Client', files=[ExtraFile(
        path='mods/client.jar', url='https://cdn.modrinth.com/data/AAAAAA/client.jar', size=len(data),
        sha1=hashlib.sha1(data).hexdigest(), sha512=hashlib.sha512(data).hexdigest())])


class Download:
    def __init__(self, data=b'correct payload', status=200):
        self.data, self.status_code = data, status
    def iter_content(self, chunk_size):
        yield self.data
    def close(self):
        pass


def test_extras_zip_contains_verified_client_files_and_instructions_only(tmp_path):
    calls = []
    def get(url, **kwargs):
        calls.append(kwargs)
        return Download()
    path = personal_clients.build_zip([item()], tmp_path, 250, get=get)
    with zipfile.ZipFile(path) as archive:
        assert set(archive.namelist()) == {'mods/client.jar', 'README.txt'}
        assert archive.read('mods/client.jar') == b'correct payload'
        assert b'existing' in archive.read('README.txt').lower()
        assert 'modrinth.index.json' not in archive.namelist()
    assert calls[0]['allow_redirects'] is False


@pytest.mark.parametrize('response', [Download(b'wrong payload'), Download(status=302)])
def test_corrupt_or_redirected_download_leaves_no_zip(tmp_path, response):
    with pytest.raises(ExtraError):
        personal_clients.build_zip([item()], tmp_path, 250, get=lambda *a, **k: response)
    assert list(tmp_path.iterdir()) == []


def test_untrusted_stored_url_is_not_requested(tmp_path):
    bad = item().model_copy(update={'files': [item().files[0].model_copy(update={'url': 'https://evil.example/mod.jar'})]})
    def forbidden(*args, **kwargs):
        pytest.fail('untrusted address was contacted')
    with pytest.raises(ExtraError):
        personal_clients.build_zip([bad], tmp_path, 250, get=forbidden)


def test_actual_download_size_is_bounded_and_duplicate_paths_cannot_hide_conflicts(tmp_path):
    with pytest.raises(ExtraError):
        personal_clients.build_zip([item().model_copy(update={'files': [item().files[0].model_copy(update={'size': 1})]})],
                                   tmp_path, 250, get=lambda *a, **k: Download())
    different = item(b'different payload')
    with pytest.raises(ExtraError):
        personal_clients.build_zip([item(), different], tmp_path, 250, get=lambda *a, **k: Download())
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('path', ['mods/..', '../client.jar', '/mods/client.jar', 'mods/../client.jar', 'mods\\client.jar'])
def test_zip_rejects_traversing_paths_before_contacting_network(tmp_path, path):
    bad = item().model_copy(update={'files': [item().files[0].model_copy(update={'path': path})]})
    with pytest.raises(ExtraError):
        personal_clients.build_zip([bad], tmp_path, 250, get=lambda *a, **k: pytest.fail('unsafe path reached network'))


def test_stalled_download_has_a_total_time_limit(tmp_path, monkeypatch):
    ticks = iter([0, 0, 71])
    monkeypatch.setattr(personal_clients, 'clock', lambda: next(ticks))
    with pytest.raises(ExtraError, match='too long'):
        personal_clients.build_zip([item()], tmp_path, 250, get=lambda *a, **k: Download())
    assert list(tmp_path.iterdir()) == []


def plain_world(admin, pm, kind='VANILLA', pack='none'):
    sid = create(admin, 'plain', type=kind, version=MC)
    db = admin.app.state.db
    raw = json.loads(db.one('SELECT settings FROM servers WHERE id=?', (sid,))['settings'])
    raw.update(pack_source=pack, player_extras=True)
    if pack == 'curseforge':
        raw.update(cf_slug='some-pack', cf_file_id='12345')
    if pack == 'modrinth':
        raw.update(modrinth_project='PPPPPP', modrinth_version='PACKV001')
    if pack == 'packwiz':
        raw.update(pack_url='https://packs.example/pack.toml')
    db.x('UPDATE servers SET settings=?,applied=? WHERE id=?', (json.dumps(raw), json.dumps(raw), sid))
    pid, client = player(admin, sid)
    return sid, pid, client


@pytest.mark.parametrize('kind,pack', [('VANILLA','none'), ('PAPER','none'), ('FABRIC','none'),
    ('FORGE','none'), ('FORGE','curseforge'), ('FABRIC','modrinth'), ('FORGE','packwiz')])
def test_personal_extras_are_available_without_a_custom_pack(admin, pm, kind, pack, monkeypatch):
    from mudhut import packs
    monkeypatch.setattr(packs, 'modrinth_mrpack_url', lambda _: 'https://cdn.modrinth.com/data/PPPPPP/base.mrpack')
    sid, pid, client = plain_world(admin, pm, kind, pack)
    result = client.get(f'/api/play/{sid}/mine')
    assert result.status_code == 200, result.text
    assert result.json()['client']['download'] == 'zip'
    assert result.json()['client']['auto_update'] is False
    state = client.get('/api/play/state').json()['servers'][0]
    assert state['personal_extras'] is True


def test_vanilla_client_mods_and_shaders_are_saved_without_changing_server(admin, pm):
    sid, pid, client = plain_world(admin, pm)
    before = dict(admin.app.state.db.one('SELECT settings,applied FROM servers WHERE id=?', (sid,)))
    assert add_own(client, sid, 'CCCCCC').status_code == 200
    assert add_own(client, sid, 'SSSSSS', 'shader').status_code == 200
    assert dict(admin.app.state.db.one('SELECT settings,applied FROM servers WHERE id=?', (sid,))) == before
    assert add_own(client, sid, 'SRVREQ').status_code == 400
    assert client.post(f'/api/play/{sid}/mine/link').status_code == 409
    assert client.get(f'/api/play/{sid}/mine.mrpack').status_code == 409


def test_client_loader_choice_is_per_account_and_not_a_saved_tick(admin, pm):
    sid, pid, client = plain_world(admin, pm)
    _, other = player(admin, sid, name='Other', mc='OtherMC', username='other')
    assert client.put(f'/api/play/{sid}/mine/client', json={'loader': 'FORGE'}).status_code == 200
    assert client.get(f'/api/play/{sid}/mine').json()['client']['loader'] == 'FORGE'
    assert other.get(f'/api/play/{sid}/mine').json()['client']['loader'] == 'FABRIC'
    assert client.get(f'/api/play/{sid}/mine').json()['ticks_saved'] is False
    assert client.put(f'/api/play/{sid}/mine/client', json={'loader': 'PAPER'}).status_code == 422


def test_zip_route_checks_access_and_cleans_up_after_send(admin, pm, monkeypatch):
    sid, pid, client = plain_world(admin, pm)
    for values in pm.versions.values():
        for version in values:
            for file in version['files']:
                file['size'] = len(file['filename'].encode())
    assert add_own(client, sid, 'SSSSSS', 'shader').status_code == 200
    monkeypatch.setattr(personal_clients.requests, 'get', lambda url, **kw: Download(url.rsplit('/',1)[-1].encode()))
    response = client.get(f'/api/play/{sid}/mine.zip')
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert 'shaderpacks/ssssss-3.zip' in archive.namelist()
    assert 'private' in response.headers['cache-control']
    _, outsider = player(admin, None, name='Outside', mc='OutsideMC', username='outside')
    assert outsider.get(f'/api/play/{sid}/mine.zip').status_code == 404
    switch(admin, sid, False)
    assert client.get(f'/api/play/{sid}/mine.zip').status_code == 403


def test_client_extras_ui_smoke():
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is not available')
    subprocess.run([node, str(Path(__file__).with_name('client_extras_ui_smoke.cjs'))], check=True)
