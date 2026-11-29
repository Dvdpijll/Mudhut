// Mocked smoke test for the CUSTOM server type's settings form (no browser): argv[2] = mudhut/static/app.js
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('const FIELDS = ['), b = src.indexOf('function readForm');
assert(a > 0 && b > a, 'form definition not found');
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const labels = [];
const make = (attrs) => ({ dataset: attrs, hidden: false });
const memLabel = { kids: [], append(el) { this.kids.push(el); } };
let created = 0;
const doc = { createElement: () => { created++; return { dataset: {}, hidden: false, textContent: '' }; } };
const drafted = {};
const ctx = { esc, document: doc, isMod: () => false,     // the admin's form
  S: { current: 's1', detail: { settings: { type: 'FABRIC', java: 'auto', live_map: true, memory_gb: 3 } } },
  Drafts: { edit: (sid, k, raw) => { drafted[k] = raw; }, raw: () => undefined }, rawOfField: (f, v) => String(v ?? '') };
vm.runInNewContext(src.slice(a, b) + '\nglobalThis.X={FIELDS,fieldHtml,applyTypeUi};', ctx);
const { FIELDS, fieldHtml, applyTypeUi } = ctx.X;

// 1. the new fields exist and are marked as CUSTOM-only / hidden for CUSTOM
const all = FIELDS.flatMap(([, f]) => f);
const byKey = Object.fromEntries(all.map(f => [f.key, f]));
for (const k of ['custom_jar', 'jvm_args', 'start_timeout_minutes']) assert(byKey[k], k + ' missing');
assert(byKey.type.options.includes('CUSTOM') && byKey.java.options.includes('25'));
assert(/^<label data-only="CUSTOM" hidden/.test(fieldHtml(byKey.custom_jar, 'x.jar')), 'custom_jar must start hidden');
assert(/^<label data-hide-for="CUSTOM" class="check"/.test(fieldHtml(byKey.live_map, true)), 'live map hidden for CUSTOM');
assert(!/data-only/.test(fieldHtml(byKey.name, 'n')), 'ordinary fields are not marked');
assert(fieldHtml(byKey.jvm_args, '<b>').includes('&lt;b&gt;'), 'values are escaped');

// 2. applyTypeUi shows/hides and picks sensible values
const jarLabel = make({ only: 'CUSTOM' }), mapLabel = make({ hideFor: 'CUSTOM' });
const form = (type, extra = {}) => ({
  elements: { type: { value: type }, java: { value: 'auto' }, live_map: { checked: true },
              memory_gb: { value: '3', closest: () => memLabel }, ...extra },
  querySelectorAll: sel => sel === '[data-only]' ? [jarLabel] : sel === '[data-hide-for]' ? [mapLabel] : [],
  querySelector: sel => sel === '[data-memory-hint]' ? memLabel.kids[0] || null : null,
});
let f = form('CUSTOM');
applyTypeUi(f, true);
assert.strictEqual(jarLabel.hidden, false); assert.strictEqual(mapLabel.hidden, true);
assert.strictEqual(f.elements.java.value, '21', 'auto Java is replaced');
assert.strictEqual(f.elements.live_map.checked, false);
assert.strictEqual(f.elements.memory_gb.value, 6, 'a small heap is raised when switching');
assert(memLabel.kids[0].textContent.includes('GregTech New Horizons') && memLabel.kids[0].hidden === false);

f = form('PAPER');
applyTypeUi(f, true);
assert.strictEqual(jarLabel.hidden, true); assert.strictEqual(mapLabel.hidden, false);
assert.strictEqual(f.elements.java.value, 'auto'); assert.strictEqual(f.elements.live_map.checked, true);
assert.strictEqual(f.elements.memory_gb.value, '3');
assert.strictEqual(memLabel.kids[0].hidden, true, 'the memory note is only for custom servers');

f = form('CUSTOM', { memory_gb: { value: '8', closest: () => memLabel }, java: { value: '17' } });
applyTypeUi(f, false);
assert.strictEqual(f.elements.memory_gb.value, '8'); assert.strictEqual(f.elements.java.value, '17');
console.log('ok');
