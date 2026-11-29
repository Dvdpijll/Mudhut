import hashlib
import io
import json
import tomllib
import zipfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from mudhut import cfmods, compose, custom_pack, mods, packs
from mudhut.models import ServerSettings, CustomMod
from test_api import create
from conftest import wait_job

DATA=b'the pinned jar contents'
SHA=hashlib.sha1(DATA).hexdigest()


def file(pid,fid,blocked=False,mc='1.21.1',kind='Forge',deps=(),release=1):
    return {'id':fid,'modId':pid,'fileName':f'mod-{pid}-{fid}.jar','displayName':str(fid),
            'gameVersions':[mc,kind],'releaseType':release,'isAvailable':True,'fileLength':len(DATA),
            'downloadUrl':None if blocked else f'https://edge.forgecdn.net/files/1/{fid}/mod.jar',
            'hashes':[{'algo':1,'value':SHA}], 'dependencies':[{'modId':d,'relationType':3} for d in deps]}


class FakeCF:
    def __init__(self):
        self.ps={111111:{'id':111111,'slug':'main-mod','name':'Main mod','allowModDistribution':True},
                 222222:{'id':222222,'slug':'required-mod','name':'Required mod','allowModDistribution':False}}
        self.fs={111111:[file(111111,1002,deps=[222222]),file(111111,1001),file(111111,1003,kind='Fabric'),file(111111,1004,release=2)],
                 222222:[file(222222,2001,blocked=True)]}
        self.calls=[]
    def __call__(self,path,key='fake-test-key',params=None):
        self.calls.append((path,params))
        if path=='/mods/search': return {'data':list(self.ps.values())}
        parts=path.split('/'); pid=int(parts[2])
        if len(parts)==3: return {'data':self.ps[pid]}
        if len(parts)==5: return {'data':next(f for f in self.fs[pid] if str(f['id'])==parts[4])}
        return {'data':self.fs[pid]}


@pytest.fixture
def cf(monkeypatch):
    fake=FakeCF(); monkeypatch.setattr(cfmods,'_get',fake)
    return fake


def test_search_and_filter(cf):
    hits=cfmods.search('main','1.21.1','FORGE','fake')
    assert hits[1]['blocked'] and cf.calls[0][1]['modLoaderType']==1 and cf.calls[0][1]['classId']==6
    files=cfmods.files('111111','1.21.1','FORGE','fake')
    assert [f['id'] for f in files]==[1002,1001,1004]
    item,deps=cfmods.resolve('111111','1.21.1','FORGE','fake')
    assert item.cf_file_id==1002 and deps==['222222']
    assert item.project_id=='cf-111111' and item.version_id=='cf-1002'


def test_pin_and_wrong_loader(cf):
    item,_=cfmods.resolve('111111','1.21.1','FORGE','fake','1001')
    assert item.cf_file_id==1001
    with pytest.raises(mods.ModError): cfmods.resolve('111111','1.21.1','FORGE','fake','1003')
    with pytest.raises(mods.ModError): cfmods.resolve('../bad','1.21.1','FORGE','fake')


def test_dependencies_blocked_remove_and_cycle(cf):
    items,names=cfmods.add([],'111111','1.21.1','FORGE','fake')
    assert len(items)==2 and items[1].required_by==['cf-111111'] and items[1].auto
    assert items[1].download_blocked and not items[1].url
    with pytest.raises(mods.ModError): mods.remove(items,'cf-222222')
    assert not mods.remove(items,'cf-111111')[0]
    cf.fs[222222][0]['dependencies']=[{'modId':111111,'relationType':3}]
    with pytest.raises(mods.ModError,match='cyclic'): cfmods.add([],'111111','1.21.1','FORGE','fake')


def test_blocked_project_overrides_url(cf):
    cf.ps[111111]['allowModDistribution']=False
    item,_=cfmods.resolve('111111','1.21.1','FORGE','fake')
    assert item.download_blocked and item.url==''


