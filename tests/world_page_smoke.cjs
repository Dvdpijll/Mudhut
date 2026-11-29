// A world's page: deep links and Back, the "No world here" page, the 20-second refresh (scroll, typing, nothing new), access taken away,
// the sections a world has, the status line and signing out.
const assert = require('assert');
const { makeEnv, world, state } = require('./play_vm.cjs');
const files = ['play.js', 'play-shell.js', 'play-home.js', 'play-world.js', 'play-setup.js'];
const sets = (e, name) => (e.calls.innerHTML['#' + name] || []).length;

function page(hash) {
  const e = makeEnv({ hash: hash || '' });
  e.load(...files);
  e.stub();
  return e;
}
const foundry = (o = {}) => world('foundry', { name: 'Foundry', state: 'running', phase: 'running', players: ['Big_D'], description: 'The big one', ...o });
const give = (e, st) => e.run('globalThis.S = ' + JSON.stringify(st));
const go = (e, hash) => { e.env.location.hash = hash; e.fire('win:hashchange'); };
const NOT_HERE = "This link doesn't lead to a world you can play on. If someone sent it to you, ask them to get an admin to let you in.";

// ---- deep link: the header is drawn; Back to the list puts the list's scroll position back
let e = page('#foundry');
give(e, state([foundry(), world('vanilla')], { bar: null }));
e.run('Shell.render(S)');
let w = e.el('#world').innerHTML;
assert(w.includes('<h1>Foundry</h1>') && w.includes('foundry.example.net') === false, 'the address is in the bar, not the page');
assert(e.el('#bar').innerHTML.includes('foundry.example.net') && e.el('#home').hidden && !e.el('#world').hidden);
e = page('');
give(e, state([foundry(), world('vanilla')], { bar: null }));
e.run('Shell.render(S)');
e.env.scrollY = 640; e.fire('win:scroll');                       // the person scrolls the list
go(e, '#foundry');
assert(!e.el('#world').hidden && e.el('#world').innerHTML.includes('<h1>Foundry</h1>'));
assert.strictEqual(e.calls.scrollTo.at(-1), 0, 'a world opens at its top');
go(e, '');
assert(!e.el('#home').hidden && e.el('#world').hidden);
assert.strictEqual(e.calls.scrollTo.at(-1), 640, 'Back restores the list position');
// a link to one part of the world scrolls there; moving between parts redraws nothing
go(e, '#foundry/chat');
const drawn = sets(e, 'world');
go(e, '#foundry/places');
assert.strictEqual(sets(e, 'world'), drawn, 'the open world is not redrawn when only the part changes');

// ---- a world that is hidden and one that never existed look exactly alike, and give nothing away
e = page('#nosuchworld');
give(e, state([foundry()], { bar: null }));
e.run('Shell.render(S)');
const gone = e.el('#world').innerHTML;
assert(gone.includes('No world here') && gone.includes(NOT_HERE.replace("'", '&#39;')) && !gone.includes('Foundry'));
const e2 = page('#secret');
give(e2, state([foundry()], { bar: null }));
e2.run('Shell.render(S)');
assert.strictEqual(e2.el('#world').innerHTML, gone, 'a hidden id and a missing id give the same page');
assert.strictEqual(e.el('#bar').hidden, true);

// ---- the refresh: same data = untouched; a change redraws and keeps the scroll; typing in Manage or a form blocks it
e = page('#foundry');
give(e, state([foundry()], { bar: null }));
e.run('Shell.render(S)');
let n = sets(e, 'world');
e.env.scrollY = 900; e.fire('win:scroll');
e.run('Shell.render(S)');
assert.strictEqual(sets(e, 'world'), n, 'nothing new: nothing rebuilt');
give(e, state([foundry({ players: ['Big_D', 'Kai'] })], { bar: null }));
e.run('Shell.render(S)');
assert.strictEqual(sets(e, 'world'), n + 1, 'a change redraws');
assert.strictEqual(e.calls.scrollTo.at(-1), 900, 'and puts the scroll position back');
const typing = { closest: (sel) => (/data-keep-typing/.test(sel) ? {} : null) };
e.env.document.activeElement = typing;
e.el('#world').contains = (x) => x === typing;
give(e, state([foundry({ players: ['Big_D', 'Kai', 'Mia'] })], { bar: null }));
e.run('Shell.render(S)');
assert.strictEqual(sets(e, 'world'), n + 1, 'never rebuilt under someone typing');

