// The setup page: which steps each kind of world gets, the already-in-the-pack line, ticking and what it needs, the summary and
// the download link, the tip, ticks the pack no longer offers, and the bar's button.
const assert = require('assert');
const { makeEnv, world, state } = require('./play_vm.cjs');
const files = ['play.js', 'play-shell.js', 'play-home.js', 'play-world.js', 'play-setup.js'];
const steps = (html) => (html.match(/class="st-n">\d+</g) || []).length;

function page(hash) {
  const e = makeEnv({ hash: hash || '#foundry/setup' });
  e.load(...files);
  e.stub();
  return e;
}
const x = (id, title, o = {}) => ({ id, title, kind: o.kind || 'mod', size: o.size || 1048576, note: o.note || '', group: o.group || 'Handy', needs: o.needs || [], recommended: !!o.recommended });
const EXTRAS_URL = 'https://m.example/api/play/foundry/custom.mrpack';
const customPack = (o = {}) => ({ kind: 'modrinth', label: 'Foundry pack', download: 'https://m.example/api/play/packs/abc/Foundry.mrpack', packwiz: 'https://m.example/p', manual: null, page: null,
  client_mods: [], pack_mods: ['Create', 'Jade'], suggested: [], tip: null, ...o });
const foundry = (join, o = {}) => world('foundry', { name: 'Foundry', state: 'running', phase: 'running', mods: 2, loader_version: '21.1.77', join, ...o });
const give = (e, st) => e.run('globalThis.S = ' + JSON.stringify(st));

// ---- steps: a custom pack with extras has five; a Modrinth pack without extras four (no extras step); CurseForge links the pack page; loader-only names the loader
let e = page();
const withExtras = customPack({ extras_url: EXTRAS_URL, suggested: [x('SSSSSS', 'Complementary Reimagined', { kind: 'shader', group: 'Shader packs' })] });
give(e, state([foundry(withExtras)]));
let html = e.run('setupHtml(S.servers[0], S, [])');
assert.strictEqual(steps(html), 5, 'Prism, the pack, extras, the link, launch');
assert(/Get Prism Launcher/.test(html) && /Pick extras/.test(html) && /Paste this link into Prism/.test(html) && /Launch it, then add the server/.test(html) && /Not using Prism\? Set it up by hand/.test(html));
html = e.run('setupHtml(Object.assign({}, S.servers[0], { join: ' + JSON.stringify(customPack()) + ' }), S, [])');
assert.strictEqual(steps(html), 4); assert(!/Pick extras|data-x=/.test(html), 'a pack with nothing to tick has no extras step');
const cf = { kind: 'curseforge', label: 'Big Pack', download: null, page: 'https://www.curseforge.com/minecraft/modpacks/big/files/1' };
html = e.run('setupHtml(Object.assign({}, S.servers[0], { join: ' + JSON.stringify(cf) + ' }), S, [])');
assert(html.includes('https://www.curseforge.com/minecraft/modpacks/big/files/1') && !/Pick extras/.test(html));
const loaderOnly = { kind: 'loader', loader: 'neoforge', label: null, download: null, page: null };
html = e.run('setupHtml(Object.assign({}, S.servers[0], { join: ' + JSON.stringify(loaderOnly) + ' }), S, [])');
assert(/Install NeoForge 1\.21\.1/.test(html) && steps(html) === 3, html.match(/<h2>[^<]*/g).join(' | '));

// ---- Prism imports by link: Add Instance, Import, paste. The link is on the page with a copy button and carries the ticks
html = e.run('setupHtml(Object.assign({}, S.servers[0], { join: ' + JSON.stringify(customPack()) + ' }), S, [])');
assert(/<b>Add Instance<\/b>/.test(html) && /<b>Import<\/b>/.test(html), 'says how to import in Prism');
const plain = customPack().download;
assert(html.includes(`data-prism-url>${plain}<`) && html.includes(`data-copy="${plain}"`), 'the pack link is shown and copies');
html = e.run('setupHtml(S.servers[0], S, ["SSSSSS"])');
assert(html.includes(`data-copy="${EXTRAS_URL}?x=SSSSSS"`), 'with extras ticked the link includes them');
html = e.run('setupHtml(Object.assign({}, S.servers[0], { join: ' + JSON.stringify(cf) + ' }), S, [])');
assert(!/data-prism-url/.test(html), 'a CurseForge pack has no link to import');
html = e.run('setupHtml(Object.assign({}, S.servers[0], { join: ' + JSON.stringify(loaderOnly) + ' }), S, [])');
assert(!/data-prism-url/.test(html), 'a loader-only world has no link to import');

