// loadDetail (code sliced out of app.js): when a full reload may redraw the page (review finding 5).
const fs = require("fs"), vm = require("vm"), assert = require("assert"), path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "mudhut", "static", "app.js"), "utf8").replace(/\r\n/g, "\n");
const a = src.indexOf("async function loadDetail"), b = src.indexOf("// ---- detail ----");
assert(a > 0 && b > a);
const calls = [];
const nodes = {}; const el = (k) => (nodes[k] ||= { hidden: false, dataset: { ready: "1", sid: "s1" } });
const cx = { S: { current: "s1", detail: { id: "s1", settings: { a: 1 } }, tab: "players" }, $: el, api: async () => ({ id: "s1", settings: { a: 2 } }),
  renderDetail: () => calls.push("full"), renderOverviewInPlace: () => calls.push("in-place"), loadFailed() {}, toast() {}, holdsEdits: () => cx.holds };
vm.runInNewContext("let detailSeq = 0;\n" + src.slice(a, b) + "\nglobalThis.load = loadDetail;", cx);
(async () => {
  // a parked settings draft on another tab must not freeze the page after an action there
  cx.holds = false; calls.length = 0; await cx.load(true); assert.deepStrictEqual(calls, ["full"]);
  // an editor with unsaved text (or a form being typed in) is never redrawn over
  cx.holds = true; calls.length = 0; await cx.load(true); assert.deepStrictEqual(calls, ["in-place"]);
  // the quiet refresh never redraws the page
  cx.holds = false; calls.length = 0; await cx.load(false); assert.deepStrictEqual(calls, ["in-place"]);
  console.log("PASS: load detail");
})().catch((e) => { console.error(e); process.exit(1); });
