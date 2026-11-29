"""Durable world plan data and local-time schedule arithmetic; no Docker side effects."""
import datetime as dt
import json
import math
import time
from zoneinfo import ZoneInfo
from . import worlds


def wall(day, clock, zone):
    """First occurrence on a fold; move a nonexistent spring minute forward."""
    hour,minute=map(int,clock.split(':'))
    naive=dt.datetime.combine(day,dt.time(hour,minute))
    tz=ZoneInfo(zone)
    for _ in range(181):
        local=naive.replace(tzinfo=tz,fold=0)
        stamp=local.timestamp()
        if dt.datetime.fromtimestamp(stamp,tz).replace(tzinfo=None)==naive:return stamp
        naive+=dt.timedelta(minutes=1)
    raise ValueError('No valid local time')


def next_time(spec, zone, after):
    local=dt.datetime.fromtimestamp(after,ZoneInfo(zone))
    if spec['mode']=='once':
        date=dt.datetime.fromisoformat(spec['at'])
        if date.tzinfo:raise ValueError('Use a local date/time without an offset')
        return wall(date.date(),date.strftime('%H:%M'),zone)
    for offset in range(9):
        day=local.date()+dt.timedelta(days=offset)
        if spec['mode']=='weekly' and day.weekday()!=spec['weekday']:continue
        stamp=wall(day,spec['time'],zone)
        if stamp>after:return stamp
    raise ValueError('No next run')


def window_end(spec, zone, start):
    if not spec.get('end'):return None
    date=dt.datetime.fromtimestamp(start,ZoneInfo(zone)).date()
    end=wall(date,spec['end'],zone)
    return end if end>start else wall(date+dt.timedelta(days=1),spec['end'],zone)


def targets(values):
    if not 0<=len(values)<=32:raise ValueError('Choose at most 32 dimensions')
    result=[];seen=set()
    for item in values:
        d=worlds.dimension(item['dimension'])
        if len(d)>160 or d in seen:raise ValueError('Dimensions must be unique')
        seen.add(d)
        x,z,r=item.get('x',0),item.get('z',0),item['radius']
        if any(type(v) not in (float,int) or not math.isfinite(v) for v in (x,z,r)):raise ValueError('Finite coordinates required')
        if type(r)!=int or not 1<=r<=1000000 or abs(x)+r>29999984 or abs(z)+r>29999984:raise ValueError('Invalid radius or Minecraft coordinates')
        if item.get('shape','square')!='square':raise ValueError('Plans use square targets')
        entry=dict(dimension=d,x=x,z=z,radius=r,shape='square')
        old=item.get('from_radius')
        if old:
            # Growing something already built: only the new ring is built, around the same centre.
            if type(old)!=int or not 1<=old<r:raise ValueError('The size to grow from must be a whole number smaller than the new size')
            if x!=int(x) or z!=int(z):raise ValueError('Growing needs a whole-number centre')
            entry.update(x=int(x),z=int(z),from_radius=old)
        result.append(entry)
    return result


class Store:
    def __init__(self,db):self.db=db
    def get(self,sid):
        row=self.db.one('SELECT * FROM world_plans WHERE server_id=?',(sid,))
        return json.loads(row['document']) if row else {'targets':[],'progress':{},'state':'draft','message':'No plan saved'}
    def save(self,sid,values):
        old=self.get(sid);values=targets(values)
        progress={}
        for t in values:
            if t in old['targets']:progress[t['dimension']]=old['progress'].get(t['dimension'],{})
        doc={'targets':values,'progress':progress,'state':'ready','message':'Plan saved'}
        self.put(sid,doc);return doc
    def put(self,sid,doc):
        self.db.x('INSERT INTO world_plans(server_id,document) VALUES(?,?) ON CONFLICT(server_id) DO UPDATE SET document=excluded.document',(sid,json.dumps(doc)))
    def checkpoint(self,sid,dim,state,percent,message):
        doc=self.get(sid);doc['progress'][dim]={'state':state,'percent':percent}
        doc.update(state='running',message=message);self.put(sid,doc)
    def view(self,sid):
        row=self.db.one('SELECT * FROM world_schedules WHERE server_id=?',(sid,))
        schedule=dict(row) if row else None
        if schedule:schedule['spec']=json.loads(schedule['spec'])
        history=[dict(r) for r in self.db.q('SELECT * FROM world_plan_runs WHERE server_id=? ORDER BY id DESC LIMIT 20',(sid,))]
        return {'plan':self.get(sid),'schedule':schedule,'runs':history}


def guard_state(meminfo, loadavg, *, min_memory=4*1024**3, max_load=None):
    import re,os
    m=re.search(r'^MemAvailable:\s+(\d+) kB$',meminfo,re.M)
    if not m:return 'Host guard cannot verify available memory'
    if int(m[1])*1024<min_memory:return 'Host memory pressure'
    try:
        load=float(loadavg.split()[0])
        if not math.isfinite(load):raise ValueError()
    except (ValueError,IndexError):return 'Host guard cannot verify load'
    if load>(max_load or max(4,(os.cpu_count() or 1)*1.5)):return 'Host load is high'
    return None
