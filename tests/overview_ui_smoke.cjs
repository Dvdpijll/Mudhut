// Mocked smoke test for the Overview dashboard (code sliced out of app.js; no browser).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('function tabOverview'), b = src.indexOf('// ---- version pickers');
assert(a > 0 && b > a, 'overview code not found in app.js');
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const nodes = {};
const el = id => (nodes[id] ||= { innerHTML: '' });
const gotos = [];
const base = () => ({ settings: { gamemode: 'survival', difficulty: 'normal', hardcore: false, pvp: true, whitelist_enabled: true, pack_source: 'none', type: 'VANILLA', loader_version: '', version: '1.21.1',
    memory_gb: 4, auto_sleep: true, publish_port: 0, backup_every_hours: 6, backup_before_apply: true, data_path: '/x' },
  status: { state: 'running', started_at: '2026-01-01T00:00:00Z' }, memory: { used_mb: 1000, limit_mb: 5000 }, container_limit_mb: 5120, image: 'a:java21',
  players: { online: 1, max: 10, players: ['Steve'] }, whitelist: [], ops: [], pending: [] });
const ctx = {
  S: { current: 's1', tab: 'overview', servers: [{ id: 's1', health: 'ok' }], detail: base() },
  esc, icon: n => `<i ${n}>`, $: sel => el(sel), ago: () => '3 h', packSummary: () => 'none', STATE_TEXT: { running: 'Running' },
  agoAt: at => (Date.now() / 1000 - at < 90 ? 'just now' : '2 h'), renderDetail() { ctx.rendered = (ctx.rendered || 0) + 1; },
  api: async (m, p) => p.endsWith('/history') ? ctx.hist : ctx.back,
  document: { querySelectorAll: sel => sel.startsWith('#ov-care') ? (ctx.gotoButtons || []) : [] }, TOP_OF: { overview: 'overview', health: 'overview', stats: 'overview', history: 'overview', console: 'console' },
  can: () => true, MOD_TABS: { settings: 'settings' }, renderTabHints() {},
};
// 0.48+: the status words come from shared helpers defined near the top of app.js
const grab = (start, end) => { const i = src.indexOf(start); assert(i >= 0, start); return src.slice(i, src.indexOf(end, i) + end.length); };
const shared = [grab('const PHASE_TEXT = {', '};'), grab('const PHASE_NEXT = {', '};'), grab('const phaseOf = ', ');') ].join('\n') + '\n';
vm.runInNewContext(shared + src.slice(a, b) + ';globalThis.T = tabOverview; globalThis.A = attentionItems; globalThis.X = overviewExtras; globalThis.sinceAt = sinceAt;', ctx);
const now = 1_800_000_000, ok = (age) => ({ state: 'ok', created_at: now - age });
(async () => {
  // pure rules: worst first, quiet when all is well
  const d = base();
  assert.strictEqual(ctx.A(d, 'ok', [ok(3600)], now).length, 0);
  d.start_failure = { message: 'Out of memory' }; d.pending = ['memory_gb', 'version'];
  let items = ctx.A(d, 'bad', [ok(3600)], now);
  assert.strictEqual(items.map(i => i.level).join(), 'bad,bad,warn'); assert(/Out of memory/.test(items[0].text) && /2 saved changes are waiting/.test(items[2].text));
  assert.strictEqual(ctx.A({ ...base(), pending: ['(never applied)'] }, 'ok', [ok(1)], now).length, 0);          // brand new: the banner already says so
  d.start_failure = null; d.pending = []; d.memory = { used_mb: 4800, limit_mb: 5000 };
  assert(ctx.A(d, 'ok', [ok(60)], now).some(i => /Memory is nearly full/.test(i.text)));
  assert(ctx.A(base(), 'ok', [], now).some(i => i.text === 'No backup yet' && i.goto === 'backups'));
  assert(ctx.A(base(), 'ok', [ok(6 * 3600 * 3)], now).some(i => /18 hours old/.test(i.text)));                   // scheduled every 6 h, 3 missed
  const wl = base(); wl.settings.whitelist_enabled = false; assert(ctx.A(wl, 'ok', [ok(60)], now).some(i => i.level === 'info' && i.goto === 'people'));
  const off = base(); off.status.state = 'exited'; off.settings.whitelist_enabled = false; assert.strictEqual(ctx.A(off, 'ok', [ok(60)], now).length, 0);
  assert.strictEqual(ctx.sinceAt(Date.now() / 1000), 'just now'); assert.strictEqual(ctx.sinceAt(1), '2 h ago');

  // new servers and servers with backups off are not nagged about backups; lateness matches the server's own alert (1.5 x)
  const fresh = base(); fresh.pending = ['(never applied)']; assert.strictEqual(ctx.A(fresh, 'ok', [], now).length, 0);
  const noBk = base(); noBk.settings.backup_every_hours = 0; assert.strictEqual(ctx.A(noBk, 'ok', [], now).length, 0);
  assert(ctx.A(base(), 'ok', [ok(6 * 3600 * 2)], now).some(i => /12 hours old/.test(i.text)));   // 2 intervals > 1.5
  assert.strictEqual(ctx.A(base(), 'ok', [ok(6 * 3600 * 1.4)], now).length, 0);

  // the page: quick buttons, both cards, then they fill in
  ctx.hist = [{ action: 'applied', actor: '<b>admin</b>', at: Date.now() / 1000 - 5 }, { action: 'backup failed', actor: 'mudhut', at: 1 }];
  ctx.back = { backups: [{ state: 'ok', created_at: Date.now() / 1000 - 7200 }] };
  ctx.gotoButtons = [{ dataset: { goto: 'console' }, onclick: null }];
  const host = { innerHTML: '', querySelectorAll: () => ctx.gotoButtons };
  ctx.T(host);
  let h = host.innerHTML;
  assert(h.includes('id="ov-care"') && h.includes('At a glance') && !h.includes('ov-activity') && !h.includes('Quick actions'));
  // 0.52.0: the stat cards link to the exact Settings section
  assert(h.includes('href="#s/s1/settings/gameplay"') && h.includes('href="#s/s1/settings/resources"') && h.includes('href="#s/s1/settings/version"'));
  ctx.gotoButtons[0].onclick(); assert.strictEqual(ctx.S.tab, 'console'); assert.strictEqual(ctx.rendered, 1); ctx.S.tab = 'overview';
  await new Promise(r => setTimeout(r, 5));
  assert(el('#ov-care').innerHTML.includes('All good') && el('#ov-care').innerHTML.includes('Last backup 2 h ago'));

  // the 10 s refresh redraws the page: the cards come straight back from memory, with no new requests
  let reqs = 0; const real = ctx.api; ctx.api = async (...a) => { reqs++; return real(...a); };
  nodes['#ov-care'].innerHTML = 'wiped'; ctx.T(host); nodes['#ov-care'].innerHTML = 'wiped'; await ctx.X('s1');
  assert(el('#ov-care').innerHTML.includes('All good') && reqs === 0);

  // leaving the tab before the answer arrives must not write into another page
  ctx.api = real; nodes['#ov-care'].innerHTML = 'untouched'; ctx.S.tab = 'console';
  await ctx.X('s1'); assert.strictEqual(nodes['#ov-care'].innerHTML, 'untouched');

  // a server we know nothing about yet, with both requests failing: never "All good"
  ctx.S.tab = 'overview'; ctx.S.current = 's2'; ctx.S.servers = [{ id: 's2', health: 'ok' }]; ctx.api = async () => { throw new Error('x'); };
  await ctx.X('s2');
  const bad = el('#ov-care').innerHTML; assert(!bad.includes('All good') && bad.includes('Backups could not be checked'));
  console.log('PASS: overview dashboard');
})().catch(e => { console.error(e); process.exit(1); });
