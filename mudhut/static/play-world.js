"use strict";
// One world as a page of its own: its picture, how to get set up, chat, places, screenshots and statistics,
// with who is on and the facts about it down the side.

const NOT_HERE = "This link doesn't lead to a world you can play on. If someone sent it to you, ask them to get an admin to let you in.";

// The status line's sentence about the world itself.
function statusSentence(s) {
  switch (phaseOf(s)) {
    case "running": return "It's running. Join any time.";
    case "starting": return "It's starting up. Join in a minute.";
    case "asleep": return "It's asleep, and wakes up about 20 seconds after you join.";
    case "stopped": return s.can_wake ? "It's switched off. You can start it." : "It's switched off. Ask an admin to switch it on.";
    case "held": return "The admin is fixing a problem with it, so it won't let you in yet.";
    case "restarting": return "It's restarting. Give it a minute.";
    default: return "The admin is still setting this one up.";
  }
}

function statusHtml(s, me) {
  const ph = phaseOf(s), ok = ["running", "starting", "asleep", "restarting"].includes(ph);
  const access = me.admin || !s.whitelist_on ? "" : s.you_whitelisted ? `You're on the whitelist as <b>${esc(me.mc_name)}</b>. ` : "";
  const wake = s.can_wake ? ` <button type="button" class="x-btn wake" data-wake="${esc(s.id)}">${icon("play")}${ph === "asleep" ? "Wake it now" : "Start it"}</button>` : "";
  const notice = canJoin(s, me) ? "" : accessNotice(s, me);
  return `${notice}<p class="x-wl${ok ? "" : " warn"}">${icon(ok ? "check" : "clock")} ${access}${esc(statusSentence(s))}${wake}${watchButton(s, me)}</p>`;
}

const loaderName = (s) => ["fabric", "quilt", "forge", "neoforge"].includes(String(s.type).toLowerCase()) ? cap(String(s.type).toLowerCase()) : "";

// "Get ready to play": nothing to install, or two ways to set up.
function readyHtml(s) {
  const j = s.join, act = Shell.installAction(s), loader = loaderName(s) || cap(j.loader);
  if (j.kind === "vanilla") {
    if (s.personal_extras) return `<div class="x-plain"><b>No required modpack.</b> Join with the matching Minecraft version, or add client-only mods, shaders and resource packs. <a class="a-btn" href="#${encodeURIComponent(s.id)}/setup">Client extras</a></div>`;
    return `<div class="x-plain"><b>Nothing to install.</b> Open the normal Minecraft launcher${s.version && s.version !== "LATEST" ? ` on ${esc(s.version)}` : ""}, go to Multiplayer, Add Server and paste the address from the bar below.</div>`;
  }
  if (!HAS_SETUP.includes(j.kind)) {
    return `<div class="x-plain">This server runs its own pack for Minecraft <b>${esc(s.version)}</b>. Ask the admin which launcher or pack to install, then go to Multiplayer, Add Server and paste the address from the bar below.</div>`;
  }
  const [lname, lurl] = LOADER_LINKS[(j.loader || String(s.type).toLowerCase())] || [loader, ""];
  const pack = j.kind !== "loader";
  const intro = `${esc(s.name)} runs ${esc(loader || "Minecraft")} ${esc(s.loader_version || s.version)}${s.mods ? ` with ${s.mods} mods` : ""} on Minecraft ${esc(s.version)}. Pick one way to set it up.`;
  const prism = j.kind === "curseforge"
    ? `<li>Install ${PRISM} or the <a href="https://www.curseforge.com/download/app" target="_blank" rel="noopener">CurseForge app</a>.</li>
       <li>Open <a href="${esc(j.page)}" target="_blank" rel="noopener">this exact pack version</a> and press Install.</li><li>Press Launch, then Multiplayer, Add Server, and paste the address.</li>`
    : `<li>Install ${PRISM} and sign in with your Microsoft account.</li>
       <li>${j.kind === "modrinth" && j.download ? `Press <b>Add Instance</b>, then <b>Import</b>, and paste this link:${prismLinkHtml(j.download)}` : pack ? "Download the modpack and drag the file into Prism." : `Make an instance with ${esc(lname)} for Minecraft ${esc(s.version)}.`}</li>
       <li>Press Launch, then Multiplayer, Add Server, and paste the address.</li>`;
  const hand = `<li>Install ${lurl ? `<a href="${esc(lurl)}" target="_blank" rel="noopener">${esc(lname)}</a>` : esc(lname)} for Minecraft ${esc(s.version)}${s.loader_version ? ` (${esc(s.loader_version)})` : ""}.</li>
    ${pack && j.download ? `<li>Download the pack file and open it with a tool that reads <span class="mono">.mrpack</span> files, such as the Modrinth App.</li>` : pack ? `<li>Install the pack from its page.</li>` : ""}
    <li>Start the ${esc(lname)} profile, then Multiplayer, Add Server.</li>`;
  return `<p class="muted">${intro}</p><div class="aw-ways">
    <div class="aw-way rec"><h3>With Prism Launcher <span>Easiest</span></h3><ol>${prism}</ol><a class="a-btn primary" href="${esc(act.href)}">${icon("pack")} ${esc(act.label)}</a></div>
    <div class="aw-way"><h3>By hand in the Minecraft launcher</h3><ol>${hand}</ol>
      ${j.manual ? `<a class="a-btn" href="${esc(j.manual)}" target="_blank" rel="noopener">Files to add by hand</a>` : lurl ? `<a class="a-btn" href="${esc(lurl)}" target="_blank" rel="noopener">Get ${esc(lname)}</a>` : ""}</div></div>`;
}

