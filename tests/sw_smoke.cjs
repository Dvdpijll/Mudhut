// Runs static/sw.js against a stubbed browser and checks what it does and does not touch.
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const code = fs.readFileSync(process.argv[2], 'utf8').replace('__VERSION__', 'abc');
const handlers = {}, stores = {}, puts = [], deleted = [];
const cacheOf = (name) => (stores[name] ||= new Map());
const cachesStub = {
  open: async (name) => ({ match: async (r) => cacheOf(name).get(r.url || r), put: async (r, res) => { puts.push(r.url); cacheOf(name).set(r.url, res); }, add: async (r) => cacheOf(name).set('/offline.html', { offline: true }) }),
  match: async (r) => { for (const m of Object.values(stores)) { const k = typeof r === 'string' ? r : r.url; if (m.has(k)) return m.get(k); } },
  keys: async () => ['mudhut-old', 'mudhut-abc', 'someone-elses'], delete: async (k) => { deleted.push(k); return true; },
};
let net = async () => ({ ok: true, status: 200, clone() { return this; }, body: 'live' });
const fetched = [];
const ctx = {
  self: { addEventListener: (n, f) => { handlers[n] = f; }, location: { origin: 'https://m.example' }, skipWaiting: async () => {}, clients: { claim: async () => {} } },
  caches: cachesStub, URL, Request: class { constructor(u) { this.url = u; } },
  fetch: (r) => { fetched.push(r.url || r); return net(r); },
};
vm.runInNewContext(code, ctx);
const fire = (req) => { let out; const waits = []; handlers.fetch({ request: req, respondWith: (p) => { out = p; }, waitUntil: (p) => waits.push(p) }); return { out, waits }; };
const R = (url, o = {}) => ({ url: 'https://m.example' + url, method: 'GET', mode: 'cors', ...o });
(async () => {
  // never touched: writes, other origins, the API, maps, unversioned static files
  for (const r of [R('/api/servers', {}), R('/api/play/state'), R('/map/foundry/index.html'), R('/static/app.js'), R('/api/servers', { method: 'POST' }), { url: 'https://evil.example/static/app.js?v=1', method: 'GET', mode: 'cors' }])
    assert.strictEqual(fire(r).out, undefined, r.url + ' ' + r.method);
  // versioned static: network once, then straight from the cache, and the save is kept alive with waitUntil
  const s1 = fire(R('/static/app.js?v=abc')); assert.strictEqual((await s1.out).body, 'live'); assert.strictEqual(s1.waits.length, 1); await s1.waits[0];
  assert.deepStrictEqual([...puts], ['https://m.example/static/app.js?v=abc']);
  fetched.length = 0; const s2 = fire(R('/static/app.js?v=abc')); await s2.out; assert.strictEqual(fetched.length, 0);
  // pages: always live; a network failure or a proxy 502/503/504 shows the offline note; other errors pass through
  fetched.length = 0; const page = await fire(R('/play', { mode: 'navigate' })).out; assert.strictEqual(page.body, 'live'); assert.strictEqual(fetched.length, 1);
  assert.strictEqual(puts.length, 1);                                                  // pages are never stored
  cacheOf('mudhut-abc').set('/offline.html', { offline: true }); stores['mudhut-abc'].set('https://m.example/offline.html', { offline: true });
  net = async () => { throw new Error('down'); }; assert.strictEqual((await fire(R('/', { mode: 'navigate' })).out).offline, true);
  for (const status of [502, 503, 504]) { net = async () => ({ ok: false, status }); assert.strictEqual((await fire(R('/', { mode: 'navigate' })).out).offline, true, String(status)); }
  net = async () => ({ ok: false, status: 404 }); assert.strictEqual((await fire(R('/nope', { mode: 'navigate' })).out).status, 404);
  // activation drops only older Mudhut caches
  let done; await new Promise((r) => handlers.activate({ waitUntil: (p) => { done = p; r(); } })); await done;
  assert.deepStrictEqual([...deleted], ['mudhut-old']);
  console.log('PASS: service worker behaviour');
})().catch((e) => { console.error(e); process.exit(1); });
