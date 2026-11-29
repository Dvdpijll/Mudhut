"""CurseForge mods: explicit MC/loader files, pinned dependencies, no key export."""
import re
from . import packs, mods
from .models import CustomMod

API = 'https://api.curseforge.com/v1'
LOADERS = {'FORGE':1, 'FABRIC':4, 'QUILT':5, 'NEOFORGE':6}


def _get(path, key, params=None):
    return packs._get(API + path, headers=packs._cf_headers(key), params=params)


def loader(kind):
    if kind not in LOADERS:
        raise mods.ModError('CurseForge mods need Fabric, Quilt, Forge or NeoForge')
    return LOADERS[kind]


def search(query, mc, kind, key, get=None):
    get = get or _get
    data = get('/mods/search', key, {'gameId':432,'classId':6,'gameVersion':mc,'modLoaderType':loader(kind),
                                   'searchFilter':query,'pageSize':20,'sortField':2,'sortOrder':'desc'})
    return mods.exact_first([{'id':str(m['id']), 'slug':m['slug'], 'title':m['name'], 'summary':m.get('summary',''),
             'author':', '.join(a['name'] for a in m.get('authors',[])[:2] if a.get('name')),
             'downloads':int(m.get('downloadCount') or 0),
             'icon':(m.get('logo') or {}).get('thumbnailUrl'), 'source':'curseforge',
             'blocked':m.get('allowModDistribution') is False} for m in data['data']], query)


def _before_fabric(mc):
    """Minecraft before 1.14, when Forge was the only mod loader."""
    m = re.fullmatch(r'1\.(\d+)(?:\.\d+)?', mc or '')
    return bool(m) and int(m.group(1)) < 14


def file_loaders(file, mc, kind):
    """The loaders a file is for. An untagged file from before 1.14 (see compatible) is a Forge file."""
    tagged = [v.lower() for v in file.get('gameVersions', []) if v.lower() in ('forge', 'neoforge', 'fabric', 'quilt')]
    if not tagged and kind.upper() == 'FORGE' and _before_fabric(mc) and compatible(file, mc, kind):
        return ['forge']
    return tagged


def compatible(file, mc, kind):
    versions = file.get('gameVersions', [])
    kinds = {v.lower() for v in versions}
    # Files uploaded before loaders were tagged (most 1.12.2 mods) list only the Minecraft version.
    # Back then Forge was the only loader, and CurseForge's own loader filter counts them as Forge too.
    untagged_forge = kind.upper() == 'FORGE' and _before_fabric(mc) and not kinds & {'forge', 'neoforge', 'fabric', 'quilt', 'liteloader', 'rift'}
    return mc in versions and (kind.lower() in kinds or untagged_forge) and file.get('isAvailable',True)


def files(project, mc, kind, key, get=None):
    get = get or _get
    project = str(project).removeprefix('cf-')
    if not re.fullmatch(r'\d{1,12}', project):
        raise mods.ModError('Choose a numeric CurseForge project ID')
    out = []
    for index in range(0,10000,50):
        data = get(f'/mods/{project}/files',key,{'gameVersion':mc,'modLoaderType':loader(kind),'pageSize':50,'index':index})
        batch=data['data']
        out += [f for f in batch if compatible(f,mc,kind)]
        pg=data.get('pagination',{})
        if len(batch)<50 or index+len(batch)>=pg.get('totalCount',10000): break
    return sorted(out,key=lambda f:(f.get('releaseType',1)!=1, -int(f['id'])))


def versions_of(project, mc, kind, key, get=None):
    """Every compatible file of one project in the same shape mods.versions_of gives for Modrinth."""
    return [{'id':str(f['id']), 'version_number':(f.get('displayName') or f['fileName'])[:60], 'name':f['fileName'][:100],
             'channel':{1:'release',2:'beta',3:'alpha'}.get(f.get('releaseType'),'release'),
             'game_versions':[v for v in f.get('gameVersions',[]) if re.fullmatch(r'1\.\d+(?:\.\d+)?',v)][:40],
             'loaders':file_loaders(f,mc,kind),
             'date':f.get('fileDate',''), 'blocked':not bool(f.get('downloadUrl'))}
            for f in sorted(files(project,mc,kind,key,get),key=lambda f:-int(f['id']))]


def resolve(project, mc, kind, key, file_id='', get=None):
    get=get or _get
    pid=str(project).removeprefix('cf-')
    if not re.fullmatch(r'\d{1,12}',pid): raise mods.ModError('Invalid CurseForge project ID')
    p=get('/mods/'+pid,key)['data']
    if p.get('classId',6)!=6 or p.get('gameId',432)!=432:
        raise mods.ModError('Choose a Minecraft mod, not a modpack or resource pack')
    if file_id:
        if not re.fullmatch(r'\d{1,12}',str(file_id)): raise mods.ModError('Invalid CurseForge file ID')
        f=get(f'/mods/{pid}/files/{file_id}',key)['data']
        if str(f.get('modId',pid))!=pid or not compatible(f,mc,kind):
            raise mods.ModError('That file does not match this Minecraft version and loader')
    else:
        choices=files(pid,mc,kind,key,get)
        if not choices: raise mods.ModError(f"{p['name']} has no matching file for {mc} / {kind}")
        f=choices[0]
    sha1=next((h['value'].lower() for h in f.get('hashes',[]) if h['algo']==1),'')
    if not re.fullmatch(r'[a-f0-9]{40}',sha1): raise mods.ModError('CurseForge file has no SHA-1; cannot safely pin it')
    blocked = p.get('allowModDistribution') is False or not f.get('downloadUrl')
    item=CustomMod(source='curseforge',project_id='cf-'+pid,version_id='cf-'+str(f['id']),
        cf_project_id=int(pid),cf_file_id=int(f['id']),slug=p['slug'],title=p['name'][:80],
        icon=((p.get('logo') or {}).get('thumbnailUrl') or '')[:300],version_number=(f.get('displayName') or f['fileName'])[:60],
        channel={1:'release',2:'beta',3:'alpha'}.get(f.get('releaseType'),'release'),
        filename=f['fileName'],url='' if blocked else f['downloadUrl'],sha1=sha1,sha512='',size=f.get('fileLength',0),
        game_versions=[v for v in f.get('gameVersions',[]) if re.fullmatch(r'(?:1\.\d+(?:\.\d+)?|2[6-9]\.\d+(?:\.\d+)?)',v)],
        loaders=file_loaders(f,mc,kind),download_blocked=blocked,
        manual_url=f"https://www.curseforge.com/minecraft/mc-mods/{p['slug']}/files/{f['id']}")
    deps=[str(d['modId']) for d in f.get('dependencies',[]) if d.get('relationType')==3]
    return item,deps


