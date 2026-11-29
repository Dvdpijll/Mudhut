const assert = require("assert");
const { load } = require("./admin_vm.cjs");
const ctx = load(["admin-shell.js", "admin-settings.js"]);
const { SERVER_SECTIONS, sectionsFor, Drafts, coerceField, rawOfField, draftBody } = ctx;
const J = (v) => JSON.parse(JSON.stringify(v));

// ---- the sections
assert.deepStrictEqual(J(SERVER_SECTIONS.map((s) => s[0])), ["server", "version", "resources", "gameplay", "rules", "access", "playerpage", "picture", "backups", "schedule", "safety", "compose", "advanced", "remove"]);
const mode = Object.fromEntries(SERVER_SECTIONS.map((s) => [s[0], s[3]]));
for (const k of ["server", "version", "resources", "gameplay", "access", "playerpage", "backups", "advanced"]) assert.strictEqual(mode[k], "draft", k);
for (const k of ["rules", "picture", "schedule", "safety", "remove"]) assert.strictEqual(mode[k], "instant", k);
assert.strictEqual(mode.compose, "view");
assert(SERVER_SECTIONS.every((s) => s.length === 4 && s[1] && s[2]));
assert.strictEqual(SERVER_SECTIONS.find((s) => s[0] === "resources")[1], "Memory and sleep");
assert.strictEqual(SERVER_SECTIONS.find((s) => s[0] === "rules")[1], "Game rules");
assert.strictEqual(SERVER_SECTIONS.find((s) => s[0] === "safety")[1], "Crash guard");

// ---- permissions
const keys = (r) => J(r.map((s) => s[0]));
assert.strictEqual(sectionsFor(() => true, false).length, 14, "an admin gets all");
const only = (...g) => (p) => !p || g.includes(p);
assert.deepStrictEqual(keys(sectionsFor(only("settings"), true)), ["server", "version", "resources", "gameplay", "rules", "access", "playerpage", "picture", "backups", "safety", "advanced"]);
assert.deepStrictEqual(keys(sectionsFor(only("schedule"), true)), ["schedule"]);
assert.deepStrictEqual(keys(sectionsFor(only("advanced"), true)), ["compose"]);
assert.strictEqual(keys(sectionsFor(only("settings", "schedule", "advanced"), true)).includes("remove"), false, "a moderator never gets remove");
assert.deepStrictEqual(keys(sectionsFor(only(), true)), []);

// ---- coercion (what readForm did inline)
const F = (type, key = "k") => ({ key, type });
assert.strictEqual(coerceField(F("bool"), true), true); assert.strictEqual(coerceField(F("bool"), false), false);
assert.strictEqual(coerceField(F("number"), ""), null); assert.strictEqual(coerceField(F("number"), "4.5"), 4.5);
assert.deepStrictEqual(J(coerceField(F("csv"), "A, b ,, C")), ["a", "b", "c"]);
assert.deepStrictEqual(J(coerceField(F("env"), "A=1\n B = two=2 \n\n")), { A: "1", B: "two=2" });
assert.throws(() => coerceField(F("env"), "A=1\nnonsense"), /Extra environment: "nonsense" needs KEY=value/);
assert.throws(() => coerceField(F("env"), "=x"), /needs KEY=value/);
assert.strictEqual(coerceField(F("text"), "hi"), "hi"); assert.strictEqual(coerceField(F("select"), "FABRIC"), "FABRIC");
assert.strictEqual(rawOfField(F("bool"), 1), true); assert.strictEqual(rawOfField(F("bool"), undefined), false);
assert.strictEqual(rawOfField(F("csv"), ["a", "b"]), "a, b"); assert.strictEqual(rawOfField(F("csv"), null), "");
assert.strictEqual(rawOfField(F("env"), { A: 1, B: "x" }), "A=1\nB=x"); assert.strictEqual(rawOfField(F("env"), null), "");
assert.strictEqual(rawOfField(F("number"), 4), "4"); assert.strictEqual(rawOfField(F("number"), null), ""); assert.strictEqual(rawOfField(F("text"), undefined), "");

// ---- drafts
Drafts.clearAll();
Drafts.edit("s1", "name", "New", "Old"); Drafts.edit("s1", "pvp", false, true); Drafts.edit("s2", "name", "Other", "Old");
assert.strictEqual(Drafts.count("s1"), 2); assert.strictEqual(Drafts.count("s2"), 1); assert.strictEqual(Drafts.count("nope"), 0);
assert.deepStrictEqual(J(Drafts.keys("s1")).sort(), ["name", "pvp"]);
assert.strictEqual(Drafts.raw("s1", "name"), "New"); assert.strictEqual(Drafts.raw("s1", "pvp"), false); assert.strictEqual(Drafts.raw("s1", "zzz"), undefined);
Drafts.edit("s1", "name", "Old", "Old");
assert.strictEqual(Drafts.count("s1"), 1, "editing back to the saved value removes the key");
assert.strictEqual(Drafts.raw("s1", "name"), undefined);
Drafts.clear("s1"); assert.strictEqual(Drafts.count("s1"), 0); assert.strictEqual(Drafts.count("s2"), 1, "per server");
Drafts.clearAll(); assert.strictEqual(Drafts.count("s2"), 0);

// ---- draftBody
const FL = [F("text", "name"), F("number", "memory_gb"), F("bool", "pvp"), F("csv", "old_addresses"), F("env", "extra_env"), F("select", "type")];
const saved = { name: "Old", memory_gb: 4, pvp: true, old_addresses: [], extra_env: {}, type: "FABRIC", untouched: "keep" };
Drafts.edit("s", "memory_gb", "8", "4"); Drafts.edit("s", "pvp", false, true);
let body = draftBody({ ...saved, name: "Changed on the server", pvp: true }, "s", FL, []);
assert.strictEqual(body.name, "Changed on the server", "unedited field takes the new saved value");
assert.strictEqual(body.memory_gb, 8, "edited field keeps the draft, coerced"); assert.strictEqual(body.pvp, false);
assert.strictEqual(body.untouched, "keep");
body = draftBody(saved, "s", FL, ["memory_gb"]); assert.strictEqual(body.memory_gb, 4, "a blocked key stays as saved");
Drafts.edit("s", "extra_env", "nonsense", "");
assert.throws(() => draftBody(saved, "s", FL, []), /needs KEY=value/);
Drafts.edit("s", "extra_env", "A=1\nB=2", ""); Drafts.edit("s", "old_addresses", "Old1, old2", "");
body = draftBody(saved, "s", FL, []);
assert.deepStrictEqual(J(body.extra_env), { A: "1", B: "2" }); assert.deepStrictEqual(J(body.old_addresses), ["old1", "old2"]);
assert.strictEqual(draftBody(saved, "nobody", FL, []).name, "Old", "no draft: exactly the saved settings");
assert.notStrictEqual(draftBody(saved, "nobody", FL, []), saved, "never the saved object itself");
Drafts.clearAll();
console.log("PASS: settings");
