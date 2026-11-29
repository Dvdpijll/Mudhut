"""Only recorded, stale restore scratch space may be removed at app startup."""
import hashlib
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

from mudhut import backups
from mudhut import restore_staging
from mudhut.main import create_app
from test_api import create


@pytest.mark.skipif(sys.platform != 'linux', reason='Real SIGKILL/proc identity rehearsal requires Linux')
def test_killed_extraction_is_cleaned_on_startup_without_touching_world_or_unowned_folder(admin):
    sid=create(admin,'adopted')
    world=admin.root/sid
    marker=world/'world'/'level.dat'
    marker.write_bytes(os.urandom(1500000))
    os.chown(world,1001,1001);os.chown(marker,1001,1001)
    digest=hashlib.sha256(marker.read_bytes()).hexdigest()
    archive,_=backups.create(str(world),admin.cfg.backups_dir,sid,'manual',lambda _:None)
    unknown=admin.root/'.mudhut-restore-not-ours'
    unknown.mkdir();(unknown/'keep').write_text('adoption candidate: do not delete')
    ready=admin.tmp/'extracted-stage'
    script=r'''
import inspect,sys,tarfile,time
from pathlib import Path
from mudhut import backups
from mudhut.db import DB
archive,world,state,ready=map(Path,sys.argv[1:])
original=tarfile.TarFile.extractall
def partial(self,path='.',members=None,**kwargs):
    first=next(m for m in self.getmembers() if m.isfile())
    original(self,path,members=[first],**kwargs)
    Path(ready).write_text(str(path))
    time.sleep(300)
tarfile.TarFile.extractall=partial
kw={'staging_db':DB(state)} if 'staging_db' in inspect.signature(backups.restore).parameters else {}
backups.restore(archive,str(world),lambda _:None,**kw)
'''
    process=subprocess.Popen([sys.executable,'-c',script,str(archive),str(world),str(admin.cfg.data_dir/'mudhut.db'),str(ready)])
    try:
        end=time.monotonic()+10
        while not ready.exists() and process.poll() is None and time.monotonic()<end:time.sleep(.02)
        assert ready.exists(),'child did not reach real partial extraction'
        stage=Path(ready.read_text())
        assert stage.is_dir() and any(f.is_file() for f in stage.rglob('*'))
        os.kill(process.pid,signal.SIGKILL)
        process.wait(timeout=10)
        assert process.returncode==-signal.SIGKILL
        restarted=create_app(admin.cfg,docker=admin.dk,rcon_cmd=admin.rcon)
        assert not stage.exists(),'startup left the interrupted restore stage behind'
        assert hashlib.sha256(marker.read_bytes()).hexdigest()==digest
        assert (world.stat().st_uid,world.stat().st_gid)==(1001,1001)
        assert (marker.stat().st_uid,marker.stat().st_gid)==(1001,1001)
        assert (unknown/'keep').read_text()=='adoption candidate: do not delete'
        logs=restarted.state.db.q("SELECT detail FROM history WHERE action='restore staging removed'")
        assert any(str(stage) in r['detail'] for r in logs)
    finally:
        if process.poll() is None:process.kill();process.wait(timeout=10)


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux ownership/process identity')
@pytest.mark.parametrize('case',['active','replacement','symlink','adopted','nested-world','missing','child-symlink'])
def test_cleanup_checks_ownership_identity_and_protected_worlds(admin,case):
    stage=admin.root/'.mudhut-restore-owned-123'
    stage.mkdir();(stage/'partial').write_text('owned scratch')
    world=admin.root/'adoption-path';world.mkdir();(world/'keep').write_text('original world')
    restore_staging.register(admin.app.state.db,stage,world)
    if case!='active':admin.app.state.db.x('UPDATE restore_staging SET owner_pid=0')
    protected=[world]
    if case=='replacement':
        stage.rename(admin.root/'previous-stage')
        stage.mkdir();(stage/'keep').write_text('not ours')
    elif case=='symlink':
        stage.rename(admin.root/'previous-stage');stage.symlink_to(world,target_is_directory=True)
    elif case=='adopted':protected.append(stage)
    elif case=='nested-world':
        adopted=stage/'newly-adopted';adopted.mkdir();(adopted/'keep').write_text('world')
        protected.append(adopted)
    elif case=='missing':stage.rename(admin.root/'completed-world')
    elif case=='child-symlink':(stage/'outside').symlink_to(world,target_is_directory=True)
    removed=restore_staging.cleanup(admin.app.state.db,protected)
    assert (world/'keep').read_text()=='original world'
    if case=='child-symlink':
        assert removed==[str(stage)] and not stage.exists()
    elif case=='missing':
        assert removed==[] and (admin.root/'completed-world'/'partial').read_text()=='owned scratch'
        assert not admin.app.state.db.q('SELECT * FROM restore_staging')
    else:
        assert removed==[] and (stage.exists() or stage.is_symlink())
        if case=='replacement':assert (stage/'keep').read_text()=='not ours'


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux process identity')
def test_normal_restore_forgets_stage_without_leaving_a_marker_in_the_world(admin):
    sid=create(admin)
    world=admin.root/sid
    archive,_=backups.create(str(world),admin.cfg.backups_dir,sid,'manual',lambda _:None)
    backups.restore(archive,str(world),lambda _:None,staging_db=admin.app.state.db)
    assert not admin.app.state.db.q('SELECT * FROM restore_staging')
    assert not list(world.glob('.mudhut-restore-*'))