def test_namespaced_identity_and_url_validation(cf):
    item,_=cfmods.resolve('111111','1.21.1','FORGE','fake')
    d=item.model_dump(); d['url']='https://localhost/private.jar'
    with pytest.raises(ValidationError): CustomMod.model_validate(d)
    d=item.model_dump(); d['cf_file_id']=999
    with pytest.raises(ValidationError): CustomMod.model_validate(d)


def settings(tmp_path,items):
    return ServerSettings(name='CF Pack',subdomain='cf-pack',data_path=str(tmp_path),type='FORGE',version='1.21.1',
                          loader_version='52.0.1',pack_source='custom',custom_mods=items)


def test_compose_pins_only_server_downloadable(cf,tmp_path):
    items,_=cfmods.add([],'111111','1.21.1','FORGE','fake')
    s=settings(tmp_path,items)
    env=compose.render('test',s,rcon_password='x',network='test',domain='',eula=True,cf_api_key='fake$test')['services']['server']['environment']
    assert env['CURSEFORGE_FILES']=='111111:1002'
    assert env['CF_API_KEY']=='fake$$test'
    assert 'MODRINTH_PROJECTS' not in env
    assert env['CF_DOWNLOADS_REPO']=='/data/.mudhut/cf-downloads'
    s=s.model_copy(update={'custom_mods':[]})
    assert compose.render('test',s,rcon_password='x',network='test',domain='',eula=True)['services']['server']['environment']['CURSEFORGE_FILES']==''


def test_export_allowed_hashes_and_blocked_manual(cf,tmp_path,monkeypatch):
    items,_=cfmods.add([],'111111','1.21.1','FORGE','fake')
    s=settings(tmp_path,items)
    calls=[]
    class Response:
        status_code=200
        def __enter__(self): return self
        def __exit__(self,*a): pass
        def iter_content(self,size): yield DATA
    from mudhut import outbound
    monkeypatch.setattr(outbound,'get',lambda url,**kwargs:calls.append(url) or Response())
    identity=custom_pack.build(s,tmp_path/'snapshots')
    folder=tmp_path/'snapshots'/identity
    with zipfile.ZipFile(io.BytesIO((folder/custom_pack.mrpack_name(s)).read_bytes())) as z:
        files=json.loads(z.read('modrinth.index.json'))['files']
    assert len(files)==1 and files[0]['hashes']['sha512']==hashlib.sha512(DATA).hexdigest()
    assert len(calls)==1 # never fetch the blocked file
    manual=(folder/'manual-install.txt').read_text()
    assert '2001' in manual and 'NOT included' in manual
    pw=tomllib.loads((folder/'mods/cf-111111-main-mod.pw.toml').read_text())
    assert pw['update']['curseforge']=={'project-id':111111,'file-id':1002}
    assert not (folder/'mods/cf-222222-required-mod.pw.toml').exists()


def test_export_follows_forgecdn_redirect_but_only_to_curseforge(cf,tmp_path,monkeypatch):
    # 2026-11-07: edge.forgecdn.net now answers 302 -> mediafilez.forgecdn.net; Apply failed "download unavailable".
    items,_=cfmods.add([],'111111','1.21.1','FORGE','fake')
    s=settings(tmp_path,items)
    target={'host':'https://mediafilez.forgecdn.net/files/1/1002/mod.jar'}
    calls=[]
    class Response:
        def __init__(self,url):
            self.status_code=302 if 'edge.' in url else 200
            self.headers={'location':target['host']}
        def __enter__(self): return self
        def __exit__(self,*a): pass
        def close(self): pass
        def iter_content(self,size): yield DATA
    from mudhut import outbound
    monkeypatch.setattr(outbound,'get',lambda url,**kwargs:calls.append((url,kwargs['allow_redirects'])) or Response(url))
    custom_pack.build(s,tmp_path/'snapshots')
    assert [u for u,_ in calls]==[items[0].url,target['host']] and not any(r for _,r in calls)
    target['host']='https://evil.example/mod.jar'
    s=s.model_copy(update={'custom_mods':[m.model_copy(update={'sha512':''}) for m in s.custom_mods]})
    with pytest.raises(ValueError,match='untrusted'):
        custom_pack.build(s,tmp_path/'snapshots2')


