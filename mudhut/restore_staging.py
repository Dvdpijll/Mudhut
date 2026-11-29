"""Private ownership records for restore scratch directories; never scan world trees."""
import logging
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import time

log = logging.getLogger(__name__)
NAME = re.compile(r'\.mudhut-restore-[A-Za-z0-9_-]{6,}')


def process_identity(pid):
    if sys.platform != 'linux':
        return None  # development platforms cannot establish Linux process ownership
    try:
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        return boot + ':' + fields[19]  # field 22: process start time, not a reused PID
    except FileNotFoundError:
        return ''
    except (OSError, IndexError):
        return None  # unreadable is not evidence that an owner is dead


def register(db, stage: Path, live: Path):
    stage = stage.resolve(strict=True)
    info, parent = stage.lstat(), stage.parent.stat()
    db.x('INSERT INTO restore_staging(path,device,inode,parent_device,parent_inode,owner_pid,owner_start,world_path,created_at) '
         'VALUES(?,?,?,?,?,?,?,?,?)', (str(stage), info.st_dev, info.st_ino, parent.st_dev, parent.st_ino,
         os.getpid(), process_identity(os.getpid()) or 'unknown', str(live.resolve()), time.time()))


def forget(db, stage: Path):
    db.x('DELETE FROM restore_staging WHERE path=?', (str(stage),))


def cleanup(db, protected):
    """Remove only stale recorded inodes, never an adopted world or a replacement path.

    A name alone is insufficient proof. Legacy unrecorded rc.1 scratch folders are
    deliberately left for operator review. One app process owns each installation.
    """
    protected = [Path(p).resolve() for p in protected]
    removed = []
    for row in db.q('SELECT * FROM restore_staging'):
        identity = process_identity(row['owner_pid'])
        if identity is None or identity == row['owner_start']:
            continue  # another app in this process may still be extracting
        stage = Path(row['path'])
        try:
            if not stage.exists() and not stage.is_symlink():
                forget(db, stage)  # a completed swap moved this inode; never chase it
                continue
            if not stage.is_absolute() or not NAME.fullmatch(stage.name):
                raise ValueError('not a restore stage path')
            if stage.resolve(strict=True) != stage or stage.is_symlink() or os.path.ismount(stage):
                raise ValueError('symlink, replaced parent or mount point')
            info, parent = stage.lstat(), stage.parent.stat()
            if not stat.S_ISDIR(info.st_mode) or (info.st_dev, info.st_ino, parent.st_dev, parent.st_ino) != (
                    row['device'], row['inode'], row['parent_device'], row['parent_inode']):
                raise ValueError('directory identity no longer matches its private record')
            if any(stage == p or stage in p.parents or p in stage.parents for p in protected):
                raise ValueError('overlaps a configured world, adoption path or private/backup state')
            shutil.rmtree(stage)  # POSIX implementation refuses symlink substitution via directory FDs
            forget(db, stage)
            db.log('', 'system', 'restore staging removed', {'path': str(stage)})
            log.info('Removed stale restore staging directory: %s', stage)
            removed.append(str(stage))
        except (OSError, ValueError) as exc:
            log.warning('Retained restore staging %s: %s', stage, exc)
    return removed
