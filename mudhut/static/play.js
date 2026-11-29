"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const ICONS = {
  mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/>',
  copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',
  check: '<path d="M4 12l5 5L20 6"/>',
  play: '<path d="M7 4v16l13-8z"/>',
  alert: '<path d="M12 3l10 18H2z"/><path d="M12 10v4M12 18h0"/>',
  download: '<path d="M12 3v12M7 10l5 5 5-5M5 21h14"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
  users: '<circle cx="9" cy="8" r="4"/><path d="M2 21a7 7 0 0 1 14 0"/><path d="M16 4a4 4 0 0 1 0 8M22 21a7 7 0 0 0-4-6.3"/>',
  logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  send: '<path d="M22 2L11 13M22 2l-7 20-4-9-9-4z"/>',
  map: '<path d="M9 4L3 6v14l6-2 6 2 6-2V4l-6 2z"/><path d="M9 4v14M15 6v14"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7h0"/>',
  heart: '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8z"/>',
  chart: '<path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 6-7"/>',
  pack: '<path d="M21 8l-9-5-9 5 9 5 9-5z"/><path d="M3 8v8l9 5 9-5V8"/><path d="M12 13v8"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  chat: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 21l1.9-5.4A8 8 0 1 1 21 12z"/>',
  pin: '<path d="M12 21s-7-6.2-7-12a7 7 0 0 1 14 0c0 5.8-7 12-7 12z"/><circle cx="12" cy="9" r="2.5"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M21 16l-5-5-9 9"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  sliders: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',  star: '<path d="M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>',
  back: '<path d="M19 12H5M11 6l-6 6 6 6"/>',
  bolt: '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
};
const icon = (n) => `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n] || ""}</svg>`;

async function api(method, path, body) {
  const headers = { "X-Mudhut": "1" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let r;
  try {
    r = await fetch(path, { method, headers, credentials: "same-origin",
                            body: body === undefined ? undefined : JSON.stringify(body) });
  } catch { const e = new Error("Can't reach Mudhut right now - check your connection and try again."); e.status = 0; throw e; }
  let data = {};
  try { if ((r.headers.get("content-type") || "").includes("json")) data = await r.json(); } catch { /* an empty or broken reply */ }
  if (!r.ok) {
    const d = data.detail;
    const msg = typeof d === "string" ? d : Array.isArray(d) ? d.map((x) => x.msg).filter(Boolean).join("; ")
      : r.status >= 500 ? "Something went wrong on the server. Try again in a moment." : `That didn't work (error ${r.status}).`;
    const e = new Error(msg); e.status = r.status;
    // Any call finding the session gone (it expired, or the admin removed the player) tears the private page down.
    if (r.status === 401 && !/^\/api\/play\/(login|setup|invite|forgot)/.test(path) && $("#gate").hidden) showGate("#signin-form");
    throw e;
  }
  return data;
}

let toastTimer;
function toast(msg, bad = false) {
  const t = $("#toast");
  t.innerHTML = `${icon(bad ? "alert" : "check")}<span>${esc(msg)}</span>`;
  t.className = "toast show" + (bad ? " bad" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = "toast"), 3500);
}

const KIND = { vanilla: "t-vanilla", loader: "t-fabric", modrinth: "t-modrinth", curseforge: "t-curseforge", packwiz: "t-packwiz" };
const LOADER_LINKS = {
  fabric: ["Fabric", "https://fabricmc.net/use/installer/"],
  quilt: ["Quilt", "https://quiltmc.org/install/"],
  neoforge: ["NeoForge", "https://neoforged.net/"],
  forge: ["Forge", "https://files.minecraftforge.net/"],
};
const PRISM = `<a href="https://prismlauncher.org/download/" target="_blank" rel="noopener">Prism Launcher</a>`;

// Each kind of server gets its own block texture on its banner.
const THEME = { vanilla: "grass", loader: "oak", custom: "oak", modrinth: "emerald", curseforge: "copper", packwiz: "amethyst" };
const faceUrl = (name, size = 40) => `https://mc-heads.net/avatar/${encodeURIComponent(name)}/${size}`;

function faces(names, max = 5) {
  const shown = names.slice(0, max);
  return `<span class="faces">${shown.map((n) => `<img src="${faceUrl(n, 40)}" alt="" title="${esc(n)}" loading="lazy">`).join("")}${
    names.length > max ? `<span class="more">+${names.length - max}</span>` : ""}</span>`;
}

// What the server is doing, as the server worked it out (s.phase). "Asleep" is only said when joining really
// wakes it; a stopped server needs someone to start it, so the page says who.
const phaseOf = (s) => s.phase || (s.held ? "held" : { exited: "asleep", created: "stopped" }[s.state] || s.state);
const PHASES = {          // pill class, pill text, the short line under it
  running: ["running", "Online", ""],
  starting: ["starting", "Starting", "Starting up - join in a minute"],
  asleep: ["asleep", "Asleep", "Wakes when you join"],
  stopped: ["stopped", "Stopped", "Joining won't start it"],
  held: ["held", "Being fixed", "The admin is fixing a problem"],
  restarting: ["restarting", "Restarting", "Give it a minute"],
};
const phaseRow = (s) => PHASES[phaseOf(s)] || ["missing", "Not ready", "The admin is setting it up"];
function stoppedNext(s) {
  return s.can_wake ? "Stopped - you can start it below." : "Stopped - joining won't start it. Ask the admin to start it.";
}

// Whether this player can get in, and the one thing to do next if not.
function accessNotice(s, me) {
  if (!s.whitelist_on || me.admin) return "";
  const n = (cls, ic, html) => `<div class="notice ${cls}">${icon(ic)}<span>${html}</span></div>`;
  if (s.you_whitelisted) return n("ok", "check", `You're on the whitelist as <b>${esc(me.mc_name)}</b>.`);
  if (!me.mc_uuid) {
    return n("warn", "alert", (s.assigned ? "You've been added to this server - add your Minecraft name, then try joining to prove it."
                                          : "Add your Minecraft name, then try joining.")
      + ` <button class="small primary" data-mc>${icon("user")}Add my Minecraft name</button>`);
  }
  if (s.assigned) return n("warn", "clock", !s.online_mode ? "This server has online mode off. Ask the admin; automatic proof is unavailable." :
    (me.claim_error ? esc(me.claim_error) : me.claim_expires && me.claim_expires < Date.now()/1000 ? 'Your name claim expired. <button data-reopen-claim>Reopen claim</button>' :
    "Waiting for first join: try this server with your Minecraft account. The first attempt may be rejected while your name is proven. If the server is asleep, try again in a minute."));
  return n("warn", "alert", "You're not on this server's whitelist yet. Ask the admin to add you.");
}

// "3h 20m" / "45m"
const fmtPlay = (s) => s < 60 ? "<1m" : s < 3600 ? `${Math.round(s / 60)}m`
  : `${Math.floor(s / 3600)}h${s < 36000 ? ` ${String(Math.round((s % 3600) / 60)).padStart(2, "0")}m` : ""}`;

// ---- your week and "5 min ago" ---------------------------------------------------------------------------
// Your time across every server: this week, in total, and where you spend it.
function yourTime(servers) {
  let week = 0, all = 0, top = null;
  for (const s of servers) {
    const y = s.playtime && s.playtime.you;
    if (!y) continue;
    week += y.week || 0; all += y.all_time || 0;
    if ((y.week || 0) > (top ? top.seconds : 0)) top = { name: s.name, seconds: y.week };
  }
  return { week, all, top: top && servers.filter((s) => s.playtime && s.playtime.you && s.playtime.you.week > 0).length > 1 ? top : null };
}
// "5 min ago", from the server's clock so a wrong clock on this device cannot change it.
function agoText(at, now) {
  const s = Math.max(0, Math.round(now - at));
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  const d = Math.round(s / 86400);
  return d === 1 ? "yesterday" : `${d} days ago`;
}
function greet(me) {
  const h = new Date().getHours();
  const name = esc(me.name);
  if (h >= 23 || h < 5) return `Still up, ${name}?`;
  if (h < 12) return `Good morning, ${name}`;
  if (h < 18) return `Good afternoon, ${name}`;
  return `Good evening, ${name}`;
}

const STATE_ORDER = { running: 0, restarting: 1, exited: 2 };    // Docker states; phases refine it below

// ---- sign in / account ------------------------------------------------------------
function showGate(which) {
  $("#play-loading")?.remove();
  $("#gate").hidden = false;
  ["#signin-form", "#setup-form", "#bad-link", "#forgot-form"].forEach((id) => ($(id).hidden = id !== which));
  $("#hi").innerHTML = "";
  // Signed out (or the session ran out): nothing private stays on screen - close every open window, empty every
  // page and the bar, and forget what was loaded so the next person to sign in can't see it.
  document.querySelectorAll("dialog").forEach((d) => { if (d.open) d.close(); });
  if (typeof Shell !== "undefined") Shell.clear();
  ["#people-dlg [data-body]"].forEach((sel) => { const n = document.querySelector(sel); if (n) n.innerHTML = ""; });
  ["#play-notice", "#mc-note", "#admin-note"].forEach((sel) => { const n = document.querySelector(sel); if (n) n.hidden = true; });
  ["#events-btn", "#people-btn", "#sug-btn"].forEach((sel) => { const n = document.querySelector(sel); if (n) n.hidden = true; });
  if (typeof CHAT !== "undefined") { CHAT.clear(); PLACES.clear(); SHOTS.clear(); }
  const first = $(`${which} input`);
  if (first) first.focus();
}

$("#signin-form").onsubmit = async (e) => {
  e.preventDefault();
  const f = e.target.elements;
  try {
    await api("POST", "/api/play/login", { username: f.username.value, password: f.password.value });
    f.password.value = ""; $("#gate").hidden = true; load();
  } catch (ex) { $("[data-error]", e.target).textContent = ex.message; }
};
$("#to-signin").onclick = () => { history.replaceState(null, "", "/play"); showGate("#signin-form"); };

$("#to-forgot").onclick = () => {
  const f = $("#forgot-form");
  f.reset(); $("[data-error]", f).textContent = ""; $("[data-done]", f).hidden = true;
  f.elements.who.value = $("#signin-form").elements.username.value;
  showGate("#forgot-form");
};
$("#forgot-form [data-back]").onclick = () => showGate("#signin-form");
$("#forgot-form").onsubmit = async (e) => {
  e.preventDefault();
  const f = e.target, done = $("[data-done]", f);
  $("[data-error]", f).textContent = ""; done.hidden = true;
  try {
    await api("POST", "/api/play/forgot", { who: f.elements.who.value });
    // Same answer whether or not the account exists - that's on purpose.
    done.innerHTML = `${icon("check")}<span>If that account has an email address, a link is on its way - check your inbox (and spam).
      It works for an hour. No email on your account? Ask the admin for a reset link.</span>`;
    done.hidden = false;
  } catch (ex) { $("[data-error]", f).textContent = ex.message; }
};

async function startInvite(token) {
  history.replaceState(null, "", "/play");  // don't leave the one-time link in the address bar
  let info;
  try { info = await api("POST", "/api/play/invite", { token }); }
  catch { showGate("#bad-link"); return; }
  const form = $("#setup-form");
  $("[data-title]", form).textContent = info.reset ? "Choose a new password" : "Create your account";
  $("[data-intro]", form).innerHTML = info.reset
    ? `Hi <b>${esc(info.name)}</b> - set a new password for <b>${esc(info.username)}</b>. You'll be signed out everywhere else.`
    : `Hi <b>${esc(info.name)}</b>! Pick a username and password - you'll use them to sign in on any device.`;
  $("[data-user-row]", form).hidden = info.reset;
  form.elements.username.required = !info.reset;
  if (!info.reset) form.elements.username.value = info.name.replace(/[^A-Za-z0-9_.-]/g, "").slice(0, 20);
  $("[data-submit]", form).textContent = info.reset ? "Save password" : "Create account";
  form.onsubmit = async (e) => {
    e.preventDefault();
    const f = form.elements;
    if (f.password.value !== f.password2.value) { $("[data-error]", form).textContent = "The passwords don't match"; return; }
    try {
      await api("POST", "/api/play/setup", { token, username: f.username.value, password: f.password.value });
      form.reset(); $("#gate").hidden = true;
      toast(info.reset ? "Password changed" : "Account created");
      load();
    } catch (ex) { $("[data-error]", form).textContent = ex.message; }
  };
  showGate("#setup-form");
}

// ---- Minecraft name: type it, see the account's head, confirm ----------------------
const mcDlg = $("#mc-dlg");
const head = (uuid, size = 64) => `<img class="mc-head" src="https://mc-heads.net/avatar/${esc(uuid)}/${size}" alt="" width="${size}" height="${size}">`;
function openMc(me) {
  const form = $("#mc-form"), found = $("[data-found]", form), submit = $("[data-submit]", form);
  let checked = null;   // the account Mojang returned for what's typed now
  form.reset(); found.hidden = true; $("[data-error]", form).textContent = "";
  form.elements.name.value = me.mc_name || "";
  submit.textContent = "Check";
  form.elements.name.oninput = () => { checked = null; found.hidden = true; submit.textContent = "Check"; };
  $("[data-cancel]", form).onclick = () => mcDlg.close();
  form.onsubmit = async (e) => {
    e.preventDefault();
    const err = $("[data-error]", form);
    err.textContent = ""; submit.disabled = true;
    try {
      if (!checked) {
        checked = await api("POST", "/api/play/mc/check", { name: form.elements.name.value.trim() });
        found.innerHTML = `${head(checked.uuid)}<div><b>${esc(checked.name)}</b><div class="muted small">Save this name, then try an assigned server to prove you own the account.</div></div>`;
        found.hidden = false; submit.textContent = "Yes, that's me";
      } else {
        const r = await api("POST", "/api/play/mc", { name: checked.name });
        mcDlg.close();
        toast(r.whitelisted_on.length ? `Saved - you're in on ${r.whitelisted_on.join(", ")}!` : "Name saved. Try an assigned server to prove it; if asleep, try again in a minute.");
        acct.close(); load();
      }
    } catch (ex) { err.textContent = ex.message; checked = null; found.hidden = true; submit.textContent = "Check"; }
    submit.disabled = false;
  };
  mcDlg.showModal();
  form.elements.name.focus();
}

