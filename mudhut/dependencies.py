"""Bounded, passive loader-metadata checks. Jars are data, never executable input.

Only pinned, hash-verified downloads and cached/local jars are inspected. Missing
metadata is reported as unchecked, not evidence that arbitrary mods are compatible.
"""
import hashlib
import io
import json
import re
import time
import tomllib
import zipfile
from pathlib import Path

import requests

MAX_JAR = 32 * 1024**2
MAX_METADATA = 1024**2
MAX_ENTRIES = 100000
MAX_DOWNLOADS = 6
MAX_DOWNLOAD_BYTES = 64 * 1024**2
MAX_CACHE_FILES = 256
MAX_CACHE_BYTES = 512 * 1024**2
MAX_ROUNDS = 12
LOADER_IDS = {'minecraft', 'forge', 'neoforge', 'fml', 'javafml', 'lowcodefml', 'java', 'mixin', 'mixinextras'}


def compare(a, b):
    """Maven token ordering, including numeric hyphens and arbitrary qualifiers.

    Separator/padding/qualifier rules follow Maven's POM version-order spec.
    Fabric/SemVer uses a separate comparator: Maven does not ignore '+'.
    """
    ranks = {'alpha':-5, 'beta':-4, 'milestone':-3, 'rc':-2, 'snapshot':-1,
             '':0, 'sp':1}
    aliases = {'ga':'', 'final':'', 'release':'', 'cr':'rc'}
    def tokens(value):
        if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9._+\-]{1,128}',value):
            raise ValueError('unsupported Maven version spelling')
        output = []; separator = '.'
        for piece in re.split(r'([._-])',value.lower()):
            if piece in ('.','_','-'):
                separator = piece; continue
            pieces = re.findall(r'[0-9]+|[^0-9]+',piece) if piece else ['0']
            for index,item in enumerate(pieces):
                if item.isdigit():
                    item = int(item)
                else:
                    if index+1 < len(pieces) and pieces[index+1].isdigit():
                        item = {'a':'alpha','b':'beta','m':'milestone'}.get(item,item)
                    item = aliases.get(item,item)
                output.append((separator,item)); separator = '-'
        # Null tokens are removed at the end of each hyphen-delimited segment.
        for index in range(len(output)-1,-1,-1):
            if output[index][1] in (0,'') and (index==len(output)-1 or output[index+1][0]!='.'):
                del output[index]
        return output
    left, right = tokens(a), tokens(b)
    def qualifier(value):
        return ranks.get(value,2), '' if value in ranks else value
    for index in range(max(len(left),len(right))):
        ls,lv = left[index] if index<len(left) else (right[index][0],0 if right[index][0]=='.' else '')
        rs,rv = right[index] if index<len(right) else (left[index][0],0 if left[index][0]=='.' else '')
        ln,rn = isinstance(lv,int),isinstance(rv,int)
        if ln != rn:
            return 1 if ln else -1
        if ln:
            if (ls=='.') != (rs=='.'):
                return 1 if ls=='.' else -1
            result = (lv>rv)-(lv<rv)
        else:
            result = (qualifier(lv)>qualifier(rv))-(qualifier(lv)<qualifier(rv))
        if result:
            return result
    return 0


def compare_fabric(a, b):
    def parse(v):
        # A trailing '-' ("1.21.11-") is SemVer's "lowest pre-release of that version": Fabric API
        # ranges use it (">=1.21.10- <1.21.11-") so every build of 1.21.10 fits.
        m = re.fullmatch(r'v?(\d+(?:\.\d+)*)(?:-([\w.-]*))?(?:\+[^\s]+)?',v)
        if not m:
            raise ValueError('unsupported Fabric version')
        return [int(x) for x in m[1].split('.')], m[2]
    x, xp = parse(a); y, yp = parse(b)
    n = max(len(x),len(y)); x += [0]*(n-len(x)); y += [0]*(n-len(y))
    if x != y:
        return (x>y)-(x<y)
    if xp == '' or yp == '':
        return (xp != '')-(yp != '')       # the bare '-' sorts below every pre-release and the release
    if xp is None or yp is None:
        return (xp is None)-(yp is None)
    left, right = xp.split('.'), yp.split('.')
    for l,r in zip(left,right):
        if l == r:
            continue
        if l.isdigit() and r.isdigit():
            return (int(l)>int(r))-(int(l)<int(r))
        if l.isdigit() != r.isdigit():
            return -1 if l.isdigit() else 1
        return (l>r)-(l<r)
    return (len(left)>len(right))-(len(left)<len(right))


