"""Offline candidate-side comparison. Input is private JSON on stdin; output is redacted.

Run in a read-only, network-disabled container without a Docker socket. This
uses compose.plan, the exact generation path used by the application.
"""
import json
import sys
from pathlib import Path

from . import compose
from .models import ServerSettings


def different(expected, actual, prefix=''):
    """Only names of changed fields leave the private comparison process."""
    return [prefix + key for key, value in expected.items() if actual.get(key) != value]


def compare(service, actual, image_ids):
    if actual is None:
        return ['container missing']
    env = dict(x.split('=', 1) for x in actual['Config'].get('Env', []) if '=' in x)
    expected = {k: v.replace('$$', '$') for k, v in service['environment'].items()}
    out = different(expected, env, 'environment.')
    out += different(service['labels'], actual['Config'].get('Labels') or {}, 'labels.')
    ref = service['image']
    if ref not in image_ids:
        out.append('image unresolved locally; a future Apply can resolve a different mutable tag')
    elif actual['Image'] != image_ids[ref]:
        out.append('image')
    host = actual['HostConfig']
    if host.get('Memory') != int(service['mem_limit'].removesuffix('m')) * 1024**2:
        out.append('memory limit')
    if host.get('RestartPolicy', {}).get('Name') != service['restart']:
        out.append('restart policy')
    if actual['Config'].get('StopTimeout') != compose.STOP_GRACE:
        out.append('stop grace period')
    if actual['Config'].get('Tty') != service['tty'] or actual['Config'].get('OpenStdin') != service['stdin_open']:
        out.append('terminal/stdin')
    for mount in service['volumes']:
        found = next((m for m in actual.get('Mounts', []) if m['Destination'] == mount['target']), None)
        if found is None or found['Source'] != mount['source'].replace('$$', '$') or not found.get('RW'):
            out.append('mount.' + mount['target'])
    if not set(service['networks']).issubset(actual.get('NetworkSettings', {}).get('Networks', {})):
        out.append('networks')
    expected_ports = {}
    for port in service.get('ports', []):
        published, target = port.split(':')
        expected_ports[target + '/tcp'] = published
    actual_ports = host.get('PortBindings') or {}
    if set(expected_ports) != set(actual_ports) or any(
        not any(p['HostPort'] == port for p in actual_ports.get(key) or []) for key, port in expected_ports.items()):
        out.append('published ports')
    # The image may have rewritten server.properties since container creation.
    props = {}
    try:
        path = Path(service['volumes'][0]['source'].replace('$$', '$')) / 'server.properties'
        for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
            key, sep, value = line.partition('=')
            if sep and not key.startswith('#'):
                props[key] = value.strip()
    except OSError:
        out.append('server.properties unavailable')
    mapping = {'VIEW_DISTANCE':'view-distance','SIMULATION_DISTANCE':'simulation-distance',
               'MAX_PLAYERS':'max-players','PVP':'pvp','HARDCORE':'hardcore','ALLOW_FLIGHT':'allow-flight',
               'ONLINE_MODE':'online-mode','ENABLE_COMMAND_BLOCK':'enable-command-block',
               'ENABLE_WHITELIST':'white-list','ENFORCE_WHITELIST':'enforce-whitelist'}
    out += ['server.properties.' + prop for key, prop in mapping.items()
            if prop in props and props[prop].lower() != expected[key].lower()]
    return out


def review(payload):
    meta, cfg = payload['meta'], payload['config']
    result = []
    for row in payload['servers']:
        sid = row['id']
        try:
            desired = ServerSettings.model_validate_json(row['settings'])
            applied = ServerSettings.model_validate_json(row.get('applied') or row['settings'])
            def generate(settings):
                return compose.plan(sid, settings, data_dir=Path('/snapshot/data'), internal_url=cfg['internal_url'],
                    rcon_password=row['rcon_password'], network=cfg['network'], domain=meta.get('domain',''),
                    eula=bool(meta.get('eula_accepted_at')), cf_api_key=meta.get('cf_api_key',''),
                    owner=tuple(payload['owners'].get(sid, [1000,1000])))['services']['server']
            runtime = payload['containers'].get(sid)
            old, new = generate(applied), generate(desired)
            result.append({'server_id':sid, 'pending_settings':different(desired.model_dump(), applied.model_dump()),
                           'applied_vs_running':compare(old, runtime, payload['image_ids']),
                           'desired_vs_running':compare(new, runtime, payload['image_ids']),
                           'warning':'Applying changes later may recreate/restart this game server. Nothing was applied.'})
        except Exception as error:
            result.append({'server_id':sid,'error':type(error).__name__,
                           'warning':'Preview incomplete: review this server in the shadow. No Apply was attempted.'})
    return result


if __name__ == '__main__':
    print(json.dumps(review(json.load(sys.stdin)), indent=2))