const acct = $("#account-dlg");
function openAccount(me, { alerts = false } = {}) {
  const privacy=$('#stats-hidden');
  privacy.checked=!!me.stats_hidden; privacy.disabled=!!me.admin;
  privacy.onchange=async()=>{privacy.disabled=true;try{await api('POST','/api/play/stats-privacy',{hidden:privacy.checked});await load();toast('Activity privacy saved');}catch(e){privacy.checked=!privacy.checked;toast(e.message,true);}finally{privacy.disabled=false;}};

  $("[data-mc-now]", acct).innerHTML = me.mc_uuid
    ? `${head(me.mc_uuid, 32)}<b>${esc(me.mc_name)}</b>` : `<span class="muted">Not added yet</span>`;
  $("#acct-mc").textContent = me.proven ? "Proven" : me.mc_uuid ? "Change" : "Add";
  $("#acct-mc").disabled = !!me.proven;
  $("#acct-mc").onclick = () => openMc(me);
  const form = $("#password-form"), ef = $("#email-form");
  form.reset(); $("[data-error]", form).textContent = "";
  ef.reset(); $("[data-error]", ef).textContent = "";
  $("[data-who]", acct).innerHTML = `Signed in as <b>${esc(me.username)}</b>` + (me.mc_name ? ` · Minecraft: <b>${esc(me.mc_name)}</b>` : "");
  ef.elements.email.value = me.email || "";
  $("[data-email-now]", ef).innerHTML = me.email
    ? `If you forget your password, <b>Forgot your password?</b> sends a link to <b>${esc(me.email)}</b>.`
    : `Add one so you can reset a forgotten password yourself.`;
  ef.onsubmit = async (e) => {
    e.preventDefault();
    try {
      const r = await api("POST", "/api/play/email", { email: ef.elements.email.value.trim(), password: ef.elements.password.value });
      me.email = r.email; ef.elements.password.value = "";
      acct.close(); toast(r.email ? "Email saved" : "Email removed");
    } catch (ex) { $("[data-error]", ef).textContent = ex.message; }
  };
  acct.showModal();
  notifySection(me).then(() => {
    if (alerts && acct.open) {
      $("#notify-heading").focus();
      $("#notify-part").scrollIntoView({ block: "start" });
    }
  });
}

