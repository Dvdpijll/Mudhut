"""Bounded read-only world stats. Private cached UUIDs never enter public responses."""
import copy
import datetime as dt
import hashlib
import itertools
import json
import math
import re
import threading
import time
from pathlib import Path

UUID=re.compile(r'^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$')
MAX_FILE=1024*1024
MAX_FILES=1000
MAX_BYTES=32*1024*1024
MAX_CACHE_BYTES=64*1024*1024
TTL=300
NUMBERS=('play_seconds','deaths','mobs_killed','blocks_mined','items_crafted','distance_m')


def number(v):
    try:return min(float(v),1e15) if type(v) in (int,float) and math.isfinite(v) and v>=0 else 0.0
    except (ValueError,OverflowError):return 0.0


def label(key):
    if not isinstance(key,str):return ''
    raw=key[:200]
    if not re.fullmatch(r'[a-zA-Z0-9_.-]+:[a-zA-Z0-9_./-]+',raw):return raw
    mod,thing=raw.split(':',1)
    tidy=lambda x:re.sub(r'[_./-]+',' ',x).strip().title()
    return tidy(thing)+(f' ({tidy(mod)})' if mod!='minecraft' else '')


def entries(values,limit=200):
    return [{'key':k,'label':label(k),'value':v} for k,v in sorted(values.items(),key=lambda kv:(-kv[1],kv[0]))[:limit]]


def parse_stats(doc):
    if not isinstance(doc,dict) or not isinstance(doc.get('stats'),dict):
        return None
    categories={}
    for cat,values in itertools.islice(doc['stats'].items(),256):
        if not isinstance(values,dict):continue
        categories[str(cat)[:200]]={str(k)[:200]:number(v) for k,v in itertools.islice(values.items(),10000)}
    custom=categories.get('minecraft:custom',{})
    mined=categories.get('minecraft:mined',{});killed=categories.get('minecraft:killed',{});crafted=categories.get('minecraft:crafted',{})
    distances={
        'walk':sum(custom.get('minecraft:'+k,0) for k in ['walk_one_cm','sprint_one_cm','crouch_one_cm','walk_on_water_one_cm','walk_under_water_one_cm'])/100,
        'fly':custom.get('minecraft:fly_one_cm',0)/100,
        'swim':custom.get('minecraft:swim_one_cm',0)/100,
        'elytra':custom.get('minecraft:aviate_one_cm',0)/100}
    mod={}
    for cat,values in categories.items():
        for key,value in values.items():
            if value and (not cat.startswith('minecraft:') or not key.startswith('minecraft:')):
                mod[cat+' / '+key]=value
    return {'play_seconds':next((custom[k]/20 for k in ['minecraft:play_time','minecraft:play_one_minute'] if k in custom),0),
            'deaths':custom.get('minecraft:deaths',0),'mobs_killed':custom.get('minecraft:mob_kills',sum(killed.values())),
            'blocks_mined':sum(mined.values()),'items_crafted':sum(crafted.values()),'distance_m':sum(distances.values()),
            'distances_m':distances,'mined':mined,'killed':killed,'crafted':crafted,
            'mod_stats':[{'key':key,'label':' / '.join(label(p) for p in key.split(' / ')),'value':value} for key,value in sorted(mod.items(),key=lambda x:-x[1])[:200]],
            'advancements':[],'advancement_count':0,'last_seen':None,'furthest':{}}


def advancements(doc):
    out=[]
    if not isinstance(doc,dict):return out
    for key,value in itertools.islice(doc.items(),10000):
        if not isinstance(value,dict) or value.get('done') is not True:continue
        dates=[]
        criteria=value.get('criteria',{})
        if isinstance(criteria,dict):
            for raw in itertools.islice(criteria.values(),1000):
                if not isinstance(raw,str) or len(raw)>64:continue
                try:
                    date=dt.datetime.fromisoformat(raw.replace('Z','+00:00'))
                    if date.tzinfo is not None:dates.append(date.timestamp())
                except (ValueError,OverflowError,OSError):pass
        out.append({'key':str(key)[:200],'label':label(str(key)), 'at':max(dates) if dates else None})
    return sorted(out,key=lambda a:-(a['at'] or 0))


