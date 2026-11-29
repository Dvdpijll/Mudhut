// Mocked smoke test for the player-page Manage panel (play.js): render states + the confirm / no-rebuild behaviour.
// No browser: the functions are run in a vm with a tiny fake DOM and a fake api().
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const source = fs.readFileSync(process.argv[2], 'utf8');
const esc = source.split('\n').find((l) => l.startsWith('const esc ='));
const tail = source.slice(source.indexOf('// ---- Manage panel'));

const els = {};
const el = (sel) => (els[sel] ||= { sel, dataset: {}, checked: false, value: '', disabled: false, hidden: false, textContent: '', elements: {} });
const calls = [], toasts = [], timers = [];
let apiImpl = async () => ({});
const doc = { activeElement: null };
const ctx = {
  $: (sel) => el(sel), $$: () => [], icon: () => '', toast: (m, bad) => toasts.push([m, !!bad]),
  api: (method, path, body) => { calls.push([method, path, body]); return apiImpl(method, path, body); },
  confirm: () => true, document: doc, setTimeout: (f) => { timers.push(f); return timers.length; }, clearTimeout: (id) => { if (id) timers[id - 1] = () => {}; },
};
vm.runInNewContext(esc + '\n' + tail + '\nglobalThis.r={renderManage,renderManagePlan,manageState,sendConfirmable,bindManage,manageUpdateText};', ctx);
const { renderManage, renderManagePlan, manageState, sendConfirmable, bindManage } = ctx.r;

const base = () => ({
  server: { id: 's1', name: 'S', state: 'running', version: '1.20.1', type: 'FORGE', online: { online: 0, players: [] }, job: null },
  health: { status: 'ok', recommendations: [] }, backups: [], requests: [], whitelist: [], whitelist_on: true,
  ops: [{ uuid: 'u1', name: '<img src=x onerror=1>' }],
  settings: { type: 'FORGE', version: '1.20.1', loader_version: '47.2.0', pack_source: 'none', custom_pack: false, pending: [], backup_before_apply: true, update_note: '' },
});
const ui = () => manageState('render-' + Math.random());
const noScript = (h) => assert(!/<img src=x|<script/.test(h), 'unescaped markup in: ' + h.slice(0, 200));

// --- Operators, Versions, Updates, Mods: plain server (no pack) ---
let m = base(), h = renderManage(m, ui());
assert(h.includes('data-op-add') && h.includes('data-op-remove="u1"')); noScript(h);
assert(h.includes('Change version…') && h.includes('forge') && h.includes('47.2.0'));
assert(h.includes('managed outside the pack editor'), 'non-custom pack gets the plain mods note');
assert(!h.includes('data-apply'), 'no banner without pending changes');
assert(!h.includes('data-pack-update'));

// --- Pending changes banner ---
m = base(); m.settings.pending = ['version', 'loader_version', 'custom_mods'];
h = renderManage(m, ui());
assert(h.includes('data-apply') && h.includes('Apply changes (restarts the server, backs up first)'));
assert(h.includes('Minecraft version, Loader version, Mod list'));
m.settings.backup_before_apply = false; h = renderManage(m, ui());
assert(!h.includes('backs up first'), 'does not promise a backup that will not happen');
m.settings.pending = ['(never applied)']; assert(renderManage(m, ui()).includes('Not started yet'));

// --- Published modpack: no pickers, a clear message ---
m = base(); m.settings.pack_source = 'modrinth';
h = renderManage(m, ui());
assert(h.includes('follows a published modpack') && !h.includes('data-ver-open'));

// --- Version picker open: world-upgrade warning appears only for another Minecraft version ---
m = base(); let u = ui(); u.verOpen = true; u.mcList = ['1.21.1', '1.20.1']; u.mc = '1.21.1'; u.loaders = [{ id: '52.0.1', label: '52.0.1', recommended: true }]; u.loader = '';
h = renderManage(m, u);
assert(h.includes('data-ver-mc') && h.includes('data-ver-loader') && h.includes('Moving to Minecraft 1.21.1') && h.includes('52.0.1 - recommended'));
assert(!/data-ver-save disabled/.test(h));
u.mc = '1.20.1'; u.loader = '47.2.0'; h = renderManage(m, u);
assert(!h.includes('Moving to Minecraft') && /data-ver-save disabled/.test(h), 'unchanged version cannot be saved');
m.settings.type = 'PAPER'; h = renderManage(m, u); assert(!h.includes('data-ver-loader'), 'no loader picker for non-loader servers');