// ---- notifications: this device, and the people you follow -----------------------------------
const b64ToBytes = (t) => Uint8Array.from(atob(t.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(t.length / 4) * 4, "=")), (c) => c.charCodeAt(0));
let notifyServer = "";
async function notifySection(me) {
  const box = $("#notify-body", acct);
  if (me.admin) { box.innerHTML = `<p class="muted small">The admin preview has no player account, so there is nothing to set up here.</p>`; return; }
  box.innerHTML = `<p class="muted small">Loading…</p>`;
  try {
    const info = await api("GET", "/api/play/push");
    const supported = window.isSecureContext && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
    const reg = supported ? await navigator.serviceWorker.getRegistration("/") : null;
    const sub = reg ? await reg.pushManager.getSubscription() : null;
    const here = supported && Notification.permission === "granted" && sub && info.devices.find((d) => d.endpoint === sub.endpoint);
    const others = info.devices.filter((d) => !here || d.endpoint !== here.endpoint);
    const device = !supported
      ? `<p class="muted small">${window.isSecureContext
          ? "This browser can't show notifications from a web page. On an iPhone or iPad, use Share, then Add to Home Screen, and open Mudhut from the icon."
          : "Browsers only allow notifications on HTTPS pages. Ask the admin to put this page behind HTTPS."}</p>`
      : here
        ? `<p>Notifications are <b>on</b> for this device.</p>
           <div class="dialog-actions" style="justify-content:flex-start"><button type="button" class="small" id="push-test">Send a test</button>
             <button type="button" class="small ghost danger" id="push-off">Turn off on this device</button></div>`
        : `<p class="muted small">Get a pop-up on this device when a friend you follow joins a server, or a server you're waiting for is back, even when this page isn't open.</p>
           ${Notification.permission === "denied" ? `<p class="error small">Notifications are blocked for this site. Allow them in your browser's site settings, then try again.</p>` : ""}
           <button type="button" class="primary small" id="push-on" ${Notification.permission === "denied" ? "disabled" : ""}>Turn on for this device</button>`;
    const servers = info.servers || [];
    const chosen = servers.find((s) => s.id === notifyServer) || servers[0];
    notifyServer = chosen?.id || "";
    box.innerHTML = `${device}<p class="error small" id="push-error"></p>
      ${others.length ? `<h4>Other devices</h4><ul class="admin-list">${others.map((d) => `<li><span class="muted small">${esc((d.agent || "A browser").slice(0, 70))}</span>
        <button type="button" class="small ghost danger" data-drop="${esc(d.endpoint)}">Remove</button></li>`).join("")}</ul>` : ""}
      <h4>Email alerts</h4>
      ${info.email ? `<label><input type="checkbox" id="email-friends" ${info.email_friends ? "checked" : ""}> Email when people I follow join</label>
        ${!info.mail_ready ? `<p class="muted small">The admin needs to set up outgoing email before alerts can be sent. Your choices are saved.</p>` : ""}
        ${chosen ? `<label>Server <select id="email-pack-server">${servers.map((s) => `<option value="${esc(s.id)}" ${s.id === chosen.id ? "selected" : ""}>${esc(s.name)}</option>`).join("")}</select></label>
          <label><input type="checkbox" id="email-pack" ${chosen.pack_email ? "checked" : ""}> Email after this server's pack or version update is applied and running</label>
          <p class="muted small">Failed updates and unchanged re-applies do not send an email.</p>` : `<p class="muted small">Server update choices appear when you have access to a server.</p>`}`
        : `<p class="muted small">Add an email address above to choose email alerts.</p>`}
      <h4>People you follow</h4>
      ${info.following.length ? `<ul class="admin-list">${info.following.map((f) => `<li><span>${esc(f.name)}</span>
        <button type="button" class="small ghost" data-unfollow="${esc(f.mc_name)}">Stop</button></li>`).join("")}</ul>`
        : `<p class="muted small">Nobody yet. Open <b>People</b>, pick someone and choose <b>Tell me when they join</b>. Private people cannot be followed.</p>`}
      ${!info.email && !info.devices.length ? `<p class="muted small">You get these on a device you turn on above, or by email if you add an address.</p>` : ""}`;
    const fail = (m) => { $("#push-error", box).textContent = m; };
    const again = () => notifySection(me);
    const emailFriends = $("#email-friends", box), emailPack = $("#email-pack", box), packServer = $("#email-pack-server", box);
    if (emailFriends) emailFriends.onchange = async () => {
      emailFriends.disabled = true;
      try { await api("POST", "/api/play/notifications", { email_friends: emailFriends.checked }); toast("Email choice saved"); }
      catch (e) { emailFriends.checked = !emailFriends.checked; fail(e.message); }
      finally { emailFriends.disabled = false; }
    };
    if (packServer) packServer.onchange = () => {
      notifyServer = packServer.value;
      emailPack.checked = servers.find((s) => s.id === notifyServer).pack_email;
    };
    if (emailPack) emailPack.onchange = async () => {
      emailPack.disabled = true; packServer.disabled = true;
      try {
        await api("POST", "/api/play/notifications", { pack_server: notifyServer, pack_email: emailPack.checked });
        servers.find((s) => s.id === notifyServer).pack_email = emailPack.checked;
        toast("Server update email choice saved");
      } catch (e) { emailPack.checked = !emailPack.checked; fail(e.message); }
      finally { emailPack.disabled = false; packServer.disabled = false; }
    };
    if ($("#push-on", box)) $("#push-on", box).onclick = async () => {
      const button = $("#push-on", box);
      button.disabled = true;
      try {
        // Ask while handling the user's click, before worker setup can consume activation.
        if ((await Notification.requestPermission()) !== "granted") { fail("You didn't allow notifications, so there's nothing to turn on."); return; }
        await navigator.serviceWorker.register("/sw.js", { scope: "/" });
        const sw = await navigator.serviceWorker.ready;
        const s = (await sw.pushManager.getSubscription()) || await sw.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(info.public_key) });
        const k = s.toJSON().keys;
        await api("POST", "/api/play/push/subscribe", { endpoint: s.endpoint, p256dh: k.p256dh, auth: k.auth });
        toast("Notifications are on for this device"); again();
      } catch (e) { fail(e.message || String(e)); }
      finally { button.disabled = Notification.permission === "denied"; }
    };
    if ($("#push-off", box)) $("#push-off", box).onclick = async () => {
      try { await api("POST", "/api/play/push/unsubscribe", { endpoint: sub.endpoint }); await sub.unsubscribe(); toast("Notifications are off for this device"); again(); }
      catch (e) { fail(e.message); }
    };
    if ($("#push-test", box)) $("#push-test", box).onclick = async () => {
      try { await api("POST", "/api/play/push/test"); toast("Test sent. Check your notifications."); } catch (e) { fail(e.message); }
    };
    box.querySelectorAll("[data-drop]").forEach((b) => (b.onclick = async () => {
      try { await api("POST", "/api/play/push/unsubscribe", { endpoint: b.dataset.drop }); again(); } catch (e) { fail(e.message); }
    }));
    box.querySelectorAll("[data-unfollow]").forEach((b) => (b.onclick = async () => {
      try { await api("POST", "/api/play/watch", { kind: "friend", target: b.dataset.unfollow, on: false }); VIEW.people = null; again(); } catch (e) { fail(e.message); }
    }));
  } catch (e) { box.innerHTML = `<p class="error small">${esc(e.message || String(e))}</p>`; }
}
$("#acct-close").onclick = () => acct.close();
$("#acct-signout").onclick = async () => { await api("POST", "/api/play/logout"); acct.close(); location.reload(); };
$("#password-form").onsubmit = async (e) => {
  e.preventDefault();
  const f = e.target.elements;
  if (f.new.value !== f.new2.value) { $("[data-error]", e.target).textContent = "The new passwords don't match"; return; }
  try {
    await api("POST", "/api/play/password", { current: f.current.value, new: f.new.value });
    acct.close(); toast("Password changed - other devices are signed out");
  } catch (ex) { $("[data-error]", e.target).textContent = ex.message; }
};

// ---- shared page state ------------------------------------------------------------------
// The pages (play-home.js, play-world.js, play-setup.js, play-shell.js) read this and the helpers below.
let VIEW = { tz: "", servers: [], me: null, watching: new Set(), people: null };

const canJoin = (s, me) => me.admin || !s.whitelist_on || s.you_whitelisted;
const label = (s) => s.join.label || `${s.type === "VANILLA" ? "Vanilla" : s.type.charAt(0) + s.type.slice(1).toLowerCase()} ${s.version}`;
const sceneKind = (s) => Scenes.kindOf(s.join.kind);
const seedOf = Scenes.seed;
// A server's own banner picture if the admin set one, otherwise a painted block-world.
const cover = (s) => (s.pictures && s.pictures.banner
  ? `<span class="cover" style="background-image:url('${esc(s.pictures.banner)}')"></span>`
  : `<canvas class="cover cv" data-k="${sceneKind(s)}" data-s="${seedOf(s.id)}" aria-hidden="true"></canvas>`);
const cap = (t) => String(t || "").charAt(0).toUpperCase() + String(t || "").slice(1);

// "Email me when it's back" for a world that is stopped and cannot be woken.
function watchButton(s, me) {
  if (me.admin || s.state === "running" || s.can_wake) return "";
  const on = (VIEW.watching || new Set()).has(s.id);
  return `<button class="x-btn watch-btn${on ? " on" : ""}" data-watch-online="${esc(s.id)}" data-on="${on ? "1" : ""}">${icon("mail")}${on ? "We'll tell you" : "Tell me when it's back"}</button>`;
}

// Buttons that live inside page markup: copy, wake, add my name, watch, stats, manage and the section builders.
function bindActions(root) {
  const me = VIEW.me;
  root.querySelectorAll("[data-stats-server]").forEach(bindStats);
  root.querySelectorAll("[data-manage-server]").forEach(bindManage);
  bindExtras(root);
  root.querySelectorAll("[data-copy]").forEach((b) => (b.onclick = () => navigator.clipboard.writeText(b.dataset.copy).then(() => {
    // The big address buttons swap just their "Copy address" label; small ones swap the icon.
    const lab = $(".a-addr-cta", b) || b;
    const old = lab.innerHTML;
    lab.innerHTML = `${icon("check")}${lab !== b ? "<span>Copied</span>" : old.includes("Copy") ? "Copied" : ""}`;
    b.classList.add("copied");
    setTimeout(() => { lab.innerHTML = old; b.classList.remove("copied"); }, 1600);
  }, () => toast("Couldn't copy - select the address and copy it by hand", true))));
  root.querySelectorAll("[data-wake]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try { const r = await api("POST", `/api/play/${b.dataset.wake}/wake`); toast(r.note || "Waking up"); setTimeout(load, 4000); }
    catch (e) { toast(e.message, true); b.disabled = false; }
  }));
  root.querySelectorAll("[data-mc]").forEach((b) => (b.onclick = () => openMc(me)));
  root.querySelectorAll("[data-rsvp]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try { await api(b.dataset.on ? "DELETE" : "POST", `/api/play/events/${b.dataset.rsvp}/rsvp`); } catch (e) { toast(e.message, true); }
    load();
  }));
  root.querySelectorAll("[data-watch-online]").forEach((b) => (b.onclick = async (e) => {
    e.stopPropagation();
    const on = !b.dataset.on;
    try {
      await api("POST", "/api/play/watch", { kind: "online", target: b.dataset.watchOnline, on });
      VIEW.watching = new Set(VIEW.watching || []); on ? VIEW.watching.add(b.dataset.watchOnline) : VIEW.watching.delete(b.dataset.watchOnline);
      toast(on ? "We'll tell you once when it's running again" : "OK, you won't be told");
      Shell.refresh();
    } catch (ex) { toast(ex.message, true); }
  }));
}

async function load() {
  if (!$("#gate").hidden) return;   // don't refresh over a sign-in form
  let data;
  try { data = await api("GET", "/api/play/state"); }
  catch (e) {
    if (e.status === 401) { showGate("#signin-form"); return; }
    toast(e.message, true); return;
  }
  finally { $("#play-loading")?.remove(); }   // the first answer, whatever it is, replaces "Loading worlds..."
  data.servers = [...data.servers].sort((a, b) => (STATE_ORDER[a.state] ?? 3) - (STATE_ORDER[b.state] ?? 3));
  VIEW.servers = data.servers; VIEW.me = data.me; VIEW.tz = data.tz || ""; VIEW.watching = new Set(data.watching_online || []);
  Shell.render(data);
  // Email links preserve this intent through sign-in. Consume it only after an
  // authenticated load, so polling cannot reopen a dialog the player has closed.
  const destination = new URL(location.href);
  if (destination.searchParams.get("alerts") === "1") {
    destination.searchParams.delete("alerts");
    history.replaceState(null, "", destination.pathname + destination.search + destination.hash);
    openAccount(data.me, { alerts: true });
  }
}

// ---- chat, places and screenshots on a server's sheet ------------------------------------------------------
// Each section keeps its state here, keyed by server, so the sheet can be redrawn (it is, on every refresh)
// without losing what was loaded, what was typed or which sections were open.
const CHAT = new Map(), PLACES = new Map(), SHOTS = new Map();
const uiState = (map, sid, init) => { if (!map.has(sid)) map.set(sid, init()); return map.get(sid); };
const clock = (at) => new Date(at * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const dayAndClock = (at) => new Date(at * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

// The three sections of a world page. They are always open there (the summary is hidden by the page's CSS), so each
// one draws and loads as soon as the page shows it.
function extrasSections(s) {
  const id = esc(s.id);
  const sec = (flag, cls, attr, name, body) => flag ? `<details class="join ${cls}" ${attr}="${id}" open><summary>${name}</summary><div ${body}></div></details>` : "";
  return { chat: sec(s.chat, "chat-box", "data-chat-server", "Chat", "data-chat-body"),
           places: sec(s.places, "places-box", "data-places-server", "Places", "data-places-body"),
           shots: sec(s.shots, "shots-box", "data-shots-server", "Screenshots", "data-shots-body") };
}

function bindExtras(root) {
  root.querySelectorAll("[data-chat-server]").forEach(bindChat);
  root.querySelectorAll("[data-places-server]").forEach(bindPlaces);
  root.querySelectorAll("[data-shots-server]").forEach(bindShots);
}

// A section loads the first time it's opened, and draws from what it has whenever the sheet is redrawn.
function foldout(box, map, sid, init, draw, fetch) {
  const st = uiState(map, sid, init);
  box.addEventListener("toggle", () => {
    st.open = box.open;
    if (box.open) { draw(box, st, sid); fetch(box, st, sid); }
  });
  if (box.open) { draw(box, st, sid); if (!st.loaded) fetch(box, st, sid); }
}

// chat
function bindChat(box) {
  foldout(box, CHAT, box.dataset.chatServer, () => ({ open: false, loaded: false, msgs: [], last: 0, draft: "", info: null }), drawChat, fetchChat);
}

async function fetchChat(box, st, sid) {
  try {
    const r = await api("GET", `/api/play/${encodeURIComponent(sid)}/chat${st.loaded ? `?after=${st.lastSeen || 0}` : ""}`);
    st.info = r;
    if (!st.loaded) st.msgs = r.messages;
    else {
      const have = new Set(st.msgs.map((m) => m.id));
      st.msgs = st.msgs.concat(r.messages.filter((m) => !have.has(m.id))).slice(-300);
    }
    st.lastSeen = Math.max(st.lastSeen || 0, ...st.msgs.map((m) => m.id));
    st.loaded = true;
    st.error = "";
  } catch (e) { st.error = e.message; }
  const live = document.querySelector(`[data-chat-server="${CSS.escape(sid)}"]`);
  if (live && live.open) drawChat(live, st, sid);
}

function chatLine(m, mod) {
  const del = mod ? `<button class="linkbtn cm-del" data-chat-del="${m.id}" title="Remove this message" aria-label="Remove this message">${icon("x")}</button>` : "";
  const time = `<time title="${esc(dayAndClock(m.at))}">${esc(clock(m.at))}</time>`;
  if (m.kind === "join" || m.kind === "leave") return `<div class="cm sys">${esc(m.name)} ${m.kind === "join" ? "joined" : "left"} ${time}</div>`;
  if (m.kind === "emote") return `<div class="cm sys">* ${esc(m.name)} ${esc(m.body)} ${time}${del}</div>`;
  return `<div class="cm${m.you ? " you" : ""}"><img src="${faceUrl(m.name, 32)}" alt="" loading="lazy"><div><div class="cm-head"><b>${esc(m.name)}</b>${m.kind === "web" ? `<span class="tag">web</span>` : ""}${time}${del}</div>
    <div class="cm-text">${esc(m.body)}</div></div></div>`;
}

function drawChat(box, st, sid) {
  const body = $("[data-chat-body]", box), info = st.info || {};
  const log = $("[data-chat-log]", body);
  const atBottom = !log || log.scrollHeight - log.scrollTop - log.clientHeight < 40;
  const typing = document.activeElement && document.activeElement.matches && document.activeElement.matches("[data-chat-input]") && body.contains(document.activeElement);
  if (!st.loaded) { body.innerHTML = `<p class="muted small">${st.error ? esc(st.error) : "Loading chat…"}</p>`; return; }
  const lines = st.msgs.map((m) => chatLine(m, info.moderator)).join("") || `<p class="muted small">Nothing said in the last two weeks.</p>`;
  const foot = info.can_send
    ? `<form class="chat-send" data-chat-form data-keep-typing><input data-chat-input maxlength="256" autocomplete="off" placeholder="Message everyone in the game" aria-label="Message" value="${esc(st.draft)}">
        <button class="primary small" aria-label="Send">${icon("send")}<span class="hide-sm">Send</span></button></form>`
    : `<p class="muted small chat-note">${info.running ? "Add your Minecraft name to send messages." : "It's asleep - messages can be sent while it's running. Reading still works."}</p>`;
  if (log && typing) { log.innerHTML = lines; }               // keep the box (and the cursor in it) while someone types
  else body.innerHTML = `<div class="chat-log" data-chat-log aria-live="polite">${lines}</div>${foot}`;
  const newLog = $("[data-chat-log]", body);
  if (atBottom) newLog.scrollTop = newLog.scrollHeight;
  newLog.querySelectorAll("[data-chat-del]").forEach((b) => (b.onclick = async () => {
    try { await api("DELETE", `/api/play/${encodeURIComponent(sid)}/chat/${b.dataset.chatDel}`); st.msgs = st.msgs.filter((m) => String(m.id) !== b.dataset.chatDel); drawChat(box, st, sid); }
    catch (e) { toast(e.message, true); }
  }));
  const form = $("[data-chat-form]", body);
  if (!form || form.dataset.bound) return;
  form.dataset.bound = "1";
  const input = $("[data-chat-input]", form);
  input.oninput = () => { st.draft = input.value; };
  form.onsubmit = async (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    const btn = $("button", form);
    btn.disabled = true;
    try {
      await api("POST", `/api/play/${encodeURIComponent(sid)}/chat`, { body: text });
      st.draft = ""; input.value = "";
      await fetchChat(box, st, sid);
      const l = $("[data-chat-log]", body); if (l) l.scrollTop = l.scrollHeight;
    } catch (ex) { toast(ex.message, true); }
    btn.disabled = false; input.focus();
  };
}

// Open chats update every few seconds while the page is visible.
setInterval(() => {
  if (document.hidden) return;
  document.querySelectorAll("[data-chat-server]").forEach((box) => {
    const sid = box.dataset.chatServer, st = CHAT.get(sid);
    if (box.open && st && st.loaded && !st.busy) { st.busy = true; fetchChat(box, st, sid).finally(() => { st.busy = false; }); }
  });
}, 4000);

// places
const DIM_PICK = [["minecraft:overworld", "Overworld"], ["minecraft:the_nether", "Nether"], ["minecraft:the_end", "End"]];
function bindPlaces(box) {
  foldout(box, PLACES, box.dataset.placesServer, () => ({ open: false, loaded: false, list: [], adding: false, draft: { shared: true, dim: "minecraft:overworld" } }), drawPlaces, fetchPlaces);
}

async function fetchPlaces(box, st, sid) {
  try { st.list = await api("GET", `/api/play/${encodeURIComponent(sid)}/places`); st.loaded = true; st.error = ""; }
  catch (e) { st.error = e.message; }
  const live = document.querySelector(`[data-places-server="${CSS.escape(sid)}"]`);
  if (live && live.open) drawPlaces(live, st, sid);
}

function placeRow(p) {
  const xyz = `${p.x} ${p.y} ${p.z}`;
  return `<li class="place"><div class="pl-main"><b>${esc(p.name)}</b>${p.shared ? "" : ` <span class="tag">only you</span>`}
      <div class="muted small">${esc(p.dim_label)} · ${p.mine ? "yours" : "by " + esc(p.owner)}${p.note ? " · " + esc(p.note) : ""}</div>
      ${p.other ? `<div class="muted small">${esc(p.other.label)}: ${p.other.x}, ${p.other.z}</div>` : ""}</div>
    <button class="small ghost pl-xyz" data-copy="${esc(xyz)}" title="Copy the coordinates"><code>${esc(xyz)}</code>${icon("copy")}</button>
    ${p.can_delete ? `<button class="linkbtn" data-place-del="${p.id}" aria-label="Remove ${esc(p.name)}">${icon("trash")}</button>` : ""}</li>`;
}

function drawPlaces(box, st, sid) {
  const body = $("[data-places-body]", box);
  if (!st.loaded) { body.innerHTML = `<p class="muted small">${st.error ? esc(st.error) : "Loading places…"}</p>`; return; }
  const s = VIEW.servers.find((x) => x.id === sid) || {};
  const d = st.draft;
  const groups = DIM_PICK.map(([k, label]) => [label, st.list.filter((p) => p.dim === k)])
    .concat([["Other", st.list.filter((p) => !DIM_PICK.some(([k]) => k === p.dim))]]).filter(([, l]) => l.length);
  body.innerHTML = `${groups.length ? groups.map(([label, l]) => `<h4 class="pl-dim">${esc(label)}</h4><ul class="places">${l.map(placeRow).join("")}</ul>`).join("")
      : `<p class="muted small">No places yet. Save your base, a portal or a village so everyone can find it.</p>`}
    ${s.map ? `<p class="muted small">${icon("map")} Shared places show as pins on the live map.</p>` : ""}
    <details class="pl-add" data-pl-add${st.adding ? " open" : ""}><summary class="small">${icon("plus")}Add a place</summary>
      <form data-place-form data-keep-typing class="pl-form">
        <label>Name <input name="name" maxlength="40" required value="${esc(d.name || "")}" placeholder="My base"></label>
        <label><span>Note <span class="muted small">(optional)</span></span><input name="note" maxlength="200" value="${esc(d.note || "")}" placeholder="Under the big oak"></label>
        <label class="check"><input type="checkbox" name="shared"${d.shared ? " checked" : ""}> Everyone on this server can see it${s.map ? " (and on the map)" : ""}</label>
        <div class="pl-here"><button type="button" class="primary small" data-place-here>${icon("pin")}Where I'm standing</button>
          <span class="muted small">Be in the game at the spot, then press this.</span></div>
        <p class="muted small pl-or">or type the coordinates (F3 in the game shows them):</p>
        <div class="pl-xyz-in">
          <label>X <input name="x" inputmode="numeric" value="${esc(d.x ?? "")}"></label>
          <label>Y <input name="y" inputmode="numeric" value="${esc(d.y ?? "")}"></label>
          <label>Z <input name="z" inputmode="numeric" value="${esc(d.z ?? "")}"></label>
          <label>In <select name="dim">${DIM_PICK.map(([k, l]) => `<option value="${k}"${k === d.dim ? " selected" : ""}>${l}</option>`).join("")}</select></label>
        </div>
        <button class="small">${icon("check")}Save these coordinates</button>
      </form></details>`;
  bindActions(body);                                     // the copy buttons
  body.querySelectorAll("[data-place-del]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Remove this place?")) return;
    try { await api("DELETE", `/api/play/${encodeURIComponent(sid)}/places/${b.dataset.placeDel}`); st.list = st.list.filter((p) => String(p.id) !== b.dataset.placeDel); drawPlaces(box, st, sid); }
    catch (e) { toast(e.message, true); }
  }));
  const add = $("[data-pl-add]", body), form = $("[data-place-form]", body);
  add.addEventListener("toggle", () => { st.adding = add.open; });
  form.oninput = () => {
    const f = form.elements;
    Object.assign(st.draft, { name: f.name.value, note: f.note.value, shared: f.shared.checked, x: f.x.value, y: f.y.value, z: f.z.value, dim: f.dim.value });
  };
  const save = async (here, btn) => {
    const f = form.elements;
    if (!f.name.value.trim()) { f.name.focus(); toast("Give the place a name first", true); return; }
    const num = (v) => (String(v).trim() === "" ? null : Number(v));
    const body = { name: f.name.value, note: f.note.value, shared: f.shared.checked, here, dim: f.dim.value };
    if (!here) Object.assign(body, { x: num(f.x.value), y: num(f.y.value), z: num(f.z.value) });
    btn.disabled = true;
    try {
      const p = await api("POST", `/api/play/${encodeURIComponent(sid)}/places`, body);
      st.list.push(p); st.draft = { shared: f.shared.checked, dim: "minecraft:overworld" }; st.adding = false;
      toast(`Saved ${p.name} at ${p.x} ${p.y} ${p.z}`);
      drawPlaces(box, st, sid);
    } catch (e) { toast(e.message, true); btn.disabled = false; }
  };
  $("[data-place-here]", form).onclick = (e) => save(true, e.currentTarget);
  form.onsubmit = (e) => { e.preventDefault(); save(false, $("button:not([type])", form)); };
}

// screenshots
function bindShots(box) {
  foldout(box, SHOTS, box.dataset.shotsServer, () => ({ open: false, loaded: false, list: [], more: false, events: [], caption: "", event: "" }), drawShots, fetchShots);
}

async function fetchShots(box, st, sid, older = false) {
  try {
    const before = older && st.list.length ? st.list[st.list.length - 1].id : 0;
    const r = await api("GET", `/api/play/${encodeURIComponent(sid)}/shots${before ? `?before=${before}` : ""}`);
    st.list = older ? st.list.concat(r.shots) : r.shots;
    st.more = r.more; st.events = r.events; st.loaded = true; st.error = "";
  } catch (e) { st.error = e.message; }
  const live = document.querySelector(`[data-shots-server="${CSS.escape(sid)}"]`);
  if (live && live.open) drawShots(live, st, sid);
}

function drawShots(box, st, sid) {
  const body = $("[data-shots-body]", box);
  if (!st.loaded) { body.innerHTML = `<p class="muted small">${st.error ? esc(st.error) : "Loading pictures…"}</p>`; return; }
  body.innerHTML = `<form class="shot-add" data-shot-form data-keep-typing>
      <input name="caption" maxlength="140" placeholder="Say what it is (optional)" value="${esc(st.caption)}" aria-label="Caption">
      ${st.events.length ? `<select name="event" aria-label="Event"><option value="">No event</option>${st.events.map((e) => `<option value="${e.id}"${String(e.id) === st.event ? " selected" : ""}>${esc(e.title)}</option>`).join("")}</select>` : ""}
      <label class="btnlink small primary">${icon("plus")}Add a screenshot<input type="file" accept="image/*" data-shot-file hidden></label>
    </form>
    ${st.list.length ? `<div class="shots">${st.list.map((p, i) => `<button class="shot" data-shot="${i}" aria-label="${esc(p.caption || "Screenshot")} by ${esc(p.author)}">
        <img src="${esc(p.thumb)}" alt="" loading="lazy"><span>${esc(p.caption || p.author)}</span></button>`).join("")}</div>`
      : `<p class="muted small">No screenshots yet. Share a build, a view or a funny moment.</p>`}
    ${st.more ? `<button class="small ghost" data-shot-more>Show older pictures</button>` : ""}`;
  const form = $("[data-shot-form]", body);
  form.oninput = () => { st.caption = form.elements.caption.value; if (form.elements.event) st.event = form.elements.event.value; };
  $("[data-shot-file]", form).onchange = async (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    const label = e.target.closest("label");
    label.classList.add("busy");
    try {
      const full = await shrinkTo(file, 2560, 0.88), thumb = await shrinkTo(file, 480, 0.8);
      const q = new URLSearchParams({ caption: st.caption });
      if (st.event) q.set("event_id", st.event);
      const shot = await upload("POST", `/api/play/${encodeURIComponent(sid)}/shots?${q}`, full);
      await upload("PUT", `/api/play/${encodeURIComponent(sid)}/shots/${shot.id}/thumb`, thumb).catch(() => {});
      st.caption = ""; st.event = "";
      toast("Shared");
      await fetchShots(box, st, sid);
    } catch (ex) { toast(ex.message, true); }
    label.classList.remove("busy");
  };
  body.querySelectorAll("[data-shot]").forEach((b) => (b.onclick = () => openShot(sid, st, Number(b.dataset.shot), box)));
  const more = $("[data-shot-more]", body);
  if (more) more.onclick = () => fetchShots(box, st, sid, true);
}

// Screenshots are made smaller in the browser before they're sent: a 4K PNG is 10+ MB.
function shrinkTo(file, maxSide, quality) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const k = Math.min(1, maxSide / Math.max(img.width, img.height));
      const c = document.createElement("canvas");
      c.width = Math.max(1, Math.round(img.width * k)); c.height = Math.max(1, Math.round(img.height * k));
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(img.src);
      c.toBlob((b) => (b ? resolve(b) : reject(new Error("Couldn't read that picture"))), "image/jpeg", quality);
    };
    img.onerror = () => reject(new Error("That isn't a picture this browser can open"));
    img.src = URL.createObjectURL(file);
  });
}

async function upload(method, path, blob) {
  const r = await fetch(path, { method, headers: { "X-Mudhut": "1", "Content-Type": blob.type || "application/octet-stream" }, credentials: "same-origin", body: blob });
  const data = (r.headers.get("content-type") || "").includes("json") ? await r.json() : {};
  if (!r.ok) throw new Error(data.detail || `Error ${r.status}`);
  return data;
}

// The big view: one picture at a time, with arrows (and arrow keys / swipes) to go through them.
function openShot(sid, st, i, box) {
  let dlg = $("#shot-dlg");
  if (!dlg) {
    dlg = document.createElement("dialog");
    dlg.id = "shot-dlg";
    dlg.className = "shot-dlg";
    document.body.append(dlg);
    dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
  }
  const show = (n) => {
    i = (n + st.list.length) % st.list.length;
    const p = st.list[i];
    dlg.innerHTML = `<button class="ghost small dlg-x" data-close aria-label="Close">${icon("x")}</button>
      <figure><img src="${esc(p.full)}" alt="${esc(p.caption || "Screenshot")}">
        <figcaption><b>${esc(p.caption || "Screenshot")}</b><span class="muted small">by ${esc(p.author)} · ${esc(dayAndClock(p.at))}</span>
          ${p.can_delete ? `<button class="linkbtn danger small" data-shot-del>${icon("trash")}Remove</button>` : ""}</figcaption></figure>
      ${st.list.length > 1 ? `<button class="shot-nav prev" data-step="-1" aria-label="Previous">‹</button><button class="shot-nav next" data-step="1" aria-label="Next">›</button>` : ""}`;
    $("[data-close]", dlg).onclick = () => dlg.close();
    dlg.querySelectorAll("[data-step]").forEach((b) => (b.onclick = () => show(i + Number(b.dataset.step))));
    const del = $("[data-shot-del]", dlg);
    if (del) del.onclick = async () => {
      if (!confirm("Remove this picture for everyone?")) return;
      try {
        await api("DELETE", `/api/play/${encodeURIComponent(sid)}/shots/${p.id}`);
        st.list.splice(i, 1);
        drawShots(box, st, sid);
        if (!st.list.length) dlg.close(); else show(i);
      } catch (e) { toast(e.message, true); }
    };
  };
  dlg.onkeydown = (e) => { if (e.key === "ArrowLeft") show(i - 1); if (e.key === "ArrowRight") show(i + 1); };
  let x0 = null;
  dlg.ontouchstart = (e) => { x0 = e.touches[0].clientX; };
  dlg.ontouchend = (e) => { if (x0 == null) return; const dx = e.changedTouches[0].clientX - x0; if (Math.abs(dx) > 50) show(i + (dx < 0 ? 1 : -1)); x0 = null; };
  show(i);
  if (!dlg.open) dlg.showModal();
}

// ---- Requests: ask the admin for a mod or a new server ---------------------------------
const sugDlg = $("#sug-dlg"), sugForm = $("#sug-form");
const SUG_STATE = { waiting: "Waiting", planned: "Planned", done: "Done", declined: "Not this time" };
const sugWhat = (r) => r.kind === "mod" ? "on " + esc(r.server) : r.kind === "problem" ? "problem on " + esc(r.server) : "new server or modpack";
const repliesHtml = (list) => (list || []).length ? `<ul class="sug-replies">${list.map((x) => `<li class="${x.admin ? "admin" : ""}"><b>${esc(x.author)}</b>${x.admin ? ` <span class="tag">admin</span>` : ""}<div>${esc(x.body)}</div></li>`).join("")}</ul>` : "";

async function renderMySuggestions() {
  let mine = [];
  try { mine = await api("GET", "/api/play/suggestions"); } catch { /* shown empty */ }
  $("#sug-mine").innerHTML = mine.map((r) => `<li class="sug-item"><div class="sug-top"><span><b>${esc(r.title)}</b>
      <span class="muted small">${sugWhat(r)}${r.mine ? "" : " · you backed this"}</span>
      ${r.reason ? `<br><span class="muted small">${esc(r.reason)}</span>` : ""}</span>
      <span class="sug-side"><span class="tag ${r.state === "done" ? "keep" : r.state === "declined" ? "warn" : ""}">${r.kind === "problem" && r.state === "done" ? "Fixed" : SUG_STATE[r.state] || r.state}</span>
      ${r.mine && (r.state === "waiting" || r.state === "planned") ? `<button type="button" class="small ghost" data-withdraw="${r.id}">Withdraw</button>` : ""}</span></div>
      ${repliesHtml(r.replies)}
      <form class="sug-reply" data-reply="${r.id}"><input name="body" maxlength="500" placeholder="Reply to the admin…" autocomplete="off" required><button class="small">Send</button></form></li>`).join("")
    || `<li class="muted small">Nothing yet.</li>`;
  $("#sug-mine").querySelectorAll("[data-reply]").forEach((f) => (f.onsubmit = async (e) => {
    e.preventDefault();
    try { await api("POST", `/api/play/suggestions/${f.dataset.reply}/replies`, { body: f.elements.body.value }); toast("Sent to the admin"); }
    catch (ex) { toast(ex.message, true); return; }
    renderMySuggestions();
  }));
  $("#sug-mine").querySelectorAll("[data-withdraw]").forEach((b) => (b.onclick = async () => {
    try { await api("DELETE", `/api/play/suggestions/${b.dataset.withdraw}`); } catch (e) { toast(e.message, true); }
    renderMySuggestions();
  }));
}

async function renderWanted() {
  let list = [];
  try { list = await api("GET", "/api/play/wanted"); } catch { /* hidden below */ }
  $("#sug-wanted-box").hidden = !list.length;
  $("#sug-wanted").innerHTML = list.map((w) => `<li><span><b>${esc(w.title)}</b>
      <span class="muted small">${sugWhat(w)} · ${w.votes} ${w.kind === "problem" ? (w.votes === 1 ? "has" : "have") + " this" : "want" + (w.votes === 1 ? "s" : "") + " it"}${w.state === "planned" ? " · planned" : ""}</span></span>
      <button type="button" class="small ${w.voted ? "ghost" : "primary"}" data-vote="${w.id}" data-on="${w.voted ? "1" : ""}">${w.voted ? "Backed - undo" : w.kind === "problem" ? "Me too" : "+1"}</button></li>`).join("");
  $("#sug-wanted").querySelectorAll("[data-vote]").forEach((b) => (b.onclick = async () => {
    try { await api(b.dataset.on ? "DELETE" : "POST", `/api/play/suggestions/${b.dataset.vote}/vote`); }
    catch (e) { toast(e.message, true); }
    renderWanted();
  }));
}

function openSuggest() {
  const pick = sugForm.elements.server_id;
  pick.innerHTML = (VIEW.servers || []).map((s) => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join("");
  const sync = () => {
    const k = sugForm.elements.kind.value;
    sugForm.querySelector("[data-sug-server]").hidden = k === "server";
    sugForm.querySelector("[data-sug-link]").hidden = k === "problem";
    $("[data-title-label]", sugForm).textContent = k === "problem" ? "What's wrong?" : "Name";
    sugForm.elements.title.placeholder = k === "problem" ? "e.g. Lag at spawn, or I lost my things" : k === "mod" ? "e.g. Create" : "e.g. A Skyblock modpack";
    sugForm.elements.note.placeholder = k === "problem" ? "When did it start, where, what happened?" : "";
    checkLink();
  };
  sugForm.elements.kind.onchange = sync;
  sugForm.elements.server_id.onchange = () => checkLink();
  sugForm.elements.link.oninput = () => { clearTimeout(VIEW.checkT); VIEW.checkT = setTimeout(checkLink, 450); };
  sync();
  sugForm.querySelector("[data-error]").textContent = "";
  renderMySuggestions();
  renderWanted();
  sugDlg.showModal();
}
// Before asking: does the pasted mod exist, and does it have a version for that server?
async function checkLink() {
  const f = sugForm.elements, box = $("[data-check]", sugForm), link = f.link.value.trim();
  if (f.kind.value !== "mod" || !/^https?:\/\//.test(link)) { box.hidden = true; return; }
  box.hidden = false; box.className = "mod-check"; box.innerHTML = `<span class="muted small">Checking…</span>`;
  let r;
  try { r = await api("GET", `/api/play/modcheck?server_id=${encodeURIComponent(f.server_id.value)}&link=${encodeURIComponent(link)}`); }
  catch (e) { box.innerHTML = `<span class="muted small">${esc(e.message)}</span>`; return; }
  if (f.link.value.trim() !== link) return;          // they kept typing
  box.className = "mod-check " + (r.fits === true ? "ok" : r.fits === false ? "bad" : "");
  box.innerHTML = r.ok ? `${r.icon ? `<img src="${esc(r.icon)}" alt="" loading="lazy">` : ""}<div><b>${esc(r.title)}</b>
      ${r.summary ? `<div class="muted small">${esc(r.summary)}</div>` : ""}<div class="small">${r.fits === true ? icon("check") : r.fits === false ? icon("alert") : ""}${esc(r.message)}</div></div>`
    : `<span class="small">${esc(r.message)}</span>`;
  if (r.ok && !f.title.value.trim()) f.title.value = r.title;
}
$("#sug-close").onclick = () => sugDlg.close();
sugDlg.addEventListener("click", (e) => { if (e.target === sugDlg) sugDlg.close(); });
$("#sug-btn").onclick = openSuggest;
sugForm.onsubmit = async (e) => {
  e.preventDefault();
  const f = sugForm.elements, err = sugForm.querySelector("[data-error]");
  const body = { kind: f.kind.value, server_id: f.kind.value === "server" ? "" : f.server_id.value, title: f.title.value,
                 link: f.link.value.trim(), note: f.note.value };
  let sent;
  try { sent = await api("POST", "/api/play/suggestions", body); }
  catch (ex) { err.textContent = ex.message; return; }
  err.textContent = ""; sugForm.reset();
  toast(sent.joined ? "Someone already asked for that - counted as your +1" : "Sent - the admin will see it");
  openSuggestRefresh();
};
function openSuggestRefresh() {
  sugForm.querySelector("[data-sug-server]").hidden = sugForm.elements.kind.value === "server";
  $("[data-check]", sugForm).hidden = true;
  renderMySuggestions();
  renderWanted();
}

// ---- people and profiles --------------------------------------------------------------
const peopleDlg = $("#people-dlg");
$("#people-close").onclick = () => peopleDlg.close();
peopleDlg.addEventListener("click", (e) => { if (e.target === peopleDlg) peopleDlg.close(); });
$("#people-btn").onclick = () => openPeople();
const seenText = (t) => !t ? "not seen yet" : agoText(t, Date.now() / 1000);

async function openPeople() {
  $("[data-title]", peopleDlg).textContent = "People";
  const body = $("[data-body]", peopleDlg);
  body.innerHTML = `<p class="muted">Loading…</p>`;
  if (!peopleDlg.open) peopleDlg.showModal();
  let list;
  try { list = await api("GET", "/api/play/people"); } catch (e) { body.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  VIEW.people = list;
  body.innerHTML = `<p class="muted small">Everyone who plays on a server with you. People who hide their statistics aren't listed.</p>
    <div class="people-grid">${list.map((p) => `<button type="button" class="person" data-person="${p.id}">
      <img src="${faceUrl(p.mc_name, 56)}" alt="" loading="lazy">
      <span class="p-name"><b>${esc(p.name)}</b>${p.you ? ` <span class="tag">you</span>` : ""}</span>
      <span class="muted small">${p.online_on.length ? `<span class="dot running" aria-hidden="true"></span> online on ${esc(p.online_on.join(", "))}` : esc(seenText(p.last_seen))}</span>
      <span class="small">${esc(fmtPlay(p.week_seconds))} this week</span></button>`).join("") || `<p class="muted">Nobody yet.</p>`}</div>`;
  body.querySelectorAll("[data-person]").forEach((b) => (b.onclick = () => openPerson(Number(b.dataset.person))));
}

async function openPersonByMc(mc) {
  let list = VIEW.people;
  try { list = list || await api("GET", "/api/play/people"); } catch { return; }
  VIEW.people = list;
  const p = list.find((x) => x.mc_name.toLowerCase() === mc.toLowerCase());
  if (p) { if (!peopleDlg.open) peopleDlg.showModal(); openPerson(p.id); }
  else toast(`${mc} keeps their statistics private`);
}

const BADGE_ICON = { regular: "clock", century: "chart", veteran: "check", miner: "pack", hunter: "alert", crafter: "gear",
                     explorer: "map", careful: "heart", worlds: "grid", ideas: "send" };
async function openPerson(id) {
  const body = $("[data-body]", peopleDlg);
  body.innerHTML = `<p class="muted">Loading…</p>`;
  let p;
  try { p = await api("GET", `/api/play/people/${id}`); } catch (e) { body.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  $("[data-title]", peopleDlg).textContent = "People";
  const t = p.totals, top = Math.max(3600, ...p.days.map((d) => d.seconds));
  // The world numbers only mean something when a world's stats file was read; play time always does.
  const facts = [["Play time", fmtPlay(t.play_seconds)], ...(p.worlds.length ? [["Blocks mined", statsNumber(t.blocks_mined)], ["Mobs defeated", statsNumber(t.mobs_killed)],
                 ["Items crafted", statsNumber(t.items_crafted)], ["Travelled", statsKm(t.distance_m)], ["Deaths", statsNumber(t.deaths)]] : [])];
  body.innerHTML = `<button type="button" class="linkbtn small" data-back>&larr; Everyone</button>
    <div class="prof-head"><img src="https://mc-heads.net/body/${encodeURIComponent(p.mc_name)}/90" alt="" class="prof-body" loading="lazy">
      <div><h3>${esc(p.name)} ${p.you ? `<span class="tag">you</span>` : ""}</h3>
        <p class="muted small">${esc(p.mc_name)} · ${p.online_on.length ? `<span class="dot running"></span> playing on ${esc(p.online_on.join(", "))}` : esc(seenText(p.last_seen))}
          ${p.first_day ? ` · playing since ${esc(new Date(p.first_day + "T12:00").toLocaleDateString([], { month: "long", year: "numeric" }))}` : ""}</p>
        <p class="small">${esc(p.servers.join(" · "))}</p>
        ${p.can_watch ? `<button class="small ${p.watching ? "ghost" : ""}" data-follow="${esc(p.mc_name)}" data-on="${p.watching ? "1" : ""}">${icon("mail")}${p.watching ? `Telling you when ${esc(p.name)} joins - stop` : `Tell me when ${esc(p.name)} joins`}</button>` : ""}</div></div>
    ${p.badges.length ? `<div class="badges">${p.badges.map((b) => `<span class="badge" title="${esc(b.why)}">${icon(BADGE_ICON[b.key] || "check")}<b>${esc(b.title)}</b><small>${esc(b.why)}</small></span>`).join("")}</div>` : ""}
    <h4>Last two weeks</h4>
    <div class="days" role="img" aria-label="Play time per day for the last 14 days">${p.days.map((d) => `<span title="${esc(new Date(d.day + "T12:00").toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" }))}: ${esc(fmtPlay(d.seconds))}"><i style="height:${Math.round(d.seconds / top * 100)}%"></i></span>`).join("")}</div>
    <p class="muted small">${esc(fmtPlay(p.week_seconds))} in the last 7 days</p>
    <dl class="stats-facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(String(v))}</dd></div>`).join("")}</dl>
    ${p.worlds.length > 1 ? `<h4>Per world</h4><table class="built"><thead><tr><th>World</th><th>Played</th><th>Mined</th><th>Deaths</th></tr></thead><tbody>${p.worlds.map((w) =>
      `<tr><td>${esc(w.server)}</td><td>${esc(fmtPlay(w.play_seconds))}</td><td>${statsNumber(w.blocks_mined)}</td><td>${statsNumber(w.deaths)}</td></tr>`).join("")}</tbody></table>` : ""}`;
  $("[data-back]", body).onclick = () => openPeople();
  const f = $("[data-follow]", body);
  if (f) f.onclick = async () => {
    try { await api("POST", "/api/play/watch", { kind: "friend", target: f.dataset.follow, on: !f.dataset.on }); toast(f.dataset.on ? "OK, you won't be told" : `We'll tell you when ${p.name} joins (at most every 3 hours)`); openPerson(id); }
    catch (e) { toast(e.message, true); }
  };
}

