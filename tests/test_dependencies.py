import hashlib
import io
import json
import threading
import zipfile
from pathlib import Path

import pytest

from conftest import wait_job
from test_api import create
from mudhut import dependencies as dep, mods, startup


def jar(mid, version, extra='', name='META-INF/mods.toml'):
    output = io.BytesIO()
    text = f'[[mods]]\nmodId="{mid}"\nversion="{version}"\n' + extra
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, text)
    return output.getvalue()


class Repository:
    def __init__(self):
        self.projects = {
            'JEI00000':dict(id='JEI00000',slug='jei',title='JEI',project_type='mod'),
            'POLY0000':dict(id='POLY0000',slug='polymorph',title='Polymorph',project_type='mod')}
        self.raw = {}
        self.versions = {'JEI00000':[
            self.version('JEI00000','JEInew00','15.57.0.207','beta',jar('jei','15.57.0.207')),
            self.version('JEI00000','JEIold00','15.56.0.205','release',jar('jei','15.56.0.205'))],
            'POLY0000':[self.version('POLY0000','POLYver0','0.49.11+1.20.1','release',
                jar('polymorph','0.49.11+1.20.1',
                    '[[dependencies.polymorph]]\nmodId="jei"\nmandatory=false\nversionRange="[15.57.0.207,)"\n'))]}

    def version(self,pid,vid,number,channel,raw,deps=()):
        self.raw[vid] = raw
        return dict(id=vid,project_id=pid,version_number=number,version_type=channel,
            game_versions=['1.20.1'],loaders=['forge'],dependencies=list(deps),
            files=[dict(primary=True,filename=vid+'.jar',size=len(raw),
                        url='https://cdn.modrinth.com/data/'+pid+'/'+vid+'.jar',
                        hashes={'sha512':hashlib.sha512(raw).hexdigest(),'sha1':hashlib.sha1(raw).hexdigest()})])

    def __call__(self,path,params=None):
        if path.startswith('/version/'):
            return next(v for vs in self.versions.values() for v in vs if v['id']==path.split('/')[-1])
        pid=path.split('/')[2]
        proj=next((p for p in self.projects.values() if pid in (p['id'],p['slug'])),None)
        if not proj:
            raise mods.ModError('not found')
        return self.versions[proj['id']] if path.endswith('/version') else proj

    def fetch(self,mod,limit):
        return self.raw[mod.version_id]


def resolved(repo):
    items,_=mods.add([], 'jei','1.20.1','FORGE',get=repo)
    items,_=mods.add(items,'polymorph','1.20.1','FORGE',get=repo)
    assert items[0].version_number=='15.56.0.205'  # reproduce the release-first bug
    return items


def reconcile(items,repo,tmp_path):
    return mods.reconcile(items,'1.20.1','FORGE',cache=tmp_path,download=True,fetch=repo.fetch,get=repo)


def test_exact_jei_polymorph_jar_regression(tmp_path):
    repo=Repository();out=reconcile(resolved(repo),repo,tmp_path)
    assert next(m for m in out if m.slug=='jei').version_number=='15.57.0.207'
    assert not mods.problems(out,'1.20.1','FORGE')
    poly=next(m for m in out if m.slug=='polymorph')
    assert poly.ranges[0]['required'] is False  # optional dependency, installed JEI still constrained


def test_many_rejected_releases_do_not_hide_compatible_beta(tmp_path):
    repo=Repository();items=resolved(repo)
    old=repo.versions['JEI00000'][-1]
    repo.versions['JEI00000']=[old]*100 + [repo.versions['JEI00000'][0]]
    out=reconcile(items,repo,tmp_path)
    assert out[0].version_number=='15.57.0.207'


def test_uninspected_candidate_cannot_make_a_conflict_disappear(tmp_path):
    repo=Repository();items=resolved(repo)
    cache=dep.JarCache(tmp_path,download=True,
        fetch=lambda m,n:None if m.version_id=='JEInew00' else repo.raw[m.version_id],loader='FORGE')
    out=dep.reconcile(items,'1.20.1','FORGE',cache=cache,get=repo,resolve=mods.resolve,add=mods.add)
    assert out[0].version_id=='JEIold00' and dep.problems(out)