def test_manual_server_fallback_and_cleanup(cf,tmp_path):
    item,_=cfmods.resolve('222222','1.21.1','FORGE','fake')
    s=settings(tmp_path,[item])
    with pytest.raises(ValueError,match='blocks third-party'): custom_pack.prepare_manual(s)
    repo=tmp_path/'.mudhut/cf-downloads'; repo.mkdir(parents=True)
    (repo/item.filename).write_bytes(b'wrong')
    with pytest.raises(ValueError,match='checksum'): custom_pack.prepare_manual(s)
    (repo/item.filename).write_bytes(DATA)
    custom_pack.prepare_manual(s)
    assert (tmp_path/'mods'/item.filename).read_bytes()==DATA
    other=tmp_path/'mods/hand-placed.jar'; other.write_bytes(b'keep')
    custom_pack.prepare_manual(s.model_copy(update={'custom_mods':[]}),s)
    assert other.exists() and not (tmp_path/'mods'/item.filename).exists()


def test_api_search_files_add_and_key_missing(admin,cf):
    sid=create(admin,pack_source='custom',type='FORGE',loader_version='52.0.1')
    c=admin.c
    hits=c.get(f'/api/servers/{sid}/pack/search',params={'q':'test','source':'curseforge'}).json()
    assert hits[0]['source']=='curseforge'
    files=c.get(f'/api/servers/{sid}/pack/curseforge/111111/files').json()
    assert files[0]['id']=='1002'
    r=c.post(f'/api/servers/{sid}/pack/mods',json={'source':'curseforge','project':'111111','file_id':'1002'})
    assert r.status_code==200,r.text
    assert len(r.json()['mods'])==2 and r.json()['manual'][0]['file_id']==2001
    assert c.get(f'/api/servers/{sid}/pack/search',params={'q':'test','source':'curseforge'}).json()[0]['added']
    assert c.post(f'/api/servers/{sid}/pack/mods',json={'source':'curseforge','project':'111111','file_id':'1001'}).status_code==409
    # Exercise real HTTP-wrapper missing-key handling without contacting CF.
    import mudhut.cfmods as mod
    monkey = pytest.MonkeyPatch()
    monkey.setattr(mod,'_get',lambda path,key,params=None:packs._cf_headers(key))
    try:
        assert c.get(f'/api/servers/{sid}/pack/search',params={'q':'test','source':'curseforge'}).status_code==502
    finally: monkey.undo()


def test_apply_blocked_requires_exact_file_and_publishes_manual(admin,cf):
    item,_=cfmods.resolve('222222','1.21.1','FORGE','fake')
    sid=create(admin,pack_source='custom',type='FORGE',loader_version='52.0.1',custom_mods=[item.model_dump()])
    job=wait_job(admin.c,admin.c.post(f'/api/servers/{sid}/apply').json()['id'])
    assert job['state']=='failed' and 'blocks third-party' in job['message']
    repo=admin.root/'survival'/'.mudhut/cf-downloads'; repo.mkdir(parents=True)
    (repo/item.filename).write_bytes(DATA)
    admin.app.state.db.set_meta('public_url','https://play.example.com')
    job=wait_job(admin.c,admin.c.post(f'/api/servers/{sid}/apply').json()['id'])
    assert job['state']=='ok',job
    view=admin.c.get(f'/api/servers/{sid}/pack').json()
    assert view['join']['manual'].endswith('/manual-install.txt')
    assert (admin.root/'survival'/'mods'/item.filename).read_bytes()==DATA


def test_update_rebuilds_dependency_graph(cf):
    items,_=cfmods.add([],'111111','1.21.1','FORGE','fake')
    cf.fs[111111].append(file(111111,1005))
    updated,report=cfmods.update_all(items,'1.21.1','FORGE','fake')
    assert len(updated)==1 and updated[0].cf_file_id==1005
    assert report[0]['to']=='1005'


