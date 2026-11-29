// Mocked smoke test for swapping one mod for another (code sliced out of app.js; no browser).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('// ---- swap a mod'), b = src.indexOf('// ---- end swap');
assert(a > 0 && b > a, 'swap code not found in app.js');
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const calls = [];
const ctx = { esc, api: async (m, p) => { calls.push([m, p]); if (ctx.fail) throw new Error('Needed by Create'); return { mods: [], removed: ['VeinMiner'] }; } };
vm.runInNewContext(src.slice(a, b) + ';globalThis.N = swapNote; globalThis.O = swapOut;', ctx);
(async () => {
  assert.strictEqual(ctx.N(null), '');
  const h = ctx.N({ project_id: 'AAAAAAAA', title: '<b>Vein</b>Miner' });
  assert(h.includes('Swapping <b>&lt;b&gt;Vein&lt;/b&gt;Miner</b>') && h.includes('id="swap-cancel"') && !h.includes('<b>Vein</b>'));
  const ok = await ctx.O('s1', { project_id: 'AAAAAAAA', title: 'VeinMiner' });
  assert.strictEqual(JSON.stringify(calls[0]), JSON.stringify(['DELETE', '/api/servers/s1/pack/mods/AAAAAAAA'])); assert(ok.pack && !ok.error);
  ctx.fail = true; const bad = await ctx.O('s1', { project_id: 'AAAAAAAA', title: 'VeinMiner' });
  assert.strictEqual(bad.error, 'Needed by Create'); assert(!bad.pack);                    // a refusal is reported, never thrown
  // the page wiring is in place: a Swap button on mods nothing needs, the add handlers finish the swap, a banner with Cancel
  assert(/data-swap="\$\{esc\(m\.project_id\)\}"/.test(src) && /m\.required_by\.length \? "" : `<button class="small ghost" data-swap/.test(src));
  assert(/const afterAdd = async \(r\) =>/.test(src) && (src.match(/await afterAdd\(r\)/g) || []).length === 2);
  assert(/id="swap-banner"/.test(src) && /S\.swapFrom = null; \$\("#swap-banner"\)\.innerHTML = ""/.test(src));
  console.log('PASS: swap a mod');
})().catch(e => { console.error(e); process.exit(1); });
