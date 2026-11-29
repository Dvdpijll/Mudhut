"use strict";
// Quick build: the simple way to pre-generate a world. Pick a size, tick the dimensions, press one
// button. It uses the same plan endpoints as the advanced editor underneath, which stays available.
const WorldQuick = (() => {
  let timer;
  const STATE_TEXT = { ready: "Ready", draft: "Not started", running: "Building" };   // the plan states the server reports
  const SIZES = {
    small:  {label: "Small",  note: "Quick. Fine for a few friends.",           overworld: 1000, nether: 500,  end: 250,  other: 250},
    medium: {label: "Medium", note: "A good all-round size.",                    overworld: 2000, nether: 1000, end: 500,  other: 500},
    large:  {label: "Large",  note: "Roomy. Takes much longer to build.",        overworld: 4000, nether: 2000, end: 1000, other: 1000},
    huge:   {label: "Huge",   note: "Enormous. Meant for growing a world over time.", overworld: 8000, nether: 4000, end: 2000, other: 2000},
  };
  // A size typed for one dimension wins over the preset until a preset is picked again.
  const custom = {};
  const hours = (s) => s == null ? "" : s < 60 ? "under a minute" : s < 3600 ? `about ${Math.round(s / 60)} min` : `about ${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min`;
  const kindOf = (dim) => dim === "minecraft:overworld" ? "overworld" : dim === "minecraft:the_nether" ? "nether" : dim === "minecraft:the_end" ? "end" : "other";
  const title = (s) => s.replace(/[_/.-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()).trim();
  const friendly = (dim) => {
    if (dim === "minecraft:overworld") return "Overworld";
    if (dim === "minecraft:the_nether") return "The Nether";
    if (dim === "minecraft:the_end") return "The End";
    const [ns, ...rest] = dim.split(":");
    return rest.length ? `${title(rest.join(":"))} (${title(ns)})` : title(dim);
  };
  const blocks = (n) => Number(n).toLocaleString();
  let chosen = "medium";

  async function mount(root, sid, built) {
    clearTimeout(timer);
    let data;
    try { data = await api("GET", `/api/servers/${sid}/world/plan`); }
    catch (e) { root.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
    if (!root.isConnected) return;
    const p = data.plan, active = p.state === "running";
    const found = data.discovery.dimensions.filter((d) => d.confirmed);
    const builtBy = Object.fromEntries((built || []).map((a) => [a.dimension, a]));
    const size = SIZES[chosen];
    const want = (dim) => custom[dim] || size[kindOf(dim)];
    const rows = found.map((d) => {
      const have = builtBy[d.dimension]?.radius || 0, prog = p.progress[d.dimension] || {};
      const running = active && prog.state === "running";
      const done = have >= want(d.dimension);
      const used = builtBy[d.dimension]?.percentage;
      const state = running ? {cls: "warn", text: `Building… ${prog.percent || 0}%`}
        : active && p.targets.some((t) => t.dimension === d.dimension) && prog.state !== "done" ? {cls: "", text: "Waiting in line"}
        : done ? {cls: "keep", text: `Built to ${blocks(have)}`}
        : have ? {cls: "warn", text: `Built to ${blocks(have)}, needs ${blocks(want(d.dimension))}`}
        : {cls: "", text: "Not built yet"};
      return {d, have, done, state, used};
    });
    const todo = rows.filter((r) => !r.done);
    root.innerHTML = `<section class="card wq-card">
      <h2>Build your world</h2>
      <p class="muted">Builds the land ahead of time so exploring doesn't make the server lag. Pick a size, choose what to build, press the button. The server needs to be empty: Mudhut backs up first, restarts it with extra memory while it works, then puts it back to normal.</p>
      <div class="wq-sizes" role="radiogroup" aria-label="World size">${Object.entries(SIZES).map(([k, v]) => `
        <label class="wq-size${k === chosen ? " on" : ""}"><input type="radio" name="wq-size" value="${k}" ${k === chosen ? "checked" : ""} ${active ? "disabled" : ""}>
          <b>${v.label}</b><span class="muted small">${esc(v.note)}</span>
          <span class="small">Overworld ${blocks(v.overworld * 2)} × ${blocks(v.overworld * 2)}</span></label>`).join("")}</div>
      ${found.length ? `<ul class="wq-list">${rows.map((r, i) => `<li class="wq-row">
          <label><input type="checkbox" data-wq-pick="${i}" ${r.done || active ? "" : "checked"} ${active ? "disabled" : ""}> <b>${esc(friendly(r.d.dimension))}</b></label>
          <span class="tag ${r.state.cls}">${esc(r.state.text)}</span>
          <label class="wq-radius small muted">Radius <input type="number" min="${r.have + 16}" max="1000000" step="100" value="${want(r.d.dimension)}" data-wq-radius="${i}" ${active ? "disabled" : ""}> blocks</label>
          ${r.have && !active ? `<span class="wq-grow small">Grow by ${[1000, 2000, 4000].map((n) => `<button type="button" class="small" data-wq-grow="${i}" data-by="${n}">+${blocks(n)}</button>`).join("")}</span>` : ""}
          ${r.used != null && r.used >= 70 ? `<div class="small wq-warn">Players have reached ${r.used}% of what is built here - time to grow it.</div>` : ""}
          <div class="muted small wq-est" data-wq-est="${i}"></div></li>`).join("")}</ul>`
        : `<div class="callout">Mudhut doesn't know this world's dimensions yet. Make sure the server is running, then press <b>Find dimensions</b>. It asks the running server which ones really exist.</div>`}
      <div class="actions">
        ${active ? `<button class="danger" data-wq-cancel>Cancel and put things back to normal</button>`
          : found.length ? `<button class="primary" data-wq-go>Build selected</button><button data-wq-find>Find dimensions again</button>`
          : `<button class="primary" data-wq-find>Find dimensions</button>`}
      </div>
      <p role="status" class="wq-status"><b>${esc(STATE_TEXT[p.state] || (String(p.state).charAt(0).toUpperCase() + String(p.state).slice(1)))}</b> · ${esc(p.message)}</p>
      ${data.schedule ? `<p class="muted small">A schedule exists for the saved plan. Saving a new plan switches it off until you turn it back on under Advanced.</p>` : ""}
      <p class="muted small">Big sizes can take hours. It runs in the background, so you can close this page. Want a custom radius, a build order or a schedule? Use <b>Advanced</b> below.</p>
    </section>`;

    const q = (s) => root.querySelector(s), qa = (s) => root.querySelectorAll(s);
    qa("input[name=wq-size]").forEach((r) => (r.onchange = () => { chosen = r.value; for (const k of Object.keys(custom)) delete custom[k]; mount(root, sid, built); }));
    // What each row would do: grow = only the new ring around what exists; otherwise the whole square.
    const estimate = async (i) => {
      const r = rows[i], el = q(`[data-wq-est="${i}"]`), box = q(`[data-wq-radius="${i}"]`);
      if (!el || !box) return;
      const radius = Math.round(Number(box.value));
      if (!(radius >= 1)) { el.textContent = ""; return; }
      try {
        const e = await api("GET", `/api/servers/${sid}/world/estimate?dimension=${encodeURIComponent(r.d.dimension)}&radius=${radius}`);
        if (!el.isConnected) return;
        el.textContent = e.new_chunks === 0 ? "Already built this far."
          : `${e.ring ? `Grows from ${blocks(e.built)} to ${blocks(radius)}: builds only the new ring, ` : "Builds "}${blocks(e.new_chunks)} chunks${e.seconds != null ? `, ${hours(e.seconds)} at your usual speed` : " (time shows after the first ring build)"}.`;
      } catch { el.textContent = ""; }
    };
    let typing;
    const tick = (i, on) => { const c = q(`[data-wq-pick="${i}"]`); if (c) c.checked = on; };
    qa("[data-wq-radius]").forEach((box) => {
      estimate(+box.dataset.wqRadius);
      box.oninput = () => {
        const i = +box.dataset.wqRadius, v = Math.round(Number(box.value));
        if (v >= 1) custom[rows[i].d.dimension] = v;
        tick(i, v > rows[i].have);                        // asking for more than is built means "build it"
        clearTimeout(typing); typing = setTimeout(() => estimate(i), 400);
      };
    });
    qa("[data-wq-grow]").forEach((b) => (b.onclick = () => {
      const i = +b.dataset.wqGrow, box = q(`[data-wq-radius="${i}"]`), v = Math.round(rows[i].have) + Number(b.dataset.by);
      box.value = v; custom[rows[i].d.dimension] = v; tick(i, true); estimate(i);
    }));
    const run = async (fn) => { try { const r = await fn(); if (r && r.id) followJobOnce(r); else await mount(root, sid, built); } catch (e) { toast(e.message, true); } };
    const find = q("[data-wq-find]");
    if (find) find.onclick = () => run(() => api("POST", `/api/servers/${sid}/world/discover`));
    const cancel = q("[data-wq-cancel]");
    if (cancel) cancel.onclick = () => run(() => api("POST", `/api/servers/${sid}/world/cancel`));
    const go = q("[data-wq-go]");
    if (go) go.onclick = () => {
      const picked = [...qa("[data-wq-pick]")].filter((c) => c.checked).map((c) => rows[+c.dataset.wqPick]);
      if (!picked.length) { toast("Tick at least one dimension", true); return; }
      const targets = picked.map((r) => {
        const a = builtBy[r.d.dimension] || {}, x = a.x || 0, z = a.z || 0, radius = want(r.d.dimension);
        const grow = r.have > 0 && radius > r.have && Number.isInteger(x) && Number.isInteger(z);
        return {dimension: r.d.dimension, x, z, radius, shape: "square", ...(grow ? {from_radius: Math.round(r.have)} : {})};
      });
      const growing = targets.filter((t) => t.from_radius).length;
      if (!confirm(`Build ${picked.length} dimension${picked.length === 1 ? "" : "s"}?${growing ? `\n\n${growing} already exist${growing === 1 ? "s" : ""}, so only the new ground around ${growing === 1 ? "it is" : "them is"} built.` : ""}\n\nMudhut backs up once, then restarts the (empty) server with extra memory until the build finishes.`)) return;
      run(async () => {
        await api("PUT", `/api/servers/${sid}/world/plan`, {targets});
        return api("POST", `/api/servers/${sid}/world/plan/run`);
      });
    };
    // Keep progress fresh, but never while someone is choosing.
    const poll = () => {
      if (!root.isConnected) return;
      mount(root, sid, built);
    };
    if (active) timer = setTimeout(poll, 5000);   // idle pages stay still so ticked boxes are never reset
  }
  return {mount};
})();
