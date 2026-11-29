// When the player's session ends (expired, signed out elsewhere, or removed by the admin), the next call that
// gets a 401 must close every open window and empty the private pages and the bar (review 2026-11-03,
// "expired session leaves private UI visible"). Runs the real play.js and play-*.js.
const assert = require('assert');
const { makeEnv, world, state } = require('./play_vm.cjs');
const files = ['play.js', 'play-shell.js', 'play-home.js', 'play-world.js', 'play-setup.js'];

const e = makeEnv({ hash: '#foundry' });
e.load(...files);
e.env.fetch = async () => ({ ok: false, status: 401, headers: { get: () => 'application/json' }, json: async () => ({ detail: 'Not signed in' }) });
e.el('#gate').hidden = true;
e.run('globalThis.S = ' + JSON.stringify(state([world('foundry', { name: 'Foundry' })], { bar: null })));
e.run('Shell.render(S)');
assert(e.el('#world').innerHTML.includes('Foundry') && !e.el('#bar').hidden, 'the page is up before the session ends');
const dlg = e.el('#people-dlg');
dlg.open = true; dlg.close = function () { this.open = false; };
e.env.document.querySelectorAll = (sel) => (sel === 'dialog' ? [dlg] : []);
e.el('#people-dlg [data-body]').innerHTML = 'PRIVATE';
e.el('#play-notice').hidden = false; e.el('#mc-note').hidden = false; e.el('#admin-note').hidden = false;
e.run("CHAT.set('a', 1)");

(async () => {
  await assert.rejects(e.run("api('GET', '/api/play/foundry/chat')"), /Not signed in/);   // e.g. the 4-second chat poll
  assert.strictEqual(e.el('#gate').hidden, false, 'the sign-in gate did not come up');
  assert.strictEqual(dlg.open, false, 'a window stayed open');
  for (const sel of ['#home', '#world', '#setup', '#bar', '#people-dlg [data-body]']) assert(!/Foundry|PRIVATE|foundry\.example/.test(e.el(sel).innerHTML), sel + ' still shows private content');
  for (const sel of ['#world', '#bar', '#play-notice', '#mc-note', '#admin-note', '#events-btn', '#people-btn', '#sug-btn']) assert.strictEqual(e.el(sel).hidden, true, sel + ' still visible');
  assert.strictEqual(e.run('CHAT.size + PLACES.size + SHOTS.size'), 0, 'loaded chat/places/screenshots were kept');
  assert.strictEqual(e.calls.replaceState.at(-1), '/play', 'the hash was not reset');
  // a wrong password on the sign-in form is a 401 too, but must not reset the form being typed in
  e.el('#gate').hidden = false;
  e.el('#world').innerHTML = 'x';
  await assert.rejects(e.run("api('POST', '/api/play/login', {})"));
  assert.strictEqual(e.el('#world').innerHTML, 'x');
  console.log('PASS: sign-out teardown');
})().catch((err) => { console.error(err); process.exit(1); });