def matches(version, expression, style='maven'):
    if isinstance(expression, list):
        return any(matches(version, x, style) for x in expression)
    expr = str(expression).strip()
    if expr in ('', '*', '(,)'):
        return True
    if style == 'maven':
        ranges = re.findall(r'[\[(][^\[\]\(\)]*[\])]', expr)
        if ranges and ','.join(ranges).replace(' ', '') == expr.replace(' ', ''):
            for item in ranges:
                body = item[1:-1]
                if ',' not in body:
                    if item[0] != '[' or item[-1] != ']':
                        raise ValueError('unsupported Maven range')
                    if compare(version, body.strip()) == 0:
                        return True
                    continue
                lo, hi = (x.strip() for x in body.split(',', 1))
                if (not lo or compare(version, lo) >= (0 if item[0] == '[' else 1)) and (
                        not hi or compare(version, hi) <= (0 if item[-1] == ']' else -1)):
                    return True
            return False
        # Maven treats *any* non-bracket specification as a recommended
        # version with an unrestricted range, including comparator-looking
        # publisher text (Noisium uses ">=1.20 <=1.20.1" in mods.toml).
        # Do not accidentally apply Fabric syntax to a Forge descriptor.
        if not expr.startswith(('[', '(')):
            return True
        raise ValueError('unsupported Maven range')
    if '||' in expr:
        return any(matches(version, x.strip(), style) for x in expr.split('||'))
    expr = re.sub(r'(>=|<=|>|<|=|~|\^)\s+', r'\1', expr)
    tokens = expr.split()
    if len(tokens) > 1:
        return all(matches(version, token, style) for token in tokens)
    m = re.fullmatch(r'(>=|<=|>|<|=|~|\^)?\s*(.+)', expr)
    op, target = m.groups()
    if re.search(r'(?:^|\.)(?:x|\*)$', target, re.I):
        prefix = target[:-1]
        return version.startswith(prefix) or version == prefix.rstrip('.')
    if op in ('~', '^'):
        # "~26.2-" (Fabric API, NoisiumForked): the trailing '-' also lets pre-releases in, at both ends.
        nums = [int(x) for x in target.split('-', 1)[0].split('.')]
        upper = nums[:]
        index = min(1, len(nums)-1) if op == '~' else next((i for i,v in enumerate(nums) if v), len(nums)-1)
        upper[index] += 1
        upper[index+1:] = [0] * (len(upper)-index-1)
        top = '.'.join(map(str, upper)) + ('-' if target.endswith('-') else '')
        return compare_fabric(version, target) >= 0 and compare_fabric(version, top) < 0
    c = compare_fabric(version, target)
    return {'>=':c>=0, '<=':c<=0, '>':c>0, '<':c<0, '=':c==0, None:c==0}[op]


