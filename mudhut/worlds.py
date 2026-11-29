"""Dimension exploration and bounded Chunky builds. No region contents are read."""
import copy
import json
import math
import re
import time
from pathlib import Path

DIM = re.compile(r'^[a-z0-9_.-]+:[a-z0-9_./-]+$')
NUMBER = r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?'


def dimension(value):
    if not DIM.fullmatch(value) or any(p in ('', '.', '..') for p in value.replace(':', '/').split('/')):
        raise ValueError('Use a dimension such as minecraft:overworld')
    return value


def tracking_supported(version):
    m = re.fullmatch(r'1\.(\d+)(?:\.\d+)?', version)
    return bool((m and int(m[1]) >= 13) or re.fullmatch(r'2[6-9]\.\d+(?:\.\d+)?', version))


def parse_dimension(text):
    m = re.search(r'"([a-z0-9_.-]+:[a-z0-9_./-]+)"\s*$', re.sub(r'§.', '', text or '').strip())
    return dimension(m[1]) if m else None


def parse_pos(text):
    m = re.search(r'\[\s*(' + NUMBER + r')[dDfF]?\s*,\s*(' + NUMBER + r')[dDfF]?\s*,\s*(' + NUMBER + r')[dDfF]?\s*\]\s*$', re.sub(r'§.', '', text or '').strip())
    if not m:
        return None
    xyz = tuple(float(x) for x in m.groups())
    return xyz if all(math.isfinite(x) for x in xyz) else None


def distance(x, z, cx, cz):
    return max(abs(x - cx), abs(z - cz))


def set_area(db, sid, dim, x, z, radius, shape='square', source='manual'):
    dimension(dim)
    old = db.one('SELECT * FROM built_areas WHERE server_id=? AND dimension=?', (sid, dim))
    if (old and (old['x'] != x or old['z'] != z)) or (not old and (x != 0 or z != 0)):
        # Historical maxima cannot be re-based without historical positions.
        db.x('DELETE FROM exploration WHERE server_id=? AND dimension=?', (sid, dim))
    db.x('INSERT INTO built_areas(server_id,dimension,x,z,radius,shape,source,at) VALUES(?,?,?,?,?,?,?,?) '
         'ON CONFLICT(server_id,dimension) DO UPDATE SET x=excluded.x,z=excluded.z,radius=excluded.radius,'
         'shape=excluded.shape,source=excluded.source,at=excluded.at',
         (sid, dim, x, z, radius, shape, source, time.time()))
    maximum = db.one('SELECT max(distance) AS n FROM exploration WHERE server_id=? AND dimension=?', (sid, dim))
    server = db.one('SELECT settings FROM servers WHERE id=?', (sid,))
    threshold = json.loads(server['settings']).get('world_warning_pct', 70) if server else 70
    if maximum['n'] is None or maximum['n'] * 100 / radius < threshold:
        db.x('DELETE FROM meta WHERE key=?', (f'world_crossing:{sid}:{dim}',))


def record(db, sid, dim, player, x, z, at):
    area = db.one('SELECT * FROM built_areas WHERE server_id=? AND dimension=?', (sid, dim))
    cx, cz = (area['x'], area['z']) if area else (0, 0)
    db.x('INSERT INTO exploration(server_id,dimension,player,distance,at) VALUES(?,?,?,?,?) '
         'ON CONFLICT(server_id,dimension,player) DO UPDATE SET distance=excluded.distance,at=excluded.at '
         'WHERE excluded.distance > exploration.distance', (sid, dim, player, distance(x, z, cx, cz), at))


def rows(db, sid):
    areas = {r['dimension']: dict(r) for r in db.q('SELECT * FROM built_areas WHERE server_id=?', (sid,))}
    for e in db.q('SELECT * FROM exploration WHERE server_id=? ORDER BY distance DESC', (sid,)):
        a = areas.setdefault(e['dimension'], {'dimension': e['dimension'], 'radius': None, 'x': 0, 'z': 0})
        if 'furthest' not in a:
            a['furthest'] = dict(e)
    for a in areas.values():
        a['percentage'] = round(a['furthest']['distance'] * 100 / a['radius'], 1) if a.get('radius') and a.get('furthest') else None
    return sorted(areas.values(), key=lambda a: a['dimension'])