// --- Updates: supported / unsupported, plan, last result, rollback ---
m = base(); u = ui();
u.upd = { last: { state: 'updated', at: 1700000000, mc_changed: false }, available: { has: true, loader: '47.3.0', mods: 2 } };
h = renderManage(m, u);
assert(h.includes('data-upd-check') && h.includes('data-upd-rollback') && h.includes('Updates are available') && h.includes('Updated and running.'));
u.upd.last.state = 'rolled back'; h = renderManage(m, u);
assert(h.includes('bad-callout') && !h.includes('data-upd-rollback'));
m.settings.update_note = 'Updates need a Forge server'; h = renderManage(m, u);
assert(h.includes('Updates need a Forge server') && !h.includes('data-upd-check'));
const plan = { supported: true, applied: true, pending: false, has_changes: true, digest: 'd', loader: { current: '1', new: '2' }, new_minecraft: '', minecraft: '1.20.1',
  mods: [{ title: '<b>Mod</b>', from: 'a', to: 'b' }], mod_errors: [{ title: 'X', error: '<script>' }], notes: ['note'] };
let ph = renderManagePlan(plan);
assert(ph.includes('data-upd-go') && ph.includes('1 mod update') && !ph.includes('<script>') && !ph.includes('<b>Mod</b>'));
assert(renderManagePlan({ ...plan, has_changes: false, mods: [] }).includes('up to date'));
assert(renderManagePlan({ ...plan, pending: true }).includes('Apply the pending changes first'));
assert(renderManagePlan({ supported: false, reason: 'nope' }).includes('nope'));

// --- Mods for a custom pack, with the room left for a per-mod "Version…" control ---
m = base(); m.settings.custom_pack = true; m.settings.pack_source = 'custom'; u = ui(); u.sub.add('mods');
h = renderManage(m, u); assert(h.includes('Loading the pack'));
u.pack = { type: 'FORGE', minecraft: '1.20.1', changed: true, stale: ['old.jar'], manual: [{ title: 'Hand' }], problems: [{ project_id: 'p2', problem: 'needs 1.21' }],
  mods: [{ project_id: 'p1', title: '<img src=x onerror=1>', version_number: '1.0', auto: false, required_by: [], server: 'required', client: 'required', source: 'modrinth' },
         { project_id: 'h2', title: 'Have', version_number: '1', auto: false, required_by: [], server: 'required', client: 'required', source: 'modrinth' },
         { project_id: 'p2', title: 'Dep', version_number: '2', auto: true, required_by: ['p1'], server: 'unsupported', client: 'required', source: 'curseforge', channel: 'beta' }] };
u.hits = [{ id: 'h1', title: 'Hit', summary: 's', added: false }, { id: 'h2', title: 'Have', summary: '', added: false }];
h = renderManage(m, u); noScript(h);
assert(h.includes('data-mod-extra="p1"') && h.includes('data-side="p1"') && h.includes('data-del="p1"') && !h.includes('data-del="p2"'), 'required mods cannot be removed');
assert(h.includes('data-pack-update') && h.includes('data-mod-search') && h.includes('data-add="h1"') && /data-add="h2" disabled/.test(h));
assert(h.includes('old mod file') && h.includes('must be downloaded by hand') && h.includes('mod problem') && h.includes('mod list has changed'));
// removing a mod frees its Add button again (state comes from the live pack, not the old search answer)
u.pack.mods = u.pack.mods.filter((x) => x.project_id !== 'h2'); h = renderManage(m, u); assert(!/data-add="h2" disabled/.test(h));
// drafts survive a redraw; a pack that failed to load says so and offers a retry
u.q = 'sodi'; u.updDraft.minecraft = '1.21.1'; u.opName = 'Steve'; h = renderManage(m, u);
assert(h.includes('value="sodi"') && h.includes('value="1.21.1"') && h.includes('value="Steve"'));
u.checking = true; h = renderManage(m, u); assert(h.includes('Checking…') && /data-upd-check disabled/.test(h)); u.checking = false;
u.planErr = 'Modrinth is down'; h = renderManage(m, u); assert(h.includes('Modrinth is down')); u.planErr = '';
const keep = u.pack; u.pack = null; u.packErr = 'pack timed out'; h = renderManage(m, u); assert(h.includes('pack timed out') && h.includes('data-pack-retry')); u.pack = keep; u.packErr = '';
u.source = 'curseforge'; u.cf = { project: 'h1', files: [{ id: '9', name: 'F', channel: 'release', blocked: false }] }; h = renderManage(m, u);
assert(h.includes('data-cf-file') && h.includes('data-cf-add'));