def nested_mods(jar):
    """What the jars packed inside this one (JarJar) declare: (ids, {modId: version}). `ids` are the mod ids their own
    mods.toml declares plus their file names as a fallback; the dict is only what their mods.toml says. Bounded: 32
    inner jars, 8 MiB each; nothing is extracted or run."""
    out, declared = [], {}
    names = jar.namelist()[:MAX_ENTRIES]
    inner_jars = [n for n in names if n.startswith('META-INF/jarjar/') and n.endswith('.jar')]
    for name in inner_jars:
        if len(out) >= 512:
            break
        stem = re.sub(r'[-_.]?\d.*$', '', name.rsplit('/', 1)[1][:-4]).lower()
        if stem:
            out.append(stem[:128])
        if len(inner_jars) > 32:
            continue
        try:
            info = jar.getinfo(name)
            if info.file_size > 8 * 1024**2 or info.flag_bits & 1:
                continue
            with zipfile.ZipFile(io.BytesIO(jar.read(info))) as inner:
                file_version = ''
                try:
                    manifest = inner.read('META-INF/MANIFEST.MF').decode('utf-8', 'replace') if inner.getinfo('META-INF/MANIFEST.MF').file_size <= MAX_METADATA else ''
                    impl = re.search(r'^Implementation-Version:\s*(.+)$', manifest, re.M)
                    file_version = impl[1].strip() if impl else ''
                except KeyError:
                    pass
                file_version = file_version or (re.search(r'(\d[\w.+-]*)\.jar$', name) or [None, ''])[1]
                for member in ('META-INF/mods.toml', 'META-INF/neoforge.mods.toml'):
                    try:
                        meta = inner.getinfo(member)
                    except KeyError:
                        continue
                    if meta.file_size > MAX_METADATA:
                        continue
                    doc = tomllib.loads(inner.read(meta).decode('utf-8'))
                    for m in doc.get('mods', [])[:64]:
                        mid = str(m.get('modId', '')).lower()[:128]
                        if not mid:
                            continue
                        out.append(mid)
                        ver = str(m.get('version', ''))
                        declared[mid] = (file_version if '${' in ver else ver)[:128]
        except (zipfile.BadZipFile, KeyError, ValueError, tomllib.TOMLDecodeError, UnicodeDecodeError, OSError):
            continue
    return out, declared


def nested_ids(jar):
    """Mod ids of the jars packed inside this one (JarJar); see nested_mods."""
    return nested_mods(jar)[0]


