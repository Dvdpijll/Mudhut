"""Distance warnings are advisory, use real spawn where known and never read regions."""
import gzip
import json
import struct
import time

import pytest

from mudhut import world_distance
from test_health import running_server, _row


def world(tmp_path, spawn=None):
    root = tmp_path / 'world'
    (root / 'region').mkdir(parents=True)
    if spawn is not None:
        def integer(name, value):
            key = name.encode()
            return b'\x03' + struct.pack('>H', len(key)) + key + struct.pack('>i', value)
        raw = b'\x0a\0\0\x0a\0\x04Data' + integer('SpawnX', spawn[0]) + integer('SpawnZ', spawn[1]) + b'\0\0'
        (root / 'level.dat').write_bytes(gzip.compress(raw))
    return root


def test_regions_beyond_twenty_thousand_get_advisory_and_border_instructions(tmp_path):
    root = world(tmp_path, (0, 0))
    far = root / 'region/r.40.0.mca'
    far.write_bytes(b'do not parse, rewrite, or delete this region')
    before = far.read_bytes()
    observation = world_distance.inspect_world(str(tmp_path))
    [rule] = world_distance.recommend(observation, [], time.time())
    assert rule['severity'] == 'warn' and rule['patch'] == {}
    text = ' '.join([rule['title'], rule['why'], *rule['steps']]).lower()
    for phrase in ['spawn', 'region', 'estimate', 'loaded', 'worldborder center 0 0', 'worldborder set 40000', 'existing bases']:
        assert phrase in text
    assert far.read_bytes() == before


def test_spawn_is_not_assumed_to_be_zero_and_missing_spawn_is_labelled(tmp_path):
    root = world(tmp_path, (25000, 0))
    (root / 'region/r.48.0.mca').write_bytes(b'x')
    assert world_distance.recommend(world_distance.inspect_world(str(tmp_path)), [], time.time()) == []
    (root / 'level.dat').unlink()
    [rule] = world_distance.recommend(world_distance.inspect_world(str(tmp_path)), [], time.time())
    assert 'spawn unknown' in rule['why'].lower()
    assert 'around spawn' not in ' '.join(rule['steps']), 'an unknown spawn must not be presented as a known centre'


def test_recent_players_use_latest_position_and_dimension_without_exposing_names(tmp_path):
    world(tmp_path, (32, -64))
    observation = world_distance.inspect_world(str(tmp_path))
    now = time.time()
    records = [{'dimension':'minecraft:overworld','player':'PrivateName','x':25032,'z':-64,'at':now}]
    [rule] = world_distance.recommend(observation, records, now)
    text = json.dumps(rule).lower()
    assert '25000' in text and 'privatename' not in text and 'recent' in text
    assert world_distance.recommend(observation, [{**records[0], 'at':now-301}], now) == []
    assert world_distance.recommend(observation, [{**records[0], 'x':32}], now) == []


def test_health_refreshes_region_warning_without_scanning_on_every_api_read(admin):
    sid = running_server(admin)
    row, settings = _row(admin, sid)
    root = world(admin.root / sid, (0, 0))
    far = root / 'region/r.-41.0.mca'
    far.write_bytes(b'world unchanged')
    mon = admin.app.state.monitor
    mon.check_health(sid, row, settings, time.time())
    result = admin.c.get(f'/api/servers/{sid}/health').json()
    assert any(r['id'].startswith('far-world:') for r in result['recommendations'])
    assert not any(c[0] in ('restart','stop') for c in admin.dk.calls)
    assert far.read_bytes() == b'world unchanged'


@pytest.mark.skipif(__import__('os').name != 'posix', reason='POSIX symlink safety exercised in Linux suite')
def test_region_symlinks_do_not_escape_the_world(tmp_path):
    root = world(tmp_path, (0, 0))
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'r.1000.1000.mca').write_bytes(b'outside')
    (root / 'dimensions').symlink_to(outside, target_is_directory=True)
    assert world_distance.recommend(world_distance.inspect_world(str(tmp_path)), [], time.time()) == []
