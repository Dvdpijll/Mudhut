"use strict";

// ---- helpers ------------------------------------------------------------------
const $ = (sel, root = document) => root.querySelector(sel);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(method, path, body) {
  const opts = { method, headers: { "X-Mudhut": "1" }, credentials: "same-origin" };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let r;
  try { r = await fetch(path, opts); }
  catch (e) { throw friendlyError("Can't reach Mudhut - check your connection, then try again.", String(e && e.message || e)); }
  const type = r.headers.get("content-type") || "";
  let data;
  try { data = type.includes("json") ? await r.json() : await r.text(); }
  catch (e) { data = ""; }
  if (!r.ok) {
    if (r.status === 401 && path !== "/api/login") { Drafts.clearAll(); S.routed = false; boot(); }
    const text = errorText(data, r.status);
    const err = friendlyError(text.length <= 600 && data?.detail?.kind ? text : shortError(text, r.status), text, r.status);
    err.data = data;
    throw err;
  }
  return data;
}

function errorText(data, status) {
  const d = data && data.detail;
  if (Array.isArray(d)) {
    return d.map((e) => `${(e.loc || []).filter((x) => x !== "body").join(".")}: ${e.msg}`).join("; ");
  }
  if (typeof d === "string") return d;
  if (d && typeof d.message === "string") return d.message;      // structured answers (e.g. kind: "duplicate")
  if (typeof data === "string" && data && !/^\s*</.test(data)) return data;     // never show an HTML error page
  return `Request failed (${status})`;
}

// Errors carry a short sentence for people (e.message) and the raw text for whoever has to fix it (e.tech).
// The toast and loadFailed() show the short one and keep the rest behind "Technical details".
const TECH = new Map();          // short message -> technical text, so plain toast(e.message, true) can still offer it
function friendlyError(message, tech, status) {
  const e = new Error(message);
  e.tech = tech && tech !== message ? tech : "";
  e.status = status;
  if (e.tech) { TECH.set(message, e.tech); if (TECH.size > 30) TECH.delete(TECH.keys().next().value); }
  return e;
}
// Mudhut's own messages are written for people; Python/requests/Docker exception text is not.
const TECHY = /Traceback|Errno|ConnectionPool|Max retries|NewConnectionError|ReadTimeout|ConnectTimeout|Exception\b|Error\(|\bat 0x[0-9a-f]+|urllib|socket\.|docker\.errors|HTTPSConnection|SSLError|\{['"]/;
function shortError(text, status) {
  if (text.startsWith("Blocked origin ") && text.includes("MUDHUT_OUTBOUND_ALLOWLIST")) return text;
  if (status === 502 || status === 503 || status === 504) {
    if (!TECHY.test(text) && text.length <= 200) return text;
    return status === 504 ? "That took too long to answer. Try again in a moment." : "Mudhut couldn't reach a service it needs (Docker or a website). Try again in a moment.";
  }
  if (status >= 500) return TECHY.test(text) || text.length > 200 ? "Something went wrong inside Mudhut. Try again; if it keeps happening, the details below help." : text;
  if (TECHY.test(text)) return "That didn't work. The details below say why.";
  if (text.length <= 220) return text;
  const first = text.match(/^.{20,200}?[.!?](\s|$)/);
  return first ? first[0].trim() : text.slice(0, 200).trim() + "…";
}

// A panel or tab that couldn't load: one plain sentence, a Try again button, and the raw error folded away.
function loadFailed(box, e, retry, what = "") {
  if (!box) return;
  const msg = (e && e.message) || String(e);
  const tech = (e && e.tech) || TECH.get(msg) || "";
  box.innerHTML = `<div class="load-failed" role="alert">
      <p>${icon("alert")}<span>${what ? `<b>${esc(what)}</b> ` : ""}${esc(msg)}</span></p>
      ${retry ? `<button class="small" data-retry>${icon("restart")}Try again</button>` : ""}
      ${tech ? `<details><summary>Technical details</summary><pre>${esc(tech)}</pre></details>` : ""}</div>`;
  const b = box.querySelector("[data-retry]");
  if (b) b.onclick = () => { b.disabled = true; b.innerHTML = `${icon("restart", "spin")}Trying…`; retry(); };
}
// The same, beside a button or form that failed (cleared again with inlineError(el, null)).
function inlineError(anchor, e, retry) {
  if (!anchor) return;
  let box = anchor.nextElementSibling && anchor.nextElementSibling.classList.contains("inline-error") ? anchor.nextElementSibling : null;
  if (!e) { if (box) box.remove(); return; }
  if (!box) { box = document.createElement("div"); box.className = "inline-error"; anchor.after(box); }
  loadFailed(box, e, retry && (() => { box.remove(); retry(); }));
}

// Inline icon set (Lucide-style strokes, drawn on a 24px grid).
const ICONS = {
  server: '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>',
  dots: '<circle cx="5" cy="12" r="1.2"/><circle cx="12" cy="12" r="1.2"/><circle cx="19" cy="12" r="1.2"/>',
  play: '<path d="M7 4v16l13-8z"/>',
  stop: '<rect x="5" y="5" width="14" height="14" rx="2"/>',
  restart: '<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/>',
  copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',
  check: '<path d="M4 12l5 5L20 6"/>',
  shield: '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  home: '<path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>',
  pack: '<path d="M21 8l-9-5-9 5 9 5 9-5z"/><path d="M3 8v8l9 5 9-5V8"/><path d="M12 13v8"/>',
  sliders: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
  users: '<circle cx="9" cy="8" r="4"/><path d="M2 21a7 7 0 0 1 14 0"/><path d="M16 4a4 4 0 0 1 0 8M22 21a7 7 0 0 0-4-6.3"/>',
  archive: '<rect x="3" y="4" width="18" height="5" rx="1"/><path d="M5 9v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9M10 13h4"/>',
  terminal: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M13 15h4"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  file: '<path d="M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8z"/><path d="M14 3v5h5M9 13h6M9 17h6"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
  download: '<path d="M12 3v12M7 10l5 5 5-5M5 21h14"/>',
  undo: '<path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>',
  trash: '<path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/>',
  alert: '<path d="M12 3l10 18H2z"/><path d="M12 10v4M12 18h0"/>',
  cpu: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
  tag: '<path d="M20.6 13.4l-7.2 7.2a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
  activity: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  folder: '<path d="M3 6a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>',
  send: '<path d="M22 2L11 13M22 2l-7 20-4-9-9-4z"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7h0"/>',
  chart: '<path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 6-7"/>',
  heart: '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8z"/>',
  mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>',
  back: '<path d="M15 5l-7 7 7 7"/>',
  map: '<path d="M9 4L3 6v14l6-2 6 2 6-2V4l-6 2z"/><path d="M9 4v14M15 6v14"/>',
};
const icon = (name, cls = "") => `<svg class="ico ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ""}</svg>`;

// Letter tile coloured by what the server runs.
function tileKind(s) {
  if (s.pack_source && s.pack_source !== "none") return s.pack_source;
  return (s.type || "vanilla").toLowerCase();
}
function tile(name, kind, state, big = false) {
  const letter = esc((name || "?").trim().charAt(0).toUpperCase());
  return `<span class="tile t-${esc(kind)}${big ? " big" : ""}">${letter}${state ? `<span class="dot ${esc(state)}"></span>` : ""}</span>`;
}
function pill(status) {
  const p = phaseOf(status);
  return `<span class="pill ${esc(p)}"><span class="dot ${esc(p)}"></span>${esc(PHASE_TEXT[p] || p)}</span>`;
}

let toastTimer;
function toast(msg, bad = false, err = null) {
  const t = $("#toast");
  const tech = bad ? ((err && err.tech) || TECH.get(msg) || "") : "";
  t.innerHTML = `${icon(bad ? "alert" : "check")}<span>${esc(msg)}${tech ? `<details class="toast-tech"><summary>Details</summary><pre>${esc(tech)}</pre></details>` : ""}</span>`;
  t.className = "toast show" + (bad ? " bad" : "");
  clearTimeout(toastTimer);
  const hide = () => (t.className = "toast");
  toastTimer = setTimeout(hide, bad ? 6000 : 3000);
  const d = t.querySelector("details");
  if (d) d.ontoggle = () => { clearTimeout(toastTimer); if (!d.open) toastTimer = setTimeout(hide, 3000); };   // reading it keeps it up
}

function ago(iso) {
  if (!iso || iso.startsWith("0001")) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 90) return "just now";
  if (s < 5400) return `${Math.round(s / 60)} min`;
  if (s < 129600) return `${Math.round(s / 3600)} h`;
  return `${Math.round(s / 86400)} days`;
}

// What a server is doing, worked out by the server (status.phase): Docker's "exited" is either asleep (a join
// wakes it) or stopped (nothing will start it but you), and "held" means the crash guard is keeping it off.
const PHASE_TEXT = {
  running: "Running", starting: "Starting", asleep: "Asleep", stopped: "Stopped", held: "Held for repair",
  restarting: "Crash-looping", paused: "Paused", missing: "Not created yet", unknown: "Unknown",
};
// The next step, said under the status.
const PHASE_NEXT = {
  starting: "Loading the world - players can join once it's ready",
  asleep: "Wakes up when someone joins",
  stopped: "Press Start to run it - joining won't wake it",
  held: "Stopped after crashing again and again. Check Health, then press Start",
  restarting: "Keeps crashing - press Stop, then look at Health",
  paused: "Paused in Docker - press Stop",
  missing: "Press Apply to create it",
  unknown: "Mudhut can't reach Docker right now",
};
const phaseOf = (st) => (st && st.phase) || ({ exited: "asleep", created: "stopped" }[st && st.state] || (st && st.state) || "unknown");

// ---- settings form definition -----------------------------------------------
const FIELDS = [
  ["Server", [
    { key: "name", label: "Name", type: "text" },
    { key: "motd", label: "Server list message (MOTD)", type: "text", hint: "Blank = the name" },
    { key: "subdomain", label: "Address", type: "text", hint: "The first part of the address players type, e.g. survival. Changing it keeps the old one working too (below). Press Apply" },
    { key: "old_addresses", label: "Old addresses that still work", type: "csv", hint: "Comma-separated. Remove one once everybody has switched to the new address" },
    { key: "data_path", label: "Data folder", type: "text", hint: "Absolute path on the host" },
  ]],
  ["Version", [
    { key: "type", label: "Server type", type: "select", options: ["VANILLA", "PAPER", "FABRIC", "QUILT", "NEOFORGE", "FORGE", "CUSTOM"], hint: "CUSTOM = a server pack you unzipped into the folder, started by its own launcher jar (for example GregTech New Horizons)" },
    { key: "version", label: "Minecraft version", type: "text", hint: "Never pick an older version than the world was last played on" },
    { key: "loader_version", label: "Loader version", type: "text", hint: "Fabric/NeoForge/Forge only. Blank = the recommended one, locked in when you press Apply" },
    { key: "java", label: "Java", type: "select", options: ["auto", "8", "11", "17", "21", "25", "latest"], hint: "auto picks from the Minecraft version. A custom server must name the Java its pack asks for" },
    { key: "custom_jar", label: "Jar to run", type: "text", only: "CUSTOM", hint: "The launcher from the server pack: a file name in the server folder (like lwjgl3ify-forgePatches.jar), a /data/ path, or an https link" },
    { key: "jvm_args", label: "Java arguments", type: "text", only: "CUSTOM", hint: "Copy these from the pack's start script, e.g. -Dfml.readTimeout=180 @java9args.txt. Not the memory (-Xmx) or -jar" },
  ]],
  ["Resources", [
    { key: "memory_gb", label: "Memory (GB)", type: "number", step: 0.5, min: 1, max: 64, hint: "Java heap. The container gets ~25% more (min 1 GB) for overhead" },
    { key: "start_timeout_minutes", label: "Wait for start-up (minutes)", type: "number", min: 1, max: 120, hint: "How long Apply waits for the world to finish loading before calling it failed. Big modpacks can need 15 or more" },
    { key: "auto_sleep", label: "Sleep when empty", type: "bool", hint: "Stops when nobody's on, wakes when someone joins. Stays off while a direct port is set" },
    { key: "publish_port", label: "Direct port (optional)", type: "number", min: 1024, max: 65535, hint: "Only while players still use an old host:port address" },
  ]],
  ["Gameplay", [
    { key: "gamemode", label: "Game mode", type: "select", options: ["survival", "creative", "adventure", "spectator"] },
    { key: "difficulty", label: "Difficulty", type: "select", options: ["peaceful", "easy", "normal", "hard"] },
    { key: "max_players", label: "Max players", type: "number", min: 1, max: 200 },
    { key: "view_distance", label: "View distance", type: "number", min: 3, max: 32 },
    { key: "simulation_distance", label: "Simulation distance", type: "number", min: 3, max: 32 },
    { key: "spawn_protection", label: "Spawn protection (blocks)", type: "number", min: 0, max: 256, hint: "Around the world spawn, only ops can build, break or open chests and furnaces. Set 0 to switch it off" },
    { key: "pvp", label: "PvP", type: "bool" },
    { key: "hardcore", label: "Hardcore", type: "bool" },
    { key: "allow_flight", label: "Allow flight", type: "bool", hint: "Needed by many mods (jetpacks etc.)" },
    { key: "command_blocks", label: "Command blocks", type: "bool" },
  ]],
  ["Player page", [
    { key: "description", label: "Description", type: "textarea", hint: "A line or two players see, e.g. \"Our main survival world since 2024 - be nice to the villagers\". Changes show at once, no Apply needed" },
    { key: "featured", label: "Featured", type: "bool", hint: "Shown big at the top of the player page" },
    { key: "live_map", label: "Live map", type: "bool", hideFor: "CUSTOM", hint: "A 3D map of the world that players open from the player page. Press Apply afterwards. The Map tab says how it's made" },
    { key: "players_can_wake", label: "Players can wake it", type: "bool", hint: "Adds a 'Wake it now' button on the player page" },
    { key: "web_chat", label: "Chat on the player page", type: "bool", hint: "Players with access read the game chat and can send messages into it (shown as [web] Name). No Apply needed" },
    { key: "places", label: "Places", type: "bool", hint: "Players save named spots (a base, a portal). Shared ones show as pins on the live map. No Apply needed" },
    { key: "screenshots", label: "Screenshots", type: "bool", hint: "A picture gallery for this server on the player page. No Apply needed" },
  ]],
  ["Access", [
    { key: "whitelist_enabled", label: "Whitelist on", type: "bool", hint: "Only people on the list can join" },
    { key: "online_mode", label: "Online mode", type: "bool", hint: "Check accounts with Mojang. Leave on." },
  ]],
  ["Backups", [
    { key: "backup_every_hours", label: "Back up every (hours)", type: "number", min: 0, max: 168, hint: "0 = off. Skipped while the server sleeps with nothing new" },
    { key: "backup_keep_last", label: "Keep the latest", type: "number", min: 1, max: 100 },
    { key: "backup_keep_daily", label: "…plus one per day for (days)", type: "number", min: 0, max: 60 },
    { key: "backup_keep_weekly", label: "…plus one per week for (weeks)", type: "number", min: 0, max: 52 },
    { key: "backup_before_apply", label: "Back up before every Apply", type: "bool", hint: "Always on for pack updates is strongly advised" },
  ]],
  ["Advanced", [
    { key: "apply_quiet_minutes", label: "Apply when empty waits (minutes)", type: "number", min: 1, max: 240, hint: "How long nobody must be on before a queued Apply restarts the server. Needs no Apply itself" },
    { key: "extra_env", label: "Extra environment (KEY=value per line)", type: "env", hint: "Anything else the itzg image supports" },
  ]],
];

const CUSTOM_MEMORY_HINT = "Big 1.7.10 packs such as GregTech New Horizons want at least 6 GB, plus about 0.5 GB for each extra player early on and 1 GB each in the late game.";
function lockedField(f, value, hint) {
  const shown = f.type === "csv" ? (value || []).join(", ") : f.type === "env" ? Object.entries(value || {}).map(([k, v]) => `${k}=${v}`).join(", ")
    : f.type === "bool" ? (value ? "on" : "off") : value ?? "";
  return `<label class="locked">${esc(f.label)}<input id="f-${f.key}" name="${f.key}" type="text" value="${esc(shown)}" disabled aria-disabled="true">${hint}</label>`;
}

function fieldHtml(f, value) {
  const html = fieldHtmlInner(f, value);
  const tag = (f.only ? ` data-only="${f.only}" hidden` : "") + (f.hideFor ? ` data-hide-for="${f.hideFor}"` : "");
  return tag ? html.replace(/^<label/, `<label${tag}`) : html;
}

// Fields that belong to one server type only (data-only) or that a type cannot use (data-hide-for).
// `switching` = the admin just changed the type, so also move the dependent values to sensible ones.
// A section's form holds only some of the fields, so the type comes from the form if it has it, else from the draft or saved settings.
const effectiveType = (form) => (form.elements.type ? form.elements.type.value : (Drafts.raw(S.current, "type") ?? S.detail.settings.type));
const fieldDef = (key) => FIELDS.flatMap(([, fs]) => fs).find((f) => f.key === key);
// Put a value on a field the open form does not show: it goes straight into the draft.
function draftField(key, raw) {
  const f = fieldDef(key);
  Drafts.edit(S.current, key, raw, rawOfField(f, S.detail.settings[key]));
}
function applyTypeUi(form, switching = false) {
  const t = effectiveType(form);
  form.querySelectorAll("[data-only]").forEach((el) => { el.hidden = el.dataset.only !== t; });
  form.querySelectorAll("[data-hide-for]").forEach((el) => { el.hidden = el.dataset.hideFor.split(",").includes(t); });
  const mem = form.elements.memory_gb;
  if (mem && !form.querySelector("[data-memory-hint]")) {
    const small = document.createElement("small");
    small.dataset.memoryHint = "1";
    small.textContent = CUSTOM_MEMORY_HINT;
    mem.closest("label").append(small);
  }
  const hint = form.querySelector("[data-memory-hint]");
  if (hint) hint.hidden = t !== "CUSTOM";
  if (t !== "CUSTOM") return;
  if (form.elements.java) { if (["auto", "latest"].includes(form.elements.java.value)) { form.elements.java.value = "21"; draftField("java", "21"); } }
  else if (["auto", "latest"].includes(Drafts.raw(S.current, "java") ?? S.detail.settings.java)) draftField("java", "21");
  if (form.elements.live_map) form.elements.live_map.checked = false;
  else if (switching && (Drafts.raw(S.current, "live_map") ?? S.detail.settings.live_map)) draftField("live_map", false);
  if (switching) {
    if (mem) { if (Number(mem.value) < 6) mem.value = 6; }
    else if (Number(Drafts.raw(S.current, "memory_gb") ?? S.detail.settings.memory_gb) < 6) draftField("memory_gb", "6");
  }
}

function fieldHtmlInner(f, value) {
  const id = `f-${f.key}`;
  const locked = isMod() && (S.me.blocked_settings || []).includes(f.key);     // only admins may change these
  const hint = locked ? `<small>Only an admin can change this.</small>` : f.hint ? `<small>${esc(f.hint)}</small>` : "";
  if (locked) return lockedField(f, value, hint);
  if (f.type === "bool") {
    return `<label class="check"><input type="checkbox" id="${id}" name="${f.key}" ${value ? "checked" : ""}>
      <span><b>${esc(f.label)}</b>${hint}</span></label>`;
  }
  if (f.type === "select") {
    const opts = f.options.map((o) => `<option ${o === value ? "selected" : ""}>${esc(o)}</option>`).join("");
    return `<label>${esc(f.label)}<select id="${id}" name="${f.key}">${opts}</select>${hint}</label>`;
  }
  if (f.type === "textarea") {
    return `<label style="grid-column:1/-1">${esc(f.label)}<textarea id="${id}" name="${f.key}" rows="2" maxlength="300">${esc(value || "")}</textarea>${hint}</label>`;
  }
  if (f.type === "csv") {
    return `<label>${esc(f.label)}<input id="${id}" name="${f.key}" type="text" value="${esc(typeof value === "string" ? value : (value || []).join(", "))}">${hint}</label>`;
  }
  if (f.type === "env") {
    const text = typeof value === "string" ? value : Object.entries(value || {}).map(([k, v]) => `${k}=${v}`).join("\n");
    return `<label style="grid-column:1/-1">${esc(f.label)}<textarea id="${id}" name="${f.key}" rows="3">${esc(text)}</textarea>${hint}</label>`;
  }
  const cap = f.key === "memory_gb" && isMod() ? S.me.max_memory_gb || 0 : 0;     // an admin may have capped this person's RAM
  const max = cap && Number(value) <= cap ? cap : f.max;                           // already above the cap: don't block other edits
  const extra = f.type === "number" ? `step="${f.step || 1}" min="${f.min ?? ""}" max="${max ?? ""}"` : "";
  const capNote = cap ? `<small>Your limit is ${cap} GB per server.</small>` : "";
  return `<label>${esc(f.label)}<input id="${id}" name="${f.key}" type="${f.type}" ${extra} value="${esc(value ?? "")}">${hint}${capNote}</label>`;
}

function readForm(form, base) {
  const out = { ...base };
  for (const [, fields] of FIELDS) {
    for (const f of fields) {
      if (isMod() && (S.me.blocked_settings || []).includes(f.key)) continue;   // left exactly as it is
      const el = form.elements[f.key];
      if (!el) continue;
      out[f.key] = coerceField(f, f.type === "bool" ? el.checked : el.value);
    }
  }
  return out;
}

// ---- time zones -----------------------------------------------------------------
const BROWSER_TZ = (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"; } catch { return "UTC"; } })();
function tzOptions(selected) {
  let zones = [];
  try { zones = Intl.supportedValuesOf("timeZone"); } catch { /* old browser */ }
  zones = [...new Set(["UTC", ...zones, selected, BROWSER_TZ].filter(Boolean))].sort((a, b) => (a === "UTC" ? -1 : b === "UTC" ? 1 : a.localeCompare(b)));
  return zones.map((z) => `<option value="${esc(z)}" ${z === selected ? "selected" : ""}>${esc(z.replace(/_/g, " "))}${z === BROWSER_TZ ? " (this device)" : ""}</option>`).join("");
}

// ---- state ------------------------------------------------------------------
const isMod = () => S.me?.role === "moderator";           // staff who may run only the servers they were given
// Tabs a moderator can open, and the permission each one needs (none = always).
const MOD_TABS = { overview: "", health: "", stats: "", console: "", history: "", backups: "", settings: "settings", people: "people",
                   pack: "versions_packs", updates: "versions_packs", world: "world", map: "world", files: "files", compose: "advanced", tasks: "schedule" };
const can = (perm) => !isMod() || !perm || (S.me.perms || []).includes(perm);
const S = { me: null, servers: [], current: null, tab: "overview", detail: null, timer: null };

// ---- boot / gate --------------------------------------------------------------
function renderOutboundNotice(notice) {
  const box = $("#outbound-upgrade");
  box.hidden = !notice?.items?.length;
  if (box.hidden) { box.innerHTML = ""; return; }
  box.innerHTML = `<div class="b-text">${icon("alert")}<div><b>Review outbound integrations after upgrading</b>
    <p>${esc(notice.guidance)}</p><ul>${notice.items.map((item) => `<li><b>${esc(item.label)}</b>: <code>${esc(item.origin)}</code><p>${esc(item.reason)}</p></li>`).join("")}</ul>
    <button class="small" data-reviewed>I've reviewed this</button></div></div>`;
  $("[data-reviewed]", box).onclick = async () => {
    try { await api("POST", "/api/outbound-policy/notice/dismiss"); renderOutboundNotice(null); }
    catch (e) { toast(e.message, true); }
  };
}

async function boot() {
  const st = await api("GET", "/api/state");
  S.me = st;
  document.body.dataset.role = st.role || "";
  renderUpdateBanner(st.update);
  renderOutboundNotice(st.outbound_upgrade_notice);
  document.body.dataset.perms = (st.perms || []).join(" ");        // CSS shows buttons a moderator's permissions allow
  const invite = (location.hash.match(/^#admin-invite=([\w-]+)$/) || [])[1];
  if (invite && !st.setup_needed) {
    $("#app").hidden = true;
    $("#gate").hidden = false;
    $("#setup-form").hidden = $("#login-form").hidden = true;
    const form = $("#admin-invite-form");
    form.hidden = false;
    form.dataset.token = invite;
    try {
      const r = await api("POST", "/api/admin-invite", { token: invite });
      $("[data-title]", form).textContent = r.reset ? "Choose a new password" : "Welcome to Mudhut";
      $("[data-intro]", form).innerHTML = r.reset
        ? `Pick a new password for <b>${esc(r.username)}</b>. Your old one stops working, and other devices are signed out.`
        : `You've been made an admin. Pick a password for <b>${esc(r.username)}</b>; you'll sign in with that name.`;
    } catch (e) {
      $("[data-title]", form).textContent = "This link doesn't work";
      $("[data-intro]", form).textContent = e.message;
      form.querySelectorAll("label, button").forEach((x) => (x.hidden = true));
    }
    return;
  }
  $("#admin-invite-form").hidden = true;
  if (st.setup_needed || !st.user) {
    $("#app").hidden = true;
    $("#gate").hidden = false;
    $("#setup-form").hidden = !st.setup_needed;
    if (st.setup_needed) $("#setup-form [data-tz]").innerHTML = tzOptions(BROWSER_TZ);
    $("#login-form").hidden = st.setup_needed;
    clearInterval(S.timer);
    return;
  }
  $("#gate").hidden = true;
  $("#app").hidden = false;
  $("#docker-off").hidden = st.docker;
  $("#domain-btn").innerHTML = `${icon("gear")}<span class="label">${esc(isMod() ? "Account" : "Mudhut settings")}</span>`;
  $("#who").textContent = st.user || "";
  await refreshList();
  if (st.save_recovery_pending?.length) toast(`World saving still needs recovery on: ${st.save_recovery_pending.join(", ")}. Mudhut will retry; check these servers before playing.`, true);
  clearInterval(S.timer);
  S.timer = setInterval(() => { refreshList(); refreshSuggestions(); if (S.current && TOP_OF[S.tab] === "overview") loadDetail(false);
    if (S.view === "home" && !dlg.open) showHome(true);
    if (S.view === "containers" && $("#ct") && !dlg.open && Date.now() - (S.ctAt || 0) > 30000) showContainers(true); }, 10000);
  renderNewsButton(true);
  $("#all-btn").onclick = () => { $("#players-btn").classList.remove("active"); showContainers(); };
  $("#home-btn").onclick = (e) => { e.preventDefault(); showHome(); };
  $("#overview-btn").onclick = () => showHome();
  $("#players-btn").onclick = showPlayers;
  $("#sugg-btn").onclick = showSuggestions;
  refreshSuggestions();
  $("#menu-btn").onclick = () => Shell.drawer(!document.body.classList.contains("nav-open"));
  $("#nav-scrim").onclick = () => Shell.drawer(false);
  $("#sidebar").addEventListener("click", (e) => { if (e.target.closest("#overview-btn, #players-btn, #sugg-btn, #all-btn, #home-btn, #domain-btn, #news-btn")) Shell.drawer(false); });
  if (!S.current) { const r0 = Route.parse(location.hash); NAV.seed(Route.href(r0)); await applyRoute(r0); NAV.sync(true); }
  S.routed = true;      // moderators land on their first server (see showHome)
}

function gateForm(form, handler) {
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $("[data-error]", form);
    err.textContent = "";
    const btn = $("button[type=submit]", form);
    btn.disabled = true;
    try { await handler(Object.fromEntries(new FormData(form))); await boot(); }
    catch (ex) { err.textContent = ex.message; }
    finally { btn.disabled = false; }
  });
}
gateForm($("#setup-form"), (d) => api("POST", "/api/setup", { ...d, eula: d.eula === "on" }));
gateForm($("#login-form"), async (d) => {
  const r = await api("POST", "/api/login", d);
  if (r.need_code) {      // right password, but this admin has two-factor sign-in on
    $("#login-code").hidden = false;
    $("#login-form [name=code]").focus();
    throw new Error("Enter the code from your authenticator app.");
  }
  $("#login-code").hidden = true;
  $("#login-form [name=code]").value = "";
});
gateForm($("#admin-invite-form"), async (d) => {
  if (d.password !== d.password2) throw new Error("The passwords don't match");
  const r = await api("POST", "/api/admin-invite", { token: $("#admin-invite-form").dataset.token, password: d.password });
  history.replaceState(null, "", "/");
  if (r.sign_in) toast("Password changed - now sign in with your code");
});

$("#logout-btn").onclick = async () => { await api("POST", "/api/logout"); Drafts.clearAll(); S.current = null; S.routed = false; boot(); };
$("#domain-btn").onclick = () => openSettingsDialog(isMod() ? "security" : "general");

// ---- server list ------------------------------------------------------------------
async function refreshList() {
  S.servers = await api("GET", "/api/servers");
  for (const s of S.servers) if (S.playersOn && s.id in S.playersOn) s.players = S.playersOn[s.id];
  const ul = $("#server-list");
  ul.innerHTML = sidebarRows(S.servers, S.current, !!S.notRunningOpen);
  $("#empty-title").textContent = S.servers.length ? "Pick a server" : "Welcome to Mudhut";
  $("#empty-text").textContent = S.servers.length ? "Choose a server on the left, or add another." : "Add your first server - start a fresh world or import one you already have.";
  ul.querySelectorAll("button[data-id]").forEach((b) => (b.onclick = () => { Shell.drawer(false); select(b.dataset.id); }));
  const fold = $("[data-fold]", ul);
  if (fold) fold.onclick = () => { S.notRunningOpen = !S.notRunningOpen; refreshList(); };
  if (S.routed) NAV.sync();      // the open server may have been removed (or taken from a moderator)
}

async function select(id, key = "overview") {
  S.current = id;
  S.view = null;
  $("#all-btn").classList.remove("active"); $("#overview-btn").classList.remove("active"); $("#sugg-btn").classList.remove("active");
  $("#players-btn").classList.remove("active");
  S.tab = key;
  S.drawerOpen = false;
  S.tabLast = {};
  $("#server-list").querySelectorAll("button").forEach((b) => b.classList.toggle("active", b.dataset.id === id));
  NAV.sync();
  const el = $("#detail");
  if (el.dataset.sid !== id) {          // never leave the last server's buttons live while this one loads
    el.dataset.ready = ""; el.dataset.sid = "";
    el.innerHTML = `<p class="muted loading-line">${icon("restart", "spin")} Loading ${esc(serverName(id))}…</p>`;
  }
  await loadDetail(true);
}

// Every detail load is numbered: when you switch servers while one is still on its way (or the 10-second refresh
// overlaps a click), only the newest answer for the server you're on may land - otherwise the page showed one
// server while its buttons acted on another.
let detailSeq = 0;
async function loadDetail(full) {
  if (!S.current) return;
  const sid = S.current, seq = ++detailSeq;
  let d;
  try { d = await api("GET", `/api/servers/${sid}`); }
  catch (e) {
    if (seq !== detailSeq || sid !== S.current) return;
    if (full || !S.detail || S.detail.id !== sid) { $("#empty").hidden = true; $("#detail").hidden = false; loadFailed($("#detail"), e, () => loadDetail(true)); }
    else toast(e.message, true, e);
    return;
  }
  if (seq !== detailSeq || sid !== S.current) return;
  S.detail = d;
  $("#empty").hidden = true;
  $("#detail").hidden = false;
  const sameServer = $("#detail").dataset.ready && $("#detail").dataset.sid === sid;
  // A refresh that wasn't asked for by leaving (a job finishing, Apply elsewhere) must not redraw over unsaved edits:
  // update the live parts only. Leaving on purpose goes through the Save / Discard / Stay guard instead.
  if (full && sameServer && holdsEdits()) renderOverviewInPlace();
  else if (full || !sameServer) renderDetail();
  else renderOverviewInPlace();
}

// ---- detail ------------------------------------------------------------------
// Day to day first (is it OK, who is on, what is it saying), then what it is made of, then the setup tabs, Settings last.
const TABS = [["overview", "Overview", "activity"], ["health", "Health", "heart"], ["stats", "Stats", "chart"],
              ["console", "Console", "terminal"], ["people", "Access", "users"], ["backups", "Backups", "archive"],
              ["pack", "Modpack", "pack"], ["world", "World", "grid"], ["map", "Map", "map"], ["updates", "Updates", "restart"],
              ["tasks", "Schedule", "clock"], ["files", "Files", "folder"],
              ["history", "History", "clock"], ["compose", "Compose", "file"], ["settings", "Settings", "sliders"]];
// 0.52.0: six flat tabs (admin-shell.js: TOP_TABS, TOP_OF). Tab keys are unchanged, so every "go to Health" style
// jump elsewhere keeps working: Route.ofKey turns an old key into its address.
const visibleTops = () => TOP_TABS.filter((t) => !isMod() || Object.keys(MOD_TABS).some((k) => TOP_OF[k] === t && can(MOD_TABS[k])));
function currentHints() {
  const sid = S.current, c = OV[sid], ok = c && c.back && c.back.backups.find((b) => b.state === "ok");
  const d = { ...S.detail, warnings: (S.warnCount || {})[sid], last_backup_at: ok ? ok.created_at : undefined };
  return tabHints(d, S.servers.find((x) => x.id === sid) || {}, Drafts.count(sid));
}
// The tab bar is only rewritten when its HTML changes, so hover and focus survive the refresh.
function renderTabHints() {
  const nav = $("#detail .m-tabs");
  if (!nav || !S.detail || S.detail.id !== S.current) return;
  const html = tabsHtml(S.current, TOP_OF[S.tab] || "overview", currentHints(), visibleTops());
  if (S.tabsHtml === html) return;
  S.tabsHtml = html;
  nav.outerHTML = html;
}

function fieldLabel(key) {
  for (const [, fields] of FIELDS) for (const f of fields) if (f.key === key) return f.label;
  return { pack_source: "Modpack", modrinth_project: "Modrinth pack", modrinth_version: "Pack version",
           cf_slug: "CurseForge pack", cf_file_id: "Pack version", pack_url: "packwiz URL", custom_mods: "Pack mods", pack_snapshot: "Pack snapshot", pack_notice: "Server list note", subdomain: "Address", old_addresses: "Old addresses", address: "Address (new domain)" }[key] || key;
}

// On a phone the tabs are one scrolling row: bring the open one into view so you can see where you are.
function renderDetail() {
  if (!S.detail || S.detail.id !== S.current) return;    // the right server's answer is still on its way
  S.unsaved = null;                                       // Files sets it again when it opens; the settings draft lives in Drafts
  S.flushDraft = null;
  const d = S.detail, s = d.settings;
  const el = $("#detail");
  el.dataset.ready = "1";
  el.dataset.sid = S.current;
  S.tabSeq = (S.tabSeq || 0) + 1;       // tabs that wait on the network compare against this (tabGone)
  S.tabsHtml = null;
  const kind = s.type || "server";
  el.innerHTML = `
    <div class="m-spage">
      <nav class="m-crumb" aria-label="Breadcrumb"><a href="#home">Overview</a> / <a href="#home">Servers</a> / <b>${esc(s.name)}</b></nav>
      <div class="m-sh">
        ${tile(s.name, tileKind(s), null, true)}
        <div class="m-sh-text">
          <h1>${esc(s.name)}</h1>
          <p><span id="state-pill"></span><span class="sep"></span><span>${esc(kind.toLowerCase())} ${esc(s.version || "")}</span><span class="sep"></span>
            <span class="m-addr">${esc(d.address)}<button id="copy-addr" title="Copy address" aria-label="Copy address">${icon("copy")}</button></span></p>
        </div>
      </div>
      <div id="jobstrip"></div>
      <div id="interrupted"></div>
      <div id="healthnote"></div>
      ${tabsHtml(S.current, TOP_OF[S.tab] || "overview", currentHints(), visibleTops())}
      <div id="tab-head"></div>
      <div id="tab"></div>
    </div>
    <div class="m-above" id="m-above"><div id="pf-note" class="small"></div><div id="bar-error"></div></div>
    <div class="m-drawer" id="console-drawer" hidden></div>
    <div class="m-bar" id="m-bar" role="region" aria-label="Server controls">
      <div class="m-bar-s" id="bar-state"></div>
      <div class="m-bar-g"><span id="power" class="m-bar-power"></span>
        <button type="button" class="m-b" id="bar-backup" title="Back up now">${icon("archive")}<span class="label">Backup now</span></button>
        <button type="button" class="m-b" id="bar-console" aria-expanded="false" title="Open the live console over this page">${icon("terminal")}<span class="label">Console</span></button></div>
      <div class="m-bar-save" id="pending"></div>
    </div>`;
  $("#copy-addr").onclick = (e) => {
    const b = e.currentTarget;   // gone once the promise resolves
    navigator.clipboard.writeText(d.address).then(() => {
      b.innerHTML = icon("check"); b.classList.add("copied");
      setTimeout(() => { b.innerHTML = icon("copy"); b.classList.remove("copied"); }, 1500);
    });
  };
  S.tabsHtml = tabsHtml(S.current, TOP_OF[S.tab] || "overview", currentHints(), visibleTops());
  if (TOP_OF[S.tab] === "console") S.drawerOpen = false;      // one live console at a time: the Console tab is it
  $("#bar-console").hidden = TOP_OF[S.tab] === "console";
  $("#bar-console").onclick = () => toggleConsoleDrawer(!S.drawerOpen);
  $("#bar-backup").onclick = backupNow;
  renderPower();
  renderInterrupted();
  renderPending();
  renderHealthNote();
  if (d.job) followJobOnce(d.job);
  (({ overview: overviewPage, health: overviewPage, stats: overviewPage, history: overviewPage, content: contentPage,
     map: () => contentPart("map"), world: () => contentPart("world"), pack: () => contentPart("pack"), settings: tabSettings, people: tabPeople,
     updates: () => contentPart("updates"), backups: tabBackups, console: tabConsole, tasks: tabSettings, files: () => contentPart("files"), compose: tabSettings })[S.tab] || overviewPage)();
  if (S.drawerOpen) toggleConsoleDrawer(true);
  watchBarHeight();
  NAV.sync();
}

// The bar can wrap to two or three rows on a phone, so the page keeps its height as room underneath (--bar-h).
function watchBarHeight() {
  const bar = $("#m-bar");
  if (S.barWatch) S.barWatch.disconnect();
  if (!bar || !window.ResizeObserver) return;
  const set = () => document.documentElement.style.setProperty("--bar-h", `${bar.offsetHeight}px`);
  S.barWatch = new ResizeObserver(set);
  S.barWatch.observe(bar);
  set();
}

async function backupNow() {
  const btn = $("#bar-backup"), sid = S.current;
  btn.disabled = true;
  try { const job = await api("POST", `/api/servers/${sid}/backups`); following.add(job.id); await followJob(job); if (S.current === sid && S.tab === "backups") tabBackups(); }
  catch (e) { toast(e.message, true); }
  if (btn.isConnected) btn.disabled = false;
}

// The live console, over any tab. Only one exists at a time: on the Console tab the button is hidden.
function toggleConsoleDrawer(open) {
  S.drawerOpen = !!open && TOP_OF[S.tab] !== "console";
  const dr = $("#console-drawer"), btn = $("#bar-console");
  if (!dr) return;
  dr.hidden = !S.drawerOpen;
  if (btn) btn.setAttribute("aria-expanded", String(S.drawerOpen));
  if (S.drawerOpen) tabConsole(dr);
  else { dr.innerHTML = ""; if (TOP_OF[S.tab] !== "console") clearInterval(CONSOLE_TIMER); }
}

// Content: a grid of cards; one card's renderer fills the page at a time, under a "Back to Content" link.
function contentPage() {
  const cards = contentCards(S.detail, can);
  $("#tab-head").innerHTML = "";
  $("#tab").innerHTML = contentGridHtml(S.current, cards);
}
const CONTENT_RENDER = { pack: () => tabPack(), updates: () => tabUpdates(), world: () => tabWorld(), map: () => tabMap(), files: () => tabFiles() };
function contentPart(key) {
  const cards = contentCards(S.detail, can);
  if (!cards.some((c) => c.part === key)) { applyRoute(Route.ofKey(S.current, "content")); return; }      // not for this server or person
  $("#tab-head").innerHTML = `<p class="m-back"><a href="#s/${encodeURIComponent(S.current)}/content">&larr; Back to Content</a></p>`;
  CONTENT_RENDER[key]();
}

// Summaries and graphs come before Health's event list and History.
function overviewPage() {
  const secs = [["ov-cards", ""], ["ov-graphs", "stats"], ["ov-health", "health"], ["ov-history", "history"]]
    .filter(([, key]) => !key || can(MOD_TABS[key]));
  $("#tab").innerHTML = secs.map(([id]) => `<section id="${id}" class="m-sec"></section>`).join("");
  tabOverview($("#ov-cards"));
  if ($("#ov-health")) tabHealth($("#ov-health"));
  if ($("#ov-graphs")) tabStats($("#ov-graphs"));
  if ($("#ov-history")) tabHistory($("#ov-history"), true);
  const to = { health: "#ov-health", stats: "#ov-graphs", history: "#ov-history" }[S.tab];
  if (to && $(to)) requestAnimationFrame(() => $(to) && $(to).scrollIntoView());
}

// A tab that waited on the network checks this before drawing: true when you have since switched server or tab
// (renderDetail ran again), so an old answer never lands on the new page.
const tabGone = (seq) => seq !== S.tabSeq;

// ---- unsaved edits: Save / Discard / Stay before anything takes you away ------------------------------
// A form with edits sets S.unsaved = { count(), save(), where }. One capturing click handler covers every way
// out (server list, tabs, the sidebar, "Open" buttons), so no navigation code needs to remember to ask.
const unsavedCount = () => { const p = pendingSave(); return p ? p.count() : 0; };
const LEAVE_SEL = "#server-list button[data-id], #detail .m-tabs a, #all-btn, #home-btn, #overview-btn, #players-btn, #sugg-btn, #domain-btn, [data-goto], [data-srv], [data-home-tab], #logout-btn";
let leaveBypass = false;
// Saving redraws the page, so the button that was clicked may have been replaced by an identical new one.
function refind(el) {
  if (el.isConnected) return el;
  const d = el.dataset, q = (s) => document.querySelector(s);
  return (el.id && q(`#${CSS.escape(el.id)}`))
    || (d.tab && q(`#detail .m-tabs [data-tab="${CSS.escape(d.tab)}"]`))
    || (d.id && q(`#server-list [data-id="${CSS.escape(d.id)}"]`)) || (d.goto && q(`[data-goto="${CSS.escape(d.goto)}"]`)) || el;
}
function askLeave() {
  return new Promise((resolve) => {
    let d = $("#leave-dlg");
    if (!d) {
      d = document.createElement("dialog"); d.id = "leave-dlg"; d.className = "leave-dlg";
      document.body.appendChild(d);
    }
    const n = unsavedCount(), pend = pendingSave();
    d.innerHTML = `<h3 style="margin-top:0">${icon("alert")} Save your changes?</h3>
      <p>You have ${plural(n, "unsaved change")} in <b>${esc(pend.where)}</b>. If you leave now ${n === 1 ? "it is" : "they are"} lost.</p>
      <div class="form-actions"><button class="ghost" data-a="stay">Stay here</button>
        <button class="ghost danger" data-a="discard">Discard</button>
        <button class="primary" data-a="save">${icon("check")}Save and continue</button></div>`;
    const done = (a) => { d.close(); resolve(a); };
    d.querySelectorAll("[data-a]").forEach((b) => (b.onclick = () => done(b.dataset.a)));
    d.oncancel = (e) => { e.preventDefault(); done("stay"); };
    d.showModal();
    d.querySelector('[data-a="save"]').focus();
  });
}
document.addEventListener("click", async (e) => {
  if (leaveBypass) return;
  const target = e.target.closest && e.target.closest(LEAVE_SEL);
  if (!target || !unsavedCount()) return;
  if (target.closest("#detail .m-tabs") && (target.dataset.tab === TOP_OF[S.tab] || pendingSave().draft)) return;      // the tab you're on; and a settings draft survives tab changes
  e.preventDefault(); e.stopImmediatePropagation();
  const a = await askLeave();
  if (a === "stay") return;
  if (a === "save" && !(await pendingSave().save())) return;      // the error is shown beside the Save button
  if (a === "discard") { Drafts.clear(S.current); }
  S.unsaved = null;
  leaveBypass = true;
  try { refind(target).click(); }
  finally { leaveBypass = false; }
}, true);
window.addEventListener("beforeunload", (e) => { if (unsavedCount()) { e.preventDefault(); e.returnValue = ""; } });

// ---- addresses: every page has a hash route (admin-shell.js: Route, Nav) ----------------------------------------
function currentRoute() {
  if (S.current) return Route.ofKey(S.current, S.tab, S.settingsSec);
  return { home: { view: "home" }, containers: { view: "containers" }, people: { view: "people" }, requests: { view: "requests" },
    settings: S.settingsSection ? { view: "settings", section: S.settingsSection } : { view: "settings" } }[S.view] || { view: "home" };
}
// What a moderator may open: the old tab keys they hold the permission for, and the Settings sections.
function routePerm() {
  const tabs = new Set(Object.keys(MOD_TABS).filter((k) => can(MOD_TABS[k])));
  const sections = new Set(Object.keys(SECTION_PERM).filter((k) => SECTION_PERM[k] !== null && can(SECTION_PERM[k])));
  return { tabs, sections };
}
const fullPerm = () => ({ tabs: new Set(Object.keys(MOD_TABS)), sections: new Set(Object.keys(SECTION_PERM)) });
function applyRoute(r) {
  if (r.view === "server" && !S.servers.some((s) => s.id === r.id)) return showHome();      // unknown, or not given to this moderator
  if (r.view === "server") r = Route.allowed(r, isMod() ? routePerm() : fullPerm());      // an unknown tab, part or section goes to the first real one
  if (isMod() && r.view !== "server" && r.view !== "settings") return showHome();
  if (r.view === "server") {
    const key = Route.keyOf(r);
    S.settingsSec = r.section || null;
    if (S.current === r.id && S.detail && S.detail.id === r.id && $("#detail").dataset.sid === r.id) { S.tab = key; renderDetail(); return; }
    return select(r.id, key);
  }
  if (r.view === "people") return showPlayers();
  if (r.view === "requests") return showSuggestions();
  if (r.view === "containers") return showContainers();
  if (r.view === "settings") return openSettingsDialog(r.section);
  return showHome();
}
async function askLeaveAndSave() {
  const a = await askLeave();
  if (a === "save" && !(await pendingSave().save())) return "stay";      // the error is shown beside the Save button
  return a;
}
const NAV = Nav.create({
  current: currentRoute,
  apply: applyRoute,
  write: (href, replace) => history[replace ? "replaceState" : "pushState"](null, "", href),
  unsaved: unsavedCount,
  ask: askLeaveAndSave,
  drop: (leaving) => { S.unsaved = null; S.flushDraft = null; if (leaving) Drafts.clear(S.current); },
  strict: () => !!(S.unsaved && !S.unsaved.draft && S.unsaved.count() > 0),      // an editor's unsaved text is lost by ANY page change
  known: (id) => S.servers.some((s) => s.id === id),
});
window.addEventListener("hashchange", () => { if (S.me && S.me.user && !$("#app").hidden) NAV.onHashChange(location.hash); });

// A job started elsewhere (scheduler, another tab) - follow it once.
const following = new Set();
function followJobOnce(job) {
  if (following.has(job.id)) { showJob(job); return; }
  following.add(job.id);
  followJob(job);
}

function renderOverviewInPlace() {
  renderPower();
  renderInterrupted();
  renderPending();
  renderHealthNote();
  renderTabHints();
  // Only the stat cards redraw: Health, the graphs and the history keep what they show (and any open history).
  if (TOP_OF[S.tab] === "overview") { const host = $("#ov-cards"); if (host) tabOverview(host); }
}

function renderPower() {
  const st = S.detail.status.state;
  const running = st === "running";
  const stuck = st === "restarting" || st === "paused";   // crash loop: Stop is the way out
  const ph = phaseOf(S.detail.status);
  const sp = $("#state-pill");
  if (sp) sp.innerHTML = `<span class="dot ${esc(ph)}"></span>${esc(PHASE_TEXT[ph] || ph)}`;
  const never = (S.detail.pending || [])[0] === "(never applied)";
  const box = $("#power");
  const html = never
    ? `<button type="button" class="m-b go" id="apply-btn">${icon("play")}<span class="label">Create and start</span></button>`
    : `<button type="button" class="m-b" data-act="start" title="Start" ${running || st === "missing" || st === "unknown" ? "disabled" : ""}>${icon("play")}<span class="label">Start</span></button>
    <button type="button" class="m-b" data-act="restart" title="Restart" ${!running ? "disabled" : ""}>${icon("restart")}<span class="label">Restart</span></button>
    <button type="button" class="m-b warn" data-act="stop" title="Stop" ${!(running || stuck) ? "disabled" : ""}>${icon("stop")}<span class="label">Stop</span></button>`;
  if (Bar.draw(html, box)) {
    box.querySelectorAll("button[data-act]").forEach((b) => (b.onclick = () => power(b.dataset.act, b)));
    const create = $("#apply-btn", box);
    if (create) create.onclick = () => applyNow(false);
  }
  const started = ph === "running" && S.detail.status.started_at ? ` · up ${ago(S.detail.status.started_at)}` : "";
  Bar.draw(`<span class="dot ${esc(ph)}"></span><b>${esc(S.detail.settings.name)}</b><small>${esc(PHASE_TEXT[ph] || ph)}${esc(started)}</small>`, $("#bar-state"));
}

async function power(act, btn) {
  btn.disabled = true;
  const box = $("#power"), sid = S.current;
  inlineError(box, null);
  try {
    await api("POST", `/api/servers/${sid}/power/${act}`);
    toast(act === "stop" ? "Stopping - saving the world first" : `${act[0].toUpperCase() + act.slice(1)} sent`);
    setTimeout(() => { if (box.isConnected) box.__barHtml = null; loadDetail(false); refreshList(); }, 1500);   // redraw even if the state looks the same
  } catch (e) {
    btn.disabled = false;
    if (sid !== S.current || !box.isConnected) return;
    const again = () => { const b = $(`#power [data-act="${act}"]`); if (b && !b.disabled) power(act, b); };
    inlineError(box, friendlyError(`${act[0].toUpperCase() + act.slice(1)} didn't work: ${e.message}`, e.tech || TECH.get(e.message)), again);
  }
}

// Jobs a Mudhut restart cut off: say what was happening and what to do, until dismissed.
function renderInterrupted() {
  const box = $("#interrupted");
  if (!box) return;
  const list = S.detail.interrupted || [];
  box.innerHTML = list.map((j) => `<div class="banner bad"><div class="b-text">${icon("alert")}<div>
      <b>${esc(j.kind[0].toUpperCase() + j.kind.slice(1))} didn't finish - Mudhut restarted while it was running</b>
      <div class="small">${esc(j.recovery)}</div>
      <div class="muted small">Started ${new Date(j.started * 1000).toLocaleString()}</div></div></div>
    <button class="ghost small" data-dismiss="${j.id}">${icon("check")}Got it</button></div>`).join("");
  box.querySelectorAll("[data-dismiss]").forEach((b) => (b.onclick = async () => {
    try { await api("POST", `/api/jobs/${b.dataset.dismiss}/dismiss`); S.detail.interrupted = list.filter((j) => j.id !== +b.dataset.dismiss); renderInterrupted(); }
    catch (e) { toast(e.message, true); }
  }));
}

function renderPending() {
  const box = $("#pending");
  if (!box || !S.detail) return;
  const state = saveState(Drafts.count(S.current), S.detail);
  const html = saveAreaHtml(state, S.detail, { label: fieldLabel, canSave: can(MOD_TABS.settings) });
  if (state.kind === "pending") showPreflightNote(); else { const n = $("#pf-note"); if (n) n.textContent = ""; }
  if (!Bar.draw(html, box)) return;
  const on = (sel, fn) => { const b = $(sel, box); if (b) b.onclick = fn; };
  on("#bar-discard", discardDraft);
  on("#bar-save", saveDraft);
  on("#bar-saveapply", () => saveAndApply({ save: saveDraft, apply: () => applyNow(false), showError: (e) => toast(e.message, true) }));
  on("#apply-btn", () => applyNow(false));
  on("#queue-btn", () => applyNow(true));
  on("#test-btn", testFirst);
  on("#unqueue-btn", async () => {
    try { await api("DELETE", `/api/servers/${S.current}/apply/queue`); toast("Queue cancelled - the changes are still saved"); await loadDetail(true); }
    catch (e) { toast(e.message, true); }
  });
}

// "Will this start?": the saved settings on a throwaway copy, before Apply touches the real server.
async function showPreflightNote() {
  const sid = S.current, el = $("#pf-note");
  if (!el) return;
  let r;
  try { r = await api("GET", `/api/servers/${sid}/preflight`); } catch { return; }
  if (S.current !== sid || !$("#pf-note")) return;
  const when = agoAt(r ? r.at : 0);
  const gb = S.detail.settings.memory_gb;
  el.className = "small " + (r && r.current ? (r.ok ? "ok-text" : "bad-text") : "muted");
  el.textContent = !r ? `Not tried yet. Test first uses up to ${gb} GB for a few minutes.`
    : r.ok && r.current ? `Tried ${when}: these exact changes start fine on a test copy.`
    : r.ok ? `Tried ${when} and it started, but you have changed things since - test again.`
    : `${r.current ? "Tried" : "An older try"} ${when} and it would NOT start: ${(r.note || "").split("\n")[0]}`;
}

async function testFirst() {
  const sid = S.current, btn = $("#test-btn"), gb = S.detail.settings.memory_gb;
  if (!confirm(`Test these changes first?\n\nA throwaway copy is started with the saved changes (a new small world, plus your config and own mod files) - no players can join it - `
    + `and removed afterwards. It uses up to ${gb} GB of memory for a few minutes; the real server keeps running.`)) return;
  btn.disabled = true;
  try { const job = await api("POST", `/api/servers/${sid}/preflight`); following.add(job.id); await followJob(job); }
  catch (e) { toast(e.message, true); }
  if (S.current === sid) { await loadDetail(true); }
}

function renderHealthNote() {
  const box = $("#healthnote");
  const h = (S.servers.find((x) => x.id === S.current) || {}).health;
  if (!box) return;
  if (!h || h === "ok" || S.tab === "health") { box.innerHTML = ""; return; }
  box.innerHTML = `<div class="banner ${h === "bad" ? "bad" : "warn"}"><div class="b-text">${icon("heart")}<div>
      <b>${h === "bad" ? "This server needs attention" : "Something's worth a look"}</b>
      <div class="muted small">Mudhut spotted problems in its logs and has suggestions.</div></div></div>
    <button id="to-health">${icon("heart")}Open Health</button></div>`;
  $("#to-health").onclick = () => { S.tab = "health"; renderDetail(); };
}

// Resolves true when the apply (or queueing) went through, false when it was declined or refused (the error is shown).
async function applyNow(queue = false) {
  const btn = $("#apply-btn") || { disabled: false };
  let ok = true;
  if (!queue && S.detail.players && S.detail.players.online > 0 &&
      !confirm(`${S.detail.players.online} player(s) online will be disconnected. Apply now?`)) return false;
  btn.disabled = true;
  try {
    const pack = S.detail.settings.pack_source === 'custom' ? await api('GET', `/api/servers/${S.current}/pack`) : null;
    const conflicts = pack?.problems.filter(p => p.kind === 'dependency') || [];
    let override = false;
    if (conflicts.length) {
      override = confirm(`${conflicts.map(p => p.problem).join('\n')}\n\nApply despite these dependency conflicts? The server or player pack may fail to start.`);
      if (!override) { btn.disabled = false; return false; }
    }
    let aside = false;
    if (pack?.stale?.length) {
      aside = confirm("These mod files are on the server but not in the pack:" + "\n\n" + pack.stale.join("\n") + "\n\n" +
        "If any of them is a NEWER version of a mod in your pack, the world may have been built with it. Setting it aside removes that mod's blocks from the world." + "\n\n" +
        "Set them aside now? (They are moved to .mudhut/old-mods, not deleted. Press Cancel to stop and review.)");
      if (!aside) { btn.disabled = false; return false; }
    }
    const q = [override ? 'override_dependencies=true' : '', aside ? 'set_aside_old=true' : ''].filter(Boolean).join('&');
    if (queue) {
      await api("POST", `/api/servers/${S.current}/apply/queue${q ? '?' + q : ''}`);
      toast(`Queued - it applies after ${S.detail.settings.apply_quiet_minutes || 15} quiet minutes`);
    } else {
      const job = await api("POST", `/api/servers/${S.current}/apply${q ? '?' + q : ''}`);
      await followJob(job, "Applied");
    }
  } catch (e) { toast(e.message, true); ok = false; }
  await loadDetail(true);
  refreshList();
  return ok;
}

// Poll a background job, showing its progress in the job strip.
async function followJob(job, doneText) {
  const sid = job.server_id;
  for (;;) {
    showJob(job);
    if (job.state !== "running") break;
    await new Promise((r) => setTimeout(r, 1200));
    try { job = await api("GET", `/api/jobs/${job.id}`); } catch { break; }
  }
  showJob(null);
  if (job.state === "ok") toast(doneText ? `${doneText} - ${job.message}` : job.message);
  else toast(`${job.kind} failed: ${job.message}`, true);
  if (S.current === sid && !(job.kind === "remove" && job.state === "ok")) loadDetail(true);
  return job;
}

function showJob(job) {
  const box = $("#jobstrip");
  if (!box) return;
  box.innerHTML = job && job.state === "running"
    ? `<div class="banner info"><span class="spinner"></span><b style="text-transform:capitalize">${esc(job.kind)}</b> <span class="muted">${esc(job.message)}</span></div>` : "";
}

// ---- will it fit?: memory for a new server or a bigger one ------------------------------------
const gbOf = (mb) => (mb / 1024).toFixed(1);
function fitText(p) {
  if (!p || !p.known) return { cls: "muted", text: "" };
  if (p.verdict === "ok") return { cls: "ok-text", text: `Fits: ${gbOf(p.now_left_mb)} GB to spare now, and ${gbOf(p.all_left_mb)} GB even if every sleeping server wakes up.` };
  if (p.verdict === "tight") return { cls: "warn-text", text: `Fits now (${gbOf(p.now_left_mb)} GB to spare), but if every sleeping server wakes up the machine would be ${gbOf(-p.all_left_mb)} GB short.` };
  return { cls: "bad-text", text: `Not enough memory right now: ${gbOf(-p.now_left_mb)} GB short. Stop a server or pick less memory.` };
}

// A line under a Memory field saying whether that much fits on this machine. Updates as the number changes.
function attachFitHint(form, serverId) {
  const mem = form && form.elements.memory_gb;
  if (!mem) return;
  const hint = document.createElement("small");
  hint.dataset.fit = "1";
  mem.closest("label").append(hint);
  let timer = 0, seq = 0;
  const check = async () => {
    const gb = Number(mem.value);
    if (!(gb >= 0.5)) { hint.textContent = ""; return; }
    const my = ++seq;
    try {
      const p = await api("GET", `/api/capacity?memory_gb=${encodeURIComponent(gb)}&server_id=${encodeURIComponent(serverId || "")}`);
      if (my !== seq) return;
      const t = fitText(p);
      hint.className = t.cls;
      hint.textContent = t.text;
    } catch { hint.textContent = ""; }
  };
  mem.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(check, 350); });
  check();
}

// Overview: the Getting started checklist - what a new install still needs before friends can join (getstarted.py).
const GS_ACTION = { settings: "Open settings", add: "Add a server", server: "Open it", players: "Add a player",
  recheck: "Check again", outside: "Check from the internet" };
async function overviewStart(root, data) {
  const box = $("#hm-start", root);
  if (!box) return;
  let g = data;
  if (!g) {     // the Overview is redrawn every 10 s: show the last answer at once so the page doesn't jump while asking
    if (S.gsLast) overviewStart(root, S.gsLast);
    try { g = await api("GET", "/api/getting-started"); } catch { return; }
  }
  S.gsLast = g;
  if (!box.isConnected) return;
  if (g.hidden) { box.hidden = true; return; }
  const all = g.done >= g.total;
  const mark = (st) => st === "done" ? `<span class="gs-mark done">${icon("check")}</span>`
    : st === "warn" ? `<span class="gs-mark warn">${icon("alert")}</span>` : `<span class="gs-mark todo"></span>`;
  const firstOpen = g.steps.find((x) => x.state !== "done" && !x.optional);
  const row = (x) => `<li class="gs-step ${esc(x.state)}${x === firstOpen ? " next" : ""}">${mark(x.state)}
      <div class="gs-text"><b>${esc(x.title)}</b>${x.optional ? ' <span class="muted small">optional</span>' : ""}
        <p class="muted small">${esc(x.detail)}</p></div>
      ${x.action ? `<button type="button" class="small${x === firstOpen ? " primary" : ""}" data-gs="${esc(x.key)}">${esc(GS_ACTION[x.action.kind] || "Open")}</button>` : ""}</li>`;
  box.hidden = false;
  box.innerHTML = `<details class="m-setup"${S.gsOpen ? " open" : ""}><summary><b>${all ? "You're all set" : "Getting started"}</b>
      <span class="m-prog" role="img" aria-label="${g.done} of ${g.total} done"><i style="width:${Math.round(100 * g.done / Math.max(1, g.total))}%"></i></span>
      <span>${g.done} of ${g.total} done${firstOpen ? ` · next: ${esc(firstOpen.title)}` : ""}</span><em>Steps</em></summary>
    <ol class="gs-list">${g.steps.map(row).join("")}</ol>
    <div class="gs-foot"><button type="button" class="m-b sm ghost" id="gs-hide">${all ? "Hide" : "Hide for now"}</button></div></details>`;
  box.querySelector("details").addEventListener("toggle", (e) => (S.gsOpen = e.target.open));
  $("#gs-hide", box).onclick = async () => {
    try { await api("PUT", "/api/getting-started", { hidden: true }); box.hidden = true; S.gsLast = null;
      toast("Hidden. Bring it back any time under Mudhut settings."); } catch (e) { toast(e.message, true); }
  };
  box.querySelectorAll("[data-gs]").forEach((b) => (b.onclick = async () => {
    const x = g.steps.find((s) => s.key === b.dataset.gs), a = x.action;
    if (a.kind === "settings") openSettingsDialog(x.key === "alerts" ? "alerts" : "general");
    else if (a.kind === "add") $("#add-btn").click();
    else if (a.kind === "players") showPlayers();
    else if (a.kind === "server") { await select(a.id); if (a.tab) { S.tab = a.tab; renderDetail(); } }
    else {
      b.disabled = true; b.textContent = a.kind === "outside" ? "Checking from the internet…" : "Checking…";
      try {
        const fresh = a.kind === "outside" ? await api("POST", "/api/getting-started/outside-check")
          : await api("GET", "/api/getting-started?fresh=1");
        overviewStart(root, fresh);
      } catch (e) { toast(e.message, true); b.disabled = false; b.textContent = GS_ACTION[a.kind]; }
    }
  }));
}

// Overview: how big a server would still fit, counting sleeping servers at what they really use.
async function overviewFit(root, data) {
  const box = $("#hm-fit", root);
  if (!box) return;
  let p = data;
  if (!p) {     // as overviewStart: paint the last reading first, then the new one
    if (S.fitLast) overviewFit(root, S.fitLast);
    try { p = await api("GET", "/api/capacity"); } catch { return; }
  }
  S.fitLast = p;
  if (!p.known || !box.isConnected) return;
  const word = { ok: "Room for more", tight: "Tight if everything wakes", full: "Memory is full" }[p.verdict];
  const lead = p.room_gb >= 1
    ? `A new server with up to <b>${esc(p.room_gb)} GB</b> would fit, even with every sleeping server awake.`
    : p.verdict === "full" ? "There's no free memory for another server right now."
    : "There isn't room for another server once the sleeping ones wake up.";
  const rows = p.servers.map((s) => `<li><span>${esc(s.name)}</span><span class="muted small">${s.running ? "awake" : "asleep"}</span>
      <b>${gbOf(s.counted_mb)} GB</b><span class="muted small">${s.from_history ? "most used this week" : "its limit (no history yet)"}</span></li>`).join("");
  box.hidden = false;
  box.innerHTML = `<div class="hm-head"><div><h2>${esc(word)}</h2><p class="sub">${lead}</p></div>
      <div class="big">${gbOf(p.available_mb)} GB<small>free now of ${gbOf(p.total_mb)}</small></div></div>
    <details class="fit-more"><summary class="small muted">How this is worked out</summary>
      <p class="small muted">Sleeping servers wake when someone joins, so each is counted at the most memory it used in the last week
        (${gbOf(p.asleep_mb)} GB for the ones asleep now). ${gbOf(p.margin_mb)} GB is always left for the machine itself.
        The Memory box on a server's settings says the same for that server.</p>
      ${rows ? `<ul class="fit-list">${rows}</ul>` : ""}</details>`;
}

// ---- find the mod that stops a server starting (Health tab) -----------------------------------
const FM_OUTCOME = { starts: "started", fails: "didn't start", unclear: "a mod was missing (can't tell)" };
function findmodResult(last) {
  if (!last) return "";
  if (last.state === "running") return `<p class="muted small">${icon("clock")} Running now - started ${esc(agoAt(last.started))}. ${last.rounds ? plural(last.rounds.length, "round") + " done." : ""}</p>`;
  if (last.state === "failed") return `<p class="bad-text small">The last try stopped: ${esc((last.error || "").split("\n")[0])}</p>`;
  const r = last.result || {};
  const when = `<span class="muted small">${esc(agoAt(last.finished))}</span>`;
  let body = `<p>${esc(r.text || "")}</p>`;
  if (r.kind === "found") {
    body = `<p class="callout">${icon("alert")} <b>${esc(r.title || r.culprit)}</b>${r.title ? ` <span class="muted small">(${esc(r.culprit)})</span>` : ""} stops it starting.</p>
      ${(r.with_titles || []).length ? `<p class="small muted">Switching it off also switches off what needs it: ${r.with_titles.map(esc).join(", ")}.</p>` : ""}
      <p class="small">${S.detail.settings.pack_source === "custom" ? "Remove it (or pick another version of it) on the <b>Pack</b> tab, then press Apply."
        : "Take it out of the server's <code>mods</code> folder (or swap it for another version), then start the server."}</p>`;
  } else if (r.kind === "narrowed") {
    body += `<ul class="small">${(r.suspect_titles || r.suspects || []).map((t) => `<li>${esc(t)}</li>`).join("")}</ul>`;
  }
  const rounds = (last.rounds || []).map((x, i) => `<li>Round ${i + 1}: ${esc(String(x.off))} mod${x.off === 1 ? "" : "s"} off - ${esc(FM_OUTCOME[x.outcome] || x.outcome)}</li>`).join("");
  return `<div class="fm-result"><h4>Last result ${when}</h4>${body}${rounds ? `<details><summary class="small muted">The rounds</summary><ul class="small muted">${rounds}</ul></details>` : ""}</div>`;
}

async function loadFindmod() {
  const box = $("#findmod-box"), sid = S.current;
  if (!box) return;
  let f;
  try { f = await api("GET", `/api/servers/${sid}/findmod`); } catch { return; }
  if (S.current !== sid || !box.isConnected) return;
  const s = S.detail.settings;
  if (!f.supported && /no mods/.test(f.why || "") && !f.last) return;   // nothing to look for: say nothing
  box.innerHTML = `<div class="card" style="margin-top:16px"><h3>${icon("pack")}Find the mod that stops it starting</h3>
    <p class="muted small">Mudhut starts throwaway copies of this server on a new, small world (your world is never touched and nobody can join them),
      switching mods off half at a time until one is left. Mods that need a switched-off mod go off with it.
      Each round takes about as long as a normal start, so a big pack can take half an hour or more, using up to ${esc(s.memory_gb)} GB while it runs.
      This server's own buttons wait until it's finished.</p>
    ${f.supported ? `<button class="primary small" id="fm-go">${icon("play")}Find the mod</button>` : `<p class="small muted">${esc(f.why || "")}</p>`}
    ${findmodResult(f.last)}</div>`;
  const go = $("#fm-go", box);
  if (go) go.onclick = async () => {
    if (!confirm("Find the mod that stops this server starting?\n\nTest copies are started and stopped one after another until the mod is found. The real server and its world are not touched.")) return;
    go.disabled = true;
    try { const job = await api("POST", `/api/servers/${sid}/findmod`); following.add(job.id); await followJob(job, "Mod finder"); }
    catch (e) { toast(e.message, true); go.disabled = false; }
  };
}

// ---- one-button updates ------------------------------------------------------------
function updateStateText(last) {
  const when = last.at ? new Date(last.at * 1000).toLocaleString() : "";
  const text = {
    "updated": "Updated and running.",
    "rolled back": "The update did not start, so the previous version was put back and is running." +
      (last.world_restored ? " The world was restored from the backup taken just before the update."
        : " The world was not touched by the rollback; if you think the new mods changed it, you can restore the backup taken just before the update (Backups tab)."),
    "rolled back by admin": "Rolled back by an admin.",
    "rollback failed": "The update failed AND the automatic rollback failed. The server is left stopped. A backup from just before the update is kept.",
    "interrupted": last.note || "Mudhut stopped part-way through this update. Check the server, then roll back if needed.",
    "updating": "An update is in progress.",
    "rolling back": "Putting the previous version back…"
  }[last.state] || last.state;
  return `${when ? esc(when) + " · " : ""}${esc(text)}`;
}

function tabUpdates() {
  const sid = S.current;
  const why = (S.detail.unsupported || {}).updates;
  if (why) { $("#tab").innerHTML = `<div class="card"><h3>${icon("restart")}Updates</h3><p class="callout">${esc(why)}</p></div>`; return; }
  $("#tab").innerHTML = `<div class="card" id="upd">
      <h3>${icon("restart")}Updates</h3>
      <p class="muted small">Check what is newer for this server's loader and mods. Nothing changes until you press Update. A backup is taken first. If the updated server does not start, the old version is put back automatically.</p>
      <div class="form-grid">
        <label class="check"><input type="checkbox" id="upd-loader" checked> Loader</label>
        <label class="check"><input type="checkbox" id="upd-mods" checked> Mods</label>
        <label>Minecraft version<select id="upd-mc"><option value="">Stay on ${esc(S.detail.settings.version)}</option></select></label>
      </div>
      <p class="muted small">A Minecraft version change upgrades the world. If it fails to start, the world is restored from the backup.</p>
      <div class="form-actions"><button class="primary" id="upd-check">${icon("search")}Check for updates</button></div>
      <div id="upd-result"></div>
    </div>
    <div class="card" id="upd-auto"></div>
    <div class="card" id="upd-last"></div>`;
  const body = () => ({ loader: $("#upd-loader").checked, mods: $("#upd-mods").checked, minecraft: $("#upd-mc").value.trim() });
  const runCheck = async () => {
    const out = $("#upd-result");
    out.innerHTML = `<p class="muted"><span class="spinner"></span> Checking${body().minecraft ? "" : " this version and every newer Minecraft"}…</p>`;
    try {
      const p = await api("POST", `/api/servers/${sid}/updates/check`, body());
      if (!$("#upd-result")) return;
      fillUpdateVersions(p.newer);
      out.innerHTML = renderUpdatePlan(p);
      const go = $("#upd-go");
      if (go) go.onclick = () => startUpdate(sid, p, body());
      out.querySelectorAll("[data-move]").forEach((b) => b.onclick = () => { $("#upd-mc").value = b.dataset.move; runCheck(); });
    } catch (e) { out.innerHTML = `<div class="callout bad-callout">${esc(e.message)}</div>`; }
  };
  $("#upd-check").onclick = runCheck;
  $("#upd-mc").onchange = runCheck;
  loadUpdateLast(sid);
  runCheck();
}

function renderUpdateAuto(sid, data) {
  const box = $("#upd-auto");
  if (!box) return;
  const a = data.auto, avail = data.available;
  const hours = Array.from({ length: 24 }, (_, h) => `<option value="${h}" ${h === a.hour ? "selected" : ""}>${String(h).padStart(2, "0")}:00</option>`).join("");
  const seen = avail ? (avail.has
    ? `<p><span class="update-mark"></span> Updates are available${avail.loader ? ` (loader ${esc(avail.loader)})` : ""}${avail.mods ? `, ${avail.mods} mod${avail.mods === 1 ? "" : "s"}` : ""}. Checked ${esc(new Date(avail.at * 1000).toLocaleString())}.</p>`
    : `<p class="muted">Up to date when last checked (${esc(new Date(avail.at * 1000).toLocaleString())}).</p>`) : `<p class="muted">Mudhut checks once a day, or press Check for updates.</p>`;
  box.innerHTML = `<h3>${icon("clock")}Automatic updates</h3>${seen}
    <p class="muted small">Optional. Once a day at the hour you choose, if nobody is online, Mudhut updates the loader and mods the same way the button does: backup first, and the old version is put back if the server does not start. It never changes the Minecraft version, and you get an email if it rolls back.</p>
    <div class="form-grid"><label class="check"><input type="checkbox" id="auto-on" ${a.enabled ? "checked" : ""}> Update automatically</label>
      <label>At <select id="auto-hour">${hours}</select></label></div>
    <div class="form-actions"><button id="auto-save">${icon("check")}Save</button></div>`;
  $("#auto-save").onclick = async () => {
    try {
      await api("PUT", `/api/servers/${sid}/updates/auto`, { enabled: $("#auto-on").checked, hour: Number($("#auto-hour").value) });
      toast($("#auto-on").checked ? "Automatic updates on" : "Automatic updates off");
    } catch (e) { toast(e.message, true); }
  };
}

// Fills the version list from the newer versions the check found; keeps the admin's choice.
function fillUpdateVersions(newer) {
  const sel = $("#upd-mc");
  if (!sel || !newer || !newer.length) return;
  const keep = sel.value;
  sel.innerHTML = sel.options[0].outerHTML + newer.map((v) => `<option value="${esc(v.version)}">${esc(v.version)}${v.ready ? "" : " (mods not ready yet)"}</option>`).join("");
  sel.value = keep;
}

function renderNewerMinecraft(newer) {
  if (!newer || !newer.length) return "";
  const rows = newer.map((v) => `<tr><td><b>${esc(v.version)}</b></td><td>${v.ready
    ? `✅ Ready: the loader and every mod have a build`
    : `⏳ ${v.blocked_by.length ? `Waiting on ${esc(v.blocked_by.join(", "))}` : esc(v.reason)}`}</td>
    <td>${v.ready ? `<button data-move="${esc(v.version)}">${icon("search")}See the changes</button>` : ""}</td></tr>`).join("");
  const best = newer.find((v) => v.ready);
  return `<h4>Newer Minecraft versions</h4>
    <p class="muted small">${best ? `The newest one this server can move to is <b>${esc(best.version)}</b>.` : "None of them can be used yet: some mods have no build for them."} Moving upgrades the world, so it is never done automatically.</p>
    <table class="upd-table"><tbody>${rows}</tbody></table>`;
}

function renderUpdatePlan(p) {
  if (!p.supported) return `<div class="callout">${esc(p.reason)}</div>`;
  if (!p.applied || p.pending) return `<div class="callout">Apply the pending settings first, then check again.</div>`;
  const rows = [];
  if (p.loader) rows.push(`<tr><td>Loader</td><td>${esc(p.loader.current)}</td><td>${esc(p.loader.new)}</td></tr>`);
  if (p.new_minecraft) rows.push(`<tr><td>Minecraft</td><td>${esc(p.minecraft)}</td><td>${esc(p.new_minecraft)}</td></tr>`);
  const mods = p.mods.map((m) => `<tr><td>${esc(m.title)}</td><td>${esc(m.from)}</td><td>${esc(m.to)}</td></tr>`).join("");
  const errs = p.mod_errors.length ? `<div class="callout">${p.mod_errors.map((m) => `${esc(m.title)}: ${esc(m.error)}`).join("<br>")}</div>` : "";
  const notes = p.notes.map((n) => `<p class="muted small">${esc(n)}</p>`).join("");
  const newer = renderNewerMinecraft(p.newer);
  if (!p.has_changes) return `<p>The loader and mods are up to date for Minecraft ${esc(p.minecraft)}.</p>${errs}${notes}${newer}`;
  return `<table class="upd-table"><thead><tr><th>What</th><th>Now</th><th>New</th></tr></thead><tbody>${rows.join("")}</tbody></table>
    ${p.mods.length ? `<details class="upd-details"><summary>${p.mods.length} mod update${p.mods.length === 1 ? "" : "s"}</summary><table class="upd-table"><thead><tr><th>Mod</th><th>Now</th><th>New</th></tr></thead><tbody>${mods}</tbody></table></details>` : ""}
    ${errs}${notes}
    <div class="form-actions"><button class="primary" id="upd-go">${icon("restart")}Update everything</button></div>${newer}`;
}

async function startUpdate(sid, plan, body) {
  const world = plan.new_minecraft ? "\n\nThis changes the Minecraft version, so the world is upgraded. If the server fails to start, the world is restored from the backup." : "";
  if (!confirm(`Update now?\n\nA backup is taken first. Nobody can be online. If the updated server does not start, the previous version is put back automatically.${world}`)) return;
  try {
    const job = await api("POST", `/api/servers/${sid}/updates/apply`, { ...body, digest: plan.digest });
    followJob(job, "Update").then(() => { if (S.tab === "updates" && S.current === sid) tabUpdates(); });
  } catch (e) { toast(e.message, true); }
}

async function loadUpdateLast(sid) {
  const box = $("#upd-last");
  if (!box) return;
  let last = null;
  try {
    const data = await api("GET", `/api/servers/${sid}/updates`);
    last = data.last;
    renderUpdateAuto(sid, data);
  } catch { /* leave empty */ }
  if (!last) { box.innerHTML = `<h3>${icon("clock")}Last update</h3><p class="muted">No updates have been run from Mudhut yet.</p>`; return; }
  const bad = ["rollback failed", "rolled back", "interrupted"].includes(last.state);
  const detail = last.error ? `<p class="muted small">First error: ${esc(last.error)}</p>` : "";
  const roll = ["updated", "interrupted", "rollback failed"].includes(last.state) ?`<div class="form-actions"><button id="upd-rollback">${icon("restart")}Roll back this update</button></div>` : "";
  box.innerHTML = `<h3>${icon("clock")}Last update</h3>${bad ? `<div class="callout bad-callout">${updateStateText(last)}</div>` : `<p>${updateStateText(last)}</p>`}${detail}${roll}`;
  const rb = $("#upd-rollback");
  if (rb) rb.onclick = async () => {
    const mc = last.mc_changed;
    if (!confirm(mc ? "Roll back? The Minecraft version change is undone and the world is restored from before the update, so progress since then is lost."
      : "Roll back to the previous loader and mods?\n\nThis does NOT undo changes the new mods already made to the world (blocks, items, saved data).")) return;
    const restore = !mc && confirm("Also put the world back as it was before the update?\n\nOK = restore the world (progress since the update is lost; a backup of the current world is taken first).\nCancel = keep the world as it is now.");
    try {
      const job = await api("POST", `/api/servers/${sid}/updates/rollback`, { confirm_world: !!(mc || restore), restore_world: restore });
      followJob(job, "Rollback").then(() => { if (S.tab === "updates" && S.current === sid) tabUpdates(); });
    } catch (e) { toast(e.message, true); }
  };
}

function tabOverview(host = $("#tab")) {
  const d = S.detail, s = d.settings, st = d.status;
  const mem = d.memory;
  const pct = mem && mem.limit_mb ? Math.min(100, Math.round((mem.used_mb / mem.limit_mb) * 100)) : 0;
  const players = d.players;
  const loader = s.pack_source !== "none" ? packSummary(s) : `${s.type.toLowerCase()}${s.loader_version ? " " + s.loader_version : ""}`;
  const ph = phaseOf(st);
  const stateHint = ph === "running" && st.started_at ? `Up ${ago(st.started_at)}` : PHASE_NEXT[ph] || st.detail || "";
  const here = (k) => `#s/${encodeURIComponent(S.current)}/settings/${k}`;
  const change = (k) => (can(MOD_TABS.settings) ? `<a class="stat-change" href="${here(k)}">Change</a>` : "");
  host.innerHTML = `
    ${d.start_failure ? `<div class="callout bad-callout">${esc(d.start_failure.message)} ${d.start_failure.crash_url ? `<a href="${esc(d.start_failure.crash_url)}">Download crash report</a>` : ''}</div>` : ''}
    <div class="stats">
      <div class="card stat"><div class="label">${icon("activity")}Status</div>
        <div class="value"><span class="dot ${esc(ph)}"></span>${esc(PHASE_TEXT[ph] || st.state)}</div>
        <div class="hint">${esc(stateHint)}</div></div>
      <div class="card stat">${change("gameplay")}<div class="label">${icon("users")}Players</div>
        <div class="value">${players && players.online !== null ? `${players.online}<small>/ ${players.max}</small>` : "–"}</div>
        <div class="hint">${players && players.players.length ? esc(players.players.join(", ")) : st.state === "running" ? "Nobody on right now" : "Server isn't running"}</div></div>
      <div class="card stat">${change("resources")}<div class="label">${icon("cpu")}Memory</div>
        <div class="value">${mem ? `${(mem.used_mb / 1024).toFixed(1)}<small>GB</small>` : "–"}</div>
        <div class="hint">of ${(d.container_limit_mb / 1024).toFixed(1)} GB cap · heap ${s.memory_gb} GB</div>
        ${mem ? `<div class="meter${pct > 85 ? " hot" : ""}"><span style="width:${pct}%"></span></div>` : ""}</div>
      <div class="card stat">${change("version")}<div class="label">${icon("tag")}Version</div>
        <div class="value">${esc(s.version)}</div>
        <div class="hint" title="${esc(loader)}">${esc(loader)} · ${esc(d.image.split(":")[1])}</div></div>
    </div>
    <div class="ov-grid"><div class="card" id="ov-care"><h3>${icon("heart")}Needs attention</h3><p class="muted small">Checking…</p></div></div>
    <div class="card">
      <h3>${icon("info")}At a glance</h3>
      <dl class="facts">
        <div><dt>Game</dt><dd>${esc(s.gamemode)} · ${esc(s.difficulty)}${s.hardcore ? " · hardcore" : ""}</dd></div>
        <div><dt>PvP</dt><dd>${s.pvp ? "On" : "Off"}</dd></div>
        <div><dt>Whitelist</dt><dd>${s.whitelist_enabled ? `On · ${d.whitelist.length} player${d.whitelist.length === 1 ? "" : "s"}` : "Off - anyone can join"}</dd></div>
        <div><dt>Operators</dt><dd>${d.ops.length ? esc(d.ops.map((o) => o.name).join(", ")) : "None"}</dd></div>
        <div><dt>Modpack</dt><dd>${esc(packSummary(s))}</dd></div>
        <div><dt>Sleep when empty</dt><dd>${!s.auto_sleep ? "No - always on" : s.publish_port ? "Off while the direct port is set" : "Yes"}</dd></div>
        <div><dt>Backups</dt><dd>${s.backup_every_hours ? `Every ${s.backup_every_hours} h` : "Off"}${s.backup_before_apply ? " · before every apply" : ""}</dd></div>
        <div><dt>World folder</dt><dd><code>${esc(s.data_path)}</code></dd></div>
      </dl>
    </div>`;
  host.querySelectorAll("[data-goto]").forEach((b) => (b.onclick = () => { S.tab = b.dataset.goto; renderDetail(); }));
  overviewExtras(S.current);
}

// ---- overview dashboard: what needs doing ------------------------------------------------------------
// The things worth a look, worst first. Pure: takes what the page already knows plus the latest backup.
function attentionItems(d, health, backups, nowSec) {
  const out = [], s = d.settings;
  if (d.start_failure) out.push({ level: "bad", text: `Last start failed: ${d.start_failure.message}`, goto: "console" });
  if (health === "bad") out.push({ level: "bad", text: "Mudhut found problems in this server's logs", goto: "health" });
  else if (health === "warn") out.push({ level: "warn", text: "Something in the logs is worth a look", goto: "health" });
  if (d.pending && d.pending.length && d.pending[0] !== "(never applied)") out.push({ level: "warn", text: `${d.pending.length} saved change${d.pending.length === 1 ? " is" : "s are"} waiting for Apply`, goto: "settings" });
  const mem = d.memory;
  if (mem && mem.limit_mb && mem.used_mb / mem.limit_mb > 0.85) out.push({ level: "warn", text: "Memory is nearly full - consider giving it more in Settings", goto: "settings" });
  if (backups) {
    const ok = backups.filter((b) => b.state === "ok");
    const exists = d.status && d.status.state !== "missing" && !(d.pending && d.pending[0] === "(never applied)");
    if (!ok.length && exists && s.backup_every_hours) out.push({ level: "warn", text: "No backup yet", goto: "backups" });
    else if (ok.length && s.backup_every_hours && nowSec - ok[0].created_at > s.backup_every_hours * 3600 * 1.5)
      out.push({ level: "warn", text: `The last backup is ${Math.round((nowSec - ok[0].created_at) / 3600)} hours old, but it should run every ${s.backup_every_hours}`, goto: "backups" });
  }
  if (d.status && d.status.state === "running" && !s.whitelist_enabled) out.push({ level: "info", text: "The whitelist is off, so anyone with the address can join", goto: "people" });
  return out;
}

const sinceAt = (at) => { const t = agoAt(at); return t === "just now" ? t : `${t} ago`; };

const OV = {};   // per server: the last history + backups answer, so a refresh redraws at once instead of flickering
async function overviewExtras(sid) {
  const live = () => S.current === sid && TOP_OF[S.tab] === "overview" && $("#ov-care");
  const draw = () => {
    if (!live()) return;
    const c = OV[sid] || {}, health = (S.servers.find((x) => x.id === sid) || {}).health;
    const items = attentionItems(S.detail, health, c.back && c.back.backups, Date.now() / 1000);
    const lastOk = c.back && c.back.backups.find((b) => b.state === "ok");
    const unsure = !c.back ? "Backups could not be checked just now." : "";
    $("#ov-care").innerHTML = `<h3>${icon("heart")}Needs attention</h3>` + (items.length
      ? `<ul class="care">${items.map((i) => `<li class="${i.level}"><span>${esc(i.text)}</span><button class="small ghost" data-goto="${i.goto}">Open</button></li>`).join("")}</ul>`
      : unsure ? "" : `<p class="ok-line">${icon("check")}All good - nothing needs doing.</p>`)
      + (unsure ? `<p class="muted small">${unsure}</p>` : "") + (lastOk ? `<p class="muted small">Last backup ${esc(sinceAt(lastOk.created_at))}</p>` : "");
    document.querySelectorAll("#ov-care [data-goto]").forEach((b) => (b.onclick = () => { S.tab = b.dataset.goto; renderDetail(); }));
    renderTabHints();
  };
  const c = OV[sid] || (OV[sid] = { at: 0 });
  if (c.at) draw();                                       // show what we know straight away
  if (Date.now() - c.at < 30000) return;                  // fresh enough: no new requests on every refresh
  const back = await api("GET", `/api/servers/${sid}/backups`).catch(() => null);
  c.back = back || c.back || null; c.at = Date.now();
  draw();
}

// ---- version pickers --------------------------------------------------------------
// Turns the form's version / loader_version inputs into dropdowns filled from
// each project's official version list, following the selected server type.
const LOADER_TYPES = ["FABRIC", "QUILT", "NEOFORGE", "FORGE"];

// mustPick: no version known (an imported world we couldn't read) - start blank and
// required instead of on the newest, which would upgrade the world on first Apply.
async function attachVersionPicker(form, cur, mustPick = false) {
  const typeEl = form.elements.type;
  const verIn = form.elements.version;
  const loaderIn = form.elements.loader_version;
  const vSel = document.createElement("select");
  vSel.name = "version";
  vSel.id = verIn.id || "";
  verIn.replaceWith(vSel);
  let lSel = null, loaderLabel = null;
  if (loaderIn) {
    loaderLabel = loaderIn.closest("label");
    lSel = document.createElement("select");
    lSel.name = "loader_version";
    lSel.id = loaderIn.id || "";
    loaderIn.replaceWith(lSel);
  }
  let wantVer = cur.version || "";
  let wantLoader = cur.loader_version || "";
  let first = true; // keep an unlisted current version only on first load

  const fillLoaders = async () => {
    if (!lSel) return;
    const t = typeEl.value;
    const has = LOADER_TYPES.includes(t) && vSel.value && vSel.value !== "LATEST";
    if (loaderLabel) loaderLabel.hidden = !LOADER_TYPES.includes(t);
    if (!has) { lSel.innerHTML = `<option value="">Newest for this version</option>`; lSel.value = ""; return; }
    lSel.innerHTML = `<option value="">Loading…</option>`;
    lSel.disabled = true;
    let list = [];
    try { list = await api("GET", `/api/versions/loaders?type=${t}&mc=${encodeURIComponent(vSel.value)}`); }
    catch (e) { toast(e.message, true); }
    const opts = [`<option value="">Recommended - locked in when you Apply</option>`]
      .concat(list.map((l) => `<option value="${esc(l.id)}">${esc(l.label)}${l.recommended && !/recommended/.test(l.label) ? " - recommended" : ""}</option>`));
    if (wantLoader && !list.some((l) => l.id === wantLoader)) {
      opts.splice(1, 0, `<option value="${esc(wantLoader)}">${esc(wantLoader)} (current)</option>`);
    }
    if (!list.length) opts.push(`<option disabled>No ${t.toLowerCase()} builds for ${esc(vSel.value)}</option>`);
    lSel.innerHTML = opts.join("");
    lSel.value = wantLoader;
    lSel.disabled = false;
  };

  const fillVersions = async () => {
    vSel.innerHTML = `<option>Loading versions…</option>`;
    vSel.disabled = true;
    let list = [];
    try { list = (await api("GET", `/api/versions?type=${typeEl.value}`)).minecraft; }
    catch (e) { toast(e.message, true); }
    const opts = list.map((v, i) => `<option value="${esc(v)}">${esc(v)}${i === 0 ? " - newest" : ""}</option>`);
    const known = list.includes(wantVer);
    if (first && wantVer && wantVer !== "LATEST" && !known) {
      opts.unshift(`<option value="${esc(wantVer)}">${esc(wantVer)} (current)</option>`);
    }
    // A loader build belongs to one Minecraft version, so loader servers are always locked
    // to one (Apply locks a leftover LATEST to today's newest).
    const canFloat = !LOADER_TYPES.includes(typeEl.value) && typeEl.value !== "CUSTOM";
    if (canFloat) opts.push(`<option value="LATEST">Always latest - upgrades the world by itself (not advised)</option>`);
    const blank = mustPick && !wantVer;
    if (blank) opts.unshift(`<option value="">Pick the version this world was last played on…</option>`);
    vSel.innerHTML = opts.join("");
    vSel.required = blank;
    const keep = known || (wantVer === "LATEST" ? canFloat : first && wantVer);
    vSel.value = blank ? "" : keep ? wantVer : (list[0] || (canFloat ? "LATEST" : ""));
    vSel.disabled = false;
    first = false;
    await fillLoaders();
  };

  typeEl.addEventListener("change", () => { wantVer = vSel.value; wantLoader = ""; fillVersions(); });
  vSel.addEventListener("change", () => { wantVer = vSel.value; wantLoader = ""; fillLoaders(); });
  if (lSel) lSel.addEventListener("change", () => { wantLoader = lSel.value; });
  await fillVersions();
}

// Shows which host ports are taken and offers free ones for the direct port.
async function attachPortHelper(form) {
  const input = form.elements.publish_port;
  if (!input) return;
  const box = document.createElement("div");
  box.className = "port-help";
  input.closest("label").after(box);
  let data;
  try { data = await api("GET", `/api/ports?server_id=${encodeURIComponent(S.current)}`); }
  catch { return; }
  const others = data.used.filter((u) => !u.mine);
  box.innerHTML = `
    <div class="small muted">Players normally don't need a port - they use the address on ${data.router_port}.</div>
    <div class="chips"><span class="small muted">Free:</span>${data.suggested.map((p) => `<button type="button" class="chip" data-port="${p}">${p}</button>`).join("")}
      ${input.value ? `<button type="button" class="chip ghost" data-port="">Clear</button>` : ""}</div>
    ${others.some((u) => u.port >= 25000 && u.port < 26000) ? `<div class="small muted">Minecraft-range ports in use: ${others.filter((u) => u.port >= 25000 && u.port < 26000).map((u) => `<b>${u.port}</b> ${esc(u.by)}`).join(" · ")}</div>` : ""}`;
  box.querySelectorAll("[data-port]").forEach((b) => (b.onclick = () => {
    input.value = b.dataset.port;
    input.dispatchEvent(new Event("input"));
  }));
  const warn = document.createElement("div");
  warn.className = "small error";
  box.appendChild(warn);
  const check = () => {
    const hit = others.find((u) => String(u.port) === input.value);
    warn.textContent = hit ? `Port ${hit.port} is used by ${hit.by} - Apply will refuse it.` : "";
  };
  input.addEventListener("input", check);
  check();
}

// Phone photos are 3-12 MB: draw them onto a canvas no bigger than the banner needs.
function shrinkImage(file, maxW, maxH) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const k = Math.min(1, maxW / img.width, maxH / img.height);
      const c = document.createElement("canvas");
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(img.src);
      c.toBlob((b) => (b ? resolve(b) : reject(new Error("Couldn't read that picture"))), "image/jpeg", 0.85);
    };
    img.onerror = () => reject(new Error("That isn't a picture this browser can open"));
    img.src = URL.createObjectURL(file);
  });
}


// ---- game rules: live settings of the running world (no Apply) ----------------------------------------------
function ruleGroups(rules) {
  const groups = [];
  for (const r of rules) {
    let g = groups.find((x) => x.name === r.group);
    if (!g) groups.push((g = { name: r.group, rules: [] }));
    g.rules.push(r);
  }
  return groups;
}
function ruleControl(r) {
  const text = `<span><b>${esc(r.label)}</b><small>${esc(r.help)}</small></span>`;
  if (r.value === null) return `<div class="gr-row off"><span><b>${esc(r.label)}</b><small>Not available on this Minecraft version</small></span></div>`;
  if (r.kind === "bool") return `<label class="check gr-row"><input type="checkbox" data-rule="${esc(r.key)}" ${r.value ? "checked" : ""}>${text}</label>`;
  return `<label class="gr-row gr-num">${text}<input type="number" required data-rule="${esc(r.key)}" min="${r.min}" max="${r.max}" step="1" value="${esc(r.value)}"></label>`;
}
async function loadGameRules() {
  const box = $("#gamerules"), sid = S.current;
  if (!box) return;
  let data;
  try { data = await api("GET", `/api/servers/${sid}/gamerules`); }
  catch (e) { box.innerHTML = `<div class="card"><h3>${icon("sliders")}Game rules</h3><p class="error">${esc(e.message)}</p></div>`; return; }
  if (S.current !== sid || S.tab !== "settings" || !$("#gamerules")) return;
  box.innerHTML = `<div class="card"><h3>${icon("sliders")}Game rules <span class="tag keep">live</span></h3>
    <p class="muted small">These change the running world straight away. No Apply and no restart, and they stay with the world.</p>
    ${data.running ? ruleGroups(data.rules).map((g) => `<h4 class="gr-group">${esc(g.name)}</h4><div class="gr-list">${g.rules.map(ruleControl).join("")}</div>`).join("")
      : `<p class="callout">Start the server to see and change its game rules.</p>`}</div>`;
  document.querySelectorAll("#gamerules [data-rule]").forEach((inp) => (inp.onchange = async () => {
    const isNum = inp.type === "number";
    if (isNum && (inp.value.trim() === "" || !inp.checkValidity())) { inp.reportValidity(); return; }   // an emptied box is not a zero
    inp.disabled = true;
    try {
      await api("POST", `/api/servers/${sid}/gamerules`, { name: inp.dataset.rule, value: isNum ? Number(inp.value) : inp.checked });
      toast("Saved - it applies now");
      inp.disabled = false;
    } catch (e) { toast(e.message, true); loadGameRules(); }
  }));
}
// A restart at the same time every day, off until switched on. Players are warned in game first.
async function loadRestartSchedule() {
  const box = $("#restart-sched");
  if (!box) return;
  // Since 0.48 restarts (any days, any warnings) live on the Schedule tab; a Daily restart that was on was moved there.
  if (!can(MOD_TABS.tasks)) { box.innerHTML = ""; return; }
  box.innerHTML = `<div class="card"><h3>${icon("restart")}Daily restart</h3>
    <p class="muted small">Restarts now live on the <b>Schedule</b> tab, where you can pick the days, the time and when players are warned.
      A daily restart you had switched on here has been moved there.</p>
    <button type="button" class="small" id="restart-goto">${icon("clock")}Open the Schedule tab</button></div>`;
  $("#restart-goto").onclick = () => { S.tab = "tasks"; renderDetail(); };
}
// The crash guard card: a server that keeps crashing is stopped instead of restarting for ever. On unless switched off here.
async function loadCrashGuard() {
  const box = $("#crash-guard"), sid = S.current;
  if (!box) return;
  const card = (inner) => `<div class="card"><h3>${icon("shield")}Crash guard</h3>${inner}</div>`;
  let g;
  try { g = await api("GET", `/api/servers/${sid}/crash-guard`); }
  catch (e) { box.innerHTML = card(`<p class="error">${esc(e.message)}</p>`); return; }
  if (S.current !== sid || S.tab !== "settings" || !$("#crash-guard")) return;
  const held = g.held ? `<p class="callout">${icon("alert")} <b>This server is switched off until you fix it.</b>${g.held_reason ? ` Last cause: <code>${esc(g.held_reason)}</code>.` : ""} Players can't wake it and nothing will restart it. Press <b>Start</b>, or <b>Apply</b> once you have changed something, to let it run again.</p>` : "";
  const tripped = g.tripped_at ? `<p class="callout">${icon("alert")} It stopped this server on ${esc(new Date(g.tripped_at * 1000).toLocaleString())} after ${esc(String(g.tripped_count))} crashes. Check <b>Health</b> for the cause (a recent mod or version change is the usual one), fix it, then press <b>Start</b>.</p>` : "";
  box.innerHTML = card(`<p class="muted small">Docker already restarts a server that crashes. If it crashes ${esc(String(g.limit))} times in ${esc(String(g.window_minutes))} minutes, it is stuck in a loop (a bad mod, say), so Mudhut stops it and sends you an alert instead of letting it restart all night. A Restart or Apply you press yourself never counts.</p>
    ${held}${tripped}
    <label class="check"><input type="checkbox" id="crash-guard-on" ${g.enabled ? "checked" : ""}><span><b>Stop this server if it keeps crashing</b></span></label>`);
  $("#crash-guard-on").onchange = async (e) => {
    try {
      const saved = await api("PUT", `/api/servers/${sid}/crash-guard`, { enabled: e.target.checked });
      toast(saved.enabled ? "Crash guard is on" : "Crash guard is off");
    } catch (ex) { toast(ex.message, true); e.target.checked = !e.target.checked; }
  };
}
// ---- end game rules

const ALL_FIELDS = FIELDS.flatMap(([, fs]) => fs);
const SECTION_OF_KEY = Object.fromEntries(Object.entries(SECTION_FIELDS).flatMap(([sec, title]) => FIELDS.find(([t]) => t === title)[1].map((f) => [f.key, sec])));
const blockedKeys = () => (isMod() ? S.me.blocked_settings || [] : []);
const HOW_SAVES = { draft: "Changes collect in the bar below", instant: "Saves straight away", view: "Read-only" };

// What the open Settings form says it holds; called before anything reads the draft count, so a value a picker
// filled in a moment after the person's last keystroke is not missed.
S.flushDraft = null;
const draftUnsaved = () => ({
  draft: true,
  count: () => { if (S.flushDraft) S.flushDraft(); return Drafts.count(S.current); },
  save: saveDraft,
  discard: discardDraft,
  where: `${S.detail ? S.detail.settings.name : "this server"} settings`,
});
// The thing the leave guard asks about: an editor that sets S.unsaved (Files), or else the settings draft.
function pendingSave() {
  if (S.unsaved && S.unsaved.count() > 0) return S.unsaved;
  const d = draftUnsaved();
  return d.count() > 0 ? d : null;
}

// True when redrawing the page now would throw away something not saved: text in an editor (Files), or a settings
// field being typed in. A parked draft alone is safe: the page is drawn from Drafts again.
function holdsEdits() {
  if (S.unsaved && !S.unsaved.draft && S.unsaved.count() > 0) return true;
  const f = $("#settings-form");
  return !!(f && f.contains(document.activeElement));
}

function discardDraft() {
  Drafts.clear(S.current);
  S.flushDraft = null;
  if (TOP_OF[S.tab] === "settings") tabSettings();
  renderTabHints(); renderPending();
}

async function saveDraft() {
  const sid = S.current;
  if (S.flushDraft) S.flushDraft();
  const bar = $("#bar-error");
  if (bar) inlineError(bar, null);
  try {
    const body = draftBody(S.detail.settings, sid, ALL_FIELDS, blockedKeys());
    const r = await api("PUT", `/api/servers/${sid}`, body);
    toast(Object.keys(r.changes).length ? `Saved ${Object.keys(r.changes).length} change(s)` : "Nothing changed");
    Drafts.clear(sid);
    S.flushDraft = null;
    await loadDetail(true);
    refreshList();
    return true;
  } catch (ex) {
    if (bar && bar.isConnected) inlineError(bar, friendlyError(`Not saved: ${ex.message}`, ex.tech || TECH.get(ex.message)), saveDraft);
    else toast(`Not saved: ${ex.message}`, true);
    return false;
  }
}

function settingsSection(secs) {
  const want = S.tab === "tasks" ? "schedule" : S.tab === "compose" ? "compose" : S.settingsSec;
  return secs.some(([k]) => k === want) ? want : secs[0][0];
}

function tabSettings() {
  const d = S.detail, s = d.settings, sid = S.current;
  const secs = sectionsFor(can, isMod());
  if (!secs.length) { $("#tab").innerHTML = `<div class="m-card"><p class="muted">Nothing here is open to you on this server.</p></div>`; return; }
  const sec = settingsSection(secs);
  const [, name, line, mode] = secs.find(([k]) => k === sec);
  const href = (k) => Route.href({ view: "server", id: sid, tab: "settings", section: k });
  const dirtySecs = new Set(Drafts.keys(sid).map((k) => SECTION_OF_KEY[k]));
  $("#tab").innerHTML = `<div class="m-set">
    <nav class="m-secs" aria-label="Settings sections">${secs.map(([k, n, l]) => `<a href="${esc(href(k))}" data-sec="${k}" class="${k === sec ? "on" : ""}${k === "remove" ? " danger" : ""}"${k === sec ? ' aria-current="page"' : ""}>
      <b>${esc(n)}<i class="m-udot" ${dirtySecs.has(k) ? "" : "hidden"} title="Not saved yet"></i></b><small>${esc(l)}</small></a>`).join("")}</nav>
    <select class="m-secsel" aria-label="Settings section">${secs.map(([k, n]) => `<option value="${esc(href(k))}" ${k === sec ? "selected" : ""}>${esc(n)}</option>`).join("")}</select>
    <div class="m-setmain">
      <div class="m-ch"><h2>${esc(name)}</h2><span class="m-tag ${mode}">${esc(HOW_SAVES[mode])}</span></div>
      <p class="muted small m-secline">${esc(line)}</p>
      <div id="set-panel"></div>
    </div></div>`;
  $(".m-secsel").onchange = (e) => { location.hash = e.target.value; };
  const panel = $("#set-panel");
  if (mode === "draft") settingsDraftSection(panel, sec);
  else if (sec === "rules") { panel.innerHTML = `<div id="set-game-rules"><div id="gamerules"></div></div>`; loadGameRules(); }
  else if (sec === "safety") { panel.innerHTML = `<div id="set-crash-guard"><div id="crash-guard"></div></div>`; loadCrashGuard(); }
  else if (sec === "schedule") { panel.innerHTML = `<div id="set-daily-restart"><div id="restart-sched"></div></div><div id="sched-host"></div>`; tabTasks($("#sched-host")); }
  else if (sec === "compose") tabCompose(panel);
  else if (sec === "picture") settingsPicture(panel);
  else if (sec === "remove") settingsRemove(panel);
  S.unsaved = draftUnsaved();
  renderTabHints();
}

// One section of draft fields. What the form shows is the draft where there is one, else what is saved.
function settingsDraftSection(panel, sec) {
  const s = S.detail.settings, sid = S.current;
  const fields = FIELDS.find(([t]) => t === SECTION_FIELDS[sec])[1];
  panel.innerHTML = `<form id="settings-form" class="m-form"><div class="form-grid m-fields">
      ${fields.map((f) => fieldHtml(f, Drafts.raw(sid, f.key) !== undefined ? Drafts.raw(sid, f.key) : s[f.key])).join("")}</div></form>
`;
  const form = $("#settings-form");
  const lockedKey = (k) => blockedKeys().includes(k);
  if (form.elements.version && form.elements.type && !lockedKey("version")) {
    const cur = { ...s };
    for (const k of ["type", "version", "loader_version"]) if (Drafts.raw(sid, k) !== undefined) cur[k] = Drafts.raw(sid, k);
    attachVersionPicker(form, cur);
  }
  if (!lockedKey("publish_port")) attachPortHelper(form);
  applyTypeUi(form);
  attachFitHint(form, sid);
  if (form.elements.type) form.elements.type.addEventListener("change", () => { applyTypeUi(form, true); record(null); });
  const live = fields.filter((f) => form.elements[f.key] && !lockedKey(f.key));
  const elRaw = (f) => (f.type === "bool" ? form.elements[f.key].checked : form.elements[f.key].value);
  const savedRaw = (f) => rawOfField(f, S.detail.settings[f.key]);
  const snap = () => Object.fromEntries(live.map((f) => [f.key, elRaw(f)]));
  let base = snap(), armed = false;
  // The version lists fill in a moment after the page opens, so "unchanged" means what the form looked like when
  // the person first touched it. Nothing counts before that: any difference is a list filling in.
  const arm = () => { if (!armed) { base = snap(); armed = true; } };
  for (const ev of ["pointerdown", "keydown", "focusin"]) form.addEventListener(ev, arm, true);
  // Record every field that differs from where it was, and always the one just edited.
  let recording = false;
  function record(onlyKey) {
    if (!armed || !form.isConnected || recording) return;
    recording = true;
    try { recordNow(onlyKey); } finally { recording = false; }
  }
  function recordNow(onlyKey) {
    for (const f of live) {
      const raw = elRaw(f);
      if (f.key === onlyKey || raw !== base[f.key]) { Drafts.edit(sid, f.key, raw, savedRaw(f)); base[f.key] = raw; }
    }
    marks();
  }
  function marks() {
    for (const f of live) form.elements[f.key].closest("label")?.classList.toggle("dirty", Drafts.raw(sid, f.key) !== undefined);
    const dirtySecs = new Set(Drafts.keys(sid).map((k) => SECTION_OF_KEY[k]));
    document.querySelectorAll("#tab .m-secs [data-sec]").forEach((a) => { const dot = a.querySelector(".m-udot"); if (dot) dot.hidden = !dirtySecs.has(a.dataset.sec); });
    renderTabHints();
    renderPending();
  }
  S.flushDraft = () => record(null);
  const onEdit = (e) => record(e.target && e.target.name);
  form.addEventListener("input", onEdit, true);
  form.addEventListener("change", onEdit, true);
  armed = Drafts.count(sid) > 0 ? (base = snap(), true) : false;     // a draft already open: what is shown is the baseline
  marks();
  form.onsubmit = (e) => { e.preventDefault(); saveDraft(); };
}

function settingsPicture(panel) {
  const d = S.detail;
  panel.innerHTML = `<div class="m-card pic-card" id="set-picture">
      <div class="pic-row"><div class="pic-preview" id="pic-preview"></div>
        <div><p class="muted small" style="margin:0 0 8px">A screenshot of the world looks great - your base, the spawn, a sunset. It's shrunk to fit before it's sent.
          ${d.pictures.icon ? "The world's own server icon is used as its little picture." : ""}</p>
          <div class="actions"><label class="btnlink" style="margin:0">${icon("plus")}Choose a picture<input type="file" id="pic-file" accept="image/*" hidden></label>
            ${d.pictures.banner ? `<button type="button" class="ghost danger" id="pic-del">${icon("trash")}Remove</button>` : ""}</div></div></div></div>`;
  $("#pic-preview").innerHTML = d.pictures.banner ? `<img src="${esc(d.pictures.banner)}" alt="">`
    : `<span class="muted small">No picture yet - players see a block pattern.</span>`;
  $("#pic-file").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      const blob = await shrinkImage(file, 1600, 900);
      const r = await fetch(`/api/servers/${S.current}/picture`, { method: "PUT", headers: { "X-Mudhut": "1", "Content-Type": blob.type }, body: blob });
      if (!r.ok) throw new Error((await r.json()).detail || `Error ${r.status}`);
      toast("Picture saved - players see it straight away");
      await loadDetail(true);
    } catch (ex) { toast(ex.message, true); }
  };
  if ($("#pic-del")) $("#pic-del").onclick = async () => {
    await api("DELETE", `/api/servers/${S.current}/picture`); toast("Picture removed"); await loadDetail(true);
  };
}

function settingsRemove(panel) {
  const s = S.detail.settings;
  panel.innerHTML = `<div class="m-card remove-card admin-only" id="set-remove">
      <p class="muted small">Stops the server and takes it out of Mudhut. Its world folder (<code>${esc(s.data_path)}</code>)
        stays on disk and Mudhut remembers it: bring it back any time from <b>Removed servers</b> on the home page.
        A final backup is taken first and kept as its restore file - its older backups are deleted.</p>
      <div><button class="danger" id="remove-btn">${icon("trash")}Remove ${esc(s.name)}</button></div></div>`;
  $("#remove-btn").onclick = async () => {
    if (!confirm(`Remove ${s.name} from Mudhut?\n\nThe server is stopped and moves to Removed servers on the home page. Its world folder is NOT deleted. A final backup is kept as its restore file; its older backups ARE deleted.`)) return;
    try {
      const job = await api("POST", `/api/servers/${S.current}/remove`, { backup_first: true });
      following.add(job.id);
      const done = await followJob(job);
      if (done.state === "ok") { Drafts.clear(S.current); S.current = null; await refreshList(); showHome(); }
    } catch (e) { toast(e.message, true); }
  };
}

async function tabPeople() {
  const sid = S.current, d = S.detail;
  const reload = async () => {
    const [access, players] = await Promise.all([api('GET', `/api/servers/${sid}/access`), api('GET','/api/players')]);
    return {players, online_mode:access.online_mode, claim_days:access.claim_days, last_on:access.last_on};
  };
  let data;
  try { data = await reload(); } catch(e) {toast(e.message,true);return;}
  if (S.current !== sid || S.tab !== 'people') return;
  $('#tab').innerHTML = '<div id="server-access-ui"></div><details class="au-advanced"><summary>Manual whitelist &amp; operators</summary><p class="muted small">Explicit admin-managed entries, separate from player assignments. Removing assigned Access also removes Admin and kicks the player.</p><div id="manual-people"></div></details>';
  AccessUI.mount($('#server-access-ui'), {...data,sid,servers:[{id:sid,name:d.settings.name}],reload,openPerson:openPlayer,addPerson:()=>playerDialog(null)});
  const list = (kind, items) => items.map((p) => `
      <li><span class="face">${esc(p.name.charAt(0).toUpperCase())}</span><span class="pname">${esc(p.name)}</span>
        <button class="ghost small danger" data-kind="${kind}" data-uuid="${esc(p.uuid)}" data-name="${esc(p.name)}" aria-label="Remove ${esc(p.name)}">${icon("trash")}</button></li>`).join("")
    || `<li class="muted small">Nobody yet.</li>`;
  const block = (kind, title, help, items) => `
    <div class="card"><h3>${icon(kind === "op" ? "gear" : "users")}${title} <span class="tag">${items.length}</span></h3><p class="muted small" style="margin:0 0 12px">${help}</p>
      <form class="inline-form" data-kind="${kind}"><input name="name" placeholder="Minecraft name" required autocomplete="off">
        <button class="primary" type="submit">${icon("plus")}Add</button></form>
      <ul class="person-list">${list(kind, items)}</ul></div>`;

  $('#manual-people').innerHTML = `<div class="people">${block('whitelist','Whitelist',d.settings.whitelist_enabled?'Who can join.':'Whitelist is off — anyone can join.',d.whitelist)}${block('op','Operators','Explicit in-game admin entries.',d.ops)}</div>`;
  $('#manual-people').querySelectorAll('form').forEach(f=>f.onsubmit=async e=>{
    e.preventDefault();try{await api('POST',`/api/servers/${sid}/people`,{kind:f.dataset.kind,name:f.elements.name.value});await loadDetail(true);}catch(ex){toast(ex.message,true);}
  });
  $('#manual-people').querySelectorAll('[data-uuid]').forEach(b=>b.onclick=async()=>{
    if(!confirm(`Remove ${b.dataset.name} from this manual list?`))return;
    try{await api('DELETE',`/api/servers/${sid}/people/${b.dataset.kind}/${b.dataset.uuid}`);await loadDetail(true);}catch(e){toast(e.message,true);}
  });
}

// ---- console: a terminal-style log with a command line under it
const QUICK_CMDS = ["list", "save-all", "whitelist list"];
const CMD_HISTORY = {};   // per server, newest last; kept until the page is reloaded
let CONSOLE_TIMER = null;

// The log as safe HTML: errors red, warnings amber, and only the lines containing the filter text.
function logHtml(text, filter) {
  const f = (filter || "").trim().toLowerCase();
  const lines = String(text).split("\n").filter((l) => !f || l.toLowerCase().includes(f));
  if (!lines.length || (lines.length === 1 && !lines[0])) return `<span class="ln-dim">${f ? "No lines match." : "(no output)"}</span>`;
  return lines.map((l) => {
    const cls = /\b(ERROR|FATAL)\b|Exception\b|^\s+at [\w.$<>]+\(/.test(l) ? "ln-err" : /\bWARN\b/.test(l) ? "ln-warn" : "";
    return `<span class="${cls}">${esc(l)}</span>`;
  }).join("\n");
}
// Up/Down through earlier commands: pos == list.length means the empty new line.
const historyStep = (list, pos, dir) => Math.max(0, Math.min(list.length, pos + dir));

function tabConsole(host = $("#tab")) {
  const sid = S.current, hist = (CMD_HISTORY[sid] ||= []);
  let pos = hist.length, raw = "", first = true;
  clearInterval(CONSOLE_TIMER);
  host.innerHTML = `
    <div class="card console-card">
      <div class="card-head"><h3>${icon("terminal")}Console <span class="muted small" style="font-weight:400">updates every second while Live is ticked</span></h3>
        <div class="console-tools"><input id="log-filter" type="search" placeholder="Filter the log" aria-label="Filter the log" autocomplete="off">
          <label class="check small"><input type="checkbox" id="log-follow"><span>Live</span></label>
          <button class="small" id="log-refresh">${icon("restart")}Refresh</button></div></div>
      <pre class="log console-log" id="log" tabindex="0" aria-label="Server log">Loading…</pre>
      <form class="console-form" id="console-form"><label class="prompt" for="console-cmd">/</label>
        <input id="console-cmd" name="command" placeholder="say Server restarting in 5 minutes" autocomplete="off" autocapitalize="off" spellcheck="false" required>
        <button class="primary" type="submit">${icon("send")}Send</button></form>
      <div class="quick-cmds">${QUICK_CMDS.map((c) => `<button type="button" class="small ghost" data-cmd="${esc(c)}">${esc(c)}</button>`).join("")}</div>
      <pre class="log console-reply" id="console-reply" hidden></pre>
    </div>`;
  const draw = () => {
    const pre = $("#log"), stick = first || pre.scrollHeight - pre.scrollTop - pre.clientHeight < 40;
    pre.innerHTML = logHtml(raw, $("#log-filter").value);
    if (stick) pre.scrollTop = pre.scrollHeight;
    first = false;
  };
  // Live: the first load is the last 300 lines; after that each poll asks only for lines newer than
  // the cursor, once a second while Live is ticked and the tab is on screen.
  let lines = [], cursor = null, busy = false;
  const KEEP = 3000;
  const load = async (fresh) => {
    if (busy) return;
    busy = true;
    try {
      if (fresh) { lines = []; cursor = null; }
      const r = await api("GET", `/api/servers/${sid}/logs/live?tail=${cursor ? 2000 : 300}` + (cursor ? `&cursor=${cursor}` : ""));
      if (r.more) lines.push("… (busy moment: some lines were skipped - press Refresh for the latest 300)");
      if (r.lines.length || fresh) {
        lines.push(...r.lines);
        if (lines.length > KEEP) lines = lines.slice(-KEEP);
        raw = lines.join("\n");
      }
      if (r.cursor) cursor = r.cursor;
    } catch (e) { if (fresh || !lines.length) raw = e.message; }
    finally { busy = false; }
    if (S.current === sid && (S.tab === "console" || S.drawerOpen) && host.isConnected !== false) draw();
  };
  $("#log-refresh").onclick = () => load(true);
  $("#log-filter").oninput = draw;
  const follow = $("#log-follow");
  let live = true;
  try { live = localStorage.getItem("mudhut.console.live") !== "0"; } catch (e) {}
  follow.checked = live;
  follow.onchange = () => {
    try { localStorage.setItem("mudhut.console.live", follow.checked ? "1" : "0"); } catch (e) {}
    clearInterval(CONSOLE_TIMER);
    CONSOLE_TIMER = follow.checked ? setInterval(() => {
      if (S.current !== sid || !(S.tab === "console" || S.drawerOpen) || host.isConnected === false) clearInterval(CONSOLE_TIMER);
      else if (!document.hidden) load(false);
    }, 1000) : null;
  };
  follow.onchange();
  const input = $("#console-cmd");
  input.onkeydown = (e) => {
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
    e.preventDefault();
    pos = historyStep(hist, pos, e.key === "ArrowUp" ? -1 : 1);
    input.value = hist[pos] ?? "";
  };
  host.querySelectorAll("[data-cmd]").forEach((b) => (b.onclick = () => { input.value = b.dataset.cmd; $("#console-form").onsubmit({ preventDefault() {}, target: { elements: { command: input } } }); }));
  $("#console-form").onsubmit = async (e) => {
    e.preventDefault();
    const field = e.target.elements.command, cmd = field.value.trim();
    if (!cmd) return;
    const out = $("#console-reply");
    out.hidden = false; out.textContent = "…";
    try {
      const r = await api("POST", `/api/servers/${sid}/console`, { command: cmd });
      out.textContent = r.reply || "(no reply)";
      hist.push(cmd); if (hist.length > 50) hist.shift();
      pos = hist.length; field.value = "";
      setTimeout(() => load(false), 700);                       // the command's own output reaches the log a moment later
    } catch (ex) { out.textContent = ex.message; }
  };
  load(true);
}

function tabTasks(host = $("#tab")) {
  host.innerHTML = `<div id="tasks-box"></div>`;
  TasksUI.open($("#tasks-box"), S.current);
}

function tabFiles() {
  $("#tab").innerHTML = `<div id="files-box"></div>`;
  FilesUI.open($("#files-box"), S.current);
}

// ---- paged activity lists ------------------------------------------------------------
const activityWindow = (page) => Object.fromEntries(["since", "until", "before_id"].filter(k => page[k] != null).map(k => [k, page[k]]));
const activityUrl = (path, args) => path + "?" + new URLSearchParams(args);
function mountActivity(host, initial, { render, load, state = null }) {
  const token = {}; host.activityToken = token;
  state ||= { items: [...initial.items], shown: initial.items.length, more: !!initial.more, window: activityWindow(initial) };
  let busy = false, error = "";
  const current = () => host.isConnected && host.activityToken === token;
  const draw = () => {
    if (!current()) return;
    host.innerHTML = render(state.items.slice(0, state.shown))
      + `<p class="muted small" role="status">Showing ${state.shown} newest ${state.shown === 1 ? "entry" : "entries"} in this 7-day window.</p>`
      + (error ? `<p class="error" role="alert">${esc(error)}</p>` : "")
      + `<div class="dialog-actions" style="justify-content:flex-start">`
      + (state.shown < state.items.length || state.more ? `<button type="button" class="m-b sm" data-activity-more ${busy ? "disabled" : ""}>${busy ? "Loading…" : "Show more (25)"}</button>` : "")
      + (state.shown > 10 ? `<button type="button" class="m-b sm ghost" data-activity-fewer ${busy ? "disabled" : ""}>Show fewer</button>` : "") + `</div>`;
    const more = host.querySelector("[data-activity-more]"), fewer = host.querySelector("[data-activity-fewer]");
    if (more) more.onclick = async () => {
      if (busy || !current()) return;
      error = "";
      if (state.shown < state.items.length) { state.shown = Math.min(state.items.length, state.shown + 25); draw(); return; }
      busy = true; draw();
      try {
        const next = await load({ ...state.window, limit: 25, offset: state.items.length });
        if (!current()) return;
        state.items.push(...next.items); state.shown = state.items.length; state.more = !!next.more;
      } catch (e) { error = e.message || String(e); }
      finally { busy = false; draw(); }
    };
    if (fewer) fewer.onclick = () => { if (!busy) { state.shown = Math.min(10, state.items.length); draw(); } };
  };
  draw();
  return state;
}
// ---- end paged activity lists

// ---- history tab: what happened, newest first, grouped by day --------------------------------------------------
const HISTORY_FILTERS = [["all", "Everything"], ["changes", "Settings changes"], ["failed", "Failures"]];
// "Today", "Yesterday", or the date, from the viewer's own calendar days.
function dayLabel(at, nowSec) {
  const day = (s) => { const d = new Date(s * 1000); return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime(); };
  const diff = Math.round((day(nowSec) - day(at)) / 86400000);
  if (diff <= 0) return "Today";
  if (diff === 1) return "Yesterday";
  const sameYear = new Date(at * 1000).getFullYear() === new Date(nowSec * 1000).getFullYear();
  return new Date(at * 1000).toLocaleDateString(undefined, sameYear ? { weekday: "long", day: "numeric", month: "long" } : { day: "numeric", month: "long", year: "numeric" });
}
function historyKeep(h, filter) {
  return filter === "failed" ? /failed/.test(h.action) : filter === "changes" ? h.action === "settings changed" : true;
}
// [{label, items}] in the order given (the server sends newest first).
function historyGroups(items, nowSec, filter = "all") {
  const groups = [];
  items.filter((h) => historyKeep(h, filter)).forEach((h) => {
    const label = dayLabel(h.at, nowSec);
    if (!groups.length || groups[groups.length - 1].label !== label) groups.push({ label, items: [] });
    groups[groups.length - 1].items.push(h);
  });
  return groups;
}
function historyRow(h) {
  const fmt = (v) => typeof v === "object" ? JSON.stringify(v) : String(v);
  let body = "";
  if (h.action === "settings changed") {
    body = Object.entries(h.detail).map(([k, c]) => `<div><b>${esc(fieldLabel(k))}</b> ${esc(fmt(c.from))} <span class="arrow">→</span> ${esc(fmt(c.to))}</div>`).join("");
  } else if (h.detail && h.detail.name) body = `<div>${esc(h.detail.name)}</div>`;
  else if (h.detail && h.detail.command) body = `<div>/${esc(h.detail.command)}</div>`;
  else if (h.detail && h.detail.error) body = `<div>${esc(h.detail.error.slice(-400))}</div>`;
  const time = new Date(h.at * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return `<li class="${/failed/.test(h.action) ? "fail" : ""}"><b style="text-transform:capitalize">${esc(h.action)}</b> <span class="when" title="${esc(new Date(h.at * 1000).toLocaleString())}">by ${esc(h.actor)} · ${esc(time)}</span>
      ${body ? `<div class="changes">${body}</div>` : ""}</li>`;
}
function historyHtml(items, nowSec, filter = "all") {
  const groups = historyGroups(items, nowSec, filter);
  const chips = `<div class="hist-filters" role="group" aria-label="Show">${HISTORY_FILTERS.map(([k, t]) => `<button type="button" class="small ghost" data-hist="${k}" aria-pressed="${k === filter}">${esc(t)}</button>`).join("")}</div>`;
  if (!groups.length) return chips + `<p class="muted">${filter === "all" ? "Nothing yet." : "Nothing matches this filter."}</p>`;
  return chips + groups.map((g) => `<h3 class="hist-day">${esc(g.label)}</h3><ul class="history">${g.items.map(historyRow).join("")}</ul>`).join("");
}
// ---- end history tab

async function tabHistory(host = $("#tab"), compact = false, filter = "all", window = {}) {
  const seq = S.tabSeq;
  const token = {}; host.historyToken = token;
  host.innerHTML = `<p class="muted">Loading…</p>`;
  const sid = S.current, path = `/api/servers/${sid}/history`;
  const fetchPage = (args) => api("GET", activityUrl(path, { paged: true, filter, ...args }));
  let page;
  try { page = await fetchPage({ ...window, limit: 10 }); }
  catch (e) { if (!tabGone(seq) && host.historyToken === token) loadFailed(host, e, () => tabHistory(host, compact, filter, window), "History didn't load."); return; }
  if (tabGone(seq) || !host.isConnected || host.historyToken !== token) return;
  host.innerHTML = `<div class="m-card"><div class="m-ch"><h2>History</h2><span class="muted small">Last 7 days</span></div>
    <div class="hist-filters" role="group" aria-label="Show">${HISTORY_FILTERS.map(([k,t]) => `<button type="button" class="small ghost" data-hist="${k}" aria-pressed="${k === filter}">${esc(t)}</button>`).join("")}</div><div data-history-list></div></div>`;
  host.querySelectorAll("[data-hist]").forEach(b => b.onclick = () => tabHistory(host, compact, b.dataset.hist, activityWindow(page)));
  mountActivity(host.querySelector("[data-history-list]"), page, {
    render: items => historyGroups(items, page.until, filter).map(g => `<h3 class="hist-day">${esc(g.label)}</h3><ul class="history">${g.items.map(historyRow).join("")}</ul>`).join("") || `<p class="muted">${filter === "all" ? "Nothing recorded in the last 7 days." : "Nothing matches this filter."}</p>`,
    load: fetchPage,
  });
}

// ---- map tab --------------------------------------------------------------------------
async function tabMap() {
  const box = $("#tab");
  if (!box.dataset.map) box.innerHTML = `<p class="muted">Loading…</p>`;
  let m;
  const seq = S.tabSeq;
  try { m = await api("GET", `/api/servers/${S.current}/map`); }
  catch (e) { if (!tabGone(seq)) loadFailed(box, e, tabMap, "The map status didn't load."); return; }
  if (S.tab !== "map" || tabGone(seq) || !box.isConnected) return;
  box.dataset.map = "1";
  if (m.unsupported) { box.innerHTML = `<div class="card"><h3 style="margin-top:0">${icon("map")} Live map</h3><p class="callout">${esc(m.unsupported)}</p></div>`; return; }
  const last = m.last || {};
  const offText = m.enabled && !m.applied ? "Switched on. Press <b>Apply</b> to start making the map."
    : !m.enabled && m.applied ? "Switched off. Press <b>Apply</b> to take it away." : "";
  let status;
  if (!m.applied) status = m.enabled ? "" : `<p class="muted">The live map is off.</p>`;
  else if (m.waiting) status = `<p class="muted">${esc(m.waiting)}${m.rendering ? " The current render is paused." : ""}</p>`;
  else if (m.rendering) status = `<p>${icon("restart", "spin")} Drawing the map now. Big worlds take a while the first time; after that only the parts that changed are redrawn.</p>`;
  else if (m.mode === "mod") status = m.ready
    ? `<p>${icon("check")} The map is up. It updates itself while the server is awake.</p>`
    : `<p class="muted">The map appears a few minutes after the server next starts. If it doesn't, check Console & logs for "BlueMap".</p>`;
  else if (last.finished) status = last.ok
    ? `<p>${icon("check")} Last drawn ${esc(agoAt(last.finished))} (took ${fmtTook(last.took)}).</p>`
    : `<p class="error">${icon("alert")} The last drawing failed ${esc(agoAt(last.finished))}: ${esc(last.error || "unknown error")}</p>`;
  else status = `<p class="muted">${m.queued ? "Waiting to be drawn…" : "Not drawn yet. It starts within a minute."}</p>`;
  box.innerHTML = `<div class="card">
      <h3 style="margin-top:0">${icon("map")} Live map</h3>
      <p class="muted small">${esc(m.how)}</p>
      ${offText ? `<p class="callout">${offText}</p>` : ""}
      ${status}
      <div class="map-actions">
        ${!m.enabled ? `<button class="primary" id="map-on">${icon("map")} Switch on the live map</button>` : ""}
        ${m.enabled && !m.applied ? `<button class="primary" id="map-apply">${icon("check")} Apply now</button>` : ""}
        ${m.ready ? `<a class="btnlink primary" href="${esc(m.url)}" target="_blank" rel="noopener">${icon("map")} Open the map</a>` : ""}
        ${m.applied && m.mode === "render" ? `<button id="map-now" ${m.rendering || m.queued ? "disabled" : ""}>${icon("restart")} Draw changes now</button>
          <button id="map-full" ${m.rendering || m.queued ? "disabled" : ""}>Redraw everything</button>` : ""}
        ${m.enabled ? `<button class="ghost" id="map-off">Switch it off</button>` : ""}
      </div>
      <p class="muted small" style="margin-bottom:0">Players see a <b>Map</b> button on this server's card once the map exists. The map shows the whole world, so anyone who can see this server on the player page can look around it.</p>
    </div>`;
  const ask = async (full) => {
    try { await api("POST", `/api/servers/${S.current}/map/render`, { full }); toast(full ? "Redrawing the whole map" : "Drawing the changes"); }
    catch (e) { toast(e.message, true); }
    tabMap();
  };
  // On/off lives here (also in Settings > Player page). It's a server setting, so it needs Apply.
  const applyMap = async () => {
    const restart = m.mode === "mod" && S.detail.status.state === "running";
    if (restart && !confirm("Apply now? The server restarts to add or remove the map, so anyone playing is disconnected for a minute.")) return;
    try { const job = await api("POST", `/api/servers/${S.current}/apply`); await followJob(job, "Applied"); }
    catch (e) { toast(e.message, true); }
    await loadDetail(true);
    refreshList();
  };
  const setMap = async (on) => {
    try {
      await api("PUT", `/api/servers/${S.current}`, { ...S.detail.settings, live_map: on });
      await loadDetail(false);
      const others = (S.detail.pending || []).filter((k) => k !== "live_map");
      if (others.length) { toast("Saved. You have other changes waiting too - press Apply when you're ready"); tabMap(); return; }
      await applyMap();
    } catch (e) { toast(e.message, true); }
  };
  if ($("#map-on")) $("#map-on").onclick = () => setMap(true);
  if ($("#map-off")) $("#map-off").onclick = () => { if (confirm("Switch the live map off? Players lose the Map button. The drawn map stays on disk.")) setMap(false); };
  if ($("#map-apply")) $("#map-apply").onclick = applyMap;
  if ($("#map-now")) $("#map-now").onclick = () => ask(false);
  if ($("#map-full")) $("#map-full").onclick = () => {
    if (confirm("Redraw the whole map from scratch? On a big world this keeps a couple of CPU cores busy for a long time.")) ask(true);
  };
  if (m.rendering || m.queued) setTimeout(() => { if (S.tab === "map") tabMap(); }, 10000);
}
// "3h 20m", "45m": playtime reads better in hours than in minutes.
const fmtPlay = (s) => s == null ? "–" : s < 60 ? (s > 0 ? "<1m" : "–") : s < 3600 ? `${Math.round(s / 60)}m`
  : s < 360000 ? `${Math.floor(s / 3600)}h ${String(Math.round((s % 3600) / 60)).padStart(2, "0")}m` : `${Math.round(s / 3600)}h`;

async function showPlaytime() {
  const box = $("#playtime");
  let r;
  try { r = await api("GET", `/api/servers/${S.current}/playtime`); }
  catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  if (!box.isConnected) return;
  const rows = r.players;
  box.innerHTML = `<h3 style="margin-top:0">${icon("users")} Who plays</h3>
    ${rows.length ? `<div style="overflow-x:auto"><table class="table playtime"><thead><tr><th>Player</th><th class="num">Today</th><th class="num">7 days</th>
      <th class="num">30 days</th><th class="num">All time</th><th>Last on</th></tr></thead><tbody>
      ${rows.map((p) => `<tr><td><img class="face-sm" src="https://mc-heads.net/avatar/${esc(encodeURIComponent(p.uuid || p.name))}/20" alt="" loading="lazy">${esc(p.name)}</td>
        <td class="num">${fmtPlay(p.today)}</td><td class="num">${fmtPlay(p.week)}</td><td class="num">${fmtPlay(p.month)}</td>
        <td class="num"><b>${fmtPlay(p.all_time)}</b></td><td>${p.last_seen ? esc(agoAt(p.last_seen)) : `<span class="muted">before Mudhut</span>`}</td></tr>`).join("")}
      </tbody></table></div>` : `<p class="muted">Nobody has played here yet.</p>`}
    <p class="muted small" style="margin-bottom:0">All time comes from the world's own stats, so it includes play from before Mudhut. Today, 7 and 30 days are counted by Mudhut every minute (days in ${esc(r.tz)}).</p>`;
}

const fmtTook = (s) => s == null ? "?" : s < 90 ? `${s}s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`;

async function tabCompose(host = $("#tab")) {
  host.innerHTML = `<div class="compose-head"><p class="muted small" style="margin:0">${icon("info")} Generated from the settings every time you press Apply. Read-only - secrets are masked. Change the settings instead.</p>
    <button class="small" id="yaml-copy" disabled>${icon("copy")}Copy</button></div><pre class="yaml" id="yaml">Loading…</pre>`;
  const seq = S.tabSeq;
  try {
    const yaml = await api("GET", `/api/servers/${S.current}/compose`);
    if (tabGone(seq)) return;
    $("#yaml").textContent = yaml;
    const copy = $("#yaml-copy"); copy.disabled = false;
    copy.onclick = () => navigator.clipboard.writeText($("#yaml").textContent).then(() => toast("Copied"), () => toast("Could not copy", true));
  } catch (e) { if (!tabGone(seq)) loadFailed($("#yaml"), e, () => tabCompose(host), "The compose file didn't load."); }
}

// ---- health tab ---------------------------------------------------------------------
const SEV_TEXT = { ok: "Healthy", warn: "Worth a look", bad: "Needs attention", pending: "Awaiting first check" };

// ---- health summary: what Mudhut looked for, and what it found ---------------------------------------------
const HEALTH_CHECKS = [
  ["crash", "No crashes", "crash", "crashes"], ["oom", "Enough memory", "out-of-memory stop", "out-of-memory stops"],
  ["lag", "No lag spikes", "lag spike", "lag spikes"], ["watchdog", "Server never froze", "freeze", "freezes"],
  ["java", "Right Java version", "Java problem", "Java problems"], ["deps", "No mod problems", "mod problem", "mod problems"],
  ["errors", "No error floods in the log", "error flood", "error floods"], ["stopped", "No unexpected stops", "unexpected stop", "unexpected stops"],
  ["mod", "No mod failed to load", "mod failure", "mod failures"],
];
// One row per thing Mudhut watches: ok when it has not happened in the last day, otherwise how many times.
const MEM_WARN = 95;      // where health.py starts to call memory a problem (Java keeps its heap, so lower is normal)
const EVENT_CAP = 300;    // the server returns at most this many events
function healthChecks(h, nowSec) {
  const day = (h.events || []).filter((e) => nowSec - e.at <= 86400 && e.severity !== "info");     // notes are not failures
  const rows = HEALTH_CHECKS.map(([kind, ok, one, many]) => {
    const n = h.summary ? (h.summary.today[kind] || 0) : day.filter((e) => e.kind === kind).length;
    return { kind, ok: n === 0, text: n === 0 ? ok : `${n} ${n === 1 ? one : many} today` };
  });
  if (h.mem_pct != null) rows.unshift({ kind: "memory", ok: h.mem_pct < MEM_WARN, text: h.mem_pct < MEM_WARN ? `Memory ${Math.round(h.mem_pct)}% used` : `Memory ${Math.round(h.mem_pct)}% used - at its limit` });
  return rows;
}
// The three numbers beside the status: problems this week, the last one, and memory.
function healthFacts(h, nowSec) {
  const bad = (h.events || []).filter((e) => e.severity !== "info");
  const last = h.summary ? h.summary.last_problem : bad.length ? Math.max(...bad.map((e) => e.at)) : null;
  const days = last == null ? null : Math.floor((nowSec - last) / 86400);
  return [["Problems this week", h.summary ? String(h.summary.week_problems) : (h.events || []).length >= EVENT_CAP ? `${EVENT_CAP}+` : String(bad.length)],
    ["Last problem", last == null ? "None" : days < 1 ? "Today" : days === 1 ? "Yesterday" : `${days} days ago`],
    ["Memory", h.mem_pct == null ? "–" : `${Math.round(h.mem_pct)}%`]];
}
// ---- end health summary

async function tabHealth(host = $("#tab")) {
  host.innerHTML = `<p class="muted">Loading…</p>`;
  let h;
  const seq = S.tabSeq;
  try { h = await api("GET", `/api/servers/${S.current}/health`); }
  catch (e) { if (!tabGone(seq)) loadFailed(host, e, () => tabHealth(host), "Health didn't load."); return; }
  if (tabGone(seq)) return;
  const s = S.detail.settings;
  const recs = h.recommendations.map((r, i) => `
    <div class="card rec ${esc(r.severity)}">
      <h3>${esc(r.title)}</h3><p class="muted">${esc(r.why)}</p>
      ${r.steps.length ? `<ul>${r.steps.map((st) => `<li>${esc(st)}</li>`).join("")}</ul>` : ""}
      ${r.links.length ? `<div class="links">${r.links.map(([l, u]) => `<a href="${esc(u)}" target="_blank" rel="noopener">${icon("link")}${esc(l)}</a>`).join("")}</div>` : ""}
      ${r.build_more ? `<button class="primary small" data-world-rec="${i}">Build more (+1000)</button>` : ""}
      ${Object.keys(r.patch).length ? `<button class="primary small" data-patch="${i}">${icon("check")}Use these settings</button>
        <span class="muted small">${Object.entries(r.patch).map(([k, v]) => `${esc(fieldLabel(k))}: ${esc(s[k])} → <b>${esc(v)}</b>`).join(" · ")} - then press Apply</span>` : ""}
    </div>`).join("");
  const now = h.now || Date.now() / 1000;                // the server's clock, so a wrong clock here cannot move "today"
  const unchecked = h.checked === false && h.status === "ok";   // "Healthy" would claim a look that never happened
  const sev = unchecked ? "pending" : h.status;
  (S.warnCount ||= {})[S.current] = Math.max(healthChecks(h, now).filter((c) => !c.ok).length, h.recommendations.length);
  renderTabHints();
  host.innerHTML = `
    <div class="card health-card">
      <div class="health-head"><span class="big-dot ${esc(sev)}"></span>
        <div><b style="font-size:1.1rem">${SEV_TEXT[sev]}</b>
          <div class="muted small">${unchecked
            ? "Mudhut hasn't read this server's log yet. It looks every 5 minutes once the server exists in Docker, so check back after it has run."
            : `Mudhut reads this server's log and crash reports every 5 minutes${h.checked_at ? ` (last look ${esc(sinceAt(h.checked_at))})` : ""}. Suggestions use the last 24 hours.`}</div></div></div>
      <dl class="health-facts">${healthFacts(h, now).map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(unchecked && k !== "Memory" ? "–" : v)}</dd></div>`).join("")}</dl>
      <ul class="health-checks">${healthChecks(h, now).map((c) => unchecked && c.ok
        ? `<li class="wait">${icon("clock")}<span>${esc(c.text)} - not checked yet</span></li>`
        : `<li class="${c.ok ? "ok" : "bad"}">${icon(c.ok ? "check" : "alert")}<span>${esc(c.text)}</span></li>`).join("")}</ul>
    </div>
    ${recs || (unchecked ? "" : `<div class="card"><p style="margin:0">${icon("check")} Nothing to fix - no lag, crashes or memory trouble in the last day.</p></div>`)}
    <div class="card" style="margin-top:16px"><h3>${icon("clock")}Last 7 days</h3>
      <div data-health-events></div>
    </div>
    <div id="findmod-box"></div>`;
  const sid = S.current;
  mountActivity(host.querySelector("[data-health-events]"), { ...h.event_page, items: h.events }, {
    render: items => items.length ? `<ul class="events">${items.map(e => `<li><span class="dot ${e.severity === "bad" ? "exited" : e.severity === "warn" ? "restarting" : "created"}" title="${esc(e.severity)}"></span><span class="t">${esc(e.title)}</span><span class="when">${esc(new Date(e.at * 1000).toLocaleString())}</span></li>`).join("")}</ul>` : `<p class="muted">Nothing noted.</p>`,
    load: args => api("GET", activityUrl(`/api/servers/${sid}/health/events`, args)),
  });
  loadFindmod();
  host.querySelectorAll("[data-world-rec]").forEach(b => b.onclick = () => {
    S.worldPrefill = {sid:S.current, ...h.recommendations[+b.dataset.worldRec].build_more};
    S.tab = "world"; renderDetail();
  });
  host.querySelectorAll("[data-patch]").forEach((b) => (b.onclick = () => {
    const r = h.recommendations[Number(b.dataset.patch)];
    saveSettings(r.patch, "Saved - press Apply to use them").then(() => { S.tab = "health"; renderDetail(); })
      .catch((e) => toast(e.message, true));
  }));
}

// ---- stats tab ----------------------------------------------------------------------
const RANGE_LABELS = [["6h", "6 hours"], ["24h", "24 hours"], ["7d", "7 days"], ["14d", "14 days"]];

function fmtBytes(n) {
  if (n == null) return "–";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n >= 100 || i === 0 ? Math.round(n) : n.toFixed(1)} ${u[i]}`;
}
const fmtRate = (n) => n == null ? "–" : `${fmtBytes(n)}/s`;
const fmtCores = (n) => n == null ? "–" : n === 0 ? "0" : n.toFixed(n < 10 ? 2 : 1);

// ---- stats summary: four numbers for the range on show --------------------------------------------------------
function statsSummary(m) {
  const nums = (a) => a.filter((v) => v != null);
  const max = (a) => (nums(a).length ? Math.max(...nums(a)) : null);
  const avg = (a) => (nums(a).length ? nums(a).reduce((s, v) => s + v, 0) / nums(a).length : null);
  const awake = m.running.length ? Math.round((m.running.filter(Boolean).length / m.running.length) * 100) : null;
  const peakPlayers = max(m.players), peakMem = max(m.mem), avgCpu = avg(m.cpu);
  const cap = nums(m.lim).length ? Math.max(...nums(m.lim)) : null;
  const coarse = m.bucket > 60;                                    // long ranges are averaged into wider slots
  const slot = m.bucket >= 3600 ? `${m.bucket / 3600}-hour` : `${Math.round(m.bucket / 60)}-minute`;
  return [
    ["Peak players", peakPlayers == null ? "–" : String(Math.round(peakPlayers)), coarse ? `most in any ${slot} slot` : "most at once in this range"],
    m.cpu_peak ? ["Busiest CPU", max(m.cpu) == null ? "–" : `${fmtCores(max(m.cpu))} cores`, "the busiest minute"]
      : ["Average CPU", avgCpu == null ? "–" : `${fmtCores(avgCpu)} cores`, "over this range"],
    ["Memory high", peakMem == null ? "–" : `${(peakMem / 1024).toFixed(1)} GB`, (coarse ? `highest ${slot} average` : "highest reading") + (cap ? `, cap ${(cap / 1024).toFixed(1)} GB` : "")],
    ["Awake", awake == null ? "–" : `${awake}%`, coarse ? `of the ${slot} slots had it awake` : "of the time"],
  ];
}
// ---- end stats summary

async function tabStats(host = $("#tab")) {
  const rng = S.statsRange || "6h";
  const box = host;
  if (!box.querySelector("#charts")) {
    box.innerHTML = `<div class="range-row">${RANGE_LABELS.filter(([k]) => k !== "14d").map(([k, l]) => `<button class="small" data-range="${k}">${l}</button>`).join("")}
      <span class="muted small">Sampled every minute · kept 14 days</span></div>
      <div class="stats" id="stats-summary"></div>
      <div class="charts" id="charts"><p class="muted">Loading…</p></div><div id="stats-table"></div>
      <div class="card" id="playtime"><h3 style="margin-top:0">${icon("users")} Who plays</h3><p class="muted">Loading…</p></div>`;
    showPlaytime();
    box.querySelectorAll("[data-range]").forEach((b) => (b.onclick = () => { S.statsRange = b.dataset.range; tabStats(host); }));
  }
  box.querySelectorAll("[data-range]").forEach((b) => b.classList.toggle("active", b.dataset.range === rng));
  const charts = box.querySelector("#charts");
  charts.classList.add("loading");    // refetch keeps the frame
  let m;
  const seq = S.tabSeq;
  try { m = await api("GET", `/api/servers/${S.current}/metrics?range=${rng}`); }
  catch (e) { if (!tabGone(seq) && charts.isConnected) { charts.classList.remove("loading"); loadFailed(charts, e, () => tabStats(host), "The graphs didn't load."); } return; }
  if (tabGone(seq) || !charts.isConnected) return;
  charts.classList.remove("loading");
  if (TOP_OF[S.tab] !== "overview") return;
  const gb = (v) => v == null ? null : v / 1024;
  const lims = m.lim.filter((x) => x != null);
  const defs = [
    { key: "cpu", title: m.cpu_peak ? "CPU (peak)" : "CPU", unit: "cores in use", fmt: fmtCores, series: [{ name: "CPU", values: m.cpu }],
      note: "1.0 = one full core. Minecraft's main game loop runs on one core." + (m.cpu_peak ? " Each point is the busiest minute in that stretch, so short spikes still show." : "") },
    { key: "mem", title: "Memory", unit: "GB", fmt: (v) => v == null ? "–" : v.toFixed(1),
      series: [{ name: "Used", values: m.mem.map(gb) }],
      ref: lims.length ? { value: Math.max(...lims) / 1024, label: "cap" } : null },
    { key: "players", title: "Players online", unit: "", fmt: (v) => v == null ? "–" : String(Math.round(v)),
      series: [{ name: "Players", values: m.players }], integer: true },
    { key: "net", title: "Network", unit: "", fmt: fmtRate, bytes: true,
      series: [{ name: "In", values: m.rx }, { name: "Out", values: m.tx }] },
    { key: "disk", title: "World size", unit: "", fmt: fmtBytes, bytes: true, series: [{ name: "World", values: m.disk }] },
  ];
  $("#stats-summary").innerHTML = statsSummary(m).map(([k, v, hint]) => `<div class="card stat"><div class="label">${esc(k)}</div><div class="value">${esc(v)}</div><div class="hint">${esc(hint)}</div></div>`).join("");
  charts.innerHTML = defs.map((d) => `<div class="card chart-card" id="ch-${d.key}"></div>`).join("");
  for (const d of defs) drawChart($(`#ch-${d.key}`), m.t, d, m);
  const rows = m.t.map((t, i) => [t, m.running[i], m.cpu[i], m.mem[i], m.players[i], m.rx[i], m.tx[i], m.disk[i]]).reverse().slice(0, 200);
  $("#stats-table").innerHTML = `<details class="data-table"><summary>Show the numbers as a table</summary>
    <div class="card table-card" style="margin-top:8px;overflow-x:auto"><table class="table"><thead><tr><th>Time</th><th>Awake</th><th>CPU</th><th>Memory</th><th>Players</th><th>In</th><th>Out</th><th>World</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td>${new Date(r[0] * 1000).toLocaleString()}</td><td>${r[1] ? "yes" : "asleep"}</td><td class="num">${fmtCores(r[2])}</td>
      <td class="num">${r[3] == null ? "–" : (r[3] / 1024).toFixed(1) + " GB"}</td><td class="num">${r[4] ?? "–"}</td>
      <td class="num">${fmtRate(r[5])}</td><td class="num">${fmtRate(r[6])}</td><td class="num">${fmtBytes(r[7])}</td></tr>`).join("")}
    </tbody></table></div></details>`;
}

// One small line chart. One series = no legend (the title names it); two = legend + end labels.
function niceMax(v) {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const k of [1, 2, 2.5, 5, 10]) if (k * p >= v) return k * p;
  return 10 * p;
}

function drawChart(card, ts, d, m) {
  const NS = "http://www.w3.org/2000/svg";
  const colors = ["var(--chart-1)", "var(--chart-2)"];
  const series = d.series.map((s, i) => ({ ...s, color: colors[i] }));
  const last = (vals) => { for (let i = vals.length - 1; i >= 0; i--) if (vals[i] != null) return vals[i]; return null; };
  card.innerHTML = `<h3>${esc(d.title)}</h3>
    <div class="now">${series.length > 1
      ? series.map((s) => `${esc(d.fmt(last(s.values)))}<small>${esc(s.name.toLowerCase())}</small>`).join(" ")
      : `${esc(d.fmt(last(series[0].values)))}<small>${esc(d.unit)}</small>`}</div>
    ${series.length > 1 ? `<div class="chart-legend">${series.map((s) => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join("")}</div>` : ""}
    ${d.note ? `<div class="muted small" style="margin-bottom:4px">${esc(d.note)}</div>` : ""}`;
  const all = series.flatMap((s) => s.values).filter((v) => v != null);
  if (!all.length) {
    card.insertAdjacentHTML("beforeend", `<div class="chart-empty">${esc(d.empty || ("No samples yet" + (m.running.some(Boolean) ? "" : " - the server has been asleep") + "."))}</div>`);
    return;
  }
  const W = Math.max(260, card.clientWidth - 32), H = 170, L = 50, R = 34, T = 8, B = 20;
  const x0 = m.from, x1 = m.to;
  const peak = Math.max(...all, d.ref ? d.ref.value : 0) * 1.05;
  // Byte axes step in whole KB/MB/GB (1024s), so ticks read 100 KB/s, not 97.7.
  const unit = d.bytes && peak > 0 ? Math.pow(1024, Math.floor(Math.log(peak) / Math.log(1024))) : 1;
  const top = niceMax(peak / unit) * unit;
  const X = (t) => L + ((t - x0) / (x1 - x0)) * (W - L - R);
  const Y = (v) => T + (1 - v / top) * (H - T - B);
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `${d.title} over the selected range. Use the arrow keys to read values; the table below has every number.`);
  const add = (tag, attrs, text) => {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    if (text != null) el.textContent = text;
    svg.appendChild(el);
    return el;
  };
  for (const f of [0, 0.5, 1]) {      // recessive hairline grid at clean values
    const v = top * f;
    add("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: "grid" });
    add("text", { x: L - 6, y: Y(v) + 4, "text-anchor": "end", class: "axis" }, d.integer ? String(Math.round(v)) : d.fmt(v));
  }
  const span = x1 - x0;
  const tfmt = (t) => new Date(t * 1000).toLocaleString([], span > 86400 * 1.5 ? { weekday: "short", day: "numeric" } : { hour: "2-digit", minute: "2-digit" });
  [x0, x0 + span / 2, x1].forEach((t, i) => add("text", { x: X(t), y: H - 4, "text-anchor": ["start", "middle", "end"][i], class: "axis" }, tfmt(t)));
  if (d.ref) {
    add("line", { x1: L, x2: W - R, y1: Y(d.ref.value), y2: Y(d.ref.value), class: "ref" });
    add("text", { x: W - R + 4, y: Y(d.ref.value) + 4, class: "ref-label" }, d.ref.label);
  }
  // Gaps (asleep / no sample) break the line rather than being drawn as zero.
  const gapAfter = m.bucket * 1.5;
  for (const s of series) {
    let path = "", area = "", runStart = null, prevT = null, prevX = null;
    const close = () => { if (runStart != null) area += `L${prevX},${Y(0)}L${runStart},${Y(0)}Z`; runStart = null; };
    ts.forEach((t, i) => {
      const v = s.values[i];
      if (v == null || (prevT != null && t - prevT > gapAfter)) close();
      if (v == null) { prevT = null; return; }
      const px = X(t), py = Y(v);
      if (runStart == null) { path += `M${px},${py}`; area += `M${px},${Y(0)}L${px},${py}`; runStart = px; }
      else { path += `L${px},${py}`; area += `L${px},${py}`; }
      prevT = t; prevX = px;
    });
    close();
    if (series.length === 1) add("path", { d: area, fill: s.color, "fill-opacity": ".1", stroke: "none" });
    add("path", { d: path, fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" });
    const li = s.values.map((v, i) => (v != null ? i : -1)).filter((i) => i >= 0).pop();
    if (li != null) {
      add("circle", { cx: X(ts[li]), cy: Y(s.values[li]), r: 4, fill: s.color, stroke: "var(--panel)", "stroke-width": 2 });
      if (series.length > 1 && d.endLabels !== false) add("text", { x: X(ts[li]) + 7, y: Y(s.values[li]) + 4, class: "end-label" }, s.name);
    }
  }
  const xhair = add("line", { y1: T, y2: H - B, class: "xhair", visibility: "hidden" });
  card.appendChild(svg);
  const tip = document.createElement("div");
  tip.className = "chart-tip";
  tip.hidden = true;
  card.appendChild(tip);
  const hide = () => { tip.hidden = true; xhair.setAttribute("visibility", "hidden"); };
  // Crosshair snaps to the nearest sample; one tooltip lists every series. Text via textContent only.
  const showAt = (idx) => {
    const r = svg.getBoundingClientRect();
    const px = X(ts[idx]);
    xhair.setAttribute("x1", px); xhair.setAttribute("x2", px); xhair.setAttribute("visibility", "visible");
    tip.replaceChildren();
    const tt = document.createElement("div"); tt.className = "tt"; tt.textContent = new Date(ts[idx] * 1000).toLocaleString();
    tip.appendChild(tt);
    for (const s of series) {
      const row = document.createElement("div"); row.className = "row";
      const key = document.createElement("i"); key.style.background = s.color;
      const val = document.createElement("b"); const v = s.values[idx];
      val.textContent = v == null ? (m.running[idx] ? "–" : "asleep") : d.fmt(v) + (d.unit && series.length === 1 ? ` ${d.unit}` : "");
      const nm = document.createElement("span"); nm.className = "muted"; nm.textContent = s.name;
      row.append(key, val, nm); tip.appendChild(row);
    }
    tip.hidden = false;
    const cardR = card.getBoundingClientRect();
    const left = r.left - cardR.left + (px / W) * r.width;
    tip.style.top = `${r.top - cardR.top + 4}px`;
    tip.style.left = `${Math.min(Math.max(left + 10, 4), cardR.width - tip.offsetWidth - 4)}px`;
  };
  const nearest = (clientX) => {
    const r = svg.getBoundingClientRect();
    const sx = ((clientX - r.left) / r.width) * W;
    let best = -1, bestD = Infinity;
    ts.forEach((t, i) => { const dd = Math.abs(X(t) - sx); if (dd < bestD) { bestD = dd; best = i; } });
    return bestD > 40 ? -1 : best;
  };
  svg.addEventListener("pointermove", (e) => { const i = nearest(e.clientX); if (i < 0) hide(); else showAt(i); });
  svg.addEventListener("pointerleave", hide);
  svg.tabIndex = 0;
  let kbd = ts.length - 1;
  svg.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    kbd = Math.max(0, Math.min(ts.length - 1, kbd + (e.key === "ArrowRight" ? 1 : -1)));
    showAt(kbd);
    e.preventDefault();
  });
  svg.addEventListener("focus", () => showAt(kbd));
  svg.addEventListener("blur", hide);
}

// ---- modpack tab ------------------------------------------------------------------
async function saveSettings(patch, okText) {
  const r = await api("PUT", `/api/servers/${S.current}`, { ...S.detail.settings, ...patch });
  toast(Object.keys(r.changes).length ? okText : "Nothing changed");
  await loadDetail(true);
  refreshList();
}

const SOURCES = [["none", "No pack", "Plain server - vanilla, Paper, or loader + your own mods", "home"],
                 ["modrinth", "Modrinth", "Pick a modpack and pin a version", "pack"],
                 ["curseforge", "CurseForge", "Needs a CurseForge API key (settings)", "pack"],
                 ["custom", "Build my own", "Pick mods from Modrinth, one by one", "plus"],
                 ["packwiz", "packwiz URL", "Your own pack, published as pack.toml", "link"]];

function packSummary(s) {
  if (s.pack_source === "modrinth") return `Modrinth · ${s.modrinth_project} · ${s.pack_label || s.modrinth_version}`;
  if (s.pack_source === "curseforge") return `CurseForge · ${s.cf_slug} · ${s.pack_label || "file " + s.cf_file_id}`;
  if (s.pack_source === "packwiz") return `packwiz · ${s.pack_url}`;
  if (s.pack_source === "custom") return `Your own pack · ${s.pack_label || s.name} · ${s.custom_mods.length} mods · ${s.type.toLowerCase()} ${s.version}`;
  return "No modpack";
}

// ---- swap a mod: pick the replacement from the search, and the old one is taken out once it is in -------------
function swapNote(from) {
  return from ? `<div class="callout swap-note"><span>Swapping <b>${esc(from.title)}</b>: search for the mod to put in its place. <b>${esc(from.title)}</b> is removed once the new one is added.</span>
    <button class="small" id="swap-cancel">Cancel</button></div>` : "";
}
async function swapOut(sid, from) {
  try { return { pack: await api("DELETE", `/api/servers/${sid}/pack/mods/${from.project_id}`) }; }
  catch (e) { return { error: e.message }; }
}
// ---- end swap

// ---- shader support: one press adds Oculus (Forge/NeoForge) or Iris (Fabric/Quilt) for players only ----------
const SHADER_SLUGS = ["oculus", "iris", "optifine"];
function shaderOffer(p) {
  const c = (p.checks || []).find((x) => x.id === "shaders");
  return c ? { slug: c.fix.slug, name: c.fix.name } : null;
}
// The pack's sanity checks (see mudhut/packcheck.py), each with its one-press fix when there is one.
function checkRow(c) {
  const fix = !c.fix ? "" : c.fix.kind === "shaders" ? `<button id="pack-shaders" class="small">${icon("plus")}Add ${esc(c.fix.name)}</button>`
    : c.fix.kind === "players-only" ? `<button class="small" data-fix-players-only="${esc(c.fix.mods.map((m) => m.project_id).join(","))}">Make them players only</button>`
    : c.fix.kind === "server-only" ? `<button class="small" data-fix-server-only="${esc(c.fix.mods.map((m) => m.project_id).join(","))}">Make them server only</button>` : "";
  return `<li class="check-row ${esc(c.level)}"><div><b>${esc(c.title)}</b><span class="small muted">${esc(c.detail)}</span></div>${fix}</li>`;
}
async function addShaderSupport(sid, offer) {
  let r = await api("POST", `/api/servers/${sid}/pack/mods`, { project: offer.slug });
  const m = r.mods.find((x) => x.slug === offer.slug);
  if (m && m.server !== "unsupported") r = await api("POST", `/api/servers/${sid}/pack/mods/${m.project_id}/side`, { client_only: true });
  let rebuilt = false;
  try { r = await api("POST", `/api/servers/${sid}/pack/rebuild`); rebuilt = true; } catch { /* something else for the server is waiting: that needs Apply */ }
  return { pack: r, rebuilt };
}
// ---- end shader support

function tabPack() {
  const s = S.detail.settings;
  if (s.type === "CUSTOM") return tabServerPack();
  const src = S.packSource && S.packSourceFor === S.current ? S.packSource : s.pack_source;
  $("#tab").innerHTML = `
    <div class="card" style="margin-bottom:16px">
      <div class="stat"><div class="label">${icon("pack")}Currently pinned</div></div>
      <div style="font-size:1.15rem;font-weight:750;margin:.3em 0 .4em">${esc(packSummary(s))}</div>
      <p class="muted" style="margin:0">Changing the pack or its version only takes effect when you press <b>Apply</b>.
        ${s.backup_before_apply ? "The world is backed up automatically first." : "<b>Back up before apply is OFF</b> - turn it on in Settings."}
        Players update their own pack to the same version (Prism / CurseForge app).</p>
    </div>
    <div class="choice-row">${SOURCES.map(([k, t, h, ic]) => `
      <button class="${k === src ? "picked" : ""}" data-src="${k}">${icon(ic)}<b>${t}</b><small>${h}</small></button>`).join("")}</div>
    <div id="pack-body" style="margin-top:16px"></div>
    ${src !== "custom" || s.pack_source !== "custom" ? `<div class="card" id="personal-card" style="margin-top:14px"></div>` : ""}`;
  loadPersonal();
  $("#tab").querySelectorAll("[data-src]").forEach((b) => (b.onclick = () => {
    S.packSource = b.dataset.src; S.packSourceFor = S.current; tabPack();
  }));
  const body = $("#pack-body");
  if (src === "none") {
    body.innerHTML = s.pack_source === "none"
      ? `<p class="muted">This server runs without a modpack. Type and version are in Settings.</p>`
      : `<div class="card"><p>Turn the pack off? The server goes back to the type/version in Settings.
           <b>Blocks and items from the pack's mods will disappear from the world.</b></p>
         <button class="danger" id="pack-off">${icon("trash")}Remove pack</button></div>`;
    const off = $("#pack-off");
    if (off) off.onclick = () => confirm("Remove the modpack from this server?") &&
      saveSettings({ pack_source: "none", pack_label: "" }, "Pack removed - press Apply").catch((e) => toast(e.message, true));
    return;
  }
  if (src === "custom") { packEditor(body, s); return; }
  if (src === "packwiz") {
    body.innerHTML = `<form class="card" id="pw-form"><label>pack.toml URL
        <input name="url" value="${esc(s.pack_url)}" placeholder="https://packs.example.com/classic/pack.toml" required>
        <small>Apply saves a verified snapshot. Restarts keep that snapshot; press Apply to adopt changes from this URL.</small></label>
      <button class="primary" type="submit">${icon("check")}Use this pack</button></form>`;
    $("#pw-form").onsubmit = (e) => {
      e.preventDefault();
      saveSettings({ pack_source: "packwiz", pack_url: e.target.elements.url.value.trim(), pack_label: "" }, "Pack set - press Apply")
        .catch((ex) => toast(ex.message, true));
    };
    return;
  }
  if (src === "curseforge" && !S.me.has_cf_key) {
    body.innerHTML = `<div class="card"><p>CurseForge needs an API key. Get one at
      <a href="https://console.curseforge.com/" target="_blank" rel="noopener">console.curseforge.com</a>, then add it under
      <b>Settings</b> (top right).</p><button id="open-settings">${icon("gear")}Open settings</button></div>`;
    $("#open-settings").onclick = () => openSettingsDialog("general");
    return;
  }
  const current = src === "modrinth" ? (s.pack_source === "modrinth" ? s.modrinth_project : "")
                                     : (s.pack_source === "curseforge" ? s.cf_slug : "");
  body.innerHTML = `
    <form class="inline-form" id="pack-search"><input name="q" placeholder="Search ${src === "modrinth" ? "Modrinth" : "CurseForge"} modpacks - or paste the pack's link" required>
      <button class="primary" type="submit">${icon("search")}Search</button></form>
    <div id="pack-results" style="margin-top:12px"></div>
    <div id="pack-versions" style="margin-top:12px"></div>`;
  $("#pack-search").onsubmit = async (e) => {
    e.preventDefault();
    const out = $("#pack-results");
    const link = packFromLink(e.target.elements.q.value);
    if (link) {
      out.innerHTML = "";
      if (link.source !== src) { S.packSource = link.source; S.packSourceFor = S.current; tabPack(); }
      showVersions(link.source, link.slug);
      return;
    }
    out.innerHTML = `<p class="muted">Searching…</p>`;
    try {
      const hits = await api("GET", `/api/packs/search?source=${src}&q=${encodeURIComponent(e.target.elements.q.value)}`);
      out.innerHTML = `<ul class="pack-list">${hits.map((h) => `
        <li><button data-project="${esc(h.id)}">${h.icon ? `<img src="${esc(h.icon)}" alt="" loading="lazy">` : "<span class='noicon'></span>"}
          <span><b>${esc(h.title)}</b><small>${esc(h.summary)}</small></span>
          <span class="muted small">${Number(h.downloads).toLocaleString()} ↓</span></button></li>`).join("") || "<li class='muted'>No packs found.</li>"}</ul>`;
      out.querySelectorAll("[data-project]").forEach((b) => (b.onclick = () => { out.innerHTML = ""; showVersions(src, b.dataset.project); }));
    } catch (ex) { out.innerHTML = `<p class="error">${esc(ex.message)}</p>`; }
  };
  if (current) showVersions(src, current);
}

// ---- server pack (a zip from a link) for a custom server -----------------------------------
const packSize = (n) => n >= 1024 ** 3 ? `${(n / 1024 ** 3).toFixed(1)} GB` : `${Math.round(n / 1024 ** 2)} MB`;
function serverPackLastHtml(last) {
  if (!last) return "";
  const moved = (last.moved_aside || []).map((m) => `<code>${esc(m.name)}</code> is now <code>${esc(m.to)}</code>`);
  return `<div class="callout"><b>Installed ${esc(last.label)}</b> <span class="muted small">${last.file ? `from ${esc(last.file)}` : last.upload ? `from ${esc(last.upload)} (uploaded)` : ""} ${new Date(last.at * 1000).toLocaleString()} by ${esc(last.who)} - ${last.files.toLocaleString()} files, ${packSize(last.size)}</span>
    ${moved.length ? `<p class="small">Your old files were set aside, not deleted: ${moved.join("; ")}. Copy any settings you changed (usually from the old <code>config</code> folder) into the new ones, then delete the old folders when you are happy.</p>` : ""}
    ${last.kept?.length ? `<p class="muted small">Left as they were: ${last.kept.map((k) => `<code>${esc(k)}</code>`).join(", ")}.</p>` : ""}
    ${Object.keys(last.suggested || {}).length ? `<p class="small">Mudhut filled in the launcher settings from the pack (${Object.keys(last.suggested).map((k) => esc(k.replace("_", " "))).join(", ")}). Check them in Settings.</p>` : ""}
    ${last.memory_note ? `<p class="small"><b>Memory:</b> big packs such as GregTech New Horizons want at least 6 GB; this server has less. Raise it in Settings.</p>` : ""}
    <p class="small">Press <b>Apply</b> to start the server on the new pack. The first start can take several minutes.</p></div>`;
}
// Sends a file as the raw request body with a progress callback (fetch cannot report upload progress).
function uploadFile(path, file, onProgress) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", path);
    x.setRequestHeader("X-Mudhut", "1");
    x.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded, e.total); };
    x.onerror = () => reject(new Error("The upload was interrupted"));
    x.onload = () => {
      let data = x.responseText;
      try { data = JSON.parse(data); } catch { /* plain text */ }
      if (x.status >= 200 && x.status < 300) resolve(data);
      else reject(new Error(errorText(data, x.status)));
    };
    x.send(file);
  });
}
const UPLOAD_HINT = "Very large files often fail through a reverse proxy or Cloudflare (Cloudflare stops uploads over 100 MB). Copy the .zip into the server's folder over the network share instead: it is then listed on this tab with an Install this one button. Or open Mudhut on your home network address and drop it in there.";
async function tabServerPack() {
  const box = $("#tab"), sid = S.current;
  box.innerHTML = `<p class="muted">Loading…</p>`;
  let st;
  try { st = await api("GET", `/api/servers/${sid}/serverpack`); } catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  if (S.current !== sid || S.tab !== "pack") return;
  box.innerHTML = `<div class="card">
      <h3 style="margin-top:0">${icon("pack")}Install a server pack</h3>
      <p>For packs with their own launcher, such as GregTech New Horizons. Give Mudhut the server pack <b>.zip</b> and it unpacks it safely into the server folder.</p>
      <ul class="small muted">
        <li>The server must be stopped, and it is backed up first.</li>
        <li>Your world, <code>server.properties</code>, player lists and logs are never replaced.</li>
        <li>On an update, your old <code>mods</code>, <code>config</code> and <code>libraries</code> folders are set aside (not deleted) so old and new mods are never mixed, and your changed settings can be copied across by hand. Those set-aside folders stay in the server folder but are left out of backups.</li>
      </ul>
      <label class="manage-form">Version name <input id="sp-label" required maxlength="40" pattern="[A-Za-z0-9][A-Za-z0-9._+\\-]*" placeholder="2.8.0" autocomplete="off">
        <small>Used to name the folders that are set aside, so use a different one for each update.</small></label>
      <div id="sp-drop" class="dropzone" tabindex="0" role="button" aria-label="Choose or drop the server pack zip">
        <b>Drop the server pack .zip here</b><span class="muted small">or press to choose it from your computer</span>
        <input type="file" id="sp-file" accept=".zip,application/zip" hidden>
        <div class="meter" id="sp-meter" hidden><span style="width:0%"></span></div><span id="sp-sent" class="small muted"></span>
      </div>
      ${st.zips.length ? `<h4 style="margin:14px 0 4px">Zip files already in the server folder</h4>
        <ul class="mod-list">${st.zips.map((z) => `<li class="mod-row adopt-row sp-zip-row"><span class="mod-text"><code>${esc(z.name)}</code> <span class="muted small">${packSize(z.size)}</span>
          <button class="small" data-sp-zip="${esc(z.name)}">Install this one</button></span></li>`).join("")}</ul>` : `<p class="muted small">Tip: you can also copy the .zip into this server's folder over the network share and it will be listed here. That is the reliable way for very large files.</p>`}
      <details style="margin-top:14px"><summary>Or download it from a link</summary>
        <form id="sp-form" class="manage-form">
          <label>Link to the server pack .zip <input name="url" type="url" required maxlength="500" placeholder="https://downloads.gtnewhorizons.com/ServerPacks/GT_New_Horizons_2.8.0_Server_Java_17-25.zip" autocomplete="off"></label>
          <label>SHA-256 checksum <input name="sha256" required minlength="64" maxlength="64" pattern="[A-Fa-f0-9]{64}" placeholder="64 letters and numbers, from the download page" autocomplete="off" spellcheck="false"></label>
          <div class="manage-actions"><button class="primary" type="submit">${icon("check")}Download and install</button></div>
        </form></details>
      <p id="sp-error" class="error small" role="alert"></p>
    </div>
    <div id="sp-last" style="margin-top:12px">${serverPackLastHtml(st.last)}</div>
    <div class="card" id="personal-card" style="margin-top:14px"></div>`;
  loadPersonal();
  const label = () => {
    const el = $("#sp-label");
    if (!el.checkValidity() || !el.value.trim()) { el.reportValidity(); throw new Error("Give this version a name first, for example 2.8.0"); }
    return el.value.trim();
  };
  const run = async (fn) => {
    $("#sp-error").textContent = "";
    try { const job = await fn(); await followJob(job, "Server pack"); }
    catch (ex) {
      // Keep the tab as it is so the message (and what was typed) stays on screen; redrawing wiped both.
      $("#sp-error").textContent = ex.message;
      $("#sp-error").scrollIntoView?.({ block: "nearest" });
      return;
    }
    if (S.current === sid && S.tab === "pack") tabServerPack();
  };
  const send = (file) => run(async () => {
    const name = label();
    if (!/\.zip$/i.test(file.name)) throw new Error("That is not a .zip file");
    const meter = $("#sp-meter"), sent = $("#sp-sent");
    meter.hidden = false;
    let job;
    try {
      job = await uploadFile(`/api/servers/${sid}/serverpack/upload?label=${encodeURIComponent(name)}&name=${encodeURIComponent(file.name)}`, file, (done, total) => {
        meter.firstElementChild.style.width = `${Math.round(done / total * 100)}%`;
        sent.textContent = `${packSize(done)} of ${packSize(total)} sent`;
      });
    } catch (e) {
      meter.hidden = true; sent.textContent = "";
      throw new Error(`${String(e.message).replace(/\.$/, "")}. ${UPLOAD_HINT}`);
    }
    meter.hidden = true; sent.textContent = "";
    return job;
  });
  const drop = $("#sp-drop"), pick = $("#sp-file");
  if (!drop || !pick) return;   // the tab was redrawn (or left) while this one was loading
  drop.onclick = () => pick.click();
  drop.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick.click(); } };
  pick.onchange = () => { if (pick.files[0]) send(pick.files[0]); pick.value = ""; };
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); const f = e.dataTransfer?.files?.[0]; return f ? send(f) : undefined; };
  box.querySelectorAll("[data-sp-zip]").forEach((b) => (b.onclick = () => run(() => {
    const name = label();
    return api("POST", `/api/servers/${sid}/serverpack/file`, { name: b.dataset.spZip, label: name });
  })));
  $("#sp-form").onsubmit = (e) => {
    e.preventDefault();
    const f = e.target.elements;
    return run(() => api("POST", `/api/servers/${sid}/serverpack`, { url: f.url.value.trim(), sha256: f.sha256.value.trim(), label: label() }));
  };
}

// ---- build your own pack ---------------------------------------------------------------
const channelTag = (m) => m.channel && m.channel !== "release"
  ? `<span class="tag warn" title="${m.pinned ? "A build the author hasn't called finished - you chose it" : "There's no full release of this mod for this Minecraft version yet"}">${esc(m.channel)}</span>` : "";
const pinTag = (m) => m.pinned
  ? `<span class="tag keep" title="You chose this exact version, so 'Update all mods' and one-button updates leave it alone. Use Unpin to let updates move it again.">version kept</span>` : "";
// "by jaredlll08 - 43M downloads": tells apart two mods with the same title.
const compactCount = (n) => n >= 1e9 ? `${+(n / 1e9).toFixed(1)}B` : n >= 1e6 ? `${+(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${+(n / 1e3).toFixed(1)}K` : String(n);
const hitMeta = (h) => [h.author ? `by ${esc(h.author)}` : "", h.downloads ? `${compactCount(h.downloads)} downloads` : ""].filter(Boolean).join(" &middot; ");
const sideTag = (m) => m.server === "unsupported" ? `<span class="tag">players only</span>`
  : m.client === "unsupported" ? `<span class="tag">server only</span>` : "";

// "Use the mods already here": read the jars on the server, show what Mudhut recognises, adopt on one click.
const adoptSources = { modrinth: "Modrinth", curseforge: "CurseForge" };
function adoptPreviewHtml(pv) {
  if (!pv.available) return `<div class="callout">${esc(pv.reason)}</div>`;
  const n = (k, one, many) => `${k} ${k === 1 ? one : many}`;
  if (pv.checked === false) {
    return `<div class="callout bad-callout">${esc(pv.error)}</div>
      <p class="muted small">${n(pv.found, "jar is", "jars are")} in the mods folder; none was checked. Nothing was changed.</p>
      <div class="manage-actions"><button data-adopt-look>Try again</button></div>`;
  }
  if (!pv.found) return `<p class="muted small">There are no jar files in the mods folder${pv.already_in_pack ? " that are not already in the pack" : ""}.</p>`;
  const row = (m) => `<li class="mod-row adopt-row"><span class="mod-text"><b>${esc(m.title)}</b> <span class="muted small">${esc(m.version_number)}</span>
      <span class="tag">${esc(adoptSources[m.source] || m.source)}</span>
      ${m.role === "dependency" ? `<span class="tag keep">dependency</span> <span class="muted small">needed by ${esc(m.needed_by.join(", "))}</span>` : ""}
      ${m.library && m.role !== "dependency" ? `<span class="tag">library</span>` : ""}
      ${m.channel !== "release" ? `<span class="tag warn">${esc(m.channel)}</span>` : ""}
      <span class="muted small">file: <code>${esc(m.filename)}</code></span>
      ${m.renamed_to ? `<span class="muted small">Apply will call it <code>${esc(m.renamed_to)}</code></span>` : ""}
      ${m.note ? `<span class="muted small">${esc(m.note)}</span>` : ""}</span></li>`;
  const left = (x) => `<li class="mod-row adopt-row"><span class="mod-text"><code>${esc(x.name)}</code>
      ${x.title ? `<span class="muted small">${esc(x.title)} ${esc(x.version_number)}</span>` : ""}
      <span class="muted small">${esc(x.reason || "")}</span></span></li>`;
  return `<p><b>Found ${n(pv.found, "jar", "jars")}: ${pv.recognised} recognised, ${pv.unrecognised} not.</b>
      <span class="muted small">Recognised by their contents, not their file names.</span></p>
    ${pv.recognised ? `<ul class="mod-list">${pv.mods.map(row).join("")}</ul>` : ""}
    ${pv.left_alone.length ? `<h4 style="margin:12px 0 4px">Not recognised, will be left alone</h4>
      <p class="muted small">These stay in the mods folder exactly as they are. Mudhut will not manage, move or delete them.</p>
      <ul class="mod-list">${pv.left_alone.map(left).join("")}</ul>` : ""}
    ${pv.also_needed?.length ? `<p class="callout small">Applying will also add what these need and the server does not have: ${pv.also_needed.map((d) => `<b>${esc(d.title)}</b> (for ${esc(d.needed_by.join(", "))})`).join(", ")}.</p>` : ""}
    ${(pv.notes || []).map((x) => `<p class="muted small">${esc(x)}</p>`).join("")}
    <div class="manage-actions">${pv.recognised ? `<button class="primary" data-adopt-go>Adopt these mods</button>` : `<span class="muted small">None of these is known to Modrinth or CurseForge.</span>`}
      <button class="ghost" data-adopt-cancel>Close</button></div>
    <p class="muted small">Each is saved on the exact version found, so nothing changes on the server. ${pv.switches_to_own_pack ? "This server will switch to a build-your-own pack. " : ""}No restart: the mod list waits for Apply like any other change.</p>`;
}
// request: (method, path, body) => Promise; base: "/api/servers/<id>" or "/api/play/<id>/manage"; onDone(result) after a successful adopt.
async function adoptPanel(host, request, base, onDone) {
  if (host.dataset.looking) return;                              // one look at a time
  host.dataset.looking = "1";
  host.innerHTML = `<div class="callout small">Reading the mods on the server…</div>`;
  const show = async () => {
    let pv;
    try { pv = await request("GET", `${base}/pack/adopt/preview`); }
    catch (e) { host.innerHTML = `<div class="callout bad-callout">${esc(e.message)}</div>`; return; }
    host.innerHTML = adoptPreviewHtml(pv);
    const look = host.querySelector("[data-adopt-look]"), go = host.querySelector("[data-adopt-go]"), close = host.querySelector("[data-adopt-cancel]");
    if (look) look.onclick = show;
    if (close) close.onclick = () => { host.innerHTML = ""; };
    if (go) go.onclick = async () => {
      go.disabled = true;
      try {
        const r = await request("POST", `${base}/pack/adopt`, { digest: pv.digest });
        toast(`${r.adopted.length} mod${r.adopted.length === 1 ? "" : "s"} added to the pack - press Apply when you are ready`);
        host.innerHTML = "";
        onDone(r);
      } catch (e) { toast(e.message, true); go.disabled = false; }
    };
  };
  try { await show(); } finally { delete host.dataset.looking; }
}
// end adopt panel

// ---- player extras: shaders, resource packs and client mods players can tick before they download -----------------
const EXTRA_NAMES = { mod: "Mod", resourcepack: "Resource pack", shader: "Shader" };
const extraSizeText = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(n >= 10485760 ? 0 : 1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
function extrasAdminHtml(list, max, quick = [], suggest = true) {
  const rows = list.map((x) => `<li class="extra-admin">
      ${x.icon ? `<img src="${esc(x.icon)}" alt="" loading="lazy">` : `<span class="noicon"></span>`}
      <span class="extra-main"><span><b>${esc(x.title)}</b> <span class="tag">${esc(EXTRA_NAMES[x.kind] || x.kind)}</span> <span class="muted small">${esc(x.version)} · ${esc(extraSizeText(x.size))}${x.files > 1 ? ` · ${x.files} files` : ""}</span></span>
        <input type="text" maxlength="160" data-extra-note="${esc(x.id)}" value="${esc(x.note)}" placeholder="One line for players, e.g. Press M for the map" aria-label="Note for ${esc(x.title)}"></span>
      <span class="extra-btns"><label class="check small"><input type="checkbox" data-extra-rec="${esc(x.id)}" ${x.recommended ? "checked" : ""}><span>Suggested</span></label>
        <button class="small ghost danger" data-extra-del="${esc(x.id)}" aria-label="Stop offering ${esc(x.title)}">${icon("trash")}</button></span></li>`).join("");
  return `<h3>${icon("plus")}Extras for players <span class="muted small">${list.length} of ${esc(String(max))}</span></h3>
    <p class="muted small">Shaders, resource packs and client-side mods players can tick before they download the pack. They never go on the server and never need an Apply: each player gets their own download with just what they ticked. <b>Suggested</b> ones start ticked.</p>
    <label class="check small"><input type="checkbox" id="suggest-extras" ${suggest ? "checked" : ""}><span>Suggest extras to players automatically</span></label>
    <p class="muted small">Mudhut also offers a few well-known extras (shader packs, a smoother frame rate) that fit this world and are not already in its pack. Changes show at once.</p>
    <ul class="mod-list">${rows || `<li class="muted">Nothing offered yet. Search below to add some.</li>`}</ul>
    ${quick.some((q) => !q.added) ? `<div class="quick-picks"><span class="muted small">Quick picks</span>${quick.filter((q) => !q.added).map((q) => `<button type="button" class="small" data-quick="${esc(q.slug)}" data-quick-kind="${esc(q.kind)}" title="${esc(q.why)}">${icon("plus")}${esc(q.title)}</button>`).join("")}</div>` : ""}
    <form class="inline-form" id="extra-search"><select name="kind" aria-label="What kind of extra">${Object.entries({ resourcepack: "Resource packs", shader: "Shaders", mod: "Mods" }).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select>
      <input name="q" placeholder="Search Modrinth" required><button class="primary" type="submit">${icon("search")}Search</button></form>
    <div id="extra-results" style="margin-top:10px"></div>`;
}
function extraHitsHtml(hits) {
  return `<ul class="pack-list">${hits.map((h) => `<li><button data-extra-add="${esc(h.id)}" ${h.added ? "disabled" : ""}>
      ${h.icon ? `<img src="${esc(h.icon)}" alt="" loading="lazy">` : "<span class='noicon'></span>"}
      <span><b>${esc(h.title)}</b>${h.added ? ` <span class="tag">already offered</span>` : ""}<small>${esc(h.summary || "")}</small></span>
      <span class="muted small">${Number(h.downloads || 0).toLocaleString()} ↓</span></button></li>`).join("") || "<li class='muted'>Nothing found.</li>"}</ul>`;
}
// ---- what players keep for their own game on a world (0.53): the switch, the limits, and who has what ----------------------------
const peWhen = (t) => (t ? new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "");
const peLinkText = (l) => (l.exists ? `Prism link made ${peWhen(l.made_at)}${l.last_used ? `, last used ${peWhen(l.last_used)}` : ", not used yet"}`
  : l.revoked_by === "staff" ? "Prism link turned off by staff" : "No Prism link");
const peItemsHtml = (sid, pid, extras) => extras.map((x) => `<li><span class="pe-what"><b>${esc(x.title)}</b> <span class="tag">${esc(EXTRA_NAMES[x.kind] || x.kind)}</span>
    <span class="muted small">${esc(x.version)}${x.state !== "ready" ? ` · ${esc(String(x.state).replace("_", " "))}` : ""}${x.source === "offered" ? " · ticked from the offered list" : ""} · added ${esc(peWhen(x.added_at))}</span></span>
    <button class="small ghost danger" data-pe-del="${esc(sid)}/${pid}/${esc(x.id)}" aria-label="Take ${esc(x.title)} out">${icon("trash")}</button></li>`).join("") || `<li class="muted small">Nothing kept</li>`;

function personalAdminHtml(s, data) {
  const rows = (data ? data.players : []).map((p) => `<li class="pe-player"><div class="pe-head"><b>${esc(p.name)}</b> <span class="muted small">${esc(peLinkText(p.link))}</span>
      ${p.link.exists ? `<button class="small ghost danger" data-pe-revoke="${esc(S.current)}/${p.id}">Turn link off</button>` : ""}</div>
      <ul class="pe-items">${peItemsHtml(S.current, p.id, p.extras)}</ul></li>`).join("");
  return `<h3>${icon("users")}Players' own extras <span class="muted small">${s.player_extras ? "on" : "off"}</span></h3>
    <p class="muted small">Lets each player search Modrinth for their own mods, shader packs and resource packs, keep them on their account for this world and get them in their own download. Custom packs also have private auto-updating Prism links; other worlds get an extras ZIP for their existing client. It never touches the server, and nothing is sent to anyone when it changes. Switching it off hides the box and stops every link; what players saved is kept.</p>
    <label class="check small"><input type="checkbox" id="pe-on" ${s.player_extras ? "checked" : ""}><span>Players can keep their own extras on this world</span></label>
    <div class="inline-form"><label class="small">Most extras per player <input type="number" id="pe-max" min="1" max="100" value="${esc(String(s.player_extras_max ?? 20))}" style="width:5em"></label>
      <label class="small">Most MB per player <input type="number" id="pe-mb" min="1" max="5000" value="${esc(String(s.player_extras_mb ?? 250))}" style="width:6em"></label>
      <button type="button" id="pe-save">Save limits</button></div>
    ${s.player_extras ? `<h4 style="margin:14px 0 6px">What players keep</h4><ul class="pe-list">${rows || `<li class="muted">Nobody has added anything yet.</li>`}</ul>` : ""}`;
}

// Take one thing out of a player's list, or turn their link off: the same two buttons wherever the list is shown.
function wirePersonal(root, after) {
  root.querySelectorAll("[data-pe-del]").forEach((b) => (b.onclick = async () => {
    const [sid, pid, project] = b.dataset.peDel.split("/");
    b.disabled = true;
    try { await api("DELETE", `/api/servers/${encodeURIComponent(sid)}/player-extras/${pid}/${encodeURIComponent(project)}`); toast("Taken out"); } catch (e) { toast(e.message, true); }
    after();
  }));
  root.querySelectorAll("[data-pe-revoke]").forEach((b) => (b.onclick = async () => {
    const [sid, pid] = b.dataset.peRevoke.split("/");
    b.disabled = true;
    try { await api("POST", `/api/servers/${encodeURIComponent(sid)}/player-extras/${pid}/link/revoke`); toast("Link turned off"); } catch (e) { toast(e.message, true); }
    after();
  }));
}

async function loadPersonal() {
  const box = $("#personal-card"), sid = S.current;
  if (!box) return;
  const draw = (data) => {
    if (S.current !== sid || !$("#personal-card")) return;
    box.innerHTML = personalAdminHtml(S.detail?.settings || {}, data);
    $("#pe-on").onchange = async (e) => {
      const on = e.target.checked;
      e.target.disabled = true;
      try { await saveSettings({ player_extras: on }, on ? "Players can keep their own extras" : "Players' own extras are off"); } catch (ex) { toast(ex.message, true); }
      loadPersonal();
    };
    $("#pe-save").onclick = async () => {
      try { await saveSettings({ player_extras_max: Number($("#pe-max").value), player_extras_mb: Number($("#pe-mb").value) }, "Limits saved"); } catch (ex) { toast(ex.message, true); }
      loadPersonal();
    };
    wirePersonal(box, loadPersonal);
  };
  try { draw(await api("GET", `/api/servers/${encodeURIComponent(sid)}/player-extras`)); }
  catch (e) {
    if (S.current === sid && $("#personal-card")) { draw(null); box.insertAdjacentHTML("beforeend", `<p class="muted small">${esc(e.message)}</p>`); }
  }
}

// On the Players page, inside one player's sheet: what they keep in each world, and the two buttons.
async function loadPlayerPersonal(p) {
  const box = $("#pe-player");
  if (!box) return;
  let r;
  try { r = await api("GET", `/api/players/${p.id}/personal-extras`); } catch (e) { box.textContent = e.message; return; }
  if (!$("#pe-player")) return;
  box.innerHTML = r.worlds.length ? r.worlds.map((w) => `<div class="pe-world"><h4>${esc(w.name)}${w.enabled ? "" : ` <span class="tag">switched off</span>`}</h4>
      <p class="small muted">${esc(peLinkText(w.link))}</p>
      ${w.link.exists ? `<div class="actions"><button class="small danger" data-pe-revoke="${esc(w.server_id)}/${p.id}">Turn the Prism link off</button></div>` : ""}
      <ul class="pe-items">${peItemsHtml(w.server_id, p.id, w.extras)}</ul></div>`).join("")
    : `<p class="muted small">Nothing kept yet. Players can keep their own extras on a world once its switch is on (the world's Modpack tab).</p>`;
  wirePersonal(box, () => loadPlayerPersonal(p));
}

async function loadExtras() {
  const box = $("#extras-card"), sid = S.current;
  if (!box) return;
  loadPersonal();                      // the players-own-extras card sits right under this one
  const current = {};
  const edit = async (id, change) => {
    const row = (current.list || []).find((x) => x.id === id) || {};
    const body = { note: row.note || "", recommended: !!row.recommended, ...change };
    try { const r = await api("PUT", `/api/servers/${sid}/extras/${id}`, body); current.list = r.extras; toast("Saved"); }
    catch (e) { toast(e.message, true); }
  };
  let quick = [];
  const draw = (r) => {
    if (S.current !== sid || !$("#extras-card")) return;
    current.list = r.extras;
    const offered = new Set(r.extras.map((x) => x.slug));
    box.innerHTML = extrasAdminHtml(r.extras, r.max, quick.map((q) => ({ ...q, added: q.added || offered.has(q.slug) })), S.detail?.settings?.suggest_extras !== false);
    const sx = $("#suggest-extras");
    if (sx) sx.onchange = async () => { sx.disabled = true; try { await saveSettings({ suggest_extras: sx.checked }, sx.checked ? "Suggesting extras" : "No longer suggesting extras"); } catch (e) { toast(e.message, true); sx.disabled = false; sx.checked = !sx.checked; } };
    box.querySelectorAll("[data-quick]").forEach((b) => (b.onclick = async () => {
      b.disabled = true;
      const q = quick.find((x) => x.slug === b.dataset.quick);
      try { const r2 = await api("POST", `/api/servers/${sid}/extras`, { project: q.slug, kind: q.kind, note: q.why }); draw(r2); toast(`Offering ${r2.added}`); }
      catch (ex) { toast(ex.message, true); b.disabled = false; }
    }));
    box.querySelectorAll("[data-extra-note]").forEach((i) => (i.onchange = () => edit(i.dataset.extraNote, { note: i.value })));
    box.querySelectorAll("[data-extra-rec]").forEach((c) => (c.onchange = () => edit(c.dataset.extraRec, { recommended: c.checked })));
    box.querySelectorAll("[data-extra-del]").forEach((b) => (b.onclick = async () => {
      try { draw(await api("DELETE", `/api/servers/${sid}/extras/${b.dataset.extraDel}`)); toast("No longer offered"); } catch (e) { toast(e.message, true); }
    }));
    $("#extra-search").onsubmit = async (e) => {
      e.preventDefault();
      const out = $("#extra-results"), f = e.target.elements;
      out.innerHTML = `<p class="muted">Searching…</p>`;
      try { out.innerHTML = extraHitsHtml(await api("GET", `/api/servers/${sid}/extras/search?kind=${f.kind.value}&q=${encodeURIComponent(f.q.value)}`)); }
      catch (ex) { out.innerHTML = `<p class="error">${esc(ex.message)}</p>`; return; }
      out.querySelectorAll("[data-extra-add]").forEach((b) => (b.onclick = async () => {
        b.disabled = true;
        try { const r2 = await api("POST", `/api/servers/${sid}/extras`, { project: b.dataset.extraAdd, kind: f.kind.value }); draw(r2); toast(`Offering ${r2.added}`); }
        catch (ex) { toast(ex.message, true); b.disabled = false; }
      }));
    };
  };
  try {
    const [list, sug] = await Promise.all([api("GET", `/api/servers/${sid}/extras`), api("GET", `/api/servers/${sid}/suggestions`).catch(() => ({ extras: [] }))]);
    quick = sug.extras || [];
    draw(list);
  } catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; }
}
// The mining helpers card: three well-known vein miners and tree choppers, added to the pack like any mod.
function miningHtml(items) {
  const side = { server: "players install nothing", everyone: "everyone needs it" };
  const action = (m) => m.added ? `<span class="muted small">in the pack</span>`
    : m.fits === false ? `<span class="tag warn">Won't fit</span>`
    : `<button class="small" data-mining="${esc(m.slug)}">${icon("plus")}Add to pack</button>`;
  return `<hr class="recs-sep"><h3>${icon("gear")}Mining helpers <span class="muted small">mine a whole vein or chop a whole tree at once</span></h3>
    <p class="muted small">Unlike the extras above, these go into the pack itself, so they need an <b>Apply</b> (which restarts the server, or use <b>Apply when empty</b>). Mudhut checks each one against this server's Minecraft version, loader and the mods already in the pack. Add one at a time, and try it on a copy of the world first.</p>
    <ul class="mod-list">${items.map((m) => `<li class="mod-row mining-row${m.fits === false ? " unfit" : ""}"><span class="mod-text"><b>${esc(m.title)}</b> <span class="tag ${m.side === "server" ? "keep" : ""}">${esc(side[m.side] || m.side)}</span>
      <span class="muted small">${esc(m.why)}</span>${m.fits === false && m.reason ? `<span class="error small">${esc(m.reason)}</span>` : ""}</span>
      <span class="mod-btns">${action(m)}</span></li>`).join("")}</ul>`;
}
async function loadMining() {
  const box = $("#mining-card"), sid = S.current;
  if (!box) return;
  let items;
  try { items = (await api("GET", `/api/servers/${sid}/suggestions`)).mining; } catch { box.hidden = true; return; }
  if (S.current !== sid || !$("#mining-card")) return;
  box.hidden = !items.length;
  box.innerHTML = miningHtml(items);
  box.querySelectorAll("[data-mining]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try {
      const r = await api("POST", `/api/servers/${sid}/pack/mods`, { project: b.dataset.mining, source: "modrinth" });
      toast(`Added ${r.added.join(", ")} - press Apply to use it`);
      loadDetail(false); if (S.current === sid && S.tab === "pack") tabPack();
    } catch (ex) { toast(ex.message, true); b.disabled = false; }
  }));
}
// ---- end player extras

// ---- update preview: what "Update all mods" would change, shown before anything is changed ---------------------
function updatePreviewHtml(p, backup) {
  const li = (c) => `<li><b>${esc(c.title)}</b> <span class="muted small">${esc(c.from)} <span class="arrow">→</span> ${esc(c.to)}</span>${c.channel && c.channel !== "release" ? ` <span class="tag warn" title="The author has not called this build finished">${esc(c.channel)}</span>` : ""}${c.auto ? ` <span class="muted small">(needed by another mod)</span>` : ""}</li>`;
  const n = p.changes.length;
  const list = (title, items, render) => items.length ? `<h4>${esc(title)} <span class="tag">${items.length}</span></h4><ul class="upd-list">${items.map(render).join("")}</ul>` : "";
  const nothing = !n && !p.added.length && !p.removed.length;
  return `<div class="card upd-card" role="region" aria-label="Updates available">
    <h3>${icon("restart")}${nothing ? "Everything is up to date" : `${n} mod${n === 1 ? "" : "s"} can be updated`} <span class="muted small">of ${esc(String(p.mods))} in the pack</span></h3>
    ${list("Will update", p.changes, li)}
    ${list("Will be added (needed by the updated mods)", p.added, (a) => `<li><b>${esc(a.title)}</b> <span class="muted small">${esc(a.version)}</span></li>`)}
    ${list("Will be removed (nothing needs them any more)", p.removed, (a) => `<li><b>${esc(a.title)}</b> <span class="muted small">${esc(a.version)}</span></li>`)}
    ${p.pinned.length ? `<p class="muted small">Staying on the version you chose: ${p.pinned.map((t) => `<b>${esc(t)}</b>`).join(", ")}.</p>` : ""}
    ${p.errors.length ? `<p class="error small">No file for this Minecraft version yet, so these stay as they are: ${p.errors.map((e) => `<b>${esc(e.title)}</b>`).join(", ")}.</p>` : ""}
    ${nothing ? "" : `<p class="muted small">Nothing changes on the server yet. Updating only edits the pack; press <b>Apply</b> afterwards to use it${backup ? " (the world is backed up first)" : ""}. Players reinstall the pack to get the same versions.</p>
    <div class="actions"><button class="primary" id="upd-go">${icon("check")}Update ${n || "these"} mod${n === 1 ? "" : "s"}</button><button id="upd-cancel">Cancel</button></div>`}
    ${nothing ? `<div class="actions"><button id="upd-cancel">Close</button></div>` : ""}</div>`;
}
// ---- end update preview

// ---- mod list tools: numbers for the pack, and a way to find one mod in a long list --------------------------
const MOD_FILTERS = [["all", "All"], ["players", "Players only"], ["pinned", "Pinned"], ["problem", "Problems"]];
// Five numbers for the pack: how many mods, how many you picked, how many came with them, players-only, pinned.
function modStats(p) {
  const mods = p.mods || [];
  return [["Mods", mods.length], ["Picked by you", mods.filter((m) => !m.auto).length], ["Needed by others", mods.filter((m) => m.auto).length],
    ["Players only", mods.filter((m) => m.server === "unsupported").length], ["Pinned", mods.filter((m) => m.pinned).length]];
}
// The tags a row carries, used by the filter chips.
const modFlags = (m, badIds) => [m.server === "unsupported" ? "players" : "", m.pinned ? "pinned" : "", badIds.has(m.project_id) ? "problem" : ""].filter(Boolean).join(" ");
// Does a row show for this search text and chip? Text matches the title and the file name.
const modRowMatches = (text, flags, query, filter) => {
  const q = String(query || "").trim().toLowerCase();
  return (!q || String(text).includes(q)) && (filter === "all" || String(flags).split(" ").includes(filter));
};
const modMatches = (m, query, filter, badIds) => modRowMatches(`${m.title || ""} ${m.filename || ""}`.toLowerCase(), modFlags(m, badIds), query, filter);
// ---- end mod list tools

async function packEditor(body, s) {
  if (s.pack_source !== "custom") {
    const ok = LOADER_TYPES.includes(s.type) && s.version && s.version.toUpperCase() !== "LATEST";
    body.innerHTML = `<div class="card"><h3 style="margin-top:0">${icon("plus")}Build your own pack</h3>
      <p>Pick mods from Modrinth or CurseForge one at a time. Mudhut chooses the right file for this server's Minecraft version and loader,
        adds whatever each mod needs, and gives players a one-click pack for Prism Launcher with exactly the same mods.</p>
      ${ok ? `<p class="muted small">This server: <b>${esc(s.type.toLowerCase())} ${esc(s.version)}</b>. To use another version or loader, change it in Settings first.</p>
        <button class="primary" id="pack-start">${icon("plus")}Start my own pack</button>`
      : `<p class="callout">First set the server type to <b>Fabric</b>, <b>Quilt</b>, <b>NeoForge</b> or <b>Forge</b>, and pick a Minecraft version (not "latest"), in Settings.</p>`}
      ${ok && s.pack_source === "none" ? `<hr><h4 style="margin:0 0 4px">Already have mods on this server?</h4>
        <p class="muted small">Mudhut can read the jars in the mods folder and turn the ones it recognises into this pack, with no retyping.</p>
        <button id="pack-adopt-open">${icon("pack")}Use the mods already on this server</button><div id="pack-adopt" style="margin-top:10px"></div>` : ""}
      ${s.pack_source !== "none" ? `<p class="muted small"><b>Careful:</b> switching away from the current pack removes its mods from the server.</p>` : ""}</div>`;
    if ($("#pack-adopt-open")) $("#pack-adopt-open").onclick = () => adoptPanel($("#pack-adopt"), api, `/api/servers/${S.current}`,
      () => { loadDetail(false); packEditor(body, { ...s, pack_source: "custom" }); });
    if ($("#pack-start")) $("#pack-start").onclick = () => saveSettings({ pack_source: "custom", pack_label: s.pack_label || `${s.name} pack` },
      "Your pack is ready - add some mods").catch((e) => toast(e.message, true));
    return;
  }
  body.innerHTML = `<p class="muted">Loading the pack…</p>`;
  let p;
  try { p = await api("GET", `/api/servers/${S.current}/pack`); } catch (e) { body.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  const draw = (p) => {
    S.packMods = p.mods; S.packInfo = p;
    const bad = new Map(p.problems.map((x) => [x.project_id, x.problem]));
    const byId = new Map(p.mods.map((m) => [m.project_id, m]));
    const picked = p.mods.filter((m) => !m.auto), extra = p.mods.filter((m) => m.auto);
    const row = (m) => `<li class="mod-row${bad.has(m.project_id) ? " bad" : ""}" data-q="${esc(`${m.title || ""} ${m.filename || ""}`.toLowerCase())}" data-flags="${modFlags(m, bad)}">
        ${m.icon ? `<img src="${esc(m.icon)}" alt="" loading="lazy">` : `<span class="noicon"></span>`}
        <span class="mod-text"><b>${esc(m.title)}</b> <span class="muted small">${esc(m.version_number)}</span> ${channelTag(m)}${pinTag(m)}${sideTag(m)} ${m.source === "curseforge" ? `<span class="tag">CurseForge file ${esc(m.cf_file_id)}</span>` : ""} ${m.download_blocked ? `<span class="tag warn">manual download required</span>` : ""}
          ${m.required_by.length ? `<span class="muted small">needed by ${esc(m.required_by.map((id) => byId.get(id)?.title || id).join(", "))}</span>` : ""}
          ${m.dependency_notes?.length ? `<span class="muted small">Dependency metadata not fully checked: ${esc(m.dependency_notes.join("; "))}</span>` : ""}
          ${bad.has(m.project_id) ? `<span class="error small">${esc(bad.get(m.project_id))}</span>` : ""}</span>
        <span class="mod-btns">
          <label class="check small" title="Minimaps, shaders, zoom...: players get it, the server doesn't"><input type="checkbox" data-side="${esc(m.project_id)}" ${m.server === "unsupported" ? "checked" : ""}><span>Players only</span></label>
          <label class="check small" title="Server tools like Chunky: installed on the server, left out of what players download"><input type="checkbox" data-server-side="${esc(m.project_id)}" ${m.client === "unsupported" ? "checked" : ""} ${m.server === "unsupported" ? "disabled" : ""}><span>Server only</span></label>
          <button class="small ghost" data-ver="${esc(m.project_id)}" aria-label="Choose a version of ${esc(m.title)}">Version…</button>
          ${m.required_by.length ? "" : `<button class="small ghost" data-swap="${esc(m.project_id)}" aria-label="Swap ${esc(m.title)} for another mod">Swap…</button>`}
          ${m.pinned ? `<button class="small ghost" data-unpin="${esc(m.project_id)}" aria-label="Let updates move ${esc(m.title)} again">Unpin</button>` : ""}
          ${m.required_by.length ? "" : `<button class="small ghost danger" data-del="${esc(m.project_id)}" aria-label="Remove ${esc(m.title)}">${icon("trash")}</button>`}
        </span></li>`;
    body.innerHTML = `
      ${p.problems.length ? `<div class="callout bad-callout">${icon("alert")} ${p.problems.length} pack compatibility problem(s) for <b>${esc(p.type.toLowerCase())} ${esc(p.minecraft)}</b>.
        <b>Apply</b> will first try to add what is missing and fix versions by itself. If it can't, it stops before touching the server and says which mods to sort out. <b>Check for updates</b> does the same right now.</div>` : ""}
      ${p.changed && p.mods.length ? `<p class="callout">The pack has changed. Press <b>Apply</b> to put it on the server and make the new pack for players.</p>` : ""}
      ${(p.checks || []).length ? `<div class="card pack-checks"><h3>${icon("heart")}Pack check</h3><ul class="checks">${p.checks.map(checkRow).join("")}</ul></div>` : ""}
      ${p.stale?.length && p.adopt?.available ? `<div class="callout"><b>${p.stale.length} old mod file${p.stale.length === 1 ? "" : "s"} on the server ${p.stale.length === 1 ? "is" : "are"} not in this pack</b>
        <p>If you added ${p.stale.length === 1 ? "it" : "them"} by hand, Mudhut can read ${p.stale.length === 1 ? "it" : "them"} and add what it recognises to the pack, on the same versions.</p>
        <button id="pack-adopt-open">${icon("pack")}Use the mods already on this server</button></div>` : ""}
      ${p.adopt?.available && !p.stale?.length && !p.mods.length && p.adopt.jars ? `<div class="callout"><b>${p.adopt.jars} mod file${p.adopt.jars === 1 ? " is" : "s are"} already on this server.</b>
        <button id="pack-adopt-open">${icon("pack")}Use the mods already on this server</button></div>` : ""}
      <div id="pack-adopt"></div>
      ${p.stale?.length ? `<div class="callout"><b>${p.stale.length} old mod file${p.stale.length === 1 ? "" : "s"} on the server ${p.stale.length === 1 ? "is" : "are"} not in this pack</b>
        <p>The server still loads ${p.stale.length === 1 ? "it" : "them"}, so it can run different versions from the pack players download. Apply asks before moving ${p.stale.length === 1 ? "it" : "them"} to <code>.mudhut/old-mods/</code> (nothing is deleted).
        <b>If a name below is a NEWER version of a mod in your pack, the world may have been built with it: do not set it aside.</b> Get the pack onto that version first.</p>
        <ul>${p.stale.map((n) => `<li><code>${esc(n)}</code></li>`).join("")}</ul></div>` : ""}
      ${p.manual?.length ? `<div class="callout"><b>Manual downloads required</b><p>These authors block third-party downloads. The .mrpack and packwiz copy leave these files out. Players must install the pinned files themselves.</p><p>For server mods, put the exact jar in <code>${esc(s.data_path)}/.mudhut/cf-downloads/</code> before Apply. Mudhut checks its checksum and installs it.</p><ul>${p.manual.map(m => `<li><a href="${esc(m.url)}" target="_blank" rel="noopener">${esc(m.title)} ? file ${esc(m.file_id)}</a>: <code>${esc(m.filename)}</code>${m.server === 'unsupported' ? ' (players only)' : ''}</li>`).join('')}</ul></div>` : ''}
      <div class="card">
        <div class="pack-head"><h3 style="margin:0">${icon("pack")}${esc(s.pack_label || s.name)} <span class="muted small">${p.mods.length} mod${p.mods.length === 1 ? "" : "s"} · ${esc(p.type.toLowerCase())} ${esc(p.minecraft)}</span></h3>
          ${p.mods.length ? `<button class="small" id="pack-update">${icon("restart")}Check for updates</button>` : ""}</div>
        ${p.mods.length ? `<dl class="mod-stats">${modStats(p).map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${v}</dd></div>`).join("")}</dl>` : ""}
        ${p.mods.length > 8 ? `<div class="mod-tools"><input type="search" id="mod-find" placeholder="Find a mod in this pack…" aria-label="Find a mod in this pack" value="${esc(S.modQuery || "")}" autocomplete="off">
          <div class="hist-filters" role="group" aria-label="Show">${MOD_FILTERS.map(([k, t]) => `<button type="button" class="small ghost" data-modfilter="${k}" aria-pressed="${k === (S.modFilter || "all")}">${esc(t)}</button>`).join("")}</div>
          <p class="muted small" id="mod-find-count" aria-live="polite"></p></div>` : ""}
        <ul class="mod-list">${picked.map(row).join("") || `<li class="muted">No mods yet. Search below to add some.</li>`}</ul>
        ${extra.length ? `<details class="mod-deps"${p.problems.some((x) => byId.get(x.project_id)?.auto) ? " open" : ""}><summary>${extra.length} added because other mods need them</summary>
          <ul class="mod-list">${extra.map(row).join("")}</ul></details>` : ""}
        <div id="pack-report"></div>
      </div>
      <div class="card" style="margin-top:12px">
        <div id="swap-banner">${swapNote(S.swapFrom)}</div>
        <form class="inline-form" id="mod-search"><select name="source" aria-label="Mod source"><option value="modrinth">Modrinth</option><option value="curseforge">CurseForge</option></select><input name="q" placeholder="Search mods for ${esc(p.type.toLowerCase())} ${esc(p.minecraft)}" required>
          <button class="primary" type="submit">${icon("search")}Search</button></form>
        <div id="mod-results" style="margin-top:10px"></div>
      </div>
      <div class="card recs-card" style="margin-top:12px">
        <div class="recs-head"><b>${icon("plus")}Recommended additions</b> <span class="muted small">well-known mods, checked against this server before they are offered</span></div>
        <div id="extras-card"></div>
        <div id="personal-card" style="margin-top:14px"></div>
        <div id="mining-card"></div>
      </div>
      <details class="card" style="margin-top:12px"${p.join ? "" : ""}><summary><b>Pack name and links</b></summary>
        <form class="inline-form" id="pack-name" style="margin-top:10px"><input name="label" maxlength="120" value="${esc(s.pack_label || "")}" placeholder="${esc(s.name)} pack" aria-label="Pack name">
          <button type="submit">Rename</button></form>
        ${p.join?.manual ? `<p><a href="${esc(p.join.manual)}" target="_blank" rel="noopener">Manual client install list</a> ? the automatic pack is incomplete until these files are added.</p>` : ""}
        ${p.join && p.join.download ? `<p class="small">Players get it on the player page. The links, for your own use:</p>
          <p class="small"><button class="small" id="pack-rebuild">${icon("restart")}Rebuild player pack</button> <span class="muted">Makes a fresh download for players from the pack as it is now. The server is not restarted.</span></p>
          <div class="link-row"><input readonly value="${esc(p.join.download)}" aria-label=".mrpack link"><button class="small" data-copy="${esc(p.join.download)}">${icon("copy")}.mrpack</button></div>
          <div class="link-row" style="margin-top:6px"><input readonly value="${esc(p.join.packwiz)}" aria-label="packwiz link"><button class="small" data-copy="${esc(p.join.packwiz)}">${icon("copy")}packwiz</button></div>`
        : `<p class="muted small">${db_public_note()}</p>`}
      </details>`;
    bind(p);
  };
  const call = async (method, path, data) => {
    try { const r = await api(method, path, data); draw(r); return r; }
    catch (e) {
      // Already in the pack from the other site (Modrinth / CurseForge): say so and only add on a clear yes.
      if (e.status === 409 && e.data?.detail?.kind === "duplicate" && data && !data.allow_duplicates) {
        if (confirm(`${e.data.detail.message}

Add it anyway?`)) return call(method, path, { ...data, allow_duplicates: true });
        return null;
      }
      toast(e.message, true); return null;
    }
  };
  const afterAdd = async (r) => {
    toast(`Added ${r.added.join(", ")}`);
    const from = S.swapFrom; S.swapFrom = null;
    if (from) {
      const x = await swapOut(S.current, from);
      if (x.error) toast(`${from.title} was kept: ${x.error}`, true);
      else { draw(x.pack); toast(`Swapped ${from.title} for ${r.added.join(", ")}`); }
    }
    loadDetail(false);
  };
  // Show only the rows that fit the search box and the chip; the rows stay in the page so nothing is lost.
  const applyFind = () => {
    const has = Boolean($("#mod-find"));                       // the box and chips only exist on bigger packs: without them nothing may be hidden
    const q = has ? String(S.modQuery || "").trim().toLowerCase() : "", f = has ? S.modFilter || "all" : "all";
    let shown = 0, total = 0;
    body.querySelectorAll(".mod-list li[data-q]").forEach((li) => {
      const ok = modRowMatches(li.dataset.q, li.dataset.flags || "", q, f);
      li.hidden = !ok; total += 1; if (ok) shown += 1;
    });
    body.querySelectorAll("details.mod-deps").forEach((d) => {            // the "added for other mods" group: open when it has matches, hidden when it has none
      const filtering = Boolean(q) || f !== "all", any = d.querySelector("li[data-q]:not([hidden])");
      d.hidden = filtering && !any; if (filtering && any) d.open = true;
    });
    const note = $("#mod-find-count");
    if (note) note.textContent = q || f !== "all" ? (shown ? `Showing ${shown} of ${total}` : "No mod matches.") : "";
  };
  const bind = () => {
    const find = $("#mod-find");
    if (find) find.oninput = () => { S.modQuery = find.value; applyFind(); };
    body.querySelectorAll("[data-modfilter]").forEach((b) => (b.onclick = () => {
      S.modFilter = b.dataset.modfilter;
      body.querySelectorAll("[data-modfilter]").forEach((x) => x.setAttribute("aria-pressed", x === b));
      applyFind();
    }));
    applyFind();
    body.querySelectorAll("[data-del]").forEach((b) => (b.onclick = async () => {
      const r = await call("DELETE", `/api/servers/${S.current}/pack/mods/${b.dataset.del}`);
      if (r) { toast(`Removed ${r.removed.join(", ")}`); loadDetail(false); }
    }));
    body.querySelectorAll("[data-ver]").forEach((b) => (b.onclick = () => {
      const mod = (S.packMods || []).find((x) => x.project_id === b.dataset.ver);
      if (mod) modVersionPanel(b.closest("li"), mod, (r) => { draw(r); loadDetail(false); });
    }));
    body.querySelectorAll("[data-swap]").forEach((b) => (b.onclick = () => {
      const mod = (S.packMods || []).find((x) => x.project_id === b.dataset.swap);
      if (!mod) return;
      S.swapFrom = { project_id: mod.project_id, title: mod.title };
      $("#swap-banner").innerHTML = swapNote(S.swapFrom);
      $("#swap-cancel").onclick = () => { S.swapFrom = null; $("#swap-banner").innerHTML = ""; };
      const q = $("#mod-search").elements.q;
      q.value = mod.title; q.focus(); q.scrollIntoView({ block: "center", behavior: "smooth" });
    }));
    if (S.swapFrom && $("#swap-cancel")) $("#swap-cancel").onclick = () => { S.swapFrom = null; $("#swap-banner").innerHTML = ""; };
    body.querySelectorAll("[data-unpin]").forEach((b) => (b.onclick = async () => {
      const r = await call("POST", `/api/servers/${S.current}/pack/mods/${b.dataset.unpin}/pin`, { pinned: false });
      if (r) toast("Updates can move this mod again");
    }));
    body.querySelectorAll("[data-side]").forEach((c) => (c.onchange = () =>
      call("POST", `/api/servers/${S.current}/pack/mods/${c.dataset.side}/side`, { client_only: c.checked })));
    body.querySelectorAll("[data-server-side]").forEach((c) => (c.onchange = async () => {
      const r = await call("POST", `/api/servers/${S.current}/pack/mods/${c.dataset.serverSide}/side`, { server_only: c.checked });
      if (r) { draw(r); loadDetail(false); toast(c.checked ? "Server only: it stays on the server and leaves the player pack. Rebuild the player pack to publish that" : "Players get it again. Rebuild the player pack to publish that"); }
    }));
    body.querySelectorAll("[data-fix-server-only]").forEach((b) => (b.onclick = async () => {
      b.disabled = true;
      try {
        let r;
        for (const id of b.dataset.fixServerOnly.split(",")) r = await api("POST", `/api/servers/${S.current}/pack/mods/${id}/side`, { server_only: true });
        draw(r); loadDetail(false);
        toast("Done - they are server only now. Press Rebuild player pack");
      } catch (ex) { toast(ex.message, true); b.disabled = false; }
    }));
    loadMining();
    loadExtras();
    const adoptOpen = $("#pack-adopt-open");
    if (adoptOpen) adoptOpen.onclick = () => adoptPanel($("#pack-adopt"), api, `/api/servers/${S.current}`, (r) => { draw(r); loadDetail(false); });
    body.querySelectorAll("[data-copy]").forEach((b) => (b.onclick = () => navigator.clipboard.writeText(b.dataset.copy).then(() => toast("Copied"))));
    body.querySelectorAll("[data-fix-players-only]").forEach((b) => (b.onclick = async () => {
      b.disabled = true;
      try {
        let r;
        for (const id of b.dataset.fixPlayersOnly.split(",")) r = await api("POST", `/api/servers/${S.current}/pack/mods/${id}/side`, { client_only: true });
        draw(r); loadDetail(false);
        toast("Done - they are players only now. Press Rebuild player pack, or Apply if the server list changed");
      } catch (ex) { toast(ex.message, true); b.disabled = false; }
    }));
    if ($("#pack-shaders")) $("#pack-shaders").onclick = async (e) => {
      e.target.disabled = true;
      try {
        const { pack, rebuilt } = await addShaderSupport(S.current, shaderOffer(S.packInfo));
        draw(pack); loadDetail(false);
        toast(rebuilt ? "Shader support added - players get it when they reinstall the pack" : "Added - press Apply to put the pack on the server");
      } catch (ex) { toast(ex.message, true); e.target.disabled = false; }
    };
    if ($("#pack-rebuild")) $("#pack-rebuild").onclick = async (e) => {
      e.target.disabled = true;
      const r = await call("POST", `/api/servers/${S.current}/pack/rebuild`);
      if (r) toast("Player pack rebuilt - the player page now has the new link");
    };
    if ($("#pack-update")) $("#pack-update").onclick = async (e) => {
      const btn = e.currentTarget || e.target, report = $("#pack-report");
      btn.disabled = true; report.innerHTML = `<p class="muted">Checking for newer versions…</p>`;
      let p;
      try { p = await api("GET", `/api/servers/${S.current}/pack/update/preview`); }
      catch (ex) { report.innerHTML = `<p class="error">${esc(ex.message)}</p>`; btn.disabled = false; return; }
      btn.disabled = false;
      report.innerHTML = updatePreviewHtml(p, S.detail.settings.backup_before_apply);
      $("#upd-cancel").onclick = () => { report.innerHTML = ""; };
      if ($("#upd-go")) $("#upd-go").onclick = () => doUpdate(p.digest);
    };
    const doUpdate = async (digest) => {
      const r = await call("POST", `/api/servers/${S.current}/pack/update`, { digest });
      if (!r) { $("#pack-report").innerHTML = ""; return; }
      const moved = r.report.filter((x) => x.to), failed = r.report.filter((x) => x.error);
      $("#pack-report").innerHTML = `<div class="callout small">${moved.length ? `Updated: ${moved.map((x) => `<b>${esc(x.title)}</b> ${esc(x.from)} → ${esc(x.to)}`).join(", ")}.` : "Everything is already up to date."}
        ${r.kept?.length ? `<br>Left on the version you chose: ${r.kept.map((t) => `<b>${esc(t)}</b>`).join(", ")}.` : ""}
        ${failed.length ? `<br><span class="error">No matching file for: ${failed.map((x) => esc(x.title)).join(", ")}</span>` : ""}
        ${moved.length ? "<br>Press <b>Apply</b> to use them." : ""}</div>`;
      loadDetail(false);
    };
    $("#pack-name").onsubmit = (e) => { e.preventDefault(); saveSettings({ pack_label: e.target.elements.label.value.trim() }, "Renamed - press Apply").catch((x) => toast(x.message, true)); };
    $("#mod-search").onsubmit = async (e) => {
      e.preventDefault();
      const out = $("#mod-results");
      out.innerHTML = `<p class="muted">Searching…</p>`;
      let hits;
      const source = e.target.elements.source.value;
      try { hits = await api("GET", `/api/servers/${S.current}/pack/search?source=${source}&q=${encodeURIComponent(e.target.elements.q.value)}`); }
      catch (ex) { out.innerHTML = `<p class="error">${esc(ex.message)}</p>`; return; }
      out.innerHTML = `<ul class="pack-list">${hits.map((h) => `<li><button data-add="${esc(h.id)}" ${h.added ? "disabled" : ""}>
          ${h.icon ? `<img src="${esc(h.icon)}" alt="" loading="lazy">` : "<span class='noicon'></span>"}
          <span><b>${esc(h.title)}</b>${h.server === "unsupported" ? ` <span class="tag">players only</span>` : ""}${h.blocked ? ` <span class="tag warn">manual download</span>` : ""}${!h.added && h.in_pack_as ? ` <span class="tag warn" title="The pack already has ${esc(h.in_pack_as)}. Adding this too would put two copies on the server.">already in the pack as ${esc(h.in_pack_as)}</span>` : ""}${hitMeta(h) ? `<small class="hit-meta">${hitMeta(h)}</small>` : ""}<small>${esc(h.summary)}</small></span>
          <span class="muted small">${h.added ? "in the pack" : `${icon("plus")}Add`}</span></button></li>`).join("") || "<li class='muted'>No mods found for this version.</li>"}</ul>`;
      out.querySelectorAll("[data-add]").forEach((b) => (b.onclick = async () => {
        b.disabled = true;
        let file_id = '';
        if (source === 'curseforge') {
          try {
            const files = await api('GET', `/api/servers/${S.current}/pack/curseforge/${b.dataset.add}/files`);
            if (!files.length) throw new Error('No matching files for this version and loader');
            const line = document.createElement('div');
            const select = document.createElement('select'); select.setAttribute('aria-label','CurseForge file');
            for (const f of files) { const o=document.createElement('option'); o.value=f.id; o.textContent=`${f.name} (${f.channel}, file ${f.id})${f.blocked ? ' ? manual download' : ''}`; select.appendChild(o); }
            const add = document.createElement('button'); add.textContent='Add selected file';
            line.append(select,add); b.closest('li').appendChild(line);
            add.onclick = async () => {
              add.disabled=true;
              const r=await call('POST', `/api/servers/${S.current}/pack/mods`, {project:b.dataset.add,source,file_id:select.value});
              if(r) await afterAdd(r); else add.disabled=false;
            };
          } catch(ex) { toast(ex.message,true); b.disabled=false; }
          return;
        }
        const r = await call("POST", `/api/servers/${S.current}/pack/mods`, { project: b.dataset.add, source, file_id });
        if (r) await afterAdd(r);
        else b.disabled = false;
      }));
    };
  };
  draw(p);
}
// "Version..." on a mod row: choose any file of the mod (betas and alphas too) and keep it there.
const verLabel = (v) => `${v.channel === "release" ? "" : v.channel.toUpperCase() + " - "}${v.version_number}`
  + `${v.game_versions?.length ? " - Minecraft " + v.game_versions.join(", ") : ""}${v.date ? " - " + v.date.slice(0, 10) : ""}${v.current ? " (current)" : ""}`;
async function modVersionPanel(li, m, done) {
  const old = li.querySelector(".ver-panel");
  if (old) { old.remove(); return; }
  const host = document.createElement("div");
  host.className = "ver-panel";
  host.innerHTML = `<p class="muted small">Loading versions…</p>`;
  li.appendChild(host);
  const base = `/api/servers/${S.current}/pack/mods/${encodeURIComponent(m.project_id)}`;
  let data;
  try { data = await api("GET", `${base}/versions`); } catch (e) { host.innerHTML = `<p class="error small">${esc(e.message)}</p>`; return; }
  if (!data.versions.length) { host.innerHTML = `<p class="muted small">No other files for Minecraft ${esc(data.minecraft)} on this loader.</p>`; return; }
  host.innerHTML = `<label class="small">Version <select data-pick aria-label="Version of ${esc(m.title)}">${data.versions.map((v) =>
      `<option value="${esc(v.id)}"${v.current ? " selected" : ""}>${esc(verLabel(v))}</option>`).join("")}</select></label>
    <div class="ver-warn" aria-live="polite"></div><div class="ver-deps small" aria-live="polite"></div>
    <div class="ver-actions"><button class="small primary" data-use>Use this version</button> <button class="small ghost" data-close>Cancel</button></div>`;
  const pick = host.querySelector("[data-pick]"), warn = host.querySelector(".ver-warn"), deps = host.querySelector(".ver-deps"), use = host.querySelector("[data-use]");
  let token = 0;
  const show = async () => {
    const v = data.versions.find((x) => x.id === pick.value), mine = ++token;
    use.disabled = v.current && data.pinned;      // the version it has now can still be kept (pinned)
    use.textContent = v.current ? (data.pinned ? "Version kept" : "Keep this version") : v.channel === "release" ? "Use this version" : `Use this ${v.channel} build`;
    warn.innerHTML = v.channel === "release" ? "" : `<div class="callout">${icon("alert")} <b>This is a ${esc(v.channel)} build.</b> The author hasn't called it finished, so it can crash the server or damage a world.
      Take a backup first. Your choice is kept: updates will not move it.</div>`;
    deps.textContent = v.current ? (data.pinned ? "" : "Keeps this exact version: updates will not move it.") : "Checking what it needs…";
    if (v.current) return;
    try {
      const r = await api("GET", `${base}/preview?version=${encodeURIComponent(v.id)}&source=${data.source}`);
      if (mine !== token) return;
      deps.innerHTML = (r.added.length ? `It also needs, and will add: <b>${r.added.map(esc).join(", ")}</b>. ` : "It needs nothing that isn't already in the pack. ")
        + (r.removed.length ? `No longer needed, and will be removed: <b>${r.removed.map(esc).join(", ")}</b>.` : "")
        + (r.duplicate_message ? `<br><span class="error">${esc(r.duplicate_message)}</span>` : "");
    } catch (e) { if (mine === token) { deps.innerHTML = `<span class="error">${esc(e.message)}</span>`; use.disabled = true; } }
  };
  pick.onchange = show;
  host.querySelector("[data-close]").onclick = () => host.remove();
  use.onclick = async () => {
    use.disabled = true;
    try {
      const cur = data.versions.find((x) => x.id === pick.value).current;
      const r = cur ? await api("POST", `${base}/pin`, { pinned: true }) : await api("POST", `${base}/version`, { version_id: pick.value });
      toast(cur ? `${m.title} will stay on this version` : `${m.title} changed${r.added.length ? ` (added ${r.added.join(", ")})` : ""} - press Apply`);
      done(r);
    } catch (e) { toast(e.message, true); use.disabled = false; }
  };
  show();
}
const db_public_note = () => S.me.public_url ? "Press Apply once, and the pack links appear here and on the player page."
  : "Set the <b>Player page address</b> in Settings so players get a download link.";

// A pasted modpack page link -> {source, slug}. Any page of the pack works.
function packFromLink(text) {
  const t = text.trim();
  let m = t.match(/modrinth\.com\/modpack\/([A-Za-z0-9._-]+)/i);
  if (m) return { source: "modrinth", slug: m[1] };
  m = t.match(/curseforge\.com\/minecraft\/modpacks\/([A-Za-z0-9._-]+)/i);
  if (m) return { source: "curseforge", slug: m[1] };
  return null;
}

async function showVersions(src, project) {
  const s = S.detail.settings;
  const box = $("#pack-versions");
  box.innerHTML = `<p class="muted">Loading versions…</p>`;
  let data;
  try { data = await api("GET", `/api/packs/versions?source=${src}&project=${encodeURIComponent(project)}`); }
  catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  const pinned = src === "modrinth" ? (s.pack_source === "modrinth" && s.modrinth_project === data.project.id ? s.modrinth_version : null)
                                    : (s.pack_source === "curseforge" && s.cf_slug === data.project.id ? s.cf_file_id : null);
  const pinnedIdx = data.versions.findIndex((v) => v.id === pinned);
  const newer = pinnedIdx > 0 ? data.versions.slice(0, pinnedIdx).filter((v) => v.channel === "release").length : 0;
  box.innerHTML = `<div class="card">
    <h3>${esc(data.project.title)}</h3>
    ${newer ? `<div class="banner warn" style="margin:0 0 10px"><div class="b-text">${icon("alert")}<b>${newer} newer release${newer > 1 ? "s" : ""} available</b></div></div>` : ""}
    <div style="overflow-x:auto"><table class="table"><thead><tr><th>Version</th><th>Minecraft</th><th class="hide-sm">Loader</th><th class="hide-sm">Released</th><th></th></tr></thead><tbody>
    ${data.versions.slice(0, 40).map((v) => `<tr class="${v.id === pinned ? "pinned" : ""}">
      <td><b>${esc(v.name)}</b>${v.channel !== "release" ? ` <span class="tag">${esc(v.channel)}</span>` : ""}
        ${v.has_server_pack === false ? ` <span class="tag warn" title="No official server pack - the image builds one from the client list">no server pack</span>` : ""}</td>
      <td>${esc(v.minecraft)}</td><td class="hide-sm">${esc((v.loaders || []).join(", "))}</td>
      <td class="hide-sm">${v.date ? new Date(v.date).toLocaleDateString() : ""}</td>
      <td class="row-actions">${v.id === pinned ? `<span class="tag keep">${icon("check")} Pinned</span>` : `<button class="small" data-ver="${esc(v.id)}">Use this</button>`}</td></tr>`).join("")}
    </tbody></table></div></div>`;
  box.querySelectorAll("[data-ver]").forEach((b) => (b.onclick = () => {
    const v = data.versions.find((x) => x.id === b.dataset.ver);
    const switching = s.pack_source !== src || (src === "modrinth" ? s.modrinth_project : s.cf_slug) !== data.project.id;
    if (switching && s.pack_source !== "none" &&
        !confirm(`Switch this world to a DIFFERENT pack (${data.project.title})? Blocks from mods that aren't in the new pack will be lost.`)) return;
    const patch = { pack_source: src, pack_label: `${data.project.title} ${v.name}`, version: v.minecraft || s.version };
    if (src === "modrinth") Object.assign(patch, { modrinth_project: data.project.id, modrinth_version: v.id });
    else Object.assign(patch, { cf_slug: data.project.id, cf_file_id: v.id });
    saveSettings(patch, `Pinned ${v.name} - press Apply to deploy`).catch((e) => toast(e.message, true));
  }));
}

// ---- backups tab ------------------------------------------------------------------
async function tabBackups() {
  const s = S.detail.settings;
  $("#tab").innerHTML = `<p class="muted">Loading…</p>`;
  let data;
  const seq = S.tabSeq;
  try { data = await api("GET", `/api/servers/${S.current}/backups`); }
  catch (e) { if (!tabGone(seq)) loadFailed($("#tab"), e, tabBackups, "Backups didn't load."); return; }
  if (tabGone(seq)) return;
  const size = (n) => n == null ? "" : n > 1 << 30 ? `${(n / (1 << 30)).toFixed(1)} GB` : `${Math.max(1, Math.round(n / (1 << 20)))} MB`;
  $("#tab").innerHTML = `
    <div class="m-card" id="backup-when"><div class="m-ch"><h2>When backups run</h2>${can(MOD_TABS.settings) ? `<a class="m-b sm" href="#s/${encodeURIComponent(S.current)}/settings/backups">Change</a>` : ""}</div>
      <p style="margin:0">${s.backup_every_hours ? `Every <b>${s.backup_every_hours} hours</b>` : "<b>Not on a schedule</b>"}${s.backup_before_apply ? ", and before every Apply" : ""}.
        Keeps the ${s.backup_keep_last} latest, ${s.backup_keep_daily} daily and ${s.backup_keep_weekly} weekly. ${data.backups.filter((b) => b.state === "ok").length} saved, ${size(data.total_size) || "0 MB"} on disk.</p></div>
    <div class="card table-card"><div class="card-head" style="padding:10px 6px 4px"><h3>${icon("archive")}Saved backups</h3>
      <button class="primary" id="backup-now" ${data.active_job ? "disabled" : ""}>${icon("plus")}Back up now</button></div>
    <table class="table stack"><thead><tr><th>When</th><th>Type</th><th class="hide-sm">Size</th><th></th></tr></thead><tbody>
      ${data.backups.map((b) => `<tr>
        <td>${new Date(b.created_at * 1000).toLocaleString()}${b.note ? `<div class="muted small">${esc(b.note)}</div>` : ""}${b.state === "ok" ? checkLines(b) : ""}</td>
        <td><span class="tag ${b.kind === "manual" ? "keep" : ""}">${esc(b.kind)}</span>${b.state !== "ok" ? ` <span class="tag ${b.state === "failed" ? "bad" : ""}">${esc(b.state)}</span>` : ""}</td>
        <td class="hide-sm num">${size(b.size)}</td>
        <td class="row-actions">${b.state === "ok" ? `<a class="btnlink small" href="/api/backups/${b.id}/download" title="Download">${icon("download")}<span class="hide-sm">Download</span></a>
          <button class="small ghost" data-check="${b.id}" title="Read the whole archive back to make sure it isn't damaged">${icon("search")}<span class="hide-sm">Check</span></button>
          ${b.restorable ? `<button class="small ghost" data-boot="${b.id}" title="Start this backup on a throwaway copy to prove it boots">${icon("play")}<span class="hide-sm">Test boot</span></button>` : ""}
          ${b.restorable ? `<button class="small" data-restore="${b.id}">${icon("undo")}Restore</button>` : `<button class="small" data-restore="${b.id}" data-world-only="1" title="This backup doesn't record which version ran the world, so only the world comes back">${icon("undo")}Restore world</button>`}` : ""}
          ${b.state !== "running" ? `<button class="small ghost danger" data-del="${b.id}" aria-label="Delete backup">${icon("trash")}</button>` : ""}</td></tr>`).join("")
        || `<tr><td colspan="4" class="muted">No backups yet - the first scheduled one runs within the hour.</td></tr>`}
    </tbody></table>
    <p class="muted small" style="margin:.6em 6px .4em">${icon("info")} Manual, pre-restore and final backups are never deleted automatically. A restore keeps the replaced world folder.
      The newest backup is read back automatically; <b>Test boot</b> starts a backup on a throwaway copy (no players, needs the server's memory for a few minutes).</p></div>
    <div id="kept"></div>`;
  loadKept();
  $("#backup-now").onclick = async () => {
    try { const job = await api("POST", `/api/servers/${S.current}/backups`); following.add(job.id); await followJob(job); tabBackups(); }
    catch (e) { toast(e.message, true); }
  };
  $("#tab").querySelectorAll("[data-restore]").forEach((b) => (b.onclick = async () => {
    const worldOnly = Boolean(b.dataset.worldOnly);
    if (!confirm(worldOnly
      ? "Restore only the world from this backup?\n\nIt doesn't record which Minecraft version or loader ran this world, so the server is left STOPPED afterwards. "
        + "Check Version and Type in Settings match what last ran it - never a newer version - then press Apply.\n\nThe current world is backed up and kept first."
      : "Restore this backup? The server is stopped, the current world is backed up and kept, then the backup replaces it.")) return;
    try { const job = await api("POST", `/api/backups/${b.dataset.restore}/restore${worldOnly ? "?world_only=true" : ""}`); following.add(job.id); await followJob(job); tabBackups(); }
    catch (e) { toast(e.message, true); }
  }));
  const runJob = async (path) => {
    try { const job = await api("POST", path); following.add(job.id); await followJob(job); }
    catch (e) { toast(e.message, true); }
    if (S.tab === "backups") tabBackups();
  };
  $("#tab").querySelectorAll("[data-check]").forEach((b) => (b.onclick = () => runJob(`/api/backups/${b.dataset.check}/check`)));
  $("#tab").querySelectorAll("[data-boot]").forEach((b) => (b.onclick = () => {
    if (!confirm(`Test-boot this backup?\n\nA throwaway copy is started with the version that made it - no players can join it - `
      + `and removed once it's up. It uses up to ${s.memory_gb} GB of memory for a few minutes; the real server keeps running.`)) return;
    runJob(`/api/backups/${b.dataset.boot}/test-boot`);
  }));
  $("#tab").querySelectorAll("[data-del]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Delete this backup permanently?")) return;
    try { await api("DELETE", `/api/backups/${b.dataset.del}`); toast("Deleted"); tabBackups(); }
    catch (e) { toast(e.message, true); }
  }));
}

function checkLines(b) {
  const when = (t) => ago(new Date(t * 1000).toISOString());
  const line = (ok, text) => `<div class="small ${ok ? "ok-text" : "error"}">${icon(ok ? "check" : "alert")}${text}</div>`;
  let out = b.checked_at == null ? `<div class="muted small">Not checked yet</div>`
    : line(b.check_ok, b.check_ok ? `Readable · checked ${when(b.checked_at)} ago` : `Damaged: ${esc(b.check_note)}`);
  if (b.booted_at != null) out += line(b.boot_ok, b.boot_ok ? `Test boot passed · ${esc(b.boot_note)} · ${when(b.booted_at)} ago`
    : `Test boot failed ${when(b.booted_at)} ago: ${esc((b.boot_note || "").split("\n")[0])}`);
  return out;
}

// World folders a restore set aside (<folder>.before-restore-<time>). Nothing deletes
// them automatically - each is a whole world - so they're listed here to clean up.
async function loadKept() {
  const box = $("#kept");
  let kept;
  try { kept = await api("GET", `/api/servers/${S.current}/kept`); } catch { return; }
  if (!box || !kept.length) return;
  const gb = (n) => n > 1 << 30 ? `${(n / (1 << 30)).toFixed(1)} GB` : `${Math.max(1, Math.round(n / (1 << 20)))} MB`;
  box.innerHTML = `<div class="card table-card" style="margin-top:16px"><div class="card-head" style="padding:10px 6px 4px">
      <h3>${icon("folder")}Worlds set aside by restores <span class="tag">${gb(kept.reduce((a, k) => a + k.size, 0))}</span></h3></div>
    <table class="table"><thead><tr><th>Replaced on</th><th class="hide-sm">Folder</th><th>Size</th><th></th></tr></thead><tbody>
    ${kept.map((k) => `<tr><td>${new Date(k.at * 1000).toLocaleString()}</td><td class="hide-sm small"><code>${esc(k.name)}</code></td>
      <td class="num">${gb(k.size)}</td>
      <td class="row-actions"><button class="small ghost danger" data-kept="${esc(k.name)}" aria-label="Delete folder">${icon("trash")}<span class="hide-sm">Delete</span></button></td></tr>`).join("")}
    </tbody></table>
    <p class="muted small" style="margin:.6em 6px .4em">${icon("info")} The world as it was just before each restore. Delete them once you're happy with the restored world.</p></div>`;
  box.querySelectorAll("[data-kept]").forEach((b) => (b.onclick = async () => {
    if (!confirm(`Delete ${b.dataset.kept} permanently? This is a whole world folder.`)) return;
    try { const job = await api("DELETE", `/api/servers/${S.current}/kept/${encodeURIComponent(b.dataset.kept)}`); following.add(job.id); await followJob(job); tabBackups(); }
    catch (e) { toast(e.message, true); }
  }));
}

// ---- all containers ------------------------------------------------------------------
// Grouped cards: Mudhut's servers, servers it doesn't manage yet, and helpers (router, backup sidecars, map
// renderers, test boots, Mudhut itself). Unmanaged containers get Start/Stop/Restart here; Mudhut's own
// servers keep their own buttons (those take backups and hold the server's lock).
const CT_ROLE = { router: "Router", "backup-sidecar": "Backup sidecar", "map-renderer": "Map renderer", mudhut: "Mudhut", testboot: "Test boot" };
const ctRole = (c) => (c.role === "server" && /_testboot$/.test(c.name) ? "testboot" : c.role);
const ctGroup = (c) => (c.managed_by ? "mine" : ctRole(c) === "server" ? "other" : "helper");
function ctProblem(c) {
  if (c.oom_killed) return { level: "bad", text: "Ran out of memory and was killed" };
  if (c.restarting || c.state === "restarting") return { level: "bad", text: `Keeps restarting (${plural(c.restart_count || 0, "restart")})` };
  if (c.health === "unhealthy") return { level: "bad", text: "Docker's health check is failing" };
  if (c.state === "exited" && c.exit_code && ![0, 143].includes(c.exit_code))
    return { level: "warn", text: `Stopped with exit code ${c.exit_code}${c.exit_code === 137 ? " (killed)" : ""}` };
  if (c.state === "running" && c.restart_count >= 3) return { level: "warn", text: `Restarted ${c.restart_count} times since it was created` };
  return null;
}
function ctUptime(c) {
  if (c.state === "restarting" || c.restarting) return "Restarting now";
  if (c.state === "running") return c.started_at ? `Up ${ago(c.started_at).replace("just now", "under a minute")}` : "Running";
  const t = ago(c.finished_at);
  return t ? `Stopped ${t === "just now" ? "just now" : t + " ago"}` : "Never started";
}
function ctBar(label, value, max, text) {
  const pct = max ? Math.min(100, Math.round(value / max * 100)) : null;
  return `<div class="ct-bar"><div class="ct-bar-l"><span>${esc(label)}</span><b>${esc(text)}</b></div>
    ${pct == null ? "" : `<div class="meter${pct >= 90 ? " hot" : pct >= 75 ? " warm" : ""}"><span style="width:${pct}%"></span></div>`}</div>`;
}
function ctCard(c) {
  const role = ctRole(c), running = c.state === "running", prob = ctProblem(c);
  const own = c.managed_by && (S.servers || []).find((s) => s.id === c.managed_by);     // show the server's own name
  const kind = role === "server" ? [(c.type || "").toLowerCase(), c.version].filter(Boolean).join(" ") : CT_ROLE[role] || role;
  // Docker reports the whole machine as the "limit" of a container without one; only draw a bar against a real cap.
  const mem = c.memory || {}, memMax = c.mem_limit_mb || (c.managed_by ? mem.limit_mb : null);
  const gb = (mb) => (mb / 1024).toFixed(1);
  const bars = running ? `<div class="ct-bars">
      ${c.cpu != null ? ctBar("CPU", c.cpu, c.cpu_limit, `${fmtCores(c.cpu)} cores${c.cpu_limit ? ` of ${c.cpu_limit}` : ""}`) : ""}
      ${mem.used_mb != null ? ctBar("Memory", mem.used_mb, memMax, `${mem.used_mb < 1024 && !memMax ? `${mem.used_mb} MB` : `${gb(mem.used_mb)} GB`}${memMax ? ` of ${gb(memMax)}` : ""}`) : ""}</div>` : "";
  let act = "";
  if (c.managed_by) act = `<button class="small" data-open="${esc(c.managed_by)}">Open</button>`;
  else if (role !== "mudhut") act = (running || c.state === "restarting"
      ? `<button class="small" data-pw="restart">${icon("restart")}Restart</button><button class="small danger" data-pw="stop">${icon("stop")}Stop</button>`
      : `<button class="small" data-pw="start">${icon("play")}Start</button>`)
    + (role === "server" && c.data_path ? `<button class="small primary" data-import="${esc(c.data_path)}">${icon("plus")}Import</button>` : "");
  return `<article class="card ct-card${prob ? " " + prob.level : ""}" data-name="${esc(c.name)}" data-role="${esc(role)}">
    <header><span class="dot ${esc(c.state)}" title="${esc(c.state)}"></span>
      <div class="ct-title"><b>${esc(own ? own.name : c.name)}</b><span class="muted small">${esc([own ? c.name : "", kind, c.motd].filter(Boolean).join(" · "))}</span></div>
      ${c.health && c.health !== "healthy" ? `<span class="tag">${esc(c.health)}</span>` : ""}</header>
    <div class="ct-status muted small">${esc(ctUptime(c))}${running && c.restart_count && !prob ? ` · ${plural(c.restart_count, "restart")}` : ""}</div>
    ${prob ? `<div class="ct-prob ${prob.level}">${icon("alert")}${esc(prob.text)}</div>` : ""}
    ${bars}
    <div class="ct-meta">${(c.ports || []).map((p) => `<span class="tag">:${esc(p)}</span>`).join("")}
      ${c.data_path ? `<code title="World folder">${esc(c.data_path)}</code>` : ""}</div>
    ${act ? `<div class="ct-actions">${act}</div>` : ""}</article>`;
}

async function showContainers(quiet = false) {
  if (quiet && !$("#ct")) return;                  // a background refresh never pulls you back to this page
  S.current = null;
  S.view = "containers";
  NAV.sync();
  $("#server-list").querySelectorAll("button").forEach((b) => b.classList.remove("active"));
  $("#all-btn").classList.add("active"); $("#overview-btn").classList.remove("active"); $("#sugg-btn").classList.remove("active");
  $("#empty").hidden = true;
  const el = $("#detail");
  el.hidden = false;
  if (!quiet || !$("#ct")) {
    el.dataset.ready = "";
    el.innerHTML = `<div class="hero"><div class="hero-left"><span class="tile t-all big">${icon("grid")}</span>
        <div><h1>All containers</h1><div class="muted">Every Minecraft container on this host - managed by Mudhut or not.</div></div></div>
        <div class="actions"><button id="ct-refresh">${icon("restart")}Refresh</button></div></div><div id="ct"><p class="muted">Loading…</p></div>`;
    $("#ct-refresh").onclick = () => showContainers();
  }
  let data;
  try { data = await api("GET", "/api/containers"); }
  catch (e) { if (S.view === "containers") $("#ct").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  if (S.view !== "containers" || !$("#ct")) return;
  S.ctAt = Date.now();
  S.ctData = data;
  drawContainers();
}

function drawContainers() {
  const data = S.ctData, box = $("#ct");
  if (!data || !box) return;
  const all = data.containers;
  const servers = all.filter((c) => ctRole(c) === "server");
  const problems = all.filter(ctProblem);
  const cpu = all.reduce((n, c) => n + (c.cpu || 0), 0);
  const f = S.ctFilter || "all", q = (S.ctQuery || "").trim().toLowerCase();
  const keep = (c) => (f === "all" || (f === "running" ? c.state === "running" : f === "stopped" ? c.state !== "running" : !!ctProblem(c)))
    && (!q || [c.name, (S.servers || []).find((s) => s.id === c.managed_by)?.name, c.motd, c.version, c.type, c.data_path, ...(c.ports || [])].some((v) => String(v || "").toLowerCase().includes(q)));
  const groups = [["mine", "Mudhut's servers", "Run from their own pages."],
    ["other", "Not managed yet", "Import one to manage it here. Until then you can start and stop it from this page."],
    ["helper", "Helpers", "The router, backup sidecars, map renderers and Mudhut itself."]];
  const count = (k) => all.filter((c) => k === "all" || (k === "running" ? c.state === "running" : k === "stopped" ? c.state !== "running" : ctProblem(c))).length;
  const focused = document.activeElement?.id === "ct-q";
  box.innerHTML = `
    <div class="stats">
      <div class="card stat"><div class="label">${icon("activity")}Running</div><div class="value">${servers.filter((c) => c.state === "running").length}<small>/ ${plural(servers.length, "server")}</small></div><div class="hint">${all.filter((c) => c.state === "running").length} of ${all.length} containers</div></div>
      <div class="card stat"><div class="label">${icon("cpu")}In use now</div><div class="value">${(data.running_memory_mb / 1024).toFixed(1)}<small>GB</small></div><div class="hint">${fmtCores(cpu)} CPU cores across everything</div></div>
      <div class="card stat"><div class="label">${icon("alert")}Problems</div><div class="value">${problems.length}</div><div class="hint">${problems.length ? esc(problems.map((c) => c.name).slice(0, 3).join(", ")) : "nothing crashing or stuck"}</div></div>
      <div class="card stat"><div class="label">${icon("archive")}Mudhut backups</div><div class="value">${(data.backup_bytes / 1073741824).toFixed(1)}<small>GB</small></div></div>
    </div>
    <div class="ct-tools"><label class="ct-search">${icon("search")}<input id="ct-q" type="search" placeholder="Search name, version, port or folder" value="${esc(S.ctQuery || "")}"></label>
      <div class="segmented" role="group" aria-label="Show">${[["all", "All"], ["running", "Running"], ["stopped", "Stopped"], ["problems", "Problems"]]
        .map(([k, l]) => `<button data-ctf="${k}" aria-pressed="${f === k}">${l} <span class="muted">${count(k)}</span></button>`).join("")}</div></div>
    ${groups.map(([k, title, sub]) => {
      const list = all.filter((c) => ctGroup(c) === k && keep(c));
      return list.length ? `<section class="ct-group"><div class="ct-group-h"><h2>${title} <span class="muted small">${list.length}</span></h2><p class="muted small">${sub}</p></div>
        <div class="ct-grid">${list.map(ctCard).join("")}</div></section>` : "";
    }).join("") || `<div class="card muted">${all.length ? "Nothing matches." : "No Minecraft containers found."}</div>`}
    <p class="muted small">Importing copies the settings, whitelist and ops into Mudhut. The old container keeps running until you stop it - Mudhut won't start a second server on the same world.</p>`;
  const qi = $("#ct-q");
  qi.oninput = () => { S.ctQuery = qi.value; const pos = qi.selectionStart; drawContainers(); const n = $("#ct-q"); n.focus(); n.setSelectionRange(pos, pos); };
  if (focused) { qi.focus(); qi.setSelectionRange(qi.value.length, qi.value.length); }
  box.querySelectorAll("[data-ctf]").forEach((b) => (b.onclick = () => { S.ctFilter = b.dataset.ctf; drawContainers(); }));
  box.querySelectorAll("[data-open]").forEach((b) => (b.onclick = () => { $("#all-btn").classList.remove("active"); $("#overview-btn").classList.remove("active"); $("#sugg-btn").classList.remove("active"); S.view = null; select(b.dataset.open); }));
  box.querySelectorAll("[data-import]").forEach((b) => (b.onclick = () => { dlg.showModal(); importDialog(b.dataset.import); }));
  box.querySelectorAll("[data-pw]").forEach((b) => (b.onclick = async () => {
    const card = b.closest(".ct-card"), name = card.dataset.name, role = card.dataset.role, act = b.dataset.pw;
    const warn = role === "router" ? " Nobody can join any server through the router while it is down."
      : role === "server" ? " Anyone playing on it is disconnected; it gets 90 seconds to save the world first." : "";
    if (act !== "start" && !confirm(`${act === "stop" ? "Stop" : "Restart"} ${name}?${warn}`)) return;
    card.querySelectorAll("button").forEach((x) => (x.disabled = true));
    b.textContent = act === "stop" ? "Stopping…" : act === "start" ? "Starting…" : "Restarting…";
    try { await api("POST", `/api/containers/${encodeURIComponent(name)}/power/${act}`); toast(`${name} ${act === "stop" ? "stopped" : act === "start" ? "started" : "restarted"}`); }
    catch (e) { toast(e.message, true); }
    showContainers(true);
  }));
}

// ---- home ---------------------------------------------------------------------------
const greeting = () => { const h = new Date().getHours(); return h < 5 ? "Up late" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening"; };
const agoAt = (at) => ago(new Date(at * 1000).toISOString());
const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;

const HOME_FILTER_KEY = "mudhut-admin-filter";
function homeFilter() { try { return localStorage.getItem(HOME_FILTER_KEY) || "all"; } catch { return "all"; } }
function setHomeFilter(f) { try { localStorage.setItem(HOME_FILTER_KEY, f); } catch { /* private mode */ } S.homeFilter = f; }
function homeView() {
  return { user: S.me.user, filter: S.homeFilter || homeFilter(), query: S.homeQuery || "", removedOpen: !!S.removedOpen,
    ago: (at) => { const t = agoAt(at); return t === "just now" ? t : `${t} ago`; }, cores: fmtCores, removedRow,
    cover: (x) => `<canvas class="cover cv" data-k="${Scenes.kindOf(x.pack_source !== "none" ? x.pack_source : (x.type || "VANILLA") === "VANILLA" ? "vanilla" : "loader")}" data-s="${Scenes.seed(x.id)}" aria-hidden="true"></canvas>`,
    shell: Dashboard.shell() };
}
// The Home page again from the last answer (a filter or the See all button changed): no new request.
function drawHome() {
  if (!S.homeData || S.view !== "home") return;
  showHomeFrom(S.homeData.h, S.homeData.removed);
}
// Typing in the search box swaps only the table, so the box keeps focus and the caret.
function redrawHomeTable() {
  if (!S.homeData) return;
  const card = $("#home .m-servers")?.closest(".m-card");
  if (!card) return;
  const tmp = document.createElement("div");
  tmp.innerHTML = homeServersHtml(S.homeData.h.servers, homeView());
  const body = $("tbody", tmp), cur = $("#home .m-servers tbody");
  if (body && cur) { cur.innerHTML = body.innerHTML; Scenes.paintAll(cur); wireHomeRows(card); }
}
function wireHomeRows(el) {
  el.querySelectorAll('[data-home-tab]').forEach(b => b.onclick = async () => {
    await select(b.dataset.server, b.dataset.homeTab);
  });
  el.querySelectorAll('[data-home-power]').forEach(b => b.onclick = async () => {
    const act = b.dataset.homePower;
    if (act === 'stop' && !confirm('Stop this server? Players are disconnected after the world saves.')) return;
    b.disabled = true;
    try { await api('POST', `/api/servers/${b.dataset.server}/power/${act}`); toast(act === 'stop' ? 'Stopping — saving the world first' : 'Start sent'); refreshList(); showHome(true); }
    catch(e) { toast(e.message, true); b.disabled = false; }
  });
  el.querySelectorAll(".hm-menu").forEach((m) => m.addEventListener("toggle", () => {
    if (m.open) el.querySelectorAll(".hm-menu[open]").forEach((o) => { if (o !== m) o.open = false; });
  }));
}

async function showHome(quiet = false) {
  if (isMod()) {      // no all-servers dashboard for moderators: straight to a server they were given
    const landing = landingServer(S.servers, S.current);      // also when the open server was just taken from them
    if (landing && landing !== S.current) select(landing);
    else if (!landing) { $("#detail").hidden = true; $("#empty").hidden = false; $("#empty-text").textContent = "No servers have been given to you yet - ask an admin."; }
    return;
  }
  S.current = null;
  S.view = "home";
  NAV.sync();
  $("#server-list").querySelectorAll("button").forEach((b) => b.classList.remove("active"));
  $("#all-btn").classList.remove("active"); $("#sugg-btn").classList.remove("active"); $("#overview-btn").classList.add("active");
  $("#players-btn").classList.remove("active");
  if (!quiet) {
    $("#empty").hidden = true; $("#detail").hidden = false;
    $("#detail").innerHTML = '<div class="card muted" role="status">Loading dashboard…</div>';
  }
  let h, removed;
  try { [h, removed] = await Promise.all([api("GET", "/api/home"), api("GET", "/api/removed")]); }
  catch (e) {
    if (S.view !== "home") return;
    if (!quiet) {
      $("#detail").innerHTML = `<div class="card error" role="alert">Could not load the dashboard: ${esc(e.message)} <button id="home-retry">Try again</button></div>`;
      $("#home-retry").onclick = () => showHome();
    } else toast("Dashboard refresh failed; showing the previous readings", true);
    return;
  }
  if (S.view !== "home") return;
  showHomeFrom(h, removed.removed);
}

function showHomeFrom(h, removed) {
  $("#empty").hidden = true;
  const el = $("#detail");
  el.hidden = false;
  el.dataset.ready = "";
  const prevQ = $("#hm-q", el), hadFocus = prevQ && document.activeElement === prevQ;
  const caret = hadFocus ? [prevQ.selectionStart, prevQ.selectionEnd] : null;
  if (prevQ) S.homeQuery = prevQ.value;
  el.innerHTML = homeHtml(h, removed, homeView());
  S.homeData = { h, removed };
  const q = $("#hm-q", el);
  if (q && hadFocus) { q.focus(); try { q.setSelectionRange(...caret); } catch { /* not a text box */ } }
  S.playersOn = Object.fromEntries(h.servers.map((x) => [x.id, x.players]));
  $("#home-add").onclick = () => $("#add-btn").click();
  el.querySelector("details.home-removed")?.addEventListener("toggle", (e) => (S.removedOpen = e.target.open));
  el.querySelectorAll("[data-filter]").forEach((b) => (b.onclick = () => { setHomeFilter(b.dataset.filter); drawHome(); }));
  if (q) q.oninput = () => { S.homeQuery = q.value; redrawHomeTable(); };
  const activityHost = $("#home-activity", el);
  if (activityHost) {
    const saved = S.homeActivityUser === S.me.user && S.homeActivity?.shown > 10 ? S.homeActivity : null;
    S.homeActivityUser = S.me.user;
    S.homeActivity = mountActivity(activityHost, { ...h.activity_page, items: h.activity }, {
      state: saved, render: items => homeActivityRows(items, homeView()),
      load: args => api("GET", activityUrl("/api/home/activity", args)),
    });
  }
  el.querySelectorAll('a[data-kind="disk"]').forEach((b) => (b.onclick = (e) => { e.preventDefault(); $("#hm-graphs", el)?.scrollIntoView(); }));
  wireHomeRows(el);
  Scenes.paintAll(el);
  Dashboard.mount(el);
  overviewCharts(el, h);
  overviewStart(el);
  overviewFit(el);
  wireRemoved(el, () => showHome());
}

// Player activity, memory and CPU over the last 24 hours, summed across servers. Real monitor data only.
const OVC = { at: 0, data: null };
async function overviewCharts(root, h) {
  const act = $("#hm-act", root), res = $("#hm-res", root), cpuBox = $("#hm-cpu", root);
  if (!act || !res) return;
  const boxes = [act, res, cpuBox].filter(Boolean);
  let d;
  try {
    if (OVC.data && Date.now() - OVC.at < 60000) d = OVC.data;
    else { d = await api("GET", "/api/dashboard/metrics?range=24h"); OVC.data = d; OVC.at = Date.now(); }
  } catch (e) {
    if (root.isConnected) boxes.forEach((b) => (b.innerHTML = `<p class="hm-empty">Graphs unavailable: ${esc(e.message)}</p>`));
    return;
  }
  if (!root.isConnected) return;
  const stamps = [...new Set(d.servers.flatMap((s) => s.metrics.t || []))].sort((a, b) => a - b);
  if (!stamps.length) { boxes.forEach((b) => (b.innerHTML = `<p class="hm-empty">No readings yet. The monitor samples once a minute.</p>`)); return; }
  const at = new Map(stamps.map((t, i) => [t, i]));
  const sum = (key) => {
    const out = stamps.map(() => 0);
    d.servers.forEach((s) => (s.metrics.t || []).forEach((t, i) => { const v = s.metrics[key][i]; if (v != null) out[at.get(t)] += v; }));
    return out;
  };
  // The 24h range returns 5-minute samples; draw at most 48 points so the bars stay readable.
  const g = Math.max(1, Math.ceil(stamps.length / 48));
  const pool = (arr, f) => Array.from({ length: Math.ceil(arr.length / g) }, (_, i) => f(arr.slice(i * g, i * g + g)));
  const players = pool(sum("players"), (x) => Math.max(...x)), mem = pool(sum("mem"), (x) => x.reduce((n, v) => n + v, 0) / x.length),
    lim = pool(sum("lim"), (x) => Math.max(...x)), cpuRaw = sum("cpu"), cpu = pool(cpuRaw, (x) => Math.max(...x));
  stamps.splice(0, stamps.length, ...pool(stamps, (x) => x[0]));
  const hourOf = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric" });
  const xs = () => `<div class="hm-x">${[0, .25, .5, .75, 1].map((f) => `<span>${esc(hourOf(stamps[Math.round(f * (stamps.length - 1))]))}</span>`).join("")}</div>`;
  const W = 600, H = 150;
  const grid = [0, .5, 1].map((f) => `<line class="grid" x1="0" x2="${W}" y1="${(H - 2) - f * (H - 4)}" y2="${(H - 2) - f * (H - 4)}"/>`).join("");

  const pMax = Math.max(4, Math.ceil(Math.max(...players) / 4) * 4);
  const bw = W / players.length;
  act.innerHTML = `<div class="hm-head"><div><h2>Player activity</h2><p class="sub">Players online across all servers</p></div>
      <div class="big">${h.players_online} online<small>right now</small></div></div>
    <div class="hm-ychart"><div class="yl"><span>${pMax}</span><span>${pMax / 2}</span><span>0</span></div>
      <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Players online over the last 24 hours, highest ${Math.max(...players)}">${grid}
      ${players.map((v, i) => `<rect class="bar" x="${(i * bw + bw * .15).toFixed(1)}" y="${((H - 2) - v / pMax * (H - 4)).toFixed(1)}" width="${(bw * .7).toFixed(1)}" height="${(v / pMax * (H - 4)).toFixed(1)}"><title>${v} online at ${esc(hourOf(stamps[i]))}</title></rect>`).join("")}</svg></div>${xs()}`;

  const gb = (mb) => mb / 1024;
  const mMax = Math.max(1, Math.ceil(Math.max(...lim, ...mem) / 1024));
  const line = (arr) => arr.map((v, i) => `${i ? "L" : "M"}${(i / Math.max(1, arr.length - 1) * W).toFixed(1)} ${((H - 2) - gb(v) / mMax * (H - 4)).toFixed(1)}`).join("");
  const usedNow = mem[mem.length - 1] || 0;
  res.innerHTML = `<div class="hm-head"><div><h2>Memory</h2><p class="sub">Used by your servers</p></div>
      <div class="big">${gb(h.ram_mb).toFixed(1)} GB<small>in use now</small></div></div>
    <div class="hm-ychart"><div class="yl"><span>${mMax} GB</span><span>${(mMax / 2).toFixed(1)}</span><span>0</span></div>
      <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Memory used over the last 24 hours, now ${gb(usedNow).toFixed(1)} gigabytes">${grid}
      <path class="area" d="${line(mem)}L${W} ${H - 2}L0 ${H - 2}Z"/><path class="l2" d="${line(lim)}"/><path class="l1" d="${line(mem)}"/></svg></div>${xs()}
    <div class="hm-legend"><span><i style="background:var(--chart-1)"></i>Memory used</span><span><i style="background:var(--chart-2)"></i>Memory limit</span></div>`;

  // CPU: cores the Minecraft servers used (1.0 = one full core); each point is the busiest reading in that stretch.
  if (!cpuBox) return;
  const cMax = Math.max(1, Math.ceil(Math.max(...cpu) * 2) / 2);
  const cLine = cpu.map((v, i) => `${i ? "L" : "M"}${(i / Math.max(1, cpu.length - 1) * W).toFixed(1)} ${((H - 2) - v / cMax * (H - 4)).toFixed(1)}`).join("");
  const cpuNow = cpuRaw[cpuRaw.length - 1] || 0, hostPct = d.host?.latest?.cpu_pct;
  cpuBox.innerHTML = `<div class="hm-head"><div><h2>CPU</h2><p class="sub">${hostPct != null ? `Whole machine ${Math.round(hostPct)}% busy now` : "Used by your servers"}</p></div>
      <div class="big">${fmtCores(cpuNow)}<small>cores now</small></div></div>
    <div class="hm-ychart"><div class="yl"><span>${cMax}</span><span>${cMax / 2}</span><span>0</span></div>
      <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="CPU used by your servers over the last 24 hours, busiest ${fmtCores(Math.max(...cpu))} cores">${grid}
      <path class="area" d="${cLine}L${W} ${H - 2}L0 ${H - 2}Z"/><path class="l1" d="${cLine}"/></svg></div>${xs()}
    <div class="hm-legend"><span><i style="background:var(--chart-1)"></i>Cores in use (1.0 = one full core)</span></div>`;
}

function removedRow(r) {
  const rf = r.restore_file;
  const facts = [`${r.type.toLowerCase()} ${r.version || ""}`.trim(),
                 rf ? `restore file from ${new Date(rf.created_at * 1000).toLocaleDateString()} (${fmtBytes(rf.size)})` : "no backup",
                 r.people ? plural(r.people, "whitelist/op entry", "whitelist/op entries") : "",
                 `removed ${agoAt(r.removed_at)}${agoAt(r.removed_at) === "just now" ? "" : " ago"} by ${r.removed_by}`].filter(Boolean).join(" · ");
  return `<div class="removed-row"><div class="rr-text"><b>${esc(r.name)} <span class="muted small">${esc(r.address)}</span></b>
      <small class="muted">${esc(facts)}</small><small class="muted"><code>${esc(r.data_path)}</code>${r.world_found ? "" : rf ? " - missing, will be rebuilt from the restore file" : " - <b>empty or missing</b>"}</small>
      ${r.blocked ? `<small class="error" style="margin:0">${esc(r.blocked)}</small>` : ""}</div>
    <div class="actions"><button class="small primary" data-bring="${esc(r.id)}" ${r.blocked ? "disabled" : ""}>${icon("undo")}Bring back</button>
      <button class="small ghost" data-forget="${esc(r.id)}" data-name="${esc(r.name)}" title="Stop listing it here. Nothing on disk is deleted.">Forget</button></div></div>`;
}

function wireRemoved(box, after) {
  box.querySelectorAll("[data-bring]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try {
      const r = await api("POST", `/api/removed/${b.dataset.bring}/restore`);
      if (dlg.open) dlg.close();
      await refreshList();
      await select(r.id);
      if (r.job) { following.add(r.job.id); await followJob(r.job); await loadDetail(true); }
      else toast("It's back. Check its settings, then press Apply to start it.");
    } catch (e) { toast(e.message, true); b.disabled = false; }
  }));
  box.querySelectorAll("[data-forget]").forEach((b) => (b.onclick = async () => {
    if (!confirm(`Forget ${b.dataset.name}?\n\nMudhut stops listing it. Its world folder and backups stay on disk - you could still Import the folder later.`)) return;
    try { await api("DELETE", `/api/removed/${b.dataset.forget}`); toast("Forgotten - nothing on disk was touched"); after(); }
    catch (e) { toast(e.message, true); }
  }));
}

async function removedDialog() {
  dlg.innerHTML = `<h2>${icon("undo")} Bring back a removed server</h2>
    <p class="muted small">It comes back as it was - settings, whitelist, ops, backups and stats. Nothing starts until you press Apply.</p>
    <div id="removed-list"><p class="muted">Loading…</p></div>
    <div class="dialog-actions"><button type="button" id="dlg-cancel">Close</button></div>`;
  $("#dlg-cancel").onclick = () => dlg.close();
  if (!dlg.open) dlg.showModal();
  const load = async () => {
    try {
      const r = await api("GET", "/api/removed");
      $("#removed-list").innerHTML = r.removed.map(removedRow).join("") || `<p class="muted">Nothing has been removed.</p>`;
      wireRemoved($("#removed-list"), load);
    } catch (e) { $("#removed-list").innerHTML = `<p class="error">${esc(e.message)}</p>`; }
  };
  load();
}

// ---- players (admin) ---------------------------------------------------------------
// Links need the address of the PLAYER page. Never hand out one on the address the
// admin is using: that's the admin page (LAN only or behind a login players don't have).
function withPublicUrl(why, then) {
  if (S.me.public_url) { then(); return; }
  dlg.innerHTML = `<form id="puburl-form"><h2>${icon("link")} Where do players open Mudhut?</h2>
    <p class="muted small">${why} Links need the address of the <b>player page</b> - the one
      your players can reach from anywhere, not this admin page. You only set this once (it's in Settings too).</p>
    <label>Player page address <input name="public_url" required placeholder="https://play.example.com" autocomplete="off"></label>
    <p class="error" data-error></p>
    <div class="dialog-actions"><button type="button" id="dlg-cancel">Cancel</button>
      <button class="primary" type="submit">${icon("check")}Save and carry on</button></div></form>`;
  $("#dlg-cancel").onclick = () => dlg.close();
  $("#puburl-form").onsubmit = async (e) => {
    e.preventDefault();
    const value = e.target.elements.public_url.value.trim().replace(/\/+$/, "");
    if (value === location.origin) { $("[data-error]", e.target).textContent = "That's this admin page - enter the player page's address"; return; }
    try {
      await api("PUT", "/api/meta", { domain: S.me.domain || "", public_url: value });
      S.me.public_url = value;
      then();
    } catch (ex) { $("[data-error]", e.target).textContent = ex.message; }
  };
  if (!dlg.open) dlg.showModal();
}

// After making an invite / reset link: say whether it was emailed, and always show it
// so it can be sent another way too.
function showLink(r, name, back) {
  const what = r.kind === "reset" ? "password-reset link" : "invite link";
  const url = S.me.public_url + r.link_path;
  const mailed = r.emailed
    ? `<div class="notice ok">${icon("mail")}<span>Emailed to <b>${esc(r.emailed)}</b>. You can also send the link below another way.</span></div>`
    : r.email_error ? `<div class="notice warn">${icon("alert")}<span>Couldn't email it: ${esc(r.email_error)}. Send the link below yourself.</span></div>` : "";
  dlg.innerHTML = `<h2>${icon("link")} ${esc(name)}'s ${what}</h2>
    ${mailed}
    <p class="muted small">${r.emailed ? "" : `Send this to ${esc(name)} (WhatsApp, Discord, text). `}
      ${r.kind === "reset" ? "It lets them choose a new password - then every other device they use is signed out."
                           : "They open it, pick a username and password, and from then on just sign in."}
      It works once and runs out in ${r.days || 7} days. It's only shown now.</p>
    <div class="address" style="width:100%;margin:10px 0"><span style="flex:1;overflow-wrap:anywhere;white-space:normal">${esc(url)}</span>
      <button id="link-copy" aria-label="Copy link">${icon("copy")}</button></div>
    <div class="dialog-actions"><button class="primary" id="dlg-cancel">Done</button></div>`;
  $("#dlg-cancel").onclick = () => { dlg.close(); back ? back() : showPlayers(); };
  $("#link-copy").onclick = (e) => {
    const b = e.currentTarget;   // gone once the promise resolves
    navigator.clipboard.writeText(url).then(() => { b.innerHTML = icon("check"); b.classList.add("copied"); toast("Link copied"); });
  };
  if (!dlg.open) dlg.showModal();
}

// Make (and maybe email) a fresh invite / reset link for one player.
function makeLink(p, sendEmail, back) {
  if (p.invite_open && !confirm(`Make a new link for ${p.name}? The one sent before will stop working.`)) return;
  withPublicUrl(`${esc(p.name)}'s link is nearly ready.`, async () => {
    try {
      const r = await api("POST", `/api/players/${p.id}/link`, { send_email: !!sendEmail });
      showLink(r, p.name, back);
    } catch (e) { toast(e.message, true); }
  });
}

function playerFace(p, big = false) {
  const letter = esc((p.name || "?").charAt(0).toUpperCase());
  // Minecraft head from the account's skin; the letter shows until (or if) it loads.
  const img = p.mc_name ? `<img src="https://mc-heads.net/avatar/${esc(encodeURIComponent(p.mc_name))}/${big ? 96 : 64}" alt="" loading="lazy" data-avatar>` : "";
  return `<span class="tile t-all face${big ? " big" : ""}">${letter}${img}${p.online_on && p.online_on.length ? `<span class="dot running" role="img" aria-label="Online now" title="Online now"></span>` : ""}</span>`;
}

function serverName(id) { const s = S.servers.find((x) => x.id === id); return s ? s.name : id; }

function lastSeen(p) {
  if (p.online_on && p.online_on.length) return `playing on ${p.online_on.map((id) => esc(serverName(id))).join(", ")}`;
  if (!p.last_seen) return "never opened the player page";
  const a = ago(new Date(p.last_seen * 1000).toISOString());
  return a === "just now" ? "on the player page just now" : `last on the page ${a} ago`;
}

// One status per player, in the order an admin cares about.
function accountPill(p) {
  if (p.disabled) return `<span class="tag bad">Switched off</span>`;
  if (p.online_on && p.online_on.length) return `<span class="pill running"><span class="dot running"></span>Playing</span>`;
  if (p.has_account) return p.invite_open ? `<span class="tag warn">Reset link open</span>` : `<span class="tag keep">Signed up</span>`;
  if (p.invite_open) return `<span class="tag warn">Invite sent</span>`;
  return `<span class="tag">No account yet</span>`;
}

function playerDialog(p) {
  const canMail = !!S.me.mail_ready;
  dlg.innerHTML = `<form id="player-form"><h2>${p ? `Edit ${esc(p.name)}` : "Add a player"}</h2>
    <div class="form-grid">
      <label>Name <input name="name" required maxlength="40" value="${esc(p ? p.name : "")}" placeholder="Josh"><small>Shown on their page.</small></label>
      <label>Minecraft name <input name="mc_name" maxlength="16" value="${esc(p ? p.mc_name : "")}" placeholder="Optional" autocapitalize="off"><small>Checked with Mojang for spelling. Ownership is proven by joining an assigned online-mode server.</small></label>
    </div>
    <label>Email <input name="email" type="email" maxlength="200" value="${esc(p ? p.email : "")}" placeholder="Optional" autocomplete="off" autocapitalize="off">
      <small>For emailed invites and "Forgot password?". Players can change it themselves too.</small></label>
    ${p ? "" : `<label class="check"><input type="checkbox" name="send_email" ${canMail ? "checked" : "disabled"}>
      <span><b>Email the invite now</b><br><span class="muted small">${canMail ? "Needs an email address above. You'll still see the link." : "Email isn't set up yet (Settings) - you'll get a link to send yourself."}</span></span></label>`}
    ${p && p.username ? `<p class="muted small">Signs in as <b>${esc(p.username)}</b>. They choose their own password - you never see it.</p>` : ""}
    <p class="error" data-error></p>
    <div class="dialog-actions"><button type="button" id="dlg-cancel">Cancel</button><button class="primary" type="submit">${icon(p ? "check" : "plus")}${p ? "Save" : "Add & get invite"}</button></div></form>`;
  $("#dlg-cancel").onclick = () => (p ? openPlayer(p.id) : dlg.close());
  $("#player-form").onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target.elements;
    const body = { name: f.name.value, mc_name: f.mc_name.value, email: f.email.value.trim() };
    const err = (m) => ($("[data-error]", e.target).textContent = m);
    try {
      if (p) { await api("PUT", `/api/players/${p.id}`, body); toast("Saved"); openPlayer(p.id); return; }
      body.send_email = !!(f.send_email && f.send_email.checked && body.email);
      withPublicUrl(`${esc(body.name)}'s invite is nearly ready.`, async () => {
        try { const r = await api("POST", "/api/players", body); showLink({ ...r, kind: "invite" }, r.player.name); }
        catch (ex) { if ($("#player-form")) err(ex.message); else toast(ex.message, true); }
      });
    } catch (ex) { err(ex.message); }
  };
  if (!dlg.open) dlg.showModal();
}

// One player's account: sign-in details, links and the dangerous buttons. Server access lives in People > By person.
async function openPlayer(id) {
  let all;
  try { all = await api("GET", "/api/players"); } catch (e) { toast(e.message, true); return; }
  const p = all.find((x) => x.id === Number(id));
  if (!p) { dlg.close(); showPlayers(); return; }
  const back = () => openPlayer(p.id);
  const canMail = !!S.me.mail_ready && !!p.email;
  const linkWord = p.has_account ? "reset link" : "invite";
  const linkButtons = p.disabled ? "" : `
    ${canMail ? `<button class="primary small" data-act="mail-link">${icon("mail")}Email ${p.has_account ? "a password reset" : "the invite"}</button>` : ""}
    <button class="small${canMail ? "" : " primary"}" data-act="copy-link">${icon("link")}${canMail ? "Or get the link" : p.has_account ? "Reset password" : p.invite_open ? "New invite link" : "Get invite link"}</button>
    ${p.invite_open ? `<button class="small ghost" data-act="cancel-link">Cancel the open ${linkWord}</button>` : ""}`;
  const mailHint = p.disabled ? "" : !p.email
    ? `<p class="muted small">${icon("info")} Add an email so they can use <b>Forgot password?</b> themselves and get links straight to their inbox.</p>`
    : !S.me.mail_ready ? `<p class="muted small">${icon("info")} Email isn't set up in Settings yet, so links have to be sent by hand.</p>`
    : p.has_account ? `<p class="muted small">${icon("info")} They can also press <b>Forgot password?</b> on the sign-in page - the link goes to ${esc(p.email)}.</p>` : "";
  const total = S.servers.length;
  const hasAccess = S.servers.filter((s) => AccessUI.state(p, s.id).assigned).length;
  dlg.innerHTML = `<div class="psheet">
    <div class="psheet-head">${playerFace(p, true)}
      <div style="min-width:0;flex:1"><h2>${esc(p.name)}</h2>
        <div class="hero-meta">${accountPill(p)}<span class="muted small">${lastSeen(p)}</span></div></div>
      <button class="ghost small" id="dlg-cancel" aria-label="Close">${icon("x")}</button></div>

    <section><h3>${icon("user")}Account</h3>
      <dl class="facts compact">
        <div><dt>Signs in as</dt><dd>${p.username ? esc(p.username) : `<span class="muted">not set up yet</span>`}</dd></div>
        <div><dt>Email</dt><dd>${p.email ? esc(p.email) : `<span class="muted">none</span>`}</dd></div>
        <div><dt>Minecraft</dt><dd>${p.mc_name ? esc(p.mc_name) : `<span class="muted">not set</span>`}</dd></div>
        <div><dt>Added</dt><dd>${new Date(p.created_at * 1000).toLocaleDateString()}</dd></div>
      </dl>
      ${p.invite_open ? `<p class="small">${icon("clock")} An open ${linkWord} runs out ${new Date(p.invite_expires * 1000).toLocaleString()}.</p>` : ""}
      <div class="actions">${linkButtons}</div>
      ${mailHint}
    </section>

    <section><h3>${icon("home")}Server access</h3>
      <p class="muted small">${total ? `Can join ${hasAccess} of ${total} server${total === 1 ? "" : "s"}.` : "No servers yet."}</p>
      ${total ? `<div class="actions"><button class="small" data-act="access">${icon("users")}Manage server access</button></div>` : ""}
    </section>

    <section><h3>${icon("plus")}Own extras and Prism links</h3><div id="pe-player" class="muted small">Looking…</div></section>

    <section><h3>${icon("gear")}Manage</h3>
      <div class="actions">
        <button class="small" data-act="edit">${icon("sliders")}Edit name, Minecraft & email</button>
        ${p.has_account && !p.disabled ? `<button class="small" data-act="signout">${icon("logout")}Sign out everywhere</button>` : ""}
        ${p.disabled ? `<button class="small" data-act="enable">${icon("check")}Switch account on</button>`
                     : `<button class="small danger" data-act="revoke">${icon("stop")}Switch account off</button>`}
        <button class="small danger" data-act="delete">${icon("trash")}Remove player</button>
      </div></section></div>`;
  if (!dlg.open) dlg.showModal();
  loadPlayerPersonal(p);
  $("#dlg-cancel").onclick = () => { dlg.close(); showPlayers(); };
  const act = async (name, fn) => { const b = dlg.querySelector(`[data-act="${name}"]`); if (b) b.onclick = fn; };
  act("mail-link", () => makeLink(p, true, back));
  act("copy-link", () => makeLink(p, false, back));
  act("cancel-link", async () => { await api("POST", `/api/players/${p.id}/cancel-link`); toast("Link cancelled"); back(); });
  act("edit", () => playerDialog(p));
  act("signout", async () => {
    if (!confirm(`Sign ${p.name} out on every device? Their password stays the same.`)) return;
    await api("POST", `/api/players/${p.id}/signout`); toast("Signed out everywhere"); back();
  });
  act("revoke", async () => {
    if (!confirm(`Switch off ${p.name}'s account? They'll be signed out everywhere until you switch it back on.`)) return;
    await api("POST", `/api/players/${p.id}/revoke`); toast("Account switched off"); back();
  });
  act("enable", async () => { await api("POST", `/api/players/${p.id}/enable`); toast("Account switched on"); back(); });
  act("delete", async () => {
    if (!confirm(`Remove ${p.name} from Mudhut? Their assigned server access and Admin are removed, and they are kicked if online.`)) return;
    await api("DELETE", `/api/players/${p.id}`); toast("Removed"); dlg.close(); showPlayers();
  });
  act("access", () => { AccessUI.focusPerson(p.id); dlg.close(); showPlayers(); });
}

// ---- Requests: mods and servers players ask for ---------------------------------------
async function refreshSuggestions() {
  let n = 0;
  try { n = (await api("GET", "/api/suggestions")).filter((r) => r.state === "waiting").length; } catch { return; }
  let badge = $("#sugg-btn .req-badge");
  if (!n) { if (badge) badge.remove(); return; }
  if (!badge) { badge = document.createElement("span"); badge.className = "req-badge"; $("#sugg-btn").append(badge); }
  badge.textContent = n;
  badge.title = `${n} request${n === 1 ? "" : "s"} waiting`;
}

const SUG_TAG = { planned: ["", "Planned"], done: ["keep", "Done"], declined: ["warn", "Declined"] };
function repliesHtml(list) {
  return list && list.length ? `<ul class="sug-replies">${list.map((x) => `<li class="${x.admin ? "admin" : ""}"><b>${esc(x.author)}</b>
    <span class="muted small">${esc(agoAt(x.at))}</span><div>${esc(x.body)}</div></li>`).join("")}</ul>` : "";
}
function suggestionCard(r) {
  const open = r.state === "waiting" || r.state === "planned";
  const what = r.kind === "mod" ? `a mod on <b>${esc(r.server || "a server")}</b>`
    : r.kind === "problem" ? `you to look at a problem on <b>${esc(r.server || "a server")}</b>` : "a new server or modpack";
  const link = r.link ? ` <a href="${esc(r.link)}" target="_blank" rel="noopener noreferrer">link</a>` : "";
  const t = SUG_TAG[r.state];
  const tag = t ? `<span class="tag ${t[0]}">${r.kind === "problem" && r.state === "done" ? "Fixed" : t[1]}</span>` : "";
  const add = r.kind === "mod" && r.pack && open;
  return `<li class="card sug${open ? "" : " done"}${r.kind === "problem" ? " problem" : ""}" data-sug="${r.id}">
    <div class="sug-main">${r.kind === "problem" ? `<span class="sug-kind">${icon("alert")}Problem</span> ` : ""}<b>${esc(r.title)}</b> ${tag}
      <div class="muted small">${esc(r.player)} asked for ${what} · ${agoAt(r.created_at)}${link}</div>
      ${r.votes > 1 ? `<div class="small"><b>${r.votes} ${r.kind === "problem" ? "have this problem" : "want this"}</b> <span class="muted">(${esc(r.player)}${(r.backers || []).map((n) => ", " + esc(n)).join("")})</span></div>` : ""}
      ${r.note ? `<p class="small" style="margin:6px 0 0">${esc(r.note)}</p>` : ""}
      ${r.reason ? `<p class="muted small" style="margin:6px 0 0">You said: ${esc(r.reason)}</p>` : ""}
      ${repliesHtml(r.replies)}
      <form class="sug-reply" data-reply><input name="body" maxlength="500" placeholder="Reply to ${esc(r.player)}${r.votes > 1 ? " and the others" : ""}…" autocomplete="off" required><button class="small">Send</button></form>
      <div class="sug-hits" hidden></div></div>
    ${open ? `<div class="sug-actions">
      ${add && r.project ? `<button class="small primary" data-add-direct>${icon("plus")}Add ${esc(r.title)}</button>` : ""}
      ${add ? `<button class="small${r.project ? "" : " primary"}" data-find>${icon("search")}${r.project ? "Search instead" : "Find it"}</button>` : ""}
      ${r.state === "waiting" ? `<button class="small" data-plan>Planned</button>` : ""}
      <button class="small" data-done>${r.kind === "problem" ? "Mark fixed" : "Mark done"}</button><button class="small" data-no>Decline</button></div>` : ""}</li>`;
}

// ---- news & events (shown on the player page) -------------------------------------------
const localInput = (t) => { if (!t) return ""; const d = new Date(t * 1000); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };
function eventsSection(events) {
  const now = Date.now() / 1000;
  const fmt = (e) => e.starts_at ? new Date(e.starts_at * 1000).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "News";
  const live = events.filter((e) => e.starts_at ? e.starts_at > now - 6 * 3600 : e.created_at > now - 14 * 86400);
  return `<section class="ev-admin"><div class="ct-group-h"><h2>News &amp; events</h2><p class="muted small">Shown at the top of the player page. Events take "I'm coming"; news shows for two weeks.</p>
      <button class="small primary" id="ev-new" style="margin-left:auto">${icon("plus")}Post news or an event</button></div>
    ${live.length ? `<ul class="req-list ev-list">${live.map((e) => `<li data-ev="${e.id}"><span class="ev-when">${esc(fmt(e))}</span>
      <span class="ev-what"><b>${esc(e.title)}</b>${e.server ? ` <span class="muted small">on ${esc(e.server)}</span>` : ""}
        ${e.starts_at ? `<span class="muted small"> · ${e.going.length} coming${e.going.length ? ": " + esc(e.going.map((g) => g.name).join(", ")) : ""}</span>` : ""}
        ${e.mailed ? `<span class="tag">emailed</span>` : ""}</span>
      <span class="row-actions"><button class="small" data-ev-edit>Edit</button><button class="small ghost danger" data-ev-del>Delete</button></span></li>`).join("")}</ul>`
      : `<p class="muted small">Nothing posted. Try "Survival reset on Saturday at 8pm" or "New modpack this Friday".</p>`}</section>`;
}
function eventDialog(e, done) {
  dlg.innerHTML = `<form id="ev-form"><h2>${e ? "Change" : "Post"} news or an event</h2>
    <label>Title <input name="title" maxlength="100" minlength="2" required value="${esc(e ? e.title : "")}" placeholder="Survival reset"></label>
    <label>When <span class="muted">(leave empty for news)</span> <input name="starts_at" type="datetime-local" value="${esc(localInput(e && e.starts_at))}"></label>
    <label>For <select name="server_id"><option value="">Everyone</option>${(S.servers || []).map((x) => `<option value="${esc(x.id)}" ${e && e.server_id === x.id ? "selected" : ""}>Players on ${esc(x.name)}</option>`).join("")}</select></label>
    <label>Details <span class="muted">(optional)</span> <textarea name="body" maxlength="1000" rows="4">${esc(e ? e.body : "")}</textarea></label>
    <label class="check"><input type="checkbox" name="email" ${e && e.mailed ? "disabled" : ""}><span><b>Email the players too</b><small>${e && e.mailed ? "Already emailed." : "Once, to everyone it's for who has an email address."}</small></span></label>
    <p class="error" data-error></p>
    <div class="dialog-actions"><button type="button" id="ev-cancel">Cancel</button><button class="primary">${e ? "Save" : "Post"}</button></div></form>`;
  dlg.showModal();
  $("#ev-cancel").onclick = () => dlg.close();
  $("#ev-form").onsubmit = async (ev) => {
    ev.preventDefault();
    const f = ev.target.elements;
    const body = { title: f.title.value, body: f.body.value, server_id: f.server_id.value,
                   starts_at: f.starts_at.value ? new Date(f.starts_at.value).getTime() / 1000 : null, email: f.email.checked };
    try { await api(e ? "PUT" : "POST", e ? `/api/events/${e.id}` : "/api/events", body); dlg.close(); toast(e ? "Saved" : "Posted on the player page"); done(); }
    catch (ex) { $("[data-error]", ev.target).textContent = ex.message; }
  };
}

async function showSuggestions() {
  S.current = null; S.view = "requests"; NAV.sync();
  $("#server-list").querySelectorAll("button").forEach((b) => b.classList.remove("active"));
  $("#all-btn").classList.remove("active"); $("#overview-btn").classList.remove("active"); $("#sugg-btn").classList.remove("active"); $("#players-btn").classList.remove("active");
  $("#sugg-btn").classList.add("active"); $("#empty").hidden = true;
  const el = $("#detail"); el.hidden = false; el.dataset.ready = "";
  let list, events;
  try { [list, events] = await Promise.all([api("GET", "/api/suggestions"), api("GET", "/api/events")]); } catch (e) { toast(e.message, true); return; }
  if (S.current || !$("#sugg-btn").classList.contains("active")) return;
  const isOpen = (r) => r.state === "waiting" || r.state === "planned";
  const open = list.filter(isOpen), closed = list.filter((r) => !isOpen(r));
  el.innerHTML = `<div class="hero au-page-hero"><div class="hero-left"><span class="tile t-fabric big">${icon("mail")}</span>
    <div><h1>Requests</h1><div class="muted">Mods, new servers and problems your players have raised - and the news you post for them.</div></div></div></div>
    ${eventsSection(events)}
    <h3>Open <span class="muted small">${open.length}</span></h3>
    <ul class="req-list sug-list">${open.map(suggestionCard).join("") || `<li class="muted">Nothing waiting. Players ask from the Requests button on the player page.</li>`}</ul>
    ${closed.length ? `<h3>Answered</h3><ul class="req-list sug-list">${closed.map(suggestionCard).join("")}</ul>` : ""}`;
  const decide = async (id, state, reason) => {
    try { await api("POST", `/api/suggestions/${id}/decide`, { state, reason }); toast(state === "done" ? "Marked done" : state === "planned" ? "Marked planned - they've been told" : "Declined"); }
    catch (e) { toast(e.message, true); return; }
    refreshSuggestions(); showSuggestions();
  };
  $("#ev-new").onclick = () => eventDialog(null, showSuggestions);
  el.querySelectorAll("[data-ev]").forEach((li) => {
    const e = events.find((x) => x.id === Number(li.dataset.ev));
    $("[data-ev-edit]", li).onclick = () => eventDialog(e, showSuggestions);
    $("[data-ev-del]", li).onclick = async () => {
      if (!confirm(`Delete "${e.title}"? It disappears from the player page.`)) return;
      try { await api("DELETE", `/api/events/${e.id}`); toast("Deleted"); } catch (ex) { toast(ex.message, true); }
      showSuggestions();
    };
  });
  el.querySelectorAll("[data-sug]").forEach((li) => {
    const r = list.find((x) => x.id === Number(li.dataset.sug));
    const done = li.querySelector("[data-done]"), no = li.querySelector("[data-no]"), find = li.querySelector("[data-find]");
    const plan = li.querySelector("[data-plan]"), direct = li.querySelector("[data-add-direct]");
    li.querySelector("[data-reply]").onsubmit = async (ev) => {
      ev.preventDefault();
      const inp = ev.target.elements.body;
      try { await api("POST", `/api/suggestions/${r.id}/replies`, { body: inp.value }); toast(`Sent - ${r.player} gets an email if they added one`); showSuggestions(); }
      catch (ex) { toast(ex.message, true); }
    };
    if (plan) plan.onclick = () => {
      const reason = prompt(`Mark "${r.title}" as planned?\n\nOptional: when, or what happens next (everyone who asked sees it).`, "");
      if (reason !== null) decide(r.id, "planned", reason);
    };
    if (direct) direct.onclick = async () => {
      direct.disabled = true;
      try {
        const out = await api("POST", `/api/servers/${r.server_id}/pack/mods`, { project: r.project, source: "modrinth" });
        toast(`Added ${out.added.join(", ")}. Press Apply on ${r.server} to use it.`);
        decide(r.id, "done", "Added - it arrives with the next restart.");
      } catch (e) { toast(e.message, true); direct.disabled = false; }
    };
    if (done) done.onclick = () => {
      const reason = prompt(`Mark "${r.title}" as ${r.kind === "problem" ? "fixed" : "done"}?\n\nOptional: a short note ${r.player} will see (or leave it empty).`, "");
      if (reason !== null) decide(r.id, "done", reason);
    };
    if (no) no.onclick = () => {
      const reason = prompt(`Decline "${r.title}"?\n\nOptional: why - ${r.player} will see it (or leave it empty).`, "");
      if (reason !== null) decide(r.id, "declined", reason);
    };
    if (find) find.onclick = async () => {
      const box = li.querySelector(".sug-hits"); box.hidden = false; box.innerHTML = `<p class="muted small">Searching Modrinth for ${esc(r.title)}…</p>`;
      let hits;
      try { hits = await api("GET", `/api/servers/${r.server_id}/pack/search?q=${encodeURIComponent(r.title)}&source=modrinth`); }
      catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
      box.innerHTML = `<p class="muted small">Only mods that run on this server's Minecraft version and loader are listed.</p><ul class="mod-hits">${hits.map((h) =>
        `<li><b>${esc(h.title)}</b> <span class="muted small">${esc(h.summary)}</span> <button class="small primary" data-add="${esc(h.id)}" ${h.added ? "disabled" : ""}>${h.added ? "In the pack" : "Add to pack"}</button></li>`).join("")
        || `<li class="muted">Nothing on Modrinth fits this server. Try the server's Modpack tab to search CurseForge.</li>`}</ul>`;
      box.querySelectorAll("[data-add]").forEach((b) => (b.onclick = async () => {
        b.disabled = true;
        try {
          const out = await api("POST", `/api/servers/${r.server_id}/pack/mods`, { project: b.dataset.add, source: "modrinth" });
          toast(`Added ${out.added.join(", ")}. Press Apply on ${r.server} to use it.`);
          decide(r.id, "done", "Added - it arrives with the next restart.");
        } catch (e) { toast(e.message, true); b.disabled = false; }
      }));
    };
  });
}

const PLAYER_FILTERS = [
  ["all", "All", () => true],
  ["playing", "Playing now", (p) => p.online_on.length > 0],
  ["setup", "Not set up", (p) => !p.has_account && !p.disabled],
  ["noemail", "No email", (p) => !p.email && !p.disabled],
  ["off", "Switched off", (p) => p.disabled],
];

async function showPlayers() {
  S.current=null; S.view="people"; NAV.sync();
  $('#server-list').querySelectorAll('button').forEach(b=>b.classList.remove('active'));
  $('#all-btn').classList.remove('active');$('#overview-btn').classList.remove('active');$('#sugg-btn').classList.remove('active');$('#players-btn').classList.add('active');$('#empty').hidden=true;
  const el=$('#detail');el.hidden=false;el.dataset.ready='';
  let players;
  try{players=await api('GET','/api/players');}catch(e){toast(e.message,true);return;}
  if(S.current || !$('#players-btn').classList.contains('active'))return;
  el.innerHTML=`<div class="hero au-page-hero"><div class="hero-left"><span class="tile t-quilt big">${icon('users')}</span><div><h1>Players</h1><div class="muted">One place for access, Admin and player accounts.</div></div></div><div class="actions"><a class="btnlink" href="${esc(S.me.public_url ? S.me.public_url+'/play':'/play')}" target="_blank" rel="noopener">Player page</a><button class="primary" id="add-player">${icon('plus')}Add player</button></div></div><div id="pl"></div>`;
  $('#add-player').onclick=()=>playerDialog(null);
  $('#pl').innerHTML=`<div id="players-access-ui"></div>`;
  AccessUI.mount($('#players-access-ui'),{players,servers:S.servers,reload:async()=>({players:await api('GET','/api/players')}),openPerson:openPlayer,addPerson:()=>playerDialog(null)});
}

// ---- dialogs --------------------------------------------------------------------
const dlg = $("#dialog");

// ---- what's new ------------------------------------------------------------------
// Which release this browser last saw is a per-device nicety, so storage may fail.
const NEWS_KEY = "mudhut-news-seen";
function newsSeen() { try { return localStorage.getItem(NEWS_KEY); } catch { return null; } }
function markNewsSeen() { try { localStorage.setItem(NEWS_KEY, CHANGELOG[0].version); } catch { /* private mode */ } }

function renderNewsButton(firstLoad = false) {
  const btn = $("#news-btn");
  const seen = newsSeen();
  const fresh = seen !== CHANGELOG[0].version;
  btn.innerHTML = `${icon("info")}<span class="label">What's new</span>${fresh ? `<span class="new-dot" aria-label="new"></span>` : ""}`;
  btn.onclick = openNews;
  // Pop up once after an update - not on a brand-new install, where everything is new.
  if (firstLoad && fresh && seen && !dlg.open) openNews();
  else if (firstLoad && !seen) markNewsSeen();
}

function openNews() {
  const seen = newsSeen();
  const label = { new: "New", fix: "Fixed" };
  dlg.innerHTML = `<div class="news">
    <h2>${icon("info")}What's new in Mudhut</h2>
    <p class="muted small">You're on version ${esc(S.me.version)}.</p>
    ${CHANGELOG.map((r, i) => `<section class="${seen && i === 0 && seen !== r.version ? "latest" : ""}">
      <h3>${esc(r.title)} <span class="tag">${esc(r.version)}</span> <span class="muted small">${new Date(r.date + "T12:00").toLocaleDateString()}</span></h3>
      <ul>${r.items.map(([kind, html]) => `<li><span class="tag ${kind === "fix" ? "" : "keep"}">${label[kind]}</span><span>${html}</span></li>`).join("")}</ul>
    </section>`).join("")}
    <div class="dialog-actions"><button class="primary" id="news-close">Got it</button></div></div>`;
  $("#news-close").onclick = () => dlg.close();
  markNewsSeen();
  renderNewsButton();
  dlg.showModal();
  dlg.scrollTop = 0;     // showModal focuses the last button ("Got it"), which scrolled the list to the bottom
}

// The message players see at the top of their page.
async function noticeSettings() {
  const form = $("#notice-form"), err = $("[data-error]", form);
  try { form.elements.text.value = (await api("GET", "/api/play-notice")).text; } catch (e) { err.textContent = e.message; }
  const save = async (text) => {
    err.textContent = "";
    try { const r = await api("PUT", "/api/play-notice", { text }); form.elements.text.value = r.text; toast(r.text ? "Message saved" : "Message cleared"); }
    catch (e) { err.textContent = e.message; }
  };
  form.onsubmit = (e) => { e.preventDefault(); save(form.elements.text.value); };
  $("#notice-clear").onclick = () => save("");
}

// Mudhut settings: a page with a menu of sections instead of one long pop-up. Each section loads only when opened,
// and each saves on its own. Moderators see just their own account (and the player message, if they may change it).
const SETTINGS_SECTIONS = [
  ["general", "General", "gear", "Domain, time zone, player page address", true],
  ["staff", "Admins & moderators", "users", "Who can use this page, and what they can do", true],
  ["security", "Sign-in & security", "shield", "Your password, two-factor, Authelia", false],
  ["alerts", "Alerts & notifications", "mail", "Email, phone and browser alerts", false],
  ["players", "Player page", "info", "A message at the top of the player page", false],
  ["updates", "Updates", "download", "Mudhut's version and how to update", true],
];
const settingsSections = () => SETTINGS_SECTIONS.filter(([k, , , , adminOnly]) =>
  !isMod() || (!adminOnly && (k !== "players" || can("players"))));

function openSettingsDialog(section) {
  const secs = settingsSections();
  const want = secs.find(([k]) => k === section) ? section : (S.settingsSection && secs.find(([k]) => k === S.settingsSection) ? S.settingsSection : secs[0][0]);
  if (dlg.open) dlg.close();
  S.current = null; S.view = "settings"; S.settingsSection = want; NAV.sync();
  $("#server-list").querySelectorAll("button").forEach((b) => b.classList.remove("active"));
  ["#all-btn", "#sugg-btn", "#overview-btn", "#players-btn"].forEach((id) => $(id)?.classList.remove("active"));
  $("#empty").hidden = true;
  const el = $("#detail");
  el.hidden = false; el.dataset.ready = "";
  el.innerHTML = `<div id="settings-pg">
    <div class="page-head"><div><h1>${isMod() ? "Your account" : "Mudhut settings"}</h1>
      <p>${isMod() ? `Signed in as <b>${esc(S.me.user)}</b>, a moderator.` : "Settings for Mudhut itself. Each server has its own Settings tab."}</p></div></div>
    <div class="set-layout">
      <nav class="set-nav" aria-label="Settings sections">${secs.map(([k, label, ic, sub]) => `<button type="button" data-sec="${k}" class="${k === want ? "active" : ""}"
        ${k === want ? 'aria-current="page"' : ""}>${icon(ic)}<span><b>${esc(label)}</b><small>${esc(sub)}</small></span></button>`).join("")}</nav>
      <div class="set-panel" id="set-panel"></div>
    </div></div>`;
  el.querySelectorAll("[data-sec]").forEach((b) => (b.onclick = () => openSettingsDialog(b.dataset.sec)));
  settingsPanel(want);
  window.scrollTo({ top: 0 });
}

function settingsPanel(k) {
  const box = $("#set-panel");
  const card = (id, title, sub, body) => `<section class="card set-card" id="${id}"><h2>${title} <span class="muted small" id="${id}-state"></span></h2>
    ${sub ? `<p class="muted small">${sub}</p>` : ""}${body}</section>`;
  const loading = (id) => `<div id="${id}"><p class="muted">Loading…</p></div>`;
  if (k === "general") {
    box.innerHTML = card("general", "General", "", `<form id="domain-form">
      <label>Domain for server addresses <input name="domain" value="${esc(S.me.domain || "")}" placeholder="mc.example.com" required>
        <small>Each server becomes <code>&lt;name&gt;.&lt;domain&gt;</code>, e.g. <code>survival.${esc(S.me.domain || "mc.example.com")}</code>. Point a wildcard DNS record (<code>*.${esc(S.me.domain || "mc.example.com")}</code>) at this host. Players use the normal Minecraft port.</small></label>
      <label>Time zone <select name="timezone">${tzOptions(S.me.timezone || BROWSER_TZ)}</select>
        <small>${S.me.timezone ? "For timed tasks, report emails and the times on this page." :
          `Not chosen yet - Mudhut is using <b>${esc(S.me.timezone_now)}</b>. Save to use the one picked here.`}</small></label>
      <label>Player page address <input name="public_url" value="${esc(S.me.public_url || "")}" placeholder="https://play.example.com">
        <small>Where your players reach Mudhut from outside your home. Invite and password links use it. Blank = the address you're using now.</small></label>
      <label>CurseForge API key <input name="cf_api_key" type="password" autocomplete="off" placeholder="${S.me.has_cf_key ? "Saved - leave blank to keep it" : "Optional"}">
        <small>Needed to search and install CurseForge packs. Free from <a href="https://console.curseforge.com/" target="_blank" rel="noopener">console.curseforge.com</a>.</small></label>
      <div class="dialog-actions"><button class="primary" type="submit">${icon("check")}Save</button></div></form>`)
      + card("gs-pref", "Getting started checklist", "The list of setup steps on the Overview page.",
        `<label class="check"><input type="checkbox" id="gs-show"><span><b>Show it on the Overview page</b></span></label>`);
    $("#domain-form").onsubmit = async (e) => {
      e.preventDefault();
      const f = e.target.elements, key = f.cf_api_key.value.trim();
      try {
        const r = await api("PUT", "/api/meta", { domain: f.domain.value, public_url: f.public_url.value, timezone: f.timezone.value,
                                                  ...(key ? { cf_api_key: key } : {}) });
        toast(r.note); await boot(); openSettingsDialog("general");
      } catch (ex) { toast(ex.message, true); }
    };
    api("GET", "/api/getting-started").then((g) => {
      const cb = $("#gs-show"); if (!cb) return;
      cb.checked = !g.hidden;
      cb.onchange = async () => {
        try { await api("PUT", "/api/getting-started", { hidden: !cb.checked }); S.gsLast = null; toast(cb.checked ? "Shown on the Overview page" : "Hidden"); }
        catch (ex) { toast(ex.message, true); cb.checked = !cb.checked; }
      };
    }).catch(() => {});
  } else if (k === "staff") {
    box.innerHTML = card("admins", "Admins & moderators", "", loading("admins-body"));
    adminSettings();
  } else if (k === "security") {
    box.innerHTML = card("pw", "Your password", `Signed in as <b>${esc(S.me.user)}</b>.`, `<form id="admin-pw-form">
        <label>Current password <input name="current" type="password" autocomplete="current-password" required></label>
        <label>New password <input name="new" type="password" autocomplete="new-password" required minlength="10"><small>At least 10 characters. Other devices are signed out.</small></label>
        <label>New password again <input name="new2" type="password" autocomplete="new-password" required minlength="10"></label>
        <p class="error" data-error></p>
        <div class="dialog-actions"><button class="primary" type="submit">Change password</button></div></form>
        <p class="muted small">Forgotten it? From the installation folder on the host: <code>docker compose exec mudhut python -m mudhut reset-password</code></p>`)
      + card("twofa", "Two-factor sign-in", "A code from an authenticator app on your phone, as well as your password.", loading("twofa-body"))
      + (isMod() ? "" : card("proxy", "Sign in through Authelia or another proxy", "", loading("proxy-body")));
    $("#admin-pw-form").onsubmit = async (e) => {
      e.preventDefault();
      const f = e.target.elements, err = $("[data-error]", e.target);
      if (f.new.value !== f.new2.value) { err.textContent = "The new passwords don't match"; return; }
      try { await api("POST", "/api/account/password", { current: f.current.value, new: f.new.value }); e.target.reset(); err.textContent = ""; toast("Password changed - other devices are signed out"); }
      catch (ex) { err.textContent = ex.message; }
    };
    twoFactorSettings();
    if (!isMod()) proxyAuthSettings();
  } else if (k === "alerts") {
    box.innerHTML = (isMod() ? "" : card("email", "Email and phone alerts", "Problems, failed backups and reports by email, ntfy or Discord - to everyone on the list.", loading("email-body")))
      + card("push", "Notifications on this device", "Pop-ups from this page in this browser, no app needed.", loading("push-body"));
    if (!isMod()) emailSettings();
    pushSettings();
  } else if (k === "players") {
    box.innerHTML = card("notice", "Message for players", "Shown at the top of the player page, e.g. planned downtime.", `<form id="notice-form">
        <label>Message <textarea name="text" rows="3" maxlength="280" placeholder="e.g. Foundry restarts Sunday at 4am for an update."></textarea>
          <small>Up to 280 characters. Leave it empty to show nothing.</small></label>
        <p class="error" data-error></p>
        <div class="dialog-actions"><button type="button" id="notice-clear">Clear it</button><button class="primary" type="submit">Save message</button></div></form>`);
    noticeSettings();
  } else if (k === "updates") {
    box.innerHTML = card("update", "Updates", "", loading("update-body"));
    updateSettings();
  }
}

// ---- browser notifications ------------------------------------------------------------
const b64ToBytes = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(s.length / 4) * 4, "=")), (c) => c.charCodeAt(0));

async function pushSettings() {
  const box = $("#push-body");
  const supported = window.isSecureContext && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  if (!supported) {
    const why = !window.isSecureContext
      ? `Browsers only allow notifications on HTTPS pages, and you're on <code>${esc(location.origin)}</code>. Open Mudhut through your HTTPS address (the one your reverse proxy serves) and turn them on there.`
      : `This browser can't show notifications from a web page. On an iPhone or iPad, use <b>Share &rsaquo; Add to Home Screen</b> first, then open Mudhut from the Home Screen icon.`;
    box.innerHTML = `<p class="muted small">${why}</p>`;
    return;
  }
  let info;
  try { info = await api("GET", "/api/push"); } catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  const reg = await navigator.serviceWorker.getRegistration("/");
  const sub = reg ? await reg.pushManager.getSubscription() : null;
  const mine = sub && info.devices.find((d) => d.endpoint === sub.endpoint);
  $("#push-state").textContent = mine ? "on" : "off";
  const others = info.devices.filter((d) => !mine || d.endpoint !== mine.endpoint);
  box.innerHTML = `${mine ? `<p>Notifications are <b>on</b> for this device. Choose what it tells you about:</p>
      <div class="perms-list">${info.events.map((ev) => `<label class="check"><input type="checkbox" data-ev="${esc(ev.key)}" ${mine.events.includes(ev.key) ? "checked" : ""}>
        <span>${esc(ev.label)}</span></label>`).join("")}</div>
      <div class="dialog-actions" style="justify-content:flex-start"><button type="button" class="small" id="browser-push-test">Send a test</button>
        <button type="button" class="small ghost danger" id="browser-push-off">Turn off on this device</button></div>`
    : `<p class="muted small">Get a pop-up on this device when a server crashes, a backup fails, or someone asks to join, even when Mudhut isn't open.
        No app and no account: your browser's own notification service delivers it.</p>
       ${Notification.permission === "denied" ? `<p class="error small">Notifications are blocked for this site. Allow them in your browser's site settings, then try again.</p>` : ""}
       <button type="button" class="primary" id="browser-push-on">Turn on for this device</button>`}
    <p class="error" id="browser-push-error"></p>
    ${others.length ? `<h4>Other devices</h4><ul class="admin-list">${others.map((d) => `<li><span class="muted small">${esc((d.agent || "A browser").slice(0, 70))}</span>
      <button type="button" class="small ghost danger" data-drop="${esc(d.endpoint)}">Remove</button></li>`).join("")}</ul>` : ""}`;
  const fail = (m) => { $("#browser-push-error", box).textContent = m; };
  if ($("#browser-push-on", box)) $("#browser-push-on", box).onclick = async () => {
    try {
      const sw = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
      await navigator.serviceWorker.ready;
      if ((await Notification.requestPermission()) !== "granted") { fail("You didn't allow notifications, so there's nothing to turn on."); return; }
      const s = (await sw.pushManager.getSubscription()) || await sw.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(info.public_key) });
      const k = s.toJSON().keys;
      await api("POST", "/api/push/subscribe", { endpoint: s.endpoint, p256dh: k.p256dh, auth: k.auth });
      toast("Notifications are on for this device");
      pushSettings();
    } catch (e) { fail(e.message || String(e)); }
  };
  if ($("#browser-push-off", box)) $("#browser-push-off", box).onclick = async () => {
    try { await api("POST", "/api/push/unsubscribe", { endpoint: sub.endpoint }); await sub.unsubscribe(); toast("Notifications are off for this device"); pushSettings(); }
    catch (e) { fail(e.message); }
  };
  if ($("#browser-push-test", box)) $("#browser-push-test", box).onclick = async () => {
    try { await api("POST", "/api/push/test"); toast("Sent - it should pop up in a moment"); } catch (e) { fail(e.message); }
  };
  box.querySelectorAll("[data-ev]").forEach((i) => (i.onchange = async () => {
    const events = [...box.querySelectorAll("[data-ev]:checked")].map((x) => x.dataset.ev);
    try { await api("PUT", "/api/push/events", { endpoint: sub.endpoint, events }); } catch (e) { fail(e.message); }
  }));
  box.querySelectorAll("[data-drop]").forEach((b) => (b.onclick = async () => {
    try { await api("POST", "/api/push/unsubscribe", { endpoint: b.dataset.drop }); pushSettings(); } catch (e) { fail(e.message); }
  }));
}

// ---- new version notice -------------------------------------------------------------
function renderUpdateBanner(u) {
  const el = $("#update-banner");
  let dismissed = "";
  try { dismissed = localStorage.getItem("mudhut-update-dismissed") || ""; } catch { /* private mode */ }
  if (!u || u.version === dismissed) { el.hidden = true; return; }
  el.hidden = false;
  el.innerHTML = `<span>${icon("download")} <b>Mudhut ${esc(u.version)}</b> is out. <a href="#" id="update-how">How to update</a>
    · <a href="${esc(u.url)}" target="_blank" rel="noopener">What's new</a></span>
    <button type="button" class="ghost small" id="update-hide" aria-label="Hide this notice">${icon("x")}</button>`;
  $("#update-hide").onclick = () => {
    try { localStorage.setItem("mudhut-update-dismissed", u.version); } catch { /* private mode */ }
    el.hidden = true;
  };
  $("#update-how").onclick = (e) => { e.preventDefault(); openSettingsDialog("updates"); };
}

async function updateSettings() {
  const box = $("#update-body");
  let u;
  try { u = await api("GET", "/api/update-info"); } catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  $("#update-state").textContent = u.newer ? `${u.latest.version} available` : u.enabled && u.latest ? "up to date" : "";
  if (!u.configured) {
    box.innerHTML = `<p class="muted small">You're running Mudhut <b>${esc(u.current)}</b>. This install isn't set up to look for new versions.</p>`;
    return;
  }
  const cmd = (label, text) => `<div class="cmd"><span class="muted small">${label}</span>
    <div class="link-row"><input readonly value="${esc(text)}" aria-label="${esc(label)}"><button type="button" class="small" data-copy="${esc(text)}">${icon("copy")}Copy</button></div></div>`;
  box.innerHTML = `<p>You're running <b>${esc(u.current)}</b>${u.latest ? `; the newest release is <b>${esc(u.latest.version)}</b>` : ""}.
      ${u.newer ? `<b>An update is available.</b>` : u.latest ? "You're up to date." : ""}</p>
    ${u.checked_at ? `<p class="muted small">Last checked ${esc(agoAt(u.checked_at))}.${u.error ? ` <span class="error">${esc(u.error)}</span>` : ""}</p>` : ""}
    ${u.newer ? `<details open class="small"><summary>What's new in ${esc(u.latest.version)}</summary>
      <pre class="log update-notes" id="update-notes"></pre>
      <a href="${esc(u.latest.url)}" target="_blank" rel="noopener">Open the release page</a></details>` : ""}
    <div class="dialog-actions" style="justify-content:flex-start"><button type="button" class="small" id="update-check">${icon("restart")}Check now</button></div>
    <h4>How to update</h4>
    <p class="muted small">From the next verified release bundle on your Docker host, run its installer. It backs up Mudhut's database, keys, settings and stacks before changing the app image. Existing Compose is preserved. Keep world backups separately. The default installation directory is shown below; use your actual directory if different.</p>
    ${cmd("From the supplied release bundle", "sh install.sh update --directory /opt/mudhut")}
    ${cmd("If you build from source, back up app state first", "docker compose up -d --build --no-deps mudhut")}
    <label class="check"><input type="checkbox" id="update-on" ${u.enabled ? "checked" : ""}>
      <span><b>Look for new versions</b><small>Once or twice a day Mudhut asks GitHub (${esc(u.repo)}) for the newest release. Nothing about your install is sent.</small></span></label>`;
  if (u.newer) $("#update-notes").textContent = u.latest.notes || "(no notes)";      // text only: it comes from a web page
  box.querySelectorAll("[data-copy]").forEach((b) => (b.onclick = () => navigator.clipboard.writeText(b.dataset.copy).then(() => toast("Copied"))));
  $("#update-check").onclick = async () => {
    try { await api("POST", "/api/update-info/check"); const st = await api("GET", "/api/state"); renderUpdateBanner(st.update); updateSettings(); }
    catch (e) { toast(e.message, true); }
  };
  $("#update-on").onchange = async (e) => {
    try { await api("PUT", "/api/update-info", { enabled: e.target.checked }); const st = await api("GET", "/api/state"); renderUpdateBanner(st.update); updateSettings(); }
    catch (ex) { toast(ex.message, true); }
  };
}

// ---- sign-in through a reverse proxy ------------------------------------------------
async function proxyAuthSettings() {
  const box = $("#proxy-body");
  let p;
  try { p = await api("GET", "/api/proxy-auth"); } catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  $("#proxy-state").textContent = p.enabled ? "on" : "off";
  box.innerHTML = `<p class="muted small">If Authelia, Authentik or similar already signs people in before they reach this page, Mudhut can trust the
      username it passes on instead of asking again. The username must match an existing admin here; nothing is created automatically.
      Mudhut's own password and two-factor are skipped for those requests, so only turn this on if people can't reach Mudhut without going through the proxy.</p>
    <form id="proxy-form">
      <label>Proxy address(es) to trust <input name="trusted" value="${esc(p.trusted)}" placeholder="e.g. 192.168.1.20" autocomplete="off">
        <small>Comma-separated. Use just the proxy's own address: anyone connecting from a trusted address can sign in as any admin.
          ${p.your_address ? `This page reached Mudhut from <code>${esc(p.your_address)}</code>${p.header_seen ? ` carrying <code>${esc(p.header)}: ${esc(p.header_seen)}</code>` : " with no sign-in header"}. Open Settings through your proxy to see its address here.` : ""}</small></label>
      <label>Header that holds the username <input name="header" value="${esc(p.header)}" autocomplete="off"><small>Authelia sends <code>Remote-User</code>. The proxy must set this header itself, replacing anything the visitor sends.</small></label>
      <label class="check"><input type="checkbox" name="enabled" ${p.enabled ? "checked" : ""}> Trust the proxy</label>
      <p class="error" data-error></p>
      <div class="dialog-actions"><button class="primary" type="submit">Save</button></div></form>`;
  $("#proxy-form").onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target.elements;
    try {
      await api("PUT", "/api/proxy-auth", { enabled: f.enabled.checked, trusted: f.trusted.value, header: f.header.value });
      toast(f.enabled.checked ? "Proxy sign-in is on" : "Proxy sign-in is off");
      proxyAuthSettings();
    } catch (ex) { $("[data-error]", e.target).textContent = ex.message; }
  };
}

// ---- two-factor sign-in -----------------------------------------------------------
async function twoFactorSettings() {
  const box = $("#twofa-body");
  let on;
  try { on = (await api("GET", "/api/state")).two_factor; }
  catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  $("#twofa-state").textContent = on ? "on" : "off";
  if (on) {
    box.innerHTML = `<p class="muted small">Signing in needs a code from your authenticator app as well as your password.</p>
      <form id="twofa-off"><label>Password <input name="password" type="password" autocomplete="current-password" required></label>
        <label>Current code or a recovery code <input name="code" inputmode="numeric" autocomplete="one-time-code" required></label>
        <p class="error" data-error></p>
        <div class="dialog-actions"><button class="danger" type="submit">Turn off</button></div></form>`;
    $("#twofa-off").onsubmit = async (e) => {
      e.preventDefault();
      const f = e.target.elements;
      try { await api("POST", "/api/account/2fa/disable", { password: f.password.value, code: f.code.value }); toast("Two-factor sign-in is off"); twoFactorSettings(); }
      catch (ex) { $("[data-error]", e.target).textContent = ex.message; }
    };
    return;
  }
  box.innerHTML = `<p class="muted small">Adds a 6-digit code from an app (Google Authenticator, Aegis, 1Password, Authy…) to signing in. This page can control Docker on the host, so it's worth it.</p>
    <button type="button" class="primary" id="twofa-start">Set up</button>`;
  $("#twofa-start").onclick = async () => {
    let s;
    try { s = await api("POST", "/api/account/2fa/start"); } catch (ex) { toast(ex.message, true); return; }
    box.innerHTML = `<ol class="small">
        <li>In your authenticator app, add an account and <b>scan this code</b>:
          <div class="qr" role="img" aria-label="QR code for your authenticator app">${s.qr_svg}</div></li>
        <li>Can't scan? Choose <b>enter a key</b> (time-based) instead: <code id="twofa-key">${esc(s.secret.replace(/(.{4})/g, "$1 ").trim())}</code>
          <button type="button" class="small" id="twofa-copy">${icon("copy")}Copy</button></li>
        <li>Type the 6-digit code the app shows:</li></ol>
      <form id="twofa-on"><label>Code <input name="code" inputmode="numeric" autocomplete="one-time-code" required maxlength="12"></label>
        <p class="error" data-error></p>
        <div class="dialog-actions"><button class="primary" type="submit">Turn on</button></div></form>
      <details class="small"><summary>Link for apps that open it directly</summary><input readonly value="${esc(s.uri)}" aria-label="otpauth link"></details>`;
    $("#twofa-copy").onclick = () => navigator.clipboard.writeText(s.secret).then(() => toast("Key copied"));
    $("#twofa-on").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const r = await api("POST", "/api/account/2fa/enable", { code: e.target.elements.code.value });
        box.innerHTML = `<div class="callout"><p><b>Two-factor sign-in is on.</b> Save these recovery codes somewhere safe, such as a password manager.
          Each works once if you lose your phone. <b>They won't be shown again.</b></p>
          <pre id="twofa-codes">${r.recovery_codes.map(esc).join("\n")}</pre>
          <button type="button" class="small" id="twofa-copy-codes">${icon("copy")}Copy codes</button></div>`;
        $("#twofa-copy-codes").onclick = () => navigator.clipboard.writeText(r.recovery_codes.join("\n")).then(() => toast("Codes copied"));
        $("#twofa-state").textContent = "on";
      } catch (ex) { $("[data-error]", e.target).textContent = ex.message; }
    };
  };
}

// ---- admins -----------------------------------------------------------------------

const STAFF = { perms: [], presets: {}, byKey: {} };      // the permission catalogue, fetched once from the server

// Role, which servers, what they may do, and a RAM cap. "Allow all servers" covers servers added later too.
// Returns a function that reads the choice.
function accessPicker(box, cur) {
  let all = !!cur.all_servers;
  const have = new Set(cur.role === "moderator" && cur.perms?.length ? cur.perms : STAFF.presets.basic || []);
  box.innerHTML = `<div class="access-pick">
    <label>Role <select name="role"><option value="moderator" ${cur.role === "moderator" ? "selected" : ""}>Moderator</option>
      <option value="admin" ${cur.role === "admin" ? "selected" : ""}>Admin</option></select></label>
    <p class="muted small role-note"></p>
    <div class="servers-pick">
      <div class="servers-head"><b class="small">Servers they can use</b>
        <button type="button" class="small ghost" data-all aria-pressed="${all}">Allow all servers</button></div>
      <div class="servers-list">${S.servers.map((sv) => `<label class="check"><input type="checkbox" value="${esc(sv.id)}" ${cur.servers?.includes(sv.id) ? "checked" : ""}>
        <span>${esc(sv.name)}</span></label>`).join("") || `<span class="muted small">No servers yet.</span>`}</div></div>
    <div class="perms-pick">
      <div class="servers-head"><b class="small">What they can do</b>
        <span><button type="button" class="small ghost" data-preset="basic">Basic</button>
          <button type="button" class="small ghost" data-preset="trusted">Trusted</button></span></div>
      <div class="perms-list">${STAFF.perms.map((p) => `<label class="check ${p.key === "advanced" ? "perm-risky" : ""}">
        <input type="checkbox" data-perm="${esc(p.key)}" ${have.has(p.key) ? "checked" : ""}>
        <span><b>${esc(p.label)}</b><small>${esc(p.help)}</small></span></label>`).join("")}</div>
      <label class="ram-cap">Most RAM they can give a server (GB)
        <input type="number" name="max_memory_gb" min="0" max="512" step="0.5" value="${cur.max_memory_gb || ""}" placeholder="No limit">
        <small>Leave empty for no limit. They can still lower it, and keep a value already above the cap.</small></label></div></div>`;
  const role = $("[name=role]", box), btn = $("[data-all]", box), list = $(".servers-list", box);
  const refresh = () => {
    const mod = role.value === "moderator";
    $(".servers-pick", box).hidden = !mod;
    $(".perms-pick", box).hidden = !mod;
    $(".role-note", box).textContent = mod
      ? "Sees only the servers you tick and can do only what's ticked below. Whatever you tick, they can never add or remove servers, manage admins, or change Mudhut's own settings. Settings changes are kept in History with their name."
      : "Can do everything, including adding and removing admins.";
    btn.setAttribute("aria-pressed", all);
    btn.classList.toggle("primary", all);
    btn.textContent = all ? "All servers (including new ones)" : "Allow all servers";
    list.querySelectorAll("input").forEach((i) => (i.disabled = all));
  };
  btn.onclick = () => { all = !all; refresh(); };
  box.querySelectorAll("[data-preset]").forEach((b) => (b.onclick = () => {
    const set = new Set(STAFF.presets[b.dataset.preset]);
    box.querySelectorAll("[data-perm]").forEach((i) => (i.checked = set.has(i.dataset.perm)));
  }));
  role.onchange = refresh;
  refresh();
  return () => ({ role: role.value, all_servers: role.value === "moderator" && all,
                  servers: role.value === "moderator" && !all ? [...list.querySelectorAll("input:checked")].map((i) => i.value) : [],
                  perms: role.value === "moderator" ? [...box.querySelectorAll("[data-perm]:checked")].map((i) => i.dataset.perm) : [],
                  max_memory_gb: Number($("[name=max_memory_gb]", box).value) || 0 });
}

async function adminSettings() {
  const box = $("#admins-body");
  let admins;
  try {
    admins = await api("GET", "/api/admins");
    if (!STAFF.perms.length) {
      const c = await api("GET", "/api/staff/permissions");
      STAFF.perms = c.perms; STAFF.presets = c.presets; STAFF.byKey = Object.fromEntries(c.perms.map((p) => [p.key, p]));
    }
  } catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  const seen = (a) => !a.has_password ? (a.link_open ? "Invited - hasn't picked a password yet" : "Invite link expired")
    : a.last_login ? `Last signed in ${esc(agoAt(a.last_login))}` : "Hasn't signed in yet";
  box.innerHTML = `<p class="muted small"><b>Admins</b> can do everything, including adding and removing admins - only make someone an admin if you'd trust them with this host.
      <b>Moderators</b> only see the servers you give them and can only do what you tick.</p>
    <ul class="admin-list">${admins.map((a) => `<li>
      <span class="admin-who"><b>${esc(a.username)}${a.you ? ` <span class="tag keep">you</span>` : ""} <span class="tag ${a.role === "admin" ? "keep" : ""}">${a.role === "admin" ? "Admin" : "Moderator"}</span></b>
        <span class="muted small">${seen(a)}${a.added_by ? ` · added by ${esc(a.added_by)}` : ""}${a.two_factor ? " · two-factor on" : ""}</span>
        ${a.role === "moderator" ? `<span class="muted small">Moderator: ${a.all_servers ? "all servers" : a.servers.map((id) => esc(serverName(id))).join(", ") || "no servers"}
          · ${a.perms.length} of ${Object.keys(STAFF.byKey).length} permissions${a.max_memory_gb ? ` · RAM up to ${a.max_memory_gb} GB` : ""}</span>` : ""}</span>
      <span class="admin-btns">
        ${a.you ? "" : `<button type="button" class="small ghost" data-access="${esc(a.username)}">Change access</button>`}
        <button type="button" class="small" data-link="${esc(a.username)}">${a.has_password ? "Reset link" : "New invite link"}</button>
        <button type="button" class="small ghost" data-out="${esc(a.username)}" title="Sign out on every device">Sign out everywhere</button>
        ${a.two_factor && !a.you ? `<button type="button" class="small ghost" data-2fa="${esc(a.username)}" title="For an admin who lost their phone and recovery codes">Reset two-factor</button>` : ""}
        ${a.you ? "" : `<button type="button" class="small ghost danger" data-del="${esc(a.username)}" aria-label="Remove ${esc(a.username)}">${icon("trash")}</button>`}
      </span></li>`).join("")}</ul>
    <div id="admin-link"></div>
    <button type="button" class="primary" id="admin-add-open">${icon("plus")}Add someone</button>
    <form id="admin-add" class="admin-add" hidden>
      <h3>Add someone</h3>
      <div id="admin-pick">
        <label>Find one of your players <input type="search" id="admin-search" placeholder="Name or Minecraft name" autocomplete="off"></label>
        <ul class="pick-list" id="admin-results"></ul>
        <button type="button" class="small ghost" id="admin-typed">Someone who isn't one of your players</button>
      </div>
      <div id="admin-chosen" hidden>
        <p class="pick-chosen"><span id="admin-chosen-who"></span> <button type="button" class="small ghost" id="admin-repick">Change</button></p>
        <label>Username they'll sign in with <input name="username" required minlength="2" maxlength="64" pattern="[A-Za-z0-9._\\-]+" autocomplete="off">
          <small>Letters, numbers, dots, dashes and underscores. They pick their own password from the invite link.</small></label>
        <div id="admin-add-access"></div>
        <div class="dialog-actions"><button type="button" id="admin-add-cancel">Cancel</button><button class="primary" type="submit">${icon("plus")}Add and make an invite link</button></div>
      </div>
    </form>`;
  const showLink = (r, name, reset) => {
    const url = `${location.origin}${r.link_path}`;
    $("#admin-link").innerHTML = `<div class="callout"><p class="small" style="margin:0 0 6px">${reset ? "Password link" : "Invite link"} for <b>${esc(name)}</b>.
      Send it to them yourself. It works once, for ${r.days} days, and opens this admin page, so they need to reach it the way you do.</p>
      <div class="link-row"><input readonly value="${esc(url)}" aria-label="Link"><button type="button" class="small" id="admin-copy">${icon("copy")}Copy</button></div></div>`;
    $("#admin-copy").onclick = () => navigator.clipboard.writeText(url).then(() => toast("Link copied"));
  };
  const addAccess = accessPicker($("#admin-add-access"), { role: "moderator", all_servers: false, servers: [] });
  const form = $("#admin-add"), staffNames = new Set(admins.map((a) => a.username.toLowerCase()));
  const loginOf = (pl) => (pl.username || pl.mc_name || pl.name || "").replace(/[^A-Za-z0-9._-]/g, "").slice(0, 64);
  let players = null;
  const choose = (who, login) => {
    $("#admin-pick").hidden = true; $("#admin-chosen").hidden = false;
    $("#admin-chosen-who").innerHTML = who;
    form.elements.username.value = login;
    (login ? $("[name=role]", form) : form.elements.username).focus();
  };
  const results = () => {
    const q = $("#admin-search").value.trim().toLowerCase(), list = $("#admin-results");
    if (!players) { list.innerHTML = `<li class="muted small">Loading your players…</li>`; return; }
    if (!players.length) { list.innerHTML = `<li class="muted small">No players yet - use the button below to type a name.</li>`; return; }
    const hits = players.filter((pl) => !q || [pl.name, pl.mc_name, pl.username].some((v) => (v || "").toLowerCase().includes(q))).slice(0, 8);
    list.innerHTML = hits.map((pl) => {
      const login = loginOf(pl), already = staffNames.has(login.toLowerCase());
      return `<li><button type="button" data-pick="${pl.id}" ${already ? "disabled" : ""}>
        <b>${esc(pl.name)}</b><span class="muted small">${pl.mc_name ? `in game: ${esc(pl.mc_name)}` : "no Minecraft name yet"}${already ? " · already on this page" : ""}</span></button></li>`;
    }).join("") || `<li class="muted small">No player matches "${esc(q)}".</li>`;
    list.querySelectorAll("[data-pick]").forEach((b) => (b.onclick = () => {
      const pl = players.find((x) => String(x.id) === b.dataset.pick);
      choose(`Adding <b>${esc(pl.name)}</b>${pl.mc_name ? ` <span class="muted small">(${esc(pl.mc_name)})</span>` : ""}`, loginOf(pl));
    }));
  };
  const reset = () => { $("#admin-pick").hidden = false; $("#admin-chosen").hidden = true; $("#admin-search").value = ""; results(); };
  $("#admin-add-open").onclick = async () => {
    form.hidden = false; $("#admin-add-open").hidden = true; reset(); $("#admin-search").focus();
    if (!players) {
      try { const r = await api("GET", "/api/players"); players = Array.isArray(r) ? r : r.players || []; } catch { players = []; }
      players = players.filter((pl) => !pl.revoked);
      results();
    }
  };
  $("#admin-search").oninput = results;
  $("#admin-typed").onclick = () => choose("Adding someone new", "");
  $("#admin-repick").onclick = reset;
  $("#admin-add-cancel").onclick = () => { form.hidden = true; $("#admin-add-open").hidden = false; };
  $("#admin-add").onsubmit = async (e) => {
    e.preventDefault();
    const name = e.target.elements.username.value.trim();
    try { const r = await api("POST", "/api/admins", { username: name, ...addAccess() }); await adminSettings(); showLink(r, name, false); }
    catch (ex) { toast(ex.message, true); }
  };
  box.querySelectorAll("[data-access]").forEach((b) => (b.onclick = () => {
    const a = admins.find((x) => x.username === b.dataset.access);
    const li = b.closest("li");
    let panel = li.querySelector(".access-panel");
    if (panel) { panel.remove(); return; }
    panel = document.createElement("div");
    panel.className = "access-panel";
    li.append(panel);
    const read = accessPicker(panel, a);
    const save = document.createElement("button");
    save.type = "button"; save.className = "primary small"; save.textContent = "Save access";
    save.onclick = async () => {
      try { await api("PUT", `/api/admins/${encodeURIComponent(a.username)}/access`, read()); toast(`${a.username}'s access updated`); adminSettings(); }
      catch (ex) { toast(ex.message, true); }
    };
    panel.append(save);
  }));
  box.querySelectorAll("[data-link]").forEach((b) => (b.onclick = async () => {
    const a = admins.find((x) => x.username === b.dataset.link);
    if (a.link_open && !confirm(`Make a new link for ${a.username}? The one made before stops working.`)) return;
    try { const r = await api("POST", `/api/admins/${encodeURIComponent(a.username)}/link`); await adminSettings(); showLink(r, a.username, a.has_password); }
    catch (ex) { toast(ex.message, true); }
  }));
  box.querySelectorAll("[data-out]").forEach((b) => (b.onclick = async () => {
    try { await api("POST", `/api/admins/${encodeURIComponent(b.dataset.out)}/sign-out`); toast(`${b.dataset.out} is signed out on every device`); }
    catch (ex) { toast(ex.message, true); }
  }));
  box.querySelectorAll("[data-2fa]").forEach((b) => (b.onclick = async () => {
    if (!confirm(`Turn off two-factor sign-in for ${b.dataset["2fa"]}? They're signed out everywhere and can set it up again.`)) return;
    try { await api("POST", `/api/admins/${encodeURIComponent(b.dataset["2fa"])}/2fa-reset`); toast("Two-factor reset"); adminSettings(); }
    catch (ex) { toast(ex.message, true); }
  }));
  box.querySelectorAll("[data-del]").forEach((b) => (b.onclick = async () => {
    if (!confirm(`Remove ${b.dataset.del} as an admin? They're signed out at once.`)) return;
    try { await api("DELETE", `/api/admins/${encodeURIComponent(b.dataset.del)}`); toast(`${b.dataset.del} removed`); adminSettings(); }
    catch (ex) { toast(ex.message, true); }
  }));
}

const PUSH_FORMATS = [["ntfy", "ntfy (or any plain-text address)"], ["discord", "Discord webhook"], ["json", "JSON (title, message, level)"]];
async function emailSettings() {
  const box = $("#email-body");
  let n;
  try { n = await api("GET", "/api/notify"); } catch (e) { box.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  const hours = Array.from({ length: 24 }, (_, h) => `<option value="${h}" ${h === n.report_hour ? "selected" : ""}>${String(h).padStart(2, "0")}:00</option>`).join("");
  box.innerHTML = `<form id="email-form">
    <p class="muted small">Any SMTP server works: your own mail server, a Gmail app password, Brevo…</p>
    <div class="form-grid">
      <label>SMTP server <input name="smtp_host" value="${esc(n.smtp_host)}" placeholder="smtp.example.com"></label>
      <label>Port <input name="smtp_port" type="number" min="1" max="65535" value="${esc(n.smtp_port)}"></label>
      <label>Security <select name="smtp_security">${[["starttls", "STARTTLS (587)"], ["ssl", "SSL/TLS (465)"], ["none", "None (LAN relay only)"]]
        .map(([v, l]) => `<option value="${v}" ${v === n.smtp_security ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label>Username <input name="smtp_username" value="${esc(n.smtp_username)}" autocomplete="off"></label>
      <label>Password <input name="smtp_password" type="password" autocomplete="new-password" placeholder="${n.has_password ? "Saved - leave blank to keep it" : ""}"></label>
      <label>From <input name="smtp_from" value="${esc(n.smtp_from)}" placeholder="Mudhut &lt;mudhut@example.com&gt;"></label>
    </div>
    <label>Send to <input name="email_to" value="${esc(n.email_to)}" placeholder="you@example.com, friend@example.com"><small>Comma-separated.</small></label>
    <label class="check"><input type="checkbox" name="alerts" ${n.alerts ? "checked" : ""}>
      <span><b>Alert me straight away</b><small>Crashes, out-of-memory, freezes, wrong Java, missing mods, unexpected stops. At most one email per server per problem every 6 hours.</small></span></label>
    <label class="check"><input type="checkbox" name="access_emails" ${n.access_emails ? "checked" : ""}>
      <span><b>Email me about players</b><small>When a player adds or changes their Minecraft name.</small></span></label>
    <fieldset class="phone-alerts"><legend>Phone alerts <span class="muted small">(optional)</span></legend>
      <p class="muted small">Send the same alerts to your phone, as well as or instead of email. Works with ntfy (<code>https://ntfy.sh/your-topic</code>), a Discord channel webhook, or any address that accepts JSON.</p>
      <div class="form-grid">
        <label>Where <select name="push_format">${PUSH_FORMATS.map(([v, l]) => `<option value="${v}" ${v === n.push_format ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label>Address <input name="push_url" type="password" autocomplete="off" spellcheck="false" placeholder="${n.has_push ? `Saved for ${esc(n.push_host)} - leave blank to keep it` : "https://ntfy.sh/your-topic"}"><small>The address is kept secret: only its host is shown here.</small></label>
      </div>
      <div class="dialog-actions" style="justify-content:flex-start">
        <button type="button" id="push-test" ${n.has_push ? "" : "disabled"}>Send phone test</button>
        <button type="button" class="ghost danger" id="push-off" ${n.has_push ? "" : "hidden"}>Switch phone alerts off</button></div>
    </fieldset>
    <fieldset class="phone-alerts"><legend>Player activity <span class="muted small">(optional)</span></legend>
      <p class="muted small">Post "Josh joined Survival" and "Josh left Survival (played 25 minutes)" to a channel your friends can see. Use a different address from the alerts above: those are for you. Players who hide their stats are never posted.</p>
      <div class="form-grid">
        <label>Where <select name="activity_format">${PUSH_FORMATS.map(([v, l]) => `<option value="${v}" ${v === n.activity_format ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label>Address <input name="activity_url" type="password" autocomplete="off" spellcheck="false" placeholder="${n.has_activity ? `Saved for ${esc(n.activity_host)} - leave blank to keep it` : "https://discord.com/api/webhooks/…"}"><small>The address is a password, so it is hidden once saved.</small></label>
      </div>
      <label class="check"><input type="checkbox" name="activity_joins" ${n.activity_joins ? "checked" : ""}><span><b>Post when someone joins</b></span></label>
      <label class="check"><input type="checkbox" name="activity_leaves" ${n.activity_leaves ? "checked" : ""}><span><b>Post when someone leaves</b><small>With how long they played.</small></span></label>
      <div class="dialog-actions" style="justify-content:flex-start">
        <button type="button" id="activity-test" ${n.has_activity ? "" : "disabled"}>Send a test post</button>
        <button type="button" class="ghost danger" id="activity-off" ${n.has_activity ? "" : "hidden"}>Switch player activity off</button></div>
    </fieldset>
    <div class="form-grid">
      <label>Report <select name="report_every">${[["off", "Off"], ["daily", "Every day"], ["weekly", "Every Monday"]]
        .map(([v, l]) => `<option value="${v}" ${v === n.report_every ? "selected" : ""}>${l}</option>`).join("")}</select>
        <small>Health, play time, peak players, backups, disk.</small></label>
      <label>At <select name="report_hour">${hours}</select><small>Time zone: ${esc(n.tz.replace(/_/g, " "))} (change it above)</small></label>
    </div>
    <p class="error" data-error></p>
    <div class="dialog-actions" style="flex-wrap:wrap">
      <a class="btnlink" href="/api/notify/report-preview" target="_blank" rel="noopener">Preview report</a>
      <button type="button" id="email-test">Send test</button>
      <button type="button" id="email-report">Send report now</button>
      <button class="primary" type="submit">Save email settings</button></div></form>`;
  const form = $("#email-form");
  const err = $("[data-error]", form);
  const save = async () => {
    const f = form.elements;
    const body = { smtp_host: f.smtp_host.value, smtp_port: Number(f.smtp_port.value) || 587, smtp_security: f.smtp_security.value,
      smtp_username: f.smtp_username.value, smtp_from: f.smtp_from.value, email_to: f.email_to.value, alerts: f.alerts.checked,
      report_every: f.report_every.value, report_hour: Number(f.report_hour.value), access_emails: f.access_emails.checked };
    if (f.smtp_password.value) body.smtp_password = f.smtp_password.value;
    body.push_format = f.push_format.value;
    if (f.push_url.value.trim()) body.push_url = f.push_url.value.trim();      // blank = keep what is saved
    body.activity_format = f.activity_format.value; body.activity_joins = f.activity_joins.checked; body.activity_leaves = f.activity_leaves.checked;
    if (f.activity_url.value.trim()) body.activity_url = f.activity_url.value.trim();
    const saved = await api("PUT", "/api/notify", body);
    f.push_url.value = ""; f.activity_url.value = "";
    S.me.mail_ready = !!(saved.smtp_host && saved.smtp_from);
    f.smtp_password.value = "";
    n = saved; sync();
  };
  // A test button works as soon as an address is typed (it saves first), not only after a page reload.
  const sync = () => {
    const f = form.elements;
    for (const [k, has, host] of [["push", n.has_push, n.push_host], ["activity", n.has_activity, n.activity_host]]) {
      const box = f[k + "_url"];
      $(`#${k}-test`).disabled = !(has || !!box?.value.trim());
      $(`#${k}-off`).hidden = !has;
      if (box) box.placeholder = has ? `Saved for ${host} - leave blank to keep it` : k === "push" ? "https://ntfy.sh/your-topic" : "https://discord.com/api/webhooks/…";
    }
  };
  form.oninput = (e) => { if (/^(push|activity)_url$/.test(e.target?.name || "")) sync(); };
  const run = (btn, fn, ok) => async () => {
    err.textContent = ""; btn.disabled = true;
    try { await save(); const r = await fn(); toast(ok(r)); } catch (e) { err.textContent = e.message; } finally { btn.disabled = false; sync(); }
  };
  form.onsubmit = (e) => { e.preventDefault(); run(form.querySelector("[type=submit]"), async () => ({}), () => "Email settings saved")(); };
  $("#email-test").onclick = run($("#email-test"), () => api("POST", "/api/notify/test"), (r) => `Test sent to ${r.to.join(", ")}`);
  $("#push-test").onclick = run($("#push-test"), () => api("POST", "/api/notify/push-test"), (r) => `Test sent to ${r.host}`);
  $("#push-off").onclick = async () => {
    if (!confirm("Stop sending alerts to your phone?")) return;
    try { await api("PUT", "/api/notify", { ...(await api("GET", "/api/notify")), smtp_password: null, push_url: "", activity_url: null }); toast("Phone alerts are off"); emailSettings(); }
    catch (e) { err.textContent = e.message; }
  };
  $("#activity-test").onclick = run($("#activity-test"), () => api("POST", "/api/notify/activity-test"), (r) => `Test post sent to ${r.host}`);
  $("#activity-off").onclick = async () => {
    if (!confirm("Stop posting who joins and leaves?")) return;
    try { await api("PUT", "/api/notify", { ...(await api("GET", "/api/notify")), smtp_password: null, push_url: null, activity_url: "" }); toast("Player activity posts are off"); emailSettings(); }
    catch (e) { err.textContent = e.message; }
  };
  $("#email-report").onclick = run($("#email-report"), () => api("POST", "/api/notify/report"), (r) => `Report sent to ${r.to.join(", ")}`);
}

if ($("#empty-add")) $("#empty-add").onclick = () => $("#add-btn").click();
$("#add-btn").onclick = () => {
  dlg.innerHTML = `<h2>Add a server</h2>
    <div class="choice">
      <button id="add-new">${icon("plus")}<b>New server</b><small>Start a fresh world.</small></button>
      <button id="add-import">${icon("folder")}<b>Import an existing server folder</b><small>Keeps the world, settings, whitelist and ops.</small></button>
      <button id="add-removed" hidden>${icon("undo")}<b>Bring back a removed server</b><small></small></button>
    </div>
    <div class="dialog-actions"><button id="dlg-cancel">Cancel</button></div>`;
  $("#dlg-cancel").onclick = () => dlg.close();
  $("#add-new").onclick = () => serverDialog({}, [], []);
  $("#add-import").onclick = () => importDialog();
  $("#add-removed").onclick = () => removedDialog();
  dlg.showModal();
  api("GET", "/api/removed").then((r) => {
    const b = $("#add-removed");
    if (!b || !r.removed.length) return;
    b.hidden = false;
    $("small", b).textContent = r.removed.map((x) => x.name).join(", ");
  }).catch(() => {});
};

// Look inside a server folder, then open the import form filled from it.
async function inspectFolder(path, errBox, fromCompose) {
  try {
    const r = await api("POST", "/api/import/inspect", { data_path: path });
    // A compose file knows the exact loader and settings; the folder knows the world's version and lists.
    const given = fromCompose ? Object.fromEntries(Object.entries(fromCompose).filter(([, v]) => v !== "" && v !== null)) : {};
    if (given.version === undefined && r.settings.version) given.version = r.settings.version;
    serverDialog({ ...r.settings, ...given }, r.whitelist, r.ops, r);
  } catch (ex) { if (errBox) errBox.textContent = ex.message; else toast(ex.message, true); }
}

// Pick a folder from a list instead of typing a path.
async function importDialog(prefill = "") {
  if (typeof prefill === "string" && prefill) return inspectFolder(prefill);   // from All containers
  dlg.innerHTML = `<h2>Import an existing server</h2>
    <p class="muted small">Pick the server's folder. Mudhut keeps the world, settings, whitelist and ops.</p>
    <div id="folder-list"><p class="muted">Looking for server folders…</p></div>
    <details class="dlg-section"><summary class="small">Not in the list? Type the folder</summary>
      <form class="inline-form" id="inspect-form" style="margin-top:8px"><input name="data_path" required placeholder="/srv/minecraft/survival" autocomplete="off">
        <button type="submit">${icon("search")}Look inside</button></form></details>
    <details class="dlg-section"><summary class="small">Have its docker-compose file? Paste it</summary>
      <p class="muted small" style="margin-top:8px">Mudhut reads the settings from it (type, version, memory, view distance…) and lists anything it could not carry across. It changes nothing.</p>
      <textarea id="compose-text" class="compose-box" placeholder="services:&#10;  mc:&#10;    image: itzg/minecraft-server&#10;    …" spellcheck="false"></textarea>
      <div class="form-actions"><button type="button" id="compose-read">${icon("search")}Read it</button></div>
      <div id="compose-out"></div></details>
    <p class="error" data-error></p>
    <div class="dialog-actions"><button type="button" id="dlg-cancel">Cancel</button></div>`;
  const err = $("[data-error]", dlg);
  $("#dlg-cancel").onclick = () => dlg.close();
  $("#compose-read").onclick = async () => {
    const out = $("#compose-out");
    out.innerHTML = "";
    try {
      const p = await api("POST", "/api/import/compose", { text: $("#compose-text").value });
      const notes = p.notes.length ? `<ul class="compose-notes small">${p.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : "";
      out.innerHTML = `${notes}${p.data_path_ok ? `<div class="form-actions"><button class="primary" id="compose-go">${icon("folder")}Continue with ${esc(p.data_path)}</button></div>` : ""}`;
      const go = $("#compose-go");
      if (go) go.onclick = () => inspectFolder(p.data_path, err, p.settings);
    } catch (e) { out.innerHTML = `<p class="error">${esc(e.message)}</p>`; }
  };
  $("#inspect-form").onsubmit = (e) => { e.preventDefault(); inspectFolder(e.target.elements.data_path.value.trim(), err); };
  let data;
  try { data = await api("GET", "/api/import/folders"); }
  catch (e) { $("#folder-list").innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  $("#inspect-form").elements.data_path.placeholder = `${data.root}/my-server`;
  const servers = data.folders.filter((f) => f.is_server);
  const other = data.folders.filter((f) => !f.is_server);
  const row = (f) => {
    const facts = [f.world_version ? `Minecraft ${f.world_version}` : f.is_server ? "version unknown" : "no world yet",
                   f.has_mods ? "mods" : "", f.motd && f.motd !== f.name ? `"${f.motd}"` : ""].filter(Boolean).join(" · ");
    const tag = f.in_mudhut ? `<span class="tag keep">in Mudhut as ${esc(f.in_mudhut)}</span>`
      : f.removed ? `<span class="tag keep">removed - bring it back</span>`
      : f.container_running ? `<span class="tag warn" title="Stop it before you press Apply in Mudhut">running in ${esc(f.container)}</span>`
      : f.container ? `<span class="tag">old container ${esc(f.container)}</span>` : "";
    const zips = f.in_mudhut ? "" : (f.zips || []).map((z) => `<button type="button" class="small zip-pick" data-path="${esc(f.path)}" data-name="${esc(z.name)}">${icon("pack")}Unpack ${esc(z.name)} (${fmtBytes(z.size)})</button>`).join("");
    return `<li><button type="button" class="folder-pick" data-path="${esc(f.path)}" ${f.in_mudhut ? "disabled" : ""}>
      ${icon("folder")}<span class="fp-text"><b>${esc(f.name)}</b><small class="muted">${esc(facts)}</small></span>${tag}</button>${zips ? `<div class="zip-row">${zips}</div>` : ""}</li>`;
  };
  $("#folder-list").innerHTML = (servers.length ? `<ul class="folder-list">${servers.map(row).join("")}</ul>`
      : `<p class="muted">No server folders in <code>${esc(data.root)}</code> yet.</p>`)
    + (other.length ? `<details class="dlg-section"><summary class="small muted">${other.length} other folder${other.length > 1 ? "s" : ""}</summary>
        <ul class="folder-list">${other.map(row).join("")}</ul></details>` : "");
  dlg.querySelectorAll(".zip-pick").forEach((b) => (b.onclick = () => zipDialog(b.dataset.path, b.dataset.name)));
  dlg.querySelectorAll(".folder-pick").forEach((b) => (b.onclick = () => {
    const f = data.folders.find((x) => x.path === b.dataset.path);
    if (f && f.removed) removedDialog(); else inspectFolder(b.dataset.path, err);
  }));
}

// A .zip lying in a server folder (a server pack): say what it is, unpack it on request, then look inside the folder.
async function zipDialog(path, name) {
  dlg.innerHTML = `<h2>Unpack ${esc(name)}</h2><div id="zip-body"><p class="muted">Looking inside the zip…</p></div>
    <p class="error" data-error></p><div class="dialog-actions"><button type="button" id="dlg-cancel">Back</button></div>`;
  $("#dlg-cancel").onclick = () => importDialog();
  const body = $("#zip-body");
  let p;
  try { p = await api("POST", "/api/import/zip/preview", { data_path: path, name }); }
  catch (e) { body.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  const list = (a) => a.map((x) => `<code>${esc(x)}</code>`).join(", ");
  body.innerHTML = `<p><b>${esc(p.label)}.</b></p>
    <p class="muted small">${p.files.toLocaleString()} files, ${fmtBytes(p.unpacked_bytes)} once unpacked. Nothing is unpacked until you press the button.</p>
    ${p.keeps.length ? `<p class="small">Already in the folder and <b>kept as they are</b>: ${list(p.keeps)}.</p>` : ""}
    ${p.sets_aside.length ? `<p class="small">Folders the pack brings that already exist (${list(p.sets_aside)}) are moved to <code>&lt;name&gt;.before-import</code>, not deleted.</p>` : ""}
    <p class="muted small">This only unpacks the files. It creates no server and starts nothing; you will confirm the settings on the next page.</p>
    <div class="form-actions"><button class="primary" id="zip-go">${icon("pack")}Unpack it</button></div><div id="zip-prog" class="muted small"></div>`;
  $("#zip-go").onclick = async () => {
    $("#zip-go").disabled = true;
    const prog = $("#zip-prog");
    try {
      let job = await api("POST", "/api/import/zip/unpack", { data_path: path, name, label: "import" });
      while (job.state === "running") {
        prog.textContent = job.message;
        await new Promise((r) => setTimeout(r, 1200));
        job = await api("GET", `/api/jobs/${job.id}`);
      }
      if (job.state !== "ok") { prog.innerHTML = `<span class="error">${esc(job.message)}</span>`; $("#zip-go").disabled = false; return; }
      toast(job.message);
      inspectFolder(path, $("[data-error]", dlg));
    } catch (e) { prog.innerHTML = `<span class="error">${esc(e.message)}</span>`; $("#zip-go").disabled = false; }
  };
}

// "My Server 2" -> "my-server-2": a valid address to start from.
const slug = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 32).replace(/-+$/, "");

function serverDialog(pre, whitelist, ops, found) {
  const base = { type: "VANILLA", version: "", memory_gb: 3, gamemode: "survival", ...pre };
  if (found) {   // start from the folder's own name
    const folder = (base.data_path || "").split("/").pop();
    base.name = base.name || folder.slice(0, 40);
    base.subdomain = base.subdomain || slug(folder);
  }
  const root = S.me.servers_root || "";
  const info = found ? `<p class="muted">Found: ${found.has_world ? `world <code>${esc(found.level_name)}</code>` : "<b>no world folder</b>"},
      ${whitelist.length} whitelisted, ${ops.length} op(s)${found.has_mods ? ", a mods folder" : ""}.
      ${found.world_version ? `The world was last saved on <b>${esc(found.world_version)}</b> - keep that version (never older).`
                            : `Check the type and <b>set the exact version the world was last played on</b> - never older.`}</p>` : "";
  dlg.innerHTML = `<form id="create-form"><h2>${found ? "Import server" : "New server"}</h2>${info}
    <div class="form-grid">
      <label>Name <input name="name" required maxlength="40" value="${esc(base.name || "")}" placeholder="Survival"></label>
      <label>Address <input name="subdomain" required value="${esc(base.subdomain || "")}" placeholder="survival">
        <small>${esc(S.me.domain ? "." + S.me.domain : "Set your domain first")}</small></label>
      <label>Type <select name="type">${["VANILLA", "PAPER", "FABRIC", "QUILT", "NEOFORGE", "FORGE", "CUSTOM"].map((t) => `<option ${t === base.type ? "selected" : ""}>${t}</option>`).join("")}</select>
        <small>CUSTOM = a server pack with its own launcher (for example GregTech New Horizons). Put its files in the folder, or create the server first and use its <b>Server pack</b> tab to install the .zip from a link.</small></label>
      <label data-only="CUSTOM" hidden>Jar to run <input name="custom_jar" value="${esc(base.custom_jar || "")}" placeholder="lwjgl3ify-forgePatches.jar"><small>The launcher from the pack</small></label>
      <label data-only="CUSTOM" hidden>Java <select name="java">${["8", "11", "17", "21", "25"].map((j) => `<option ${j === (base.java && base.java !== "auto" ? base.java : "21") ? "selected" : ""}>${j}</option>`).join("")}</select><small>The one the pack asks for</small></label>
      <label data-only="CUSTOM" hidden style="grid-column:1/-1">Java arguments <input name="jvm_args" value="${esc(base.jvm_args || "")}" placeholder="-Dfml.readTimeout=180 @java9args.txt"><small>From the pack's start script. Not memory or -jar</small></label>
      <label>Minecraft version <input name="version" value="${esc(base.version)}"><small>Pick the version the world was last played on - never older.</small></label>
      <label>Loader version <input name="loader_version" value="${esc(base.loader_version || "")}"></label>
      <label>Memory (GB) <input name="memory_gb" type="number" min="1" max="64" step="0.5" value="${esc(base.memory_gb)}"></label>
      <label>Game mode <select name="gamemode">${["survival", "creative", "adventure"].map((t) => `<option ${t === base.gamemode ? "selected" : ""}>${t}</option>`).join("")}</select></label>
    </div>
    ${found
      ? `<p class="small muted">${icon("folder")} World folder: <code>${esc(base.data_path)}</code></p>
         <input type="hidden" name="data_path" value="${esc(base.data_path)}">`
      : `<details class="dlg-section" id="dp-box"><summary class="small muted">${icon("folder")} Saved in <code id="dp-show"></code> <span class="link">change</span></summary>
           <label style="margin-top:8px">World folder <input name="data_path" autocomplete="off">
             <small>Filled in from the address. It must be inside <code>${esc(root)}</code>.</small></label></details>`}
    <p class="error" data-error></p>
    <div class="dialog-actions"><button type="button" id="dlg-cancel">Cancel</button><button class="primary" type="submit">${icon("plus")}Add server</button></div></form>`;
  $("#dlg-cancel").onclick = () => dlg.close();
  if (!found) {
    // The folder follows the address ("creative" -> <root>/creative) until edited by hand.
    const form = $("#create-form"), dp = form.elements.data_path, show = $("#dp-show");
    let touched = false;
    const sync = () => {
      if (!touched) dp.value = root && form.elements.subdomain.value ? `${root}/${slug(form.elements.subdomain.value)}` : "";
      show.textContent = dp.value || "(type an address first)";
    };
    form.elements.name.addEventListener("input", () => {
      if (!form.elements.subdomain.dataset.edited) form.elements.subdomain.value = slug(form.elements.name.value);
      sync();
    });
    form.elements.subdomain.addEventListener("input", () => { form.elements.subdomain.dataset.edited = "1"; sync(); });
    dp.addEventListener("input", () => { touched = true; show.textContent = dp.value; });
    sync();
  }
  attachVersionPicker($("#create-form"), base, Boolean(found));
  applyTypeUi($("#create-form"));
  attachFitHint($("#create-form"), "");
  $("#create-form").elements.type.addEventListener("change", () => applyTypeUi($("#create-form"), true));
  $("#create-form").onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target.elements;
    const settings = { ...base, name: f.name.value, subdomain: f.subdomain.value, type: f.type.value,
      version: f.version.value, loader_version: f.loader_version.value, memory_gb: Number(f.memory_gb.value), gamemode: f.gamemode.value, data_path: f.data_path.value };
    if (f.type.value === "CUSTOM") Object.assign(settings, { custom_jar: f.custom_jar.value, java: f.java.value, jvm_args: f.jvm_args.value });
    try {
      const r = await api("POST", "/api/servers", { settings, whitelist, ops });
      dlg.close();
      toast("Added - review the settings, then press Apply");
      await refreshList();
      await select(r.id);
    } catch (ex) { $("[data-error]", e.target).textContent = ex.message; }
  };
}

boot().catch((e) => toast(e.message, true));

// Refresh whatever is on screen. Used when coming back to the page (Back button or
// switching tabs - browsers otherwise show a frozen copy) and to keep Players live.
function refreshView() {
  if ($("#app").hidden) return;
  refreshList(); refreshSuggestions();
  if (S.current) loadDetail(false);
  else if ($("#players-btn").classList.contains("active") && !dlg.open && document.activeElement !== $("#pl-q")) showPlayers();
  else if (S.view === "home" && !dlg.open) showHome(true);
  else if (S.view === "containers" && $("#ct") && !dlg.open) showContainers(true);
}
window.addEventListener("pageshow", (e) => { if (e.persisted) refreshView(); });
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") refreshView(); });
setInterval(() => {
  if (document.visibilityState === "visible" && !S.current && $("#players-btn").classList.contains("active")
      && !dlg.open && document.activeElement !== $("#pl-q")) showPlayers();
}, 30000);


// World building and filename-only estimates.
async function tabWorld() {
  const sid = S.current;
  try {
    const w = await api("GET", `/api/servers/${sid}/world`);
    if (S.current !== sid || S.tab !== "world") return;
    if (w.reason) { $("#tab").innerHTML = `<div class="card"><h3 style="margin-top:0">${icon("grid")} World</h3><p class="callout">${esc(w.reason)}</p></div>`; return; }
    $("#tab").innerHTML = `${w.supported && !w.chunky ? `<div class="callout" id="chunky-banner"><b>Building the world needs Chunky.</b>
        <p>Chunky is the small mod that pre-generates the map. Mudhut can add the right version for this server and apply it for you. <b>The server restarts once</b> (it is backed up first if that is switched on).</p>
        <button class="primary" id="chunky-auto">${icon("check")}Install Chunky and apply</button></div>` : ""}<div id="world-quick"><p class="muted">Loading…</p></div><details class="card wp-adv"><summary>Advanced: custom radius, build order, schedule</summary><div id="world-plan"><p class="muted">Loading build plan…</p></div></details><details class="card wp-legacy"><summary>Built areas, manual records and exploration</summary><h3>World</h3>
      ${!w.tracking ? '<p>Tracking needs 1.13+.</p>' : ''}
      ${!w.supported ? '<p>Vanilla cannot use Chunky. Choose a supported loader or Paper.</p>' : ''}
      ${w.recovering ? '<p>Normal profile recovery pending. Check server status and interrupted jobs.</p>' : ''}
      <p>Detected sizes are estimates from region filenames; they cannot prove every chunk is built. Moving a center resets its exploration history.</p>
      <button id="world-detect">Detect built areas</button>
      ${w.supported && !w.chunky ? '<button id="world-chunky">Add Chunky</button><p>Chunky and its required mods are pinned for the server; press Apply afterwards. Paper uses the pinned Chunky plugin.</p>' : ''}
      <div class="wp-table"><table><thead><tr><th>Dimension</th><th>Built radius / center</th><th>Furthest player</th><th>Radius used</th><th></th></tr></thead><tbody>
      ${w.dimensions.map((a,i) => `<tr><td>${esc(a.dimension)}<br>${esc(a.source || 'Not recorded')}</td><td>${esc(a.radius ?? '?')} / ${esc(a.x)}, ${esc(a.z)}</td>
        <td>${esc(a.furthest?.player || 'None')} ${esc(a.furthest?.distance ?? '')}</td><td>${esc(a.percentage ?? '?')}%</td><td><button data-world-more="${i}">Build more (+1000)</button></td></tr>`).join('')}</tbody></table></div>
      <form id="world-form"><label>Dimension <input name="dimension" value="minecraft:overworld" required></label>
      <label>Center X <input name="x" type="number" value="0" required></label><label>Center Z <input name="z" type="number" value="0" required></label>
      <label>Radius in blocks <input name="radius" type="number" min="1" max="1000000" value="200" required></label>
      <label>Shape <select name="shape"><option value="square">Square</option><option value="circle">Circle (manual record only)</option></select></label>
      <button type="submit" ${!w.supported ? 'disabled' : ''}>Build world</button><button type="button" id="world-record">Record built area manually</button></form>
      <p>Builds require no players online, take a backup and use 8 GiB of memory. Normal settings return afterwards. No world border is added.</p>
      <button id="world-cancel">Cancel build and restore normal settings</button>
      <label>Warn at radius percentage <input id="world-threshold" type="number" min="1" max="100" value="${w.warning_pct}"></label><button id="world-warning-save">Save warning threshold</button></details>`;
    WorldQuick.mount($("#world-quick"),sid,w.dimensions);
    WorldPlanUI.mount($("#world-plan"),sid,w.dimensions);
    const action = async (path, body) => { try { const r = await api('POST', `/api/servers/${sid}/world/${path}`, body); if (r.id) followJobOnce(r); else { toast('Saved'); tabWorld(); } } catch (e) { toast(e.message,true); } };
    const form = $("#world-form");
    if (S.worldPrefill?.sid === sid) {
      for (const key of ['dimension','x','z','radius']) form.elements[key].value=S.worldPrefill[key];
      S.worldPrefill=null;
    }
    const values = () => { const d = Object.fromEntries(new FormData(form)); return {...d, x:+d.x, z:+d.z, radius:+d.radius}; };
    // Growing something already built builds only the new ring around it (so the old ground isn't walked again).
    form.onsubmit = async e => {
      e.preventDefault();
      const v = values(), have = w.dimensions.find(a => a.dimension === v.dimension && a.radius);
      if (have && v.radius > have.radius && Number.isInteger(have.x) && Number.isInteger(have.z) && v.x === have.x && v.z === have.z && v.shape === 'square') {
        if (!confirm(`${v.dimension} is built to ${Math.round(have.radius)}. Grow it to ${v.radius}?\n\nOnly the new ground around it is built. Mudhut backs up first and restarts the (empty) server with extra memory until it finishes.`)) return;
        try {
          await api('PUT', `/api/servers/${sid}/world/plan`, {targets:[{dimension:v.dimension, x:v.x, z:v.z, radius:v.radius, shape:'square', from_radius:Math.round(have.radius)}]});
          followJobOnce(await api('POST', `/api/servers/${sid}/world/plan/run`));
        } catch (ex) { toast(ex.message, true); }
        return;
      }
      action('build', v);
    };
    $("#world-record").onclick = () => action('area',values());
    $("#world-detect").onclick = () => action('detect');
    if ($("#world-chunky")) $("#world-chunky").onclick = () => action('chunky');
    if ($("#chunky-auto")) $("#chunky-auto").onclick = async (e) => {
      const others = (S.detail.pending || []).length;
      const running = S.detail.status.state === "running";
      if (others && !confirm(`${others} other change${others === 1 ? " is" : "s are"} also waiting. Applying installs Chunky and puts those live too. Continue?`)) return;
      if (running && !confirm("The server restarts to add Chunky, so anyone playing is disconnected for a minute. Continue?")) return;
      e.target.disabled = true;
      try {
        await api('POST', `/api/servers/${sid}/world/chunky`);
        const job = await api('POST', `/api/servers/${sid}/apply`);
        await followJob(job, 'Chunky installed');
      } catch (ex) { toast(ex.message, true); }
      await loadDetail(true);
      if (S.tab === 'world' && S.current === sid) tabWorld();
    };
    $("#world-cancel").onclick = () => action('cancel');
    $("#world-warning-save").onclick = () => saveSettings({world_warning_pct:+$("#world-threshold").value}, 'Warning threshold saved').catch(e => toast(e.message,true));
    document.querySelectorAll('[data-world-more]').forEach(b => b.onclick = () => { const a=w.dimensions[+b.dataset.worldMore]; for(const key of ['dimension','x','z']) form.elements[key].value=a[key]; form.elements.radius.value=(a.radius || 0)+1000; form.elements.shape.value='square'; form.scrollIntoView({block:'center'}); });
  } catch(e) { if (S.tab === 'world') $("#tab").textContent=e.message; }
}
