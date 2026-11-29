"use strict";
// The home page: who is on, the worlds that are on right now, Coming up / Activity / Jump back in, and every world in one table.

const FILTER_KEY = "mudhut-play-filter";
const MAX_CARDS = 4;        // "Right now" shows this many online worlds; the rest are in the table
const SEARCH_FROM = 8;      // the search box appears above this many worlds

const isOnline = (s) => s.state === "running" && phaseOf(s) === "running";
const peopleOn = (s) => (s.players && s.players.players) || [];
const countOn = (s) => (s.players && s.players.online) || peopleOn(s).length || 0;

// Which worlds get a big card: the busiest online ones, plus the featured world if it is not online.
function pickCards(servers) {
  const busiest = servers.filter(isOnline).map((s, i) => [s, i]).sort((a, b) => countOn(b[0]) - countOn(a[0]) || a[1] - b[1])
    .slice(0, MAX_CARDS).map(([s]) => s);
  const featured = servers.find((s) => s.featured);
  const cards = featured && !isOnline(featured) ? [...busiest, featured] : busiest;
  return { cards, rest: servers.filter((s) => !cards.includes(s)) };
}

// "4 friends are playing on 2 worlds."
function headline(servers) {
  const names = new Set();
  let worlds = 0;
  servers.filter(isOnline).forEach((s) => { const p = peopleOn(s); if (p.length) worlds += 1; p.forEach((n) => names.add(n.toLowerCase())); });
  if (!names.size) return "Nobody's on right now. Your worlds wake up when you join.";
  return `${names.size} ${names.size === 1 ? "friend is" : "friends are"} playing on ${worlds} ${worlds === 1 ? "world" : "worlds"}.`;
}

// The filter the player last used, if it still makes sense (Favourites needs a starred world).
function chooseFilter(stored, servers, me) {
  const fav = !me.admin && (me.favourites || []).length > 0;
  if (stored === "fav" && fav) return "fav";
  if (stored === "online" && servers.some(isOnline)) return "online";
  return "all";
}

function filterRows(rest, filter, query, me) {
  const q = String(query || "").trim().toLowerCase();
  return rest.filter((s) => (filter === "all" || (filter === "fav" ? (me.favourites || []).includes(s.id) : isOnline(s)))
    && (!q || [s.name, s.description, s.motd, s.address].some((t) => String(t || "").toLowerCase().includes(q))));
}

const sessionText = (since, now) => (since && now > since ? fmtPlay(now - since) : "");
const describe = (s) => s.description || (s.motd && s.motd !== s.name ? s.motd : "");

function onNow(servers, now) {
  return servers.filter(isOnline).flatMap((s) => peopleOn(s).map((p) => ({ name: p, world: s, for: sessionText((s.online_since || {})[p], now) })));
}

function heroHtml(me, servers, now) {
  const people = onNow(servers, now);
  const art = servers.find((s) => s.featured && s.pictures && s.pictures.banner) || servers.find((s) => s.pictures && s.pictures.banner);
  return `<section class="x-hero"><div class="a-hero-art" aria-hidden="true">${art ? cover(art) : `<canvas class="cover cv" data-k="forest" data-s="31" data-w="1440" data-h="400"></canvas>`}</div>
    <div class="x-wrap x-hero-in"><p class="a-greet">${greet(me)}.</p>
      <h1>${esc(headline(servers))}</h1>
      ${people.length ? `<ul class="a-now">${people.map((p) => `<li><a href="#${encodeURIComponent(p.world.id)}">${faceImg(p.name, 32)}<span><b>${esc(p.name)}</b><small>${esc(p.world.name)}${p.for ? `, on for ${esc(p.for)}` : ""}</small></span></a></li>`).join("")}</ul>` : ""}</div></section>`;
}

function roomHtml(s, me, now) {
  const id = encodeURIComponent(s.id), act = Shell.installAction(s), on = peopleOn(s), d = describe(s);
  return `<article class="x-room" data-world="${esc(s.id)}">
    <a class="pic x-room-pic" href="#${id}" aria-label="${esc(s.name)}">${cover(s)}</a>
    <div class="x-room-info"><h3><a href="#${id}">${esc(s.name)}</a>${Shell.favButton(s, me)}</h3>
      ${d ? `<p>${esc(d)}</p>` : ""}
      <p class="a-meta">${esc(needsLine(s))}.${s.gamemode ? ` ${esc(cap(s.gamemode))}.` : ""}</p>
      ${on.length ? `<ul class="x-ppl">${on.map((p) => `<li>${faceImg(p, 30)}<span><b>${esc(p)}</b>${(s.online_since || {})[p] ? `<small>on for ${esc(sessionText(s.online_since[p], now))}</small>` : ""}</span></li>`).join("")}</ul>`
        : `<p class="a-meta">${isOnline(s) ? "Online, nobody on." : esc(stateLine(s))}.</p>`}
    </div>
    <div class="a-act"><button type="button" class="a-addr" data-copy="${esc(s.address)}"><span class="mono">${esc(s.address)}</span><span class="a-addr-cta">${icon("copy")} Copy address</span></button>
      <a class="a-btn" href="${esc(act.href)}">${esc(act.label)}</a><a class="a-link" href="#${id}">Open world</a></div></article>`;
}

