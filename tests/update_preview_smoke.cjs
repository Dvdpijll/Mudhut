// Mocked smoke test for the update preview panel (code sliced out of app.js; no browser).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('// ---- update preview'), b = src.indexOf('// ---- end update preview');
assert(a > 0 && b > a, 'update preview code not found in app.js');
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const ctx = { esc, icon: () => '' };
vm.runInNewContext(src.slice(a, b) + ';globalThis.U = updatePreviewHtml;', ctx);
const base = { mods: 12, changes: [], added: [], removed: [], errors: [], pinned: [], digest: 'abcdef0123456789' };
// nothing to do: a plain "up to date" with only a Close button, no Update button
let h = ctx.U(base, true);
assert(h.includes('Everything is up to date') && h.includes('of 12 in the pack') && h.includes('id="upd-cancel"') && !h.includes('id="upd-go"'));
// changes: what moves, betas labelled, dependencies explained, escaped, the reassurance, and the button says how many
h = ctx.U({ ...base, changes: [{ title: '<b>Create</b>', from: '0.5.1', to: '0.6.0', channel: 'beta', auto: false }, { title: 'Flywheel', from: '1.0', to: '1.1', channel: 'release', auto: true }],
  added: [{ title: 'Registrate', version: '2.0', auto: true }], removed: [{ title: 'OldLib', version: '1.0' }], pinned: ['Embeddium'], errors: [{ title: 'Jade', error: 'x' }] }, true);
assert(h.includes('2 mods can be updated') && h.includes('&lt;b&gt;Create&lt;/b&gt;') && !h.includes('<b>Create</b>'));
assert(h.includes('0.5.1') && h.includes('0.6.0') && h.includes('>beta<') && h.includes('needed by another mod'));
assert(h.includes('Will be added') && h.includes('Registrate') && h.includes('Will be removed') && h.includes('OldLib'));
assert(h.includes('Embeddium') && h.includes('Jade') && h.includes('Nothing changes on the server yet') && h.includes('the world is backed up first'));
assert(h.includes('id="upd-go"') && h.includes('Update 2 mods') && h.includes('id="upd-cancel"'));
assert(!ctx.U({ ...base, changes: [{ title: 'A', from: '1', to: '2', channel: 'release' }] }, false).includes('backed up first'));
assert(ctx.U({ ...base, changes: [{ title: 'A', from: '1', to: '2', channel: 'release' }] }, true).includes('1 mod can be updated'));
// the page: the button now checks first, then updates with the digest it was shown
assert(/Check for updates<\/button>/.test(src) && /pack\/update\/preview/.test(src) && /doUpdate\(p\.digest\)/.test(src) && /\{ digest \}/.test(src));
console.log('PASS: update preview');