def add(current, project, mc, kind, key, file_id='', get=None, parent=''):
    """`file_id` pins that exact file (the mod is marked pinned). `parent` makes the
    project a dependency of that mod instead of something the admin picked."""
    out=list(current); have={m.project_id:m for m in current}; added=[]; visiting=set()
    def walk(pid,parent=None,depth=0,pin=''):
        if depth>20: raise mods.ModError('CurseForge dependency tree exceeds 20 levels; nothing changed')
        identity='cf-'+str(pid).removeprefix('cf-')
        if identity in visiting: raise mods.ModError('CurseForge has a cyclic required dependency; nothing changed')
        if identity in have and pin and have[identity].version_id!='cf-'+str(pin):
            # Already pulled in as someone's dependency at another file: the exact file the admin chose wins.
            old=have[identity]; item,deps=resolve(pid,mc,kind,key,pin,get)
            item=item.model_copy(update={'pinned':True,'auto':old.auto,'required_by':old.required_by,'client':old.client,'server':old.server})
            out[out.index(old)]=have[identity]=item
            visiting.add(identity)
            for dep in deps: walk(dep,item.project_id,depth+1)
            visiting.remove(identity)
            return
        if identity in have:
            old=have[identity]
            if parent and parent not in old.required_by:
                new=old.model_copy(update={'required_by':[*old.required_by,parent]})
                out[out.index(old)]=have[identity]=new
            return
        item,deps=resolve(pid,mc,kind,key,pin,get)
        if pin: item=item.model_copy(update={'pinned':True})
        if parent: item=item.model_copy(update={'auto':True,'required_by':[parent]})
        have[item.project_id]=item; out.append(item); added.append(item.title)
        visiting.add(identity)
        for dep in deps: walk(dep,item.project_id,depth+1)
        visiting.remove(identity)
    walk(project,parent or None,pin=file_id)
    if len(out)>400: raise mods.ModError('A pack may contain at most 400 mods')
    return out,added


def change_file(current,project_id,file_id,mc,kind,key,get=None):
    """The pack with one CurseForge mod switched to an exact file (pinned, so updates keep it).
    Returns (new list, titles of dependencies added)."""
    target=next((m for m in current if project_id in (m.project_id,m.slug)),None)
    if target is None: raise mods.ModError("that mod isn't in the pack")
    if target.source!='curseforge': raise mods.ModError('this mod comes from Modrinth')
    new,deps=resolve(target.cf_project_id,mc,kind,key,file_id,get)
    new=new.model_copy(update={'required_by':target.required_by,'auto':target.auto,'client':target.client,
                               'server':target.server,'pinned':True})
    out=mods.drop_unneeded([new if m.project_id==target.project_id else m for m in current],
                           target.project_id,{'cf-'+str(d) for d in deps})
    added=[]
    for dep in deps:
        out,more=add(out,dep,mc,kind,key,get=get,parent=target.project_id)
        added+=more
    if len(out)>400: raise mods.ModError('A pack may contain at most 400 mods')
    return out,added


def update_all(current,mc,kind,key,get=None):
    # Re-resolve CF roots and the full dependency tree instead of retaining obsolete edges.
    # Files the admin pinned are re-added exactly (with what they need) and never move.
    cf=[m for m in current if m.source=='curseforge']
    held=[m for m in cf if mods.keeps_pin(m,mc,kind)]
    roots=[m for m in cf if not m.auto and m not in held]
    out=[m for m in current if m.source!='curseforge']
    errors=[]
    for m in held:
        try:
            out,_=add(out,m.cf_project_id,mc,kind,key,str(m.cf_file_id),get=get)
        except (mods.ModError,packs.PackError) as e:        # keep the file as it is and say so; never abort the whole update
            errors.append({'title':m.title,'from':m.version_number,'to':None,'error':str(e)})
            if not any(x.project_id==m.project_id for x in out): out.append(m)
    for root in roots:
        out,_=add(out,root.cf_project_id,mc,kind,key,get=get)
    choices={m.project_id:m for m in cf}
    present={m.project_id for m in out}
    def keep(m):
        old=choices[m.project_id]; change={'client':old.client,'server':old.server}
        if old in held:
            change.update(auto=old.auto,required_by=[u for u in dict.fromkeys([*old.required_by,*m.required_by]) if u in present])
        return m.model_copy(update=change)
    out=[keep(m) if m.project_id in choices else m for m in out]
    return out,errors+[{'title':m.title,'from':choices[m.project_id].version_number if m.project_id in choices else '',
                 'to':m.version_number,'error':None} for m in out if m.source=='curseforge'
                and (m.project_id not in choices or choices[m.project_id].version_id!=m.version_id)]
