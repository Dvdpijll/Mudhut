"use strict";
// The setup page for a world: get Prism, see the pack, tick the extras you want, download, add the server.
// The ticking rules and the download link are plain functions so they can be tried without a browser.

const PRISM_URL = "https://prismlauncher.org/download/windows/";
const PRISM_OTHER_URL = "https://prismlauncher.org/download/";
const GROUP_ORDER = ["Shader packs", "Performance", "Looks", "Handy", "Resource packs", "Mods"];
const KIND_NAMES = { shader: "Shader pack", resourcepack: "Resource pack", mod: "Client mod" };
const extraSize = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(n >= 10485760 ? 0 : 1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

// Everything a player may tick: the admin's own extras, then what Mudhut suggests for this pack.
const offeredExtras = (j) => [...(j.extras || []).map((x) => ({ needs: [], ...x })), ...(j.suggested || [])];

// ---- personal extras (0.53) --------------------------------------------------------------------------------------------
// On a world whose admin switched it on: search Modrinth for your own mods, shader packs and resource packs, keep them on
// your account, and get a private Prism link that keeps the pack and your extras up to date. Plain functions, like the
// ticking rules, so they can be tried without a browser.
const PERSONAL_KINDS = [["mod", "Mods"], ["shader", "Shader packs"], ["resourcepack", "Resource packs"]];
const KIND_ASK = { mod: "mods", shader: "shader packs", resourcepack: "resource packs" };
const BOOTSTRAP_URL = "https://github.com/packwiz/packwiz-installer-bootstrap/releases/latest";
const personalOn = (s) => !!(s && s.personal_extras);
const mineReady = (s) => !!(s && s.mine && s.mine.enabled);
const extrasOnly = (s) => !!(s.mine && s.mine.client && s.mine.client.download === "zip");
const automaticPack = (s) => mineReady(s) && !extrasOnly(s) && s.join.kind === "modrinth" && s.mine.client?.auto_update !== false;
const automaticChosen = (s) => automaticPack(s) && s.ui?.install === "auto";
const mineUrl = (s) => `/api/play/${encodeURIComponent(s.id)}/mine.${extrasOnly(s) ? "zip" : "mrpack"}`;
// The file the download button gives: with personal extras it is built for you from your account, otherwise from the ticks.
const dlink = (s, ticks, j = s.join) => (mineReady(s) ? mineUrl(s) : downloadLink(j, ticks));
const prelaunch = (url) => `"$INST_JAVA" -jar packwiz-installer-bootstrap.jar ${url}`;
const shortDate = (t) => (t ? new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "");
const mbText = (bytes) => (bytes < 1048576 ? "0 MB" : extraSize(bytes));
const mineLine = (m) => `${m.used} of ${m.max} extras, ${mbText(m.bytes)} of ${m.mb} MB. Only you can see these. They change your own game, never the server.`;
const readyMine = (s) => (mineReady(s) ? s.mine.items.filter((x) => x.state === "ready") : []);

function yourRowHtml(x) {
  const note = x.state === "waiting" ? "Waiting for a version. Comes back by itself when it has one."
    : x.state === "in_pack" ? "Now part of the pack, so you already get it."
    : x.state === "unusable" ? "This one can't be used any more. Take it out." : "";
  return `<div class="st-x st-mine${x.state === "ready" ? " on" : " dim"}"><span class="st-x-t"><b>${esc(x.title)}</b>${x.needs.length ? `<small>Also brings ${esc(joinNames(x.needs))}</small>` : ""}${note ? `<small>${esc(note)}</small>` : ""}${x.warn ? `<small class="st-warn">${icon("alert")} ${esc(x.warn)}</small>` : ""}</span>
    <span class="st-x-k">${esc(KIND_NAMES[x.kind] || x.kind)}<small>${esc(extraSize(x.size || 0))}</small></span>
    <button type="button" class="a-link st-rm" data-mine-remove="${esc(x.id)}" aria-label="Take ${esc(x.title)} out">${icon("trash")} Remove</button></div>`;
}

function resultRowHtml(r) {
  const act = r.in_pack ? `<span class="st-x-k">Already in the pack. You have it.</span>`
    : r.have ? `<span class="st-x-k">You have it</span>`
    : r.verdict === "refuse" ? `<span></span>`
    : `<button type="button" class="a-btn" data-mine-add="${esc(r.id)}" data-kind="${esc(r.kind)}">${icon("plus")} Add</button>`;
  const why = r.in_pack || r.have ? "" : r.verdict === "refuse" ? `<small class="st-no">${esc(r.why)}</small>`
    : r.verdict === "unclear" ? `<small class="st-warn">${icon("alert")} ${esc(r.why)}</small>` : "";
  return `<div class="st-x st-mine"><span class="st-x-t"><b>${esc(r.title)}</b>${r.summary ? `<small>${esc(String(r.summary).slice(0, 140))}</small>` : ""}${why}</span><span class="st-x-k">${esc(KIND_NAMES[r.kind] || r.kind)}</span>${act}</div>`;
}

// The search box, the results, "Yours" and the count line.
function mineBoxHtml(s) {
  const m = s.mine, u = s.ui || {}, kind = u.kind || "mod";
  const client = m.client, loaderPick = client && client.editable ? `<label class="st-small">Client loader <select data-client-loader aria-label="Client loader">${client.loaders.map((v) => `<option value="${esc(v)}"${v === client.loader ? " selected" : ""}>${esc(v === "VANILLA" ? "No mod loader (packs only)" : cap(v.toLowerCase()))}</option>`).join("")}</select></label>` : "";
  const clientNote = client ? `<p class="st-small">Minecraft ${esc(client.minecraft)}${client.loader !== "VANILLA" ? `, ${esc(cap(client.loader.toLowerCase()))} client` : ""}. This is your own client setup.</p><p class="st-small">${esc(client.shader_note || "Shader packs also need a compatible shader renderer in your client.")}</p>` : "";
  const kinds = PERSONAL_KINDS.map(([k, label]) => `<button type="button" class="st-kind${kind === k ? " on" : ""}" data-mine-kind="${k}" aria-pressed="${kind === k}">${esc(label)}</button>`).join("");
  const results = u.busy ? `<p class="st-small" role="status">Searching Modrinth…</p>`
    : u.error ? `<p class="st-small st-no" role="alert">${esc(u.error)}</p>`
    : u.results ? (u.results.length ? `<div class="st-list">${u.results.map(resultRowHtml).join("")}</div>` : `<p class="st-small">Nothing found for that. Try other words, or another kind.</p>`) : "";
  return `${loaderPick}${clientNote}<form class="st-search" data-mine-form role="search"><label class="st-sr" for="st-q">Search Modrinth for ${esc(KIND_ASK[kind])}</label>
      <input id="st-q" name="q" type="search" minlength="2" maxlength="100" required autocomplete="off" placeholder="Search Modrinth for ${esc(KIND_ASK[kind])}" value="${esc(u.q || "")}">
      <button type="submit" class="a-btn">${icon("search")} Search</button></form>
    <div class="st-kinds" role="group" aria-label="What to search for">${kinds}</div>
    <div data-mine-results aria-live="polite">${results}</div>
    ${m.items.length ? `<h3 class="st-g">Yours</h3><div class="st-list" data-mine-yours>${m.items.map(yourRowHtml).join("")}</div>` : ""}
    <p class="st-small st-count">${esc(mineLine(m))}</p>`;
}

const mineSectionHtml = (s) => (mineReady(s) ? mineBoxHtml(s)
  : s.mineError ? `<p class="st-small st-no" role="alert">Couldn't load your extras: ${esc(s.mineError)}</p>` : `<p class="st-small" role="status">Loading your extras…</p>`);

// The private Prism link: made on request, shown once (only a hash of it is kept), and plain about what it is.
function linkBoxHtml(s, fresh) {
  const l = (s.mine && s.mine.link) || {}, loader = loaderName(s);
  const warn = `<p class="st-warnbox"><b>Anyone who has this link can download your pack, with your extras.</b> It is a private link. Don't post it anywhere public.</p>`;
  const make = (label) => `<button type="button" class="a-btn" data-mine-link${s.ui?.makingLink ? " disabled" : ""}>${icon("link")} ${s.ui?.makingLink ? "Making your link…" : esc(label)}</button>`;
  if (fresh) {
    const cmd = prelaunch(fresh);
    return `<p><b>Use one instance for ${esc(s.name)}.</b> Already imported this world's pack? Use that instance. You only create one if you haven't installed this world yet.</p>${warn}
      <details class="st-link-details"><summary>Private update URL (for packwiz)</summary><div class="st-addr st-link"><span class="mono" data-mine-url>${esc(fresh)}</span><button type="button" data-copy="${esc(fresh)}">${icon("copy")} Copy update URL</button></div></details>
      <p class="st-small">This is the only time Mudhut shows it. Lost it later? Make a new one.</p>
      <ol class="st-ol"><li>Close Minecraft and select your existing ${esc(s.name)} instance. If you don't have one, use <b>Add Instance</b> once to create Minecraft ${esc(s.version)}${loader ? ` and ${esc(loader)}${s.loader_version ? ` ${esc(s.loader_version)}` : ""}` : ""}. Use the versions shown here.</li>
        <li>Download <a href="${BOOTSTRAP_URL}" target="_blank" rel="noopener">packwiz-installer-bootstrap.jar</a> and put it in that instance's Minecraft folder (right-click the instance in Prism, then <b>Folder</b>, then <b>Minecraft Folder</b>).</li>
        <li>Right-click the instance, then <b>Edit</b>, <b>Settings</b>, <b>Custom commands</b>. Tick <b>Custom commands</b> and paste this into <b>Pre-launch command</b>:
          <div class="st-addr st-link"><span class="mono" data-mine-cmd>${esc(cmd)}</span><button type="button" data-copy="${esc(cmd)}">${icon("copy")} Copy command</button></div></li>
        <li>Press <b>Launch</b> on that same instance. The pack and your extras update there each time. If the Minecraft or loader version changes, update those in Prism too.</li></ol>
      <p class="st-small">This URL belongs in the pre-launch command above, not in <b>Add Instance &gt; Import</b>. You don't need to import a separate .mrpack as well.</p>
      ${make("Make a new link")}`;
  }
  if (l.exists) return `<p>You have a link (made ${esc(shortDate(l.made_at))}${l.last_used ? `, last used ${esc(shortDate(l.last_used))}` : ", not used yet"}). Mudhut can't show it again. Lost it? Make a new one; the old one stops working at once.</p>${warn}${make("Make a new link")}`;
  return `<p>${l.revoked_by === "staff" ? "Staff turned your link off. Make a new one if you still want one." : "Prism can keep the pack and your extras up to date by itself each time you press Launch."}</p><p>Make your private update link, then copy the pre-launch command into one Prism instance. Already installed this world? Use that same instance.</p>${warn}${make("Make my link")}`;
}

function installChoiceHtml(s) {
  const auto = automaticChosen(s);
  return `<p>Choose one way to install this world. Your saved extras are included in either choice.</p>
    <div class="st-install-choices" role="group" aria-label="How to install in Prism">
      <button type="button" class="st-install-choice${auto ? "" : " on"}" data-install-mode="file" aria-pressed="${!auto}"><b>Download a pack file</b><span>A .mrpack file for a first install or a manual update.</span></button>
      <button type="button" class="st-install-choice${auto ? " on" : ""}" data-install-mode="auto" aria-pressed="${auto}"><b>Automatic updates</b><span>Set up one instance. Update your pack and extras on launch.</span></button>
    </div>
    ${auto ? `<h3 class="st-g">Keep it up to date in Prism</h3><div data-link-box>${linkBoxHtml(s, s.fresh)}</div>`
      : `<p>Download your .mrpack file using the button in <b>Your download</b>. In Prism, choose <b>Add Instance</b>, then <b>Import</b>, and select the file. Do this once for this world.</p><p class="st-small">Already installed? Use your existing instance. Importing the file again creates another instance. Choose <b>Automatic updates</b> to keep using the same one.</p>`}`;
}

// Ticks that are not on offer any more (the pack changed under them) are dropped without a word.
const staleTicks = (ticks, items) => ticks.filter((id) => items.some((x) => x.id === id));

// Tick one: whatever it needs is ticked too. Returns the new ticks and what was added on the way.
function tickWith(ticks, id, items) {
  const out = new Set(ticks), added = [];
  const add = (i) => {
    if (out.has(i)) return;
    out.add(i);
    if (i !== id) added.push(i);
    const x = items.find((v) => v.id === i);
    (x ? x.needs || [] : []).forEach((n) => { if (items.some((v) => v.id === n)) add(n); });
  };
  add(id);
  return { ticks: items.filter((x) => out.has(x.id)).map((x) => x.id), added };
}

// Untick one: whatever needed it goes too.
function untickWith(ticks, id, items) {
  const out = new Set(ticks), dropped = [];
  const drop = (i) => {
    out.delete(i);
    items.filter((x) => out.has(x.id) && (x.needs || []).includes(i)).forEach((x) => { dropped.push(x.id); drop(x.id); });
  };
  drop(id);
  return { ticks: items.filter((x) => out.has(x.id)).map((x) => x.id), dropped };
}

const titleOf = (items, id) => (items.find((x) => x.id === id) || { title: id }).title;
const joinNames = (list) => list.length < 2 ? list.join("") : `${list.slice(0, -1).join(", ")} and ${list[list.length - 1]}`;

// The address that builds the download with these extras (the plain pack when none are ticked).
function downloadLink(j, ticks) {
  return ticks.length && j.extras_url ? `${j.extras_url}?x=${ticks.map(encodeURIComponent).join(",")}` : j.download;
}

// The tip about shaders, only while its button would still add something and everything it adds is still on offer.
function visibleTip(j, ticks, items) {
  const t = j.tip;
  if (!t || !t.add || !t.add.length) return null;
  if (!t.add.every((id) => items.some((x) => x.id === id))) return null;
  return t.add.every((id) => ticks.includes(id)) ? null : t;
}

function tipParts(text) {
  const m = /^(.+?[.?!])\s+(.*)$/s.exec(text);
  return m ? [m[1].replace(/\.$/, ""), m[2]] : [text, ""];
}

function summaryHtml(s, j, ticks, items) {
  const chosen = [...items.filter((x) => ticks.includes(x.id)), ...readyMine(s)], bytes = chosen.reduce((a, x) => a + (x.size || 0), 0);
  if (personalOn(s) && !s.mine) return `<h3>Your setup</h3><p class="st-note" role="status">${s.mineError ? "Your extras couldn't be loaded. Reload this page to try again." : "Loading your saved extras before preparing your download…"}</p>`;
  if (automaticChosen(s)) return `<h3>Automatic updates</h3><p>Your pack and ${chosen.length} extra${chosen.length === 1 ? "" : "s"} will update in the same Prism instance.</p><p class="st-note">${s.fresh ? "Copy the pre-launch command from the setup instructions." : s.mine.link?.exists ? "Your private link is already active. Keep using the instance you configured." : "Make your private link in the setup instructions, then copy the pre-launch command into Prism."}</p><p class="st-note">Save the command in Prism. You only need to replace the link if you lose it or want to turn the old one off.</p>`;
  if (extrasOnly(s)) return `<h3>Your client extras</h3>
    ${(j.page || j.download) ? `<p><a class="a-link" href="${esc(j.page || j.download)}" target="_blank" rel="noopener">Install the original pack first</a></p>` : ""}
    <ul class="st-sum">${chosen.map((x) => `<li><span>${esc(x.title)}</span><b>${esc(extraSize(x.size || 0))}</b></li>`).join("")}</ul>
    <p class="st-total">${chosen.length} extras, ${esc(extraSize(bytes))}</p>
    ${chosen.length ? `<a class="a-btn primary st-dl" href="${esc(mineUrl(s))}" download data-pack-dl>${icon("download")} Download extras ZIP</a>` : `<p class="st-note">Choose some extras first.</p>`}
    <p class="st-note">Copy the folders from this ZIP into your existing instance's Minecraft folder. Keep existing files when names conflict. This ZIP is not a complete pack or a new Prism instance.</p>`;
  const act = setupAction({ ...s, join: j }, dlink(s, ticks, j));
  const note = j.kind === "modrinth" && j.download ? "One .mrpack file. Your extras are saved in it, so Prism sets them up too. They only change your own game, never the server." : "";
  const button = act.href
    ? `<a class="a-btn primary st-dl" href="${esc(act.href)}"${act.download ? " download data-pack-dl" : ""}${act.ext ? ` target="_blank" rel="noopener"` : ""}>${icon(act.download ? "download" : "link")} ${esc(act.download ? `Download ${s.name} for Prism` : act.label)}</a>`
    : `<button class="a-btn st-dl" disabled>${icon("download")} Download ${esc(s.name)} for Prism</button><p class="st-note">The pack file is still being made. Try again in a minute.</p>`;
  return `<h3>Your download</h3>
    <ul class="st-sum"><li><span>${esc(j.label || s.name)}</span><b>${s.mods ? `${s.mods} mods` : "The pack"}</b></li>
      ${chosen.map((x) => `<li><span>${esc(x.title)}</span><b>${esc(extraSize(x.size || 0))}</b></li>`).join("")}</ul>
    <p class="st-total"><span>${chosen.length ? `${chosen.length} extra${chosen.length > 1 ? "s" : ""} added` : "No extras"}</span><b>${chosen.length ? esc(extraSize(bytes)) : "-"}</b></p>
    ${button}${note ? `<p class="st-note">${esc(note)}</p>` : ""}`;
}

function extraRowHtml(x, on) {
  return `<label class="st-x${on ? " on" : ""}"><input type="checkbox" data-x="${esc(x.id)}"${on ? " checked" : ""}>
    <span class="st-x-t"><b>${esc(x.title)}</b>${x.note ? `<small>${esc(x.note)}</small>` : ""}</span><span class="st-x-k">${esc(KIND_NAMES[x.kind] || x.kind)}<small>${esc(extraSize(x.size || 0))}</small></span></label>`;
}

function tipHtml(tip) {
  const [head, rest] = tipParts(tip.text);
  return `<div class="st-tip" data-tip>${icon("bolt")}<div><b>${esc(head)}</b>${rest ? `<p>${esc(rest)}</p>` : ""}</div><button type="button" class="a-btn" data-tip-add>${icon("plus")} ${esc(tip.label)}</button></div>`;
}

function extrasStepHtml(j, ticks, items, s) {
  const groups = [...new Set(items.map((x) => x.group || "Mods"))].sort((a, b) => (GROUP_ORDER.indexOf(a) + 1 || 99) - (GROUP_ORDER.indexOf(b) + 1 || 99));
  const tip = visibleTip(j, ticks, items);
  return `<p>Add things just for you. Leave them all off and you'll still join fine.</p>
    <div class="st-find" data-extras-search data-mine-box>${s ? mineSectionHtml(s) : ""}</div>
    <div data-tip-box>${tip ? tipHtml(tip) : ""}</div>
    ${groups.map((g) => `<h3 class="st-g">${esc(g)}</h3><div class="st-list">${items.filter((x) => (x.group || "Mods") === g).map((x) => extraRowHtml(x, ticks.includes(x.id))).join("")}</div>`).join("")}`;
}

function packPinHtml(s, j, canList) {
  const loader = loaderName(s);
  const line = `Minecraft ${s.version}${loader ? `, ${loader}${s.loader_version ? " " + s.loader_version : ""}` : ""}${s.mods ? `, ${s.mods} mods` : ""}`;
  return `<div class="st-pin"><span class="pic st-pin-pic">${cover(s)}</span><div><b>${esc(j.label || s.name)}</b><span>${esc(line)}</span></div><span class="st-tag">Required</span>
    ${j.kind === "curseforge" || j.kind === "packwiz" ? (j.page ? `<a class="a-link" href="${esc(j.page)}" target="_blank" rel="noopener">Open the pack page</a>` : "") : ""}</div>
    ${canList ? `<details class="st-mods"><summary class="a-link">See all ${j.pack_mods.length} mods</summary><ul class="st-small">${j.pack_mods.map((t) => `<li>${esc(t)}</li>`).join("")}</ul></details>` : ""}`;
}

function setupHtml(s, state, ticks) {
  const j = s.join, items = offeredExtras(j), mineOn = personalOn(s), hasExtras = (items.length > 0 && !!j.extras_url) || mineOn;
  const loader = loaderName(s) || cap(j.loader), clientLoader = s.mine?.client?.loader;
  const [lname, lurl] = LOADER_LINKS[(clientLoader || j.loader || s.type).toLowerCase()] || [clientLoader ? cap(clientLoader.toLowerCase()) : loader, ""];
  const minecraft = s.mine?.client?.minecraft || s.version;
  const pack = !["loader", "vanilla"].includes(j.kind);
  let n = 0;
  const step = (title, body, tag = "") => `<section class="st-step"><span class="st-n">${++n}</span><div><h2>${title}${tag}</h2>${body}</div></section>`;
  const steps = [];
  steps.push(step("Get Prism Launcher", `<p>A free launcher that installs ${pack ? "modpacks" : "Minecraft setups"} for you. Already have it? Go to step 2.</p>
    <div class="st-row"><a class="a-btn" href="${PRISM_URL}" target="_blank" rel="noopener">${icon("download")} Download Prism for Windows</a><a class="a-link" href="${PRISM_OTHER_URL}" target="_blank" rel="noopener">Mac or Linux</a></div>
    <p class="st-small">Open it once and sign in with the Microsoft account you play Minecraft with.</p>`));
  if (pack) {
    steps.push(step(`The ${esc(j.label || `${s.name} pack`)}`, `<p>Everyone on ${esc(s.name)} plays with exactly this. It's always included.</p>${packPinHtml(s, j, (j.pack_mods || []).length > 0)}
      ${(j.client_mods || []).length ? `<p class="st-small">Already in it for your game: ${esc(j.client_mods.join(", "))}. You don't need to add these.</p>` : ""}
      ${j.manual ? `<p class="st-small">Some files can't be included. <a href="${esc(j.manual)}" target="_blank" rel="noopener">Open the list of files to add by hand</a>.</p>` : ""}`));
  } else if (j.kind === "vanilla") {
    steps.push(step("Your Minecraft client", `<p>You can join ${esc(s.name)} with normal Minecraft ${esc(s.mine?.client?.minecraft || s.version)}. For optional client mods, install the client loader you choose below in your Prism instance. Resource packs and shaders stay in your own game.</p>`));
  } else {
    steps.push(step(`Install ${esc(lname)} ${esc(minecraft)}`, `<p>${esc(s.name)} runs ${esc(lname)} on Minecraft ${esc(minecraft)}. Use an existing instance with those versions, or create one if you haven't installed this world yet.</p>
      ${lurl ? `<div class="st-row"><a class="a-btn" href="${esc(lurl)}" target="_blank" rel="noopener">Get ${esc(lname)}</a></div>` : ""}`));
  }
  if (hasExtras) steps.push(step("Pick extras", extrasStepHtml(j, ticks, items, mineOn ? s : null), ` <span class="st-opt">optional</span>`));
  if (automaticPack(s)) steps.push(step("Install in Prism", `<div data-install-panel>${installChoiceHtml(s)}</div>`));
  const importable = j.kind === "modrinth" && j.download && !mineOn;   // with personal extras the file comes from your account, which Prism cannot sign in to
  if (importable) steps.push(step("Paste this link into Prism", `<p>In Prism, press <b>Add Instance</b>, then <b>Import</b>, paste this link and press <b>OK</b>.${hasExtras ? " The extras you ticked are in it." : ""}</p>
    ${prismLinkHtml(downloadLink(j, ticks))}<p class="st-small">Or download the file with the button on the right and drag it onto Prism's window.</p>`));
  const list = extrasOnly(s) ? ["Use the instance where you already play this world. If this is your first install, install the original server pack or matching Minecraft client once.", "Download your extras ZIP, open it and copy its folders into that existing instance's Minecraft folder. Keep existing files when names conflict."] : importable || automaticPack(s) ? []
    : pack ? (j.kind === "modrinth" ? ["Download with the button on the right.", "Drag the file onto Prism's window and press <b>OK</b>."]
        : ["Open the pack page with the button on the right and install it."])
    : ["Use your existing instance with the matching Minecraft and loader versions, or create one if needed."];
  steps.push(step(importable || automaticPack(s) ? "Launch it, then add the server" : extrasOnly(s) ? "Add extras to your existing instance" : "Download, then add the server", `<ol class="st-ol">${[...list, `Select ${esc(s.name)} in Prism and press <b>Launch</b>.`, "In Minecraft, go to <b>Multiplayer</b>, <b>Add Server</b>, and paste the address."].map((t) => `<li>${t}</li>`).join("")}</ol>
    <div class="st-addr"><span class="mono">${esc(s.address)}</span><button type="button" data-copy="${esc(s.address)}">${icon("copy")} Copy address</button></div>`));
  const hand = `<details class="st-hand"><summary>Not using Prism? Set it up by hand</summary><ol class="st-ol">
    <li>Install ${lurl ? `<a href="${esc(lurl)}" target="_blank" rel="noopener">${esc(lname)}</a>` : esc(lname)} for Minecraft ${esc(minecraft)} from the normal Minecraft launcher.</li>
    ${pack && j.download && !extrasOnly(s) ? `<li>Download the pack file${hasExtras ? " (the extras you ticked are in it)" : ""} and open it with a tool that reads <span class="mono">.mrpack</span> files, such as the Modrinth App.</li>` : ""}
    <li>Start the ${esc(lname)} profile and add the server.</li></ol>
    ${pack && j.download && !extrasOnly(s) ? `<a class="a-btn" data-pack-dl data-hand href="${esc(dlink(s, ticks))}" download>${icon("download")} Download the pack (.mrpack)</a>` : ""}</details>`;
  return `<div class="x-wrap st-head"><a class="st-crumb" href="#${encodeURIComponent(s.id)}">${icon("back")} ${esc(s.name)}</a>
    <h1>Set up ${esc(s.name)}</h1><p>${n} steps, about five minutes. You only do this once on each computer.</p></div>
    <div class="x-wrap st-body"><main>${steps.join("")}${automaticChosen(s) || (mineOn && !s.mine) ? "" : hand}</main><aside><div class="st-side" id="st-sum">${summaryHtml(s, j, ticks, items)}</div></aside></div>`;
}

// Pull the file name out of the answer's Content-Disposition, if it has one.
function fileNameOf(r, fallback) {
  const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec((r.headers && r.headers.get && r.headers.get("content-disposition")) || "");
  try { return m ? decodeURIComponent(m[1]) : fallback; } catch { return fallback; }
}

const Setup = (() => {
  let last = "", shown = "", current = null, lastArgs = null;
  const picks = new Map();           // world id -> the ticked extras, kept for this visit and across the page's own refreshes
  const key = (sid) => "mudhut-extras-" + sid;
  // Personal extras: what the server says this player keeps, their search, the link just made, and what is loading.
  const mineBy = new Map(), uiBy = new Map(), freshBy = new Map(), errBy = new Map(), loading = new Set();
  const uiOf = (id) => { if (!uiBy.has(id)) uiBy.set(id, { kind: "mod", q: "", results: null, busy: false, error: "" }); return uiBy.get(id); };
  const withMine = (s) => (personalOn(s) ? { ...s, mine: mineBy.get(s.id) || null, ui: uiOf(s.id), fresh: freshBy.get(s.id) || "", mineError: errBy.get(s.id) || "" } : s);
  const papi = (s, tail = "") => `/api/play/${encodeURIComponent(s.id)}/mine${tail}`;

  function ticksFor(s) {
    const items = offeredExtras(s.join);
    let t = picks.get(s.id);
    if (!t) {
      if (mineReady(s) && s.mine.ticks_saved) t = s.mine.ticks.slice();         // chosen before, maybe on another device
      else {
        try { t = JSON.parse(sessionStorage.getItem(key(s.id)) || "null"); } catch { t = null; }
        if (!Array.isArray(t)) t = (s.join.extras || []).filter((x) => x.recommended).map((x) => x.id);   // the admin's "suggested" ones start ticked
      }
    }
    t = staleTicks(t, items);
    picks.set(s.id, t);
    return t;
  }
  function keep(s, t) {
    picks.set(s.id, t);
    try { sessionStorage.setItem(key(s.id), JSON.stringify(t)); } catch { /* private mode */ }
    if (mineReady(s)) saveTicks(s, t);
  }
  const link = (s) => { const m = withMine(s); return dlink(m, ticksFor(m)); };

  // ---- personal extras: load, search, add, remove, the link ----
  async function reloadMine(s, redraw = true) {
    try { mineBy.set(s.id, await api("GET", papi(s))); errBy.delete(s.id); } catch (e) { errBy.set(s.id, e.message); }
    if (redraw) paintMine(s);
  }
  async function loadMine(s) {
    loading.add(s.id);
    await reloadMine(s, false);
    picks.delete(s.id);                                  // the saved ticks (if any) now replace the first guess
    loading.delete(s.id);
    const m = mineBy.get(s.id), now = withMine(s), first = m && m.enabled && !m.ticks_saved ? ticksFor(now) : [];
    if (first.length) saveTicks(now, first);             // what is shown ticked (the admin's suggestions) is what the download will hold
    last = "";
    if (lastArgs && lastArgs[0].id === s.id && $("#setup")) { render(...lastArgs); Shell.bar(withMine(lastArgs[0]), { setup: true, href: link(lastArgs[0]) }); }
  }
  let saving = Promise.resolve();
  function saveTicks(s, t) {                             // one at a time, so a quick second tick can't overtake the first
    saving = saving.then(async () => {
      try { await api("PUT", papi(s, "/ticks"), { ids: t }); await reloadMine(s, false); const c = $("#setup .st-count"); if (c && mineBy.get(s.id)) c.textContent = mineLine(mineBy.get(s.id)); }
      catch (e) { toast(e.message, true); picks.delete(s.id); await reloadMine(s, false); update(withMine(s)); }
    });
  }
  function paintMine(s0) {
    const s = withMine(s0), root = $("#setup"), box = root && root.querySelector("[data-mine-box]");
    if (!box) return;
    const q = box.querySelector("#st-q"), focus = q && document.activeElement === q;
    box.innerHTML = mineSectionHtml(s);
    const nq = box.querySelector("#st-q");
    if (focus && nq) { nq.focus(); nq.setSelectionRange(nq.value.length, nq.value.length); }
    const sum = $("#st-sum");
    if (sum) sum.innerHTML = summaryHtml(s, s.join, ticksFor(s), offeredExtras(s.join));
    const lb = root.querySelector("[data-link-box]");
    if (lb) lb.innerHTML = linkBoxHtml(s, s.fresh);
    bindActions(root);
    bindMine(s);
    Shell.bar(s, { setup: true, href: link(s) });
    last = "";
  }
  async function runSearch(s) {
    const u = uiOf(s.id), q = (u.q || "").trim();
    if (q.length < 2) return;
    u.busy = true; u.error = ""; paintMine(s);
    try { u.results = (await api("GET", papi(s, `/search?q=${encodeURIComponent(q)}&kind=${encodeURIComponent(u.kind)}`))).results; }
    catch (e) { u.results = null; u.error = e.status === 502 ? "Couldn't reach Modrinth just now. Try again in a minute." : e.message; }
    u.busy = false;
    paintMine(s);
  }
  async function addOwn(s, id, kind) {
    const u = uiOf(s.id);
    try {
      const r = await api("POST", papi(s), { project: id, kind });
      (u.results || []).forEach((x) => { if (x.id === r.id || x.id === id) x.have = true; });
      toast(r.needs.length ? `Added ${r.added}, and ${joinNames(r.needs)} that it needs` : `Added ${r.added}`);
      await reloadMine(s, false);
    } catch (e) { toast(e.message, true); }
    paintMine(s);
  }
  async function removeOwn(s, id) {
    const u = uiOf(s.id), title = ((mineBy.get(s.id) || { items: [] }).items.find((x) => x.id === id) || { title: "That" }).title;
    try {
      await api("DELETE", papi(s, `/${encodeURIComponent(id)}`));
      (u.results || []).forEach((x) => { if (x.id === id) x.have = false; });
      toast(`${title} is out`);
      await reloadMine(s, false);
    } catch (e) { toast(e.message, true); }
    paintMine(s);
  }
  async function makeLink(s) {
    const u = uiOf(s.id);
    if (u.makingLink) return;
    u.makingLink = true;
    paintMine(s);
    try {
      await saving;
      const r = await api("POST", papi(s, "/link"));
      freshBy.set(s.id, r.url);
      await reloadMine(s, false);
      toast(r.regenerated ? "New link made. The old one has stopped working." : "Link made");
    } catch (e) { toast(e.message, true); }
    u.makingLink = false;
    paintMine(s);
  }
  function bindMine(s) {
    const root = $("#setup"), u = uiOf(s.id), form = root.querySelector("[data-mine-form]");
    if (form) {
      const inp = form.querySelector("input");
      inp.oninput = () => { u.q = inp.value; };
      form.onsubmit = (e) => { e.preventDefault(); u.q = inp.value; runSearch(s); };
    }
    root.querySelectorAll("[data-mine-kind]").forEach((b) => (b.onclick = () => {
      u.kind = b.dataset.mineKind; u.results = null; u.error = ""; paintMine(s);
      if ((u.q || "").trim().length >= 2) runSearch(s);
    }));
    root.querySelectorAll("[data-mine-add]").forEach((b) => (b.onclick = () => addOwn(s, b.dataset.mineAdd, b.dataset.kind)));
    root.querySelectorAll("[data-mine-remove]").forEach((b) => (b.onclick = () => removeOwn(s, b.dataset.mineRemove)));
    root.querySelectorAll("[data-mine-link]").forEach((b) => (b.onclick = () => makeLink(s)));
    root.querySelectorAll("[data-install-mode]").forEach((b) => (b.onclick = () => {
      u.install = b.dataset.installMode;
      last = "";
      if (lastArgs) render(...lastArgs);
      Shell.bar(withMine(s), { setup: true, href: link(s) });
      $("[data-install-mode=\"" + u.install + "\"]", root)?.focus();
    }));
    const clientLoader = root.querySelector("[data-client-loader]");
    if (clientLoader) clientLoader.onchange = async () => {
      clientLoader.disabled = true;
      try { await api("PUT", papi(s, "/client"), { loader: clientLoader.value }); uiOf(s.id).results = null; await reloadMine(s, false); }
      catch (e) { toast(e.message, true); }
      paintMine(s);
    };
  }

  // After a tick: the rows, the tip, the box on the right and the bar follow, without redrawing the page.
  function update(s) {
    const items = offeredExtras(s.join), t = ticksFor(s), root = $("#setup");
    root.querySelectorAll("[data-x]").forEach((b) => { b.checked = t.includes(b.dataset.x); b.closest(".st-x").classList.toggle("on", b.checked); });
    $("#st-sum").innerHTML = summaryHtml(s, s.join, t, items);
    const box = root.querySelector("[data-tip-box]");
    if (box) { const tip = visibleTip(s.join, t, items); box.innerHTML = tip ? tipHtml(tip) : ""; bindTip(s); }
    root.querySelectorAll("[data-hand]").forEach((a) => { a.href = dlink(s, t); });
    root.querySelectorAll("[data-prism-url]").forEach((x) => { x.textContent = dlink(s, t); });
    root.querySelectorAll("[data-prism-copy]").forEach((b) => { b.dataset.copy = dlink(s, t); });
    Shell.bar(s, { setup: true, href: dlink(s, t) });
    last = "";   // the next refresh redraws from the new ticks, and finds nothing else changed
  }

  function change(s, id, on) {
    const items = offeredExtras(s.join), now = ticksFor(s);
    if (on) {
      const r = tickWith(now, id, items);
      keep(s, r.ticks);
      if (r.added.length) toast(`${titleOf(items, id)} needs ${joinNames(r.added.map((i) => titleOf(items, i)))}, so that's ticked too`);
    } else {
      const r = untickWith(now, id, items);
      keep(s, r.ticks);
      if (r.dropped.length) toast(`${joinNames(r.dropped.map((i) => titleOf(items, i)))} ${r.dropped.length > 1 ? "need" : "needs"} ${titleOf(items, id)}, so ${r.dropped.length > 1 ? "they're" : "it's"} unticked too`);
    }
    update(s);
  }

  // The tip's button: tick what it adds (and what that needs), say so, and the tip goes.
  function addTip(s) {
    const items = offeredExtras(s.join);
    let t = ticksFor(s);
    s.join.tip.add.forEach((id) => { t = tickWith(t, id, items).ticks; });
    keep(s, t);
    toast(`Added ${joinNames(s.join.tip.add.map((i) => titleOf(items, i)))}. In the game: Options, Video Settings, Shader Packs`);
    update(s);
  }

  function bindTip(s) {
    const b = $("[data-tip-add]", $("#setup"));
    if (b) b.onclick = () => addTip(s);
  }

  function bind(s) {
    const el = $("#setup");
    Scenes.paintAll(el);
    bindActions(el);
    el.querySelectorAll("[data-x]").forEach((b) => (b.onchange = () => change(s, b.dataset.x, b.checked)));
    bindTip(s);
    if (personalOn(s)) bindMine(s);
    wireDownloads();
  }

  // A download that fails says why and keeps the ticks; a good one is saved as the file the server named.
  let wired = false, downloading = false;
  function wireDownloads() {
    if (wired) return;
    wired = true;
    document.addEventListener("click", async (e) => {
      const a = e.target.closest("a[data-pack-dl]");
      if (!a || !current || new URL(a.href, location.href).origin !== location.origin) return;     // another site's file downloads as usual
      e.preventDefault();
      if (downloading) return;
      if (personalOn(current) && !current.mine) { toast("Wait for your saved extras to load before downloading.", true); return; }
      if (automaticChosen(withMine(current))) return;
      const downloadWorld = withMine(current);
      downloading = true;
      a.setAttribute("aria-busy", "true");
      try {
        await saving;
        const r = await fetch(a.href, { credentials: "same-origin" });
        if (!r.ok) {
          let msg = `That didn't work (error ${r.status}).`;
          try { const d = await r.json(); if (typeof d.detail === "string") msg = d.detail; } catch { /* not JSON */ }
          toast(msg, true);
          return;
        }
        const blob = await r.blob(), url = URL.createObjectURL(blob), d = document.createElement("a");
        d.href = url; d.download = fileNameOf(r, `${downloadWorld.id}.${extrasOnly(downloadWorld) ? "zip" : "mrpack"}`);
        document.body.append(d); d.click(); d.remove();
        setTimeout(() => URL.revokeObjectURL(url), 10000);
      } catch { toast("Couldn't download the file. Try again.", true); }
      finally { downloading = false; a.removeAttribute("aria-busy"); }
    });
  }

  function render(s0, state) {
    lastArgs = [s0, state];
    if (personalOn(s0) && !mineBy.has(s0.id) && !loading.has(s0.id) && !errBy.has(s0.id)) loadMine(s0);
    const s = withMine(s0);
    current = s;
    const el = $("#setup");
    const out = setupHtml(s, state, ticksFor(s));
    if (shown === s.id && el.innerHTML && out === last) return;
    last = out; shown = s.id;
    Shell.rebuilt(() => { el.innerHTML = out; bind(s); });
  }

  const reset = () => { last = ""; shown = ""; current = null; lastArgs = null; picks.clear(); mineBy.clear(); uiBy.clear(); freshBy.clear(); errBy.clear(); loading.clear(); };
  // The personal-extras actions, exposed so they can be tried without a browser.
  const personal = { load: loadMine, search: runSearch, add: addOwn, remove: removeOwn, makeLink, ui: uiOf, mine: (id) => mineBy.get(id), fresh: (id) => freshBy.get(id), withMine };
  return { render, reset, link, change, ticksFor, addTip, personal, context: withMine };
})();
