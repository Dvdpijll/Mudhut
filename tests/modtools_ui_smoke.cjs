// Mocked smoke test for the pack's mod-list tools (code sliced out of app.js; no browser).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('// ---- mod list tools'), b = src.indexOf('// ---- end mod list tools');
assert(a > 0 && b > a, 'mod list tools not found in app.js');
const ctx = {};
vm.runInNewContext(src.slice(a, b) + ';globalThis.St = modStats; globalThis.Fl = modFlags; globalThis.Ma = modMatches;', ctx);
const j = (v) => JSON.stringify(v);
const mods = [
  { project_id: 'a', title: 'Create', filename: 'create-1.20.1.jar', auto: false, server: 'required', pinned: true },
  { project_id: 'b', title: 'Embeddium', filename: 'embeddium.jar', auto: false, server: 'unsupported', pinned: false },
  { project_id: 'c', title: 'Flywheel', filename: 'flywheel.jar', auto: true, server: 'required', pinned: false },
];
assert.strictEqual(j(ctx.St({ mods })), j([['Mods', 3], ['Picked by you', 2], ['Needed by others', 1], ['Players only', 1], ['Pinned', 1]]));
assert.strictEqual(j(ctx.St({})), j([['Mods', 0], ['Picked by you', 0], ['Needed by others', 0], ['Players only', 0], ['Pinned', 0]]));
const bad = new Set(['c']);
assert.strictEqual(ctx.Fl(mods[0], bad), 'pinned'); assert.strictEqual(ctx.Fl(mods[1], bad), 'players'); assert.strictEqual(ctx.Fl(mods[2], bad), 'problem');
assert(ctx.Ma(mods[0], '', 'all', bad)); assert(ctx.Ma(mods[0], 'CREATE', 'all', bad)); assert(ctx.Ma(mods[0], '1.20.1', 'all', bad));   // title or file name, any case
assert(!ctx.Ma(mods[0], 'fly', 'all', bad)); assert(ctx.Ma(mods[2], ' fly ', 'all', bad));
assert(ctx.Ma(mods[1], '', 'players', bad) && !ctx.Ma(mods[0], '', 'players', bad));
assert(ctx.Ma(mods[0], '', 'pinned', bad) && !ctx.Ma(mods[1], '', 'pinned', bad));
assert(ctx.Ma(mods[2], '', 'problem', bad) && !ctx.Ma(mods[0], '', 'problem', bad));
assert(!ctx.Ma(mods[1], 'embed', 'pinned', bad));                                                    // both the text and the chip must fit
// the page wires the box, the chips and the rows to these
assert(/id="mod-find"/.test(src) && /data-modfilter/.test(src) && /data-flags="\$\{modFlags\(m, bad\)\}"/.test(src) && /const applyFind/.test(src));
assert(/modRowMatches\(li\.dataset\.q/.test(src));                                                       // the page and the tests share one rule
assert(/const has = Boolean\(\$\("#mod-find"\)\)/.test(src));                                              // no controls, nothing hidden
console.log('PASS: pack mod list tools');