// Start once every script of the page has been read (the pages live in play-*.js, which load after this file).
window.addEventListener("DOMContentLoaded", () => {
  const invite = /^#invite=(.+)$/.exec(location.hash);
  if (invite) startInvite(decodeURIComponent(invite[1]));
  else if (location.pathname.startsWith("/join/")) showGate("#bad-link");   // server said 404
  else load();
  setInterval(() => { if (document.visibilityState === "visible") load(); }, 20000);
  // Coming back to this page - the Back button, or switching tabs - shows fresh data at
  // once. Otherwise the browser shows a frozen copy until the next 20-second refresh.
  window.addEventListener("pageshow", (e) => { if (e.persisted) load(); });
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") load(); });
});

document.addEventListener('click', async e => { if (!e.target.closest('[data-reopen-claim]')) return; try { await api('POST','/api/play/mc/claim'); await load(); } catch(ex) { toast(ex.message,true); } });


// World/player statistics deliberately omit current locations and dimensions.
const statsSelections = new Map();
const statsNumber=v=>Number(v||0).toLocaleString(undefined,{maximumFractionDigits:1});
function statsFacts(p) {
  return `<dl class="stats-facts">${[['Play time',fmtPlay(p.play_seconds)],['Deaths',statsNumber(p.deaths)],['Mobs killed',statsNumber(p.mobs_killed)],['Blocks mined',statsNumber(p.blocks_mined)],['Items crafted',statsNumber(p.items_crafted)],['Distance travelled',statsKm(p.distance_m)]].map(([k,v])=>`<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl>`;
}
function statsList(title,rows) {
  const top=Math.max(1,...rows.map(p=>p.value));
  return `<section class="st-list"><h4>${esc(title)}</h4>${rows.length ? `<ol>${rows.map(p=>`<li><span class="who">${esc(p.label || p.name)}</span><b>${statsNumber(p.value)}</b><i class="bar" style="width:${Math.max(3,Math.round(p.value/top*100))}%"></i></li>`).join('')}</ol>`:'<p class="muted small">No saved statistics yet.</p>'}</section>`;
}
const statsKm=v=>v>=10000?Math.round(v/1000).toLocaleString()+' km':v>=1000?statsNumber(v/1000)+' km':statsNumber(v)+' m';
const STATS_BOARDS=[['week_play_seconds','This week: most played',fmtPlay],['play_seconds','Most played, all time',fmtPlay],['blocks_mined','Most blocks mined',statsNumber],
  ['mobs_killed','Most mobs killed',statsNumber],['items_crafted','Most items crafted',statsNumber],['distance_m','Furthest travelled',statsKm],['deaths','Most deaths',statsNumber]];
const BOARD_SHOWN = 5;
function boardRows(rows, fmt, from, top) {
  return rows.map((r, i) => `<li class="rank${from + i < 3 ? ' r' + (from + i + 1) : ''}"><span class="pos">${from + i + 1}</span><span class="who">${esc(r.name)}</span><b>${esc(String(fmt(r.value)))}</b><i class="bar" style="width:${Math.max(3, Math.round(r.value / top * 100))}%"></i></li>`).join('');
}
function boardCard(title,rows,fmt) {
  if(!rows||!rows.length)return '';
  const top=Math.max(...rows.map(r=>r.value))||1, rest=rows.slice(BOARD_SHOWN);
  return `<section class="board"><h4>${esc(title)}</h4><ol>${boardRows(rows.slice(0, BOARD_SHOWN), fmt, 0, top)}</ol>`
    + (rest.length ? `<details class="board-more"><summary>Show ${rest.length} more</summary><ol>${boardRows(rest, fmt, BOARD_SHOWN, top)}</ol></details>` : '') + `</section>`;
}
// The built sizes of every dimension, tidy: the three main ones as a small table, a modded server's long tail folded away.
const MAIN_DIMS=['minecraft:overworld','minecraft:the_nether','minecraft:the_end'];
const dimName=id=>{const [ns,name]=String(id).includes(':')?String(id).split(':'):['',String(id)];const t=esc(name.replace(/_/g,' ')).replace(/(^|\s)([a-z])/g,(m,a,c)=>a+c.toUpperCase());return !ns||ns==='minecraft'?t:`${t} <span class="muted">(${esc(ns.replace(/_/g,' '))})</span>`;};
const bigArea=n=>n>=1e6?`${(n/1e6).toLocaleString(undefined,{maximumFractionDigits:1})} million`:statsNumber(n);
function statsBuilt(built) {
  if(!built.length) return '<p class="muted small">No recorded world-build sizes.</p>';
  const row=b=>`<tr><td>${dimName(b.dimension)}</td><td>${statsNumber(b.radius)}</td><td>${bigArea(b.area_blocks)}</td></tr>`;
  const table=rows=>`<table class="built"><thead><tr><th>Dimension</th><th>Radius</th><th>Area (blocks²)</th></tr></thead><tbody>${rows.map(row).join('')}</tbody></table>`;
  const main=MAIN_DIMS.map(id=>built.find(b=>b.dimension===id)).filter(Boolean), rest=built.filter(b=>!MAIN_DIMS.includes(b.dimension));
  return (main.length?table(main):'')+(rest.length?`<details class="more-boards"><summary>${rest.length} other dimension${rest.length===1?'':'s'}</summary>${table(rest)}</details>`:'');
}
function statsBoards(lb) {
  const main = STATS_BOARDS.slice(0, 3).map(([k,t,f])=>boardCard(t,lb[k],f)).join('');
  const more = STATS_BOARDS.slice(3).map(([k,t,f])=>boardCard(t,lb[k],f)).join('')+
    Object.entries(lb.furthest||{}).map(([dim,rows])=>boardCard(`Furthest explored: ${dim.replace(/^minecraft:/,'').replace(/_/g,' ')}`,rows,v=>statsNumber(v)+' blocks')).join('');
  if (!main && !more) return `<h4>Leaderboards</h4><p class="muted small">Nothing to rank yet. Boards fill in as people play.</p>`;
  return `<h4>Leaderboards</h4><div class="boards">${main}</div>`
    + (more ? `<details class="boards-more"><summary>More leaderboards</summary><div class="boards">${more}</div></details>` : '');
}
const DIST_WORDS={walk:'Walked',fly:'Flew',swim:'Swam',elytra:'Glided'};
function statsDistances(p) {
  const bits=Object.entries(p.distances_m || {}).filter(([k,v])=>v>0).map(([k,v])=>`${DIST_WORDS[k]||esc(k)} <b>${statsKm(v)}</b>`);
  return bits.length?`<p class="st-note">${bits.join(' · ')}</p>`:'';
}
async function bindStats(section) {
  const sid=section.dataset.statsServer, content=$('[data-stats-content]',section);
  const selection=statsSelections.get(sid) || {tab:'world',person:null};
  statsSelections.set(sid,selection);
  let data;
  try {data=await api('GET',`/api/play/${encodeURIComponent(sid)}/stats`);}catch(e){content.textContent=e.message;return;}
  if (!section.isConnected) return;
  const show=tab=>{
    selection.tab=tab; selection.person=null;
    section.querySelectorAll('[data-stats-tab]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.statsTab===tab)));
    if(tab==='world' && !data.totals.players && !(data.top_mined||[]).length && !(data.top_killed||[]).length) {
      // a world nobody has played in yet: one line, not a page of zeros and empty lists
      content.innerHTML=`<p class="muted">Nothing recorded yet. Numbers show up here once someone has played and the world has saved (about every five minutes).</p><h4>Built dimensions</h4><p class="muted small">Recorded sizes; these do not verify that every chunk is complete.</p>`+statsBuilt(data.built);
    } else if(tab==='world') {
      content.innerHTML=statsFacts(data.totals)+statsDistances(data.totals)+`<p class="muted small">${data.totals.players} recorded players, including anonymous hidden activity. Saved data refreshes about every five minutes.</p>`+
        `<div class="st-lists">`+statsList('Top mined blocks',data.top_mined)+statsList('Top killed mobs',data.top_killed)+`</div>`+
        statsBoards(data.leaderboards)+
        `<p class="muted small">${esc(data.exploration_note)}</p><h4>Built dimensions</h4><p class="muted small">Recorded sizes; these do not verify that every chunk is complete.</p>`+statsBuilt(data.built);
    } else {
      const PAGE=25, listState={q:'',shown:PAGE};
      const person=p=>`<li><button class="a-link" data-player-stats="${esc(p.id)}">${esc(p.name)}${p.hidden?' (hidden; admin view)':''}</button><span class="pl-played">${esc(fmtPlay(p.play_seconds))}</span><span class="muted small">last seen ${p.last_seen?esc(new Date(p.last_seen*1000).toLocaleDateString([],{day:'numeric',month:'short'})):'not recorded'}</span></li>`;
      const drawList=()=>{
        const q=listState.q.trim().toLowerCase(), all=data.players.filter(p=>!q||p.name.toLowerCase().includes(q)), shown=all.slice(0,listState.shown);
        $('[data-pl-list]',content).innerHTML=(shown.map(person).join('')||`<li class="muted small">${data.players.length?'Nobody matches that name.':'No saved players yet.'}</li>`);
        const more=$('[data-pl-more]',content);
        more.hidden=all.length<=shown.length; more.textContent=`Show ${Math.min(PAGE,all.length-shown.length)} more (${all.length-shown.length} left)`;
        $('[data-pl-count]',content).textContent=all.length===data.players.length?`${all.length} players, most played first`:`${all.length} of ${data.players.length} players`;
        content.querySelectorAll('[data-player-stats]').forEach(bindPerson);
      };
      content.innerHTML=`<div class="pl-tools" data-keep-typing><input type="search" data-pl-q placeholder="Find a player" aria-label="Find a player" autocomplete="off"><span class="muted small" data-pl-count></span></div><ul class="stats-players" data-pl-list></ul><button class="x-btn" data-pl-more hidden></button>`;
      $('[data-pl-q]',content).oninput=e=>{listState.q=e.target.value;listState.shown=PAGE;drawList();};
      $('[data-pl-more]',content).onclick=()=>{listState.shown+=PAGE;drawList();};
      function bindPerson(b){ b.onclick=async()=>{
        try {
          selection.person=b.dataset.playerStats;
          const p=await api('GET',`/api/play/${encodeURIComponent(sid)}/stats/players/${encodeURIComponent(b.dataset.playerStats)}`);
          content.innerHTML=`<button class="a-link st-back" data-stats-back>&larr; Back to players</button><h3>${esc(p.name)}</h3>`+statsFacts(p)+statsDistances(p)+
            `<div class="st-lists">`+statsList('Top mined blocks',p.top_mined)+statsList('Top killed mobs',p.top_killed)+statsList('Items crafted',p.top_crafted)+`</div>`+
            `<h4>Advancements (${p.advancement_count})</h4><ul class="st-plain">${p.advancements.map(a=>`<li>${esc(a.label)} · ${a.at?esc(new Date(a.at*1000).toLocaleString()):'date not recorded'}</li>`).join('')||'<li>No completed advancements recorded.</li>'}</ul>`+
            `<h4>Furthest sampled reach</h4><ul class="st-plain">${Object.entries(p.furthest).map(([dim,v])=>`<li>${esc(dim)}: ${statsNumber(v)} blocks</li>`).join('')||'<li>No exploration samples recorded.</li>'}</ul><p class="muted small">${esc(p.exploration_note)}</p>`+`<div class="st-lists">`+statsList('Mod statistics',p.mod_stats)+`</div>`;
          $('[data-stats-back]',content).onclick=()=>show('players');
        }catch(e){toast(e.message,true);}
      }; }
      drawList();
    }
    if(data.notes.length)content.insertAdjacentHTML('beforeend',`<p class="muted small">${data.notes.map(esc).join(' · ')}</p>`);
  };
  section.querySelectorAll('[data-stats-tab]').forEach(b=>b.onclick=()=>show(b.dataset.statsTab));
  const tab=selection.tab,person=selection.person;
  show(tab);
  if(tab==='players' && person) {
    const b=Array.from(content.querySelectorAll('[data-player-stats]')).find(b=>b.dataset.playerStats===person);
    if(b)await b.onclick();
  }
}


// ---- Manage panel: what a server manager can do for the servers they were given ----------
const manageOpen = new Set();
const manageUi = new Map();   // server id -> drafts, search results and open sections: survives the panel being redrawn
const manageState = (sid) => {
  if (!manageUi.has(sid)) manageUi.set(sid, { sub: new Set(), plan: null, planBody: null, upd: null, verOpen: false, mcList: null, mc: null, loaders: null, loader: "",
    pack: null, packErr: "", source: "modrinth", q: "", hits: null, cf: null, timer: 0, busy: false,
    adopt: null, checking: false, planErr: "", updDraft: { loader: true, mods: true, minecraft: "" }, opName: "" });
  return manageUi.get(sid);
};
const fmtSize = (b) => b == null ? "" : b >= 1073741824 ? (b / 1073741824).toFixed(1) + " GB" : b >= 1048576 ? Math.round(b / 1048576) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB";
const MANAGE_LOADERS = ["FABRIC", "QUILT", "NEOFORGE", "FORGE"];
const PENDING_NAMES = { version: "Minecraft version", loader_version: "Loader version", type: "Server type", custom_mods: "Mod list", pack_source: "Modpack",
  pack_label: "Pack name", memory_gb: "Memory", whitelist_enabled: "Whitelist", "(never applied)": "Server not created yet" };
const pendingNames = (keys) => [...new Set(keys.map((k) => PENDING_NAMES[k] || k.replace(/_/g, " ")))].join(", ");

// A button that may need a "players are online" yes/no: asks the server, and only asks the person if it says so.
async function sendConfirmable(send) {
  try { await send(false); return true; }
  catch (e) {
    if (!/Confirm to continue/.test(e.message)) throw e;
    if (!confirm(e.message.replace(" Confirm to continue.", "") + "\n\nGo ahead?")) return false;
    await send(true);
    return true;
  }
}

function manageSub(ui, key, title, inner, badge = "") {
  return `<details class="manage-sub" data-sub="${key}"${ui.sub.has(key) ? " open" : ""}><summary>${esc(title)}${badge ? ` <span class="tag">${esc(badge)}</span>` : ""}</summary>${inner}</details>`;
}

function renderManagePending(m) {
  const p = m.settings.pending;
  if (!p.length) return "";
  const first = p.includes("(never applied)");
  return `<section class="manage-pending" role="status"><h4>${first ? "Not started yet" : "Changes waiting"}</h4>
    <p>${first ? "This server has never been set up." : `Waiting to be applied: <b>${esc(pendingNames(p))}</b>.`}
      Applying restarts the server${m.settings.backup_before_apply ? " and takes a backup first" : ""}.</p>
    <button class="primary" data-apply>Apply changes (restarts the server${m.settings.backup_before_apply ? ", backs up first" : ""})</button></section>`;
}

function renderManageOps(m, ui) {
  const inner = `<ul class="manage-list">${m.ops.map((p) => `<li><span>${esc(p.name)}</span><button class="ghost small" data-op-remove="${esc(p.uuid)}" data-name="${esc(p.name)}" aria-label="Remove ${esc(p.name)} as operator">Remove</button></li>`).join("") || '<li class="muted small">No operators.</li>'}</ul>
    <form data-op-add class="manage-add"><input name="name" value="${esc(ui.opName)}" placeholder="Minecraft name" maxlength="16" autocapitalize="off" autocomplete="off" aria-label="Minecraft name" required><button type="submit">Make operator</button></form>
    <p class="muted small">Operators can run any command in the game, including changing other players' items and game rules. Only add people you trust.</p>`;
  return manageSub(ui, "ops", "Operators", inner, String(m.ops.length));
}