// ---- time passing alone ("on for 12m") is not a change worth a rebuild
e = page('#foundry');
give(e, state([foundry({ online_since: { Big_D: 100 } })], { bar: null }));
e.run('Shell.render(S)');
n = sets(e, 'world');
give(e, state([foundry({ online_since: { Big_D: 100 } })], { bar: null }));
e.run('S.now = 1000500; Shell.render(S)');
assert.strictEqual(sets(e, 'world'), n, 'only a clock moving on: nothing rebuilt');

// ---- access taken away while the page is open: no name, picture or address stays on screen
e = page('#foundry');
give(e, state([foundry()], { bar: null }));
e.run('Shell.render(S)');
assert(e.el('#world').innerHTML.includes('Foundry') && e.el('#bar').innerHTML.includes('foundry.example.net'));
give(e, state([world('vanilla')], { bar: null }));
e.run('Shell.render(S)');
for (const sel of ['#world', '#bar', '#setup']) {
  const h = e.el(sel).innerHTML;
  assert(!/Foundry|foundry\.example\.net|big one/i.test(h), sel + ' still shows the world: ' + h.slice(0, 80));
}
assert(e.el('#world').innerHTML.includes('No world here') && e.el('#bar').hidden);

// ---- the parts a world has
e = page('#foundry');
give(e, state([foundry({ chat: false })], { bar: null }));
let html = e.run('worldHtml(S.servers[0], S)');
assert(!/data-link="chat"|id="chat"|data-chat-server/.test(html), 'a world with chat switched off has no Chat link or section');
assert(/data-link="places"/.test(html) && /data-link="shots"/.test(html) && /data-link="stats"/.test(html) && /data-link="join"/.test(html));
give(e, state([foundry()], { bar: null }));
html = e.run('worldHtml(S.servers[0], S)');
assert(/data-link="chat"/.test(html) && /id="chat"/.test(html) && /data-chat-server="foundry"/.test(html));

// ---- Join: a pack with a file can be imported into Prism by link; one without has nothing to paste
const packJoin = { kind: 'modrinth', label: 'Foundry pack', download: 'https://m.example/p/Foundry.mrpack', page: null };
give(e, state([foundry({ join: packJoin })], { bar: null }));
html = e.run('worldHtml(S.servers[0], S)');
assert(/<b>Add Instance<\/b>/.test(html) && /<b>Import<\/b>/.test(html) && html.includes('data-copy="https://m.example/p/Foundry.mrpack"'), 'the Prism way gives the link to paste');
give(e, state([foundry({ join: { kind: 'curseforge', label: 'Big', download: null, page: 'https://www.curseforge.com/x' } })], { bar: null }));
assert(!/data-prism-url/.test(e.run('worldHtml(S.servers[0], S)')));

// ---- the status line
const line = (o) => e.run(`statusSentence(${JSON.stringify(foundry(o))})`);
assert.strictEqual(line({}), "It's running. Join any time.");
assert(/asleep/.test(line({ state: 'exited', phase: 'asleep' })));
assert(/switched off/.test(line({ state: 'exited', phase: 'stopped' })) && /Ask an admin/.test(line({ state: 'exited', phase: 'stopped' })));
assert(/You can start it/.test(line({ state: 'exited', phase: 'stopped', can_wake: true })));

// ---- signing out empties the page and the address
e = page('#foundry');
give(e, state([foundry()], { bar: null }));
e.run('Shell.render(S)');
assert(e.el('#world').innerHTML.includes('Foundry'));
e.run('Shell.clear()');
assert.strictEqual(e.el('#world').innerHTML, ''); assert.strictEqual(e.el('#bar').innerHTML, ''); assert.strictEqual(e.el('#home').innerHTML, '');
assert(e.el('#world').hidden && e.el('#bar').hidden);
assert.deepStrictEqual(e.calls.replaceState.at(-1), '/play', 'the hash is reset');
console.log('PASS: world page');
