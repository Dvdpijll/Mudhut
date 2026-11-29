"""Operator-run, app-only cutover. Never run this against production automatically.

Run shadow first, review its game comparison and browser flows, then explicitly
cut over. Original Compose/ports are preserved. Initial cutover is deliberately
frozen (Docker and scheduler disabled); activation is a separate owner decision.
"""
import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import shutil
import socket
import socketserver
import signal
import sqlite3
import subprocess
import sys
import tarfile
import time
import threading
import urllib.request
from urllib.parse import urlsplit
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from install import verify_bundle


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for part in iter(lambda: f.read(1024 * 1024), b''): h.update(part)
    return h.hexdigest()


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = value if isinstance(value, str) else json.dumps(value, indent=2)
    with path.open('x', encoding='utf-8') as f:
        if os.name == 'posix': os.chmod(path, 0o600)
        f.write(data)


def allow_origins(values):
    out = []
    for value in values:
        u = urlsplit(value)
        if (u.scheme not in ('http','https') or not u.hostname or u.username is not None or
            u.password is not None or u.path not in ('','/') or u.query or u.fragment or
            any(ord(c) < 33 for c in value)):
            raise ValueError('Allowlist entries must be exact HTTP(S) origins without credentials, paths or queries')
        port = u.port
        if port is not None and not 1 <= port <= 65535: raise ValueError('Invalid origin port')
        host = u.hostname.lower()
        try: ip = ipaddress.ip_address(host)
        except ValueError: ip = None
        if (ip and (ip.is_link_local or ip.is_multicast or ip.is_unspecified or
                    ip == ipaddress.ip_address('fd00:ec2::254') or
                    ip in ipaddress.ip_network('100.64.0.0/10'))) or host in ('metadata.google.internal','metadata.goog'):
            raise ValueError('Metadata, link-local and control-plane addresses cannot be allowed')
        authority = '[' + host + ']' if ':' in host else host
        if port and port != (443 if u.scheme == 'https' else 80): authority += ':' + str(port)
        origin = u.scheme + '://' + authority
        if origin not in out: out.append(origin)
    return out


def required_origins(meta):
    required = []
    for key in ('ai_url','push_url','activity_url'):
        value = meta.get(key)
        if not value: continue
        u = urlsplit(value)
        if u.username is not None or u.password is not None or u.scheme not in ('http','https') or not u.hostname:
            raise ValueError('Invalid configured integration URL; correct it before cutover: ' + key)
        origin = allow_origins([u.scheme + '://' + u.netloc])[0]
        try:
            addresses = {ipaddress.ip_address(a[4][0]) for a in socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme=='https' else 80), type=socket.SOCK_STREAM)}
            public = bool(addresses) and all(a.is_global for a in addresses)
        except (OSError, ValueError): public = False
        if u.scheme != 'https' or not public: required.append(origin)
    return sorted(set(required))


def copy_tree(source, target):
    source, target = Path(source), Path(target)
    for root, dirs, files in os.walk(source, followlinks=False):
        parent = Path(root)
        if parent.is_symlink() or any((parent/n).is_symlink() for n in dirs + files):
            raise ValueError('Symlink in private app state; review it before cutover')
        dest = target / parent.relative_to(source)
        dest.mkdir(parents=True, exist_ok=True)
        for name in files:
            if parent == source and name in ('mudhut.db','mudhut.db-wal','mudhut.db-shm'): continue
            shutil.copy2(parent/name, dest/name)


def copy_state(directory, target):
    directory, target = Path(directory), Path(target)
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name in ('data','stacks'): copy_tree(directory/name, target/name)
    source = sqlite3.connect((directory/'data/mudhut.db').resolve().as_uri() + '?mode=ro', uri=True)
    dest = sqlite3.connect(target/'data/mudhut.db')
    try:
        source.backup(dest)
        dest.commit()
        dest.execute('PRAGMA journal_mode=DELETE')
    finally:
        dest.close()
        source.close()
    if os.name == 'posix': os.chmod(target/'data/mudhut.db', 0o600)
    if not (target/'data/session.key').is_file(): raise ValueError('Missing session key')
    for name in ('docker-compose.yml','.env'):
        if (directory/name).is_file(): shutil.copy2(directory/name, target/name)


