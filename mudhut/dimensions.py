"""Bounded passive dimension candidates. A candidate is never permission to build."""
import gzip
import io
import itertools
import json
import os
import re
import struct
import zipfile
import zlib
from pathlib import Path
from .worlds import dimension

MAX_FILE=64*1024*1024
MAX_MEMBER=1024*1024
MAX_NBT=8*1024*1024
MAX_CANDIDATES=128


def linked(path):
    return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()


def safe(path, root):
    path,root=Path(path),Path(root)
    try:
        if not path.resolve().is_relative_to(root.resolve()):return False
        return not any(linked(p) for p in [path,*path.parents])
    except OSError:return False


def walk(root, limit=2048):
    root=Path(root)
    if not safe(root,root):return
    n=0
    for base,dirs,files in os.walk(root,followlinks=False):
        here=Path(base)
        dirs[:]=sorted(d for d in dirs if not linked(here/d))[:128] if len(here.relative_to(root).parts)<8 else []
        for name in sorted(files):
            n+=1
            if n>limit:return
            p=here/name
            if safe(p,root):yield p


def nbt_dimensions(data):
    """Bounded NBT parser: only compound/string payloads retained; all lengths checked."""
    stream=io.BytesIO(data);nodes=[0]
    def take(n):
        if n<0 or n>MAX_NBT:raise ValueError('NBT length')
        b=stream.read(n)
        if len(b)!=n:raise ValueError('Truncated NBT')
        return b
    def number(fmt):return struct.unpack(fmt,take(struct.calcsize(fmt)))[0]
    def string():return take(number('>H')).decode('utf8')
    def tag(t,depth=0):
        nodes[0]+=1
        if depth>32 or nodes[0]>100000:raise ValueError('NBT budget')
        if t in (1,2,3,4,5,6):take({1:1,2:2,3:4,4:8,5:4,6:8}[t]);return None
        if t==8:return string()
        if t in (7,11,12):take(number('>i')*{7:1,11:4,12:8}[t]);return None
        if t==9:
            inner,n=number('>B'),number('>i')
            if n<0 or n>100000:raise ValueError('NBT list')
            for _ in range(n):tag(inner,depth+1)
            return None
        if t==10:
            result={}
            while True:
                inner=number('>B')
                if inner==0:return result
                name=string();result[name]=tag(inner,depth+1)
        raise ValueError('Unknown NBT tag')
    if number('>B')!=10:raise ValueError('NBT root')
    string();root=tag(10)
    return list((root.get('Data',{}).get('WorldGenSettings',{}).get('dimensions',{}) or {}).keys())


