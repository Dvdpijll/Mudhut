// Exercise the real submit and navigation handlers, including their request payloads.
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const { makeEnv, state } = require('./play_vm.cjs');

async function emailedAlertLinkSurvivesSignInAndOpensOnce() {
  const page = makeEnv();
  page.load('play.js');
  page.env.location.href = 'http://x/play?alerts=1&keep=yes#home';
  const opens = [];
  page.env.openAccount = (me, options) => opens.push([me, options]);
  page.env.Shell = {render() {}, clear() {}};
  page.el('#gate').hidden = true;
  page.stub(() => { const error = new Error('Sign in'); error.status = 401; throw error; });
  await page.env.load();
  assert.strictEqual(opens.length, 0, 'a signed-out link must not open settings');
  assert.strictEqual(page.calls.replaceState.length, 0, 'keep the destination through sign-in');
  page.el('#gate').hidden = true;
  page.stub(() => state([]));
  page.env.history.replaceState = (_, __, target) => {
    page.calls.replaceState.push(target);
    page.env.location.href = new URL(target, 'http://x').href;
  };
  await page.env.load();
  assert.strictEqual(opens.length, 1, 'after sign-in the email must open Account');
  assert.strictEqual(opens[0][1].alerts, true, 'focus the notification section');
  assert.strictEqual(page.calls.replaceState.at(-1), '/play?keep=yes#home');
  await page.env.load();
  assert.strictEqual(opens.length, 1, 'periodic refresh must not reopen the dialog');
  page.env.location.href = 'http://x/play';
  await page.env.load();
  assert.strictEqual(opens.length, 1, 'ordinary visits must leave Account closed');
}

async function requestsKeepTheirServer() {
  const page = makeEnv();
  page.load('play.js');
  const form = page.el('#sug-form');
  const error = { textContent: '' };
  form.elements = Object.fromEntries(Object.entries({kind: 'problem', server_id: 'survival', title: 'Cannot join', link: '', note: 'A problem'}).map(([k, value]) => [k, { value }]));
  form.querySelector = () => error;
  form.reset = () => {};
  page.stub(() => ({ joined: false }));
  page.env.openSuggestRefresh = () => {};
  for (const [kind, expected] of [['problem', 'survival'], ['mod', 'survival'], ['server', '']]) {
    form.elements.kind.value = kind;
    await form.onsubmit({ preventDefault() {} });
    const call = page.calls.api.at(-1);
    assert.strictEqual(call[0], 'POST');
    assert.strictEqual(call[1], '/api/play/suggestions');
    assert.strictEqual(call[2].server_id, expected, `${kind} request must carry its selected server`);
  }
}

async function foldsDoNotLeaveTheServer() {
  const source = fs.readFileSync(path.join(__dirname, '..', 'mudhut', 'static', 'app.js'), 'utf8');
  const selector = source.match(/^const LEAVE_SEL = .*;$/m)[0];
  const begin = source.indexOf('document.addEventListener("click", async (e) => {');
  const end = source.indexOf('window.addEventListener("beforeunload"', begin);
  let handler, asks = 0;
  const context = { document: { addEventListener: (_, fn) => { handler = fn; } }, unsavedCount: () => 1,
    pendingSave: () => ({draft: true}), askLeave: async () => { asks++; return 'stay'; } };
  vm.runInNewContext('let leaveBypass = false;\n' + selector + '\n' + source.slice(begin, end), context);
  // Minimal CSS matching for the two sidebar button fixtures; neither is inside the detail tabs.
  const event = (serverRow) => {
    const button = {dataset: serverRow ? {id: 'creative'} : {fold: ''}, closest(sel) {
      return sel.split(',').map(s => s.trim()).some(s => s === '#server-list button' || (serverRow && s === '#server-list button[data-id]')) ? button : null;
    }};
    return {target: button, preventDefault() {}, stopImmediatePropagation() {}};
  };
  await handler(event(false));
  assert.strictEqual(asks, 0, 'expanding or collapsing a group must not prompt to discard edits');
  await handler(event(true));
  assert.strictEqual(asks, 1, 'switching servers must still protect unsaved edits');
}