def test_publisher_minecraft_prefix_is_not_the_internal_mod_version(tmp_path):
    repo=Repository();repo.projects['CORE0000']=dict(id='CORE0000',slug='sophisticated-core',title='Core',project_type='mod')
    old=repo.version('CORE0000','COREold0','1.20.1-1.3.0','release',jar('sophisticatedcore','1.3.0'))
    new=repo.version('CORE0000','COREnew0','1.20.1-1.5.12.2412','beta',jar('sophisticatedcore','1.5.12.2412'))
    repo.versions['CORE0000']=[new,old]
    poly=repo.version('POLY0000','POLYver0','0.49.11','release',jar('polymorph','0.49.11',
        '[[dependencies.polymorph]]\nmodId="sophisticatedcore"\nversionRange="[1.5.10.+,)"\n'))
    repo.versions['POLY0000']=[poly]
    items,_=mods.add([],'sophisticated-core','1.20.1','FORGE',get=repo)
    items,_=mods.add(items,'polymorph','1.20.1','FORGE',get=repo)
    out=reconcile(items,repo,tmp_path)
    assert out[0].version_id=='COREnew0' and not dep.problems(out)


def test_prefer_compatible_release_over_newer_beta_and_intersect_ranges(tmp_path):
    repo=Repository()
    repo.versions['JEI00000'].insert(0,repo.version('JEI00000','JEIrel00','15.58.0.0','release',jar('jei','15.58.0.0')))
    repo.versions['JEI00000'].insert(0,repo.version('JEI00000','JEIhigh0','15.60.0.0','release',jar('jei','15.60.0.0')))
    repo.versions['POLY0000'][0]=repo.version('POLY0000','POLYver0','0.49.11+1.20.1','release',
        jar('polymorph','0.49.11+1.20.1',
            '[[dependencies.polymorph]]\nmodId="jei"\nversionRange="[15.57.0.207,)"\n'
            '[[dependencies.polymorph]]\nmodId="jei"\nversionRange="(,15.59)"\n'))
    items=[mods.resolve('jei','1.20.1','FORGE',get=repo)[0],
           mods.resolve('polymorph','1.20.1','FORGE',get=repo)[0]]
    # Force old selection, then require an upper bound too.
    items[0]=mods.resolve('jei','1.20.1','FORGE',get=lambda path,params=None:
        [repo.versions['JEI00000'][-1]] if path.endswith('/version') else repo(path,params))[0]
    # Hydrating the selected jar supplies the actual minimum; the chosen release satisfies it.
    out=reconcile(items,repo,tmp_path)
    assert out[0].version_number=='15.58.0.0' and not mods.problems(out,'1.20.1','FORGE')


def test_required_modrinth_version_only_pin(tmp_path):
    repo=Repository();poly=repo.versions['POLY0000'][0]
    poly['dependencies']=[dict(project_id=None,version_id='JEInew00',dependency_type='required')]
    items,_=mods.add([],'polymorph','1.20.1','FORGE',get=repo)
    out=reconcile(items,repo,tmp_path)
    assert next(m for m in out if m.slug=='jei').version_id=='JEInew00'
    assert not mods.problems(out,'1.20.1','FORGE')


def test_pin_to_another_loaders_file_is_dropped_but_the_project_stays_required(tmp_path):
    """Fossils and Archeology's Forge file pins More Hitboxes' FABRIC build (Foundry, 2026-11-07): a pin that can
    never fit this server must not make every Apply need "dependency override"."""
    repo=Repository();poly=repo.versions['POLY0000'][0]
    fabric=repo.version('JEI00000','JEIfab00','15.50.0.100+fabric','release',jar('jei','15.50.0.100'))  # older: the fake repo ignores the loader filter
    fabric['loaders']=['fabric']
    repo.versions['JEI00000'].append(fabric)
    poly['dependencies']=[dict(project_id='JEI00000',version_id='JEIfab00',dependency_type='required')]
    items,_=mods.add([],'polymorph','1.20.1','FORGE',get=repo)
    out=reconcile(items,repo,tmp_path)
    jei=next(m for m in out if m.slug=='jei')
    assert jei.loaders==['forge'] and not mods.problems(out,'1.20.1','FORGE')
    # a pin that does fit this server is still honoured exactly
    poly['dependencies']=[dict(project_id='JEI00000',version_id='JEInew00',dependency_type='required')]
    items,_=mods.add([],'polymorph','1.20.1','FORGE',get=repo)
    assert next(m for m in reconcile(items,repo,tmp_path) if m.slug=='jei').version_id=='JEInew00'


