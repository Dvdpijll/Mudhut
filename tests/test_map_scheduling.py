"""Map jobs yield to players on any managed server, including mid-render joins."""
from types import SimpleNamespace

import pytest

from mudhut import maps
from mudhut.docker_ctl import DockerCtl
from test_maps import applied, fake_cli


@pytest.mark.parametrize('manual', [False, True])
def test_map_waits_for_players_then_keeps_full_render_request(admin, monkeypatch, manual):
    fake_cli(admin, monkeypatch)
    sid = applied(admin, type='VANILLA', live_map=True)
    # Another world on the same host is enough to defer background rendering.
    other = applied(admin, 'other-world', type='VANILLA')
    names = {sid: [], other: ['Sam']}
    monkeypatch.setattr(type(admin.rcon), '__call__', lambda self, host, port, password, cmd, **kw:
        f'There are {len(names[host.removeprefix("mudhut-")])} of a max of 10 players online: '
        + ', '.join(names[host.removeprefix('mudhut-')]))
    if manual:
        assert admin.c.post(f'/api/servers/{sid}/map/render', json={'full': True}).status_code == 200
    admin.app.state.map_pass()
    assert not admin.dk.renders, 'an online player must prevent even a requested render'
    info = admin.c.get(f'/api/servers/{sid}/map').json()
    assert info['queued'] and 'players' in info['waiting'].lower()
    names[other] = []
    admin.app.state.map_pass()
    assert len(admin.dk.renders) == 1
    assert ('-f' in admin.dk.renders[0][1]) == manual
    assert not admin.c.get(f'/api/servers/{sid}/map').json()['waiting']


@pytest.mark.parametrize('reply', [None, 'unrecognised list reply'])
def test_unknown_player_count_defers_render_instead_of_assuming_empty(admin, monkeypatch, reply):
    fake_cli(admin, monkeypatch)
    sid = applied(admin, type='VANILLA', live_map=True)
    from mudhut.rcon import RconError
    def answer(*args, **kwargs):
        if reply is None:
            raise RconError('server not answering')
        return reply
    monkeypatch.setattr(type(admin.rcon), '__call__', answer)
    admin.app.state.map_pass()
    assert not admin.dk.renders
    assert admin.c.get(f'/api/servers/{sid}/map').json()['waiting']


def test_render_container_has_one_cpu_low_shares_and_pauses_on_join(monkeypatch):
    import mudhut.docker_ctl as module
    launches, transitions = [], []
    class Container:
        attrs = {'State': {'ExitCode': 0}}
        status = 'running'
        polls = 0
        def reload(self):
            self.polls += 1
            if self.polls == 4:
                self.status = 'exited'
        def pause(self):
            transitions.append('pause'); self.status = 'paused'
        def unpause(self):
            transitions.append('unpause'); self.status = 'running'
        def logs(self, **kw): return b'map done'
        def wait(self, **kw): return {'StatusCode': 0}
        def remove(self, **kw): transitions.append('remove')
    c = Container()
    def launch(*args, **kwargs):
        launches.append(kwargs); return c
    dk = DockerCtl.__new__(DockerCtl)
    monkeypatch.setattr(dk, 'kill_named', lambda _: False)
    monkeypatch.setattr(dk, '_c', lambda: SimpleNamespace(containers=SimpleNamespace(run=launch)))
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    permission = iter([True, False, True])
    assert maps.RENDER_CPUS == 1
    code, _ = dk.run_once('mudhut-test_map', 'test-image', ['java'], user='1000:1000',
        binds={}, mem_mb=2048, cpus=maps.RENDER_CPUS, labels={'mudhut.map': 'test'}, timeout=30,
        may_run=lambda: next(permission))
    assert code == 0
    assert launches[0]['nano_cpus'] == 1_000_000_000
    assert launches[0]['cpu_shares'] == 128
    assert transitions == ['pause', 'unpause', 'remove']
