const assert = require("assert");
const { load } = require("./admin_vm.cjs");
const ctx = load(["admin-shell.js"]);
const { sidebarRows, Shell } = ctx;
const S = (id, phase, extra = {}) => ({ id, name: id, address: id + ".x", status: { phase, state: phase }, pending: [], ...extra });
const servers = [S("alpha", "running", { players: 3 }), S("beta", "asleep"), S("gamma", "running"), S("delta", "missing", { pending: ["(never applied)"] })];

let h = sidebarRows(servers, null, false);
assert(/Running/.test(h));
assert(h.includes('data-id="alpha"') && h.includes('data-id="gamma"'));
assert(!h.includes('data-id="beta"') && !h.includes('data-id="delta"'), "folded group hides its rows");
assert(h.includes("data-fold"));
assert(h.includes("Not running") && />2</.test(h.replace(/\s/g, "")) || h.includes("2"));
assert(h.includes("3 on"), "running row shows players when known");
assert(!/gamma[^]*?on<\/small>/.test(h.split('data-id="gamma"')[1].split("</li>")[0]), "no 'on' when players unknown");

h = sidebarRows(servers, null, true);
assert(h.includes('data-id="beta"') && h.includes('data-id="delta"'));
assert(h.split('data-id="delta"')[1].split("</li>")[0].includes("set up"), "never-applied shows set up");
assert(h.includes('aria-expanded="true"'));

h = sidebarRows(servers, "beta", false);
assert(h.includes('data-id="beta"'), "group opens for the current server");
assert(h.split('data-id="beta"')[0].endsWith('<button ') || /class="[^"]*\bon\b/.test(h.split('data-id="beta"')[1].split(">")[0]) || /\bon\b/.test(h.split('data-id="beta"')[0].split("<button").pop()));

const evil = [S("x", "running", { name: "<b>hi</b>", address: '"><x' })];
h = sidebarRows(evil, null, false);
assert(!h.includes("<b>hi</b>") && h.includes("&lt;b&gt;hi"));
assert(sidebarRows([], null, false).includes("No servers yet"));

// drawer
const cls = new Set();
ctx.document = { body: { classList: { toggle: (c, on) => (on ? cls.add(c) : cls.delete(c)), contains: (c) => cls.has(c) } } };
Shell.drawer(true); assert(cls.has("nav-open"));
Shell.drawer(false); assert(!cls.has("nav-open"));
console.log("PASS: sidebar");