@pytest.mark.parametrize('ver,expr,style,ok',[
    ('15.56.0.205','[15.57.0.207,)','maven',False),
    ('15.57.0.207','[15.57.0.207,)','maven',True),
    ('2.0','[1,2)','maven',False), ('2.0','[2]','maven',True),
    ('3.2','[1,2),[3,4)','maven',True),
    ('1.20.1-2.1.45','[1.20.1-2.1.45,1.21-2.2.0)','maven',True),
    ('1.21-2.2.0','[1.20.1-2.1.45,1.21-2.2.0)','maven',False),
    ('1.20.1-85-forge','[1.20.1-83,)','maven',True),
    ('3.3.1-build-0','[3.3.1,)','maven',True),
    ('1.20.1','>=1.20 <=1.20.1','maven',True),
    ('1.19','>=1.20 <=1.20.1','maven',True),  # Maven recommendation, no hard bound
    ('47.4.10','>=47.1.100','maven',True),
    ('1.0.0-dev','>=1.0.0','fabric',False),
    ('1.21.10','>=1.21.10- <1.21.11-','fabric',True),
    ('1.21.11','>=1.21.10- <1.21.11-','fabric',False), ('1.21.9','>=1.21.10- <1.21.11-','fabric',False),
    ('1.21.11-alpha.1','<1.21.11-','fabric',False), ('1.21.10-rc.1','>=1.21.10-','fabric',True),
    ('1.20.1','>=1.20 <1.21','fabric',True),
    ('0.2.9','^0.2.3','fabric',True), ('0.3.0','^0.2.3','fabric',False),
    ('1.20.1','1.20.x','fabric',True), ('1.21.1',['1.20.x','1.21.x'],'fabric',True),
    ('1.4.0','~1.3.2','fabric',False),
    ('26.2','~26.2-','fabric',True), ('26.2.1','~26.2-','fabric',True), ('26.3','~26.2-','fabric',False),
    ('26.3-snapshot-1','~26.2-','fabric',False), ('26.1.2','~26.2-','fabric',False),
])
def test_range_semantics(ver,expr,style,ok):
    assert dep.matches(ver,expr,style) is ok


@pytest.mark.parametrize('lower,higher',[
    ('1.0-1','1.0.1'), ('1-foo2','1-foo10'), ('1.foo','1-1'),
    ('1-1','1.1'), ('1-snapshot','1'), ('1','1-sp'),
    ('1-sp-1','1-ga-1'), ('1.20.1-83','1.20.1-85-forge'),
])
def test_maven_separator_and_qualifier_order(lower,higher):
    assert dep.compare(lower,higher)<0 and dep.compare(higher,lower)>0


@pytest.mark.parametrize('left,right',[
    ('1.ga','1'), ('1-ga','1-0'), ('1_0','1.0'), ('1-a1','1-alpha-1'),
    ('1.0-alpha1','1.0-ALPHA1'), ('1.0.0-foo.0.0','1-foo'),
])
def test_maven_nulls_and_aliases(left,right):
    assert dep.compare(left,right)==0


def test_fabric_and_neoforge_metadata_no_extraction(tmp_path):
    data=io.BytesIO()
    with zipfile.ZipFile(data,'w') as z:
        z.writestr('fabric.mod.json',json.dumps({'id':'sample','version':'1.0','depends':{'jei':['>=15.57','16.x']}}))
        z.writestr('../../do-not-extract.py','raise RuntimeError("executed")')
    meta=dep.inspect_jar(data.getvalue(),'1.0')
    assert meta['ranges'][0]['style']=='fabric'
    assert not (tmp_path/'do-not-extract.py').exists()
    neo=dep.inspect_jar(jar('sample','1.0','[[dependencies.sample]]\nmodId="jei"\ntype="required"\nversionRange="[15,)"\n',
                            'META-INF/neoforge.mods.toml'),'1.0')
    assert neo['ranges'][0]['required'] is True