def test_shared_game_versions_and_policy_change(admin,cf):
    cf.fs[111111][0]['gameVersions'].append('1.21.2')
    sid=create(admin,pack_source='custom',type='FORGE',loader_version='52.0.1')
    r=admin.c.post(f'/api/servers/{sid}/pack/mods',json={'source':'curseforge','project':'111111'})
    assert r.status_code==200 and '1.21.2' in r.json()['mods'][0]['game_versions']
    cf.ps[111111]['allowModDistribution']=False
    r=admin.c.post(f'/api/servers/{sid}/pack/update')
    assert r.status_code==200,r.text
    assert r.json()['mods'][0]['download_blocked']
    assert admin.c.get(f'/api/servers/{sid}/pack').json()['mods'][0]['download_blocked']


def test_old_untagged_curseforge_files_count_as_forge_before_1_14():
    """Most 1.12.2 files on CurseForge list only '1.12.2' - loaders weren't tagged yet, and Forge was the only one.
    Adopting ABOE's folder flagged 33 of them (Thermal, Baubles, AE2...) as not matching."""
    untagged = {'gameVersions': ['1.12.2'], 'isAvailable': True}
    assert cfmods.compatible(untagged, '1.12.2', 'FORGE')
    assert cfmods.compatible({'gameVersions': ['1.7.10']}, '1.7.10', 'FORGE')
    # only Forge, only before Fabric existed, and a file that names another loader is still that loader's
    assert not cfmods.compatible(untagged, '1.12.2', 'FABRIC')
    assert not cfmods.compatible({'gameVersions': ['1.20.1']}, '1.20.1', 'FORGE')
    assert not cfmods.compatible({'gameVersions': ['1.12.2', 'LiteLoader']}, '1.12.2', 'FORGE')
    assert not cfmods.compatible({'gameVersions': ['1.13.2', 'Rift']}, '1.13.2', 'FORGE')
    assert not cfmods.compatible({'gameVersions': ['1.12.1']}, '1.12.2', 'FORGE')        # still the right Minecraft version
    assert not cfmods.compatible({'gameVersions': ['1.12.2'], 'isAvailable': False}, '1.12.2', 'FORGE')
    assert cfmods.compatible({'gameVersions': ['1.12.2', 'Forge']}, '1.12.2', 'FORGE')   # tagged files unchanged


def test_old_untagged_files_are_recorded_as_forge_and_pass_the_pack_check():
    """Adopting ABOE: 33 untagged 1.12.2 files then failed Apply's check with 'pinned file is not for forge'."""
    old = {'gameVersions': ['1.12.2'], 'isAvailable': True}
    assert cfmods.file_loaders(old, '1.12.2', 'FORGE') == ['forge']
    assert cfmods.file_loaders(old, '1.12.2', 'FABRIC') == []
    assert cfmods.file_loaders({'gameVersions': ['1.20.1']}, '1.20.1', 'FORGE') == []
    assert cfmods.file_loaders({'gameVersions': ['1.12.2', 'Forge']}, '1.12.2', 'FORGE') == ['forge']
    # a pack saved before the fix holds untagged entries: still fine on a pre-1.14 Forge server, not on newer ones
    m = CustomMod(source='curseforge', project_id='cf-1', version_id='cf-2', cf_project_id=1, cf_file_id=2, slug='old',
                  title='Old', filename='old.jar', url='https://edge.forgecdn.net/files/0/2/old.jar', sha1='a' * 40,
                  manual_url='https://www.curseforge.com/minecraft/mc-mods/old/files/2', game_versions=['1.12.2'], loaders=[])
    assert not [p for p in mods.problems([m], '1.12.2', 'FORGE') if 'pinned file' in p['problem']]
    assert [p for p in mods.problems([m.model_copy(update={'game_versions': ['1.20.1']})], '1.20.1', 'FORGE') if 'pinned file' in p['problem']]
