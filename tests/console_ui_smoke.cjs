// Mocked smoke test for the Console tab (code sliced out of app.js; no browser).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('// ---- console'), b = src.indexOf('async function tabHistory');
assert(a > 0 && b > a, 'console code not found in app.js');
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const nodes = {};
const el = id => (nodes[id] ||= { innerHTML: '', textContent: '', value: '', checked: false, hidden: false, scrollTop: 0, scrollHeight: 1000, clientHeight: 400, querySelectorAll: () => ctx.cmdButtons || [] });
const calls = [], timers = [], cleared = [];
let sent = 0;
let logText = 'INFO ok\n[Server thread/WARN]: slow <b>tick</b>\n[Server thread/ERROR]: boom\n\tat net.minecraft.Foo.bar(Foo.java:1)\nINFO done';
const ctx = {
  S: { current: 's1', tab: 'console' }, esc, icon: () => '', $: sel => el(sel),
  api: async (m, p, body) => { calls.push([m, p, body]); if (m === 'GET') { const all = logText.split('\n'), from = p.includes('cursor=') ? sent : 0; sent = all.length; return { lines: all.slice(from), cursor: '1794103806123456789', more: false }; } if (body.command === 'boom') throw new Error('Server is off'); return { reply: 'There are 0 of a max of 20 players online' }; },
  document: { querySelectorAll: () => ctx.cmdButtons || [] },
  setInterval: (f, ms) => { timers.push({ f, ms }); return timers.length; }, clearInterval: (id) => cleared.push(id), setTimeout: (f) => 0,
};
vm.runInNewContext(src.slice(a, b) + ';globalThis.T = tabConsole; globalThis.H = logHtml; globalThis.step = historyStep;', ctx);
const same = (a, b) => assert.strictEqual(JSON.stringify(a), JSON.stringify(b));
const tick = () => new Promise(r => setImmediate(r));
(async () => {
  // log rendering: escaped, errors red, warnings amber, filter, empty states
  let h = ctx.H(logText, '');
  assert(h.includes('class="ln-warn">[Server thread/WARN]: slow &lt;b&gt;tick&lt;/b&gt;') && !h.includes('<b>tick</b>'));
  assert(h.includes('class="ln-err">[Server thread/ERROR]: boom') && h.includes('class="ln-err">\tat net.minecraft.Foo.bar'));
  assert(h.includes('class=""">') === false && h.includes('class="">INFO ok'));
  h = ctx.H(logText, ' error '); assert(h.includes('boom') && !h.includes('INFO ok'));
  assert(ctx.H(logText, 'zzz').includes('No lines match.')); assert(ctx.H('', '').includes('(no output)'));
  // history stepping stays inside the list; the line after the last is the empty one
  assert.strictEqual(ctx.step(['a', 'b'], 2, -1), 1); assert.strictEqual(ctx.step(['a', 'b'], 0, -1), 0); assert.strictEqual(ctx.step(['a', 'b'], 1, 1), 2); assert.strictEqual(ctx.step(['a', 'b'], 2, 1), 2);

  // the tab: loads the log (scrolled to the end), then a command goes to the server and is remembered
  ctx.T(); await tick(); await tick();
  assert(el('#tab').innerHTML.includes('id="console-cmd"') && ['list', 'save-all', 'whitelist list'].every(c => el('#tab').innerHTML.includes(`data-cmd="${c}"`)));
  assert(el('#log').innerHTML.includes('ln-err') && el('#log').scrollTop === 1000);
  same(calls[0].slice(0, 2), ['GET', '/api/servers/s1/logs/live?tail=300']);
  // Live is on by default: one timer, once a second, asking only for lines after the cursor
  assert.strictEqual(el('#log-follow').checked, true); assert.strictEqual(timers.at(-1).ms, 1000);
  timers.at(-1).f(); await tick(); assert(calls.at(-1)[1].includes('&cursor=1794103806123456789'));
  logText += '\nINFO new line'; timers.at(-1).f(); await tick(); assert(el('#log').innerHTML.includes('new line') && (el('#log').innerHTML.match(/INFO ok/g) || []).length === 1);
  el('#log-filter').value = 'warn'; el('#log-filter').oninput(); assert(el('#log').innerHTML.includes('slow') && !el('#log').innerHTML.includes('INFO ok'));
  el('#console-cmd').value = '  list '; const f = { elements: { command: el('#console-cmd') } };
  await el('#console-form').onsubmit({ preventDefault() {}, target: f });
  same(calls.at(-1), ['POST', '/api/servers/s1/console', { command: 'list' }]);
  assert(el('#console-reply').textContent.includes('0 of a max') && el('#console-reply').hidden === false && el('#console-cmd').value === '');
  el('#console-cmd').value = 'say hi'; await el('#console-form').onsubmit({ preventDefault() {}, target: f });
  // arrow up walks back through what was sent, arrow down returns to the empty line
  const key = k => { let prevented = false; el('#console-cmd').onkeydown({ key: k, preventDefault() { prevented = true; } }); return prevented; };
  assert(key('ArrowUp') && el('#console-cmd').value === 'say hi'); key('ArrowUp'); assert.strictEqual(el('#console-cmd').value, 'list');
  key('ArrowUp'); assert.strictEqual(el('#console-cmd').value, 'list'); key('ArrowDown'); key('ArrowDown'); assert.strictEqual(el('#console-cmd').value, '');
  assert.strictEqual(key('a'), false);
  // an empty line is not sent; a failing command shows the reason and is not remembered
  const n = calls.length; el('#console-cmd').value = '   '; await el('#console-form').onsubmit({ preventDefault() {}, target: { elements: { command: el('#console-cmd') } } }); assert.strictEqual(calls.length, n);
  el('#console-cmd').value = 'boom'; await el('#console-form').onsubmit({ preventDefault() {}, target: { elements: { command: el('#console-cmd') } } });
  assert.strictEqual(el('#console-reply').textContent, 'Server is off'); key('ArrowUp'); assert.strictEqual(el('#console-cmd').value, 'say hi');
  // quick command buttons send straight away
  const btn = { dataset: { cmd: 'save-all' }, onclick: null }; ctx.cmdButtons = [btn]; ctx.T(); await tick();
  el('#console-cmd').value = ''; btn.onclick(); await tick();
  same(calls.at(-1), ['POST', '/api/servers/s1/console', { command: 'save-all' }]);
  // live: refreshes every second (not while the browser tab is hidden), stops when you leave, and opening the tab again stops the old timer
  el('#log-follow').checked = false; el('#log-follow').onchange(); const off = timers.length;
  el('#log-follow').checked = true; el('#log-follow').onchange(); assert.strictEqual(timers.length, off + 1); assert.strictEqual(timers.at(-1).ms, 1000);
  const before = calls.length; timers.at(-1).f(); await tick(); assert(calls.length > before);
  ctx.document.hidden = true; const hid = calls.length; timers.at(-1).f(); await tick(); assert.strictEqual(calls.length, hid); ctx.document.hidden = false;
  ctx.S.tab = 'health'; const clearedBefore = cleared.length; timers.at(-1).f(); assert(cleared.length > clearedBefore);
  ctx.S.tab = 'console'; const c2 = cleared.length; ctx.T(); assert(cleared.length > c2);
  // a log that arrives after you have left does not draw into the page
  ctx.S.tab = 'health'; el('#log').innerHTML = 'untouched'; logText = 'late'; ctx.T(); await tick(); await tick(); assert.strictEqual(el('#log').innerHTML, 'untouched');
  console.log('PASS: console tab');
})().catch(e => { console.error(e); process.exit(1); });