function renderManageVersion(m, ui) {
  const s = m.settings, loaderType = MANAGE_LOADERS.includes(String(s.type).toUpperCase());
  const now = `<p><b>${esc(String(s.type).toLowerCase())}</b> · Minecraft <b>${esc(s.version)}</b>${loaderType ? ` · loader <b>${esc(s.loader_version || "newest for this version")}</b>` : ""}</p>`;
  if (["modrinth", "curseforge", "packwiz"].includes(s.pack_source)) {
    return manageSub(ui, "version", "Version", `${now}<p class="muted small">This server follows a published modpack, and the pack decides its version. Ask the admin to change the pack.</p>`);
  }
  let pick = `<div class="manage-actions"><button data-ver-open>Change version…</button></div>`;
  if (ui.verOpen) {
    const mcs = ui.mcList || [], want = ui.mc || s.version;
    const mcOpts = (mcs.includes(s.version) ? mcs : [s.version, ...mcs]).map((v) => `<option value="${esc(v)}"${v === want ? " selected" : ""}>${esc(v)}${v === s.version ? " (current)" : ""}</option>`).join("");
    let loaderPick = "";
    if (loaderType) {
      const list = ui.loaders || [];
      const keep = want === s.version && s.loader_version && !list.some((l) => l.id === s.loader_version);
      loaderPick = `<label>Loader<select data-ver-loader${ui.loaders ? "" : " disabled"}>
        <option value="">Recommended - locked in when you Apply</option>
        ${keep ? `<option value="${esc(s.loader_version)}"${ui.loader === s.loader_version ? " selected" : ""}>${esc(s.loader_version)} (current)</option>` : ""}
        ${list.map((l) => `<option value="${esc(l.id)}"${l.id === ui.loader ? " selected" : ""}>${esc(l.label)}${l.recommended && !/recommended/.test(l.label) ? " - recommended" : ""}${l.id === s.loader_version ? " (current)" : ""}</option>`).join("")}</select></label>`;
    }
    const changed = want !== s.version || ui.loader !== (s.loader_version || "");
    pick = `<div class="manage-form">
      <label>Minecraft version<select data-ver-mc${ui.mcList ? "" : " disabled"}>${mcOpts}</select></label>${loaderPick}
      ${want !== s.version ? `<p class="callout">Moving to Minecraft ${esc(want)} <b>upgrades the world</b>, and a world cannot go back to an older version by itself.${s.custom_pack ? " Your mods are made for one Minecraft version, so press Update all mods under Mods afterwards." : ""} Nothing happens until you apply the change${m.settings.backup_before_apply ? ", and a backup is taken first" : ""}.</p>` : ""}
      <div class="manage-actions"><button class="primary" data-ver-save${changed && ui.mcList ? "" : " disabled"}>Save version</button><button class="ghost" data-ver-cancel>Cancel</button></div></div>`;
  }
  return manageSub(ui, "version", "Version", `${now}${pick}`);
}

