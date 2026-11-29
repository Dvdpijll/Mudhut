"""Small, passive Linux readings as visible from the app container, never host control."""
import os
from pathlib import Path

FIELDS = ('cpu_pct','load1','ram_used','ram_available','ram_total','swap_used','swap_total',
          'servers_free','servers_total','backups_free','backups_total','rx_bps','tx_bps')

def parse(stat='', load='', mem='', net=''):
    out = {}
    try:
        # guest/guest_nice are already included in user/nice.
        v = [int(x) for x in next(s for s in stat.splitlines() if s.startswith('cpu ')).split()[1:9]]
        if len(v) >= 4 and min(v) >= 0: out['cpu_counter'] = (sum(v), v[3] + (v[4] if len(v)>4 else 0))
    except (ValueError, StopIteration): pass
    try:
        n=float(load.split()[0])
        if 0 <= n < float('inf'): out['load1']=n
    except (ValueError, IndexError): pass
    m={}
    for line in mem.splitlines():
        try:
            k,v=line.split(':',1); parts=v.split()
            if len(parts)==2 and parts[1]=='kB' and int(parts[0])>=0: m[k]=int(parts[0])*1024
        except (ValueError, IndexError): pass
    if m.get('MemTotal',0)>0:
        out['ram_total']=m['MemTotal']
        if 'MemAvailable' in m and m['MemAvailable']<=m['MemTotal']:
            out.update(ram_available=m['MemAvailable'],ram_used=m['MemTotal']-m['MemAvailable'])
    if 'SwapTotal' in m and 'SwapFree' in m and m['SwapFree']<=m['SwapTotal']:
        out.update(swap_total=m['SwapTotal'],swap_used=m['SwapTotal']-m['SwapFree'])
    rx=tx=0; found=False
    for line in net.splitlines():
        if ':' not in line: continue
        name,values=line.split(':',1)
        if name.strip()=='lo': continue
        try:
            v=values.split(); r,t=int(v[0]),int(v[8])
            if r<0 or t<0: continue
            rx+=r;tx+=t;found=True
        except (ValueError, IndexError): pass
    if found: out['net_counter']=(rx,tx)
    return out

class Sampler:
    def __init__(self, proc=Path('/proc')):
        self.proc=proc;self.previous=None

    def read(self, now, servers, backups):
        def text(name):
            try: return (self.proc/name).read_text()[:131072]
            except (OSError,UnicodeError): return ''
        raw=parse(text('stat'),text('loadavg'),text('meminfo'),text('net/dev'))
        out={k:raw.get(k) for k in FIELDS}
        prev=self.previous
        if prev and now>prev[0] and now-prev[0]<=150:
            old=prev[1]; span=now-prev[0]
            if 'cpu_counter' in raw and 'cpu_counter' in old:
                total=raw['cpu_counter'][0]-old['cpu_counter'][0]; idle=raw['cpu_counter'][1]-old['cpu_counter'][1]
                if total>0 and 0<=idle<=total: out['cpu_pct']=round(100*(total-idle)/total,2)
            if 'net_counter' in raw and 'net_counter' in old:
                for i,k in enumerate(('rx_bps','tx_bps')):
                    delta=raw['net_counter'][i]-old['net_counter'][i]
                    if delta>=0:out[k]=round(delta/span,2)
        self.previous=(now,raw)
        for name,path in (('servers',servers),('backups',backups)):
            try:
                v=os.statvfs(path)
                out[name+'_free']=v.f_bavail*v.f_frsize;out[name+'_total']=v.f_blocks*v.f_frsize
            except (OSError,AttributeError): pass
        return out
