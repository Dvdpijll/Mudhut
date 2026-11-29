/* Admin Home: the page at #home. Pure helpers (summary, filters, "Needs a look" order and targets) plus homeHtml,
   which draws the page from the /api/home answer. Everything it needs beyond esc/icon comes in through `view`. */

const HOME_PHASE_TEXT = {
  running: "Running", starting: "Starting", asleep: "Asleep", stopped: "Stopped", held: "Held for repair",
  restarting: "Crash-looping", paused: "Paused", missing: "Not created yet", unknown: "Unknown",
};
const HOME_ATTN_ICON = { suggestions: "mail", claims: "user", pending: "sliders", backup: "archive", health: "alert", job: "clock", disk: "alert" };
const HOME_FILTERS = [["all", "All"], ["running", "Running"], ["asleep", "Asleep"], ["off", "Off or new"]];
const HOME_SEARCH_AFTER = 8;          // a search box only earns its place once the list is long
const HOME_ACTIVITY_SHORT = 10;

const homePlural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;

function homeSummary(h) {
  let t = `${homePlural(h.servers.length, "server")}, ${h.awake} running, ${h.players_online} ${h.players_online === 1 ? "player" : "players"} on.`;
  const n = h.attention.length;
  if (n) t += ` ${n} ${n === 1 ? "thing wants" : "things want"} a look.`;
  return t;
}

function attentionOrder(list) {
  const rank = { bad: 0, warn: 1 };
  return list.map((a, i) => [a, i]).sort((x, y) => (rank[x[0].level] ?? 2) - (rank[y[0].level] ?? 2) || x[1] - y[1]).map((x) => x[0]);
}

function attentionTarget(a) {
  const id = encodeURIComponent(a.server_id || "");
  switch (a.kind) {
    case "pending": return `#s/${id}/settings`;
    case "backup": return `#s/${id}/backups`;
    case "suggestions": return "#requests";
    case "claims": return "#people";
    case "health": case "job": return `#s/${id}`;
    default: return "#home";
  }
}

const homeBucket = (s) => (s.status && s.status.state === "running" ? "running" : srvPhase(s) === "asleep" ? "asleep" : "off");

function filterServers(servers, filter, query) {
  const q = String(query || "").trim().toLowerCase();
  return servers.filter((s) => (filter === "all" || !filter || homeBucket(s) === filter)
    && (!q || [s.name, s.address, s.type].some((v) => String(v || "").toLowerCase().includes(q))));
}

function filterCounts(servers) {
  const c = { all: servers.length, running: 0, asleep: 0, off: 0 };
  for (const s of servers) c[homeBucket(s)]++;
  return c;
}

const homeGb = (mb) => +(mb / 1024).toFixed(1);

function homeRow(s, v) {
  const phase = srvPhase(s), up = homeBucket(s) === "running";
  const what = s.pack_source && s.pack_source !== "none" ? (s.pack_label || s.pack_source) : `${String(s.type || "").toLowerCase()} ${s.version || ""}`.trim();
  const pct = s.mem_mb && s.limit_mb ? Math.min(100, Math.round(s.mem_mb * 100 / s.limit_mb)) : null;
  const lb = s.last_backup;
  const backup = !lb ? `<td class="bad" data-col="backup">none</td>`
    : lb.state === "failed" ? `<td class="bad" data-col="backup">failed ${esc(v.ago(lb.created_at))}</td>`
    : `<td data-col="backup">${esc(v.ago(lb.created_at))}</td>`;
  const off = ["missing", "unknown"].includes(s.status && s.status.state);
  const id = esc(s.id);
  return `<tr data-row="${id}">
    <td data-col="server"><a class="m-name" href="#s/${encodeURIComponent(s.id)}" title="${esc(s.address)}"><span class="m-thumb">${v.cover(s)}</span><span class="m-nm">${esc(s.name)}</span></a></td>
    <td data-col="type">${esc(what)}${s.pending ? ` <small>not applied</small>` : ""}</td>
    <td data-col="state"><span class="dot ${esc(phase)}"></span> ${esc(HOME_PHASE_TEXT[phase] || "Not running")}</td>
    <td class="r num" data-col="players">${up && s.players != null ? s.players : "-"}</td>
    <td data-col="mem">${up && s.mem_mb ? `${pct != null ? `<span class="m-meter${pct >= 90 ? " hot" : ""}" title="${pct}% of its cap"><i style="width:${pct}%"></i></span>` : ""}<span class="num">${homeGb(s.mem_mb)}${s.limit_mb ? ` / ${homeGb(s.limit_mb)}` : ""} GB</span>` : "-"}</td>
    <td class="r num" data-col="cpu">${up && s.cpu != null ? esc(v.cores(s.cpu)) : "-"}</td>
    ${backup}
    <td class="r m-acts-cell" data-col="acts"><a class="m-b sm" href="#s/${encodeURIComponent(s.id)}/settings">Settings</a><a class="m-b sm" href="#s/${encodeURIComponent(s.id)}">Open</a>
      <details class="hm-menu"><summary aria-label="Actions for ${esc(s.name)}">${icon("dots")}</summary><div class="hm-pop">
        <button class="small" data-home-tab="backups" data-server="${id}">${icon("archive")}Backups</button>
        <button class="small" data-home-tab="console" data-server="${id}">${icon("terminal")}Console</button>
        <button class="small${up ? " danger" : ""}" data-home-power="${up ? "stop" : "start"}" data-server="${id}" ${off ? "disabled" : ""}>${icon(up ? "stop" : "play")}${up ? "Stop" : "Start"}</button>
      </div></details></td></tr>`;
}