// What an update check found: what changes, in a table that fits a phone.
function renderManagePlan(p) {
  if (!p.supported) return `<div class="callout">${esc(p.reason)}</div>`;
  if (!p.applied || p.pending) return `<div class="callout">Apply the pending changes first, then check again.</div>`;
  const rows = [];
  if (p.loader) rows.push(`<tr><td>Loader</td><td>${esc(p.loader.current)}</td><td>${esc(p.loader.new)}</td></tr>`);
  if (p.new_minecraft) rows.push(`<tr><td>Minecraft</td><td>${esc(p.minecraft)}</td><td>${esc(p.new_minecraft)}</td></tr>`);
  const mods = p.mods.map((x) => `<tr><td>${esc(x.title)}</td><td>${esc(x.from)}</td><td>${esc(x.to)}</td></tr>`).join("");
  const errs = p.mod_errors.length ? `<div class="callout">${p.mod_errors.map((x) => `${esc(x.title)}: ${esc(x.error)}`).join("<br>")}</div>` : "";
  const notes = p.notes.map((n) => `<p class="muted small">${esc(n)}</p>`).join("");
  const newer = (p.newer || []).length ? `<h5>Newer Minecraft versions</h5><div class="manage-table-wrap"><table class="manage-table"><tbody>${p.newer.map((v) => `<tr><td><b>${esc(v.version)}</b></td><td>${v.ready
    ? "✅ Ready: the loader and every mod have a build" : `⏳ ${v.blocked_by.length ? `Waiting on ${esc(v.blocked_by.join(", "))}` : esc(v.reason)}`}</td>
    <td>${v.ready ? `<button data-upd-move="${esc(v.version)}">See the changes</button>` : ""}</td></tr>`).join("")}</tbody></table></div>
    <p class="muted small">Moving upgrades the world, so it is never done automatically.</p>` : "";
  if (!p.has_changes) return `<p>The loader and mods are up to date for Minecraft ${esc(p.minecraft)}.</p>${errs}${notes}${newer}`;
  return `<div class="manage-table-wrap"><table class="manage-table"><thead><tr><th>What</th><th>Now</th><th>New</th></tr></thead><tbody>${rows.join("")}</tbody></table></div>
    ${p.mods.length ? `<details class="manage-sub-inner"><summary>${p.mods.length} mod update${p.mods.length === 1 ? "" : "s"}</summary><div class="manage-table-wrap"><table class="manage-table"><thead><tr><th>Mod</th><th>Now</th><th>New</th></tr></thead><tbody>${mods}</tbody></table></div></details>` : ""}
    ${errs}${notes}
    <div class="manage-actions"><button class="primary" data-upd-go>Update everything</button></div>${newer}`;
}

function manageUpdateText(last) {
  const when = last.at ? new Date(last.at * 1000).toLocaleString() : "";
  const text = {
    "updated": "Updated and running.",
    "rolled back": "The update did not start, so the previous version was put back and is running." +
      (last.world_restored ? " The world was restored from the backup taken just before the update." : " The world was not touched by the rollback."),
    "rolled back by admin": "Rolled back.",
    "rollback failed": "The update failed AND the automatic rollback failed. The server is left stopped. A backup from just before the update is kept. Tell the admin.",
    "interrupted": last.note || "Mudhut stopped part-way through this update. Check the server, then roll back if needed.",
    "updating": "An update is in progress.",
    "rolling back": "Putting the previous version back…",
  }[last.state] || last.state;
  return `${when ? esc(when) + " · " : ""}${esc(text)}`;
}

function renderManageUpdates(m, ui) {
  const note = m.settings.update_note;
  const u = ui.upd || {};
  const last = u.last, avail = u.available;
  if (note) return manageSub(ui, "updates", "Updates", `<p class="muted small">${esc(note)}</p>`);
  const bad = last && ["rollback failed", "rolled back", "interrupted"].includes(last.state);
  const canRoll = last && ["updated", "interrupted", "rollback failed"].includes(last.state);
  const b = ui.updDraft;
  const inner = `<p class="muted small">Check what is newer for the loader and mods. Nothing changes until you press Update. A backup is taken first, nobody can be online, and if the updated server does not start the old version is put back automatically.</p>
    ${avail && avail.has ? `<p><span class="update-mark"></span> Updates are available${avail.loader ? ` (loader ${esc(avail.loader)})` : ""}${avail.mods ? `, ${avail.mods} mod${avail.mods === 1 ? "" : "s"}` : ""}.</p>` : ""}
    <div class="manage-form">
      <label class="check"><input type="checkbox" data-upd-loader${b.loader ? " checked" : ""}> Loader</label>
      <label class="check"><input type="checkbox" data-upd-mods${b.mods ? " checked" : ""}> Mods</label>
      <label>Also move to Minecraft version (optional)<input data-upd-mc value="${esc(b.minecraft)}" placeholder="stay on ${esc(m.settings.version)}" maxlength="40" autocapitalize="off" autocomplete="off"></label>
      <p class="muted small">A Minecraft version change upgrades the world. If the server fails to start afterwards, the world is restored from the backup.</p>
      <div class="manage-actions"><button class="primary" data-upd-check${ui.checking ? " disabled" : ""}>Check for updates</button></div></div>
    <div data-upd-plan>${ui.checking ? '<p class="muted">Checking…</p>' : ui.planErr ? `<div class="callout bad-callout">${esc(ui.planErr)}</div>` : ui.plan ? renderManagePlan(ui.plan) : ""}</div>
    <h5>Last update</h5>${last ? `${bad ? `<div class="callout bad-callout">${manageUpdateText(last)}</div>` : `<p>${manageUpdateText(last)}</p>`}
      ${last.error ? `<p class="muted small">First error: ${esc(last.error)}</p>` : ""}
      ${canRoll ? `<div class="manage-actions"><button data-upd-rollback>Roll back this update</button></div>` : ""}` : '<p class="muted small">No updates have been run from Mudhut yet.</p>'}`;
  return manageSub(ui, "updates", "Updates", inner, avail && avail.has ? "available" : "");
}