def candidates(server, level='world', version='1.21.1', logs=''):
    root=Path(server);world=root/level;found={};notes=[]
    def add(name,source):
        try:dimension(name)
        except (ValueError,TypeError):return
        if len(name)>160 or len(found)>=MAX_CANDIDATES:return
        found.setdefault(name,{'dimension':name,'sources':[],'confirmed':False,'status':'not confirmed','suggested_radius':2000 if name=='minecraft:overworld' else 1000 if name=='minecraft:the_nether' else 500})
        if source not in found[name]['sources']:found[name]['sources'].append(source)
    for d in ('overworld','the_nether','the_end'):add('minecraft:'+d,'vanilla candidate ('+version+')')
    if not safe(world,root):return list(found.values()),['Unsafe world path; passive scan refused']
    dat=world/'level.dat'
    if safe(dat,root) and dat.is_file() and dat.stat().st_size<=MAX_NBT:
        try:
            with gzip.open(dat,'rb') as f:data=f.read(MAX_NBT+1)
            if len(data)>MAX_NBT:raise ValueError('NBT size')
            for name in nbt_dimensions(data):add(name,'level.dat registry')
        except (OSError,ValueError,EOFError,UnicodeError,AttributeError,zlib.error):notes.append('level.dat registry unavailable or exceeds limits')
    dims=world/'dimensions'
    # Folder names can be discovered before any region files exist.
    if safe(dims,root):
        count=0
        for base,dirs,_ in os.walk(dims,followlinks=False):
            dirs[:]=[d for d in sorted(dirs)[:128] if not linked(Path(base)/d)]
            rel=Path(base).relative_to(dims).parts
            count+=1
            if count>2048:notes.append('Dimension folder scan limit reached');break
            if len(rel)>=2 and (not dirs or any(d in ('region','entities','poi','data') for d in dirs)):
                add(rel[0]+':'+ '/'.join(rel[1:]),'dimension folder')
                dirs[:]=[d for d in dirs if d not in ('region','entities','poi','data')]
            if len(rel)>=6:dirs[:]=[]
    def member(name,raw,source):
        m=re.fullmatch(r'data/([a-z0-9_.-]+)/dimension/([a-z0-9_./-]+)\.json',name)
        if not m:return
        try:
            if isinstance(json.loads(raw),dict):add(m[1]+':'+m[2],source)
        except (ValueError,UnicodeError):notes.append('Unreadable dimension JSON')
    files=list(itertools.islice(walk(world/'datapacks'),2048))
    files+=list(itertools.islice(walk(root/'mods'),256))
    budget=0;members=0;read_bytes=0
    for p in files:
        try:
            if not safe(p,root):continue
            size=p.stat().st_size
            if p.suffix=='.json' and size<=MAX_MEMBER and 'datapacks' in p.parts:
                rel=p.relative_to(world/'datapacks').parts
                if len(rel)>1 and read_bytes+size<=32*1024*1024:
                    read_bytes+=size;member('/'.join(rel[1:]),p.read_bytes(),'world datapack JSON')
            elif p.suffix in ('.jar','.zip') and size<=MAX_FILE and budget+size<=512*1024*1024:
                budget+=size
                with zipfile.ZipFile(p) as z:
                    infos=z.infolist()
                    if len(infos)>100000:notes.append('Archive member limit reached');continue
                    for entry in infos:
                        if not re.fullmatch(r'data/[a-z0-9_.-]+/dimension/[a-z0-9_./-]+\.json',entry.filename):continue
                        members+=1
                        if members>512:break
                        if entry.file_size>MAX_MEMBER or (entry.external_attr>>16)&0o170000==0o120000:continue
                        if read_bytes+entry.file_size>32*1024*1024:notes.append('JSON read budget reached');continue
                        read_bytes+=entry.file_size
                        with z.open(entry) as f:raw=f.read(MAX_MEMBER+1)
                        if len(raw)<=MAX_MEMBER:member(entry.filename,raw,'mod jar JSON' if p.suffix=='.jar' else 'datapack ZIP')
            elif p.suffix in ('.jar','.zip'):notes.append('Archive inspection size budget reached')
        except (OSError,ValueError,zipfile.BadZipFile,RuntimeError):notes.append('Unreadable dimension archive')
    for name in re.findall(r'Saving chunks for level [^\n]*?/([a-z0-9_.-]+:[a-z0-9_./-]+)',logs[-262144:]):add(name,'shutdown log')
    return sorted(found.values(),key=lambda d:d['dimension']),list(dict.fromkeys(notes))


class ServerNotAnswering(RuntimeError):
    """Every probe got no reply: the console was not reachable, so nothing can be said about any dimension."""


def confirm(items, command, progress=lambda m:None):
    silent=0
    for item in items:
        name=dimension(item['dimension']);progress('Checking dimension '+name)
        reply=command('execute in '+name+' run time query gametime')
        if reply is None:
            silent+=1
            item['confirmed']=False;item['status']='server not answering'
        else:
            clean=re.sub(r'§.','',reply).strip()
            item['confirmed']=bool(re.fullmatch(r'The time is \d+\s*',clean))
            item['status']='confirmed' if item['confirmed'] else 'not confirmed'
        item['probe']='execute in / time query gametime'
    if items and silent==len(items):
        raise ServerNotAnswering('The server did not answer on its console, so no dimension could be checked. '
                                 'Wait until it has finished starting (the log says Done), then press Discover dimensions again.')
    return items
