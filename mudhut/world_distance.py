"""Advisory world extent checks: filenames and already-observed player positions.

No region payload is opened and no border command is sent. Call inspection from
the monitor, not from a browser request; sparse filenames are only an estimate.
"""
import gzip
import struct
from pathlib import Path

from . import importer, maps, worlds

THRESHOLD = 20000
RECENT_SECONDS = 300


def inspect_world(data_path):
    base = Path(data_path).resolve()
    root = base / maps.level_name(data_path)
    spawn = None
    if root.is_symlink() or not root.resolve().is_relative_to(base):
        return {'spawn': None, 'regions': []}
    level = root / 'level.dat'
    try:
        if not level.is_symlink():
            with gzip.open(level, 'rb') as stream:
                raw = stream.read(4 * 1024 * 1024 + 1)
            if len(raw) <= 4 * 1024 * 1024 and raw[0] == 10:
                data, _ = importer._nbt(raw, 3 + struct.unpack_from('>H', raw, 1)[0], 10)
                x, z = data['Data']['SpawnX'], data['Data']['SpawnZ']
                if isinstance(x, int) and isinstance(z, int):
                    spawn = [x, z]
    except (OSError, EOFError, ValueError, KeyError, IndexError, TypeError, struct.error, RecursionError):
        pass
    return {'spawn': spawn, 'regions': worlds.detect(root)}


def recommend(observation, positions, now):
    def reference(dim):
        if dim == 'minecraft:overworld' and observation.get('spawn') is not None:
            return (*observation['spawn'], 'spawn')
        return (0, 0, 'dimension origin; spawn unknown' if dim == 'minecraft:overworld' else 'dimension origin')

    distant = {}
    for area in observation.get('regions', []):
        dim = area['dimension']
        cx, cz, _ = reference(dim)
        x1, z1, x2, z2 = area['bounds']
        extent = max(abs(x1-cx), abs(x2-1-cx), abs(z1-cz), abs(z2-1-cz))
        if extent > THRESHOLD:
            distant[dim] = {'extent': round(extent), 'players': []}
    for p in positions:
        if not now - RECENT_SECONDS <= p['at'] <= now:
            continue
        dim = p['dimension']
        cx, cz, _ = reference(dim)
        distance = max(abs(p['x']-cx), abs(p['z']-cz))
        if distance > THRESHOLD:
            distant.setdefault(dim, {'extent': None, 'players': []})['players'].append(round(distance))
    out = []
    for dim, item in sorted(distant.items()):
        cx, cz, label = reference(dim)
        why = []
        if item['extent'] is not None:
            why.append(f"Region-file bounds reach about {item['extent']} blocks from {label} "
                       '(filename estimate; sparse or old chunks may remain). This does not prove these chunks are loaded or causing lag.')
        if item['players']:
            why.append(f"{len(item['players'])} recent player position(s) reached {max(item['players'])} blocks from {label} "
                       'in the last five minutes. This is an observation, not proof of a lag cause.')
        border = (f'For a planned 20,000-block square radius around this reference point, an OP can run '
                  f'/execute in minecraft:overworld run worldborder center {cx} {cz}, then '
                  '/execute in minecraft:overworld run worldborder set 40000. The set value is the full width, not the radius.'
                  if dim == 'minecraft:overworld' else
                  'Check this dimension mod\'s border behaviour first. Do not apply Overworld border commands blindly: '
                  'a border may be shared or handled differently by the pack. The World tab identifies the dimension.')
        out.append({'id': 'far-world:' + dim, 'severity': 'warn',
                    'title': f'World activity is far from {label.split(";")[0]} in {dim}',
                    'why': ' '.join(why),
                    'steps': [
                        'Check whether distant areas or players are expected. Existing files alone do not mean active simulation; do not delete regions to fix lag.',
                        'Agree the boundary with players first: border changes can exclude existing bases. Check the existing border and take a backup.',
                        border,
                        'Mudhut does not run these commands automatically. A border limits future travel; it does not remove old files or forced chunk loaders.'
                    ], 'links': [], 'patch': {}})
    return out
