// 0.53 personal extras on the setup page: the search box, "Yours", the count line, the download from your account, and the
// private Prism link (made on request, shown once, plain about what it is). Plain functions plus the calls the page makes.
const assert = require('assert');
const { makeEnv, world, state } = require('./play_vm.cjs');
const files = ['play.js', 'play-shell.js', 'play-home.js', 'play-world.js', 'play-setup.js'];

function page(hash) {
  const e = makeEnv({ hash: hash || '#foundry/setup' });
  e.load(...files);
  return e;
}
const pack = (o = {}) => ({ kind: 'modrinth', label: 'Foundry pack', download: 'https://m.example/api/play/packs/abc/Foundry.mrpack', packwiz: 'https://m.example/p', manual: null, page: null,
  client_mods: [], pack_mods: ['Create', 'Jade'], suggested: [], tip: null, ...o });
const foundry = (o = {}) => world('foundry', { name: 'Foundry', state: 'running', phase: 'running', mods: 2, loader_version: '47.4.0', version: '1.20.1', type: 'FORGE', join: pack(), ...o });
const on = (extra = {}) => ({ ...foundry(), personal_extras: true, ...extra });
const item = (id, title, o = {}) => ({ id, kind: 'mod', title, slug: title.toLowerCase(), icon: '', version: '1.0', size: 2097152, source: 'own', state: 'ready', warn: '', needs: [], added_at: 1, ...o });
const mine = (o = {}) => ({ enabled: true, items: [], ticks: [], ticks_saved: false, used: 0, bytes: 0, max: 20, mb: 250,
  link: { exists: false, made_at: null, last_used: null, revoked_by: null }, ...o });
const give = (e, st) => e.run('globalThis.S = ' + JSON.stringify(st));
const withMine = (e, m, extra = {}) => e.run('Object.assign({}, S.servers[0], ' + JSON.stringify({ mine: m, ui: { kind: 'mod', q: '', results: null, busy: false, error: '' }, fresh: '', ...extra }) + ')');
const autoMine = (e, m, extra = {}) => withMine(e, m, { ui: { install: 'auto' }, ...extra });
const html = (e, s) => { e.run('globalThis.__s = ' + JSON.stringify(s) + ';'); return e.run('setupHtml(__s, S, [])'); };

// ---- a world without the switch is exactly the old page ---------------------------------------------------------------------------
let e = page();
give(e, state([foundry()]));
let h = e.run('setupHtml(S.servers[0], S, [])');
assert(!/data-mine|Search Modrinth|Keep it up to date|Yours/.test(h), 'no personal extras here');
assert(/Paste this link into Prism/.test(h), 'the old import step is still there');
assert.strictEqual(e.run('personalOn(S.servers[0])'), false);

// ---- switched on, still loading: the step is there with a plain waiting line, and no public import link to paste ------------------------------
give(e, state([on()]));
h = e.run('setupHtml(Object.assign({}, S.servers[0], { ui: {} }), S, [])');
assert(/Pick extras/.test(h) && /Loading your extras/.test(h) && /data-mine-box/.test(h));
assert(!/Paste this link into Prism/.test(h), 'Prism cannot sign in, so the link to paste is not offered when the file comes from your account');
const failing = e.run('setupHtml(Object.assign({}, S.servers[0], { ui: {}, mineError: "Nope" }), S, [])');
assert(/Couldn.t load your extras: Nope/.test(failing));

// ---- loaded: search, kinds, Yours, the count line --------------------------------------------------------------------------------------
const m = mine({ items: [item('CCCCCC', 'Minimap', { needs: ['Fabric API'], size: 3145728 }), item('XXXXXX', 'Old Thing', { state: 'waiting' }), item('YYYYYY', 'Now In Pack', { state: 'in_pack' }),
  item('WWWWWW', 'Mystery', { warn: 'This might stop you joining. If it does, take it out here.' })], used: 4, bytes: 5242880 });
let s = withMine(e, m);
h = html(e, s);
assert(/Search Modrinth for mods/.test(h) && /data-mine-form/.test(h) && /minlength="2"/.test(h) && /maxlength="100"/.test(h), 'a search box with limits');
for (const k of ['Mods', 'Shader packs', 'Resource packs']) assert(h.includes('>' + k + '</button>'), k);
assert(/<h3 class="st-g">Yours<\/h3>/.test(h) && /Minimap/.test(h) && /Also brings Fabric API/.test(h));
assert(/Waiting for a version\. Comes back by itself when it has one\./.test(h), 'a waiting extra says so and is kept');
assert(/Now part of the pack, so you already get it\./.test(h));
assert(/This might stop you joining\. If it does, take it out here\./.test(h), 'an unclear one carries the warning in words');
assert(/data-mine-remove="CCCCCC"/.test(h) && /aria-label="Take Minimap out"/.test(h));
assert(h.includes('4 of 20 extras, 5.0 MB of 250 MB. Only you can see these. They change your own game, never the server.'), h.match(/st-count[^<]*/));
assert(e.run('mbText(0)') === '0 MB');