class Reader:
    """Caches each world's parsed stats for TTL seconds.

    background=True (the app): once a world has been read, a page never waits for the disk again - an
    expired or invalidated entry is served as it is while one thread per world re-reads it. Reading a
    big world's files off a cold disk takes seconds, and the player page used to stall on it every 5 minutes.
    Only the very first read of a world blocks."""
    def __init__(self,background=False):
        self.cache={};self.lock=threading.RLock();self.reads=0
        self.background=background;self.refreshing={};self.reading=set();self.worker=None

    def invalidate(self,path):
        with self.lock:
            hit=self.cache.get(str(path))
            if self.background and hit:
                self.cache[str(path)]=(float('-inf'),hit[1]);self._refresh(path)
            else:self.cache.pop(str(path),None)

    def get(self,path,now=None):
        now=time.time() if now is None else now
        with self.lock:
            hit=self.cache.get(str(path))
            if hit and now-hit[0]<TTL:return hit[1]
            if hit and self.background:
                if str(path) not in self.reading:self._refresh(path)   # a read already under way will bring the new copy
                return hit[1]
        return self._load(path,now)       # read outside the lock: one slow world doesn't hold up the others

    def _load(self,path,now=None):
        value=self.read(Path(path))
        now=time.time() if now is None else now
        with self.lock:
            self.reads+=1
            self.cache.pop(str(path),None)
            while self.cache and (len(self.cache)>=128 or sum(v[1].get('_bytes',0) for v in self.cache.values())+value.get('_bytes',0)>MAX_CACHE_BYTES):
                self.cache.pop(next(iter(self.cache)))
            value['_read_at']=now
            self.cache[str(path)]=(now,value)
        return value

    def _refresh(self,path):
        """Queue one world for a background re-read. One worker reads the queue in turn: twenty worlds
        re-read at once would fight the page that asked for them over the CPU and the disk. Caller holds the lock."""
        self.refreshing.setdefault(str(path),path)
        if self.worker is None or not self.worker.is_alive():
            self.worker=threading.Thread(target=self._work,name='stats-refresh',daemon=True);self.worker.start()

    def _work(self):
        while True:
            with self.lock:
                if not self.refreshing:self.worker=None;return
                path=self.refreshing.pop(next(iter(self.refreshing)))   # off the queue first: a save during the read queues it again
                self.reading.add(str(path))
            try:self._load(path)
            except Exception:pass          # read() already turns bad files into notes; keep serving the old copy
            finally:
                with self.lock:self.reading.discard(str(path))

    def settle(self,timeout=10):
        """Wait for background re-reads to finish (tests)."""
        with self.lock:worker=self.worker
        if worker:worker.join(timeout)

    def read(self,root):
        notes={};budget=0;players={};names={}
        def note(kind):notes[kind]=notes.get(kind,0)+1
        def safe(p):
            try:
                return p.resolve().is_relative_to(root.resolve()) and not any(q.is_symlink() for q in [p,*p.parents] if q==root or root in q.parents)
            except OSError:return False
        def read(p,optional=True):
            nonlocal budget
            try:
                if not safe(p):note('unsafe files skipped');return None
                if not p.exists():return None
                if p.stat().st_size>MAX_FILE or budget+p.stat().st_size>MAX_BYTES:
                    note('oversized files or read budget skipped');return None
                with p.open('rb') as f:raw=f.read(MAX_FILE+1)
                budget+=len(raw)
                if len(raw)>MAX_FILE:note('oversized files skipped');return None
                return json.loads(raw)
            except (OSError,ValueError,RecursionError):note('unreadable or corrupt JSON files skipped');return None
        level='world';props=root/'server.properties'
        try:
            if not safe(props) or props.stat().st_size>131072:raise ValueError()
            for line in props.read_text(encoding='utf-8',errors='replace').splitlines():
                if line.startswith('level-name='):
                    level=line.split('=',1)[1].strip()
                    if not level or level in ('.','..') or '\x00' in level or '\\' in level or Path(level).anchor or '..' in Path(level).parts:
                        return {'players':{},'notes':['World level-name is not supported.']}
        except FileNotFoundError:pass
        except (OSError,ValueError):return {'players':{},'notes':['World properties are unavailable or unsafe.']}
        world=root/level
        cache=read(root/'usercache.json')
        for item in itertools.islice(cache if isinstance(cache,list) else [],MAX_FILES):
            if isinstance(item,dict) and UUID.fullmatch(str(item.get('uuid','')).lower()) and isinstance(item.get('name'),str):
                names[item['uuid'].lower()]=item['name'][:32]
        def files(folder):
            if not safe(folder):note('unsafe folders skipped');return []
            try:
                found=[p for p in itertools.islice(folder.iterdir(),MAX_FILES+1)]
                if len(found)>MAX_FILES:note('file count limit reached')
                return [p for p in found[:MAX_FILES] if p.suffix=='.json']
            except OSError:return []
        for folder in [world/'players/stats',world/'stats']:
            for p in files(folder):
                key=p.stem.lower()
                if not UUID.fullmatch(key):note('Legacy name-based stats are not supported');continue
                if key in players:continue
                doc=read(p)
                if doc is None:continue
                parsed=parse_stats(doc)
                if parsed is None:note('Legacy or unsupported stats format');continue
                players[key]=parsed
        for folder in [world/'players/advancements',world/'advancements']:
            for p in files(folder):
                key=p.stem.lower()
                if not UUID.fullmatch(key):continue
                value=advancements(read(p))
                if value:
                    player=players.setdefault(key,parse_stats({'stats':{}}))
                    player['advancements']=value;player['advancement_count']=len(value)
        for key,name in names.items():
            players.setdefault(key,parse_stats({'stats':{}}))['name']=name
        return {'players':players,'notes':[f'{kind}: {count}' for kind,count in notes.items()], '_bytes':budget}


