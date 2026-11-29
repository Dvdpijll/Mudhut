const assert = require('assert');
const { makeEnv, world, state } = require('./play_vm.cjs');
const files = ['play.js', 'play-shell.js', 'play-home.js', 'play-world.js', 'play-setup.js'];
const pause = () => new Promise(resolve => setTimeout(resolve, 0));
const packUrl = 'https://m.example/packs/foundry.mrpack';
const s = { ...world('foundry', { join: { kind: 'modrinth', download: packUrl } }), personal_extras: true };
const mine = { enabled: true, ticks: [], ticks_saved: true, items: [], used: 0, bytes: 0, max: 20, mb: 250, link: { exists: false },
  client: { minecraft: '1.21.1', loader: 'NEOFORGE', download: 'mrpack', auto_update: true } };

(async () => {
  const e = makeEnv({ hash: '#foundry/setup' });
  e.load(...files);
  let finishLoad;
  e.stub(() => new Promise(resolve => { finishLoad = resolve; }));
  e.ctx.S = state([s]);
  e.run('Shell.render(S)');
  assert(!e.el('#setup').innerHTML.includes('data-pack-dl'), 'no unpersonalized file while loading the account');
  assert(!e.el('#bar').innerHTML.includes('data-pack-dl'), 'the bottom button waits too');
  finishLoad(mine);
  await pause();
  assert(e.el('#setup').innerHTML.includes('href="/api/play/foundry/mine.mrpack"'));

  // Exercise the click bindings themselves, then the normal polling redraw.
  const root = e.el('#setup'), originalAll = root.querySelectorAll;
  const auto = { dataset: { installMode: 'auto' } }, file = { dataset: { installMode: 'file' } };
  root.querySelectorAll = selector => selector === '[data-install-mode]' ? [auto, file] : originalAll(selector);
  e.run('Setup.render(S.servers[0], S)');
  // An unchanged render is deliberately skipped; force the binding with a refreshed state.
  e.run('Setup.personal.ui("foundry").q = "new"; Setup.render(S.servers[0], S)');
  auto.onclick();
  assert(!e.el('#setup').innerHTML.includes('data-pack-dl'), 'automatic setup has no import download');
  assert(e.el('#bar').innerHTML.includes('View automatic setup') && !e.el('#bar').innerHTML.includes('data-pack-dl'));
  e.run('Shell.render(S)');
  assert(!e.el('#bar').innerHTML.includes('data-pack-dl'), 'polling must keep the automatic choice');
  file.onclick();
  assert(e.el('#bar').innerHTML.includes('data-pack-dl'), 'switching back restores the file button');

  let fetches = 0, finishFetch;
  const fakeAnchor = { href: 'http://x/api/play/foundry/mine.mrpack', setAttribute() {}, removeAttribute() {} };
  e.env.fetch = () => { fetches++; return new Promise(resolve => { finishFetch = resolve; }); };
  const listener = e.listeners['doc:click'].at(-1);
  const event = { target: { closest: () => fakeAnchor }, preventDefault() {} };
  const first = listener(event);
  const second = listener(event);
  await pause();
  assert.strictEqual(fetches, 1, 'repeated download clicks send only one request');
  finishFetch({ ok: false, status: 502, json: async () => ({ detail: 'Pack is unavailable' }) });
  await Promise.all([first, second]);
  assert.strictEqual(e.env.location.href, 'http://x/play', 'failure must not retry by navigation');
  assert(e.calls.toasts.some(([text]) => text === 'Pack is unavailable'));
  const retry = listener(event);
  await pause();
  assert.strictEqual(fetches, 2, 'a failed download can be retried');
  finishFetch({ ok: false, status: 502, json: async () => ({}) });
  await retry;

  // A world with no personal switch keeps its original public import link.
  const base = { ...s, personal_extras: false };
  e.ctx.S = state([base]);
  e.run('Shell.render(S)');
  assert(e.el('#setup').innerHTML.includes(`data-copy="${packUrl}"`));
  console.log('PASS: one Prism install path, consistent polling, guarded downloads, original Foundry import');
})().catch(error => { console.error(error); process.exit(1); });
