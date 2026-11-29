// Smoke test for static/pwa.js (installable app): registers the worker, shows Install only when it can work.
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
function run({ ua = 'Chrome', standalone = false, withButton = true, sw = true } = {}) {
  const listeners = {}, documentListeners = {}, registered = [], alerts = [];
  class Image { constructor(avatar) { this.avatar = avatar; this.removed = false; } hasAttribute(name) { return name === 'data-avatar' && this.avatar; } remove() { this.removed = true; } }
  const button = { hidden: true, onclick: null };
  const ctx = {
    document: { getElementById: (id) => id === 'install-app' && withButton ? button : null,
      addEventListener: (name, fn) => { documentListeners[name] = fn; } },
    HTMLImageElement: Image,
    navigator: { userAgent: ua, standalone: false, ...(sw ? { serviceWorker: { register: (p) => { registered.push(p); return Promise.resolve(); } } } : {}) },
    window: { matchMedia: () => ({ matches: standalone }), addEventListener: (n, f) => { listeners[n] = f; }, MSStream: undefined },
    alert: (m) => alerts.push(m),
  };
  vm.runInNewContext(src, ctx);
  const avatar = new Image(true), other = new Image(false);
  documentListeners.error({ target: avatar }); assert(avatar.removed, 'failed avatar reveals its initial fallback');
  documentListeners.error({ target: other }); assert(!other.removed, 'other images are untouched');
  documentListeners.error({ target: {} });
  return { button, listeners, registered, alerts };
}
(async () => {
  // Chrome/Android: hidden until the browser says it can install, then one press shows the browser's own prompt
  let t = run();
  assert.deepStrictEqual(t.registered, ['/sw.js']); assert.strictEqual(t.button.hidden, true);
  let prompted = 0, prevented = 0;
  t.listeners.beforeinstallprompt({ preventDefault() { prevented++; }, prompt() { prompted++; }, userChoice: Promise.resolve({ outcome: 'accepted' }) });
  assert.strictEqual(t.button.hidden, false); assert.strictEqual(prevented, 1);
  await t.button.onclick();
  assert.strictEqual(prompted, 1); assert.strictEqual(t.button.hidden, true);
  t = run(); t.listeners.beforeinstallprompt({ preventDefault() {}, prompt() {}, userChoice: Promise.resolve({}) });
  t.listeners.appinstalled(); assert.strictEqual(t.button.hidden, true);
  // already running as the app: no button at all, but the worker is still registered
  t = run({ standalone: true }); assert.strictEqual(t.button.hidden, true); assert.strictEqual(t.listeners.beforeinstallprompt, undefined); assert.strictEqual(t.registered.length, 1);
  // iPhone: no install event exists, so the button explains Share > Add to Home Screen
  t = run({ ua: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1' });
  assert.strictEqual(t.button.hidden, false); await t.button.onclick(); assert(/Share/.test(t.alerts[0]) && /Add to Home Screen/.test(t.alerts[0]));
  // Chrome or an in-app browser on iPhone cannot Add to Home Screen: no button
  t = run({ ua: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) AppleWebKit/605.1.15 CriOS/120 Mobile/15E148 Safari/604.1' }); assert.strictEqual(t.button.hidden, true);
  // a page without the button, or a browser without service workers, must not throw
  run({ withButton: false }); run({ sw: false });
  console.log('PASS: pwa.js install flow');
})().catch((e) => { console.error(e); process.exit(1); });