def detect(world):
    """Filename bounding boxes are estimates: sparse regions may contain holes."""
    world = Path(world).resolve()
    candidates = [('minecraft:overworld', world / 'region'), ('minecraft:the_nether', world / 'DIM-1/region'),
                  ('minecraft:the_end', world / 'DIM1/region')]
    dimensions = world / 'dimensions'
    if dimensions.is_dir() and not dimensions.is_symlink():
        for p in dimensions.glob('*/**/region'):
            rel = p.relative_to(dimensions).parts[:-1]
            if len(rel) >= 2:
                candidates.append((rel[0] + ':' + '/'.join(rel[1:]), p))
    out = []
    for dim, folder in candidates:
        if folder.is_symlink() or not folder.resolve().is_relative_to(world):
            continue
        coords = []
        for p in folder.glob('r.*.*.mca'):
            m = re.fullmatch(r'r\.(-?\d+)\.(-?\d+)\.mca', p.name)
            if m and not p.is_symlink():
                coords.append((int(m[1]), int(m[2])))
        if coords:
            lo_x, hi_x = min(x for x,z in coords)*512, (max(x for x,z in coords)+1)*512
            lo_z, hi_z = min(z for x,z in coords)*512, (max(z for x,z in coords)+1)*512
            out.append(dict(dimension=dim, x=(lo_x+hi_x)/2, z=(lo_z+hi_z)/2,
                            radius=max(hi_x-lo_x, hi_z-lo_z)/2, bounds=[lo_x,lo_z,hi_x,hi_z],
                            shape='square', source='filenames (estimate; holes unknown)'))
    return out


def chunk_count(x1, z1, x2, z2):
    """Chunks a rectangle of blocks touches (a chunk is 16 x 16 blocks)."""
    return (math.floor((x2 - 1) / 16) - math.floor(x1 / 16) + 1) * (math.floor((z2 - 1) / 16) - math.floor(z1 / 16) + 1)


