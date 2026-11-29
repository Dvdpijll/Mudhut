// Mocked smoke test for the "Version..." panel on a mod row (extracted from app.js; no browser).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const start = src.indexOf('// "Version..." on a mod row'), end = src.indexOf('const db_public_note');
assert(start > 0 && end > start, 'panel code not found in app.js');
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const stub = () => ({ onclick: null, onchange: null, disabled: false, textContent: '', innerHTML: '', value: '', remove() { this.gone = true; } });
const mk = () => {
  const parts = {}, el = stub();
  el.querySelector = sel => {
    if (!parts[sel]) {
      parts[sel] = stub();
      if (sel === '[data-pick]') parts[sel].value = (/value="([^"]+)" selected/.exec(el.innerHTML) || [])[1];   // what a <select> would report
    }
    return parts[sel];
  };
  el.parts = parts;
  return el;
};
let panel; const appended = [];
const li = { querySelector: () => panel && !panel.gone ? panel : null, appendChild: e => { panel = e; appended.push(e); } };
const calls = [], toasts = [];
const versions = { source: 'modrinth', in_pack: true, current: 'DDDDV018x', pinned: false, minecraft: '1.20.1', versions: [
  { id: 'DDDDV019x', version_number: '19.0.0.96', channel: 'beta', game_versions: ['1.20.1'], date: '2026-03-01T10:00:00Z', current: false },
  { id: 'DDDDV018x', version_number: '18.0.0.592', channel: 'release', game_versions: ['1.20.1'], date: '2025-01-01T00:00:00Z', current: true }] };
const ctx = {
  S: { current: 's1' }, esc, icon: () => '', toast: (m, bad) => toasts.push([m, bad]),
  document: { createElement: mk },
  api: async (method, path, body) => {
    calls.push([method, path, body]);
    if (path.endsWith('/versions')) return versions;
    if (path.includes('/preview')) return { added: ['GlitchCore'], removed: ['Old Lib'] };
    return { mods: [], added: ['GlitchCore'] };
  },
};
vm.runInNewContext(src.slice(start, end) + '\nglobalThis.P = modVersionPanel; globalThis.L = verLabel;', ctx);
// search results: author + download count, escaped, compact numbers
const ms = src.indexOf('const compactCount'), me = src.indexOf('const sideTag');
assert(ms > 0 && me > ms);
const mctx = { esc };
vm.runInNewContext(src.slice(ms, me) + ';globalThis.M = hitMeta; globalThis.C = compactCount;', mctx);
assert.strictEqual(mctx.M({ author: 'jaredlll08', downloads: 43000000 }), 'by jaredlll08 &middot; 43M downloads');
assert.strictEqual(mctx.M({ author: '<b>x</b>', downloads: 1500 }), 'by &lt;b&gt;x&lt;/b&gt; &middot; 1.5K downloads');
assert.strictEqual(mctx.M({ author: '', downloads: 0 }), '');
assert.strictEqual(mctx.M({ author: 'a' }), 'by a');
assert.strictEqual(mctx.C(999) + mctx.C(1000000) + mctx.C(2300000000), '9991M2.3B');
(async () => {
  let done = null;
  await ctx.P(li, { project_id: 'DDDDDD', title: "Biomes O' Plenty" }, r => { done = r; });
  const html = panel.innerHTML;
  assert(html.includes('BETA - 19.0.0.96') && html.includes('2026-03-01'), html);   // labelled by channel and date
  assert(html.includes('(current)') && html.includes('selected'));
  assert(!html.includes('<b>x</b>') && html.includes("Biomes O&#39; Plenty"));          // text is escaped
  assert(panel.parts['[data-use]'].textContent === 'Keep this version' && !panel.parts['[data-use]'].disabled);   // the current one can be kept
  const pick = panel.parts['[data-pick]'];
  pick.value = 'DDDDV019x';
  await pick.onchange();
  assert(panel.parts['.ver-warn'].innerHTML.includes('beta build'));                   // clear warning for a beta
  assert(panel.parts['[data-use]'].textContent === 'Use this beta build' && !panel.parts['[data-use]'].disabled);
  assert(panel.parts['.ver-deps'].innerHTML.includes('GlitchCore') && panel.parts['.ver-deps'].innerHTML.includes('Old Lib'));
  assert(calls.some(c => c[1].includes('/preview?version=DDDDV019x')));
  await panel.parts['[data-use]'].onclick();
  const post = calls.find(c => c[0] === 'POST');
  assert(post && post[1].endsWith('/pack/mods/DDDDDD/version') && post[2].version_id === 'DDDDV019x');
  assert(done && toasts.length === 1 && !toasts[0][1]);
  pick.value = 'DDDDV018x';
  await pick.onchange();
  assert(panel.parts['.ver-warn'].innerHTML === '');                                    // no warning for a release
  await panel.parts['[data-use]'].onclick();
  assert(calls[calls.length - 1][1].endsWith('/pack/mods/DDDDDD/pin') && calls[calls.length - 1][2].pinned === true);
  await ctx.P(li, { project_id: 'DDDDDD', title: 'x' }, () => {});                      // a second click closes the panel
  assert(panel.gone === true);
  console.log('PASS: mod version panel');
})().catch(e => { console.error(e); process.exit(1); });
