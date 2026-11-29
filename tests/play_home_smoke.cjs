// The player home page: who is on, the cards for what is online, the filters and search, the empty state, the bar, the stars.
const assert = require('assert');
const { makeEnv, world, state } = require('./play_vm.cjs');
const files = ['play.js', 'play-shell.js', 'play-home.js', 'play-world.js', 'play-setup.js'];
const count = (html, re) => (html.match(re) || []).length;

function page(opts = {}) {
  const e = makeEnv(opts);
  e.load(...files);
  e.stub();
  return e;
}
const many = (n, online) => Array.from({ length: n }, (_, i) => {
  const id = 'w' + i, on = i < online;
  return world(id, { state: on ? 'running' : 'exited', phase: on ? 'running' : 'asleep', players: on ? (i === 0 ? ['A', 'B', 'C'] : ['D']) : null, featured: i === 5, name: 'World ' + i, description: i === 7 ? 'Zombies live here' : '' });
});
const set = (e, st) => e.run('globalThis.S = ' + JSON.stringify(st));

// ---- 21 worlds, 2 online: cards are the online worlds plus the featured one; the table holds the rest
let e = page();
set(e, state(many(21, 2), { bar: { server_id: 'w0', label: 'Last played' } }));
e.run('Shell.render(S)');
let home = e.el('#home').innerHTML;
assert.strictEqual(count(home, /class="x-room"/g), 3, 'two online + the featured one');
assert(home.includes('4 friends are playing on 2 worlds.'), 'headline');
assert.strictEqual(count(home, /<tr data-world=/g), 18, 'the rest are in the table');
assert(!/<tr data-world="w0"/.test(home) && !/<tr data-world="w5"/.test(home) && /<tr data-world="w2"/.test(home));
assert(/data-search/.test(home), 'search above 8 worlds');
const bar = e.el('#bar');
assert(bar.innerHTML.includes('World 0') && bar.innerHTML.includes('Last played') && bar.hidden === false, 'bar shows the last played world');
assert(/Install NeoForge/.test(bar.innerHTML));

// ---- more than four online: only the four busiest get cards
const seven = many(21, 7);
seven[3].players = { online: 3, max: 10, players: ['D', 'X', 'Y'] };
seven[5].featured = false; seven[8].featured = true;
e = page();
set(e, state(seven, { bar: null }));
const cards = JSON.parse(e.run('JSON.stringify(pickCards(S.servers).cards.map((s) => s.id))'));
assert.strictEqual(cards.length, 5, 'four online plus the offline featured world');
assert(cards.includes('w0') && cards.includes('w3') && cards.includes('w8') && !cards.includes('w5'), cards.join());
assert.strictEqual(e.run('pickCards(S.servers).rest.length'), 21 - 5);

// ---- filters: Favourites only with a star; Online narrows; the choice is remembered
e = page();
set(e, state(many(10, 2), { bar: null }));
assert(!/data-f="fav"/.test(e.run('Home.html(S)')), 'no Favourites without a starred world');
set(e, state(many(10, 2), { bar: null, favourites: ['w4'] }));
assert(/data-f="fav"/.test(e.run('Home.html(S)')));
e.run('Home.setFilter("fav")');
assert.strictEqual(e.env.localStorage.getItem('mudhut-play-filter'), 'fav');
let html = e.run('Home.html(S)');
assert.strictEqual(count(html, /<tr data-world=/g), 1);
assert(/<tr data-world="w4"/.test(html));
e.run('Home.setFilter("online")');
assert.strictEqual(count(e.run('Home.html(S)'), /<tr data-world=/g), 0, 'the two online worlds are cards, so the table has none');
e.run('Home.setFilter("all")');
assert.strictEqual(e.env.localStorage.getItem('mudhut-play-filter'), 'all');
// a remembered Favourites filter with nothing starred falls back to All
assert.strictEqual(e.run('chooseFilter("fav", [], { favourites: [] })'), 'all');
assert.strictEqual(e.run('chooseFilter("fav", [], { favourites: ["a"] })'), 'fav');

// ---- search: name, description and address, any case; shown only above 8 worlds
e = page();
set(e, state(many(8, 0), { bar: null }));
assert(!/data-search/.test(e.run('Home.html(S)')), 'no search at 8 worlds');
set(e, state(many(9, 0), { bar: null }));
assert(/data-search/.test(e.run('Home.html(S)')));
const ids = (q) => JSON.parse(e.run(`JSON.stringify(filterRows(S.servers, "all", ${JSON.stringify(q)}, S.me).map((s) => s.id))`));
assert.deepStrictEqual(ids('W7.EXAMPLE'), ['w7'], 'address, any case');
assert.deepStrictEqual(ids('zombies'), ['w7'], 'description');
assert.strictEqual(ids('world 1').length, 1);
assert.strictEqual(ids('').length, 9);

// ---- nothing to show: the empty state, no bar, nothing thrown
e = page();
set(e, state([], { bar: null }));
e.run('Shell.render(S)');
assert(e.el('#home').innerHTML.includes('No worlds yet. An admin will add you.'));
assert.strictEqual(e.el('#bar').hidden, true); assert.strictEqual(e.el('#bar').innerHTML, '');
assert(!/x-room|x-table/.test(e.el('#home').innerHTML));

// ---- the admin's preview has no stars; a player has them
e = page();
set(e, state(many(3, 1), { admin: true, bar: null }));
assert(!/data-fav/.test(e.run('Home.html(S)')));
set(e, state(many(3, 1), { bar: null, favourites: ['w0'] }));
html = e.run('Home.html(S)');
assert(/data-fav="w0"[^>]*aria-pressed="true"/.test(html) && /data-fav="w1"[^>]*aria-pressed="false"/.test(html));

// ---- a star: changes at once; goes back, with a message, when the server says no
(async () => {
  for (const fail of [false, true]) {
    const p = page();
    const cls = new Set(), attrs = { 'aria-pressed': 'false' };
    const btn = { setAttribute(k, v) { attrs[k] = v; }, classList: { toggle: (c, on) => (on ? cls.add(c) : cls.delete(c)) } };
    p.env.document.querySelectorAll = () => [btn];
    let release; const gate = new Promise((res) => { release = res; });
    p.env.api = async (m, path) => { p.calls.api.push([m, path]); await gate; if (fail) throw new Error('No such server'); return { favourites: ['w1'] }; };
    p.env.toast = (msg, bad) => p.calls.toasts.push([msg, bad]);
    p.run('globalThis.ME = { favourites: [] }');
    const done = p.run('toggleFavourite("w1", ME)');
    assert.strictEqual(attrs['aria-pressed'], 'true', 'flips before the answer arrives');
    assert(cls.has('on'));
    release();
    const ok = await done;
    if (fail) {
      assert.strictEqual(ok, false); assert.strictEqual(attrs['aria-pressed'], 'false', 'rolled back'); assert(!cls.has('on'));
      assert.deepStrictEqual(p.calls.toasts.at(-1), ['No such server', true]);
      assert.deepStrictEqual(JSON.parse(p.run('JSON.stringify(ME.favourites)')), []);
    } else {
      assert.strictEqual(ok, true); assert.deepStrictEqual(p.calls.api[0], ['PUT', '/api/play/favourites/w1']);
    }
  }
  console.log('PASS: player home page');
})().catch((err) => { console.error(err); process.exit(1); });