// ---- the kind buttons change what the search box says, and results carry a verdict -----------------------------------------------------------
s = withMine(e, m, { ui: { kind: 'shader', q: 'comp', busy: false, error: '', results: [
  { id: 'SSSSSS', slug: 'c', title: 'Complementary', summary: 'Pretty light', kind: 'shader', verdict: 'ok', why: '', in_pack: false, have: false },
  { id: 'AAAAAA', slug: 'f', title: 'Fabric API', summary: '', kind: 'mod', verdict: 'ok', why: '', in_pack: true, have: false },
  { id: 'BIGGGG', slug: 'b', title: 'Big Content', summary: '', kind: 'mod', verdict: 'refuse', why: 'Big Content is needed on the server as well, so it can\'t be a personal extra.', in_pack: false, have: false },
  { id: 'UNCLR1', slug: 'u', title: 'Mystery Two', summary: '', kind: 'mod', verdict: 'unclear', why: 'This might stop you joining. If it does, take it out here.', in_pack: false, have: false },
  { id: 'CCCCCC', slug: 'm', title: 'Minimap', summary: '', kind: 'mod', verdict: 'ok', why: '', in_pack: false, have: true }] } });
h = html(e, s);
assert(/Search Modrinth for shader packs/.test(h) && /value="comp"/.test(h) && /data-mine-kind="shader"[^>]*aria-pressed="true"/.test(h));
assert(/data-mine-add="SSSSSS" data-kind="shader"/.test(h), 'an ok result can be added');
assert(/Already in the pack\. You have it\./.test(h) && !/data-mine-add="AAAAAA"/.test(h));
assert(/needed on the server as well/.test(h) && !/data-mine-add="BIGGGG"/.test(h), 'a refused one says why and has no Add');
assert(/data-mine-add="UNCLR1"/.test(h) && /This might stop you joining/.test(h), 'an unclear one can be added, with the warning');
assert(/You have it/.test(h) && !/data-mine-add="CCCCCC"/.test(h));
h = html(e, withMine(e, m, { ui: { kind: 'mod', q: 'zzz', busy: false, error: '', results: [] } }));
assert(/Nothing found for that/.test(h));
h = html(e, withMine(e, m, { ui: { kind: 'mod', q: 'zzz', busy: false, error: 'Couldn\'t reach Modrinth just now. Try again in a minute.', results: null } }));
assert(/role="alert"/.test(h) && /Couldn(?:'|&#39;)t reach Modrinth just now/.test(h));
h = html(e, withMine(e, m, { ui: { kind: 'mod', q: 'zzz', busy: true, error: '', results: null } }));
assert(/Searching Modrinth/.test(h));

// ---- the download comes from your account and counts your own extras -------------------------------------------------------------------------
s = withMine(e, mine({ items: [item('CCCCCC', 'Minimap', { size: 3145728 }), item('XXXXXX', 'Old Thing', { state: 'waiting' })], used: 2, bytes: 3145728 }));
assert.strictEqual(e.run('dlink(' + JSON.stringify(s) + ', [])'), '/api/play/foundry/mine.mrpack');
h = html(e, s);
assert(h.includes('href="/api/play/foundry/mine.mrpack"') && /data-pack-dl/.test(h), 'the button gives the signed-in file');
assert(/<li><span>Minimap<\/span><b>3\.0 MB<\/b><\/li>/.test(h) && !/<li><span>Old Thing/.test(h), 'what is waiting is not in the download');
assert(/1 extra added/.test(h));
give(e, state([on()]));
assert.strictEqual(e.run('Setup.link(S.servers[0])'), 'https://m.example/api/play/packs/abc/Foundry.mrpack', 'not loaded yet: the plain pack');

// ---- the private link --------------------------------------------------------------------------------------------------------------------------
h = html(e, withMine(e, mine()));
assert(/data-install-mode="file" aria-pressed="true"/.test(h) && /data-install-mode="auto" aria-pressed="false"/.test(h));
assert(!/data-mine-link/.test(h), 'file import does not also ask the player to configure an update link');
h = html(e, autoMine(e, mine()));
assert(!/data-pack-dl/.test(h), 'automatic setup does not offer a second pack-file installation');
assert(/Keep it up to date in Prism/.test(h) && /Make my link/.test(h));
assert(/Anyone who has this link can download your pack, with your extras\./.test(h) && /Don't post it anywhere public\./.test(h), 'plain about what it is');
assert(!/st-link/.test(h.split('Keep it up to date in Prism')[1] || ''), 'no link is shown until one is made');
h = html(e, autoMine(e, mine({ link: { exists: true, made_at: 1700000000, last_used: null, revoked_by: null } })));
assert(/You have a link \(made/.test(h) && /not used yet/.test(h) && /Make a new link/.test(h) && /Mudhut can.t show it again/.test(h));
assert(!/https:\/\/m\.example\/api\/play\/pl\//.test(h));
h = html(e, autoMine(e, mine({ link: { exists: false, made_at: 1700000000, last_used: null, revoked_by: 'staff' } })));
assert(/Staff turned your link off\. Make a new one if you still want one\./.test(h) && /Make my link/.test(h));
const URL1 = 'https://m.example/api/play/pl/abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOP/pack.toml';
h = html(e, autoMine(e, mine({ link: { exists: true, made_at: 1700000000, last_used: null, revoked_by: null } }), { fresh: URL1 }));
assert(h.includes(`data-mine-url>${URL1}</span>`) && h.includes(`data-copy="${URL1}"`), 'the new link with a copy button');
assert(h.includes('"$INST_JAVA" -jar packwiz-installer-bootstrap.jar ' + URL1.replace(/&/g, '&amp;')) || h.includes('&quot;$INST_JAVA&quot; -jar packwiz-installer-bootstrap.jar ' + URL1), 'the command to paste into Prism');
assert(/Pre-launch command/.test(h) && /Add Instance/.test(h) && /packwiz-installer-bootstrap\.jar<\/a>/.test(h) && /Minecraft 1\.20\.1 and Forge/.test(h));
assert(/only time Mudhut shows it/.test(h) && /Make a new link/.test(h));
assert(/Already imported this world/.test(h) && /Use that instance/.test(h), 'updates reuse the instance already installed');
assert(/not in <b>Add Instance &gt; Import/.test(h), 'the update URL is not a Prism import URL');
assert(!/data-pack-dl/.test(h), 'no file download in the automatic path, even after making a link');

// ---- nothing a player or Modrinth writes can break out of the page ------------------------------------------------------------------------------
const evil = '<img src=x onerror=alert(1)>';
s = withMine(e, mine({ items: [item('CCCCCC', evil, { warn: evil, needs: [evil] })], used: 1, bytes: 1 }), { ui: { kind: 'mod', q: evil, busy: false, error: evil,
  results: [{ id: 'A"B', slug: 'x', title: evil, summary: evil, kind: 'mod', verdict: 'refuse', why: evil, in_pack: false, have: false }] }, mineError: evil });
h = html(e, s);
assert(!/<img src=x/.test(h) && !/onerror=alert/.test(h.replace(/&lt;img src=x onerror=alert\(1\)&gt;/g, '')), 'escaped everywhere');

// ---- the page's calls --------------------------------------------------------------------------------------------------------------------------
const flush = () => new Promise((r) => setTimeout(r, 0));
(async () => {
  let calls = [];
  const server = { mine: mine(), searched: null };
  const handler = (m, p, b) => {
    calls.push([m, p, b]);
    if (m === 'GET' && p === '/api/play/foundry/mine') return JSON.parse(JSON.stringify(server.mine));
    if (m === 'GET' && p.startsWith('/api/play/foundry/mine/search')) return { results: [{ id: 'CCCCCC', slug: 'minimap', title: 'Minimap', summary: '', kind: 'mod', verdict: 'ok', why: '', in_pack: false, have: false }] };
    if (m === 'POST' && p === '/api/play/foundry/mine') { server.mine = mine({ items: [item('CCCCCC', 'Minimap')], used: 1, bytes: 2097152 }); return { added: 'Minimap', needs: ['Fabric API'], warn: '', id: 'CCCCCC' }; }
    if (m === 'DELETE') { server.mine = mine(); return { items: [] }; }
    if (m === 'PUT') { server.mine = { ...server.mine, ticks: b.ids, ticks_saved: true, used: b.ids.length }; return { ticks: b.ids }; }
    if (m === 'POST' && p.endsWith('/link')) { server.mine = { ...server.mine, link: { exists: true, made_at: 1700000000, last_used: null, revoked_by: null } }; return { url: URL1, made_at: 1700000000, regenerated: false }; }
    throw new Error('unexpected ' + m + ' ' + p);
  };
  const e2 = page();
  e2.stub(handler);
  give(e2, state([on({ join: pack({ extras_url: 'https://m.example/api/play/foundry/custom.mrpack', extras: [{ id: 'RRRRRR', title: 'Faithful', kind: 'resourcepack', size: 1048576, note: '', group: 'Looks', needs: [], recommended: true }] }) })]));
  const srv = () => e2.run('S.servers[0]');
  e2.run('Setup.render(S.servers[0], S)');
  await flush(); await flush();
  assert(calls.some((c) => c[0] === 'GET' && c[1] === '/api/play/foundry/mine'), 'the page loads what you keep');
  assert.strictEqual(calls.filter((c) => c[1] === '/api/play/foundry/mine').length, 2, 'loaded once, then once more after the first ticks were saved: never on every redraw');
  let out = e2.calls.innerHTML['#setup'].slice(-1)[0];
  assert(/Search Modrinth/.test(out) && /0 of 20 extras/.test(out), 'drawn once loaded');
  assert(calls.some((c) => c[0] === 'PUT' && c[1] === '/api/play/foundry/mine/ticks' && JSON.stringify(c[2]) === '{"ids":["RRRRRR"]}'), 'what is shown ticked is saved, so the download holds it too');
  assert.strictEqual(JSON.stringify(e2.run('Setup.ticksFor(S.servers[0])')), '["RRRRRR"]', 'nothing chosen yet: the admin\'s suggestion starts ticked');

  e2.run('Setup.personal.ui("foundry").q = "mini"');
  e2.run('Setup.personal.search(Setup.personal.withMine(S.servers[0]))');
  await flush(); await flush();
  assert(calls.some((c) => c[1] === '/api/play/foundry/mine/search?q=mini&kind=mod'), JSON.stringify(calls.map((c) => c[1])));
  assert.strictEqual(e2.run('Setup.personal.ui("foundry").results.length'), 1);

  e2.run('Setup.personal.add(Setup.personal.withMine(S.servers[0]), "CCCCCC", "mod")');
  await flush(); await flush();
  assert(calls.some((c) => c[0] === 'POST' && c[1] === '/api/play/foundry/mine' && c[2].project === 'CCCCCC' && c[2].kind === 'mod'));
  assert(e2.calls.toasts.some((t) => /Added Minimap, and Fabric API that it needs/.test(t[0])), JSON.stringify(e2.calls.toasts));
  assert.strictEqual(e2.run('Setup.personal.mine("foundry").items.length'), 1);
  assert.strictEqual(e2.run('Setup.personal.ui("foundry").results[0].have'), true, 'the result now says you have it');

  e2.run('Setup.personal.remove(Setup.personal.withMine(S.servers[0]), "CCCCCC")');
  await flush(); await flush();
  assert(calls.some((c) => c[0] === 'DELETE' && c[1] === '/api/play/foundry/mine/CCCCCC'));
  assert(e2.calls.toasts.some((t) => /Minimap is out/.test(t[0])));

  // ticking an offered extra saves the choice on the account (a tick that would be forgotten with the tab was the old way)
  e2.run('Setup.change(Setup.personal.withMine(S.servers[0]), "RRRRRR", false)');
  await flush(); await flush();
  assert(calls.some((c) => c[0] === 'PUT' && c[1] === '/api/play/foundry/mine/ticks' && JSON.stringify(c[2]) === '{"ids":[]}'), JSON.stringify(calls.filter((c) => c[0] === 'PUT')));

  e2.run('Setup.personal.makeLink(Setup.personal.withMine(S.servers[0]))');
  e2.run('Setup.personal.makeLink(Setup.personal.withMine(S.servers[0]))');
  await flush(); await flush();
  assert(calls.some((c) => c[0] === 'POST' && c[1] === '/api/play/foundry/mine/link'));
  assert.strictEqual(calls.filter((c) => c[0] === 'POST' && c[1] === '/api/play/foundry/mine/link').length, 1, 'a double click must not invalidate the link just made');
  assert.strictEqual(e2.run('Setup.personal.fresh("foundry")'), URL1, 'the new link is kept in memory for this visit only');
  assert(!JSON.stringify(e2.run('Setup.personal.mine("foundry")')).includes('abcdefghijklmnop'), 'and never comes back from the server');

  // a failure says why and keeps the page
  const e3 = page();
  e3.stub((m, p) => { const err = new Error('Personal extras aren\'t switched on for this world'); err.status = 403; throw err; });
  give(e3, state([on()]));
  e3.run('Setup.render(S.servers[0], S)');
  await flush(); await flush();
  out = e3.calls.innerHTML['#setup'].slice(-1)[0];
  assert(/Couldn.t load your extras: Personal extras aren(?:'|&#39;)t switched on/.test(out));
  console.log('personal extras ui: ok');
})().catch((err) => { console.error(err); process.exit(1); });