// "Use the mods already on this server" inside the Mods section. State lives in ui.adopt: {state: loading|ready|error, pv, error, busy}.
const ADOPT_SOURCES = { modrinth: "Modrinth", curseforge: "CurseForge" };
function renderManageAdopt(ui) {
  const a = ui.adopt;
  if (!a) return "";
  if (a.state === "loading") return `<div class="callout small" data-adopt-box>Reading the mods on the server…</div>`;
  if (a.state === "error") return `<div class="callout bad-callout" data-adopt-box>${esc(a.error)}<div class="manage-actions"><button data-adopt-look>Try again</button><button class="ghost" data-adopt-cancel>Close</button></div></div>`;
  const pv = a.pv, n = (k, one, many) => `${k} ${k === 1 ? one : many}`;
  if (!pv.available) return `<div class="callout" data-adopt-box>${esc(pv.reason)}<div class="manage-actions"><button class="ghost" data-adopt-cancel>Close</button></div></div>`;
  if (pv.checked === false) {
    return `<div class="callout bad-callout" data-adopt-box>${esc(pv.error)}<p class="muted small">${n(pv.found, "jar is", "jars are")} in the mods folder; none was checked. Nothing was changed.</p>
      <div class="manage-actions"><button data-adopt-look>Try again</button><button class="ghost" data-adopt-cancel>Close</button></div></div>`;
  }
  const row = (m) => `<li class="mod-row"><span class="mod-text"><b>${esc(m.title)}</b> <span class="muted small">${esc(m.version_number)}</span>
      <span class="tag">${esc(ADOPT_SOURCES[m.source] || m.source)}</span>
      ${m.role === "dependency" ? `<span class="tag">dependency</span> <span class="muted small">needed by ${esc(m.needed_by.join(", "))}</span>` : ""}
      ${m.library && m.role !== "dependency" ? `<span class="tag">library</span>` : ""}
      ${m.channel !== "release" ? `<span class="tag warn">${esc(m.channel)}</span>` : ""}
      <span class="muted small">file: ${esc(m.filename)}</span>
      ${m.renamed_to ? `<span class="muted small">Apply will call it ${esc(m.renamed_to)}</span>` : ""}
      ${m.note ? `<span class="muted small">${esc(m.note)}</span>` : ""}</span></li>`;
  const left = (x) => `<li class="mod-row"><span class="mod-text">${esc(x.name)}
      ${x.title ? `<span class="muted small">${esc(x.title)} ${esc(x.version_number)}</span>` : ""}<span class="muted small">${esc(x.reason || "")}</span></span></li>`;
  return `<div class="callout" data-adopt-box><b>Found ${n(pv.found, "jar", "jars")}: ${pv.recognised} recognised, ${pv.unrecognised} not.</b>
    ${pv.found ? "" : `<p class="muted small">There are no jar files in the mods folder${pv.already_in_pack ? " that are not already in the pack" : ""}.</p>`}
    ${pv.recognised ? `<ul class="mod-list">${pv.mods.map(row).join("")}</ul>` : ""}
    ${pv.left_alone.length ? `<h5>Not recognised, will be left alone</h5><p class="muted small">These stay in the mods folder exactly as they are.</p><ul class="mod-list">${pv.left_alone.map(left).join("")}</ul>` : ""}
    ${pv.also_needed && pv.also_needed.length ? `<p class="small">Applying will also add what these need: ${pv.also_needed.map((d) => `<b>${esc(d.title)}</b> (for ${esc(d.needed_by.join(", "))})`).join(", ")}.</p>` : ""}
    ${(pv.notes || []).map((x) => `<p class="muted small">${esc(x)}</p>`).join("")}
    <div class="manage-actions">${pv.recognised ? `<button class="primary" data-adopt-go${a.busy ? " disabled" : ""}>Adopt these mods</button>` : ""}<button class="ghost" data-adopt-cancel>Close</button></div>
    <p class="muted small">Each is saved on the exact version found. ${pv.switches_to_own_pack ? "This server will switch to a build-your-own pack. " : ""}No restart: the change waits for Apply.</p></div>`;
}
const adoptOffer = (label) => `<div class="manage-actions"><button data-adopt-look>${label}</button></div>`;
// end adopt render

function renderManageMods(m, ui) {
  if (!m.settings.custom_pack) {
    const ad = m.settings.adopt || {};
    return manageSub(ui, "mods", "Mods", `<p class="muted small">This server's mods are managed outside the pack editor, so the admin looks after them. Tell them what you would like added or removed.</p>
      ${ad.available ? `<p class="muted small">Or let Mudhut read the mods already on the server and manage them from here.</p>${adoptOffer("Use the mods already on this server")}${renderManageAdopt(ui)}`
        : ad.reason ? `<p class="muted small">${esc(ad.reason)}</p>` : ""}`);
  }
  const p = ui.pack;
  if (!p) return manageSub(ui, "mods", "Mods", ui.packErr ? `<p class="error">${esc(ui.packErr)}</p><div class="manage-actions"><button data-pack-retry>Try again</button></div>` : `<p class="muted small">Loading the pack…</p>`);
  const bad = new Map(p.problems.map((x) => [x.project_id, x.problem]));
  const byId = new Map(p.mods.map((x) => [x.project_id, x]));
  const picked = p.mods.filter((x) => !x.auto), extra = p.mods.filter((x) => x.auto);
  const row = (x) => `<li class="mod-row${bad.has(x.project_id) ? " bad" : ""}">
      <span class="mod-text"><b>${esc(x.title)}</b> <span class="muted small">${esc(x.version_number)}</span>
        ${x.channel && x.channel !== "release" ? `<span class="tag warn" title="There's no full release of this mod for this Minecraft version yet">${esc(x.channel)}</span>` : ""}
        ${x.server === "unsupported" ? `<span class="tag">players only</span>` : x.client === "unsupported" ? `<span class="tag">server only</span>` : ""}
        ${x.source === "curseforge" ? `<span class="tag">CurseForge</span>` : ""}${x.download_blocked ? ` <span class="tag warn">manual download required</span>` : ""}
        ${x.required_by.length ? `<span class="muted small">needed by ${esc(x.required_by.map((id) => byId.get(id)?.title || id).join(", "))}</span>` : ""}
        ${bad.has(x.project_id) ? `<span class="error small">${esc(bad.get(x.project_id))}</span>` : ""}</span>
      <span class="mod-btns">
        <span class="mod-extra" data-mod-extra="${esc(x.project_id)}"></span>
        <label class="check small" title="Minimaps, shaders, zoom...: players get it, the server doesn't"><input type="checkbox" data-side="${esc(x.project_id)}"${x.server === "unsupported" ? " checked" : ""}><span>Players only</span></label>
        ${x.required_by.length ? "" : `<button class="small ghost" data-del="${esc(x.project_id)}" data-name="${esc(x.title)}" aria-label="Remove ${esc(x.title)}">Remove</button>`}
      </span></li>`;
  const hits = ui.hits;
  const hitRow = (h) => {
    const picking = ui.cf && ui.cf.project === h.id;
    const inPack = p.mods.some((x) => x.project_id === (ui.source === "curseforge" ? "cf-" + h.id : h.id));   // live, so removing a mod frees its Add button
    return `<li><button data-add="${esc(h.id)}"${inPack || picking ? " disabled" : ""}><span><b>${esc(h.title)}</b>${h.server === "unsupported" ? ` <span class="tag">players only</span>` : ""}${h.blocked ? ` <span class="tag warn">manual download</span>` : ""}<small>${esc(h.summary)}</small></span>
      <span class="muted small">${inPack ? "in the pack" : "Add"}</span></button>
      ${picking ? `<div class="manage-add"><select data-cf-file aria-label="CurseForge file">${ui.cf.files.map((f) => `<option value="${esc(f.id)}">${esc(f.name)} (${esc(f.channel)})${f.blocked ? " - manual download" : ""}</option>`).join("")}</select><button data-cf-add>Add file</button></div>` : ""}</li>`;
  };
  const inner = `${p.problems.length ? `<div class="callout bad-callout">${p.problems.length} mod problem${p.problems.length === 1 ? "" : "s"} for <b>${esc(p.type.toLowerCase())} ${esc(p.minecraft)}</b>. Press <b>Update all mods</b> to get matching files, or remove them. Apply waits until they are sorted.</div>` : ""}
    ${p.changed && p.mods.length ? `<p class="callout">The mod list has changed. Apply the changes (at the top) to put it on the server.</p>` : ""}
    ${p.stale && p.stale.length ? `<div class="callout"><b>${p.stale.length} old mod file${p.stale.length === 1 ? "" : "s"} on the server ${p.stale.length === 1 ? "is" : "are"} not in this pack.</b>
      ${p.adopt && p.adopt.available ? `If ${p.stale.length === 1 ? "it was" : "they were"} added by hand, Mudhut can read ${p.stale.length === 1 ? "it" : "them"} and add what it recognises, on the same versions. ${adoptOffer("Use the mods already on this server")}`
        : `Ask the admin to review ${p.stale.length === 1 ? "it" : "them"} before you update or apply.`}</div>` : ""}
    ${p.adopt && p.adopt.available && !p.stale.length && !p.mods.length && p.adopt.jars ? `<div class="callout"><b>${p.adopt.jars} mod file${p.adopt.jars === 1 ? " is" : "s are"} already on this server.</b> ${adoptOffer("Use the mods already on this server")}</div>` : ""}
    ${renderManageAdopt(ui)}
    ${p.manual && p.manual.length ? `<div class="callout"><b>${p.manual.length} mod${p.manual.length === 1 ? "" : "s"} must be downloaded by hand</b> because the author blocks automatic downloads. Tell the admin: ${p.manual.map((x) => esc(x.title)).join(", ")}.</div>` : ""}
    <div class="manage-actions">${p.mods.length ? `<button data-pack-update>Update all mods</button>` : ""}</div>
    <p class="muted small">${p.mods.length} mod${p.mods.length === 1 ? "" : "s"} · ${esc(p.type.toLowerCase())} ${esc(p.minecraft)}</p>
    <ul class="mod-list">${picked.map(row).join("") || '<li class="muted small">No mods yet. Search below to add some.</li>'}</ul>
    ${extra.length ? `<details class="manage-sub-inner"><summary>${extra.length} added because other mods need them</summary><ul class="mod-list">${extra.map(row).join("")}</ul></details>` : ""}
    <div data-pack-report>${ui.packReport ? ui.packReport : ""}</div>
    <h5>Add a mod</h5>
    <form data-mod-search class="manage-form"><select name="source" aria-label="Mod source"><option value="modrinth"${ui.source === "modrinth" ? " selected" : ""}>Modrinth</option><option value="curseforge"${ui.source === "curseforge" ? " selected" : ""}>CurseForge</option></select>
      <input name="q" value="${esc(ui.q)}" placeholder="Search mods for ${esc(p.type.toLowerCase())} ${esc(p.minecraft)}" aria-label="Search mods" maxlength="100" required><button type="submit">Search</button></form>
    ${hits ? `<ul class="pack-list">${hits.map(hitRow).join("") || "<li class='muted small'>No mods found for this version.</li>"}</ul>` : ""}`;
  return manageSub(ui, "mods", "Mods", inner, String(p.mods.length));
}

function renderManage(m, ui) {
  const sv = m.server, st = sv.state, running = st === "running", busy = !!sv.job && sv.job.state === "running";
  const who = sv.online && sv.online.players ? sv.online.players : [];
  const recs = m.health.recommendations;
  return `
      <section><h4>Status</h4><p><b>${esc(({ running: "Running", exited: "Stopped", missing: "Not created", restarting: "Restarting" })[st] || st)}</b>
        ${running ? ` · ${who.length ? esc(who.join(", ")) + " online" : "nobody online"}` : ""}${busy ? ` · <span class="muted">${esc(sv.job.kind)} in progress…</span>` : ""}</p>
        <div class="manage-actions">
          <button data-power="start" ${running || busy ? "disabled" : ""}>Start</button>
          <button data-power="restart" ${!running || busy ? "disabled" : ""}>Restart</button>
          <button data-power="stop" ${!running || busy ? "disabled" : ""}>Stop</button>
          <button data-backup ${busy ? "disabled" : ""}>Back up now</button></div></section>
      ${renderManagePending(m)}
      <section><h4>Health: ${esc(m.health.status)}</h4>${recs.length ? `<ul>${recs.map((r) => `<li><b>${esc(r.title)}</b>${r.why ? ` <span class="muted small">${esc(r.why)}</span>` : ""}</li>`).join("")}</ul>` : '<p class="muted small">Nothing needs attention.</p>'}
        <p class="muted small">Memory and the other settings are for the admin. Tell them what you see here.</p></section>
      <section><h4>Whitelist ${m.whitelist_on ? "" : '<span class="muted small">(off: anyone can join)</span>'}</h4>
        <ul class="manage-list">${m.whitelist.map((p) => `<li><span>${esc(p.name)}</span><button class="ghost small" data-wl-remove="${esc(p.uuid)}" data-name="${esc(p.name)}" aria-label="Remove ${esc(p.name)}">Remove</button></li>`).join("") || '<li class="muted small">Empty.</li>'}</ul>
        <form data-wl-add class="manage-add"><input name="name" placeholder="Minecraft name" maxlength="16" autocapitalize="off" autocomplete="off" aria-label="Minecraft name" required><button type="submit">Add</button></form></section>
      <section class="manage-subs">${renderManageOps(m, ui)}${renderManageVersion(m, ui)}${renderManageUpdates(m, ui)}${renderManageMods(m, ui)}</section>
      <section><h4>Backups</h4>${m.backups.length ? `<ul class="manage-list">${m.backups.map((b) => `<li><span>${esc(new Date(b.created_at * 1000).toLocaleString())} <span class="muted small">${esc(b.kind)}</span></span><span class="muted small">${esc(b.state === "ok" ? fmtSize(b.size) : b.state)}</span></li>`).join("")}</ul>` : '<p class="muted small">No backups yet.</p>'}
        <p class="muted small">Restoring or deleting backups is for the admin.</p></section>
      <section><h4>Recent log</h4><button data-log>Show last 200 lines</button><pre class="manage-log" data-log-out hidden></pre></section>`;
}