function eventHtml(e, me) {
  const d = e.starts_at && new Date(e.starts_at * 1000);
  const when = d ? d.toLocaleString([], { weekday: "long", hour: "2-digit", minute: "2-digit" }) : "";
  const world = e.server_id && e.server ? ` on <a href="#${encodeURIComponent(e.server_id)}">${esc(e.server)}</a>` : "";
  const going = e.going || [];
  return `<div class="x-ev"><span class="a-cal">${d ? `<b>${d.getDate()}</b>${esc(d.toLocaleDateString([], { month: "short" }))}` : `${icon("info")}News`}</span>
    <span class="x-ev-t"><b>${esc(e.title)}</b><small>${d ? `${esc(when)}${world}` : world.replace(/^ on /, "")}</small>
      ${d ? `<small class="a-going">${going.slice(0, 6).map((g) => faceImg(g.mc_name || g.name, 16)).join("")} ${going.length ? `${going.length} going` : "Be the first"}</small>` : (e.body ? `<small>${esc(e.body)}</small>` : "")}</span>
    ${d && !me.admin ? `<button type="button" class="x-btn${e.me_going ? " on" : ""}" data-rsvp="${e.id}" data-on="${e.me_going ? "1" : ""}">${e.me_going ? `${icon("check")} Going` : "I'm coming"}</button>` : ""}</div>`;
}

function feedHtml(items, now) {
  const list = (items || []).slice(0, 8);
  if (!list.length) return `<p class="muted small">Nothing yet today.</p>`;
  return `<table class="x-feed">${list.map((x) => `<tr><td>${faceImg(x.name, 20)}</td><td><b>${esc(x.name)}</b> ${x.kind === "join" ? "joined" : "left"} <b>${esc(x.server)}</b>${x.kind === "leave" && x.seconds >= 60 ? ` <span class="muted">after ${esc(fmtPlay(x.seconds))}</span>` : ""}</td><td>${esc(agoText(x.at, now))}</td></tr>`).join("")}</table>`;
}

// The player's own four worlds by time played.
function jumpBack(servers) {
  return servers.filter((s) => s.playtime && s.playtime.you && s.playtime.you.all_time > 0)
    .sort((a, b) => b.playtime.you.all_time - a.playtime.you.all_time).slice(0, 4);
}

function jumpHtml(servers) {
  const list = jumpBack(servers);
  if (!list.length) return `<p class="muted small">Play on a world and it shows up here.</p>`;
  return `<table class="x-jump">${list.map((s) => { const y = s.playtime.you;
    return `<tr><td><a href="#${encodeURIComponent(s.id)}"><span class="pic x-mini">${cover(s)}</span><b>${esc(s.name)}</b></a></td><td>${esc(fmtPlay(y.week || 0))}<small>this week</small></td><td>${esc(fmtPlay(y.all_time))}<small>all time</small></td>
      <td><button type="button" class="x-btn sm" data-copy="${esc(s.address)}" title="Copy ${esc(s.address)}" aria-label="Copy the address of ${esc(s.name)}">${icon("copy")}</button></td></tr>`; }).join("")}</table>`;
}

function panelsHtml(state) {
  const events = (state.events || []).slice(0, 3), now = state.now || Date.now() / 1000;
  return `<div class="x-panels" id="coming-up">
    <section class="x-panel"><div class="x-ph"><h3>Coming up</h3></div>${events.length ? events.map((e) => eventHtml(e, state.me)).join("") : `<p class="muted small">Nothing planned yet.</p>`}</section>
    <section class="x-panel"><div class="x-ph"><h3>Activity</h3></div>${feedHtml(state.lately, now)}</section>
    <section class="x-panel"><div class="x-ph"><h3>Jump back in</h3><span class="muted">Your play time</span></div>${jumpHtml(state.servers)}</section></div>`;
}