function homeServersHtml(servers, v) {
  const counts = filterCounts(servers), shown = filterServers(servers, v.filter, v.query);
  const head = `<div class="m-ch"><h2>Servers</h2>
    <div class="m-seg" role="group" aria-label="Show">${HOME_FILTERS.map(([k, label]) => `<button type="button" data-filter="${k}" class="${v.filter === k ? "on" : ""}" aria-pressed="${v.filter === k}">${label} <span>${counts[k]}</span></button>`).join("")}</div>
    ${servers.length > HOME_SEARCH_AFTER ? `<label class="m-search">${icon("search")}<input id="hm-q" type="search" value="${esc(v.query)}" placeholder="Search servers" aria-label="Search servers" autocomplete="off"></label>` : ""}</div>`;
  if (!servers.length) return `<div class="m-card">${head}<p class="muted">No servers yet. Press <b>Add server</b> to create or import one.</p></div>`;
  return `<div class="m-card">${head}<div class="m-tablewrap"><table class="m-table m-servers"><thead><tr><th>Server</th><th>Type and version</th><th>State</th><th class="r">Players</th><th>Memory</th><th class="r">CPU</th><th>Last backup</th><th></th></tr></thead>
    <tbody>${shown.map((s) => homeRow(s, v)).join("") || `<tr><td colspan="8" class="muted">Nothing matches.</td></tr>`}</tbody></table></div></div>`;
}

function homeAttentionHtml(list) {
  if (!list.length) return "";
  return `<div class="m-card m-attn"><div class="m-ch"><h2>Needs a look</h2></div><ul class="m-attn-list">${attentionOrder(list).map((a) =>
    `<li class="${esc(a.level || "info")}"><a href="${esc(attentionTarget(a))}" data-kind="${esc(a.kind)}">${icon(HOME_ATTN_ICON[a.kind] || "info")}<span>${esc(a.text)}</span><em>View</em></a></li>`).join("")}</ul></div>`;
}

function homeActivityRows(items, v) {
  return items.length ? `<ul class="feed">${items.map(a => `<li><span class="f-what"><b>${esc(a.server)}</b> ${esc(a.action)}</span><span class="f-when">${esc(v.ago(a.at))}</span><span class="f-who">by ${esc(a.actor)}</span></li>`).join("")}</ul>` : `<p class="muted small">Nothing yet.</p>`;
}
function homeActivityHtml(activity, v) {
  return `<div class="m-card"><div class="m-ch"><h2>Lately</h2><span class="muted small">Last 7 days</span></div>
    <div id="home-activity">${homeActivityRows(activity.slice(0, HOME_ACTIVITY_SHORT), v)}</div></div>`;
}

function homeHtml(h, removed, view) {
  const v = { filter: "all", query: "", ago: () => "", cover: () => "", shell: "", removedRow: () => "", cores: String, user: "", activityAll: false, removedOpen: false, ...view };
  return `<div id="home" class="m-page-in">
    <div class="m-ph"><div><h1>Overview</h1><p>${h.servers.length ? esc(homeSummary(h)) : "Add your first server to get started."}</p></div>
      <button class="m-b go" id="home-add">${icon("plus")}Add server</button></div>
    <div id="hm-start" hidden></div>
    ${homeAttentionHtml(h.attention)}
    ${homeServersHtml(h.servers, v)}
    <div class="m-row3" id="hm-graphs">
      <div class="card hm-card hm-chart" id="hm-act"><p class="hm-empty">Loading graph…</p></div>
      <div class="card hm-card hm-chart" id="hm-res"><p class="hm-empty">Loading graph…</p></div>
      <div class="card hm-card hm-chart" id="hm-cpu"><p class="hm-empty">Loading graph…</p></div>
    </div>
    <div class="card hm-card" id="hm-fit" hidden></div>
    <details class="hm-more-sections"><summary>${icon("cpu")}Host health and server graphs</summary>${v.shell}</details>
    ${homeActivityHtml(h.activity, v)}
    ${removed.length ? `<details class="m-card home-removed"${v.removedOpen ? " open" : ""}><summary><h3 style="display:inline-flex;margin:0">${icon("undo")}Removed servers <span class="muted small">(${removed.length})</span></h3></summary>
      <p class="muted small">Taken out of Mudhut, with their worlds and backups still on disk. Bringing one back puts it here as it was - press Apply to start it.</p>
      ${removed.map(v.removedRow).join("")}</details>` : ""}
  </div>`;
}
