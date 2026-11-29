// Mocked smoke test: adding a mod the pack already has from the other site asks first (code sliced out of app.js).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('  const call = async (method, path, data) => {'), b = src.indexOf('  const afterAdd = async (r) => {');
assert(a > 0 && b > a, 'pack editor add code not found in app.js');
const calls = [], toasts = [], drawn = [], asked = [];
let answer = false;
const dupErr = () => { const e = new Error('Create is already in the pack from Modrinth (...)'); e.status = 409;
  e.data = { detail: { kind: 'duplicate', message: 'Create is already in the pack from Modrinth (Create 6.0.8, the same file).', duplicates: [{}] } }; return e; };
const ctx = {
  api: async (m, p, body) => { calls.push([m, p, body]); if (!body.allow_duplicates && body.project === 'create') throw dupErr();
    if (body.project === 'broken') { const e = new Error('No matching file'); e.status = 400; throw e; } return { mods: [1], added: ['Create'] }; },
  confirm: (t) => { asked.push(t); return answer; }, toast: (t, bad) => toasts.push([t, !!bad]), draw: (r) => drawn.push(r),
};
vm.runInNewContext(src.slice(a, b) + ';globalThis.C = call;', ctx);
(async () => {
  // a duplicate: the warning is shown and "No" adds nothing
  let r = await ctx.C('POST', '/api/servers/s1/pack/mods', { project: 'create', source: 'curseforge', file_id: '1' });
  assert.strictEqual(r, null); assert.strictEqual(calls.length, 1); assert.strictEqual(asked.length, 1);
  assert(asked[0].startsWith('Create is already in the pack from Modrinth') && asked[0].endsWith('Add it anyway?'));
  assert.strictEqual(toasts.length, 0);                                   // a question, not an error toast
  // "Yes" sends the same request again with allow_duplicates, once
  answer = true;
  r = await ctx.C('POST', '/api/servers/s1/pack/mods', { project: 'create', source: 'curseforge', file_id: '1' });
  assert(r && r.added[0] === 'Create'); assert.strictEqual(asked.length, 2);
  assert.strictEqual(JSON.stringify(calls.at(-1)[2]), JSON.stringify({ project: 'create', source: 'curseforge', file_id: '1', allow_duplicates: true }));
  assert.strictEqual(drawn.length, 1);
  // any other refusal is still a plain error toast
  r = await ctx.C('POST', '/api/servers/s1/pack/mods', { project: 'broken', source: 'modrinth' });
  assert.strictEqual(r, null); assert.deepStrictEqual(toasts.at(-1), ['No matching file', true]); assert.strictEqual(asked.length, 2);
  // errorText reads a structured detail's message, and search results tag the twin
  assert(/if \(d && typeof d\.message === "string"\) return d\.message;/.test(src));
  assert(/already in the pack as \$\{esc\(h\.in_pack_as\)\}/.test(src) && /r\.duplicate_message \?/.test(src));
  console.log('PASS: duplicate warning');
})().catch(e => { console.error(e); process.exit(1); });