async function playerSheetKeepsAccessOnPeople() {
  const source = fs.readFileSync(path.join(__dirname, '..', 'mudhut', 'static', 'app.js'), 'utf8');
  const start = source.indexOf('async function openPlayer(id) {');
  const end = source.indexOf('// ---- Requests:', start);
  const servers = Array.from({length: 21}, (_, i) => ({id: `world-${i}`, name: `Unique world ${i}`}));
  let focused, visits = 0, closed = 0;
  const handlers = {};
  const dlg = {open: false, innerHTML: '', showModal() { this.open = true; }, close() { closed++; this.open = false; },
    querySelector: selector => handlers[selector] ||= {}};
  const player = {id: 7, name: 'Sam', username: 'sam', email: '', created_at: 1,
    assigned_to: servers.slice(0, 8).map(s => s.id), whitelisted_on: [], has_account: true};
  const context = {dlg, S: {servers, me: {}}, api: async () => [player],
    AccessUI: {state: (p, id) => ({assigned: p.assigned_to.includes(id)}),
      buttons() { throw Error('Server controls must stay off the account sheet'); },
      bindButtons() { throw Error('The account sheet must not bind server controls'); },
      focusPerson: id => { focused = id; }},
    $: () => ({}), icon: () => '', playerFace: () => '', accountPill: () => '', lastSeen: () => '', esc: String,
    showPlayers: () => { visits++; }, makeLink() {}, playerDialog() {}, toast() {},
    loadPlayerPersonal() {}};   // 0.53: what a player keeps (extras, Prism link) loads into its own box after the sheet is drawn; it is not server access
  vm.runInNewContext(source.slice(start, end), context);
  for (const disabled of [false, true]) {
    player.disabled = disabled;
    await context.openPlayer(7);
    assert(!/<(?:ul|li)\b/.test(dlg.innerHTML), 'the account sheet must never render a per-server list');
    assert(!/data-permission|data-sid|wl-all/.test(dlg.innerHTML), 'server controls belong on People');
    for (const server of servers) assert(!dlg.innerHTML.includes(server.name));
    assert(dlg.innerHTML.includes('Can join 8 of 21 servers.'));
    assert(dlg.innerHTML.includes('Manage server access'));
    handlers['[data-act="access"]'].onclick();
    assert.strictEqual(focused, 7);
  }
  assert.strictEqual(visits, 2);
  assert.strictEqual(closed, 2);
  context.S.servers = [];
  await context.openPlayer(7);
  assert(!/<(?:ul|li)\b/.test(dlg.innerHTML));
}

function outboundPolicyErrorsStayActionable() {
  const source = fs.readFileSync(path.join(__dirname, '..', 'mudhut', 'static', 'app.js'), 'utf8');
  const start = source.indexOf('function shortError('), end = source.indexOf('// A panel or tab', start);
  const context = {TECHY:/Traceback/};
  vm.runInNewContext(source.slice(start,end),context);
  const text = "Blocked origin http://192.168.1.50:11434: public HTTPS is required. Set MUDHUT_OUTBOUND_ALLOWLIST='http://192.168.1.50:11434' in the Mudhut container environment after reviewing this intentional LAN service. Recreate only Mudhut; preserve the existing Compose ports.";
  assert.strictEqual(context.shortError(text,502),text,'the admin must see the blocked origin and exact setting, not a generic network error');
}

async function browserPushNeverRebindsTheWebhookButtons() {
  const source=fs.readFileSync(path.join(__dirname,'..','mudhut','static','app.js'),'utf8');
  const start=source.indexOf('async function pushSettings()'),end=source.indexOf('// ---- new version notice',start);
  const original=()=>{};
  const emailTest={onclick:original},emailOff={onclick:original};
  const controls={};
  const box={innerHTML:'',querySelectorAll:()=>[],querySelector(selector){
    return this.innerHTML.includes(`id="${selector.slice(1)}"`) ? (controls[selector] ||= {}) : null;
  }};
  const notification={permission:'default'};
  const context={window:{isSecureContext:true,PushManager:function(){},Notification:notification},Notification:notification,
    navigator:{serviceWorker:{getRegistration:async()=>null}},api:async()=>({devices:[],events:[],public_key:''}),
    esc:String,icon:()=>'',toast(){},$:(selector,root)=>root ? root.querySelector(selector)
      : selector==='#push-body' ? box : selector==='#push-test' ? emailTest : selector==='#push-off' ? emailOff
      : selector==='#push-state' ? {} : controls[selector]};
  vm.runInNewContext(source.slice(start,end),context);
  await context.pushSettings();
  assert.strictEqual(emailTest.onclick,original,'browser push must not hijack the webhook test button');
  assert.strictEqual(emailOff.onclick,original,'browser push must not hijack the webhook off button');
}

(async () => {
  await emailedAlertLinkSurvivesSignInAndOpensOnce();
  await requestsKeepTheirServer();
  await foldsDoNotLeaveTheServer();
  await playerSheetKeepsAccessOnPeople();
  outboundPolicyErrorsStayActionable();
  await browserPushNeverRebindsTheWebhookButtons();
  console.log('PASS: request payloads, sidebar draft navigation and account-only player sheet with access link');
})().catch(e => {console.error(e); process.exit(1);});
