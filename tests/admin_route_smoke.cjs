const assert = require("assert");
const { load } = require("./admin_vm.cjs");
const ctx0 = load(["admin-shell.js"]);
const { Route, TOP_OF } = ctx0;
const P = (h) => JSON.parse(JSON.stringify(Route.parse(h)));

assert.deepStrictEqual(P(""), { view: "home" });
assert.deepStrictEqual(P("#home"), { view: "home" });
assert.deepStrictEqual(P("#s/foundry"), { view: "server", id: "foundry", tab: "overview" });
assert.deepStrictEqual(P("#s/foundry/backups"), { view: "server", id: "foundry", tab: "backups" });
assert.deepStrictEqual(P("#s/foundry/content/pack"), { view: "server", id: "foundry", tab: "content", part: "pack" });
assert.deepStrictEqual(P("#s/foundry/settings/gameplay"), { view: "server", id: "foundry", tab: "settings", section: "gameplay" });
assert.deepStrictEqual(P("#people"), { view: "people" });
assert.deepStrictEqual(P("#requests"), { view: "requests" });
assert.deepStrictEqual(P("#containers"), { view: "containers" });
assert.deepStrictEqual(P("#settings/alerts"), { view: "settings", section: "alerts" });
assert.deepStrictEqual(P("#suggestions"), { view: "requests" });
assert.strictEqual(P("#admin-invite=abc").view, "invite");
assert.deepStrictEqual(P("#s/my%20srv/console"), { view: "server", id: "my srv", tab: "console" });
assert.deepStrictEqual(P("#s/foundry/nonsense"), { view: "server", id: "foundry", tab: "overview" });
assert.strictEqual(P("#wat").view, "home");

for (const h of ["#home", "#s/foundry", "#s/foundry/backups", "#s/foundry/content/pack", "#s/foundry/settings/gameplay",
  "#people", "#requests", "#containers", "#settings/alerts", "#s/foundry/console", "#s/foundry/content", "#s/foundry/settings"]) {
  assert.strictEqual(Route.href(Route.parse(h)), h, h);
}
assert.strictEqual(Route.href(Route.parse("")), "#home");
assert.strictEqual(Route.href({ view: "server", id: "a b/c", tab: "overview" }), "#s/a%20b%2Fc");

// the key table, both ways
const K = (k, s) => JSON.parse(JSON.stringify(Route.ofKey("x", k, s)));
for (const k of ["overview", "health", "stats", "history"]) assert.deepStrictEqual(K(k), { view: "server", id: "x", tab: "overview" }, k);
assert.deepStrictEqual(K("content"), { view: "server", id: "x", tab: "content" });
assert.deepStrictEqual(K("console"), { view: "server", id: "x", tab: "console" });
assert.deepStrictEqual(K("people"), { view: "server", id: "x", tab: "players" });
assert.deepStrictEqual(K("backups"), { view: "server", id: "x", tab: "backups" });
for (const k of ["pack", "updates", "world", "map", "files"]) assert.deepStrictEqual(K(k), { view: "server", id: "x", tab: "content", part: k }, k);
assert.deepStrictEqual(K("settings"), { view: "server", id: "x", tab: "settings" });
assert.deepStrictEqual(K("settings", "gameplay"), { view: "server", id: "x", tab: "settings", section: "gameplay" });
assert.deepStrictEqual(K("tasks"), { view: "server", id: "x", tab: "settings", section: "schedule" });
assert.deepStrictEqual(K("compose"), { view: "server", id: "x", tab: "settings", section: "compose" });
const key = (h) => Route.keyOf(Route.parse(h));
assert.strictEqual(key("#s/x"), "overview");
assert.strictEqual(key("#s/x/players"), "people");
assert.strictEqual(key("#s/x/content/map"), "map");
assert.strictEqual(key("#s/x/content"), "content");
assert.strictEqual(key("#s/x/settings/schedule"), "tasks");
assert.strictEqual(key("#s/x/settings/compose"), "compose");
assert.strictEqual(key("#s/x/settings/gameplay"), "settings");
assert.strictEqual(key("#s/x/settings"), "settings");
for (const [k, t] of Object.entries({ health: "overview", stats: "overview", history: "overview", console: "console", people: "players", backups: "backups",
  pack: "content", updates: "content", world: "content", map: "content", files: "content", settings: "settings", tasks: "settings", compose: "settings", overview: "overview" }))
  assert.strictEqual(TOP_OF[k], t, k);

// allowed(): a moderator with only some permissions
const al = (h, tabs, sections) => Route.href(Route.allowed(Route.parse(h), { tabs: new Set(tabs), sections: new Set(sections) }));
const base = ["overview", "health", "stats", "console", "history", "backups"];
assert.strictEqual(al("#s/x/settings/gameplay", base, []), "#s/x");                                    // no settings at all
assert.strictEqual(al("#s/x/players", base, []), "#s/x");
assert.strictEqual(al("#s/x/content/world", [...base, "pack"], []), "#s/x/content/pack");              // part forbidden -> first allowed part
assert.strictEqual(al("#s/x/content/world", base, []), "#s/x");                                         // no content at all
assert.strictEqual(al("#s/x/settings/compose", [...base, "settings"], ["server", "gameplay"]), "#s/x/settings/server");
assert.strictEqual(al("#s/x/settings/gameplay", [...base, "settings"], ["server", "gameplay"]), "#s/x/settings/gameplay");
assert.strictEqual(al("#s/x/console", base, []), "#s/x/console");
assert.strictEqual(al("#people", base, []), "#people");
assert.strictEqual(ctx0.SECTION_PERM.remove, null);
assert.strictEqual(ctx0.SECTION_PERM.compose, "advanced");
console.log("PASS: routes");
