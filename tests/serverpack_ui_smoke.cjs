// Mocked smoke test for the Server pack tab of a custom server (code extracted from app.js; no browser).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('const packSize'), b = src.indexOf('// ---- build your own pack');
assert(a > 0 && b > a, 'server pack code not found in app.js');
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
let nodes = {};
const el = id => (nodes[id] ||= { innerHTML: '', textContent: '', value: '', hidden: false, onsubmit: null, onclick: null, onchange: null,
  files: [], classList: { add() {}, remove() {} }, firstElementChild: { style: {} }, click() { this.clicked = true; },
  checkValidity() { return /^[A-Za-z0-9][A-Za-z0-9._+-]*$/.test(this.value); }, reportValidity() { this.reported = true; } });
const calls = [], followed = [], uploads = [];
const zipButtons = [];
const ctx = {
  S: { current: 's1', tab: 'pack' }, loadPersonal: () => {}, esc, icon: () => '', $: sel => el(sel), errorText: (d) => String(d),
  followJob: async (job, text) => { followed.push([job, text]); return job; },
  XMLHttpRequest: undefined,
  api: async (method, path, body) => {
    calls.push([method, path, body]);
    if (method === 'GET') return ctx.state;
    return { id: 7, server_id: 's1', state: 'running' };
  },
};
ctx.state = { available: true, reason: '', last: null, zips: [{ name: 'GTNH <1>.zip', size: 700 * 1024 * 1024 }], max_upload: 4 * 1024 ** 3 };
// the box: button lookups for [data-sp-zip]
const box = el('#tab');
box.querySelectorAll = (sel) => sel === '[data-sp-zip]' ? zipButtons : [];
ctx.XMLHttpRequest = class {
  constructor() { this.upload = {}; this.headers = {}; uploads.push(this); }
  open(m, p) { this.method = m; this.path = p; }
  setRequestHeader(k, v) { this.headers[k] = v; }
  send(file) { this.file = file; this.upload.onprogress({ lengthComputable: true, loaded: 5, total: 10 }); this.status = 200; this.responseText = '{"id":9,"server_id":"s1","state":"running"}'; setTimeout(() => this.onload(), 0); }
};
vm.runInNewContext(src.slice(a, b) + ';globalThis.T = tabServerPack; globalThis.L = serverPackLastHtml; globalThis.Z = packSize;', ctx);
(async () => {
  assert.strictEqual(ctx.Z(1536 * 1024 * 1024), '1.5 GB'); assert.strictEqual(ctx.Z(5 * 1024 * 1024), '5 MB');
  const btn = { dataset: { spZip: 'GTNH <1>.zip' }, onclick: null }; zipButtons.push(btn);
  await ctx.T();
  const h = box.innerHTML;
  assert(h.includes('Install a server pack') && h.includes('Drop the server pack .zip here') && h.includes('SHA-256') && h.includes('never replaced'), h);
  assert(h.includes('pattern="[A-Fa-f0-9]{64}"') && h.includes('type="url"'));              // the browser checks the checksum shape too
  assert(h.includes('GTNH &lt;1&gt;.zip') && !h.includes('GTNH <1>.zip'));                  // file names are escaped
  assert(h.includes('Install this one') && h.includes('700 MB'));

  // dropping a zip without a version name stops and asks for one
  await el('#sp-drop').ondrop({ preventDefault() {}, dataTransfer: { files: [{ name: 'pack.zip' }] } });
  assert(/Give this version a name/.test(el('#sp-error').textContent) && uploads.length === 0);
  // with a name, the raw file is posted with the label and shows progress, then the job is followed
  el('#sp-label').value = '2.8.0';
  const file = { name: 'GT New Horizons.zip' };
  await el('#sp-drop').ondrop({ preventDefault() {}, dataTransfer: { files: [file] } });
  assert.strictEqual(uploads.length, 1);
  assert(uploads[0].path === '/api/servers/s1/serverpack/upload?label=2.8.0&name=GT%20New%20Horizons.zip' && uploads[0].file === file && uploads[0].headers['X-Mudhut'] === '1');
  assert(followed.length === 1 && followed[0][0].id === 9);
  // an upload that fails (a proxy cutting it off) says what to do instead, and hides the progress bar
  ctx.XMLHttpRequest = class { constructor() { this.upload = {}; this.headers = {}; } open() {} setRequestHeader() {} send() { setTimeout(() => this.onerror(), 0); } };
  await el('#sp-drop').ondrop({ preventDefault() {}, dataTransfer: { files: [{ name: 'big.zip' }] } });
  assert(/interrupted/.test(el('#sp-error').textContent) && /network share/.test(el('#sp-error').textContent) && /Cloudflare/.test(el('#sp-error').textContent));
  assert.strictEqual(el('#sp-meter').hidden, true);
  // a proxy answering 413 shows its reason plus the same advice
  ctx.XMLHttpRequest = class { constructor() { this.upload = {}; this.headers = {}; } open() {} setRequestHeader() {} send() { this.status = 413; this.responseText = 'Request Entity Too Large'; setTimeout(() => this.onload(), 0); } };
  await el('#sp-drop').ondrop({ preventDefault() {}, dataTransfer: { files: [{ name: 'big.zip' }] } });
  assert(/network share/.test(el('#sp-error').textContent));
  // something that is not a zip is refused before sending
  await el('#sp-drop').ondrop({ preventDefault() {}, dataTransfer: { files: [{ name: 'notes.txt' }] } });
  assert.strictEqual(uploads.length, 1); assert(el('#sp-error').textContent.includes('not a .zip'));
  // choosing a zip already in the folder
  await ctx.T();
  btn.onclick && 0;
  const zbtn = { dataset: { spZip: 'GTNH <1>.zip' } };
  zipButtons.length = 0; zipButtons.push(zbtn);
  await ctx.T();
  el('#sp-label').value = '2.8.0';
  await zbtn.onclick();
  const post = calls.filter(c => c[0] === 'POST').pop();
  assert(post[1] === '/api/servers/s1/serverpack/file' && post[2].name === 'GTNH <1>.zip' && post[2].label === '2.8.0');
  // the link form posts the three fields trimmed
  el('#sp-label').value = '2.8.0';
  const fields = { url: { value: ' https://x.example.org/p.zip ' }, sha256: { value: 'a'.repeat(64) + ' ' } };
  await el('#sp-form').onsubmit({ preventDefault() {}, target: { elements: fields } });
  const link = calls.filter(c => c[0] === 'POST').pop();
  assert(link[1] === '/api/servers/s1/serverpack' && link[2].url === 'https://x.example.org/p.zip' && link[2].sha256 === 'a'.repeat(64) && link[2].label === '2.8.0');
  // a server error is shown, not thrown
  ctx.api = async (m) => { if (m === 'POST') throw new Error('The link must be https'); return ctx.state; };
  await ctx.T();
  el('#sp-label').value = '2.8.0';
  await el('#sp-form').onsubmit({ preventDefault() {}, target: { elements: fields } });
  assert.strictEqual(el('#sp-error').textContent, 'The link must be https');
  // the last install: escaped, shows the source and what was set aside
  const last = { label: '<b>2.8.0</b>', at: 1700000000, who: 'admin', upload: 'GTNH.zip', files: 12345, size: 700 * 1024 * 1024,
    moved_aside: [{ name: 'mods', to: 'mods.before-2.8.0' }], kept: ['world'], suggested: { custom_jar: 'x.jar' }, memory_note: true };
  const out = ctx.L(last);
  assert(out.includes('&lt;b&gt;2.8.0&lt;/b&gt;') && !out.includes('<b>2.8.0</b>') && out.includes('GTNH.zip (uploaded)'));
  assert(out.includes('mods.before-2.8.0') && out.includes('not deleted') && out.includes('12,345 files') && out.includes('Memory') && out.includes('Apply'));
  assert.strictEqual(ctx.L(null), '');
  console.log('PASS: server pack tab');
})().catch(e => { console.error(e); process.exit(1); });