async function bindManage(box) {
  const sid = box.dataset.manageServer, body = $("[data-manage-body]", box), ui = manageState(sid);
  const url = (p = "") => `/api/play/${encodeURIComponent(sid)}/manage${p}`;
  box.addEventListener("toggle", () => { box.open ? manageOpen.add(sid) : manageOpen.delete(sid); if (box.open) draw(true); });
  // Run something, say it worked, then redraw. A failure is shown and the panel left as it is.
  const act = async (fn, okMsg) => { try { const r = await fn(); if (okMsg) toast(okMsg); await draw(true); return r; } catch (e) { toast(e.message, true); } };
  // What someone has typed or ticked but not sent yet, kept so a redraw puts it back.
  body.addEventListener("input", (e) => {
    const t = e.target;
    if (t.matches("[data-upd-mc]")) ui.updDraft.minecraft = t.value;
    else if (t.matches("[data-upd-loader]")) ui.updDraft.loader = t.checked;
    else if (t.matches("[data-upd-mods]")) ui.updDraft.mods = t.checked;
    else if (t.matches("[data-mod-search] [name=q]")) ui.q = t.value;
    else if (t.matches("[data-mod-search] [name=source]")) ui.source = t.value;
    else if (t.matches("[data-op-add] [name=name]")) ui.opName = t.value;
  });
  let drawing = false, again = null;
  // force=false is the background refresh: it never rebuilds the panel under someone who is typing or choosing.
  async function draw(force = false, keepPack = false) {
    if (!box.open) return;
    if (drawing) { if (force) again = [true, keepPack]; return; }   // an answer is on its way: draw once more when it lands
    const a = document.activeElement;
    if (!force && a && body.contains(a) && /^(INPUT|SELECT|TEXTAREA)$/.test(a.tagName)) return schedule();
    drawing = true;
    try {
      let m;
      try { m = await api("GET", url()); } catch (e) { body.innerHTML = `<p class="error">${esc(e.message)}</p>`; schedule(); return; }
      // The 3-second job poll only asks for the overview; update and pack data are re-read after the person's own action or when a job finishes.
      const running = !!m.server.job && m.server.job.state === "running";
      const fresh = force || (ui.busy && !running) || !ui.upd;
      const extra = [];
      if (fresh) extra.push(api("GET", url("/updates")).then((r) => { ui.upd = r; }, () => { ui.upd = ui.upd || {}; }));
      if (fresh && !keepPack && m.settings.custom_pack && ui.sub.has("mods") && !ui.packErr) extra.push(fetchPack());
      await Promise.all(extra);
      if (!box.isConnected) return;
      const inDialog = body.closest("dialog")?.id === "srv-dlg";
      const scrolled = body.closest("dialog") ? body.closest("dialog").scrollTop : 0;
      body.innerHTML = renderManage(m, ui);
      if (inDialog) restoreDlgScroll();
      else if (body.closest("dialog")) body.closest("dialog").scrollTop = scrolled;
      bindSections(m);
      ui.busy = running;
      schedule();
    } finally { drawing = false; if (again) { const [f, k] = again; again = null; draw(f, k); } }
  }
  // While a job (apply, update, backup) runs, look again every few seconds so the buttons come back by themselves.
  function schedule() {
    clearTimeout(ui.timer);
    if (ui.busy && box.open) ui.timer = setTimeout(() => { if (box.isConnected) draw(false); }, 3000);
  }
  const fetchPack = () => api("GET", url("/pack")).then((r) => { ui.pack = r; ui.packErr = ""; }, (e) => { ui.packErr = e.message; });
  const jobSaid = (what) => () => { toast(what); ui.busy = true; setTimeout(() => draw(false), 1500); };

  function bindSections(m) {
    $$("[data-power]", body).forEach((b) => (b.onclick = async () => {
      const action = b.dataset.power;
      b.disabled = true;
      try { if (await sendConfirmable((confirmed) => api("POST", url(`/power/${action}`), { confirm: confirmed }))) { toast(action[0].toUpperCase() + action.slice(1) + " sent"); setTimeout(() => draw(false), 2500); return; } }
      catch (e) { toast(e.message, true); }
      b.disabled = false;
    }));
    const ap = $("[data-apply]", body);
    if (ap) ap.onclick = async () => {
      ap.disabled = true;
      try { if (await sendConfirmable((confirmed) => api("POST", url("/apply"), { confirm: confirmed }))) { jobSaid("Applying - the server restarts")(); return; } }
      catch (e) { toast(e.message, true); }
      ap.disabled = false;
    };
    $("[data-backup]", body).onclick = () => act(() => api("POST", url("/backup")), "Backup started");
    $$("[data-wl-remove]", body).forEach((b) => (b.onclick = () => { if (confirm(`Remove ${b.dataset.name} from the whitelist?`)) act(() => api("DELETE", url(`/whitelist/${encodeURIComponent(b.dataset.wlRemove)}`)), "Removed"); }));
    $("[data-wl-add]", body).onsubmit = (e) => { e.preventDefault(); const name = e.target.elements.name.value.trim(); if (name) act(() => api("POST", url("/whitelist"), { name }), "Added"); };
    $("[data-log]", body).onclick = async (e) => {
      const out = $("[data-log-out]", body);
      try { const r = await api("GET", url("/logs?tail=200")); out.textContent = r.text; out.hidden = false; out.scrollTop = out.scrollHeight; e.target.textContent = "Refresh log"; }
      catch (ex) { toast(ex.message, true); }
    };
    $$("details[data-sub]", body).forEach((d) => d.addEventListener("toggle", () => {
      const was = ui.sub.has(d.dataset.sub);
      d.open ? ui.sub.add(d.dataset.sub) : ui.sub.delete(d.dataset.sub);
      if (d.open && !was && d.dataset.sub === "mods" && m.settings.custom_pack && !ui.pack && !ui.packErr) fetchPack().then(() => draw(true, true));   // the section already says "Loading the pack…"
    }));
    const retry = $("[data-pack-retry]", body);
    if (retry) retry.onclick = () => { ui.packErr = ""; fetchPack().then(() => draw(true, true)); };
    bindOps(); bindVersion(m); bindUpdates(m); bindMods(m); bindAdopt(m);
  }

  function bindOps() {
    $$("[data-op-remove]", body).forEach((b) => (b.onclick = () => { if (confirm(`Take operator rights away from ${b.dataset.name}?`)) act(() => api("DELETE", url(`/ops/${encodeURIComponent(b.dataset.opRemove)}`)), "Removed as operator"); }));
    const f = $("[data-op-add]", body);
    if (f) f.onsubmit = (e) => {
      e.preventDefault();
      const name = e.target.elements.name.value.trim();
      if (!name) return;
      if (confirm(`Make ${name} an operator? They will be able to run any command in the game.`)) act(() => api("POST", url("/ops"), { name }), `${name} is now an operator`);
    };
  }

  function bindVersion(m) {
    const s = m.settings, open = $("[data-ver-open]", body);
    const loadLoaders = async (mc) => {
      ui.loaders = null; ui.loader = mc === s.version ? (s.loader_version || "") : "";
      if (!MANAGE_LOADERS.includes(String(s.type).toUpperCase())) return;
      try { ui.loaders = (await api("GET", url(`/versions?mc=${encodeURIComponent(mc)}`))).loaders; } catch (e) { ui.loaders = []; toast(e.message, true); }
    };
    if (open) open.onclick = async () => {
      open.disabled = true;
      ui.verOpen = true; ui.mc = s.version; ui.mcList = null;
      try { ui.mcList = (await api("GET", url("/versions"))).minecraft; } catch (e) { toast(e.message, true); ui.verOpen = false; await draw(true); return; }
      await loadLoaders(s.version);
      await draw(true);
    };
    const mcSel = $("[data-ver-mc]", body);
    if (mcSel) mcSel.onchange = async () => { ui.mc = mcSel.value; await loadLoaders(ui.mc); await draw(true); };
    const lSel = $("[data-ver-loader]", body);
    if (lSel) lSel.onchange = () => { ui.loader = lSel.value; $("[data-ver-save]", body).disabled = false; };
    const cancel = $("[data-ver-cancel]", body);
    if (cancel) cancel.onclick = () => { ui.verOpen = false; ui.mcList = ui.loaders = null; draw(true); };
    const save = $("[data-ver-save]", body);
    if (save) save.onclick = async () => {
      save.disabled = true;
      try {
        await api("PUT", url("/version"), { version: ui.mc || s.version, loader_version: ui.loader || "" });
        ui.verOpen = false; ui.mcList = ui.loaders = null;
        toast("Saved - apply the change to use it");
        await draw(true);
      } catch (e) { toast(e.message, true); save.disabled = false; }
    };
  }

  function bindUpdates(m) {
    const check = $("[data-upd-check]", body);
    if (!check) return;
    const want = () => ({ loader: $("[data-upd-loader]", body).checked, mods: $("[data-upd-mods]", body).checked, minecraft: $("[data-upd-mc]", body).value.trim() });
    check.onclick = async () => {
      ui.planBody = want(); ui.updDraft = { ...ui.planBody }; ui.plan = null; ui.planErr = ""; ui.checking = true;
      await draw(true);   // shows "Checking…"; the answer lands in ui.plan so a redraw in between cannot lose it
      try { ui.plan = await api("POST", url("/updates/check"), ui.planBody); } catch (e) { ui.planErr = e.message; }
      ui.checking = false;
      await draw(true);
    };
    $("[data-upd-mc]", body).onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); check.click(); } };
    body.querySelectorAll("[data-upd-move]").forEach((b) => b.onclick = () => { $("[data-upd-mc]", body).value = b.dataset.move; check.click(); });
    const go = $("[data-upd-go]", body);
    if (go) go.onclick = async () => {
      const p = ui.plan;
      const world = p.new_minecraft ? "\n\nThis changes the Minecraft version, so the world is upgraded. If the server fails to start, the world is restored from the backup." : "";
      if (!confirm(`Update now?\n\nA backup is taken first. Nobody can be online. If the updated server does not start, the previous version is put back automatically.${world}`)) return;
      go.disabled = true;
      try { await api("POST", url("/updates/apply"), { ...ui.planBody, digest: p.digest }); ui.plan = null; jobSaid("Update started")(); }
      catch (e) { toast(e.message, true); go.disabled = false; }
    };
    const rb = $("[data-upd-rollback]", body);
    if (rb) rb.onclick = () => rollback();
    async function rollback() {
      const mc = ui.upd.last.mc_changed;
      if (!confirm(mc ? "Roll back? The Minecraft version change is undone and the world is restored from before the update, so progress since then is lost."
        : "Roll back to the previous loader and mods?\n\nThis does NOT undo changes the new mods already made to the world (blocks, items, saved data).")) return;
      const restore = !mc && confirm("Also put the world back as it was before the update?\n\nOK = restore the world (progress since the update is lost; a backup of the current world is taken first).\nCancel = keep the world as it is now.");
      try { await api("POST", url("/updates/rollback"), { confirm_world: !!(mc || restore), restore_world: restore }); jobSaid("Rolling back")(); }
      catch (e) { toast(e.message, true); }
    }
  }

  // Look at the mods already on the server, then adopt them. The preview is kept in ui.adopt so a redraw puts it back.
  function bindAdopt(m) {
    const look = async () => {
      if (ui.adopt && ui.adopt.state === "loading") return;          // a double click or the second button: one look at a time
      ui.adopt = { state: "loading" };
      await draw(true, true);
      try { ui.adopt = { state: "ready", pv: await api("GET", url("/pack/adopt/preview")) }; }
      catch (e) { ui.adopt = { state: "error", error: e.message }; }
      await draw(true, true);
    };
    $$("[data-adopt-look]", body).forEach((b) => (b.onclick = look));
    $$("[data-adopt-cancel]", body).forEach((b) => (b.onclick = () => { ui.adopt = null; draw(true, true); }));
    const go = $("[data-adopt-go]", body);
    if (go) go.onclick = async () => {
      go.disabled = true;
      try {
        const r = await api("POST", url("/pack/adopt"), { digest: ui.adopt.pv.digest });
        ui.adopt = null; ui.pack = null;
        toast(`${r.adopted.length} mod${r.adopted.length === 1 ? "" : "s"} added - Apply the changes (at the top) when you are ready`);
        await draw(true);
      } catch (e) { toast(e.message, true); go.disabled = false; }
    };
  }

  function bindMods(m) {
    if (!m.settings.custom_pack || !ui.pack) return;
    // A change to the pack: show the pack the server sent back, then refresh the rest without asking for the pack again.
    const call = async (method, path, data) => {
      try { const r = await api(method, url(path), data); ui.pack = r; ui.packReport = ""; return r; }
      catch (e) { toast(e.message, true); return null; }
    };
    $$("[data-del]", body).forEach((b) => (b.onclick = async () => {
      if (!confirm(`Remove ${b.dataset.name} from the pack?`)) return;
      b.disabled = true;
      const r = await call("DELETE", `/pack/mods/${encodeURIComponent(b.dataset.del)}`);
      if (r) { toast(`Removed ${r.removed.join(", ")}`); await draw(true, true); } else b.disabled = false;
    }));
    $$("[data-side]", body).forEach((c) => (c.onchange = async () => {
      const r = await call("POST", `/pack/mods/${encodeURIComponent(c.dataset.side)}/side`, { client_only: c.checked });
      if (r) await draw(true, true); else c.checked = !c.checked;
    }));
    const upd = $("[data-pack-update]", body);
    if (upd) upd.onclick = async () => {
      upd.disabled = true;
      const r = await call("POST", "/pack/update");
      if (!r) { upd.disabled = false; return; }
      const moved = r.report.filter((x) => x.to), failed = r.report.filter((x) => x.error);
      ui.packReport = `<div class="callout small">${moved.length ? `Updated: ${moved.map((x) => `<b>${esc(x.title)}</b> ${esc(x.from)} → ${esc(x.to)}`).join(", ")}.` : "Everything is already up to date."}
        ${failed.length ? `<br><span class="error">No matching file for: ${failed.map((x) => esc(x.title)).join(", ")}</span>` : ""}
        ${moved.length ? "<br>Apply the changes (at the top) to use them." : ""}</div>`;
      await draw(true, true);
    };
    const form = $("[data-mod-search]", body);
    form.onsubmit = async (e) => {
      e.preventDefault();
      ui.source = e.target.elements.source.value; ui.q = e.target.elements.q.value.trim(); ui.cf = null;
      try { ui.hits = await api("GET", url(`/pack/search?source=${ui.source}&q=${encodeURIComponent(ui.q)}`)); }
      catch (ex) { toast(ex.message, true); return; }
      await draw(true, true);
    };
    $$("[data-add]", body).forEach((b) => (b.onclick = async () => {
      b.disabled = true;
      const id = b.dataset.add;
      if (ui.source === "curseforge") {
        try {
          const files = await api("GET", url(`/pack/curseforge/${encodeURIComponent(id)}/files`));
          if (!files.length) throw new Error("No matching files for this version and loader");
          ui.cf = { project: id, files };
          await draw(true, true);
        } catch (ex) { toast(ex.message, true); b.disabled = false; }
        return;
      }
      const r = await call("POST", "/pack/mods", { project: id, source: "modrinth", file_id: "" });
      if (r) { toast(`Added ${r.added.join(", ")}`); await draw(true, true); } else b.disabled = false;
    }));
    const cfAdd = $("[data-cf-add]", body);
    if (cfAdd) cfAdd.onclick = async () => {
      cfAdd.disabled = true;
      const id = ui.cf.project;
      const r = await call("POST", "/pack/mods", { project: id, source: "curseforge", file_id: $("[data-cf-file]", body).value });
      if (r) { toast(`Added ${r.added.join(", ")}`); ui.cf = null; await draw(true, true); } else cfAdd.disabled = false;
    };
  }
  if (box.open) draw(true);
}
