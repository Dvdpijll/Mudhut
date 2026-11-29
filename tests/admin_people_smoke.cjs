// People page (AccessUI.mount without a server): pick a person or a server, switch access on the right.
const fs = require("fs"), vm = require("vm"), assert = require("assert"), path = require("path");
const app = fs.readFileSync(path.join(__dirname, "..", "mudhut", "static", "app.js"), "utf8");
const src = fs.readFileSync(path.join(__dirname, "..", "mudhut", "static", "access-ui.js"), "utf8");
const esc = app.split("\n").find((l) => l.startsWith("const esc ="));

const els = {};
const el = (k) => (els[k] ||= { innerHTML: "", outerHTML: "", value: "", scrollTop: 0, classList: { toggle() {} }, setAttribute() {}, querySelectorAll: () => [], querySelector: () => null, focus() {}, setSelectionRange() {} });
const calls = [], confirms = [];
const mk = (o) => ({ id: 1, name: "Alex", mc_name: "AlexMC", proven: true, assigned_to: [], op_on: [], manager_on: [], access_states: {}, ...o });
const players = [mk({ id: 1, name: "<b>Alex</b>", assigned_to: ["one"], access_states: { one: "active" } }), mk({ id: 2, name: "Bea", mc_name: "", disabled: true })];
const servers = [{ id: "one", name: "One", type: "FABRIC", version: "1.21.1", pack_source: "none" }, { id: "two", name: "Two", type: "VANILLA", version: "LATEST", pack_source: "modrinth", pack_label: "Big pack" }];
const cx = { icon: () => "", playerFace: () => "", lastSeen: () => "", toast() {}, confirm: (q) => (confirms.push(q), true), matchMedia: () => ({ matches: true }),
  api: async (m, p, b) => { calls.push([m, p, b]); }, dlg: {}, select() {}, $: (sel, r) => el(sel) };
vm.runInNewContext(esc + "\n" + src + "\nglobalThis.ui = AccessUI;", cx);

const root = { innerHTML: "", querySelector: (s) => el(s), querySelectorAll: () => [] };
cx.ui.mount(root, { players, servers, reload: async () => ({ players }), openPerson() {}, addPerson() {} });

assert(root.innerHTML.includes("By person") && root.innerHTML.includes("By server"), "both arrangements are offered");
assert(root.innerHTML.includes("2 people · 2 servers"), "the summary counts people and servers");
const list = el(".ax-list ul").innerHTML;
assert(list.includes("&lt;b&gt;Alex") && !list.includes("<b>Alex"), "names are escaped in the list");
assert(list.includes("Off") && list.includes("No Minecraft name"), "a switched-off account and a missing name say so");
const pane = el(".ax-pane").innerHTML;                       // the first person is already open on a wide screen
assert(pane.includes("can join 1 of 2"), "the open person's count");
assert(/role="switch" aria-checked="true"[^>]*data-key="1:one"|data-key="1:one"[^>]*aria-checked="true"/.test(pane.replace(/\n\s*/g, " ")), "their server is switched on");
assert(pane.includes("Big pack") && pane.includes("Fabric 1.21.1"), "each server says what it runs");
assert(pane.includes("Give all shown") && pane.includes("Remove all shown"), "bulk buttons");
assert(!pane.includes("Same servers as…"), "nobody else has a server to copy yet");
const adminTwo = pane.match(/<button[^>]*data-ax="op" data-key="1:two"[^>]*>/); assert(adminTwo && adminTwo[0].includes("disabled"), "Admin on a server they cannot join is shown, and held off");

// the old matrix is gone from this page, but a server's own Players tab still has its list
assert(!root.innerHTML.includes("au-matrix"), "no matrix on the People page");

// a server's own Players tab: a table of who is allowed here, ticks that save straight away
cx.ago = () => "3 h";
const rows = (x) => el("[data-sp-body]").innerHTML.replace(/\s+/g, " ");
const online = mk({ id: 3, name: "Cy", mc_name: "CyMC", assigned_to: ["one"], op_on: ["one"], access_states: { one: "active" }, online_on: ["one"] });
const waiting = mk({ id: 4, name: "Di", mc_name: "DiMC", assigned_to: ["one"], proven: false, access_states: { one: "waiting for first join" }, claim_expires: Date.now() / 1000 + 5 * 86400 });
const here = [players[0], players[1], online, waiting];
const one = { innerHTML: "", querySelector: (s) => el(s), querySelectorAll: () => [] };
cx.ui.mount(one, { sid: "one", players: here, servers: [servers[0]], last_on: { alexmc: Date.now() / 1000 - 3 * 3600 }, reload: async () => ({ players: here }), openPerson() {}, addPerson() {} });
assert(one.innerHTML.includes("Allowed on One") && one.innerHTML.includes("3 of 4 people can join"), "header counts who is allowed");
assert(one.innerHTML.includes("1 waiting for a first join"), "waiting people are counted");
assert(el("[data-sp-count]").textContent === "3 of 3 allowed" || el("[data-sp-count]").textContent.includes("allowed"), "result count");
let r = rows();
assert(r.includes("&lt;b&gt;Alex") && !r.includes("<b>Alex"), "names are escaped");
assert(!r.includes('data-player-row="2"'), "someone without access is not in the table");
assert(/data-sp="whitelist" data-pid="1" checked/.test(r), "allowed ticked");
assert(r.includes("3 h ago"), "last on, from the server's own record");
assert(r.includes("on now") && r.includes('data-kick="3"'), "Kick appears for someone playing here");
assert(!r.includes('data-kick="1"'), "no Kick for someone who is not on");
assert(/data-sp="op" data-pid="3" checked/.test(r), "an admin is ticked");
assert(/data-sp="op" data-pid="4" [^>]*disabled/.test(r) && r.includes("Reopen claim"), "Admin is held until the name is proved, and the claim can be reopened");
assert(one.innerHTML.includes("Allow someone") && !one.innerHTML.includes("au-matrix\""), "the Allow someone button");
console.log("PASS: people page and server players tab");