def strips(x, z, old, new):
    """The new ground when a square of radius `old` around (x, z) grows to `new`: four rectangles
    (north, south, west, east) that together are exactly the ring and never overlap. Each is
    (x1, z1, x2, z2) in blocks plus its chunk count. A ring is only the new part, so the old
    interior is never walked again."""
    x, z, old, new = int(x), int(z), int(old), int(new)
    if not 0 <= old < new:
        raise ValueError('The new size must be bigger than what is built')
    if old == 0:
        boxes = [(x - new, z - new, x + new, z + new)]
    else:
        # The old build covered every chunk its square touched, so the ring starts at the outer edge of
        # those chunks - otherwise the first row of the ring would be built a second time.
        ox1, oz1 = (x - old) // 16 * 16, (z - old) // 16 * 16
        ox2, oz2 = ((x + old - 1) // 16 + 1) * 16, ((z + old - 1) // 16 + 1) * 16
        boxes = [(x - new, z - new, x + new, oz1),         # north: full width
                 (x - new, oz2, x + new, z + new),         # south: full width
                 (x - new, oz1, ox1, oz2),                 # west: between north and south
                 (ox2, oz1, x + new, oz2)]                 # east
        boxes = [b for b in boxes if b[2] > b[0] and b[3] > b[1]]
    return [dict(x1=a, z1=b, x2=c, z2=d, chunks=chunk_count(a, b, c, d)) for a, b, c, d in boxes]


def ring_chunks(old, new):
    return sum(s['chunks'] for s in strips(0, 0, old, new))


def estimate_seconds(chunks, rate):
    """How long `chunks` take at `rate` (chunks per second, from earlier builds), or None if never measured."""
    return int(chunks / rate) if rate and rate > 0 else None


def remember_rate(db, sid, chunks, seconds):
    """Blend this build's speed into the stored one (halfway), so estimates follow the machine."""
    if chunks < 200 or seconds < 60:
        return
    now_rate = chunks / seconds
    try:
        old = json.loads(db.get_meta('world_rate:' + sid) or 'null')
    except ValueError:
        old = None
    rate = (old['cps'] + now_rate) / 2 if isinstance(old, dict) and old.get('cps') else now_rate
    db.set_meta('world_rate:' + sid, json.dumps({'cps': round(rate, 3), 'at': time.time()}))


def stored_rate(db, sid):
    try:
        old = json.loads(db.get_meta('world_rate:' + sid) or 'null')
    except ValueError:
        return None
    return old.get('cps') if isinstance(old, dict) else None


def build_profile(normal):
    doc = copy.deepcopy(normal)
    s = doc['services']['server']
    s['mem_limit'] = '8192m'
    s['stop_grace_period'] = '120s'
    s['environment'].update(MAX_MEMORY='4G', INIT_MEMORY='1G', MALLOC_ARENA_MAX='2', SYNC_CHUNK_WRITES='false')
    s['environment']['JVM_OPTS'] = s['environment'].get('JVM_OPTS', '') + ' -Dmax.bg.threads=6 -XX:MaxDirectMemorySize=512m'
    s['labels']['mc-router.auto-scale-down'] = 'false'
    return doc


def memory_required(normal_mb):
    return (max(0, 8192 - normal_mb) + 4096) * 1024**2


def available_memory(path=Path('/proc/meminfo')):
    m = re.search(r'^MemAvailable:\s+(\d+) kB$', path.read_text(), re.M)
    if not m:
        raise RuntimeError('Cannot verify MemAvailable on this host; build refused')
    return int(m[1]) * 1024


def pause_task(command):
    reply = command('chunky pause')
    if not reply or re.search(r'unknown|invalid|not found|no such|error', reply, re.I):
        raise RuntimeError('Chunky pause was not acknowledged; restoring normal profile')
    return reply


def cancel_task(command):
    """Chunky 1.4 asks for confirmation before cancelling persisted tasks."""
    reply = command('chunky cancel')
    if not reply:
        raise RuntimeError('No acknowledgement from Chunky cancel')
    if reply and 'chunky confirm' in reply.lower():
        reply = command('chunky confirm')
        if not reply or 'chunky confirm' in reply.lower() or not re.search(r'cancelled|canceled|cancelling|canceling|no.*tasks?', reply, re.I):
            raise RuntimeError('Chunky cancellation was not confirmed')
    return reply


NO_TASKS = re.compile(r'no\s+tasks?\b', re.I)
IDLE_POLLS = 8   # about 40 seconds of polling


def still_alive(docker, sid, began):
    """The build container must be the one that started the task. A crash plus Docker's automatic
    restart looks 'running' again but has lost the Chunky task, so compare the container's start time."""
    st = docker.status(sid)
    if st.get('state') != 'running':
        raise RuntimeError('Build server stopped (check logs for crash or OOM)')
    current = st.get('started_at')
    if began and current and current != began:
        raise RuntimeError('The server restarted during the build (a crash or the Minecraft watchdog), '
                           'so the Chunky task was lost. Nothing was recorded as built; start the build again.')


def idle_check(reply, idle):
    """Counts consecutive polls where Chunky says nothing is running. The caller has already looked for a
    finish message, so a long run of these means the task is gone without finishing."""
    idle = idle + 1 if NO_TASKS.search(reply or '') else 0
    if idle >= IDLE_POLLS:
        raise RuntimeError('Chunky reports no running task and never said it finished. The server may have '
                           'restarted or the task was cancelled. Nothing was recorded as built.')
    return idle


def run_build(*, db, sid, area, normal, write, docker, command, backup, cancelled, progress,
              sleep=time.sleep, clock=time.monotonic, poll=5):
    """Persist NORMAL before touching Docker; retain recovery marker until restored."""
    marker = 'world_build:' + sid
    backup(progress)
    if cancelled.is_set():
        return 'Cancelled before build; normal profile unchanged'
    db.set_meta(marker, json.dumps(normal))
    try:
        progress('Starting world build profile (4 GiB heap, 8 GiB container)')
        docker.stop(sid)
        docker.apply(write(build_profile(normal)))
        until = clock() + 600
        while clock() < until:
            progress('Waiting for Minecraft and Chunky')
            if cancelled.is_set():
                return 'Cancelled; normal profile restored'
            reply = command('chunky help')
            if reply and 'chunky' in reply.lower() and 'unknown' not in reply.lower():
                break
            if docker.status(sid).get('state') not in ('running', 'restarting'):
                raise RuntimeError('Build server stopped before Chunky was ready')
            sleep(poll)
        else:
            raise RuntimeError('Chunky not ready within 10 minutes')
        for cmd in (f"chunky world {area['dimension']}", 'chunky shape square',
                    f"chunky center {area['x']} {area['z']}", f"chunky radius {area['radius']}"):
            reply = command(cmd)
            if reply is None or re.search(r'unknown|invalid|not found|no such|could not', reply, re.I):
                raise RuntimeError(f'Chunky refused {cmd}: {reply}')
        started = time.time()
        began = docker.status(sid).get('started_at')
        idle = 0
        reply = command('chunky start')
        if reply is None:
            raise RuntimeError('No acknowledgement from Chunky start')
        until = clock() + 86400
        while clock() < until:
            if cancelled.is_set():
                command('chunky pause')
                cancel_task(command)
                return 'Cancelled; normal profile restored'
            still_alive(docker, sid, began)
            reply = command('chunky progress') or ''
            logs = docker.logs_since(sid, started)
            progress(reply[-1500:] or logs[-1500:] or 'Building chunks')
            # Do not accept idle/no-tasks as completion: it also means a failed start.
            # Only Chunky's own lines count: another mod logging '100%' must not end a build early.
            chunky_logs = '\n'.join(l for l in logs.splitlines() if 'chunky' in l.lower())
            if re.search(r'(?:task\s+finished|generation\s+(?:is\s+)?complete|100(?:\.0+)?%)', reply + '\n' + chunky_logs, re.I):
                break
            idle = idle_check(reply, idle)
            sleep(poll)
        else:
            raise RuntimeError('World build exceeded 24 hours')
        saved = command('save-all flush')
        if not saved or 'saved' not in saved.lower():
            raise RuntimeError('World flush was not acknowledged')
        docker.stop(sid)
        set_area(db, sid, area['dimension'], area['x'], area['z'], area['radius'], source='Chunky build')
        return 'World built and saved; normal profile restored'
    except Exception:
        # A failed job must not leave a persisted task that can resume on normal RAM.
        try:
            command('chunky pause')
            cancel_task(command)
        except Exception:
            pass  # Docker may already be down; durable NORMAL recovery still runs.
        raise
    finally:
        # Write normal first even when Docker is unreachable. Startup retries marker.
        try:
            path = write(normal)
        finally:
            docker.stop(sid)
        docker.apply(path)
        db.x('DELETE FROM meta WHERE key=?', (marker,))


def run_plan(*, db, sid, areas, normal, write, docker, command, backup, cancelled, progress,
             checkpoint, deadline=None, guard=None, now=time.time, sleep=time.sleep,
             clock=time.monotonic, poll=5, guard_limit=300):
    """One backup/profile for an ordered plan. Partial targets restart their radius safely."""
    marker='world_build:'+sid
    if cancelled.is_set():return 'cancelled'
    backup(progress)
    if cancelled.is_set():return 'cancelled'
    db.set_meta(marker,json.dumps(normal))
    current=None;percent=0;state='running';help_text=''
    def saved():
        reply=command('save-all flush')
        if not reply or 'saved' not in reply.lower():raise RuntimeError('World flush was not acknowledged')
    def pause_result(result):
        pause_task(command);saved()
        # Re-run radius next window: saved chunks are skipped. No task may resume on normal RAM.
        cancel_task(command)
        if current:checkpoint(current['dimension'],'partial',percent,'Partially built; saved chunks will be skipped next run')
        return result
    try:
        progress('Starting plan build profile (4 GiB heap / 8 GiB container)')
        docker.stop(sid);docker.apply(write(build_profile(normal)))
        until=clock()+600
        while clock()<until:
            if cancelled.is_set():return 'cancelled'
            if deadline and now()>=deadline:return 'paused'
            reply=command('chunky help') or ''
            if 'chunky' in reply.lower() and 'unknown' not in reply.lower():help_text=reply;break
            if docker.status(sid).get('state') not in ('running','restarting'):raise RuntimeError('Build server stopped before Chunky was ready')
            sleep(poll)
        else:raise RuntimeError('Chunky not ready within 10 minutes')
        # Clear persisted paused tasks before re-running radii, including edited plans.
        pause_task(command)
        cancel_task(command)
        for area in areas:
            current=area;percent=0
            checkpoint(area['dimension'],'running',0,'Building '+area['dimension'])
            # Growing a built area builds only the new ring (four strips), never the old interior again.
            ring=strips(area['x'],area['z'],area['from_radius'],area['radius']) if area.get('from_radius') else None
            if ring and 'corners' not in help_text.lower():
                raise RuntimeError('This Chunky is too old to build just the new ring. Update Chunky on the Updates tab, '
                                   'or build the whole area from Advanced (slower).')
            total=sum(s['chunks'] for s in ring) if ring else 0;before=0;ring_began=now()
            for step in (ring or [None]):
              setup=((f"chunky world {dimension(area['dimension'])}",f"chunky corners {step['x1']} {step['z1']} {step['x2']-1} {step['z2']-1}") if step else
                     (f"chunky world {dimension(area['dimension'])}",'chunky shape square',f"chunky center {area['x']} {area['z']}",f"chunky radius {area['radius']}"))
              for cmd in setup:
                reply=command(cmd)
                if reply is None or re.search(r'unknown|invalid|not found|no such|could not',reply,re.I):raise RuntimeError('Chunky refused '+cmd)
              started=now();began=docker.status(sid).get('started_at');idle=0;reply=command('chunky start')
              if reply is None or re.search(r'unknown|invalid|already.*running',reply,re.I):raise RuntimeError('Chunky start was not accepted')
              until=clock()+86400;guard_since=None;clear=0
              while clock()<until:
                if cancelled.is_set():return pause_result('cancelled')
                if deadline and now()>=deadline:return pause_result('paused')
                still_alive(docker,sid,began)
                reason=guard() if guard else None
                if reason:
                    if guard_since is None:pause_task(command);guard_since=clock()
                    clear=0;progress('Host guard paused: '+reason)
                    checkpoint(area['dimension'],'partial',percent,'Host guard paused: '+reason)
                    if clock()-guard_since>=guard_limit:return pause_result('guard-paused')
                    sleep(poll);continue
                if guard_since is not None:
                    clear+=1
                    if clear<2:sleep(poll);continue
                    command('chunky continue');progress('Host guard cleared; continuing '+area['dimension']);guard_since=None
                reply=command('chunky progress') or ''
                logs=docker.logs_since(sid,started)
                own='\n'.join(l for l in logs.splitlines() if 'chunky' in l.lower() and area['dimension'] in l)
                values=re.findall(r'(\d+(?:\.\d+)?)%',reply)
                if values:
                    raw=min(100,float(values[-1]))
                    percent=min(100.0,round((before+raw/100*step['chunks'])*100/total,1)) if step else raw
                checkpoint(area['dimension'],'running',percent,'Building '+area['dimension']+': '+str(percent)+'%')
                progress(area['dimension']+': '+(reply[-1200:] or str(percent)+'%'))
                if re.search(r'(?:task\s+finished|generation\s+(?:is\s+)?complete|100(?:\.0+)?%)',reply+'\n'+own,re.I):break
                idle=idle_check(reply,idle)
                sleep(poll)
              else:raise RuntimeError('Dimension build exceeded 24 hours')
              if step:before+=step['chunks']
            saved()
            set_area(db,sid,area['dimension'],area['x'],area['z'],area['radius'],source='Chunky ring build' if ring else 'Chunky plan build')
            if ring:remember_rate(db,sid,total,now()-ring_began)
            checkpoint(area['dimension'],'done',100,'Finished '+area['dimension'])
            current=None
        return 'complete'
    except Exception:
        if current:checkpoint(current['dimension'],'partial',percent,'Interrupted or failed; only saved chunks can be reused')
        try:pause_task(command);cancel_task(command)
        except Exception:pass
        raise
    finally:
        try:path=write(normal)
        finally:docker.stop(sid)
        docker.apply(path)
        db.x('DELETE FROM meta WHERE key=?',(marker,))