def test_only_selected_loader_metadata_is_used():
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w') as z:
        z.writestr('META-INF/mods.toml','[[mods]]\nmodId="core"\nversion="1.3"\n')
        z.writestr('META-INF/neoforge.mods.toml','[[mods]]\nmodId="core"\nversion="1.5"\n')
        z.writestr('fabric.mod.json',json.dumps({'id':'core','version':'2.0'}))
        z.writestr('META-INF/MANIFEST.MF','x'*(dep.MAX_METADATA+1))
    assert dep.inspect_jar(output.getvalue(),'fallback','FORGE')['provided']['core']=='1.3'
    assert dep.inspect_jar(output.getvalue(),'fallback','NEOFORGE')['provided']['core']=='1.5'
    assert dep.inspect_jar(output.getvalue(),'fallback','FABRIC')['provided']['core']=='2.0'


def test_metadata_and_hash_limits(tmp_path):
    data=io.BytesIO()
    with zipfile.ZipFile(data,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('META-INF/mods.toml','x'*(dep.MAX_METADATA+1))
    with pytest.raises(ValueError,match='metadata size'):
        dep.inspect_jar(data.getvalue(),'1.0')
    repo=Repository();mod=resolved(repo)[0]
    cache=dep.JarCache(tmp_path,download=True,fetch=lambda m,n:b'not the pinned file')
    checked=dep.hydrate(mod,cache)
    assert 'hash mismatch' in checked.dependency_notes[0]
    assert not list(tmp_path.glob('*.jar'))


def test_unsupported_metadata_is_not_redownloaded(tmp_path):
    repo=Repository();mod=resolved(repo)[0];raw=b'not a zip, but hash verified'
    mod=mod.model_copy(update={'size':len(raw),'sha512':hashlib.sha512(raw).hexdigest()})
    calls=[]
    for _ in range(2):
        cache=dep.JarCache(tmp_path,download=True,fetch=lambda m,n:(calls.append(m.version_id) or raw))
        assert dep.hydrate(mod,cache).dependency_notes
    assert len(calls)==1


def test_unsolved_problem_blocks_apply_and_explicit_override_is_audited(admin,monkeypatch):
    repo=Repository();repo.versions['JEI00000']=repo.versions['JEI00000'][1:]
    monkeypatch.setattr(mods,'_get',repo);admin.app.state.mod_download=repo.fetch
    sid=create(admin,type='FORGE',version='1.20.1',loader_version='47.4.10')
    settings=admin.c.get(f'/api/servers/{sid}').json()['settings']
    admin.c.put(f'/api/servers/{sid}',json={**settings,'pack_source':'custom'})
    for project in ['jei','polymorph']:
        r=admin.c.post(f'/api/servers/{sid}/pack/mods',json={'project':project});assert r.status_code==200,r.text
    bad=r.json()['problems'];assert '15.57.0.207 or newer' in bad[0]['problem']
    refused=wait_job(admin.c,admin.c.post(f'/api/servers/{sid}/apply').json()['id'])      # the job tries to repair it, then stops before starting anything
    assert refused['state']=='failed' and '15.57.0.207 or newer' in refused['message']
    job=wait_job(admin.c,admin.c.post(f'/api/servers/{sid}/apply?override_dependencies=true').json()['id'])
    assert job['state']=='ok',job
    assert any('override' in x['action'] for x in admin.c.get(f'/api/servers/{sid}/history').json())


def test_default_add_and_update_keep_fixed_jei_without_manual_pin(admin,monkeypatch):
    repo=Repository();monkeypatch.setattr(mods,'_get',repo);admin.app.state.mod_download=repo.fetch
    sid=create(admin,type='FORGE',version='1.20.1',loader_version='47.4.10')
    settings=admin.c.get(f'/api/servers/{sid}').json()['settings']
    admin.c.put(f'/api/servers/{sid}',json={**settings,'pack_source':'custom'})
    for name in ['jei','polymorph']:
        response=admin.c.post(f'/api/servers/{sid}/pack/mods',json={'project':name})
        assert response.status_code==200,response.text
    result=admin.c.post(f'/api/servers/{sid}/pack/update').json()
    assert next(m for m in result['mods'] if m['slug']=='jei')['version_number']=='15.57.0.207'
    assert not result['problems'] and not result['report']


def test_exit_zero_without_done_fails_and_links_crash(admin):
    sid=create(admin)
    original=admin.dk.apply
    def failed(path):
        original(path);admin.dk.state[sid]='exited';admin.dk.exit[sid]=(0,False)
        admin.dk.boot_text[sid]='[main/ERROR] Missing mandatory dependency JEI'
        folder=admin.root/'survival'/'crash-reports';folder.mkdir()
        (folder/'crash-test.txt').write_text('Loader failure')
    admin.dk.apply=failed
    j=wait_job(admin.c,admin.c.post(f'/api/servers/{sid}/apply').json()['id'])
    assert j['state']=='failed' and 'failed to start:' in j['message'] and 'JEI' in j['message']
    d=admin.c.get(f'/api/servers/{sid}').json();assert d['start_failure']['crash_url']
    assert admin.c.get(d['start_failure']['crash_url']).text=='Loader failure'
    admin.c.post('/api/logout');assert admin.c.get(d['start_failure']['crash_url']).status_code==401


def test_old_crash_is_not_linked_as_new_failure(admin):
    sid=create(admin);folder=admin.root/'survival'/'crash-reports';folder.mkdir()
    (folder/'old.txt').write_text('previous boot')
    original=admin.dk.apply
    def failed(path):
        original(path);admin.dk.state[sid]='exited';admin.dk.exit[sid]=(0,False);admin.dk.boot_text[sid]=''
    admin.dk.apply=failed
    assert wait_job(admin.c,admin.c.post(f'/api/servers/{sid}/apply').json()['id'])['state']=='failed'
    assert admin.c.get(f'/api/servers/{sid}').json()['start_failure']['crash_url'] is None


def test_wait_is_background_and_keeps_operation_lock(admin):
    sid=create(admin);entered=threading.Event();release=threading.Event()
    def logs(sid,since):
        entered.set();assert release.wait(5);return 'Done (1.2s)!'
    admin.dk.boot_logs=logs
    try:
        r=admin.c.post(f'/api/servers/{sid}/apply');assert r.status_code==200
        assert entered.wait(2)
        assert admin.c.post(f'/api/servers/{sid}/power/stop').status_code==409
    finally:
        release.set()
    assert wait_job(admin.c,r.json()['id'])['state']=='ok'


def test_old_boot_done_is_not_accepted():
    class Docker:
        def status(self,sid):return {'state':'running','started_at':'2026-10-18T00:00:00.900Z'}
        def boot_logs(self,sid,since):return '2026-10-18T00:00:00.100Z Done (1.0s)!'
    with pytest.raises(RuntimeError,match='no Done'):
        startup.wait_for_start(Docker(),'s',lambda x:None,timeout=0)


def test_nonfatal_error_before_done_is_not_a_failed_boot():
    class Docker:
        def status(self,sid):return {'state':'running'}
        def boot_logs(self,sid,since):return '[main/ERROR] Optional recipe failed\nDone (1.0s)!'
    startup.wait_for_start(Docker(),'s',lambda x:None,timeout=0)


def _mod(pid, meta, title):
    from mudhut.models import CustomMod
    return CustomMod(project_id=pid, slug=title.lower(), title=title, version_id=pid + 'ver', filename=title + '.jar',
                     sha1='a' * 40, sha512='b' * 128, url='https://cdn.modrinth.com/x.jar', **meta)


ULTIMINE = '[[dependencies.ultimine_rewind]]\nmodId="ftbultimine"\nmandatory=true\nversionRange="[2001.1.0,)"\n'


def test_jar_that_needs_a_mod_nobody_provides_is_a_blocking_problem():
    """Foundry crash-looped 212 times: Modrinth listed no dependency but the jar said ftbultimine was mandatory."""
    meta = dep.inspect_jar(jar('ultimine_rewind', '2.0.0', ULTIMINE), '2.0.0', 'FORGE')
    mod = _mod('ULTIMINE', meta, 'Ultimine')
    bad = dep.problems([mod], '1.20.1', 'FORGE')
    assert [b['missing_id'] for b in bad] == ['ftbultimine']
    assert 'not in the pack' in bad[0]['problem'] and '2001.1.0 or newer' in bad[0]['problem']
    ftb = _mod('FTBULTIM', dep.inspect_jar(jar('ftbultimine', '2001.1.0'), '2001.1.0', 'FORGE'), 'FTB')
    assert dep.problems([mod, ftb], '1.20.1', 'FORGE') == []


def test_missing_mod_check_skips_builtins_client_only_optional_bundled_and_fabric():
    extra = ('[[dependencies.m]]\nmodId="minecraft"\nmandatory=true\nversionRange="[1.20.1]"\n'
             '[[dependencies.m]]\nmodId="forge"\nmandatory=true\nversionRange="[47,)"\n'
             '[[dependencies.m]]\nmodId="clientonly"\nmandatory=true\nversionRange="*"\nside="CLIENT"\n'
             '[[dependencies.m]]\nmodId="nicetohave"\nmandatory=false\nversionRange="*"\n')
    mod = _mod('SAMPLE00', dep.inspect_jar(jar('m', '1', extra), '1', 'FORGE'), 'Sample')
    assert dep.problems([mod], '1.20.1', 'FORGE', '47.4.10') == []
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as z:
        z.writestr('META-INF/mods.toml', '[[mods]]\nmodId="m"\nversion="1"\n[[dependencies.m]]\nmodId="mixinlib"\nmandatory=true\nversionRange="*"\n')
        z.writestr('META-INF/jarjar/mixinlib-0.8.5.jar', b'x')
    packed = _mod('PACKED00', dep.inspect_jar(output.getvalue(), '1', 'FORGE'), 'Packed')
    assert dep.problems([packed], '1.20.1', 'FORGE') == []
    fab = _mod('FABRIC00', dep.inspect_jar(_fabric_jar(), '1', 'FABRIC'), 'Fab')
    assert dep.problems([fab], '1.20.1', 'FABRIC') == []


def _fabric_jar():
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as z:
        z.writestr('fabric.mod.json', json.dumps({'id': 'f', 'version': '1', 'depends': {'fabric-resource-loader-v0': '*'}}))
    return output.getvalue()


# ---- a server that runs fine must not be told its needs are unmet ------------------------------------------------
def jar_with(mid, nested=(), needs=(), name='META-INF/mods.toml'):
    """A Forge jar declaring `mid`, needing `needs`, with `nested` = [(file name, mod id)] packed inside (JarJar)."""
    output = io.BytesIO()
    text = f'[[mods]]\nmodId="{mid}"\nversion="1.0"\n'
    for need in needs:
        text += f'[[dependencies.{mid}]]\nmodId="{need}"\nmandatory=true\nversionRange="*"\n'
    with zipfile.ZipFile(output, 'w') as z:
        z.writestr(name, text)
        for file, inner_id in nested:
            z.writestr('META-INF/jarjar/' + file, jar(inner_id, '1.0'))
    return output.getvalue()


def test_a_mod_packed_inside_another_counts_by_its_real_id_not_its_file_name():
    """Create bundles Flywheel and Ponder; the inner file's name need not look like the mod id."""
    outer = jar_with('create', nested=[('inner-lib-3.2.jar', 'flywheel'), ('flywheel-forge-1.20.1-1.0.4.jar', 'ponder')], needs=['flywheel', 'ponder'])
    meta = dep.inspect_jar(outer, '1.0', 'FORGE')
    assert {'flywheel', 'ponder'} <= set(meta['bundled'])
    assert dep.problems([_mod('CREATE000', meta, 'Create')], '1.20.1', 'FORGE') == []


def test_a_hand_placed_jar_in_the_mods_folder_provides_what_the_pack_list_does_not_know(tmp_path):
    folder = tmp_path / 'mods'
    folder.mkdir()
    thermal = _mod('THERMAL00', dep.inspect_jar(jar_with('thermal_expansion', needs=['thermal']), '1.0', 'FORGE'), 'Thermal Expansion')
    assert [p['missing_id'] for p in dep.problems([thermal], '1.20.1', 'FORGE')] == ['thermal']        # the list alone cannot tell
    (folder / 'ThermalCore.jar').write_bytes(jar_with('thermal'))                                       # hand-placed, never in the pack
    assert dep.problems([thermal], '1.20.1', 'FORGE', local=folder) == []
    (folder / 'ThermalCore.jar').unlink()
    assert [p['missing_id'] for p in dep.problems([thermal], '1.20.1', 'FORGE', local=folder)] == ['thermal']   # gone: noticed again


def test_the_folder_scan_follows_changes_to_a_jar_and_survives_bad_ones(tmp_path):
    folder = tmp_path / 'mods'
    folder.mkdir()
    (folder / 'a.jar').write_bytes(jar_with('first'))
    (folder / 'broken.jar').write_bytes(b'not a zip')
    (folder / 'notes.txt').write_text('ignored')
    assert dep.folder_ids(folder, 'FORGE') == {'first'}
    (folder / 'a.jar').write_bytes(jar_with('second_with_longer_content', nested=[('x.jar', 'third')]))
    assert dep.folder_ids(folder, 'FORGE') == {'second_with_longer_content', 'third', 'x'}
    assert dep.folder_ids(tmp_path / 'missing') == set() and dep.folder_ids(None) == set()


def test_a_real_gap_still_blocks_when_the_folder_has_other_mods(tmp_path):
    """The Foundry crash: ultimine_rewind needs ftbultimine and nothing, in the pack or on disk, provides it."""
    folder = tmp_path / 'mods'
    folder.mkdir()
    (folder / 'Chunky.jar').write_bytes(jar_with('chunky'))
    ultimine = _mod('ULTIMINE0', dep.inspect_jar(jar_with('ultimine_rewind', needs=['ftbultimine']), '1.0', 'FORGE'), 'Ultimine Rewind')
    assert [p['missing_id'] for p in dep.problems([ultimine], '1.20.1', 'FORGE', local=folder)] == ['ftbultimine']


def test_reconcile_never_adds_a_mod_the_server_already_has(tmp_path):
    """The auto-add must not 'repair' a false alarm by putting a second Flywheel into a working pack."""
    folder = tmp_path / 'mods'
    folder.mkdir()
    (folder / 'Flywheel.jar').write_bytes(jar_with('flywheel'))
    create = _mod('CREATE000', dep.inspect_jar(jar_with('create', needs=['flywheel']), '1.0', 'FORGE'), 'Create')
    asked = []

    def add(items, project, mc, loader, get=None):
        asked.append(project)
        raise mods.ModError('not on Modrinth')
    cache = dep.JarCache(None, local=folder, loader='FORGE')
    out = dep.reconcile([create], '1.20.1', 'FORGE', cache=cache, get=None, resolve=None, add=add)
    assert asked == [] and [m.project_id for m in out] == ['CREATE000']
    (folder / 'Flywheel.jar').unlink()
    out = dep.reconcile([create], '1.20.1', 'FORGE', cache=cache, get=None, resolve=None, add=add)
    assert asked == ['flywheel']                                                                         # a true gap is tried once



# ---- Task E (2026-11-18): Kotlin for Forge's "-all" jar keeps its mod id in a nested jar -----------------------------
def kff_all_jar(version='4.12.0'):
    """Shaped like kotlinforforge-4.12.0-all.jar: NO mods.toml at the top; kffmod/kfflang/kfflib are packed inside."""
    def inner(mod_id, with_mod=True):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('META-INF/MANIFEST.MF', f'Implementation-Version: {version}\n')
            if with_mod:
                z.writestr('META-INF/mods.toml', f'modLoader="javafml"\n[[mods]]\nmodId="{mod_id}"\nversion="${{file.jarVersion}}"\n')
        return buf.getvalue()
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as z:
        z.writestr('META-INF/jarjar/metadata.json', '{}')
        z.writestr(f'META-INF/jarjar/kffmod-{version}.jar', inner('kotlinforforge'))
        z.writestr(f'META-INF/jarjar/kfflang-{version}.jar', inner('kfflang', with_mod=False))
        z.writestr(f'META-INF/jarjar/kfflib-{version}.jar', inner('kfflib', with_mod=False))
    return output.getvalue()


def cobbreeding_jar():
    return jar_with('cobbreeding', needs=['kotlinforforge', 'architectury'])


def test_a_jar_whose_only_mod_ids_are_nested_is_read_not_rejected():
    meta = dep.inspect_jar(kff_all_jar(), '', 'FORGE')
    assert meta['provided'] == {'kotlinforforge': '4.12.0'}          # ${file.jarVersion} resolved from the inner jar
    assert {'kffmod', 'kfflang', 'kfflib', 'kotlinforforge'} <= set(meta['bundled'])


def test_cobbreeding_is_not_told_kotlinforforge_is_missing_when_the_pack_has_it():
    kff = _mod('KFFALL000', dep.inspect_jar(kff_all_jar(), '', 'FORGE'), 'Kotlin for Forge')
    cob = _mod('COBBREED0', dep.inspect_jar(cobbreeding_jar(), '1.7.4', 'FORGE'), 'Cobbreeding')
    gone = [p['missing_id'] for p in dep.problems([cob, kff], '1.20.1', 'FORGE', '47.4.10')]
    assert gone == ['architectury']                                     # only the genuinely absent one
    arch = _mod('ARCHITEC0', dep.inspect_jar(jar_with('architectury'), '9.2.14', 'FORGE'), 'Architectury')
    assert dep.problems([cob, kff, arch], '1.20.1', 'FORGE', '47.4.10') == []


def test_without_the_kff_jar_the_warning_is_still_given():
    cob = _mod('COBBREED0', dep.inspect_jar(cobbreeding_jar(), '1.7.4', 'FORGE'), 'Cobbreeding')
    assert 'kotlinforforge' in [p['missing_id'] for p in dep.problems([cob], '1.20.1', 'FORGE', '47.4.10')]


def test_a_hand_placed_kff_jar_in_the_mods_folder_satisfies_cobbreeding(tmp_path):
    folder = tmp_path / 'mods'
    folder.mkdir()
    (folder / 'kotlinforforge-4.12.0-all.jar').write_bytes(kff_all_jar())
    cob = _mod('COBBREED0', dep.inspect_jar(cobbreeding_jar(), '1.7.4', 'FORGE'), 'Cobbreeding')
    arch = _mod('ARCHITEC0', dep.inspect_jar(jar_with('architectury'), '9.2.14', 'FORGE'), 'Architectury')
    assert 'kotlinforforge' in dep.folder_ids(folder, 'FORGE')
    assert dep.problems([cob, arch], '1.20.1', 'FORGE', '47.4.10', local=folder) == []


def test_a_jar_with_no_mods_anywhere_is_still_refused():
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as z:
        z.writestr('META-INF/jarjar/lib-1.0.jar', b'not a zip')
    with pytest.raises(ValueError):
        dep.inspect_jar(output.getvalue(), '', 'FORGE')


def test_the_real_foundry_jars_when_they_are_to_hand():
    """Run against core's actual files when copied beside the tests (they are 7 MB + 90 KB, not committed)."""
    import os
    from pathlib import Path
    folder = os.environ.get('MUDHUT_REAL_JARS')
    if not folder or not (Path(folder) / 'kotlinforforge-4.12.0-all.jar').is_file():
        pytest.skip('set MUDHUT_REAL_JARS to a folder holding the Foundry jars')
    ids = dep.folder_ids(Path(folder), 'FORGE')
    assert 'kotlinforforge' in ids and 'cobbreeding' in ids
