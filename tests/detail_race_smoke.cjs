// Switching servers while the last one's details are still loading must never show one server while the
// buttons act on another (review 2026-11-04, finding "wrong-server actions"). Code sliced out of app.js.
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('async function loadDetail'), b = src.indexOf('// ---- detail ----');
const c = src.indexOf('async function select(id'), d = src.indexOf('let detailSeq = 0;');
assert(a > 0 && b > a && c > 0 && d > c, 'loadDetail/select not found in app.js');
const nodes = {};
const el = (sel) => (nodes[sel] ||= { hidden: false, innerHTML: '', dataset: {}, classList: { remove() {}, toggle() {} },
  querySelectorAll: () => [] });
const waits = {};
const ctx = {
  S: { current: null, detail: null }, $: el, esc: (v) => String(v), icon: () => '', serverName: (id) => id,
  toast() {}, loadFailed() {}, renders: [], NAV: { sync() {} },
  renderDetail() { ctx.renders.push([ctx.S.current, ctx.S.detail.id]); el('#detail').dataset.sid = ctx.S.current; el('#detail').dataset.ready = '1'; },
  renderOverviewInPlace() { ctx.renders.push([ctx.S.current, ctx.S.detail.id]); },
  // each server's reply waits until the test releases it
  api: (m, p) => new Promise((res) => { const id = p.split('/').pop(); waits[id] = () => res({ id, settings: { name: id } }); }),
};
vm.runInNewContext(src.slice(c, d + 'let detailSeq = 0;'.length) + '\n' + src.slice(a, b) + '\nglobalThis.select = select; globalThis.loadDetail = loadDetail;', ctx);
(async () => {
  const slow = ctx.select('survival');           // Survival's answer is slow...
  const fast = ctx.select('creative');           // ...the admin clicks Creative before it lands
  waits.creative(); await fast;
  waits.survival(); await slow;                   // the old answer arrives last
  assert.strictEqual(ctx.S.current, 'creative');
  assert.strictEqual(ctx.S.detail.id, 'creative', 'a stale reply replaced the shown server');
  assert(ctx.renders.every(([cur, shown]) => cur === shown), 'drew one server while another was selected: ' + JSON.stringify(ctx.renders));
  // the 10-second refresh overlapping a click is the same race
  const tick = ctx.loadDetail(false);
  const click = ctx.select('survival');
  waits.survival(); await click; waits.creative(); await tick;
  assert.strictEqual(ctx.S.detail.id, 'survival');
  assert(ctx.renders.every(([cur, shown]) => cur === shown));
  console.log('PASS: detail race');
})().catch((e) => { console.error(e); process.exit(1); });
