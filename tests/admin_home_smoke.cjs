const assert = require("assert");
const { load } = require("./admin_vm.cjs");
const ctx = load(["admin-shell.js", "admin-home.js"]);
const { homeSummary, attentionOrder, attentionTarget, filterServers, filterCounts, homeHtml } = ctx;

// ---- summary
const H = (n, up, pl, attn) => ({ servers: Array.from({ length: n }, (_, i) => ({ id: "s" + i })), awake: up, players_online: pl, attention: Array.from({ length: attn }, () => ({})) });
assert.strictEqual(homeSummary(H(21, 2, 4, 3)), "21 servers, 2 running, 4 players on. 3 things want a look.");
assert.strictEqual(homeSummary(H(21, 2, 4, 0)), "21 servers, 2 running, 4 players on.");
assert.strictEqual(homeSummary(H(21, 2, 4, 1)), "21 servers, 2 running, 4 players on. 1 thing wants a look.");
assert.strictEqual(homeSummary(H(1, 1, 1, 0)), "1 server, 1 running, 1 player on.");

// ---- attention order and targets
const A = [{ level: "info", id: 1 }, { level: "warn", id: 2 }, { level: "bad", id: 3 }, { level: "info", id: 4 }, { level: "bad", id: 5 }, { level: "warn", id: 6 }];
assert.deepStrictEqual(attentionOrder(A).map((a) => a.id), [3, 5, 2, 6, 1, 4]);
assert.strictEqual(A[0].id, 1, "input not mutated");
const T = (kind, id = "foundry") => attentionTarget({ kind, server_id: id });
assert.strictEqual(T("health"), "#s/foundry");
assert.strictEqual(T("job"), "#s/foundry");
assert.strictEqual(T("pending"), "#s/foundry/settings");
assert.strictEqual(T("backup"), "#s/foundry/backups");
assert.strictEqual(T("suggestions", null), "#requests");
assert.strictEqual(T("claims", null), "#people");
assert.strictEqual(T("disk", null), "#home");

// ---- filters
const sv = (id, phase, extra = {}) => ({ id, name: id, address: id + ".mc.test", type: "FABRIC", version: "1.21", pack_source: "none", pending: 0,
  status: { phase, state: phase === "running" ? "running" : "exited" }, players: 0, mem_mb: null, limit_mb: null, cpu: null, last_backup: null, health: "ok", ...extra });
const list = [sv("Alpha", "running"), sv("beta", "asleep"), sv("gamma", "stopped"), sv("delta", "missing", { type: "PAPER" })];
assert.deepStrictEqual(filterServers(list, "all", "").map((s) => s.id), ["Alpha", "beta", "gamma", "delta"]);
assert.deepStrictEqual(filterServers(list, "running", "").map((s) => s.id), ["Alpha"]);
assert.deepStrictEqual(filterServers(list, "asleep", "").map((s) => s.id), ["beta"]);
assert.deepStrictEqual(filterServers(list, "off", "").map((s) => s.id), ["gamma", "delta"]);
assert.deepStrictEqual(filterServers(list, "all", "ALPHA").map((s) => s.id), ["Alpha"]);
assert.deepStrictEqual(filterServers(list, "all", "gamma.MC").map((s) => s.id), ["gamma"]);
assert.deepStrictEqual(filterServers(list, "all", "paper").map((s) => s.id), ["delta"]);
assert.deepStrictEqual(filterServers(list, "running", "beta"), []);
assert.deepStrictEqual(JSON.parse(JSON.stringify(filterCounts(list))), { all: 4, running: 1, asleep: 1, off: 2 });

// ---- the page
const home = (servers, over = {}) => ({ servers, attention: [], activity: [], awake: 1, players_online: 2, ram_mb: 0, backup_bytes: 0, removed: 0, ...over });
const view = { user: "dave", filter: "all", query: "", ago: () => "2h ago", cover: () => "<canvas></canvas>", shell: "<!--SHELL-->", removedRow: (r) => `<i>${r.id}</i>`, cores: (v) => String(v) };
let h = homeHtml(home(list.slice(0, 3)), [], view);
assert(!h.includes('id="hm-q"'), "no search at 3 servers");
const eight = Array.from({ length: 8 }, (_, i) => sv("n" + i, "asleep")), nine = [...eight, sv("n8", "asleep")];
assert(!homeHtml(home(eight), [], view).includes('id="hm-q"'), "no search at 8");
assert(homeHtml(home(nine), [], view).includes('id="hm-q"'), "search at 9");
for (const col of ["Server", "Type", "State", "Players", "Memory", "CPU", "Last backup"]) assert(h.includes(`>${col}`), col);
assert(h.includes('href="#s/Alpha/settings"') && h.includes('href="#s/Alpha"'));
assert(!h.includes("Needs a look"), "absent when empty");
assert(h.indexOf("Servers") < h.indexOf("<!--SHELL-->"));
assert(h.includes("Overview") && h.includes("Add server"));

// backups: failed or missing is bad
h = homeHtml(home([sv("Alpha", "running", { last_backup: { created_at: 1, state: "failed" } }), sv("beta", "asleep", { last_backup: { created_at: 1, state: "ok" } }), sv("gamma", "stopped")]), [], view);
const bk = (id) => h.split(`data-row="${id}"`)[1].match(/<td[^>]*data-col="backup">[^]*?<\/td>/)[0];
assert(/bad/.test(bk("Alpha")) && /failed/i.test(bk("Alpha")));
assert(!/bad/.test(bk("beta")) && bk("beta").includes("2h ago"));
assert(/bad/.test(bk("gamma")) && /none/i.test(bk("gamma")));

// pending note, memory text, dash when off
h = homeHtml(home([sv("Alpha", "running", { pending: 2, mem_mb: 9932, limit_mb: 14336, cpu: 1.5, players: 3 }), sv("beta", "asleep")]), [], view);
assert(h.split('data-row="Alpha"')[1].includes("not applied"));
assert(h.includes("9.7 / 14 GB"));
assert(!h.split('data-row="beta"')[1].split("</tr>")[0].includes("GB"));

// needs a look, worst first, with the right hrefs
h = homeHtml(home(list, { attention: [{ level: "info", kind: "pending", server_id: "gamma", text: "G has changes" }, { level: "bad", kind: "backup", server_id: "Alpha", text: "A backup failed" }] }), [], view);
assert(h.includes("Needs a look"));
assert(h.indexOf("A backup failed") < h.indexOf("G has changes"));
assert(h.includes('href="#s/Alpha/backups"') && h.includes('href="#s/gamma/settings"'));

// removed list, activity cap, escaping
h = homeHtml(home(list, { activity: Array.from({ length: 12 }, (_, i) => ({ server: "<s>", action: "did " + i, at: 1, actor: "me" })) }), [{ id: "old" }], view);
assert(h.includes("<i>old</i>") && h.includes("Removed servers"));
assert.strictEqual((h.match(/class="f-when"/g) || []).length, 10, "ten lines; additional pages load separately");
assert(h.includes('id="home-activity"') && h.includes('Last 7 days'));
assert(h.indexOf('id="hm-graphs"') < h.indexOf('id="home-activity"'));
assert(!homeHtml(home([sv("<img>", "running")]), [], view).includes("<img>"));
console.log("PASS: home");