def seal(root):
    root = Path(root)
    write(root/'checksums.json', {p.relative_to(root).as_posix():digest(p)
        for p in sorted(root.rglob('*')) if p.is_file() and p.name != 'checksums.json'})


def verify_state(root):
    root = Path(root)
    manifest = json.loads((root/'checksums.json').read_text())
    actual = {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() and p.name != 'checksums.json'}
    if set(manifest) != actual: raise ValueError('Snapshot checksum file set mismatch')
    for name, sha in manifest.items():
        path = root/name
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()) or digest(path) != sha:
            raise ValueError('Snapshot checksum mismatch')


def cutover_override(image, origins):
    return {'services':{'mudhut':{'image':image,'environment':{
        'MUDHUT_OUTBOUND_ALLOWLIST':','.join(origins),'MUDHUT_DOCKER':'false','MUDHUT_SCHEDULER':'false'}}}}


def same_games(before, after): return before == after


TUNNEL = '''import os,socket,sys,threading
s=socket.create_connection(('127.0.0.1',int(sys.argv[1])),timeout=120)
def feed():
 try:
  while data:=os.read(0,65536):s.sendall(data)
  s.shutdown(socket.SHUT_WR)
 except OSError:pass
threading.Thread(target=feed,daemon=True).start()
while data:=s.recv(65536):os.write(1,data)
'''


def bridge(client, command):
    """Bidirectional bytes only: the caller supplies fixed, trusted argv, never HTTP data."""
    process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    def upload():
        try:
            while data:=client.recv(65536):
                process.stdin.write(data);process.stdin.flush()
        except (OSError,ValueError):pass
        finally:
            try:process.stdin.close()
            except (OSError,ValueError):pass
    worker=threading.Thread(target=upload,daemon=True);worker.start()
    try:
        while data:=process.stdout.read1(65536):client.sendall(data)
    except OSError:pass
    finally:
        try:client.shutdown(socket.SHUT_RDWR)
        except OSError:pass
        client.close()
        try:process.wait(timeout=2)
        except subprocess.TimeoutExpired:process.kill();process.wait()
        worker.join(2)


def process_start(pid):
    try:return Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()[19]
    except (OSError,IndexError):return None


