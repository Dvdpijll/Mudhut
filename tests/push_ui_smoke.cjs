// Mocked smoke test for the phone alert fields in the email settings (code sliced out of app.js; no browser).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('const PUSH_FORMATS'), b = src.indexOf('$("#add-btn").onclick');
assert(a > 0 && b > a, 'email settings code not found in app.js');
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const nodes = {}, calls = [], toasts = [];
const el = id => (nodes[id] ||= { innerHTML: '', textContent: '', disabled: false, onclick: null });
const field = (value = '') => ({ value, checked: true });
const form = { elements: {}, querySelector: () => ({}), onsubmit: null };
let notify = { smtp_host: 'smtp.example.org', smtp_port: 587, smtp_security: 'starttls', smtp_username: '', has_password: false, smtp_from: 'M <m@example.org>', email_to: '',
  alerts: true, report_every: 'off', report_hour: 8, tz: 'Europe/London', access_emails: true, has_push: false, push_host: '', push_format: 'ntfy', has_activity: false, activity_host: '', activity_format: 'discord', activity_joins: true, activity_leaves: true };
const ctx = {
  S: { me: {} }, esc, toast: (m, bad) => toasts.push([m, !!bad]), confirm: () => ctx.sure !== false,
  $: (sel, root) => sel === '#email-form' ? form : sel === '[data-error]' ? el('[data-error]') : el(sel),
  api: async (m, p, body) => { calls.push([m, p, body]); if (m === 'GET') return notify; if (p.endsWith('push-test')) return { ok: true, host: 'ntfy.example.org' }; if (p.endsWith('activity-test')) return { ok: true, host: 'discord.com' }; return notify; },
};
vm.runInNewContext(src.slice(a, b) + ';globalThis.E = emailSettings;', ctx);
const tick = () => new Promise(r => setImmediate(r));
const fields = (extra = {}) => { for (const k of ['smtp_host', 'smtp_port', 'smtp_security', 'smtp_username', 'smtp_password', 'smtp_from', 'email_to', 'report_every', 'report_hour', 'push_format', 'push_url'])
  form.elements[k] = field(extra[k] ?? (k === 'smtp_port' ? '587' : k === 'report_hour' ? '8' : k === 'push_format' ? 'ntfy' : '')); form.elements.alerts = { checked: true }; form.elements.access_emails = { checked: true };
  form.elements.activity_format = field(extra.activity_format ?? 'discord'); form.elements.activity_url = field(extra.activity_url ?? ''); form.elements.activity_joins = { checked: extra.joins ?? true }; form.elements.activity_leaves = { checked: extra.leaves ?? true }; };
(async () => {
  // not set up: the fields show, the test button is off, nothing to switch off
  el('#email-body');
  await ctx.E(); let h = el('#email-body').innerHTML;
  assert(h.includes('Phone alerts') && h.includes('name="push_url"') && h.includes('name="push_format"') && h.includes('Discord webhook') && h.includes('https://ntfy.sh/your-topic'));
  assert(/id="push-test" disabled/.test(h) && /id="push-off" hidden/.test(h)); assert(h.includes('type="password"'));
  // set up: only the host is shown, never an address; the buttons are live
  notify = { ...notify, has_push: true, push_host: 'ntfy.example.org', push_format: 'discord' };
  await ctx.E(); h = el('#email-body').innerHTML;
  assert(h.includes('Saved for ntfy.example.org - leave blank to keep it') && !/id="push-test" disabled/.test(h) && !/id="push-off" hidden/.test(h) && /value="discord" selected/.test(h));
  // saving with the box blank keeps the saved address (push_url is not sent); typing one sends it trimmed
  fields(); calls.length = 0; el('#push-test').onclick; await el('#push-test').onclick(); await tick();
  let put = calls.find(c => c[0] === 'PUT'); assert(put && !('push_url' in put[2]) && put[2].push_format === 'ntfy'); assert(toasts.at(-1)[0] === 'Test sent to ntfy.example.org');
  fields({ push_url: '  https://ntfy.sh/topic-123  ', push_format: 'discord' }); calls.length = 0; await el('#push-test').onclick(); await tick();
  put = calls.find(c => c[0] === 'PUT'); assert.strictEqual(put[2].push_url, 'https://ntfy.sh/topic-123'); assert.strictEqual(put[2].push_format, 'discord');
  assert.strictEqual(form.elements.push_url.value, '');                              // the typed address is cleared from the page once saved
  // switching off asks first, then clears it with an explicit empty address
  ctx.sure = false; calls.length = 0; await el('#push-off').onclick(); assert.strictEqual(calls.length, 0);
  ctx.sure = true; await el('#push-off').onclick(); await tick();
  put = calls.find(c => c[0] === 'PUT'); assert.strictEqual(put[2].push_url, ''); assert(toasts.at(-1)[0] === 'Phone alerts are off');
  // ---- player activity: its own address, kept apart from the alerts
  notify = { ...notify, has_activity: false, activity_host: '' };
  await ctx.E(); h = el('#email-body').innerHTML;
  assert(h.includes('Player activity') && h.includes('name="activity_url"') && h.includes('name="activity_joins"') && h.includes('name="activity_leaves"') && h.includes('https://discord.com/api/webhooks/'));
  assert(/id="activity-test" disabled/.test(h) && /id="activity-off" hidden/.test(h));
  notify = { ...notify, has_activity: true, activity_host: 'discord.com', activity_leaves: false };
  await ctx.E(); h = el('#email-body').innerHTML;
  assert(h.includes('Saved for discord.com - leave blank to keep it') && !/id="activity-test" disabled/.test(h) && !/id="activity-off" hidden/.test(h));
  assert(/name="activity_joins" checked/.test(h) && !/name="activity_leaves" checked/.test(h));
  fields({ activity_url: '  https://discord.com/api/webhooks/9/xyz ', leaves: false }); calls.length = 0; await el('#activity-test').onclick(); await tick();
  put = calls.find(c => c[0] === 'PUT'); assert.strictEqual(put[2].activity_url, 'https://discord.com/api/webhooks/9/xyz'); assert.strictEqual(put[2].activity_joins, true); assert.strictEqual(put[2].activity_leaves, false);
  assert.strictEqual(form.elements.activity_url.value, ''); assert.strictEqual(toasts.at(-1)[0], 'Test post sent to discord.com');
  fields(); calls.length = 0; await el('#push-test').onclick(); await tick();
  put = calls.find(c => c[0] === 'PUT'); assert(!('activity_url' in put[2]));         // blank = keep the saved activity address
  ctx.sure = true; calls.length = 0; await el('#activity-off').onclick(); await tick();
  put = calls.find(c => c[0] === 'PUT'); assert.strictEqual(put[2].activity_url, ''); assert.strictEqual(put[2].push_url, null);   // clears activity only
  calls.length = 0; await el('#push-off').onclick(); await tick();
  put = calls.find(c => c[0] === 'PUT'); assert.strictEqual(put[2].push_url, ''); assert.strictEqual(put[2].activity_url, null);   // and phone alerts only
  console.log('PASS: phone alert settings');
})().catch(e => { console.error(e); process.exit(1); });
