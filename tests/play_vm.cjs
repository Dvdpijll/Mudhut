// A small stand-in for the browser, so the player pages' real scripts (play.js and the play-*.js files) can run in Node.
// Elements keep what is written to them; anything the page asks for that is not modelled answers harmlessly.
const fs = require('fs'), vm = require('vm'), path = require('path');
const STATIC = path.join(__dirname, '..', 'mudhut', 'static');

const any = () => new Proxy(function () {}, {
  get: (t, k) => (k === Symbol.toPrimitive ? () => '' : k === 'then' ? undefined : k === 'length' ? 0 : any()),
  apply: () => any(), set: () => true,
});

function makeEnv(opts = {}) {
  const els = {}, listeners = {}, calls = { scrollTo: [], replaceState: [], toasts: [], api: [], innerHTML: {} };
  const classList = () => { const s = new Set(); return { toggle: (c, on) => (on === undefined ? (s.has(c) ? s.delete(c) : s.add(c)) : on ? s.add(c) : s.delete(c)), add: (c) => s.add(c), remove: (c) => s.delete(c), contains: (c) => s.has(c) }; };
  const el = (sel) => (els[sel] ||= (() => {
    let html = '';
    const e = { sel, hidden: false, classList: classList(), dataset: {}, onclick: null, onchange: null, oninput: null, value: '',
      get innerHTML() { return html; }, set innerHTML(v) { html = v; (calls.innerHTML[sel] ||= []).push(v); },
      contains: () => false, matches: () => false, closest: () => null, querySelector: () => null, querySelectorAll: () => [], setAttribute() {}, append() {}, remove() {}, focus() {}, addEventListener() {}, showModal() {}, close() {} };
    return e;
  })());
  const doc = {
    querySelector: (sel) => el(sel),
    querySelectorAll: () => [], getElementById: () => null, activeElement: null, hidden: false,
    addEventListener: (n, f) => (listeners['doc:' + n] ||= []).push(f), createElement: () => el('created'), body: el('body'),
  };
  const env = {
    document: doc, calls, els, el, listeners, scrollY: 0,
    location: { hash: opts.hash || '', pathname: '/play', search: '', origin: 'http://x', href: 'http://x/play' },
    history: { replaceState: (a, b, u) => { calls.replaceState.push(u); } },
    window: { addEventListener: (n, f) => (listeners['win:' + n] ||= []).push(f) },
    scrollTo: (x, y) => { calls.scrollTo.push(y); env.scrollY = y; },
    requestAnimationFrame: (f) => f(), matchMedia: () => ({ matches: false }), setTimeout, clearTimeout, setInterval: () => 0,
    sessionStorage: { _: {}, getItem(k) { return this._[k] ?? null; }, setItem(k, v) { this._[k] = String(v); } },
    localStorage: { _: {}, getItem(k) { return this._[k] ?? null; }, setItem(k, v) { this._[k] = String(v); } },
    navigator: { clipboard: { writeText: async () => {} } }, fetch: async () => { throw new Error('no network'); },
    Scenes: { kindOf: () => 'forest', seed: () => 1, paintAll() {} }, CSS: { escape: (s) => s }, console, URL, Date, Intl, JSON, Math, Set, Map, Promise,
    Object, Array, String, Number, RegExp, Error, Symbol, parseInt, parseFloat, encodeURIComponent, decodeURIComponent, isNaN, Boolean,
  };
  env.window.location = env.location;
  const ctx = vm.createContext(env);
  const load = (...files) => files.forEach((f) => vm.runInContext(fs.readFileSync(path.join(STATIC, f), 'utf8'), ctx, { filename: f }));
  const run = (code) => vm.runInContext(code, ctx);
  // the page's own api() and toast() are replaced so no network is touched and every message is kept
  const stub = (handler) => {
    run('globalThis.__api = null;');
    env.api = async (m, p, b) => { calls.api.push([m, p, b]); return handler ? handler(m, p, b) : {}; };
    env.toast = (msg, bad) => calls.toasts.push([msg, !!bad]);
  };
  return { env, ctx, load, run, stub, calls, el, listeners, fire: (name, ...a) => (listeners[name] || []).forEach((f) => f(...a)) };
}

// A world as /api/play/state sends it, with what the pages read.
const world = (id, o = {}) => ({
  id, name: o.name || id[0].toUpperCase() + id.slice(1), motd: '', address: `${id}.example.net`, state: o.state || 'exited', phase: o.phase || (o.state === 'running' ? 'running' : 'asleep'),
  players: o.players ? { online: o.players.length, max: 10, players: o.players } : null, version: o.version || '1.21.1', type: o.type || 'NEOFORGE', gamemode: 'survival', difficulty: 'normal',
  can_wake: !!o.can_wake, whitelist_on: true, you_whitelisted: true, assigned: true, manager: !!o.manager, stats_available: o.stats !== false, chat: o.chat !== false, places: true, shots: true,
  description: o.description || '', featured: !!o.featured, max_players: 10, pictures: {}, map: null, map_live: false, playtime: o.playtime || { top_week: [], you: null },
  join: o.join || { kind: 'loader', loader: 'neoforge', label: null, download: null, page: null }, mods: o.mods ?? null, loader_version: o.loader_version || '', last_on: o.last_on ?? null,
  played_total: 0, started_at: null, online_since: o.online_since || {}, busy: null,
});
const state = (servers, o = {}) => ({
  me: { name: 'Josh', mc_name: 'JoshMC', mc_uuid: 'u', admin: !!o.admin, favourites: o.favourites || [], claim_expires: 0 }, notice: '', now: 1000000, tz: 'UTC',
  bar: o.bar === undefined ? (servers[0] ? { server_id: servers[0].id, label: 'Last played' } : null) : o.bar, lately: o.lately || [], events: o.events || [], watching_online: [], servers,
});

module.exports = { makeEnv, world, state, any };