def view(reader,db,sid,path,admin=False,now=None):
    """Reapply privacy on every request, independently of the file-cache lifetime."""
    raw=reader.get(path,now);notes=list(raw['notes'])
    # Each player is changed below (names, ids, popped categories, 'furthest'), never the lists and dicts it
    # only reads: a shallow copy per player keeps the cache clean. A deepcopy of every world's stats cost ~0.5s a page.
    players={k:{**p,'furthest':dict(p['furthest'])} for k,p in raw['players'].items()}
    aliases={};hidden=set()
    for p in db.q('SELECT mc_uuid,mc_name,proven_at,stats_hidden FROM players'):
        key=p['mc_uuid'].lower()
        if p['proven_at'] and p['stats_hidden']:hidden.add(key)
        if key and p['mc_name']:
            aliases[p['mc_name'].lower()]=key
            if key in players:players[key]['name']=p['mc_name']
    for p in db.q('SELECT uuid,name FROM player_names'):
        aliases[p['name'].lower()]=p['uuid'].lower()
    for key,p in players.items():
        if p.get('name'):aliases[p['name'].lower()]=key
    def named(name):
        key=aliases.get(name.lower(),'name:'+name.lower())
        return key,players.setdefault(key,{**parse_stats({'stats':{}}),'name':name})
    for seen in db.q('SELECT name,last_seen FROM player_seen WHERE server_id=?',(sid,)):
        key,p=named(seen['name']);p['last_seen']=max(p['last_seen'] or 0,seen['last_seen'])
    sampled={}
    for sample in db.q('SELECT name,sum(seconds) AS seconds FROM playtime WHERE server_id=? GROUP BY lower(name)',(sid,)):
        key,p=named(sample['name'])
        sampled[key]=sampled.get(key,0)+number(sample['seconds'])
    for key,seconds in sampled.items():
        # Save lag can leave the file behind Mudhut's observed playtime.
        players[key]['play_seconds']=max(players[key]['play_seconds'],seconds)
    for e in db.q('SELECT dimension,player,distance FROM exploration WHERE server_id=?',(sid,)):
        key,p=named(e['player']);p['furthest'][e['dimension']]=max(p['furthest'].get(e['dimension'],0),number(e['distance']))
    totals={key:sum(p[key] for p in players.values()) for key in NUMBERS}
    totals['players']=len(players)
    totals['distances_m']={k:sum(p['distances_m'][k] for p in players.values()) for k in ['walk','fly','swim','elytra']}
    top={category:{} for category in ['mined','killed']}
    for p in players.values():
        for category in top:
            for k,v in p[category].items():top[category][k]=top[category].get(k,0)+v
    visible=[];by_key={}
    for key,p in players.items():
        if not admin and (key in hidden or (hidden and key.startswith('name:'))):continue
        by_key[key]=p
        p['id']=hashlib.sha256((sid+'|'+key).encode()).hexdigest()[:24]
        p.setdefault('name','Unknown player')
        p['hidden']=key in hidden
        for category in ['mined','killed','crafted']:p['top_'+category]=entries(p.pop(category))
        visible.append(p)
    visible.sort(key=lambda p:(-p['play_seconds'],p['name'].lower()))
    def board(rows):return [{'id':p['id'],'name':p['name'],'value':v} for p,v in sorted(rows,key=lambda r:(-r[1],r[0]['name'].lower())) if v>0][:10]
    boards={k:board([(p,p[k]) for p in visible]) for k in ['play_seconds','blocks_mined','deaths','mobs_killed','items_crafted','distance_m']}
    since=dt.datetime.fromtimestamp((time.time() if now is None else now)-7*86400,dt.timezone.utc).strftime('%Y-%m-%d')
    week={}
    for r in db.q('SELECT name,sum(seconds) AS seconds FROM playtime WHERE server_id=? AND day>=? GROUP BY lower(name)',(sid,since)):
        key=aliases.get(r['name'].lower(),'name:'+r['name'].lower());week[key]=week.get(key,0)+number(r['seconds'])
    boards['week_play_seconds']=board([(by_key[k],v) for k,v in week.items() if k in by_key])
    dims={dim for p in visible for dim in p['furthest']}
    boards['furthest']={dim:[{'id':p['id'],'name':p['name'],'value':p['furthest'][dim]} for p in sorted([p for p in visible if dim in p['furthest']],key=lambda p:-p['furthest'][dim])[:10]] for dim in sorted(dims)}
    built=[{'dimension':r['dimension'],'radius':r['radius'],'shape':r['shape'],'area_blocks':(math.pi if r['shape']=='circle' else 4)*r['radius']**2} for r in db.q('SELECT dimension,radius,shape FROM built_areas WHERE server_id=?',(sid,))]
    return {'totals':totals,'top_mined':entries(top['mined'],10),'top_killed':entries(top['killed'],10),
            'leaderboards':boards,'players':visible,'built':built,'notes':notes,
            'refreshed_at':raw['_read_at'],
            'exploration_note':'Furthest sampled reach from the recorded build centre; square builds use square distance. No live positions are collected by these pages.'}
