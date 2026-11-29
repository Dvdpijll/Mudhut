const assert = require("assert");
const { load } = require("./admin_vm.cjs");
const ctx = load(["admin-shell.js"]);
const { Nav, Route } = ctx;

function rig(opts = {}) {
  const st = { cur: { view: "home" }, writes: [], applied: [], drops: 0, dropArgs: [], asks: 0, draft: 0, strict: false, answer: "stay", known: new Set(["a", "b"]) };
  let nav;
  nav = Nav.create({
    current: () => st.cur,
    apply: (r) => { st.applied.push(Route.href(r)); st.cur = r; nav.sync(); },       // every real apply path ends in NAV.sync()
    strict: () => st.strict,
    write: (href, replace) => st.writes.push([href, !!replace]),
    unsaved: () => st.draft,
    ask: async () => { st.asks++; return st.answer; },
    drop: (leaving) => { st.drops++; st.dropArgs.push(leaving); st.draft = 0; },
    known: (id) => st.known.has(id),
  });
  return { st, nav };
}
(async () => {
  let { st, nav } = rig();
  nav.sync(); assert.deepStrictEqual(st.writes, [["#home", false]]);
  nav.sync(); assert.strictEqual(st.writes.length, 1, "unchanged: nothing written");
  st.cur = { view: "server", id: "a", tab: "backups" }; nav.sync();
  assert.deepStrictEqual(st.writes[1], ["#s/a/backups", false]);

  // review finding 1: following a link must add ONE history entry, not two
  let before = st.writes.length;
  await nav.onHashChange("#s/a/console");
  assert.strictEqual(st.writes.length, before, "apply's own sync must not push the address a second time");
  st.cur = { view: "server", id: "a", tab: "backups" }; nav.sync(); before = st.writes.length;
  // our own write coming back as a hashchange does nothing
  st.applied = []; await nav.onHashChange("#s/a/backups"); assert.strictEqual(st.applied.length, 0);
  // Back to a different route applies it
  await nav.onHashChange("#people"); assert.deepStrictEqual(st.applied, ["#people"]);
  // invite routes are ignored
  await nav.onHashChange("#admin-invite=xyz"); assert.strictEqual(st.applied.length, 1);

  // tabs inside one server never ask, even with a draft
  ({ st, nav } = rig()); st.cur = { view: "server", id: "a", tab: "settings", section: "server" }; nav.sync(); st.draft = 2;
  await nav.onHashChange("#s/a/console"); assert.strictEqual(st.asks, 0); assert.deepStrictEqual(st.applied, ["#s/a/console"]);
  // leaving the server asks; stay puts the address back and applies nothing
  st.answer = "stay"; st.applied = []; st.writes = [];
  await nav.onHashChange("#s/b"); assert.strictEqual(st.asks, 1); assert.deepStrictEqual(st.applied, []);
  assert.deepStrictEqual(st.writes, [["#s/a/console", true]]); assert.strictEqual(st.drops, 0);
  // discard drops, then applies
  st.answer = "discard"; await nav.onHashChange("#home");
  assert.strictEqual(st.drops, 1); assert.deepStrictEqual(st.applied, ["#home"]);
  // save: the asker saved it; the route is applied
  ({ st, nav } = rig()); st.cur = { view: "server", id: "a", tab: "overview" }; nav.sync(); st.draft = 1; st.answer = "save";
  await nav.onHashChange("#people"); assert.deepStrictEqual(st.applied, ["#people"]);
  // no draft: no question
  ({ st, nav } = rig()); st.cur = { view: "server", id: "a", tab: "overview" }; nav.sync();
  await nav.onHashChange("#people"); assert.strictEqual(st.asks, 0);

  // a seeded address is not rewritten
  ({ st, nav } = rig()); nav.seed("#s/a/backups"); st.cur = { view: "server", id: "a", tab: "backups" }; nav.sync(); assert.strictEqual(st.writes.length, 0);

  // review finding 2: an editor (Files) holding unsaved text asks on ANY address change, even inside the server
  ({ st, nav } = rig()); st.cur = { view: "server", id: "a", tab: "content", part: "files" }; nav.sync(); st.draft = 1; st.strict = true; st.answer = "stay";
  await nav.onHashChange("#s/a/content"); assert.strictEqual(st.asks, 1); assert.deepStrictEqual(st.applied, []);
  st.answer = "discard"; await nav.onHashChange("#s/a/content"); assert.deepStrictEqual(st.applied, ["#s/a/content"]);
  assert.deepStrictEqual(st.dropArgs, [false], "discarding an in-server move must not drop the settings draft");
  // leaving the server drops everything
  ({ st, nav } = rig()); st.cur = { view: "server", id: "a", tab: "overview" }; nav.sync(); st.draft = 1; st.answer = "discard";
  await nav.onHashChange("#people"); assert.deepStrictEqual(st.dropArgs, [true]);
  // a settings draft alone (not strict) does not ask between tabs
  ({ st, nav } = rig()); st.cur = { view: "server", id: "a", tab: "overview" }; nav.sync(); st.draft = 1;
  await nav.onHashChange("#s/a/settings"); assert.strictEqual(st.asks, 0);

  // review finding 3: a moderator's landing server
  assert.strictEqual(ctx.landingServer([{ id: "x" }, { id: "y" }], "y"), "y");
  assert.strictEqual(ctx.landingServer([{ id: "x" }, { id: "y" }], "gone"), "x", "the open server was taken away: first one they still have");
  assert.strictEqual(ctx.landingServer([{ id: "x" }], null), "x");
  assert.strictEqual(ctx.landingServer([], "gone"), null);

  // unknown server -> Home
  ({ st, nav } = rig()); await nav.onHashChange("#s/ghost/console");
  assert.deepStrictEqual(st.applied, ["#home"]);
  // the open server vanishes -> Home, draft dropped
  ({ st, nav } = rig()); st.cur = { view: "server", id: "a", tab: "settings" }; nav.sync(); st.draft = 3; st.known.delete("a");
  nav.sync(); assert.deepStrictEqual(st.applied, ["#home"]); assert.strictEqual(st.drops, 1);
  console.log("PASS: nav");
})().catch((e) => { console.error(e); process.exit(1); });