def inspect_jar(raw, fallback_version, loader=None):
    """Read only bounded metadata members, no extraction or nested jar execution. `raw` is the jar's bytes, or a
    Path to read it from disk (the mods folder scan: those jars are not size-limited, only their members are)."""
    on_disk = isinstance(raw, Path)
    if not on_disk and len(raw) > MAX_JAR:
        raise ValueError('jar size limit')
    result = {'provided':{}, 'ranges':[], 'bundled':[]}
    with zipfile.ZipFile(raw if on_disk else io.BytesIO(raw)) as jar:
        if len(jar.infolist()) > MAX_ENTRIES:
            raise ValueError('jar entry limit')
        def read(name):
            try:
                info = jar.getinfo(name)
            except KeyError:
                return None
            if info.file_size > MAX_METADATA or info.flag_bits & 1:
                raise ValueError('metadata size/encryption limit')
            return jar.read(info).decode('utf-8')
        # Signed jars can have huge per-entry manifest digests. The manifest is
        # optional here; never let it prevent reading the small loader file.
        try:
            manifest = read('META-INF/MANIFEST.MF') or ''
        except ValueError:
            manifest = ''
        impl = re.search(r'^Implementation-Version:\s*(.+)$', manifest, re.M)
        file_version = impl[1].strip() if impl else fallback_version
        names = ('META-INF/mods.toml', 'META-INF/neoforge.mods.toml', 'neoforge.mods.toml')
        if loader == 'FORGE':
            names = ('META-INF/mods.toml',)
        elif loader == 'NEOFORGE':
            names = tuple(n for n in names[1:] if n in jar.namelist()) or ('META-INF/mods.toml',)
        elif loader in ('FABRIC','QUILT'):
            names = ()
        for name in names:
            text = read(name)
            if text is None:
                continue
            doc = tomllib.loads(text)
            for mod in doc.get('mods', [])[:256]:
                mid, ver = str(mod.get('modId', '')), str(mod.get('version', file_version))
                if '${' in ver:
                    ver = file_version if ver == '${file.jarVersion}' else ''
                if mid and ver:
                    result['provided'][mid[:128]] = ver[:128]
            for owner, deps in list(doc.get('dependencies', {}).items())[:256]:
                for d in deps[:256]:
                    if d.get('type') in ('incompatible', 'discouraged'):
                        continue
                    if str(d.get('side', 'BOTH')).upper() == 'CLIENT':
                        continue   # a client-only need is not missing from a server
                    result['ranges'].append({'owner':owner[:128], 'id':str(d.get('modId', ''))[:128],
                        'range':str(d.get('versionRange', '*'))[:256], 'style':'maven',
                        'required':bool(d.get('mandatory', d.get('type') == 'required'))})
        # Mods packed inside this jar (JarJar) satisfy their owner's dependencies.
        bundled, declared = nested_mods(jar)
        result['bundled'] = bundled[:512]
        if not result['provided'] and declared:
            # A jar with no mods.toml of its own whose mods all live inside it (Kotlin for Forge's "-all" jar keeps the id
            # `kotlinforforge` in kffmod-x.jar). The server loads them, so they are provided. Without this the whole jar
            # was rejected and everything that needs it was told it was missing.
            result['provided'] = {k: v for k, v in declared.items() if v}
        text = read('fabric.mod.json') if loader in (None,'FABRIC','QUILT') else None
        if text is not None:
            doc = json.loads(text)
            result['provided'][str(doc['id'])[:128]] = str(doc.get('version', fallback_version))[:128]
            for key, required in [('depends',True), ('recommends',False), ('suggests',False)]:
                for mid, expr in list(doc.get(key, {}).items())[:256]:
                    if isinstance(expr, (str,list)):
                        result['ranges'].append({'owner':doc['id'], 'id':mid[:128], 'range':expr,
                                                 'style':'fabric', 'required':required})
        if len(result['ranges']) > 512:
            raise ValueError('dependency count limit')
    if not result['provided']:
        raise ValueError('no supported loader metadata')
    return result


class JarCache:
    def __init__(self, root, local=None, download=None, fetch=None, loader=None):
        self.root = Path(root) if root else None
        self.local = Path(local) if local else None
        self.download = download
        self.fetch = fetch
        self.loader = loader
        self.files = self.bytes = 0
        self.until = time.monotonic() + 30

    def metadata(self, mod):
        cached = self.root / (mod.sha512 + '.jar') if self.root and mod.sha512 else None
        paths = [p for p in (cached, self.local / mod.filename if self.local else None) if p]
        for path in paths:
            if path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_JAR:
                raw = path.read_bytes()
                if mod.sha512 and hashlib.sha512(raw).hexdigest() == mod.sha512:
                    return inspect_jar(raw, mod.version_number, self.loader), ''
        if not self.download or not cached or mod.source != 'modrinth':
            return None, 'Loader ranges unchecked: pinned jar is not cached.'
        if (mod.size > MAX_JAR or self.files >= MAX_DOWNLOADS or self.bytes + mod.size > MAX_DOWNLOAD_BYTES
                or time.monotonic() > self.until):
            return None, 'Loader ranges unchecked: per-operation jar inspection limit.'
        self.root.mkdir(parents=True, exist_ok=True)
        entries = list(self.root.glob('*.jar'))
        if len(entries) >= MAX_CACHE_FILES or sum(p.stat().st_size for p in entries) + mod.size > MAX_CACHE_BYTES:
            return None, 'Loader ranges unchecked: metadata cache is full.'
        self.files += 1
        if self.fetch:
            raw = self.fetch(mod, MAX_JAR)
            if raw is None:
                return None, 'Loader ranges unchecked: pinned jar is unavailable.'
        else:
            if not mod.url.startswith('https://cdn.modrinth.com/'):
                raise ValueError('untrusted jar URL')
            chunks = []; size = 0
            from . import outbound
            with outbound.get(mod.url, stream=True, timeout=(5,10), allow_redirects=False) as response:
                response.raise_for_status()
                for chunk in response.iter_content(65536):
                    size += len(chunk)
                    if size > MAX_JAR or self.bytes + size > MAX_DOWNLOAD_BYTES or time.monotonic() > self.until:
                        raise ValueError('jar download limit')
                    chunks.append(chunk)
            raw = b''.join(chunks)
        self.bytes += len(raw)
        if len(raw) > MAX_JAR or len(raw) != mod.size or hashlib.sha512(raw).hexdigest() != mod.sha512:
            raise ValueError('pinned jar size/hash mismatch')
        # Cache verified bytes even when inspection is unsupported; otherwise a
        # large asset jar or language-only library is downloaded on every edit.
        import tempfile, os
        with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as f:
            tmp = Path(f.name); f.write(raw)
        try:
            os.replace(tmp, cached)
        finally:
            tmp.unlink(missing_ok=True)
        return inspect_jar(raw, mod.version_number, self.loader), ''