// ---- the pack's client-side mods are named so nobody adds them twice; the full list is on offer
html = e.run('setupHtml(Object.assign({}, S.servers[0], { join: ' + JSON.stringify(customPack({ client_mods: ['Oculus', 'Embeddium'] })) + ' }), S, [])');
assert(html.includes("Already in it for your game: Oculus, Embeddium. You don't need to add these."));
assert(/See all 2 mods/.test(html) && html.includes('<li>Create</li>'));

// ---- ticking: a suggestion that needs another ticks it too and says so; unticking the needed one unticks the other
const items = [x('NNNNNN', 'Oculus', { group: 'Shader packs' }), x('SSSSSS', 'Complementary Reimagined', { kind: 'shader', group: 'Shader packs', needs: ['NNNNNN'] }), x('FFFFFF', 'Fresh Animations', { kind: 'resourcepack' })];
const J = (v) => 'JSON.stringify(' + v + ')';
const items_s = JSON.stringify(items);
let r = JSON.parse(e.run(J(`tickWith([], "SSSSSS", ${items_s})`)));
assert.deepStrictEqual(r, { ticks: ['NNNNNN', 'SSSSSS'], added: ['NNNNNN'] });
r = JSON.parse(e.run(J(`tickWith(["NNNNNN", "SSSSSS"], "FFFFFF", ${items_s})`)));
assert.deepStrictEqual(r.ticks, ['NNNNNN', 'SSSSSS', 'FFFFFF']); assert.deepStrictEqual(r.added, []);
r = JSON.parse(e.run(J(`untickWith(["NNNNNN", "SSSSSS", "FFFFFF"], "NNNNNN", ${items_s})`)));
assert.deepStrictEqual(r, { ticks: ['FFFFFF'], dropped: ['SSSSSS'] });
r = JSON.parse(e.run(J(`untickWith(["NNNNNN", "SSSSSS"], "SSSSSS", ${items_s})`)));
assert.deepStrictEqual(r, { ticks: ['NNNNNN'], dropped: [] }, 'unticking a shader pack leaves what it needs');