function sectionLinks(s, me) {
  const id = encodeURIComponent(s.id);
  return [["join", "Join", true], ["chat", "Chat", s.chat], ["places", "Places", s.places], ["shots", "Screenshots", s.shots], ["stats", "Stats", s.stats_available]]
    .filter(([, , show]) => show).map(([k, name]) => ({ k, name, href: `#${id}/${k}` }));
}

function railHtml(s, state) {
  const me = state.me, now = state.now || Date.now() / 1000, on = (s.players && s.players.players) || [];
  const ev = (state.events || []).find((e) => e.starts_at && e.server_id === s.id);
  const pt = s.playtime || {}, top = pt.top_week || [], you = pt.you;
  const mine = (n) => me.mc_name && n.toLowerCase() === me.mc_name.toLowerCase();
  const loader = loaderName(s);
  const facts = [["Minecraft", s.version === "LATEST" ? "Latest" : s.version], ...(loader ? [["Loader", `${loader}${s.loader_version ? " " + s.loader_version : ""}`]] : []),
    ...(s.mods ? [["Mods", String(s.mods)]] : []), ...(s.gamemode ? [["Game mode", cap(s.gamemode)]] : []), ...(s.difficulty ? [["Difficulty", cap(s.difficulty)]] : []),
    ...(s.started_at ? [["Running since", new Date(s.started_at * 1000).toLocaleDateString([], { day: "numeric", month: "short" })]] : []),
    ...(s.played_total ? [["Played in total", fmtPlay(s.played_total)]] : [])];
  return `<aside class="aw-rail">
    <section><h3>On now</h3>${on.length ? `<ul class="aw-on">${on.map((p) => `<li>${faceImg(p, 28)}<b>${esc(p)}</b>${(s.online_since || {})[p] ? `<span>on for ${esc(fmtPlay(now - s.online_since[p]))}</span>` : ""}</li>`).join("")}</ul>`
      : `<p class="muted">Nobody right now.${s.last_on ? ` Last on: ${esc(agoText(s.last_on, now))}.` : ""}</p>`}</section>
    ${ev ? `<section><h3>Coming up</h3>${eventHtml(ev, me)}</section>` : ""}
    ${top.length ? `<section><h3>Most played this week</h3><ol class="aw-rank">${top.map((p) => `<li class="${mine(p.name) ? "me" : ""}">${faceImg(p.name, 20)}<span>${mine(p.name) ? "You" : esc(p.name)}</span><b>${esc(fmtPlay(p.seconds))}</b></li>`).join("")}</ol></section>` : ""}
    ${you && (you.week || you.all_time) ? `<section><h3>You on ${esc(s.name)}</h3><dl class="aw-dl"><dt>This week</dt><dd>${esc(fmtPlay(you.week || 0))}</dd><dt>All time</dt><dd>${esc(fmtPlay(you.all_time || 0))}</dd></dl></section>` : ""}
    <section><h3>About this world</h3><dl class="aw-dl">${facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl></section></aside>`;
}

