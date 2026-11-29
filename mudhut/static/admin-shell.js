/* Admin shell: routes (this file), plus the sidebar, tab hints and action bar added below.
   Plain functions that take what they need as arguments, so they run in Node smokes. */

// Old S.tab key -> the top tab it lives under.
const TOP_OF = {
  overview: "overview", health: "overview", stats: "overview", history: "overview",
  console: "console", people: "players", backups: "backups",
  pack: "content", updates: "content", world: "content", map: "content", files: "content",
  settings: "settings", tasks: "settings", compose: "settings", content: "content",
};
// Settings sections and the moderator permission each needs ("" = none; null = never for a moderator).
const SECTION_PERM = { server: "settings", version: "settings", resources: "settings", gameplay: "settings", rules: "settings", access: "settings",
  playerpage: "settings", picture: "settings", backups: "settings", schedule: "schedule", safety: "settings", compose: "advanced",
  advanced: "settings", remove: null };
const TOP_TABS = ["overview", "console", "players", "backups", "content", "settings"];
const CONTENT_PARTS = ["pack", "updates", "world", "map", "files"];
const PAGE_VIEWS = ["people", "requests", "containers"];

const Route = {
  parse(hash) {
    const h = String(hash || "").replace(/^#/, "");
    if (!h || h === "home") return { view: "home" };
    if (h.startsWith("admin-invite=")) return { view: "invite" };
    if (h === "suggestions") return { view: "requests" };
    if (PAGE_VIEWS.includes(h)) return { view: h };
    const seg = h.split("/");
    let id = null;
    const dec = (s) => { try { return decodeURIComponent(s); } catch { return s; } };
    if (seg[0] === "settings") return seg[1] ? { view: "settings", section: dec(seg[1]) } : { view: "settings" };
    if (seg[0] === "s" && seg[1]) id = dec(seg[1]);
    if (id === null) return { view: "home" };
    const tab = TOP_TABS.includes(seg[2]) ? seg[2] : "overview";
    const r = { view: "server", id, tab };
    if (tab === "content" && seg[3]) r.part = dec(seg[3]);
    if (tab === "settings" && seg[3]) r.section = dec(seg[3]);
    return r;
  },
  href(r) {
    if (!r || r.view === "home") return "#home";
    if (PAGE_VIEWS.includes(r.view)) return "#" + r.view;
    if (r.view === "settings") return "#settings" + (r.section ? "/" + encodeURIComponent(r.section) : "");
    if (r.view !== "server") return "#home";
    let h = "#s/" + encodeURIComponent(r.id);
    if (r.tab && r.tab !== "overview") {
      h += "/" + r.tab;
      const sub = r.tab === "content" ? r.part : r.tab === "settings" ? r.section : "";
      if (sub) h += "/" + encodeURIComponent(sub);
    }
    return h;
  },
  ofKey(sid, key, section) {
    const r = { view: "server", id: sid, tab: TOP_OF[key] || "overview" };
    if (r.tab === "content" && key !== "content") r.part = key;
    if (r.tab === "settings") {
      const s = key === "tasks" ? "schedule" : key === "compose" ? "compose" : section;
      if (s) r.section = s;
    }
    return r;
  },
  keyOf(r) {
    if (!r || r.view !== "server") return r && r.view === "home" ? "home" : (r && r.view) || "home";
    if (r.tab === "players") return "people";
    if (r.tab === "content") return r.part || "content";
    if (r.tab === "settings") return r.section === "schedule" ? "tasks" : r.section === "compose" ? "compose" : "settings";
    return r.tab || "overview";
  },
  // A route moved to the first tab, part or section the person may open.
  // `tabs` holds old tab keys (MOD_TABS keys they may use); `sections` holds Settings section names.
  allowed(r, perm) {
    if (!r || r.view !== "server") return r;
    const tabs = perm.tabs, sections = perm.sections;
    const topOk = (t) => [...tabs].some((k) => TOP_OF[k] === t) && (t !== "settings" || sections.size > 0 || tabs.has("settings"));
    const out = { ...r };
    if (!topOk(out.tab)) {
      out.tab = TOP_TABS.find(topOk) || "overview";
      delete out.part; delete out.section;
    }
    if (out.tab !== "content") delete out.part;
    else if (out.part && !tabs.has(out.part)) out.part = CONTENT_PARTS.find((p) => tabs.has(p));
    if (out.tab !== "settings") delete out.section;
    else if (out.section && !sections.has(out.section)) out.section = [...sections][0];
    for (const k of ["part", "section"]) if (out[k] === undefined) delete out[k];
    return out;
  },
};

// ---- sidebar ------------------------------------------------------------------
const srvPhase = (s) => (s.status && s.status.phase) || ({ exited: "asleep", created: "stopped" }[s.status && s.status.state] || (s.status && s.status.state) || "unknown");
const isRunning = (s) => ["running", "starting"].includes(srvPhase(s));

function sidebarRows(servers, currentId, notRunningOpen) {
  if (!servers.length) return `<li class="empty-list">No servers yet - press <b>Add</b> to create or import one.</li>`;
  const row = (s) => {
    const phase = srvPhase(s);
    const never = (s.pending || [])[0] === "(never applied)";
    const note = never ? "set up" : isRunning(s) && typeof s.players === "number" ? `${s.players} on` : "";
    return `<li><button data-id="${esc(s.id)}" class="m-srv${s.id === currentId ? " on" : ""}" title="${esc(s.address)}"><span class="dot ${esc(phase)}"></span><span>${esc(s.name)}</span>${note ? `<small>${esc(note)}</small>` : ""}</button></li>`;
  };
  const up = servers.filter(isRunning), down = servers.filter((s) => !isRunning(s));
  const open = notRunningOpen || down.some((s) => s.id === currentId);
  let h = "";
  if (up.length) h += `<li class="m-grph">Running <span>${up.length}</span></li>` + up.map(row).join("");
  if (down.length) {
    h += `<li><button class="m-grp m-fold" data-fold aria-expanded="${open}">Not running <span>${down.length} ${open ? "&#9662;" : "&#9656;"}</span></button></li>`;
    if (open) h += down.map(row).join("");
  }
  return h;
}

const Shell = {
  drawer(open) { document.body.classList.toggle("nav-open", !!open); },
};

// ---- navigation: the address bar and the screen kept in step ---------------------------------------------------
// deps: current() the route on screen; apply(route) shows one; write(href, replace) sets the address without
// firing navigation; unsaved() the draft count; ask() resolves "stay" | "discard" | "save" (it does the saving,
// and answers "stay" if that failed); drop() forgets the draft; known(id) says whether a server still exists.
const Nav = {
  create({ current, apply, write, unsaved, ask, drop, known = () => true, strict = () => false }) {
    let last = null, busy = false;
    const leavesServer = (from, to) => from.view === "server" && !(to.view === "server" && to.id === from.id);
    const sync = (replace = false) => {
      let cur = current();
      if (cur.view === "server" && !known(cur.id)) { drop(true); apply({ view: "home" }); cur = current(); }
      const href = Route.href(cur);
      if (href === last) return;
      write(href, replace);
      last = href;
    };
    const onHashChange = async (hash) => {
      let to = Route.parse(hash);
      if (to.view === "invite" || busy) return;
      const cur = current();
      if (Route.href(to) === Route.href(cur)) { last = Route.href(cur); return; }
      if (to.view === "server" && !known(to.id)) to = { view: "home" };
      // An editor holding unsaved text (strict) asks on any move; a settings draft only when leaving the server.
      const leaving = leavesServer(cur, to);
      if (unsaved() > 0 && (leaving || strict())) {
        busy = true;
        try {
          const a = await ask();
          if (a === "stay") { last = Route.href(cur); write(last, true); return; }
          if (a === "discard") drop(leaving);
        } finally { busy = false; }
      }
      last = Route.href(to);      // before apply: apply ends in sync(), which must not push this address again
      apply(to);
      last = Route.href(current());
      if (last !== Route.href(Route.parse(hash))) write(last, true);
    };
    const seed = (href) => { last = href; };      // the address already on screen, so showing it writes nothing
    return { sync, onHashChange, seed };
  },
};

// ---- the six server tabs ------------------------------------------------------------------------------------
const TAB_NAMES = { overview: "Overview", console: "Console", players: "Players", backups: "Backups", content: "Content", settings: "Settings" };

// A small hint under each tab name. A key is left out when its number is not known yet.
function tabHints(detail, server, draftCount, nowSec = Date.now() / 1000) {
  const d = detail || {}, out = {};
  const n = (v) => typeof v === "number" && Number.isFinite(v);
  if (server && (server.health === "warn" || server.health === "bad") && n(d.warnings) && d.warnings > 0) out.overview = `${d.warnings} ${d.warnings === 1 ? "warning" : "warnings"}`;
  if (d.status && d.status.state === "running") out.console = "live";
  if (d.players && n(d.players.online) && Array.isArray(d.whitelist)) out.players = `${d.players.online} on, ${d.whitelist.length} allowed`;
  if (n(d.last_backup_at)) {
    const m = Math.max(0, Math.round((nowSec - d.last_backup_at) / 60));
    out.backups = m < 2 ? "just now" : m < 90 ? `${m} min ago` : m < 2880 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`;
  }
  if (d.settings && d.settings.pack_source && d.settings.pack_source !== "none" && n(d.mod_count)) {
    out.content = `${d.mod_count} ${d.mod_count === 1 ? "mod" : "mods"}` + (n(d.mod_updates) && d.mod_updates > 0 ? `, ${d.mod_updates} ${d.mod_updates === 1 ? "update" : "updates"}` : "");
  }
  if (draftCount > 0) out.settings = `${draftCount} not saved`;
  return out;
}

function tabsHtml(sid, top, hints, visibleTops) {
  return `<nav class="m-tabs" aria-label="Server pages">${TOP_TABS.filter((t) => visibleTops.includes(t)).map((t) => {
    const hint = hints[t];
    return `<a href="${esc(Route.href({ view: "server", id: sid, tab: t }))}" data-tab="${t}" class="${t === top ? "on" : ""}"${t === top ? ' aria-current="page"' : ""}>${TAB_NAMES[t]}${hint ? `<small class="${t === "overview" || t === "settings" ? "hot" : ""}">${esc(hint)}</small>` : ""}</a>`;
  }).join("")}</nav>`;
}

// ---- Content: a grid of cards, each opening one part of the server's content ---------------------------------
// `can(perm)` says whether the person may use a permission (always true for admins).
function contentCards(detail, can) {
  const s = (detail && detail.settings) || {}, custom = s.type === "CUSTOM";
  const packLine = custom ? "The server's own pack: upload it, or install one already in its folder"
    : s.pack_source && s.pack_source !== "none" ? `${s.pack_label || s.pack_source}: mods, versions and the player list`
    : "No pack set: a plain server, or a loader with your own mods";
  const all = [
    { part: "pack", title: custom ? "Server pack" : "Modpack", line: packLine, perm: "versions_packs" },
    { part: "updates", title: "Updates", line: "Check for a newer game version or pack, and update safely", perm: "versions_packs" },
    { part: "world", title: "World", line: "Plan a fresh world, build more of it, or swap it", perm: "world" },
    { part: "map", title: "Live map", line: "A map of the world that updates as people explore", perm: "world", skipCustom: true },
    { part: "files", title: "Files", line: "Browse and edit the server's own files", perm: "files" },
  ];
  return all.filter((c) => can(c.perm) && !(custom && c.skipCustom)).map(({ part, title, line }) => ({ part, title, line }));
}

function contentGridHtml(sid, cards) {
  if (!cards.length) return `<div class="m-card"><p class="muted">Nothing here is open to you on this server.</p></div>`;
  return `<div class="m-grid2">${cards.map((c) => `<div class="m-card m-content"><h2>${esc(c.title)}</h2><p>${esc(c.line)}</p>
    <div class="m-acts"><a class="m-b" href="${esc(Route.href({ view: "server", id: sid, tab: "content", part: c.part }))}">Open</a></div></div>`).join("")}</div>`;
}

// ---- the action bar's save area --------------------------------------------------------------------------------
// Priority: a draft, then queued changes, then saved changes waiting for Apply, then nothing.
function saveState(draftCount, detail) {
  const pending = (detail && detail.pending) || [];
  const never = pending[0] === "(never applied)";
  if (draftCount > 0) return { kind: "draft", count: draftCount };
  if (pending.length && !never) return { kind: detail.apply_queue ? "queued" : "pending", count: pending.length };
  return { kind: "none", count: 0 };
}

function queueStatusText(q) {
  const done = q.quiet_seconds == null ? null : Math.floor(q.quiet_seconds / 60);
  return done == null ? "Checking whether anyone is on…"
    : done >= q.quiet_minutes ? "Applying as soon as the server confirms it is empty…"
    : done > 0 ? `Empty for ${done} of ${q.quiet_minutes} minutes. If someone joins, the count starts again.`
    : `Waiting for the server to be empty for ${q.quiet_minutes} minutes. Anyone online right now keeps it waiting.`;
}

// opts: canSave (false for a moderator without the settings permission), label(fieldKey) for the names on hover.
function saveAreaHtml(state, detail, opts = {}) {
  const label = opts.label || ((k) => k);
  const plural = (n, one) => `${n} ${n === 1 ? one : one + "s"}`;
  const names = ((detail && detail.pending) || []).map(label).join(", ");
  if (state.kind === "draft") {
    if (opts.canSave === false) return "";
    return `<b class="m-bar-n">${plural(state.count, "change")} not saved</b>
      <button type="button" class="m-b ghost" id="bar-discard">Discard</button>
      <button type="button" class="m-b" id="bar-save">Save</button>
      <button type="button" class="m-b go" id="bar-saveapply">Save and apply</button>`;
  }
  if (state.kind === "pending") {
    return `<b class="m-bar-n" title="${esc(names)}" tabindex="0">${state.count} saved, not applied</b>
      <button type="button" class="m-b go" id="apply-btn">Apply</button>
      <button type="button" class="m-b" id="queue-btn" title="Restarts the server by itself once nobody has been on for ${esc((detail.settings && detail.settings.apply_quiet_minutes) || 15)} minutes">Apply when empty</button>
      <button type="button" class="m-b" id="test-btn" title="Starts a throwaway copy with these changes - no players, no router - and removes it afterwards. The real server keeps running.">Test first</button>`;
  }
  if (state.kind === "queued") {
    const q = detail.apply_queue;
    return `<b class="m-bar-n" title="${esc(names)}" tabindex="0">${plural(state.count, "change")} queued, will apply when empty</b>
      <small class="m-bar-q">${esc(queueStatusText(q))} Queued by ${esc(q.who)}.</small>
      <button type="button" class="m-b go" id="apply-btn">Apply now</button>
      <button type="button" class="m-b ghost" id="unqueue-btn">Cancel queue</button>`;
  }
  return "";
}

// Save the draft, and only if that worked run Apply. `save` and `apply` answer true or false (they show their own
// errors); a throw is shown with showError. The draft is cleared by `save`, so a refused Apply leaves "N saved, not applied".
async function saveAndApply({ save, apply, showError }) {
  let saved;
  try { saved = await save(); } catch (e) { showError(e); return false; }
  if (!saved) return false;
  try { return (await apply()) !== false; } catch (e) { showError(e); return false; }
}

const Bar = {
  // Writes only when the HTML changed (the page refreshes every few seconds; hover and focus must survive).
  draw(html, el) {
    if (!el) return false;
    if (el.__barHtml === html) return false;
    el.__barHtml = html;
    el.innerHTML = html;
    return true;
  },
};

// Where a moderator lands on Home: the server they have open if they still have it, else their first one.
function landingServer(servers, currentId) {
  if (servers.some((s) => s.id === currentId)) return currentId;
  return servers[0] ? servers[0].id : null;
}
