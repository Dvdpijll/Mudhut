// applyRoute (code sliced out of app.js): what an address turns into for an admin and a moderator.
const fs = require("fs"), vm = require("vm"), assert = require("assert"), path = require("path");
const { load } = require("./admin_vm.cjs");
const shell = load(["admin-shell.js"]);
const src = fs.readFileSync(path.join(__dirname, "..", "mudhut", "static", "app.js"), "utf8").replace(/\r\n/g, "\n");
const a = src.indexOf("// What a moderator may open"), b = src.indexOf("async function askLeaveAndSave");
assert(a > 0 && b > a, "applyRoute not found");
const calls = [];
const cx = {
  S: { current: null, detail: null, servers: [{ id: "x" }, { id: "y" }], tab: "overview" }, isMod: () => false, can: () => true,
  MOD_TABS: { overview: "", health: "", stats: "", console: "", history: "", backups: "", settings: "settings", people: "people", pack: "versions_packs", updates: "versions_packs", world: "world", map: "world", files: "files", compose: "advanced", tasks: "schedule" },
  SECTION_PERM: shell.SECTION_PERM, Route: shell.Route, $: () => ({ dataset: {} }), renderDetail: () => calls.push("renderDetail"),
  select: (id, key) => calls.push(`select ${id} ${key}`), showHome: () => calls.push("home"), showPlayers: () => calls.push("people"),
  showSuggestions: () => calls.push("requests"), showContainers: () => calls.push("containers"), openSettingsDialog: (s) => calls.push("settings " + s),
};
vm.runInNewContext(src.slice(a, b) + "\nglobalThis.go = (h) => applyRoute(Route.parse(h));", cx);
const run = (h) => { calls.length = 0; cx.S.current = null; cx.S.detail = null; cx.go(h); return calls.join("|"); };

assert.strictEqual(run("#s/x/console"), "select x console");
// review finding 4: an admin who types an unknown Content part or Settings section lands on the first real one
assert.strictEqual(run("#s/x/content/zzz"), "select x pack");
assert.strictEqual(run("#s/x/settings/zzz"), "select x settings");
assert.strictEqual(cx.S.settingsSec, "server");
assert.strictEqual(run("#s/x/content/world"), "select x world");
// an unknown server is Home, for everyone
assert.strictEqual(run("#s/ghost"), "home");
cx.isMod = () => true; cx.can = (p) => !p || p === "world";
assert.strictEqual(run("#s/ghost"), "home", "a moderator typing a server that is not theirs");
assert.strictEqual(run("#s/x/settings"), "select x console".replace("console", "overview"), "no settings permission: the first tab they may open");
assert.strictEqual(run("#s/x/content/pack"), "select x world");
assert.strictEqual(run("#people"), "home");
console.log("PASS: apply route");
