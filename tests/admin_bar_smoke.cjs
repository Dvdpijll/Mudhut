const assert = require("assert");
const { load } = require("./admin_vm.cjs");
const ctx = load(["admin-shell.js"]);
const { saveState, saveAreaHtml, saveAndApply, Bar } = ctx;
const J = (v) => JSON.parse(JSON.stringify(v));
const Q = { who: "dave", quiet_minutes: 15, quiet_seconds: 120 };

// ---- state priority: draft, then queued, then pending, then nothing
assert.deepStrictEqual(J(saveState(2, { pending: ["a"], apply_queue: Q })), { kind: "draft", count: 2 });
assert.deepStrictEqual(J(saveState(0, { pending: ["a", "b"], apply_queue: Q })), { kind: "queued", count: 2 });
assert.deepStrictEqual(J(saveState(0, { pending: ["a"] })), { kind: "pending", count: 1 });
assert.deepStrictEqual(J(saveState(0, { pending: [] })), { kind: "none", count: 0 });
assert.deepStrictEqual(J(saveState(0, {})), { kind: "none", count: 0 });
assert.strictEqual(saveState(0, { pending: ["(never applied)"] }).kind, "none", "never applied is not 'N saved'");
assert.strictEqual(saveState(0, { pending: ["(never applied)"], apply_queue: Q }).kind, "none");
assert.strictEqual(saveState(1, { pending: ["(never applied)"] }).kind, "draft");

// ---- what each state draws
const label = (k) => (k === "memory_gb" ? "Memory (GB)" : k);
let h = saveAreaHtml({ kind: "draft", count: 3 }, { pending: [] }, { label });
assert(h.includes("3 changes not saved") && h.includes("Discard") && h.includes(">Save<") && h.includes("Save and apply"), h);
assert(saveAreaHtml({ kind: "draft", count: 1 }, { pending: [] }, { label }).includes("1 change not saved"));
assert.strictEqual(saveAreaHtml({ kind: "draft", count: 3 }, { pending: [] }, { label, canSave: false }), "", "a moderator without settings has no save area");
h = saveAreaHtml({ kind: "pending", count: 2 }, { pending: ["memory_gb", "<b>x"] }, { label });
assert(h.includes("2 saved, not applied") && h.includes("Apply") && h.includes("Apply when empty") && h.includes("Test first"));
assert(h.includes("Memory (GB)") && h.includes("&lt;b&gt;x") && !h.includes("<b>x"), "changed field names on hover, escaped");
assert(!h.includes("Discard"));
h = saveAreaHtml({ kind: "queued", count: 2 }, { pending: ["a", "b"], apply_queue: Q }, { label });
assert(h.includes("2 changes queued") && h.includes("will apply when empty") && h.includes("Apply now") && h.includes("Cancel queue"));
assert(h.includes("Empty for 2 of 15 minutes"), "the queue status line");
assert(!h.includes("Test first"));
assert.strictEqual(saveAreaHtml({ kind: "none", count: 0 }, { pending: [] }, { label }), "");
// the buttons keep the ids the handlers use
h = saveAreaHtml({ kind: "pending", count: 1 }, { pending: ["a"] }, { label });
for (const id of ["apply-btn", "queue-btn", "test-btn"]) assert(h.includes(`id="${id}"`), id);
h = saveAreaHtml({ kind: "queued", count: 1 }, { pending: ["a"], apply_queue: Q }, { label });
for (const id of ["apply-btn", "unqueue-btn"]) assert(h.includes(`id="${id}"`), id);
h = saveAreaHtml({ kind: "draft", count: 1 }, { pending: [] }, { label });
for (const id of ["bar-discard", "bar-save", "bar-saveapply"]) assert(h.includes(`id="${id}"`), id);

// ---- save and apply
(async () => {
  const log = [];
  const make = (over = {}) => ({ save: async () => { log.push("save"); return true; }, apply: async () => { log.push("apply"); return true; }, showError: (e) => log.push("error:" + (e.message || e)), ...over });
  let ok = await saveAndApply(make()); assert.strictEqual(ok, true); assert.deepStrictEqual(log, ["save", "apply"]);
  log.length = 0; ok = await saveAndApply(make({ save: async () => { log.push("save"); return false; } }));
  assert.strictEqual(ok, false); assert.deepStrictEqual(log, ["save"], "Apply must not run when Save failed");
  log.length = 0; ok = await saveAndApply(make({ save: async () => { throw new Error("nope"); } }));
  assert.strictEqual(ok, false); assert.deepStrictEqual(log, ["error:nope"]);
  // Save worked, Apply refused: the draft is already cleared (by save), the error is shown, the result is false
  let draft = 2;
  log.length = 0; ok = await saveAndApply(make({ save: async () => { draft = 0; log.push("save"); return true; }, apply: async () => { throw new Error("A job is running (409)"); } }));
  assert.strictEqual(ok, false); assert.strictEqual(draft, 0); assert.deepStrictEqual(log, ["save", "error:A job is running (409)"]);
  log.length = 0; ok = await saveAndApply(make({ apply: async () => false }));
  assert.strictEqual(ok, false); assert.deepStrictEqual(log, ["save"], "a declined or refused Apply is false without a second error");

  // ---- the bar only redraws when its HTML changes
  let writes = 0, html = "";
  const el = { isConnected: true, get innerHTML() { return html; }, set innerHTML(v) { writes++; html = v; } };
  assert.strictEqual(Bar.draw("<b>x</b>", el), true); assert.strictEqual(Bar.draw("<b>x</b>", el), false); assert.strictEqual(Bar.draw("<b>x</b>", el), false);
  assert.strictEqual(writes, 1);
  assert.strictEqual(Bar.draw("<b>y</b>", el), true); assert.strictEqual(writes, 2);
  assert.strictEqual(Bar.draw("<b>y</b>", null), false);
  // a replaced element starts fresh
  const el2 = { isConnected: true, innerHTML: "" }; assert.strictEqual(Bar.draw("<b>y</b>", el2), true);
  console.log("PASS: bar");
})().catch((e) => { console.error(e); process.exit(1); });
