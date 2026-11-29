// Mocked smoke test for "Use the mods already on this server": the admin panel (app.js) and the Manage panel
// section (play.js). No browser: the code is cut out of the files and run in a vm with a tiny fake DOM and a fake api().
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const [appPath, playPath] = [process.argv[2], process.argv[3]];
assert(appPath && playPath, 'usage: adopt_ui_smoke.cjs app.js play.js');
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const slice = (src, a, b) => { const i = src.indexOf(a), j = src.indexOf(b); assert(i >= 0 && j > i, `markers not found: ${a} .. ${b}`); return src.slice(i, j); };

const pv = () => ({
  available: true, checked: true, found: 6, recognised: 5, unrecognised: 1, already_in_pack: 0, switches_to_own_pack: true, digest: 'a'.repeat(32), notes: [],
  mods: [
    { filename: 'foundry-1.jar', title: "Foundry <b>x</b>", version_number: '1.2', channel: 'release', source: 'modrinth', role: 'mod', library: false, needed_by: [], renamed_to: '', note: '' },
    { filename: 'biomes.jar', title: 'Biomes', version_number: '19', channel: 'beta', source: 'curseforge', role: 'mod', library: false, needed_by: [], renamed_to: 'biomes-19.jar', note: '' },
    { filename: 'minimap.jar', title: 'Minimap', version_number: '1', channel: 'release', source: 'modrinth', role: 'mod', library: false, needed_by: [], renamed_to: '', note: 'it is on your server so it stays there' },
    { filename: 'fabric-api.jar', title: 'Fabric API', version_number: '0.9', channel: 'release', source: 'modrinth', role: 'dependency', library: true, needed_by: ['Foundry', 'Biomes'], renamed_to: '', note: '' },
    { filename: 'pneumono_core.jar', title: 'Pneumono Core', version_number: '2', channel: 'release', source: 'modrinth', role: 'dependency', library: true, needed_by: ['Foundry'], renamed_to: '', note: '' }],
  left_alone: [{ name: 'hand<img src=x onerror=1>.jar', size: 5, status: 'unmatched', reason: 'Not recognised, will be left alone', title: '', version_number: '' }],
  also_needed: [{ project_id: 'ZZZZZZ', title: 'Missing Lib', needed_by: ['Foundry'] }],
});
const noScript = (h) => assert(!/<img src=x|<b>x<\/b>|<script/.test(h), 'unescaped markup in: ' + h.slice(0, 300));

// ===================================================== admin page (app.js) =====================================================
const stub = () => ({ onclick: null, disabled: false, innerHTML: '', dataset: {} });
const mkHost = () => {
  const parts = {}, host = stub();
  host.querySelector = sel => {
    const m = { '[data-adopt-go]': /data-adopt-go/, '[data-adopt-look]': /data-adopt-look/, '[data-adopt-cancel]': /data-adopt-cancel/ }[sel];
    if (!m || !m.test(host.innerHTML)) return null;
    return (parts[sel] ||= stub());
  };
  host.parts = parts;
  return host;
};
const toasts = [];
const actx = { esc, toast: (m, bad) => toasts.push([m, !!bad]) };
vm.runInNewContext(slice(fs.readFileSync(appPath, 'utf8'), '// "Use the mods already here"', '// end adopt panel') + '\nglobalThis.A={adoptPreviewHtml,adoptPanel};', actx);
const { adoptPreviewHtml, adoptPanel } = actx.A;

let h = adoptPreviewHtml(pv());
assert(h.includes('Found 6 jars: 5 recognised, 1 not.'), h);
assert(h.includes('Not recognised, will be left alone') && h.includes('Adopt these mods'));
assert((h.match(/class="mod-row adopt-row"/g) || []).length === 6, h);   // rows use the one-column layout, not the icon/text/buttons grid
assert(h.includes('Foundry &lt;b&gt;x&lt;/b&gt;') && h.includes('hand&lt;img'), 'names are escaped'); noScript(h);
assert(h.includes('dependency') && h.includes('needed by Foundry, Biomes') && h.includes('CurseForge') && h.includes('Apply will call it'));
assert(h.includes('Missing Lib') && h.includes('switch to a build-your-own pack') && h.includes('No restart'));
const one = pv(); one.found = 1; one.recognised = 1; one.unrecognised = 0; one.left_alone = []; one.mods = one.mods.slice(0, 1); one.also_needed = [];
assert(adoptPreviewHtml(one).includes('Found 1 jar: 1 recognised, 0 not.'));
const none = pv(); none.recognised = 0; none.mods = [];
h = adoptPreviewHtml(none);
assert(!h.includes('data-adopt-go') && h.includes('None of these is known'), 'no adopt button when nothing was recognised');
assert(adoptPreviewHtml({ available: false, reason: 'This server follows a published modpack.' }).includes('published modpack'));
assert(!adoptPreviewHtml({ available: false, reason: 'x' }).includes('data-adopt-go'));
h = adoptPreviewHtml({ available: true, checked: false, found: 3, error: "Can't check these right now (couldn't reach Modrinth). Nothing was changed - try again in a minute." });
assert(h.includes('Can&#39;t check these right now') && h.includes('3 jars are') && h.includes('data-adopt-look') && !h.includes('data-adopt-go'));
assert(adoptPreviewHtml({ available: true, checked: true, found: 0, recognised: 0, unrecognised: 0, mods: [], left_alone: [] }).includes('no jar files'));