// --- Confirm flow: power / apply ask only when the server says players are online ---
(async () => {
  let seen = [];
  const players = async (_m, _p, b) => { seen.push(b.confirm); if (!b.confirm) throw new Error('2 players are online and will be disconnected. Confirm to continue.'); return {}; };
  apiImpl = players; ctx.confirm = () => true;
  assert.equal(await sendConfirmable((c) => ctx.api('POST', '/x', { confirm: c })), true); assert.deepEqual(seen, [false, true]);
  seen = []; ctx.confirm = () => false;
  assert.equal(await sendConfirmable((c) => ctx.api('POST', '/x', { confirm: c })), false); assert.deepEqual(seen, [false], 'declining sends nothing more');
  apiImpl = async () => { throw new Error('Pack problems'); };
  await assert.rejects(sendConfirmable((c) => ctx.api('POST', '/x', { confirm: c })), /Pack problems/);

  // --- bindManage end to end: apply button, and no rebuild under someone who is typing ---
  const body = { addEventListener() {}, innerHTML: '', contains: (e) => e === doc.activeElement, closest: () => null, querySelectorAll: () => [] };
  const box = { dataset: { manageServer: 'sx' }, open: true, isConnected: true, addEventListener() {} };
  ctx.$ = (sel, root) => (sel === '[data-manage-body]' ? body : el(sel));
  m = base(); m.settings.pending = ['version'];
  const reqs = [];
  apiImpl = async (method, path, b) => {
    reqs.push(method + ' ' + path);
    if (method === 'GET' && path.endsWith('/manage')) return m;
    if (path.endsWith('/updates')) return { last: null, available: null };
    if (path.endsWith('/apply')) { if (!b.confirm) throw new Error('1 player is online and will be disconnected while it restarts. Confirm to continue.'); return { id: 1 }; }
    return {};
  };
  ctx.confirm = () => true;
  await bindManage(box); await new Promise((r) => setImmediate(r));
  assert(body.innerHTML.includes('data-apply'), 'panel drew');
  await el('[data-apply]').onclick();
  assert.deepEqual(reqs.filter((x) => x.includes('/apply')), ['POST /api/play/sx/manage/apply', 'POST /api/play/sx/manage/apply'], 'asked, confirmed, sent again');
  assert(toasts.some(([t]) => /Applying/.test(t)));

  // background refresh while an input inside the panel has focus -> no GET at all
  reqs.length = 0; doc.activeElement = { tagName: 'INPUT' }; const before = body.innerHTML;
  await (async () => { const t = timers.splice(0); for (const f of t) await f(); })();
  assert(!reqs.some((x) => x.startsWith('GET')), 'typing guard: ' + reqs.join());
  assert.equal(body.innerHTML, before);
  // a job is running: the 3-second poll asks for the overview only; when it ends the rest is read again
  m.server.job = { kind: 'apply', state: 'running' }; doc.activeElement = null; reqs.length = 0;
  await bindManage(box); await new Promise((r) => setImmediate(r)); reqs.length = 0;
  await (async () => { const t = timers.splice(0); for (const f of t) await f(); })();
  assert.deepEqual(reqs, ['GET /api/play/sx/manage'], 'poll while busy: ' + reqs.join());
  m.server.job = null; reqs.length = 0;
  await (async () => { const t = timers.splice(0); for (const f of t) await f(); })();
  assert(reqs.includes('GET /api/play/sx/manage/updates'), 'job ended: update data re-read: ' + reqs.join());
  console.log('PASS: Manage panel render states (ops, versions, pending/apply, updates, mods), escaping, confirm flow, typing guard; DOM/API mocked');
})().catch((e) => { console.error(e); process.exit(1); });
