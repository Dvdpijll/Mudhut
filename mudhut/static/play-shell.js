"use strict";
// The frame around every player page: the top bar, the bar along the bottom, and which page is showing
// (the home page, one world, or a world's setup page). The page bodies are in play-home.js, play-world.js and
// play-setup.js; the helpers they share (api, icons, builders) are in play.js.

const HAS_SETUP = ["modrinth", "curseforge", "packwiz", "loader"];     // join kinds that have a setup page
const hasSetup = (s) => HAS_SETUP.includes(s.join.kind) || !!s.personal_extras;
const WORLD_SECTIONS = ["join", "chat", "places", "shots", "stats"];

const faceImg = (name, size = 24) => `<img class="face" src="${faceUrl(name, size * 2)}" width="${size}" height="${size}" alt="" title="${esc(name)}" loading="lazy">`;

// '' | '#home' -> home, '#foundry' -> that world, '#foundry/join' -> the world at its Join part, '#foundry/setup' -> setup.
// A '#invite=' link is for the sign-in form and leaves the page alone.
function parseRoute(hash) {
  const h = String(hash || "").replace(/^#/, "");
  if (!h || h === "home" || h.startsWith("invite=")) return { kind: "home" };
  const [raw, sub = ""] = h.split("/");
  let id = raw;
  try { id = decodeURIComponent(raw); } catch { /* keep the raw text */ }
  if (sub === "setup") return { kind: "setup", id };
  return { kind: "world", id, section: WORLD_SECTIONS.includes(sub) ? sub : "" };
}

// The one button that gets a player going: set the world up, or (for a world with nothing to install) how to join.
function installAction(s) {
  const id = encodeURIComponent(s.id), k = s.join.kind;
  if (!hasSetup(s)) return { label: "How to join", href: `#${id}/join` };
  if (!HAS_SETUP.includes(k)) return { label: "Client extras", href: `#${id}/setup` };
  return { label: k === "loader" ? `Install ${(LOADER_LINKS[s.join.loader] || [cap(s.join.loader)])[0]}` : "Install modpack", href: `#${id}/setup` };
}

// "Forge 1.20.1, 107 mods": what a player needs on their own computer.
function needsLine(s) {
  const t = String(s.type || "").toLowerCase();
  const loader = ["fabric", "quilt", "forge", "neoforge"].includes(t) ? cap(t) : "";
  const ver = s.version === "LATEST" ? "latest" : s.version;
  return `${loader || "Vanilla"} ${ver}${s.mods ? `, ${s.mods} mods` : ""}`;
}

// "3 playing of 10", or "Asleep, wakes when you join".
function stateLine(s) {
  const ph = phaseOf(s);
  if (s.state === "running" && ph !== "starting") {
    const n = (s.players && s.players.online) || 0, max = (s.players && s.players.max) || s.max_players || 10;
    return n ? `${n} playing of ${max}` : "Online, nobody on";
  }
  const [, text, sub] = phaseRow(s);
  return sub ? `${text}, ${sub.charAt(0).toLowerCase()}${sub.slice(1)}` : text;
}

// Prism's Add Instance > Import takes a link, so a pack with a file shows it ready to copy.
const prismLinkHtml = (url) => `<div class="st-addr st-link"><span class="mono" data-prism-url>${esc(url)}</span><button type="button" data-copy="${esc(url)}" data-prism-copy aria-label="Copy the pack link">${icon("copy")} Copy link</button></div>`;

// What the bar's main button does on the setup page itself.
function setupAction(s, href) {
  const j = s.join;
  if (s.personal_extras && !s.mine) return { label: s.mineError ? "Reload to load your extras" : "Loading your extras…", href: null };
  if (s.ui?.install === "auto" && s.mine?.enabled && s.mine?.client?.download !== "zip" && j.kind === "modrinth" && s.mine?.client?.auto_update !== false)
    return { label: "View automatic setup", href: `#${encodeURIComponent(s.id)}/setup`, install: true };
  if (s.mine?.client?.download === "zip") return { label: "Download extras ZIP", href, download: true };
  if (j.kind === "curseforge") return { label: "Open the pack page", href: j.page, ext: true };
  if (j.kind === "packwiz") return { label: "Open the pack file", href: j.page, ext: true };
  if (j.kind === "loader") return { label: `Get ${(LOADER_LINKS[j.loader] || [cap(j.loader)])[0]}`, href: (LOADER_LINKS[j.loader] || [])[1], ext: true };
  return { label: "Download for Prism", href: href || j.download, download: true };
}

function barHtml(s, opts = {}) {
  const act = opts.setup ? setupAction(s, opts.href) : installAction(s);
  const [cls] = phaseRow(s);
  const button = act.href
    ? `<a class="x-bar-btn" href="${esc(act.href)}"${act.ext ? ` target="_blank" rel="noopener"` : ""}${act.download ? " download data-pack-dl" : ""}${act.install ? " data-install-help" : ""}>${icon(act.install ? "link" : opts.setup ? "download" : "pack")} ${esc(act.label)}</a>`
    : `<button class="x-bar-btn" disabled>${icon("download")} ${esc(act.label)}</button>`;
  return `<div class="x-wrap">
    <a class="x-bar-w" href="#${encodeURIComponent(s.id)}"><span class="pic x-bar-pic">${cover(s)}</span><span>${opts.label ? `<em>${esc(opts.label)}</em>` : ""}<b>${esc(s.name)}</b>
      <small><span class="dot ${cls}"></span> ${esc(stateLine(s))}</small></span></a>
    <span class="x-bar-v"><small>Needs</small>${esc(needsLine(s))}</span>
    <span class="x-bar-addr"><span class="mono">${esc(s.address)}</span><button type="button" data-copy="${esc(s.address)}">${icon("copy")} Copy address</button></span>
    ${button}</div>`;
}

// A star for one world: filled when it is a favourite. Not drawn at all for the admin's preview.
function favButton(s, me) {
  if (me.admin) return "";
  const on = (me.favourites || []).includes(s.id);
  return `<button type="button" class="a-fav${on ? " on" : ""}" data-fav="${esc(s.id)}" aria-pressed="${on}" aria-label="${on ? "Remove" : "Add"} ${esc(s.name)} ${on ? "from" : "to"} favourites" title="Favourite">${icon("star")}</button>`;
}

// Click on a star: it changes at once, and goes back with a message if the server says no.
async function toggleFavourite(id, me) {
  const had = (me.favourites || []).includes(id);
  const set = (on) => {
    me.favourites = on ? [...new Set([...(me.favourites || []), id])] : (me.favourites || []).filter((x) => x !== id);
    document.querySelectorAll(`[data-fav="${id}"]`).forEach((b) => {
      b.setAttribute("aria-pressed", String(on));
      b.classList.toggle("on", on);
    });
  };
  set(!had);
  try {
    const r = await api(had ? "DELETE" : "PUT", `/api/play/favourites/${encodeURIComponent(id)}`);
    me.favourites = r.favourites;
  } catch (e) { set(had); toast(e.message, true); return false; }
  return true;
}

const Shell = (() => {
  let state = null, view = "", viewId = "", homeY = 0, userY = 0, restoring = false, wired = false, pendingScroll = "";

  const modules = () => ({ home: Home, world: World, setup: Setup });

  // The page keeps its place when it is redrawn under the reader (the 20 second refresh). A rebuild makes the
  // page momentarily shorter, which would clamp the scroll position, so it is put back after the rebuild and
  // remembered only from real scrolling.
  function restoreScroll() {
    restoring = true;
    scrollTo(0, userY);
    requestAnimationFrame(() => { scrollTo(0, userY); requestAnimationFrame(() => { restoring = false; }); });
  }
  const rebuilt = (fn) => { fn(); restoreScroll(); };

  function chrome(data) {
    const me = data.me, servers = data.servers;
    const week = yourTime(servers).week;
    $("#hi").innerHTML = `${faceImg(me.mc_name || me.name, 22)}<b>${esc(me.name)}</b>${week >= 60 ? `<span class="muted">${esc(fmtPlay(week))} this week</span>` : ""}`
      + (me.admin ? `<a class="x-btn" href="/">Admin</a>`
                  : `<button class="x-btn ghost" id="acct-btn" title="Your account">${icon("user")}<span class="hide-sm">Account</span></button>`);
    if ($("#acct-btn")) $("#acct-btn").onclick = () => openAccount(me);
    $("#events-btn").hidden = !servers.length;
    $("#people-btn").hidden = !servers.length;
    $("#sug-btn").hidden = !!me.admin || !servers.length;
    $("#admin-note").hidden = !me.admin;
    $("#admin-note").innerHTML = `<div class="b-text">${icon("users")}<span>You're previewing the player page as the admin. You see every world.</span></div>`;
    const notice = $("#play-notice");
    notice.hidden = !data.notice;
    notice.innerHTML = data.notice ? `<div class="b-text">${icon("alert")}<span>${esc(data.notice)}</span></div>` : "";
    const needName = !me.admin && !me.mc_uuid;
    $("#mc-note").hidden = !needName;
    if (needName) {
      $("#mc-note").innerHTML = `${icon("user")}<span><b>Add your Minecraft name</b> so you can be let onto the servers.</span>
        <button class="x-btn" data-mc-top>Add it</button>`;
      $("[data-mc-top]").onclick = () => openMc(me);
    }
  }

  function setBar(s, opts) {
    const bar = $("#bar");
    if (!s) { bar.hidden = true; bar.innerHTML = ""; return; }
    bar.innerHTML = barHtml(s, opts);
    bar.hidden = false;
    Scenes.paintAll(bar);
    bindActions(bar);
    const help = bar.querySelector("[data-install-help]");
    if (help) help.onclick = (e) => { e.preventDefault(); $("[data-install-panel]")?.scrollIntoView({ block: "start" }); };
  }

  function clear() {
    ["home", "world", "setup"].forEach((k) => { const el = $("#" + k); el.hidden = true; el.innerHTML = ""; });
    const bar = $("#bar"); bar.hidden = true; bar.innerHTML = "";
    state = null; view = ""; viewId = "";
    const m = modules();
    Object.values(m).forEach((x) => x.reset && x.reset());
    history.replaceState(null, "", location.pathname + location.search);
  }

  function scrollToSection(section, smooth) {
    const el = section && document.getElementById(section);
    if (!el) return false;
    el.scrollIntoView({ block: "start", behavior: smooth && !matchMedia("(prefers-reduced-motion: reduce)").matches ? "smooth" : "auto" });
    return true;
  }

  function show() {
    const route = parseRoute(location.hash);
    const servers = state.servers;
    let want = route.kind, server = null;
    if (want !== "home") server = servers.find((s) => s.id === route.id) || null;
    if (want === "setup" && server && !hasSetup(server)) {
      history.replaceState(null, "", `#${encodeURIComponent(server.id)}/join`);
      want = "world"; route.section = "join";
    }
    const name = want === "home" ? "home" : want === "setup" && server ? "setup" : "world";
    const key = name + ":" + (route.id || "");
    const switched = key !== viewId;
    if (switched && view === "home") homeY = userY;
    ["home", "world", "setup"].forEach((k) => {
      const el = $("#" + k);
      el.hidden = k !== name;
      if (k !== name && el.innerHTML) { el.innerHTML = ""; modules()[k].reset && modules()[k].reset(); }
    });
    if (switched) userY = name === "home" ? homeY : 0;
    $("#nav-worlds").classList.toggle("on", true);
    if (name === "home") {
      Home.render(state);
      const b = state.bar && servers.find((s) => s.id === state.bar.server_id);
      setBar(b, { label: state.bar && state.bar.label });
    } else if (name === "setup") {
      Setup.render(server, state);
      setBar(Setup.context(server), { setup: true, href: Setup.link(server) });
    } else if (server) {
      World.render(server, state, route.section);
      setBar(server);
    } else {
      World.notFound();
      setBar(null);
    }
    view = name; viewId = key;
    if (switched) {
      if (name === "world" && route.section) scrollToSection(route.section, false) || scrollTo(0, 0);
      else if (pendingScroll && name === "home") { scrollToSection(pendingScroll, false); pendingScroll = ""; }
      else restoreScroll();
    }
  }

  function onHash() {
    if (!state) return;
    const route = parseRoute(location.hash);
    // Moving between the parts of the world already open only scrolls; nothing is redrawn.
    if (view === "world" && route.kind === "world" && viewId === "world:" + route.id) {
      World.mark(route.section);
      if (!scrollToSection(route.section || "join", true)) scrollTo(0, 0);
      return;
    }
    show();
  }

  function wire() {
    if (wired) return;
    wired = true;
    window.addEventListener("hashchange", onHash);
    window.addEventListener("scroll", () => { if (!restoring) userY = scrollY; }, { passive: true });
    document.addEventListener("click", (e) => {
      const f = e.target.closest("[data-fav]");
      if (!f || !state) return;
      e.preventDefault();
      toggleFavourite(f.dataset.fav, state.me).then((ok) => { if (ok) refresh(); });
    });
    $("#nav-worlds").onclick = (e) => { e.preventDefault(); go(""); };
    $("#events-btn").onclick = () => {
      if (view === "home") { scrollToSection("coming-up", true); return; }
      pendingScroll = "coming-up"; go("");
    };
  }

  function render(data) {
    state = data;
    wire();
    $("#gate").hidden = true;
    chrome(data);
    show();
  }

  const refresh = () => { if (state) render(state); };
  const go = (hash) => { const h = hash ? (hash.startsWith("#") ? hash : "#" + hash) : "#home"; if (location.hash === h) onHash(); else location.hash = h; };

  return { render, refresh, go, bar: setBar, clear, rebuilt, restoreScroll, installAction, needsLine, parseRoute, favButton, barHtml,
           get state() { return state; } };
})();