(async () => {
  const calls = []; let done = null, fail = false;
  const request = async (method, path, body) => {
    calls.push([method, path, body]);
    if (method === 'GET') return pv();
    if (fail) throw new Error('The mods folder changed since you looked. Look again, then adopt.');
    return { adopted: ['Foundry', 'Biomes'], mods: [] };
  };
  const host = mkHost();
  await adoptPanel(host, request, '/api/servers/s1', r => { done = r; });
  assert.deepEqual(calls[0], ['GET', '/api/servers/s1/pack/adopt/preview', undefined]);
  assert(host.innerHTML.includes('Found 6 jars'));
  fail = true;
  await host.parts['[data-adopt-go]'].onclick();
  assert.deepEqual(calls[1], ['POST', '/api/servers/s1/pack/adopt', { digest: 'a'.repeat(32) }], 'adopt sends the digest of what was previewed');
  assert(done === null && toasts.at(-1)[1] === true && host.parts['[data-adopt-go]'].disabled === false, 'a refusal keeps the preview and re-enables the button');
  fail = false;
  await host.parts['[data-adopt-go]'].onclick();
  assert(done && done.adopted.length === 2 && host.innerHTML === '' && /2 mods added/.test(toasts.at(-1)[0]), 'success closes the panel and tells the admin to press Apply');
  const h2 = mkHost();
  await adoptPanel(h2, async () => { throw new Error('boom'); }, '/api/servers/s1', () => {});
  assert(h2.innerHTML.includes('boom') && h2.innerHTML.includes('bad-callout'));
  // two clicks at once make one look, not two racing ones
  const h4 = mkHost(), before = calls.length;
  await Promise.all([adoptPanel(h4, request, '/api/servers/s1', () => {}), adoptPanel(h4, request, '/api/servers/s1', () => {})]);
  assert.strictEqual(calls.slice(before).filter(c => c[0] === 'GET').length, 1, 'only one preview request for a double click');
  const h3 = mkHost();
  await adoptPanel(h3, request, '/api/servers/s1', () => {});
  h3.parts['[data-adopt-cancel]'].onclick();
  assert(h3.innerHTML === '', 'Close empties the panel');

  // ===================================================== Manage panel (play.js) =====================================================
  const play = fs.readFileSync(playPath, 'utf8');
  const els = {};
  const el = sel => (els[sel] ||= { sel, dataset: {}, checked: false, value: '', disabled: false, hidden: false, textContent: '', elements: {} });
  const pcalls = [], ptoasts = [], timers = [];
  let apiImpl = async () => ({});
  const doc = { activeElement: null };
  const pctx = {
    $: sel => el(sel), $$: sel => (sel.startsWith('[data-adopt') ? [el(sel)] : []), icon: () => '', toast: (m, bad) => ptoasts.push([m, !!bad]),
    api: (method, path, body) => { pcalls.push([method, path, body]); return apiImpl(method, path, body); },
    confirm: () => true, document: doc, setTimeout: f => { timers.push(f); return timers.length; }, clearTimeout: () => {},
  };
  const escLine = play.split('\n').find(l => l.startsWith('const esc ='));
  vm.runInNewContext(escLine + '\n' + play.slice(play.indexOf('// ---- Manage panel')) + '\nglobalThis.r={renderManage,manageState,bindManage,renderManageAdopt};', pctx);
  const { renderManage, manageState, bindManage, renderManageAdopt } = pctx.r;
  const base = () => ({
    server: { id: 's1', name: 'S', state: 'running', version: '1.20.1', type: 'FABRIC', online: { online: 0, players: [] }, job: null },
    health: { status: 'ok', recommendations: [] }, backups: [], requests: [], whitelist: [], whitelist_on: true, ops: [],
    settings: { type: 'FABRIC', version: '1.20.1', loader_version: '0.15', pack_source: 'none', custom_pack: false, pending: [], backup_before_apply: true, update_note: '',
                adopt: { available: true, reason: '' } },
  });
  const ui = () => manageState('adopt-' + Math.random());

  // not a build-your-own pack, adopting available: the old note stays and there is a way in
  let m = base(), s = renderManage(m, ui());
  assert(s.includes('managed outside the pack editor') && s.includes('data-adopt-look') && s.includes('Use the mods already on this server'));
  // adopting does not apply: the plain reason instead of a button
  m.settings.adopt = { available: false, reason: 'This server follows a published modpack, which decides its mods.' };
  s = renderManage(m, ui());
  assert(s.includes('follows a published modpack, which decides its mods') && !s.includes('data-adopt-look'));
  // a build-your-own pack with stray jars: the stale notice links to the flow
  m = base(); m.settings.pack_source = 'custom'; m.settings.custom_pack = true;
  let u = ui(); u.pack = { mods: [], problems: [], manual: [], stale: ['a.jar', 'b.jar'], changed: false, type: 'FABRIC', minecraft: '1.20.1', adopt: { available: true, reason: '', jars: 2 } };
  s = renderManage(m, u);
  assert(s.includes('2 old mod files on the server are not in this pack') && s.includes('data-adopt-look'));
  u.pack.adopt.available = false; assert(!renderManage(m, u).includes('data-adopt-look') && renderManage(m, u).includes('Ask the admin'));
  u.pack.adopt.available = true; u.pack.stale = []; u.pack.adopt.jars = 6;
  assert(renderManage(m, u).includes('6 mod files are already on this server'));
  u.pack.mods = [{ project_id: 'AAAAAA', title: 'X', version_number: '1', required_by: [], auto: false, server: 'required', client: 'required' }];
  assert(!renderManage(m, u).includes('already on this server'), 'no offer once the pack has mods and nothing is stray');

  // rendering states
  u = ui(); u.adopt = { state: 'loading' }; assert(renderManageAdopt(u).includes('Reading the mods'));
  u.adopt = { state: 'error', error: 'bad <b>x</b>' }; s = renderManageAdopt(u); assert(s.includes('bad &lt;b&gt;x') && s.includes('Try again'));
  u.adopt = { state: 'ready', pv: pv() }; s = renderManageAdopt(u);
  assert(s.includes('Found 6 jars: 5 recognised, 1 not.') && s.includes('Not recognised, will be left alone') && s.includes('data-adopt-go')); noScript(s);
  u.adopt = { state: 'ready', pv: { available: true, checked: false, found: 2, error: "Can't check these right now (x).", mods: [], left_alone: [] } };
  s = renderManageAdopt(u); assert(s.includes('Can&#39;t check these right now') && !s.includes('data-adopt-go') && s.includes('2 jars are'));
  u.adopt = { state: 'ready', pv: { available: false, reason: 'A custom server runs the server pack.' } };
  assert(renderManageAdopt(u).includes('server pack') && !renderManageAdopt(u).includes('data-adopt-go'));

  // end to end: look, then adopt, with the preview surviving the panel redrawing
  const body = { addEventListener() {}, innerHTML: '', contains: () => false, closest: () => null, querySelectorAll: () => [] };
  const box = { dataset: { manageServer: 'sx' }, open: true, isConnected: true, addEventListener() {} };
  pctx.$ = (sel) => (sel === '[data-manage-body]' ? body : el(sel));
  m = base();
  const reqs = [];
  apiImpl = async (method, path, b) => {
    reqs.push(method + ' ' + path);
    if (path.endsWith('/pack/adopt/preview')) return pv();
    if (path.endsWith('/pack/adopt')) { m.settings.pack_source = 'custom'; m.settings.custom_pack = true; m.settings.pending = ['pack_source', 'custom_mods']; return { adopted: ['Foundry', 'Biomes'], mods: [] }; }
    if (path.endsWith('/manage')) return m;
    if (path.endsWith('/updates')) return { last: null, available: null };
    if (path.endsWith('/pack')) return { mods: [], problems: [], manual: [], stale: [], changed: true, type: 'FABRIC', minecraft: '1.20.1', adopt: { available: true, reason: '', jars: 0 } };
    return {};
  };
  manageState('sx').sub.add('mods');                 // the button lives inside the Mods section, so it is open
  await bindManage(box); await new Promise(r => setImmediate(r));
  assert(body.innerHTML.includes('data-adopt-look'));
  await Promise.all([el('[data-adopt-look]').onclick(), el('[data-adopt-look]').onclick()]);
  assert.strictEqual(pcalls.filter(c => c[1].endsWith('/pack/adopt/preview')).length, 1, 'a double click makes one preview request');
  assert(body.innerHTML.includes('Found 6 jars: 5 recognised, 1 not.'), 'preview shown after the redraw');
  await (async () => { const t = timers.splice(0); for (const f of t) await f(); })();
  assert(body.innerHTML.includes('Found 6 jars'), 'a background redraw keeps the preview');
  await el('[data-adopt-go]').onclick(); await new Promise(r => setImmediate(r));
  const post = pcalls.find(c => c[0] === 'POST' && c[1].endsWith('/pack/adopt'));
  assert(post && post[1] === '/api/play/sx/manage/pack/adopt' && post[2].digest === 'a'.repeat(32));
  assert(/2 mods added/.test(ptoasts.at(-1)[0]) && !body.innerHTML.includes('Found 6 jars'), 'adopted: preview gone, toast says what to do next');
  assert(reqs.some(r => r === 'GET /api/play/sx/manage/pack'), 'the pack is read again for the now-custom server');
  console.log('PASS: adopt panel (admin) and Manage panel section: preview counts, groups, escaping, refusal, outage, adopt flow; DOM/API mocked');
})().catch(e => { console.error(e); process.exit(1); });