function worldHtml(s, state) {
  const me = state.me, id = esc(s.id), on = (s.players && s.players.players) || [], d = describe(s);
  const secs = extrasSections(s), links = sectionLinks(s, me);
  const sec = (k, title, note, body) => body ? `<section id="${k}" class="aw-sec"><div class="aw-h"><h2>${title}</h2>${note ? `<span class="muted">${note}</span>` : ""}</div>${body}</section>` : "";
  return `<section class="aw-hero"><div class="aw-art">${cover(s)}</div>
    <div class="x-wrap x-whero"><a class="aw-back2" href="#home">${icon("back")} All worlds</a>
      <div><h1>${esc(s.name)}</h1>${d ? `<p>${esc(d)}</p>` : ""}</div>
      <div class="x-whero-r">${on.length ? `<span class="x-onfaces">${on.slice(0, 8).map((p) => faceImg(p, 28)).join("")}<b>${on.length} playing</b></span>` : `<span class="x-onfaces"><b>${esc(phaseRow(s)[1] === "Online" ? "Online, nobody on" : phaseRow(s)[1])}</b></span>`}</div></div></section>
    <nav class="aw-nav" aria-label="This world"><div class="x-wrap" data-links>${links.map((l) => `<a href="${l.href}" data-link="${l.k}">${l.name}</a>`).join("")}
      <span class="aw-navr">${s.map ? `<a href="${esc(s.map)}" target="_blank" rel="noopener">${icon("map")} ${s.map_live ? "Live map" : "Map"}</a>` : ""}${favButton(s, me)}</span></div></nav>
    <div class="x-wrap x-wbody"><main>
      <section id="join" class="aw-join">${statusHtml(s, me)}<h2>Get ready to play</h2>${readyHtml(s)}</section>
      ${sec("chat", "Chat", "Messages from inside the game. Yours show up in-game too.", secs.chat)}
      ${sec("places", "Places", "", secs.places)}
      ${sec("shots", "Screenshots", "", secs.shots)}
      ${s.stats_available ? sec("stats", "Stats", "", `<section class="public-stats" data-stats-server="${id}"><nav class="stats-tabs" aria-label="Server statistics" role="group"><button type="button" data-stats-tab="world" aria-pressed="true">World stats</button><button type="button" data-stats-tab="players" aria-pressed="false">Players</button></nav><div data-stats-content aria-live="polite">Loading statistics…</div></section>`) : ""}
      ${s.manager ? `<section class="aw-manage"><details class="manage-box" data-manage-server="${id}"${manageOpen.has(s.id) ? " open" : ""}><summary>${icon("sliders")}Manage this server <span class="tag keep">manager</span></summary><div data-manage-body class="manage-body"><p class="muted small">Loading…</p></div></details></section>` : ""}
    </main>${railHtml(s, state)}</div>`;
}

const notFoundHtml = () => `<div class="x-wrap x-gone"><h1>No world here</h1><p>${esc(NOT_HERE)}</p><a class="a-btn primary" href="#home">${icon("back")} Back to your worlds</a></div>`;

// The text that changes by itself ("on for 12m", "Last on: 5 min ago") is left out when comparing, so the page is rebuilt for a real
// change and not on nearly every refresh while someone is playing.
const stableHtml = (h) => h.replace(/on for [^<]*</g, "on for<").replace(/Last on: [^<]*</g, "Last on<");

const World = (() => {
  let last = "", shown = "";

  function mark(section) {
    document.querySelectorAll("#world [data-link]").forEach((a) => a.classList.toggle("on", a.dataset.link === (section || "join")));
  }

  function render(s, state, section) {
    const el = $("#world");
    const out = worldHtml(s, state);
    if (shown === s.id && el.innerHTML) {
      // The 20-second refresh: nothing new means nothing is touched; and never under someone typing in Manage or a form.
      const a = document.activeElement;
      if (a && el.contains(a) && a.closest && a.closest("[data-manage-server], [data-keep-typing]")) return;
      if (stableHtml(out) === stableHtml(last)) return;
    }
    last = out; shown = s.id;
    Shell.rebuilt(() => {
      el.innerHTML = out;
      Scenes.paintAll(el);
      bindActions(el);
      mark(section);
    });
  }

  function notFound() {
    const el = $("#world");
    last = ""; shown = "";
    el.innerHTML = notFoundHtml();
  }

  const reset = () => { last = ""; shown = ""; };
  return { render, notFound, mark, reset };
})();