// ---- the page itself toasts when ticking pulled something in (the change handler is the one the checkbox calls)
give(e, state([foundry(customPack({ extras_url: EXTRAS_URL, suggested: items.slice(0, 2) }))]));
e.run('Shell.render(S)');
e.run('Setup.change(S.servers[0], "SSSSSS", true)');
assert.deepStrictEqual(e.calls.toasts.at(-1), ['Complementary Reimagined needs Oculus, so that\'s ticked too', false]);
assert.deepStrictEqual(JSON.parse(e.env.sessionStorage.getItem('mudhut-extras-foundry')), ['NNNNNN', 'SSSSSS']);
// the link on the page follows the ticks without a redraw
const urlEl = { textContent: '' }, copyEl = { dataset: {} }, setupEl = e.el('#setup'), oldAll = setupEl.querySelectorAll;
setupEl.querySelectorAll = (sel) => (sel === '[data-prism-url]' ? [urlEl] : sel === '[data-prism-copy]' ? [copyEl] : oldAll.call(setupEl, sel));
e.run('Setup.change(S.servers[0], "SSSSSS", true)');
assert.strictEqual(urlEl.textContent, EXTRAS_URL + '?x=NNNNNN,SSSSSS'); assert.strictEqual(copyEl.dataset.copy, EXTRAS_URL + '?x=NNNNNN,SSSSSS');
setupEl.querySelectorAll = oldAll;
e.run('Setup.change(S.servers[0], "NNNNNN", false)');
assert(/needs Oculus, so it's unticked too/.test(e.calls.toasts.at(-1)[0]));

// ---- the summary and the link: the box total and count follow the ticks; the link is the builder address plus the ids
const j = customPack({ extras_url: EXTRAS_URL, extras: [x('RRRRRR', 'Faithful', { kind: 'resourcepack', size: 3 * 1048576, group: 'Resource packs', recommended: true })], suggested: items });
assert.strictEqual(e.run(`downloadLink(${JSON.stringify(j)}, [])`), j.download);
assert.strictEqual(e.run(`downloadLink(${JSON.stringify(j)}, ["RRRRRR", "SSSSSS"])`), EXTRAS_URL + '?x=RRRRRR,SSSSSS');
give(e, state([foundry(j)]));
html = e.run('summaryHtml(S.servers[0], S.servers[0].join, ["RRRRRR", "NNNNNN"], offeredExtras(S.servers[0].join))');
assert(/2 extras added/.test(html) && /4\.0 MB/.test(html) && /Download Foundry for Prism/.test(html));
assert(html.includes('href="' + EXTRAS_URL + '?x=RRRRRR,NNNNNN"') || html.includes('href="' + EXTRAS_URL + '?x=RRRRRR%2CNNNNNN"') || html.includes('?x=RRRRRR,NNNNNN'), 'the button is the link with the ticks');
html = e.run('summaryHtml(S.servers[0], S.servers[0].join, [], offeredExtras(S.servers[0].join))');
assert(/No extras/.test(html) && html.includes('href="' + j.download + '"'));
// the admin's own "suggested" extras start ticked
e = page();
give(e, state([foundry(j)]));
assert.deepStrictEqual(JSON.parse(e.run('JSON.stringify(Setup.ticksFor(S.servers[0]))')), ['RRRRRR']);

// ---- the tip's button ticks what it adds, and then the tip is gone
const tip = { text: 'Shaders are ready to go. The Foundry pack already has Oculus, so all you need is a shader pack. Complementary Reimagined is the one most people pick.', add: ['SSSSSS'], label: 'Add Complementary' };
const jt = customPack({ extras_url: EXTRAS_URL, suggested: items, tip });
assert(/Shaders are ready to go/.test(e.run(`tipHtml(${JSON.stringify(tip)})`)) && /Add Complementary/.test(e.run(`tipHtml(${JSON.stringify(tip)})`)));
assert.strictEqual(e.run(`visibleTip(${JSON.stringify(jt)}, [], ${items_s}).label`), 'Add Complementary');
assert.strictEqual(e.run(`visibleTip(${JSON.stringify(jt)}, ["SSSSSS"], ${items_s})`), null, 'ticked: the tip disappears');
assert.strictEqual(e.run(`visibleTip(${JSON.stringify(jt)}, [], [])`), null, 'a tip for something no longer offered is not shown');
give(e, state([foundry(jt)]));
e.run('Shell.render(S)');
e.run('Setup.addTip(S.servers[0])');
assert.deepStrictEqual(JSON.parse(e.env.sessionStorage.getItem('mudhut-extras-foundry')), ['NNNNNN', 'SSSSSS'], 'the tip adds the shader pack and what it needs');
assert(/Added Complementary Reimagined/.test(e.calls.toasts.at(-1)[0]));

// ---- ticks the pack no longer offers are dropped without a word
e.env.sessionStorage.setItem('mudhut-extras-foundry', JSON.stringify(['SSSSSS', 'GONE00']));
e.run('Setup.reset()');
give(e, state([foundry(customPack({ extras_url: EXTRAS_URL, suggested: items }))]));
assert.deepStrictEqual(JSON.parse(e.run('JSON.stringify(Setup.ticksFor(S.servers[0]))')), ['SSSSSS']);
const toasts = e.calls.toasts.length;
e.run('Shell.render(S)');
assert.strictEqual(e.calls.toasts.length, toasts, 'silently');
assert(!/GONE00/.test(e.run('Setup.link(S.servers[0])')));

// ---- the bar's main button is the same download on this page
e = page();
give(e, state([foundry(j)]));
e.run('Shell.render(S)');
const barHtml = e.el('#bar').innerHTML;
assert(/Download for Prism/.test(barHtml) && barHtml.includes(`href="${EXTRAS_URL}?x=RRRRRR"`), barHtml.match(/x-bar-btn[^>]*>/g).join());
// a pack file that is not ready says so rather than offering a dead link
html = e.run('summaryHtml(S.servers[0], Object.assign({}, S.servers[0].join, { download: null }), [], [])');
assert(/still being made/.test(html));
// a world with nothing to install has no setup page: its link goes to Join
e = page('#vanilla/setup');
give(e, state([world('vanilla', { join: { kind: 'vanilla', loader: null, label: null, download: null, page: null } })], { bar: null }));
e.run('Shell.render(S)');
assert.strictEqual(e.calls.replaceState.at(-1), '#vanilla/join');
assert(!e.el('#world').hidden && e.el('#setup').hidden);
console.log('PASS: setup page');