class Session:
    def __init__(self, args):
        self.args = args
        self.directory = args.directory.resolve()
        self.state = args.state.resolve()
        if self.directory == self.state or self.directory in self.state.parents or self.state in self.directory.parents:
            raise ValueError('Cutover work directory must be separate from the live installation')

    def docker(self, *args, input=None, check=True):
        result = subprocess.run(['docker',*args], cwd=self.directory, input=input,
                                capture_output=True, text=True, timeout=900)
        if check and result.returncode: raise RuntimeError('Docker command failed (' + ' '.join(args[:3]) + '); inspect private local output')
        return result.stdout if check else result

    def loaded_image(self, bundle, expected):
        """Resolve the verified archive on classic and containerd image stores.

        Some stores expose the OCI manifest ID rather than its config ID. Never
        substitute a mutable tag: verify the archive's manifest/config linkage,
        then inspect that immutable manifest ID on the target daemon.
        """
        def available(reference):
            result=self.docker('image','inspect',reference,check=False)
            if result.returncode:return False
            items=json.loads(result.stdout)
            return (len(items)==1 and items[0]['Id']==reference and
                    items[0].get('Os')=='linux' and items[0].get('Architecture')=='amd64')
        if available(expected):return expected
        with tarfile.open(Path(bundle)/'mudhut-image.tar') as archive:
            try:index=json.load(archive.extractfile('index.json'))
            except KeyError:raise ValueError('Cannot resolve verified candidate on this Docker image store')
            for descriptor in index.get('manifests',[]):
                reference=descriptor.get('digest','')
                if (not reference.startswith('sha256:') or len(reference)!=71 or
                    any(c not in '0123456789abcdef' for c in reference[7:])):continue
                blob=archive.extractfile('blobs/sha256/'+reference[7:]).read()
                if 'sha256:'+hashlib.sha256(blob).hexdigest()!=reference:
                    raise ValueError('Invalid verified candidate manifest digest')
                manifest=json.loads(blob)
                if manifest.get('config',{}).get('digest')!=expected:continue
                config=archive.extractfile('blobs/sha256/'+expected[7:]).read()
                if 'sha256:'+hashlib.sha256(config).hexdigest()!=expected:
                    raise ValueError('Invalid verified candidate config digest')
                if available(reference):return reference
        raise ValueError('Cannot resolve verified candidate on this Docker image store')

    def compose(self, override, *args):
        project = self.info['project']
        return self.docker('compose','--project-name',project,'-f',str(self.directory/'docker-compose.yml'),
                           '-f',str(override),*args)

    def verify_ports(self, override):
        config=json.loads(self.compose(override,'config','--format','json'))
        service=config['services']['mudhut']
        expected={}
        for port in service.get('ports',[]):
            key=str(port['target'])+'/'+port.get('protocol','tcp')
            expected.setdefault(key,[]).append({'HostIp':port.get('host_ip') or '0.0.0.0','HostPort':str(port['published'])})
        def normalized(ports):
            return {k:sorted((p.get('HostIp') or '0.0.0.0',p['HostPort']) for p in v or []) for k,v in ports.items()}
        if normalized(expected)!=normalized(self.info['app']['HostConfig']['PortBindings'] or {}):
            raise ValueError('Resolved Compose ports differ from the running app; fix/review Compose before cutover')

    def app(self):
        ids = self.docker('ps','-aq','--filter','label=com.docker.compose.project='+self.info['project'],
                          '--filter','label=com.docker.compose.service=mudhut').split()
        if len(ids) != 1: raise ValueError('Expected exactly one Mudhut service')
        return json.loads(self.docker('inspect',ids[0]))[0]

    def healthy(self):
        end = time.monotonic() + 180
        while time.monotonic() < end:
            app = self.app(); state = app['State']
            if state['Status'] in ('dead','exited'): raise RuntimeError('Mudhut exited before readiness')
            if state.get('Health',{}).get('Status') == 'healthy': return
            # Historical 0.51.1 has no Docker HEALTHCHECK. Check its read-only state route.
            if state['Status']=='running' and 'Health' not in state:
                probe = self.docker('exec',app['Id'],'python','-c',
                    "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('MUDHUT_PORT','8080')+'/api/state',timeout=3).read()",check=False)
                if probe.returncode == 0: return
            time.sleep(1)
        raise RuntimeError('Mudhut did not become ready')

    def private_input(self, copied):
        with sqlite3.connect(copied/'data/mudhut.db') as db:
            db.row_factory = sqlite3.Row
            rows = [dict(r) for r in db.execute('SELECT * FROM servers ORDER BY id')]
            meta = dict(db.execute('SELECT key,value FROM meta'))
        env = dict(x.split('=',1) for x in self.info['app']['Config'].get('Env',[]) if '=' in x)
        containers, owners, protected = {}, {}, {}
        for row in rows:
            result = self.docker('inspect','mudhut-'+row['id'],check=False)
            if result.returncode == 0:
                item=json.loads(result.stdout)[0];containers[row['id']]=item
                protected[item['Name']]={'Id':item['Id'],'StartedAt':item['State']['StartedAt']}
            settings=json.loads(row.get('applied') or row['settings'])
            try:
                st=os.stat(settings['data_path']);owners[row['id']]=[st.st_uid,st.st_gid]
            except OSError: owners[row['id']]=[1000,1000]
        for cid in self.docker('ps','-aq','--filter','label=com.docker.compose.project='+self.info['project']).split():
            item=json.loads(self.docker('inspect',cid))[0]
            if item['Config'].get('Labels',{}).get('com.docker.compose.service') != 'mudhut':
                protected[item['Name']]={'Id':item['Id'],'StartedAt':item['State']['StartedAt']}
        images={}
        for line in self.docker('image','ls','--no-trunc','--format','{{json .}}').splitlines():
            image=json.loads(line)
            if image['Tag']!='<none>':images[image['Repository']+':'+image['Tag']]=image['ID']
        return {'servers':rows,'meta':meta,'containers':containers,'owners':owners,'image_ids':images,
                'config':{'network':env.get('MUDHUT_NETWORK','mudhut'),
                          'internal_url':env.get('MUDHUT_INTERNAL_URL','http://mudhut:8080'),
                          'servers_root':env.get('MUDHUT_SERVERS_ROOT','/servers')}}, protected

    def protected_now(self, baseline):
        current={}
        for name in baseline:
            result=self.docker('inspect',name,check=False)
            if result.returncode:
                current[name]={'missing':True};continue
            item=json.loads(result.stdout)[0]
            current[name]={'Id':item['Id'],'StartedAt':item['State']['StartedAt']}
        return current

    def fingerprint(self, payload):
        # Player logins can change during review; game generation inputs may not.
        relevant={'servers':payload['servers'],'meta':{k:payload['meta'].get(k) for k in
            ('domain','eula_accepted_at','cf_api_key','ai_url','push_url','activity_url')},'owners':payload['owners']}
        return hashlib.sha256(json.dumps(relevant,sort_keys=True).encode()).hexdigest()

    def shadow(self):
        if self.state.exists(): raise ValueError('Use a new, unique cutover state directory')
        self.state.mkdir(mode=0o700,parents=True)
        app=json.loads(self.docker('inspect',self.args.app))[0]
        labels=app['Config'].get('Labels') or {}
        project=labels.get('com.docker.compose.project')
        if labels.get('com.docker.compose.service')!='mudhut' or not project or app['State']['Status']!='running':
            raise ValueError('Select the running Compose Mudhut service explicitly')
        for dest, suffix in [('/data','data'),('/stacks','stacks')]:
            source=next((m['Source'] for m in app['Mounts'] if m['Destination']==dest and m['Type']=='bind'),None)
            if source is None or Path(source).resolve()!=self.directory/suffix:
                raise ValueError('This pack requires conventional bind-mounted data/stacks under --directory; do not guess paths')
        self.info={'project':project,'app':app,'compose_sha':digest(self.directory/'docker-compose.yml'),
                   'env_sha':digest(self.directory/'.env') if (self.directory/'.env').is_file() else None}
        manifest=verify_bundle(self.args.bundle)
        self.docker('load','--input',str(self.args.bundle/'mudhut-image.tar'))
        self.info.update(image=self.loaded_image(self.args.bundle,manifest['image']),
                         archive_image=manifest['image'],version=manifest['version'],origins=allow_origins(self.args.allow_origin))
        copy_state(self.directory,self.state/'before-shadow')
        payload, protected=self.private_input(self.state/'before-shadow')
        required=required_origins(payload['meta'])
        self.info.update(required_origins=required,
                         input_sha=self.fingerprint(payload),protected=protected)
        roots={payload['config']['servers_root']}
        for row in payload['servers']:
            roots.add(str(Path(json.loads(row.get('applied') or row['settings'])['data_path'])))
        mounts=[]
        # Exact world paths are read-only for ownership/property comparison; no game data is copied or changed.
        for root in sorted(roots):
            if Path(root).is_dir(): mounts += ['--mount','type=bind,src='+root+',dst='+root+',readonly']
        output=self.docker('run','--rm','--network','none','--read-only','-i',
            '--mount','type=bind,src='+str(self.state/'before-shadow/data')+',dst=/snapshot/data,readonly',
            *mounts,'--entrypoint','python',self.info['image'],'-m','mudhut.cutover_compare',input=json.dumps(payload))
        plan=json.loads(output);write(self.state/'game-comparison.json',plan)
        self.info['has_differences']=any(r.get('error') or r.get('pending_settings') or r.get('applied_vs_running') or r.get('desired_vs_running') for r in plan)
        copy_state(self.state/'before-shadow',self.state/'shadow')
        # New shadow session/push keys; the original matching pair stays only in the private backup.
        for name in ('session.key','vapid-private.pem','vapid-public.txt'):
            (self.state/'shadow/data'/name).unlink(missing_ok=True)
        with sqlite3.connect(self.state/'shadow/data/mudhut.db') as db:
            db.execute("DELETE FROM meta WHERE key LIKE 'smtp%' OR key IN ('push_url','activity_url','alerts','access_emails')")
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='push_subscriptions'").fetchone():db.execute('DELETE FROM push_subscriptions')
        token=uuid.uuid4().hex[:12];name='mudhut-rc-shadow-'+token
        self.info.update(shadow=name,shadow_admin_port=self.args.admin_port,shadow_player_port=self.args.player_port)
        write(self.state/'state.json',self.info)
        args=['run','-d','--name',name,'--label','mudhut.cutover.shadow='+token,'--network','none',
              '--read-only','--tmpfs','/tmp:rw,nosuid,noexec,size=128m','--memory','1g','--cpus','1',
              '--security-opt','no-new-privileges:true']
        for key,value in {'MUDHUT_DOCKER':'false','MUDHUT_SCHEDULER':'false','MUDHUT_SECURE_COOKIES':'false',
            'MUDHUT_SERVERS_ROOT':'/shadow/servers','MUDHUT_BACKUPS_DIR':'/shadow/backups','MUDHUT_NETWORK':name,
            'MUDHUT_OUTBOUND_ALLOWLIST':','.join(self.info['origins'])}.items():args += ['-e',key+'='+value]
        for suffix,dest in [('data','/data'),('stacks','/stacks'),('servers','/shadow/servers'),('backups','/shadow/backups')]:
            source=self.state/'shadow'/suffix;source.mkdir(exist_ok=True)
            args += ['--mount','type=bind,src='+str(source)+',dst='+dest]
        self.docker(*args,self.info['image'])
        end=time.monotonic()+180
        while time.monotonic()<end:
            status=json.loads(self.docker('inspect',name))[0]['State']
            if status.get('Health',{}).get('Status')=='healthy':break
            if status['Status'] in ('dead','exited'):raise RuntimeError('Shadow exited; no live service was changed')
            time.sleep(1)
        else:raise RuntimeError('Shadow not healthy; no live service was changed')
        # Internal-only Docker bridges may silently ignore published ports. A
        # network-disabled shadow instead gets a host-loopback, fixed exec relay.
        with (self.state/'relay.log').open('xb') as log:
            relay=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'relay',
                '--directory',str(self.directory),'--state',str(self.state)],stdout=log,stderr=log,start_new_session=True)
        write(self.state/'relay-process.json',{'pid':relay.pid,'start':process_start(relay.pid)})
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        end=time.monotonic()+30
        while time.monotonic()<end:
            if relay.poll() is not None:raise RuntimeError('Shadow relay failed; inspect its private relay.log')
            try:
                for port,path in [(self.args.admin_port,'/api/state'),(self.args.player_port,'/play')]:
                    with opener.open(f'http://127.0.0.1:{port}{path}',timeout=2) as response:
                        if response.status!=200:raise OSError('Shadow route did not answer')
                break
            except OSError:time.sleep(.2)
        else:raise RuntimeError('Shadow is internally healthy but owner listeners are unreachable')
        write(self.state/'shadow-healthy.json',{'image':self.info['image'],'version':self.info['version'],
            'plan_sha':digest(self.state/'game-comparison.json'),'admin_port':self.args.admin_port,'player_port':self.args.player_port})
        print('Shadow healthy. Review game-comparison.json and both browser listeners through an SSH tunnel.')
        print('Configured origins requiring explicit allowlist entries: '+(', '.join(self.info['required_origins']) or 'none'))
        print('No live service, game or router was changed. No integration was automatically allowed.')

    def load(self): self.info=json.loads((self.state/'state.json').read_text())

    def relay(self):
        self.load();name=self.info['shadow']
        if not name.startswith('mudhut-rc-shadow-'):raise ValueError('Not a shadow container')
        item=json.loads(self.docker('inspect',name))[0]
        if (not item['Config'].get('Labels',{}).get('mudhut.cutover.shadow') or
            item['HostConfig']['NetworkMode']!='none'):raise ValueError('Shadow relay requires the recorded network-disabled container')
        slots=threading.BoundedSemaphore(16)
        class Handler(socketserver.BaseRequestHandler):
            def handle(handler):
                if not slots.acquire(blocking=False):return
                try:
                    port=8080 if handler.server.server_address[1]==self.info['shadow_admin_port'] else 8081
                    bridge(handler.request,['docker','exec','-i',name,'python','-u','-c',TUNNEL,str(port)])
                finally:slots.release()
        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address=False
            daemon_threads=True
        servers=[Server(('127.0.0.1',port),Handler) for port in (self.info['shadow_admin_port'],self.info['shadow_player_port'])]
        for server in servers:threading.Thread(target=server.serve_forever,daemon=True).start()
        threading.Event().wait()

    def guard(self):
        if digest(self.directory/'docker-compose.yml')!=self.info['compose_sha']:raise ValueError('Original Compose changed; start a new shadow review')
        if self.info['env_sha'] is not None and digest(self.directory/'.env')!=self.info['env_sha']:raise ValueError('Original environment changed; start a new shadow review')
        if not same_games(self.info['protected'],self.protected_now(self.info['protected'])):raise ValueError('Game/router identity or start time changed; review again')

    def cutover(self):
        self.load();self.guard()
        proof=json.loads((self.state/'shadow-healthy.json').read_text())
        if proof['image']!=self.info['image'] or proof['plan_sha']!=digest(self.state/'game-comparison.json'):raise ValueError('Shadow proof does not match the reviewed candidate/plan')
        if not self.args.shadow_reviewed:raise ValueError('Review shadow pages and comparison, then pass --shadow-reviewed')
        if self.info['has_differences'] and not self.args.accept_pending_game_differences:raise ValueError('Game differences require explicit review; next Apply can restart a game')
        current=self.app()
        if current['Id']!=self.info['app']['Id'] or current['State']['StartedAt']!=self.info['app']['State']['StartedAt']:raise ValueError('Live app changed since shadow review')
        fresh=self.state/('recheck-'+uuid.uuid4().hex[:8]);copy_state(self.directory,fresh)
        payload,_=self.private_input(fresh)
        if self.fingerprint(payload)!=self.info['input_sha']:raise ValueError('Game generation inputs changed; start a new shadow review')
        missing=set(required_origins(payload['meta']))-set(self.info['origins'])
        if missing:raise ValueError('Explicit --allow-origin entries missing from shadow stage: '+', '.join(sorted(missing)))
        override=self.state/'candidate-override.json';write(override,cutover_override(self.info['image'],self.info['origins']))
        self.verify_ports(override)
        print('WARNING: restarting Mudhut only. Games/router are not Apply targets. A later Apply may restart games.',flush=True)
        self.compose(override,'stop','mudhut')
        saved=False
        try:
            recovery=self.state/'recovery';copy_state(self.directory,recovery)
            write(recovery/'cutover-metadata.json',{'image':self.info['app']['Image'],'project':self.info['project']})
            seal(recovery);saved=True
            self.compose(override,'up','-d','--no-deps','--no-build','--pull','never','mudhut')
            self.healthy();self.guard()
            if self.app()['HostConfig']['PortBindings']!=self.info['app']['HostConfig']['PortBindings']:raise RuntimeError('Port binding changed')
        except BaseException:
            if saved:self.rollback()
            else:
                old=self.state/'recovery-before-copy-failure.json';write(old,{'services':{'mudhut':{'image':self.info['app']['Image']}}})
                self.compose(old,'up','-d','--no-deps','--no-build','--pull','never','mudhut');self.healthy()
            raise
        write(self.state/'cutover-healthy.json',{'image':self.info['image'],'games_unchanged':True,'ports_preserved':True,
              'docker_actions_enabled':False,'scheduler_enabled':False})
        print('Cutover healthy in frozen review mode. Matching DB/key backup is sealed. Original Compose/ports and games/router preserved.')
        print('Keep using the saved override for this candidate. Read the activation checklist before enabling Docker/scheduling.')

    def rollback(self):
        self.load();self.guard()
        recovery=self.state/'recovery';verify_state(recovery)
        info=json.loads((recovery/'cutover-metadata.json').read_text())
        self.docker('image','inspect',info['image'])
        stage=self.state/('restore-'+uuid.uuid4().hex[:8]);copy_state(recovery,stage)
        override=self.state/('rollback-'+uuid.uuid4().hex[:8]+'.json')
        write(override,{'services':{'mudhut':{'image':info['image']}}})
        self.verify_ports(override)
        print('WARNING: rollback restarts Mudhut only, restoring its matching DB and session key.',flush=True)
        self.compose(override,'stop','mudhut')
        quarantine=self.state/('before-rollback-'+uuid.uuid4().hex[:8]);quarantine.mkdir(mode=0o700)
        moved=[]
        try:
            for name in ('data','stacks'):
                os.replace(self.directory/name,quarantine/name);moved.append(name)
                os.replace(stage/name,self.directory/name)
            self.compose(override,'up','-d','--no-deps','--no-build','--pull','never','mudhut')
            self.healthy();self.guard()
            if self.app()['HostConfig']['PortBindings']!=self.info['app']['HostConfig']['PortBindings']:raise RuntimeError('Rollback port binding changed')
        except BaseException:
            self.compose(override,'stop','mudhut')
            for name in reversed(moved):
                if (self.directory/name).exists():os.replace(self.directory/name,stage/(name+'-failed'))
                os.replace(quarantine/name,self.directory/name)
            candidate=self.state/'candidate-override.json'
            if candidate.exists():self.compose(candidate,'up','-d','--no-deps','--no-build','--pull','never','mudhut')
            raise
        write(self.state/('rollback-healthy-'+uuid.uuid4().hex[:8]+'.json'),{'image':info['image'],'games_unchanged':True,'ports_preserved':True})
        print('Rollback healthy. Original database, session key and stacks restored together; games/router unchanged.')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation',choices=['shadow','cutover','rollback','remove-shadow','relay'])
    parser.add_argument('--directory',type=Path,required=True)
    parser.add_argument('--state',type=Path,required=True)
    parser.add_argument('--bundle',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--app',default='mudhut')
    parser.add_argument('--allow-origin',action='append',default=[])
    parser.add_argument('--admin-port',type=int,default=8198)
    parser.add_argument('--player-port',type=int,default=8199)
    parser.add_argument('--shadow-reviewed',action='store_true')
    parser.add_argument('--accept-pending-game-differences',action='store_true')
    args=parser.parse_args(argv)
    if not all(1<=p<=65535 for p in (args.admin_port,args.player_port)) or args.admin_port==args.player_port:raise ValueError('Invalid or duplicate shadow ports')
    session=Session(args)
    if args.operation=='remove-shadow':
        session.load()
        name=session.info['shadow']
        item=json.loads(session.docker('inspect',name))[0]
        if not name.startswith('mudhut-rc-shadow-') or not item['Config'].get('Labels',{}).get('mudhut.cutover.shadow'):raise ValueError('Not a recorded shadow container')
        relay=json.loads((session.state/'relay-process.json').read_text())
        cmd=Path(f"/proc/{relay['pid']}/cmdline")
        if process_start(relay['pid'])==relay['start'] and cmd.exists():
            parts=cmd.read_bytes().split(b'\0')
            if b'relay' in parts and str(session.state).encode() in parts:
                os.killpg(relay['pid'],signal.SIGTERM)
        session.docker('rm','-f',name)
        print('Only the recorded shadow container and loopback relay removed; private evidence retained.')
    else:getattr(session,args.operation)()
    return 0


if __name__=='__main__':
    try: sys.exit(main())
    except (ValueError,RuntimeError,OSError,sqlite3.Error,subprocess.SubprocessError) as error:
        print('Stopped: '+str(error),file=sys.stderr);sys.exit(1)
