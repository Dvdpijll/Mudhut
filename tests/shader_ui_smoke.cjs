// Mocked smoke test for the one-press shader support (code sliced out of app.js; no browser).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('// ---- shader support'), b = src.indexOf('// ---- end shader support');
assert(a > 0 && b > a, 'shader code not found in app.js');
const calls = [];
let rebuildFails = false;
const mods = [{ slug: 'embeddium', project_id: 'EMB', server: 'unsupported' }];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const ctx = { esc, icon: () => '', api: async (m, p, body) => {
  calls.push([m, p, body]);
  if (p.endsWith('/pack/mods')) { mods.push({ slug: body.project, project_id: 'OCU', server: ctx.addedServer || 'required' }); return { mods: [...mods] }; }
  if (p.endsWith('/side')) { mods.find((x) => x.project_id === 'OCU').server = 'unsupported'; return { mods: [...mods] }; }
  if (p.endsWith('/rebuild')) { if (rebuildFails) throw new Error('Apply first'); return { mods: [...mods], rebuilt: true }; }
} };
vm.runInNewContext(src.slice(a, b) + ';globalThis.O = shaderOffer; globalThis.A = addShaderSupport; globalThis.R = checkRow;', ctx);
(async () => {
  // the offer comes from the server's pack checks: present when the check is, absent otherwise
  const chk = (slug, name) => ({ checks: [{ id: 'shaders', fix: { kind: 'shaders', slug, name } }] });
  assert.strictEqual(ctx.O(chk('oculus', 'Oculus')).slug, 'oculus'); assert.strictEqual(ctx.O(chk('iris', 'Iris')).name, 'Iris');
  assert.strictEqual(ctx.O({ checks: [{ id: 'renderers' }] }), null); assert.strictEqual(ctx.O({ checks: [] }), null); assert.strictEqual(ctx.O({}), null);
  // a check row: level class, text escaped, and the right fix button (or none)
  const row = ctx.R({ id: 'x', level: 'warn', title: 'Two <b>clash</b>', detail: 'Keep "one"', fix: null });
  assert(row.includes('check-row warn') && row.includes('Two &lt;b&gt;clash&lt;/b&gt;') && row.includes('Keep &quot;one&quot;') && !row.includes('<button') && !row.includes('<b>clash'));
  const sh = ctx.R({ id: 'shaders', level: 'info', title: 't', detail: 'd', fix: { kind: 'shaders', slug: 'oculus', name: 'Oculus' } });
  assert(sh.includes('id="pack-shaders"') && sh.includes('Add Oculus'));
  const po = ctx.R({ id: 'client-only', level: 'warn', title: 't', detail: 'd', fix: { kind: 'players-only', mods: [{ project_id: 'AAAAAAAA' }, { project_id: 'BBBBBBBB' }] } });
  assert(po.includes('data-fix-players-only="AAAAAAAA,BBBBBBBB"') && po.includes('Make them players only'));
  // add, mark players-only, rebuild - in that order
  let r = await ctx.A('s1', { slug: 'oculus', name: 'Oculus' });
  assert.deepStrictEqual(calls.map((c) => c[0] + ' ' + c[1].replace('/api/servers/s1', '')), ['POST /pack/mods', 'POST /pack/mods/OCU/side', 'POST /pack/rebuild']);
  assert.strictEqual(calls[0][2].project, 'oculus'); assert.strictEqual(calls[1][2].client_only, true);
  assert.strictEqual(r.rebuilt, true); assert.strictEqual(r.pack.rebuilt, true);
  // already players-only when added: no side call. A rebuild that needs Apply is reported, not thrown
  calls.length = 0; mods.pop(); ctx.addedServer = 'unsupported'; rebuildFails = true;
  r = await ctx.A('s1', { slug: 'oculus', name: 'Oculus' });
  assert.deepStrictEqual(calls.map((c) => c[1].split('/').pop()), ['mods', 'rebuild']); assert.strictEqual(r.rebuilt, false);
  console.log('PASS: shader support');
})().catch((e) => { console.error(e); process.exit(1); });
