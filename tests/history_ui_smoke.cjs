// Mocked smoke test for the History tab helpers (code sliced out of app.js; no browser).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('// ---- history tab'), b = src.indexOf('// ---- end history tab');
assert(a > 0 && b > a, 'history code not found in app.js');
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const ctx = { esc, fieldLabel: (k) => k };
vm.runInNewContext(src.slice(a, b) + ';globalThis.G = historyGroups; globalThis.H = historyHtml; globalThis.D = dayLabel;', ctx);
const j = (v) => JSON.stringify(v);
const noon = (y, m, d) => new Date(y, m, d, 12, 0, 0).getTime() / 1000;
const now = noon(2026, 9, 25);
assert.strictEqual(ctx.D(now - 3600, now), 'Today'); assert.strictEqual(ctx.D(noon(2026, 9, 24), now), 'Yesterday');
assert(!['Today', 'Yesterday'].includes(ctx.D(noon(2026, 9, 20), now)));
const items = [
  { action: 'applied', actor: 'admin', at: now - 60, detail: {} },
  { action: 'backup failed', actor: 'mudhut', at: now - 120, detail: { error: 'disk <full>' } },
  { action: 'settings changed', actor: 'admin', at: noon(2026, 9, 24), detail: { memory_gb: { from: 4, to: 6 } } },
  { action: 'created', actor: 'admin', at: noon(2026, 9, 20), detail: {} },
];
assert.strictEqual(j(ctx.G(items, now).map((g) => [g.label === 'Today' || g.label === 'Yesterday' ? g.label : 'date', g.items.length])), j([['Today', 2], ['Yesterday', 1], ['date', 1]]));
assert.strictEqual(ctx.G(items, now, 'failed').length, 1); assert.strictEqual(ctx.G(items, now, 'changes')[0].items[0].action, 'settings changed');
let h = ctx.H(items, now);
assert(h.includes('Today') && h.includes('Yesterday') && h.includes('class="fail"') && h.includes('disk &lt;full&gt;') && !h.includes('<full>'));
assert(h.includes('→') && h.includes('aria-pressed="true"'));
assert(ctx.H([], now).includes('Nothing yet.')); assert(ctx.H(items, now, 'failed').includes('backup failed') && !ctx.H(items, now, 'failed').includes('created'));
assert(ctx.H([items[0]], now, 'failed').includes('Nothing matches'));
assert(/data-hist/.test(src) && /HISTORY_FILTERS/.test(src));
// an entry from another year says the year, so two Octobers never share one heading
assert(/2025/.test(ctx.D(new Date(2025, 9, 20, 12).getTime() / 1000, now)));
assert(!/2026/.test(ctx.D(noon(2026, 9, 20), now)));
console.log('PASS: history grouping and filters');