_FOLDER = {}


def folder_ids(folder, loader=None):
    """Every mod id the jars actually in a server's mods folder provide (and those packed inside them). A pack list
    can miss hand-placed jars, and a server that runs fine must not be told those needs are unmet. Cached by file
    name, size and modified time; unreadable jars are skipped (their ids simply stay unknown)."""
    folder = Path(folder) if folder else None
    if folder is None or not folder.is_dir() or folder.is_symlink():
        return set()
    ids = set()
    for f in sorted(folder.glob('*.jar'))[:1500]:
        try:
            if f.is_symlink() or not f.is_file():
                continue
            st = f.stat()
            key = (str(f), st.st_size, st.st_mtime_ns, loader)
            if key not in _FOLDER:
                if len(_FOLDER) > 4000:
                    _FOLDER.clear()
                try:
                    meta = inspect_jar(f, '', loader)
                    _FOLDER[key] = {k.lower() for k in meta['provided']} | set(meta['bundled'])
                except (ValueError, zipfile.BadZipFile, KeyError, OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
                    _FOLDER[key] = set()
            ids |= _FOLDER[key]
        except OSError:
            continue
    return ids


def hydrate(mod, cache):
    try:
        meta, note = cache.metadata(mod)
    except (OSError, ValueError, requests.RequestException, zipfile.BadZipFile, KeyError, TypeError, AttributeError, RecursionError) as e:
        meta, note = None, 'Loader ranges unchecked: ' + str(e)[:180]
    if meta is None:
        return mod.model_copy(update={'dependency_notes':[note]})
    return mod.model_copy(update={**meta, 'dependency_notes':[]})


def constraints(mods, mc='', loader='', loader_version='', extra=()):
    """Constraints are conjunctive across all dependants; optional ranges apply if present."""
    aliases = {}
    for mod in mods:
        aliases[mod.slug] = (mod, mod.version_number)
        for mid, ver in mod.provided.items():
            aliases[mid] = (mod, ver)
    projects = {m.project_id:m for m in mods}
    out = []
    for source in mods:
        for dep in source.dependencies:
            target = projects.get(dep.get('project_id'))
            kind, pin = dep.get('dependency_type'), dep.get('version_id')
            if kind == 'required':
                out.append((source, target, {'pin':pin, 'missing':not target, 'id':dep.get('project_id','')}))
            elif kind == 'incompatible' and target and (not pin or pin == target.version_id):
                out.append((source, target, {'exclude':pin or '*', 'id':target.slug}))
        for dep in source.ranges:
            target, ver = aliases.get(dep.get('id'), (None,None))
            if target:
                out.append((source, target, {**dep, 'version':ver}))
            elif dep.get('id') == 'minecraft' and mc:
                out.append((source, None, {**dep, 'version':mc, 'builtin':True}))
            elif dep.get('id') == {'FORGE':'forge','NEOFORGE':'neoforge','FABRIC':'fabricloader','QUILT':'quilt_loader'}.get(loader) and loader_version:
                out.append((source, None, {**dep, 'version':loader_version, 'builtin':True}))
            elif (dep.get('required') and loader in ('FORGE', 'NEOFORGE') and dep.get('style') == 'maven'
                  and dep.get('id') and dep['id'] not in LOADER_IDS and dep['id'].lower() not in extra
                  and not any(dep['id'].lower() == b or b.startswith(dep['id'].lower()) for m in mods for b in m.bundled)):
                # A mandatory mod nobody in the pack provides: Forge refuses to start.
                # Loader builtins and jars packed inside another jar are skipped, and
                # Fabric is left alone (fabric-api provides dozens of module ids).
                out.append((source, None, {**dep, 'missing':True, 'jar':True}))
    return out


def satisfied(target, rule):
    if rule.get('missing'):
        return False
    if 'pin' in rule:
        return not rule['pin'] or target.version_id == rule['pin']
    if 'exclude' in rule:
        return rule['exclude'] != '*' and target.version_id != rule['exclude']
    return matches(rule['version'], rule['range'], rule['style'])


def problems(mods, mc='', loader='', loader_version='', local=None):
    out = []
    extra = folder_ids(local, loader) if local else set()
    for source, target, rule in constraints(mods, mc, loader, loader_version, extra):
        expression = rule.get('range', rule.get('pin') or rule.get('id'))
        try:
            good = satisfied(target, rule)
            why = 'needs'
            if 'exclude' in rule:
                why = 'is incompatible with'
        except (ValueError, TypeError):
            good = False; why = 'has an unsupported range for'
        if not good:
            title = target.title if target else rule['id']
            picked = rule.get('version', target.version_number if target else 'missing')
            bound = re.fullmatch(r'\[([^,]+),\)', str(expression))
            requirement = (bound[1] + ' or newer') if bound else str(expression)
            if requirement == '*':
                requirement = ''
            if rule.get('pin'):
                requirement = 'file ' + rule['pin']
                if target:
                    picked += ' (file ' + target.version_id + ')'
            out.append({'project_id':source.project_id, 'title':source.title, 'kind':'dependency',
                        'builtin':bool(rule.get('builtin')),
                        'target':target.project_id if target else None,
                        'missing_id':rule['id'] if rule.get('jar') else None,
                        'problem':(f'{source.title} needs {title} {requirement}, but it is not in the pack' if rule.get('jar')
                                   else f'{source.title} {why} {title} {requirement}; picked {picked}')})
    return out


def reconcile(items, mc, loader, *, cache, get, resolve, add, loader_version=''):
    """Bounded repair of lower dependencies; keep an explicit problem if no solution."""
    from .mods import ModError
    out = [hydrate(m, cache) for m in items]
    seen = set()
    tried = set()
    for _ in range(MAX_ROUNDS):
        key = tuple((m.project_id, m.version_id) for m in out)
        if key in seen:
            break
        seen.add(key)
        # A repaired version can introduce new required projects of its own.
        present = {m.project_id for m in out}
        missing = next(((m,d) for m in out for d in m.dependencies
                        if d.get('dependency_type') == 'required' and d.get('project_id')
                        and d['project_id'] not in present), None)
        if missing and len(out) < 400:
            owner, dep = missing
            try:
                expanded, _ = add(out, dep['project_id'], mc, loader, get=get)
                out = [hydrate(m.model_copy(update={'auto':True, 'required_by':[owner.project_id]}),cache)
                       if m.project_id not in present else m for m in expanded]
                continue
            except ModError:
                pass  # Its required dependency remains a visible, blocking problem.
        issues = problems(out, mc, loader, loader_version, getattr(cache, 'local', None))
        if not issues:
            break
        # A mod's own jar says it needs another mod Modrinth never listed. If a
        # Modrinth project has that exact id as its slug, bring it in; otherwise the
        # problem stays visible and blocks Apply (many FTB mods are CurseForge-only).
        gap = next((i['missing_id'] for i in issues if i.get('missing_id') and i['missing_id'] not in tried), None)
        if gap and len(out) < 400:
            tried.add(gap)
            owner = next((m for m in out if any(r.get('id') == gap for r in m.ranges)), None)
            try:
                expanded, _ = add(out, gap, mc, loader, get=get)
                known = {m.project_id for m in out}
                out = [hydrate(m.model_copy(update={'auto':True, 'required_by':[owner.project_id] if owner else []}), cache)
                       if m.project_id not in known else m for m in expanded]
                continue
            except ModError:
                pass
        changed = False
        for issue in issues:
            target = next((m for m in out if m.project_id == issue['target']), None)
            if target is None or target.source != 'modrinth' or target.pinned:
                continue          # a version the admin picked is never moved; the problem stays visible
            import json as _json
            try:
                versions = get(f'/project/{target.project_id}/version', {'game_versions':_json.dumps([mc]),
                               'loaders':_json.dumps([loader.lower()] if loader != 'QUILT' else ['quilt','fabric'])})
                project = get('/project/' + target.project_id)
                rules = [r for _,t,r in constraints(out, mc, loader, loader_version) if t and t.project_id == target.project_id]
                ordered = [v for v in versions if v.get('version_type') == 'release'] + [v for v in versions if v.get('version_type') != 'release']
                candidates = 0
                for version in ordered[:2000]:
                    if version['id'] == target.version_id:
                        continue
                    if any('pin' in r and r['pin'] and version['id'] != r['pin'] for r in rules):
                        continue
                    # Cheap numeric filtering avoids downloading dozens of rejected releases.
                    reject = False
                    for rule in rules:
                        if 'range' not in rule:
                            continue
                        published = version.get('version_number','')
                        current = target.provided.get(rule['id'],target.version_number)
                        hint = published if re.fullmatch(r'\d+(?:\.\d+)*',published) else None
                        # Publishers often prefix the Minecraft version, while
                        # mods.toml exposes only the actual mod version. Use the
                        # existing verified relationship as a search hint only;
                        # the candidate descriptor is still mandatory below.
                        if current and target.version_number.endswith(current):
                            prefix = target.version_number[:-len(current)]
                            if prefix and published.startswith(prefix):
                                hint = published[len(prefix):]
                        if hint is not None:
                            try:
                                reject |= not matches(hint,rule['range'],rule['style'])
                            except ValueError:
                                pass
                    if reject:
                        continue
                    candidates += 1
                    if candidates > 64:
                        break
                    def selected(path, params=None):
                        if path == '/project/' + target.project_id:
                            return project
                        if path.endswith('/version'):
                            return [version]
                        return get(path,params)
                    candidate, _ = resolve(target.project_id, mc, loader, get=selected)
                    candidate = hydrate(candidate.model_copy(update={'auto':target.auto, 'required_by':target.required_by,
                                             'client':target.client,'server':target.server}), cache)
                    try:
                        if any(('range' in r and (r['id'] not in candidate.provided or
                                not satisfied(candidate,{**r,'version':candidate.provided[r['id']]})))
                               or ('range' not in r and not satisfied(candidate,r)) for r in rules):
                            continue
                    except (ValueError,TypeError):
                        continue
                    trial = [candidate if m.project_id == target.project_id else m for m in out]
                    if not any(p['target'] == target.project_id or (p['builtin'] and p['project_id'] == target.project_id)
                               for p in problems(trial, mc, loader, loader_version)):
                        out = trial; changed = True; break
                if changed:
                    break
            except (ValueError, requests.RequestException, ModError, KeyError, TypeError) as e:
                # API/parse failures leave the original, visible conflict intact.
                out = [m.model_copy(update={'dependency_notes':[*m.dependency_notes, str(e)[:180]]}) if m.project_id == target.project_id else m for m in out]
        if not changed:
            break
    return out
