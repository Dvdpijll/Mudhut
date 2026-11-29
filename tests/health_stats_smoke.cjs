// Mocked smoke test for the Health summary and the Stats summary strip (code sliced out of app.js; no browser).
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('// ---- health summary'), b = src.indexOf('// ---- end health summary');
const c = src.indexOf('// ---- stats tab'), d = src.indexOf('// ---- end stats summary');
assert(a > 0 && b > a && c > 0 && d > c, 'health / stats code not found in app.js');
const ctx = {};
vm.runInNewContext(src.slice(a, b) + src.slice(c, d) + ';globalThis.HC = healthChecks; globalThis.HF = healthFacts; globalThis.SS = statsSummary;', ctx);
const now = 1_800_000_000, j = (v) => JSON.stringify(v);
// ---- health ----
let rows = ctx.HC({ mem_pct: 40, events: [] }, now);
assert.strictEqual(rows[0].kind, 'memory'); assert(rows.every((r) => r.ok)); assert(rows.length === 10 && rows[0].text === 'Memory 40% used');
rows = ctx.HC({ mem_pct: 96.4, events: [{ kind: 'crash', at: now - 3600, severity: 'bad' }, { kind: 'crash', at: now - 7200, severity: 'bad' }, { kind: 'lag', at: now - 100, severity: 'warn' },
  { kind: 'oom', at: now - 90000, severity: 'bad' }] }, now);                                       // the oom is more than a day old: not counted today
const by = Object.fromEntries(rows.map((r) => [r.kind, r]));
assert(!by.memory.ok && by.memory.text === 'Memory 96% used - at its limit');
assert(ctx.HC({ mem_pct: 90, events: [] }, now)[0].ok);                                          // 90% is normal for Java: the server only worries from 95%
// info-level notes (a few errors in the log) are not failures and must not show red while the status says Healthy
assert(ctx.HC({ mem_pct: 40, events: [{ kind: 'errors', at: now - 60, severity: 'info' }] }, now).every((r) => r.ok));
assert(!by.crash.ok && by.crash.text === '2 crashes today'); assert(!by.lag.ok && by.lag.text === '1 lag spike today'); assert(by.oom.ok && by.oom.text === 'Enough memory');
assert.strictEqual(ctx.HC({ mem_pct: null, events: [] }, now)[0].kind, 'crash');                       // no memory reading: no memory row
assert.strictEqual(ctx.HC({ events: undefined }, now).length, 9);
let f = ctx.HF({ mem_pct: 38.2, events: [] }, now);
assert.strictEqual(j(f), j([['Problems this week', '0'], ['Last problem', 'None'], ['Memory', '38%']]));
f = ctx.HF({ mem_pct: null, events: [{ severity: 'info', at: now - 10 }, { severity: 'bad', at: now - 86400 * 3.2 }, { severity: 'warn', at: now - 86400 * 5 }] }, now);
assert.strictEqual(f[0][1], '2'); assert.strictEqual(f[1][1], '3 days ago'); assert.strictEqual(f[2][1], '–');   // info events are not problems
assert.strictEqual(ctx.HF({ events: [{ severity: 'bad', at: now - 60 }] }, now)[1][1], 'Today');
assert.strictEqual(ctx.HF({ events: Array.from({ length: 300 }, () => ({ severity: 'bad', at: now - 60 })) }, now)[0][1], '300+');   // the server stops at 300
assert.strictEqual(ctx.HF({ events: [{ severity: 'bad', at: now - 86400 - 60 }] }, now)[1][1], 'Yesterday');
f=ctx.HF({events:[],summary:{week_problems:430,last_problem:now-86400-60,today:{crash:97}}},now);
assert.strictEqual(f[0][1],'430');assert.strictEqual(f[1][1],'Yesterday');
assert(ctx.HC({events:[],summary:{today:{crash:97}}},now).some(r=>r.text==='97 crashes today'));
// ---- stats ----
const m = { bucket: 60, cpu: [0.2, null, 1.5, 0.5], cpu_peak: true, mem: [1024, 2048, null, 3072], lim: [4096, 4096, null, 4096], players: [0, 3, null, 2], running: [true, true, false, true] };
let s = ctx.SS(m);
assert.strictEqual(s.length, 4); assert.strictEqual(s[0][1], '3'); assert.strictEqual(s[1][0], 'Busiest CPU'); assert.strictEqual(s[1][1], '1.50 cores'); assert.strictEqual(s[1][2], 'the busiest minute');
assert.strictEqual(s[2][0], 'Memory high'); assert.strictEqual(s[2][1], '3.0 GB'); assert.strictEqual(s[2][2], 'highest reading, cap 4.0 GB'); assert.strictEqual(s[3][1], '75%'); assert.strictEqual(s[3][2], 'of the time');
// long ranges are averaged into slots: say so instead of calling them peaks
s = ctx.SS({ ...m, bucket: 1800 });
assert.strictEqual(s[0][2], 'most in any 30-minute slot'); assert.strictEqual(s[2][2], 'highest 30-minute average, cap 4.0 GB'); assert.strictEqual(s[3][2], 'of the 30-minute slots had it awake');
s = ctx.SS({ ...m, bucket: 3600 }); assert.strictEqual(s[0][2], 'most in any 1-hour slot');
s = ctx.SS({ ...m, cpu_peak: false });
assert.strictEqual(s[1][0], 'Average CPU'); assert.strictEqual(s[1][1], '0.73 cores'); assert.strictEqual(s[1][2], 'over this range');                    // (0.2 + 1.5 + 0.5) / 3
s = ctx.SS({ bucket: 60, cpu: [], mem: [], lim: [], players: [], running: [], cpu_peak: false });                    // a server that has been asleep the whole time
assert(s.every((r) => r[1] === '–')); assert.strictEqual(s[2][2], 'highest reading');
s = ctx.SS({ bucket: 60, cpu: [null], mem: [null], lim: [null], players: [null], running: [false] }); assert.strictEqual(s[3][1], '0%'); assert.strictEqual(s[0][1], '–');
// the page uses them
assert(/h\.now \|\| Date\.now\(\)/.test(src));                                                           // the server's clock decides what is 'today'
assert(/id="stats-summary"/.test(src) && /healthChecks\(h, now\)/.test(src) && /class="health-facts"/.test(src));
console.log('PASS: health and stats summaries');
