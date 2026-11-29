// Runs named mudhut/static files in one vm context, the way the browser would, with esc/icon stubs.
const fs = require("fs"), vm = require("vm"), path = require("path");
const STATIC = path.join(__dirname, "..", "mudhut", "static");
function load(files, globals = {}) {
  const ctx = {
    esc: (v) => String(v ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"),
    icon: (n) => `<i class="ico-${n}"></i>`,
    console, setTimeout, clearTimeout, Promise, ...globals,
  };
  vm.createContext(ctx);
  for (const f of files) {
    // top-level const/let are not properties of the context: export them by name
    const src = fs.readFileSync(path.join(STATIC, f), "utf8");
    const names = [...src.matchAll(/^(?:const|let|class|function|async function)\s+([A-Za-z_]\w*)/gm)].map((m) => m[1]);
    vm.runInContext(src + "\n;" + names.map((n) => `this.${n}=${n};`).join(""), ctx, { filename: f });
  }
  return ctx;
}
module.exports = { load };
