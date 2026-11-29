// Mocked smoke test for the optional extras: the admin's list and the player's tick boxes (code sliced out of app.js / play.js; no browser).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const app = fs.readFileSync(process.argv[2], 'utf8'), play = fs.readFileSync(process.argv[3], 'utf8');
const slice = (src, a, b) => { const i = src.indexOf(a), j = src.indexOf(b); assert(i > 0 && j > i, `${a} not found`); return src.slice(i, j); };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const icon = () => '';

// ---- admin ----
const A = {}; vm.runInNewContext(slice(app, '// ---- player extras', '// ---- end player extras') + ';globalThis.L = extrasAdminHtml; globalThis.H = extraHitsHtml; globalThis.sz = extraSizeText;', Object.assign(A, { esc, icon }));
assert.strictEqual(A.sz(500), '1 KB'); assert.strictEqual(A.sz(2 * 1048576), '2.0 MB'); assert.strictEqual(A.sz(40 * 1048576), '40 MB');
let h = A.L([], 40);
assert(h.includes('Extras for players') && h.includes('0 of 40') && h.includes('Nothing offered yet') && h.includes('id="extra-search"') && h.includes('Resource packs') && h.includes('Shaders'));
const x = { id: 'RRRRRR', kind: 'resourcepack', title: '<b>Faithful</b>', icon: '', note: 'Sharper "vanilla"', recommended: true, version: '2.0', size: 3 * 1048576, files: 1 };
h = A.L([x, { ...x, id: 'CCCCCC', kind: 'mod', title: 'Minimap', note: '', recommended: false, files: 2 }], 40);
assert(h.includes('2 of 40') && h.includes('&lt;b&gt;Faithful&lt;/b&gt;') && !h.includes('<b>Faithful</b>') && h.includes('Resource pack') && h.includes('2 files'));
assert(h.includes('value="Sharper &quot;vanilla&quot;"') && /data-extra-rec="RRRRRR" checked/.test(h) && !/data-extra-rec="CCCCCC" checked/.test(h));
assert(h.includes('data-extra-del="RRRRRR"') && h.includes('data-extra-note="CCCCCC"') && h.includes('Stop offering'));
h = A.H([{ id: 'AAAAAA', title: 'A<i>', summary: 's', downloads: 12345, icon: '' }, { id: 'BBBBBB', title: 'B', added: true }]);
assert(h.includes('A&lt;i&gt;') && /data-extra-add="BBBBBB" disabled/.test(h) && !/data-extra-add="AAAAAA" disabled/.test(h) && h.includes('already offered') && h.includes('12,345'));
assert(A.H([]).includes('Nothing found'));
assert(/loadExtras\(\);\s*const adoptOpen/.test(app) && /id="extras-card"/.test(app));                                 // the editor draws the card

// the player's side of extras (ticking, needs, the download link) is tried in setup_page_smoke.cjs
// ---- quick picks and the mining helpers (admin)
const A2 = {}; vm.runInNewContext(slice(app, '// ---- player extras', '// ---- end player extras') + ';globalThis.L = extrasAdminHtml; globalThis.M = miningHtml;', Object.assign(A2, { esc, icon }));
const quick = [{ slug: 'embeddium', kind: 'mod', title: 'Embeddium', why: 'Faster graphics. "Needed" first.', added: false }, { slug: 'oculus', kind: 'mod', title: 'Oculus', why: 'Shaders', added: true }];
h = A2.L([], 40, quick);
assert(h.includes('Quick picks') && /data-quick="embeddium" data-quick-kind="mod"/.test(h) && !h.includes('data-quick="oculus"') && h.includes('title="Faster graphics. &quot;Needed&quot; first."'));
assert(!A2.L([], 40, quick.map((q) => ({ ...q, added: true }))).includes('Quick picks') && !A2.L([], 40).includes('Quick picks'));        // nothing left to suggest: no row
h = A2.M([{ slug: 'ultimine-rewind', title: 'FTB <Ultimine>', side: 'everyone', why: 'Mine a vein', added: false }, { slug: 'server-side-vein-miner', title: 'Server side', side: 'server', why: 'Nothing to install', added: false }, { slug: 'liteminer', title: 'Liteminer', side: 'everyone', why: 'x', added: true }]);
assert(h.includes('Mining helpers') && h.includes('FTB &lt;Ultimine&gt;') && !h.includes('<Ultimine>') && h.includes('everyone needs it') && h.includes('players install nothing') && h.includes('need an <b>Apply</b>'));
assert(/data-mining="ultimine-rewind"/.test(h) && /data-mining="server-side-vein-miner"/.test(h) && !h.includes('data-mining="liteminer"') && h.includes('in the pack'));
assert(/loadMining\(\);\s*loadExtras\(\);/.test(app) && /id="mining-card"/.test(app) && /\/suggestions/.test(app));
console.log('PASS: extras');
