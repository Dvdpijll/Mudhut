"""Busy seven-day lists stay bounded without losing old events or summary counts."""
import json
import shutil
import subprocess
import time
from urllib.parse import parse_qsl, urlsplit
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from test_api import create
from test_staff import make_staff
from mudhut.main import player_only


@pytest.fixture
def busy(admin):
    sid = create(admin)
    other = create(admin, 'other')
    db = admin.app.state.db
    now = time.time()
    db.x('DELETE FROM history')
    for i in range(430):
        at = now - 60 - (i // 2) * 2800
        action = 'backup failed' if i % 3 == 0 else 'settings changed' if i % 3 == 1 else 'started'
        db.x('INSERT INTO history(server_id,at,actor,action,detail) VALUES(?,?,?,?,?)',
             (sid, at, 'admin', action, json.dumps({'name': f'entry-{i}'})))
        db.x('INSERT INTO health_events(server_id,at,kind,severity,title,detail) VALUES(?,?,?,?,?,?)',
             (sid, at, 'crash' if i % 3 == 0 else 'errors', 'bad' if i % 3 == 0 else 'info', f'event-{i}', '{}'))
    for table in ('history', 'health_events'):
        db.x(f'UPDATE {table} SET at=? WHERE id=1', (now - 8 * 86400,))
    return admin, sid, other, now


def collect(client, url, page):
    items = list(page['items'])
    target = urlsplit(url)
    while page['more']:
        response = client.get(target.path, params={**dict(parse_qsl(target.query)), **{k: page[k] for k in ('since', 'until', 'before_id')},
                                          'limit': 25, 'offset': len(items)})
        assert response.status_code == 200, response.text
        page = response.json()
        assert 0 < len(page['items']) <= 25
        items.extend(page['items'])
    return items


def test_history_defaults_and_every_seven_day_page_are_bounded(busy):
    admin, sid, _, _ = busy
    assert len(admin.c.get(f'/api/servers/{sid}/history').json()) == 10
    page = admin.c.get(f'/api/servers/{sid}/history', params={'paged': True}).json()
    assert len(page['items']) == 10 and page['more']
    items = collect(admin.c, f'/api/servers/{sid}/history?paged=true', page)
    assert len(items) == 429 and len({r['id'] for r in items}) == 429
    assert [(r['at'], r['id']) for r in items] == sorted([(r['at'], r['id']) for r in items], reverse=True)


def test_health_summary_uses_whole_week_not_the_displayed_page(busy):
    admin, sid, _, now = busy
    h = admin.c.get(f'/api/servers/{sid}/health').json()
    assert len(h['events']) == 10
    db = admin.app.state.db
    expected = db.one("SELECT count(*) AS n FROM health_events WHERE server_id=? AND at>=? AND severity!='info'", (sid, h['event_page']['since']))['n']
    assert h['summary']['week_problems'] == expected > 100
    today = db.one("SELECT count(*) AS n FROM health_events WHERE server_id=? AND at>=? AND kind='crash'", (sid, now - 86400))['n']
    assert h['summary']['today']['crash'] == today
    page = {**h['event_page'], 'items': h['events']}
    items = collect(admin.c, f'/api/servers/{sid}/health/events', page)
    assert len(items) == 429 and len({r['id'] for r in items}) == 429


def test_home_activity_pages_cover_the_week_and_do_not_shift_on_new_logs(busy):
    admin, sid, _, _ = busy
    home = admin.c.get('/api/home').json()
    assert len(home['activity']) == 10
    page = {**home['activity_page'], 'items': home['activity']}
    # Even a backdated new row cannot shift a frozen page's offsets.
    admin.app.state.db.x('INSERT INTO history(server_id,at,actor,action,detail) VALUES(?,?,?,?,?)',
                        (sid, page['until'] - 1, 'admin', 'new log', '{}'))
    items = collect(admin.c, '/api/home/activity', page)
    assert len(items) == 429 and len({r['id'] for r in items}) == 429
    assert all(r['action'] != 'new log' for r in items)


@pytest.mark.parametrize('filter,action', [('changes', 'settings changed'), ('failed', 'backup failed')])
def test_history_filter_is_applied_before_pagination(busy, filter, action):
    admin, sid, _, _ = busy
    page = admin.c.get(f'/api/servers/{sid}/history', params={'paged': True, 'filter': filter}).json()
    assert len(page['items']) == 10
    items = collect(admin.c, f'/api/servers/{sid}/history?paged=true&filter={filter}', page)
    assert len(items) > 100 and all(r['action'] == action for r in items)


@pytest.mark.parametrize('params', [{'limit': 0}, {'limit': 26}, {'offset': -1}, {'before_id': -1}, {'since': 'nan'}, {'filter': 'unknown'}])
def test_invalid_history_page_is_refused(admin, params):
    sid = create(admin)
    assert admin.c.get(f'/api/servers/{sid}/history', params=params).status_code == 422


def test_new_activity_endpoints_require_authentication(admin):
    sid = create(admin)
    anon = TestClient(admin.app)
    for path in ['/api/home/activity', f'/api/servers/{sid}/health/events']:
        assert anon.get(path).status_code == 401


def test_pagination_preserves_staff_and_public_listener_boundaries(admin):
    a, b = create(admin), create(admin, 'other')
    mod = make_staff(admin, 'page-reader', servers=[a])
    assert mod.get(f'/api/servers/{a}/health/events').status_code == 200
    assert mod.get(f'/api/servers/{a}/history?paged=true').status_code == 200
    for path in ['/api/home/activity', f'/api/servers/{b}/health/events', f'/api/servers/{b}/history?paged=true']:
        assert mod.get(path).status_code == 403
    public = TestClient(player_only(admin.app))
    for path in ['/api/home/activity', f'/api/servers/{a}/health/events']:
        assert public.get(path).status_code == 404


@pytest.mark.parametrize('path', ['/api/home/activity', '/api/servers/{sid}/health/events'])
@pytest.mark.parametrize('params', [{'limit': 26}, {'offset': -1}, {'until': 'inf'}, {'since': 'nan'}])
def test_other_page_bounds_are_validated(admin, path, params):
    sid = create(admin)
    assert admin.c.get(path.format(sid=sid), params=params).status_code == 422


def test_page_query_reads_only_lookahead_and_server_scope(busy):
    admin, sid, other, _ = busy
    trace = []
    admin.app.state.db._conn.set_trace_callback(trace.append)
    try:
        page = admin.c.get(f'/api/servers/{sid}/history', params={'paged': True, 'limit': 25, 'offset': 10}).json()
    finally:
        admin.app.state.db._conn.set_trace_callback(None)
    assert len(page['items']) == 25
    queries = [q for q in trace if q.startswith('SELECT id,server_id,at,actor,action,detail')]
    assert len(queries) == 1 and 'LIMIT 26 OFFSET 10' in queries[0]
    assert all(r['server_id'] == sid for r in page['items'])
    empty = admin.c.get(f'/api/servers/{other}/history', params={'paged': True}).json()
    assert empty['items'] == [] and empty['more'] is False


def test_global_activity_does_not_sort_the_entire_audit_table(busy):
    admin, _, _, now = busy
    plan = admin.app.state.db.q('EXPLAIN QUERY PLAN SELECT id,at FROM history WHERE at>=? AND at<=? AND id<=? '
                               'ORDER BY at DESC,id DESC LIMIT 11 OFFSET 0', (now-7*86400, now, 430))
    assert not any('TEMP B-TREE' in row['detail'] for row in plan), [dict(r) for r in plan]


def test_graph_order_and_incremental_list_controls():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is not installed')
    result = subprocess.run([node, str(Path(__file__).with_name('activity_paging_smoke.cjs'))], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
