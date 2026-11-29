const assert = require("assert");
const fs = require("fs"), path = require("path");
const { load } = require("./admin_vm.cjs");
const ctx = load(["admin-shell.js"]);
const { tabHints, tabsHtml, contentCards, contentGridHtml } = ctx;
const NOW = 1_800_000_000;
const D = (over = {}) => ({ status: { state: "running" }, players: { online: 2, max: 10, players: [] }, whitelist: [1, 2, 3], warnings: 2,
  last_backup_at: NOW - 7200, settings: { pack_source: "none" }, ...over });
const J = (v) => JSON.parse(JSON.stringify(v));

assert.deepStrictEqual(J(tabHints(D(), { health: "warn" }, 0, NOW)), { overview: "2 warnings", console: "live", players: "2 on, 3 allowed", backups: "2 h ago" });
assert.strictEqual(tabHints(D({ warnings: 1 }), { health: "bad" }, 0, NOW).overview, "1 warning");
assert.strictEqual(tabHints(D(), { health: "ok" }, 0, NOW).overview, undefined, "no warnings hint when healthy");
assert.strictEqual(tabHints(D({ warnings: undefined }), { health: "warn" }, 0, NOW).overview, undefined, "count unknown");
assert.strictEqual(tabHints(D({ status: { state: "exited" } }), {}, 0, NOW).console, undefined);
assert.strictEqual(tabHints(D({ players: { online: null } }), {}, 0, NOW).players, undefined);
assert.strictEqual(tabHints(D({ last_backup_at: undefined }), {}, 0, NOW).backups, undefined);
assert.strictEqual(tabHints(D(), {}, 3, NOW).settings, "3 not saved");
assert.strictEqual(tabHints(D(), {}, 0, NOW).settings, undefined);
assert.strictEqual(tabHints(D({ settings: { pack_source: "modrinth" }, mod_count: 40, mod_updates: 2 }), {}, 0, NOW).content, "40 mods, 2 updates");
assert.strictEqual(tabHints(D({ settings: { pack_source: "modrinth" }, mod_count: 1, mod_updates: 0 }), {}, 0, NOW).content, "1 mod");
assert.strictEqual(tabHints(D({ settings: { pack_source: "modrinth" } }), {}, 0, NOW).content, undefined, "unknown count");
assert.strictEqual(tabHints(D({ mod_count: 40 }), {}, 0, NOW).content, undefined, "no pack");
assert.strictEqual(tabHints({}, {}, 0, NOW).console, undefined);

const all = ["overview", "console", "players", "backups", "content", "settings"];
let h = tabsHtml("fnd", "backups", { overview: "<2 warnings>" }, all);
assert.strictEqual((h.match(/<a /g) || []).length, 6);
assert(!h.includes("subtabs") && !h.includes("<button"));
assert(h.includes('href="#s/fnd"') && h.includes('href="#s/fnd/backups"') && h.includes('href="#s/fnd/settings"'));
assert(/class="[^"]*\bon\b[^"]*"[^>]*>[^]*?Backups/.test(h.split("<a ").find((x) => x.includes("/backups"))), "open tab is marked");
assert(h.includes("&lt;2 warnings>") || h.includes("&lt;2 warnings&gt;"), "hint escaped");
assert(h.includes('aria-current="page"'));
h = tabsHtml("a b", "overview", {}, ["overview", "players"]);
assert.strictEqual((h.match(/<a /g) || []).length, 2); assert(h.includes("#s/a%20b/players"));

// the 10 s refresh must redraw the stat cards only
const src = fs.readFileSync(path.join(__dirname, "..", "mudhut", "static", "app.js"), "utf8").replace(/\r\n/g, "\n");
const a = src.indexOf("function renderOverviewInPlace()"), b = src.indexOf("\nfunction renderPower");
assert(a > 0 && b > a);
const calls = [];
const vm = require("vm");
const cx = { S: { tab: "overview", current: "x" }, TOP_OF: ctx.TOP_OF, $: (s) => ({ sel: s }), renderPower() { calls.push("power"); }, renderInterrupted() {}, renderPending() {}, renderHealthNote() {}, renderTabHints() { calls.push("hints"); },
  tabOverview: (h) => calls.push("overview:" + (h && h.sel)), tabHealth: () => calls.push("HEALTH"), tabStats: () => calls.push("STATS"), tabHistory: () => calls.push("HISTORY"), tabConsole: () => calls.push("CONSOLE") };
vm.runInNewContext(src.slice(a, b) + "\nglobalThis.go = renderOverviewInPlace;", cx);
cx.go();
assert(calls.includes("overview:#ov-cards"), calls.join());
assert(!calls.some((c) => ["HEALTH", "STATS", "HISTORY"].includes(c)), "refresh must not touch Health, graphs or history: " + calls.join());
calls.length = 0; cx.S.tab = "health"; cx.go(); assert(calls.includes("overview:#ov-cards") && !calls.includes("HEALTH"));
calls.length = 0; cx.S.tab = "console"; cx.go(); assert(!calls.some((c) => c.startsWith("overview")), "other tabs are left alone");

// ---- Content cards
const parts = (cards) => JSON.parse(JSON.stringify(cards.map((c) => c.part)));
const det = (type = "FABRIC", pack = "none") => ({ id: "fnd", settings: { type, pack_source: pack, pack_label: "" } });
const yes = () => true;
assert.deepStrictEqual(parts(contentCards(det(), yes)), ["pack", "updates", "world", "map", "files"]);
assert.strictEqual(contentCards(det(), yes)[0].title, "Modpack");
assert.strictEqual(contentCards(det("CUSTOM"), yes)[0].title, "Server pack");
assert.deepStrictEqual(parts(contentCards(det("CUSTOM"), yes)), ["pack", "updates", "world", "files"], "no live map for a custom server");
const only = (...granted) => (perm) => !perm || granted.includes(perm);
assert.deepStrictEqual(parts(contentCards(det(), only("world"))), ["world", "map"]);
assert.deepStrictEqual(parts(contentCards(det(), only("versions_packs"))), ["pack", "updates"]);
assert.deepStrictEqual(parts(contentCards(det(), only("files"))), ["files"]);
assert.deepStrictEqual(parts(contentCards(det(), only())), []);
assert(contentCards(det("FABRIC", "modrinth"), yes)[0].line.length > 0 && contentCards(det(), yes).every((c) => c.line));
const grid = contentGridHtml("a b", contentCards(det(), yes));
assert.strictEqual((grid.match(/>Open</g) || []).length, 5);
assert(grid.includes('href="#s/a%20b/content/pack"') && grid.includes('href="#s/a%20b/content/files"'));
assert(contentGridHtml("x", []).includes("Nothing here"));
console.log("PASS: tabs");
