import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile

from mudhut import __version__


def test_release_bundle_includes_every_linked_operator_guide(tmp_path):
    root=Path(__file__).parents[1]
    config=json.dumps({'os':'linux','architecture':'amd64','config':{'Labels':{
        'org.opencontainers.image.version':__version__,'org.opencontainers.image.revision':'test-revision'}}}).encode()
    manifest=json.dumps([{'Config':'config.json'}]).encode()
    archive=tmp_path/'synthetic-image.tar'
    with tarfile.open(archive,'w') as tar:
        for name,data in [('manifest.json',manifest),('config.json',config)]:
            entry=tarfile.TarInfo(name);entry.size=len(data);tar.addfile(entry,io.BytesIO(data))
    output=tmp_path/'bundle'
    result=subprocess.run([sys.executable,str(root/'scripts'/'make_release.py'),'--archive',str(archive),
        '--output',str(output),'--revision','test-revision'],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    files=json.loads((output/'release.json').read_text())['files']
    for name in ['docs/install-release.md','docs/outbound-policy.md','docs/image-security.md','docs/router-wake.md']:
        assert name in files and (output/name).is_file(),name


def test_complete_bundle_supplies_pinned_router_without_a_registry(tmp_path):
    root=Path(__file__).parents[1]
    def archive(path,config,index=None):
        raw=json.dumps(config).encode()
        entries={'manifest.json':json.dumps([{'Config':'config.json'}]).encode(),'config.json':raw}
        if index:entries['index.json']=json.dumps(index).encode()
        with tarfile.open(path,'w') as tar:
            for name,data in entries.items():
                entry=tarfile.TarInfo(name);entry.size=len(data);tar.addfile(entry,io.BytesIO(data))
        return 'sha256:'+__import__('hashlib').sha256(raw).hexdigest()
    app=tmp_path/'app.tar';router=tmp_path/'router.tar'
    archive(app,{'os':'linux','architecture':'amd64','config':{'Labels':{
        'org.opencontainers.image.version':__version__,'org.opencontainers.image.revision':'router-bundle-test'}}})
    pin=__import__('re').search(r'itzg/mc-router@sha256:[a-f0-9]{64}',(root/'docker-compose.hub.yml').read_text())[0]
    router_id=archive(router,{'os':'linux','architecture':'amd64','config':{'Labels':{
        'org.opencontainers.image.version':'1.56.1'}}}, {'manifests':[{'digest':pin.split('@')[1]}]})
    output=tmp_path/'complete'
    result=subprocess.run([sys.executable,str(root/'scripts/make_release.py'),'--archive',str(app),
        '--router-archive',str(router),'--output',str(output),'--revision','router-bundle-test'],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    doc=json.loads((output/'release.json').read_text())
    assert doc['router_image']==router_id and doc['router_reference']==pin
    assert 'router-image.tar' in doc['files'] and (output/'router-image.tar').read_bytes()==router.read_bytes()
    assert router_id in (output/'docker-compose.hub.yml').read_text()