function rowHtml(s, me, now) {
  const id = encodeURIComponent(s.id), [cls, text, sub] = phaseRow(s), on = isOnline(s);
  const word = on ? (countOn(s) ? `${countOn(s)} playing` : "Online, nobody on") : text;
  const hint = on ? "" : (phaseOf(s) === "stopped" && s.can_wake ? "You can start it" : sub);
  const last = s.last_on ? `Last on: ${agoText(s.last_on, now)}` : "";
  const you = s.playtime && s.playtime.you && s.playtime.you.all_time;
  const d = describe(s);
  return `<tr data-world="${esc(s.id)}"><td class="q-pic"><a href="#${id}" class="pic" aria-label="${esc(s.name)}">${cover(s)}</a></td>
    <td><a class="q-name" href="#${id}">${esc(s.name)}</a>${Shell.favButton(s, me)}${d ? `<small>${esc(d)}</small>` : ""}</td>
    <td>${esc(needsLine({ ...s, mods: 0 }))}<small>${s.mods ? `${s.mods} mods` : "No mods needed"}</small></td>
    <td><span class="dot ${cls}"></span> ${esc(word)}${hint || last ? `<small>${esc([hint, last].filter(Boolean).join(". "))}</small>` : ""}</td>
    <td>${you ? `${esc(fmtPlay(you))}<small>all time</small>` : `<span class="muted">-</span>`}</td>
    <td class="q-a">${phaseOf(s) === "stopped" ? "" : `<button type="button" class="x-btn" data-copy="${esc(s.address)}">${icon("copy")} Copy address</button>`}<a class="x-btn" href="#${id}">Open</a></td></tr>`;
}

function tableHtml(rows, me, now) {
  return `<table class="x-table"><thead><tr><th></th><th>World</th><th>Version</th><th>Right now</th><th>You</th><th></th></tr></thead>
    <tbody>${rows.length ? rows.map((s) => rowHtml(s, me, now)).join("") : `<tr><td colspan="6" class="x-empty">No worlds match.</td></tr>`}</tbody></table>`;
}

const Home = (() => {
  let last = "", filter = "all", query = "", lastState = null;
  try { filter = localStorage.getItem(FILTER_KEY) || "all"; } catch { /* private mode */ }

  function html(state) {
    const { servers, me } = state, now = state.now || Date.now() / 1000;
    if (!servers.length) {
      return `${heroHtml(me, servers, now)}<div class="x-wrap x-home"><p class="x-empty">No worlds yet. An admin will add you.</p></div>`;
    }
    const { cards, rest } = pickCards(servers);
    filter = chooseFilter(filter, servers, me);
    const fav = !me.admin && (me.favourites || []).length > 0;
    const seg = [["all", "All", servers.length], ...(fav ? [["fav", "Favourites", me.favourites.length]] : []), ["online", "Online", servers.filter(isOnline).length]];
    return `${heroHtml(me, servers, now)}
    <div class="x-wrap x-home">
      ${cards.length ? `<div class="x-head"><h2>Right now</h2><span class="muted">Join any time. Your address is the button.</span></div>
        <div class="x-live">${cards.map((s) => roomHtml(s, me, now)).join("")}</div>` : ""}
      ${panelsHtml(state)}
      <div class="x-head x-allhead"><h2>All worlds</h2>
        <div class="a-seg" role="group" aria-label="Show">${seg.map(([k, n, c]) => `<button type="button" data-f="${k}" aria-pressed="${filter === k}" class="${filter === k ? "on" : ""}">${n} <span>${c}</span></button>`).join("")}</div>
        ${servers.length > SEARCH_FROM ? `<label class="a-search">${icon("search")}<input type="search" data-search placeholder="Find a world" aria-label="Find a world" value="${esc(query)}" autocomplete="off"></label>` : ""}</div>
      <div data-table>${tableHtml(filterRows(rest, filter, query, me), me, now)}</div>
    </div>`;
  }

  function bind(root) {
    Scenes.paintAll(root);
    bindActions(root);
    root.querySelectorAll("[data-f]").forEach((b) => (b.onclick = () => {
      setFilter(b.dataset.f);
      render(lastState, true);
    }));
    const search = root.querySelector("[data-search]");
    if (search) search.oninput = () => {
      query = search.value;
      const { rest } = pickCards(lastState.servers);
      const box = root.querySelector("[data-table]");
      box.innerHTML = tableHtml(filterRows(rest, filter, query, lastState.me), lastState.me, lastState.now || Date.now() / 1000);
      Scenes.paintAll(box); bindActions(box);
    };
  }

  // force = true after the person's own click; the 20-second refresh never rebuilds under a search being typed.
  function render(state, force = false) {
    lastState = state;
    const el = $("#home");
    const typing = document.activeElement && document.activeElement.matches && document.activeElement.matches("[data-search]") && el.contains(document.activeElement);
    if (!force && typing) return;
    const out = html(state);
    if (!force && out === last && el.innerHTML) return;
    last = out;
    Shell.rebuilt(() => { el.innerHTML = out; bind(el); last = out; });
  }

  // The choice made on the All / Favourites / Online buttons, remembered for next time.
  function setFilter(k) {
    filter = k;
    try { localStorage.setItem(FILTER_KEY, filter); } catch { /* private mode */ }
  }

  const reset = () => { last = ""; query = ""; };
  return { render, reset, html, setFilter };
})();
