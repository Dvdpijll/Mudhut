// Mocked smoke test for the player page's small helpers (your week, "5 min ago", the plain page parts) and the admin's message box (run from play.js / app.js; no browser).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const play = fs.readFileSync(process.argv[2], 'utf8'), app = fs.readFileSync(process.argv[3], 'utf8');
const slice = (src, a, b) => { const i = src.indexOf(a), j = src.indexOf(b); assert(i > 0 && j > i, `${a} not found`); return src.slice(i, j); };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const { makeEnv } = require('./play_vm.cjs');
const pe = makeEnv(); pe.load('play.js');
const ctx = { T: (v) => pe.ctx.yourTime(v), A: (a, b) => pe.ctx.agoText(a, b) };
const j = (v) => JSON.stringify(v);

// ---- your week
const srv = (name, week, all) => ({ name, playtime: { you: week === null ? null : { week, all_time: all }, top_week: [] } });
assert.strictEqual(j(ctx.T([srv('A', 3600, 7200), srv('B', 7200, 9000)])), j({ week: 10800, all: 16200, top: { name: 'B', seconds: 7200 } }));
assert.strictEqual(ctx.T([srv('A', 3600, 7200)]).top, null);                                    // one server: no "most on"
assert.strictEqual(ctx.T([srv('A', 3600, 7200), srv('B', 0, 50)]).top, null);                   // only one with time this week
assert.strictEqual(j(ctx.T([{ name: 'A' }, srv('B', null, 0)])), j({ week: 0, all: 0, top: null }));   // admin preview / no stats: nothing
const now = 1_800_000_000;


assert.strictEqual(ctx.A(now - 20, now), 'just now'); assert.strictEqual(ctx.A(now - 600, now), '10 min ago'); assert.strictEqual(ctx.A(now - 7200, now), '2 h ago');
assert.strictEqual(ctx.A(now - 86400, now), 'yesterday'); assert.strictEqual(ctx.A(now - 3 * 86400, now), '3 days ago'); assert.strictEqual(ctx.A(now + 500, now), 'just now');   // a future time never goes negative
const html = fs.readFileSync(process.argv[4], 'utf8');
assert(html.includes('id="play-notice"') && html.includes('id="bar"') && html.includes('id="home"') && html.includes('id="world"') && html.includes('id="setup"') && !html.includes('srv-dlg'));

// ---- the admin's message box
const nodes = {}, calls = [], toasts = [];
const el = (id) => (nodes[id] ||= { value: '', textContent: '', onclick: null });
const form = { elements: { text: { value: '' } }, onsubmit: null };
const A2 = { esc, $: (sel, root) => (sel === '#notice-form' ? form : sel === '[data-error]' ? el('err') : el(sel)), toast: (m, bad) => toasts.push([m, !!bad]),
  api: async (m, p, body) => { calls.push([m, p, body]); if (A2.fail) throw new Error('too long'); return { text: m === 'GET' ? 'Restart at 4am' : body.text.trim() }; } };
vm.runInNewContext(slice(app, '// The message players see at the top', 'function openSettingsDialog'), A2);
const tick = () => new Promise((r) => setImmediate(r));
(async () => {
  await vm.runInContext('noticeSettings()', vm.createContext(A2));
  assert.strictEqual(form.elements.text.value, 'Restart at 4am'); assert.strictEqual(calls[0][1], '/api/play-notice');
  form.elements.text.value = ' New message '; await form.onsubmit({ preventDefault() {} }); await tick();
  assert.strictEqual(j(calls.at(-1)), j(['PUT', '/api/play-notice', { text: ' New message ' }])); assert.strictEqual(toasts.at(-1)[0], 'Message saved'); assert.strictEqual(form.elements.text.value, 'New message');
  await el('#notice-clear').onclick(); assert.strictEqual(j(calls.at(-1)[2]), j({ text: '' })); assert.strictEqual(toasts.at(-1)[0], 'Message cleared');
  A2.fail = true; form.elements.text.value = 'x'; await form.onsubmit({ preventDefault() {} }); await tick(); assert.strictEqual(el('err').textContent, 'too long');
  // 0.49: the message lives on Settings > Player page (its own section, drawn when opened)
  assert(/id="notice-form"/.test(app) && /k === "players"[\s\S]{0,900}noticeSettings\(\);/.test(app) && app.includes('maxlength="280"'));
  console.log('PASS: livelier player page');
})().catch((e) => { console.error(e); process.exit(1); });
