// Mocked smoke test for the Game rules card (code sliced out of app.js; no browser).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('// ---- game rules'), b = src.indexOf('// ---- end game rules');
assert(a > 0 && b > a, 'game rules code not found in app.js');
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const nodes = {};
const el = id => (nodes[id] ||= { innerHTML: '' });
const calls = [], toasts = [];
let inputs = [];
const ctx = {
  S: { current: 's1', tab: 'settings' }, esc, icon: () => '', $: sel => el(sel), toast: (m, bad) => toasts.push([m, !!bad]),
  api: async (m, p, body) => { calls.push([m, p, body]); if (m === 'GET') return ctx.data; if (ctx.fail) throw new Error('The server did not accept that'); return { ok: true }; },
  document: { querySelectorAll: () => inputs },
};
const rule = (key, kind, value, extra = {}) => ({ key, label: key.toUpperCase(), help: 'about <i>' + key, kind, value, group: extra.group || 'Daily life', ...extra });
ctx.data = { running: true, rules: [rule('keepInventory', 'bool', true), rule('mobGriefing', 'bool', false, { group: 'World' }), rule('playersSleepingPercentage', 'int', 100, { min: 0, max: 100 }),
  rule('doTraderSpawning', 'bool', null, { group: 'World' })] };
vm.runInNewContext(src.slice(a, b) + ';globalThis.G = ruleGroups; globalThis.C = ruleControl; globalThis.L = loadGameRules; globalThis.RS = loadRestartSchedule; globalThis.CG = loadCrashGuard;', ctx);
const tick = () => new Promise(r => setImmediate(r));
(async () => {
  // grouping keeps the order of first appearance
  const g = ctx.G(ctx.data.rules); assert.strictEqual(g.map(x => x.name).join(), 'Daily life,World'); assert.strictEqual(g[1].rules.length, 2);
  // controls: a tick box, a number with its limits, a rule this version lacks (no input at all), all text escaped
  const on = ctx.C(ctx.data.rules[0]); assert(on.includes('type="checkbox"') && on.includes('data-rule="keepInventory"') && on.includes(' checked') && on.includes('about &lt;i&gt;keepInventory') && !on.includes('<i>'));
  assert(!ctx.C(ctx.data.rules[1]).includes(' checked'));
  const num = ctx.C(ctx.data.rules[2]); assert(num.includes('type="number"') && num.includes('min="0"') && num.includes('max="100"') && num.includes('value="100"') && num.includes(' required'));
  const gone = ctx.C(ctx.data.rules[3]); assert(gone.includes('Not available on this Minecraft version') && !gone.includes('<input'));

  // loading draws the card and wires each input; changing one posts it and says it applies now
  const box = { type: 'checkbox', checked: true, dataset: { rule: 'keepInventory' }, disabled: false, onchange: null };
  const number = { type: 'number', value: '1', dataset: { rule: 'playersSleepingPercentage' }, disabled: false, onchange: null, checkValidity: () => true, reportValidity() {} };
  inputs = [box, number];
  await ctx.L(); const h = el('#gamerules').innerHTML;
  assert(h.includes('Game rules') && h.includes('live') && h.includes('No Apply and no restart') && h.includes('Daily life') && h.includes('World'));
  await box.onchange(); await tick();
  assert.strictEqual(JSON.stringify(calls.at(-1)), JSON.stringify(['POST', '/api/servers/s1/gamerules', { name: 'keepInventory', value: true }]));
  assert(toasts.at(-1)[0].includes('applies now') && box.disabled === false);
  await number.onchange(); assert.strictEqual(JSON.stringify(calls.at(-1)[2]), JSON.stringify({ name: 'playersSleepingPercentage', value: 1 }));   // a real number, not "1"
  // an invalid number is not sent
  const n = calls.length; number.checkValidity = () => false; let reported = 0; number.reportValidity = () => reported++; number.value = '500'; await number.onchange();
  assert.strictEqual(calls.length, n); assert.strictEqual(reported, 1);
  // an emptied number box is not sent as 0
  const m = calls.length; number.value = '  '; number.checkValidity = () => true; await number.onchange(); assert.strictEqual(calls.length, m);
  // the server refusing is shown as an error and the card is reloaded to the real values
  ctx.fail = true; const before = calls.filter(c => c[0] === 'GET').length; await box.onchange(); await tick(); await tick();
  assert(toasts.at(-1)[1] === true && toasts.at(-1)[0].includes('did not accept') && calls.filter(c => c[0] === 'GET').length === before + 1); ctx.fail = false;
  // a stopped server: a plain note and no inputs to fiddle with
  ctx.data = { running: false, rules: ctx.data.rules.map(r => ({ ...r, value: null })) }; inputs = []; await ctx.L();
  assert(el('#gamerules').innerHTML.includes('Start the server to see and change') && !el('#gamerules').innerHTML.includes('<input'));
  // an error loading says why; leaving the tab first writes nothing
  ctx.api = async () => { throw new Error('nope'); }; await ctx.L(); assert(el('#gamerules').innerHTML.includes('nope'));
  el('#gamerules').innerHTML = 'untouched'; ctx.S.tab = 'health'; ctx.api = async () => ctx.data; await ctx.L(); assert.strictEqual(el('#gamerules').innerHTML, 'untouched');
  // the old daily restart card now points at the Schedule tab (0.48); someone without that tab sees nothing
  ctx.S.tab = 'settings'; const rbox = el('#restart-sched'); rbox.innerHTML = ''; let allowed = true;
  ctx.can = () => allowed; ctx.MOD_TABS = { tasks: 'tasks' }; let drawn = 0; ctx.renderDetail = () => { drawn++; };
  const go = { onclick: null }; nodes['#restart-goto'] = go;
  await ctx.RS(); const rh = rbox.innerHTML;
  assert(rh.includes('Daily restart') && rh.includes('Schedule') && rh.includes('restart-goto') && !rh.includes('restart-form'));
  go.onclick(); assert(ctx.S.tab === 'tasks' && drawn === 1);
  ctx.S.tab = 'settings'; allowed = false; await ctx.RS(); assert.strictEqual(rbox.innerHTML, '');
  // the crash guard card: on by default, says what it does, shows when it last stopped a server, saves the switch, undoes it on a failure
  let cg = { enabled: true, tripped_at: null, tripped_count: 0, window_minutes: 30, limit: 3 };
  ctx.api = async (m, p, body) => { calls.push([m, p, body]); if (m === 'GET') return cg; if (ctx.fail) throw new Error('nope'); return { ...cg, enabled: body.enabled }; };
  ctx.fail = false; const gbox = el('#crash-guard'); gbox.innerHTML = ''; const sw = { checked: true, onchange: null }; nodes['#crash-guard-on'] = sw;
  await ctx.CG(); let gh = gbox.innerHTML;
  assert(gh.includes('Crash guard') && gh.includes('3 times in 30 minutes') && /id="crash-guard-on" checked/.test(gh) && !gh.includes('It stopped this server'));
  cg = { ...cg, tripped_at: 1800000000, tripped_count: 3 }; await ctx.CG(); assert(gbox.innerHTML.includes('It stopped this server') && gbox.innerHTML.includes('after 3 crashes'));
  sw.checked = false; await sw.onchange({ target: sw }); assert.strictEqual(JSON.stringify(calls.at(-1)), JSON.stringify(['PUT', '/api/servers/s1/crash-guard', { enabled: false }])); assert(toasts.at(-1)[0] === 'Crash guard is off');
  ctx.fail = true; sw.checked = false; await sw.onchange({ target: sw }); assert(toasts.at(-1)[1] === true && sw.checked === true);     // a failure puts the switch back
  ctx.api = async () => { throw new Error('<down>'); }; await ctx.CG(); assert(gbox.innerHTML.includes('&lt;down>') || gbox.innerHTML.includes('&lt;down&gt;'));
  console.log('PASS: game rules card');
})().catch(e => { console.error(e); process.exit(1); });
