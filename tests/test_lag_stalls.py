"""Repeated large backlog warnings must not be hidden by an average TPS reading."""
from mudhut import health
from test_health import settings


def warning(ms):
    return f"Can't keep up! Is the server overloaded? Running {ms}ms or {ms // 50} ticks behind"


def recs(*slices):
    events = [e for text in slices for e in health.events_from(health.analyze_logs(text), [])]
    return health.recommend(settings(type='FORGE'), events, mem_pct=None, mods=['spark-1.10.53.jar'])


def test_two_large_stalls_across_health_checks_have_plain_next_steps():
    result = recs(warning(15000), warning(40000))
    rule = next(r for r in result if r['id'] == 'lag-stalls')
    assert rule['severity'] == 'bad' and rule['patch'] == {}
    text = ' '.join([rule['title'], rule['why'], *rule['steps']]).lower()
    assert '2' in rule['why'] and '40.0' in rule['why']
    for phrase in ['stall', 'spark', '--save-to-file', 'map', 'spawn', '20 tps']:
        assert phrase in text
    assert not any(r['id'] == 'lag' for r in result), 'one clear recommendation, not two competing fixes'


def test_repeated_small_warnings_plus_one_large_warning_do_not_invent_repeated_stalls():
    result = recs('\n'.join([warning(40000), *[warning(2000)] * 12]))
    assert not any(r['id'] == 'lag-stalls' for r in result)


def test_large_threshold_is_more_than_ten_seconds_and_startup_is_excluded():
    assert not any(r['id'] == 'lag-stalls' for r in recs(warning(10000), warning(10000)))
    text = '\n'.join('2026-11-12T00:01:00Z ' + warning(40000) for _ in range(2))
    started, _ = health._ts('2026-11-12T00:00:00Z start')
    assert not health.events_from(health.analyze_logs(text, started), [])


def test_legacy_lag_events_remain_readable_without_a_new_counter():
    result = health.recommend(settings(), [{'kind':'lag', 'detail':{'count':4,'ticks':400,'max_ms':20000}}],
                              mem_pct=None, mods=[])
    assert not any(r['id'] == 'lag-stalls' for r in result), 'old aggregates cannot prove the number of large warnings'


def test_busy_health_feed_does_not_hide_large_stalls_from_the_last_day(admin):
    import json
    import time
    from test_api import create
    sid = create(admin)
    db = admin.app.state.db
    now = time.time()
    for i in range(2):
        db.x('INSERT INTO health_events(server_id,at,kind,severity,title,detail) VALUES(?,?,?,?,?,?)',
             (sid, now - 1000 - i, 'lag', 'warn', 'behind',
              json.dumps({'count':1,'ticks':800,'max_ms':40000,'large_count':1})))
    for i in range(310):
        db.x('INSERT INTO health_events(server_id,at,kind,severity,title,detail) VALUES(?,?,?,?,?,?)',
             (sid, now - i, 'errors', 'info', 'newer event', '{}'))
    result = admin.c.get(f'/api/servers/{sid}/health').json()
    assert len(result['events']) == 10
    assert any(r['id'] == 'lag-stalls' for r in result['recommendations'])
