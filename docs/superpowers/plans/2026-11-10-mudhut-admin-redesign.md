# Mudhut admin redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild every admin page in the 0.51 look: a sidebar, a real Home, six flat server tabs, sectioned Settings and a fixed action bar, released as 0.52.0.

**Architecture:** New logic lives in small files that take their dependencies as arguments and run in Node: `admin-shell.js` (routes, sidebar rows, hints, bar states), `admin-home.js`, `admin-settings.js` (sections, drafts). `app.js` keeps its renderers under their current names, because 34 test files cut code out of it by name, and calls the new files. `S.tab` keeps its old keys; the address is derived from it, so every existing "go to Health" jump still works.

**Tech Stack:** FastAPI backend (unchanged), plain JS with no build step, pytest, Node smokes run in `vm`, Python Playwright on the demo harness.

**Spec:** `docs/superpowers/specs/2026-11-10-mudhut-admin-redesign-design.md`

## Global Constraints
- Branch `newlook`, worktree `D:\Projects\mudhut-newlook`. One commit per task. Never push or deploy.
- Existing files keep their line endings. `app.js`, `play.css` and `style.css` are LF.
- `style.css` is shared with the player pages: admin-only styling goes in `admin.css`, loaded after it, on `index.html` only.
- `PLAYER_PATHS` in `main.py` does not change.
- Keep these element ids, because the guard and the renderers use them: `#overview-btn`, `#all-btn`, `#players-btn`, `#sugg-btn`, `#domain-btn`, `#news-btn`, `#logout-btn`, `#home-btn`, `#add-btn`, `#install-app`, `#server-list`, `#docker-off`, `#update-banner`, `#detail`, `#empty`, `#power`, `#pending`, `#jobstrip`, `#interrupted`, `#healthnote`, `#tab`.
- A test that pins markup this work removes moves to the new markup. It is deleted only if the behaviour is gone.
- Corners 2–6 px. No pills. Text never uses `--faint`. No horizontal overflow from 320 px up.
- Copy is plain words, as written in the spec.
- Full suite: `python -m pytest tests -q` (about 17 minutes; run it in the background). Per-task runs name their files.

## Review Focus
1. A draft is open and another admin, a job or Apply changes a saved field: the unedited fields show the new values and the edited ones keep the draft (Task 7).
2. The open server is removed, or a moderator loses it, with a draft or deep link open: the page goes to Home or their first server and the draft is dropped (Task 3).
3. A moderator opens a typed address for a tab, Content part or Settings section they may not use: they land on the first they may open (Tasks 1, 6, 7).
4. Save and apply where the save works but Apply is refused (a job is running, 409): the draft is cleared, the bar shows "N saved, not applied" and the error is shown (Task 8).
5. The 10-second refresh on the Overview tab, or the Console drawer on a non-Console tab: the refresh must not wipe Health, graphs or open history, and the console poll must not stop because `S.tab` is not `console` (Tasks 5, 8).

---

### Task 1: Routes

**Files:**
- Create: `mudhut/static/admin-shell.js`, `tests/admin_vm.cjs`, `tests/admin_route_smoke.cjs`, `tests/test_admin_redesign.py`
- Modify: `mudhut/static/index.html` (load `admin-shell.js` before `app.js`)

**Interfaces:**
- Produces, as globals:
  - `Route.parse(hash) -> {view:"home"|"server"|"people"|"requests"|"containers"|"settings"|"invite", id?, tab?, part?, section?}`
  - `Route.href(r) -> string`, the inverse of `parse`
  - `Route.ofKey(sid, key, section) -> route`, for an old `S.tab` key
  - `Route.keyOf(route) -> string`, the old `S.tab` key to render
  - `Route.allowed(route, {tabs:Set<key>, sections:Set<section>}) -> route`, moved to the first permitted tab, part or section
  - `TOP_OF: {[key]: "overview"|"console"|"players"|"backups"|"content"|"settings"}`
- `admin_vm.cjs` exports `load(files, globals) -> context`: runs named `mudhut/static` files in a `vm` context with `esc`, `icon` and any given globals.
- `test_admin_redesign.py` has `run_smoke(name)` and one test per smoke, each skipped if `node` is missing.

- [ ] **Step 1: Write `admin_route_smoke.cjs`.** Assert:
  - `parse("")` and `parse("#home")` are Home; `#s/foundry`, `#s/foundry/backups`, `#s/foundry/content/pack`, `#s/foundry/settings/gameplay`, `#people`, `#requests`, `#containers`, `#settings/alerts` parse to the right fields;
  - `href(parse(x)) === x` for each except the empty hash;
  - `#suggestions` parses to `requests`, and `#admin-invite=abc` to `invite`;
  - the key table, both ways: `health`, `stats`, `history` → `overview`; `people` → `players`; `pack`, `updates`, `world`, `map`, `files` → `content/<key>`; `tasks` → `settings/schedule`; `compose` → `settings/compose`;
  - `allowed` moves a forbidden tab, part and section to the first permitted one.
- [ ] **Step 2: Run** `python -m pytest tests/test_admin_redesign.py -q`. Expected: FAIL, `Route` not defined.
- [ ] **Step 3: Implement `Route` and `TOP_OF`** in `admin-shell.js`, with ids passed through `encodeURIComponent`.
- [ ] **Step 4: Run it again.** Expected: PASS.
- [ ] **Step 5: Commit** "Admin: routes".

### Task 2: Sidebar and frame

**Files:**
- Create: `mudhut/static/admin.css`, `tests/admin_sidebar_smoke.cjs`
- Modify: `mudhut/static/index.html`, `mudhut/static/admin-shell.js`, `mudhut/static/app.js` (`refreshList`, `boot`)
- Test: `tests/test_admin_redesign.py`

**Interfaces:**
- Produces: `sidebarRows(servers, currentId, notRunningOpen) -> html`. Each server button keeps `data-id`. Fold button has `data-fold`.
- `Shell.drawer(open: boolean)` toggles `body.nav-open`.

- [ ] **Step 1: Write the smoke.** Running servers are in the Running group; the rest are only drawn when the group is open or holds the current server; a running row shows "N on" when `players` is known; a never-applied row (`pending[0] === "(never applied)"`) shows "set up"; names are escaped. In Python, assert `index.html` has every id in Global Constraints and no `class="topbar"`, and that `admin.css` is linked after `style.css`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Move the brand, nav, server list and footer (`#domain-btn` as Mudhut settings, `#news-btn`, `#install-app`, signed-in name, `#logout-btn`) into the sidebar. Add the phone strip with a menu button under 760 px; choosing anything closes the drawer. `refreshList` draws `sidebarRows`. The fold state is kept across its redraws. Add the Requests count to `#sugg-btn` from `refreshSuggestions`. Write the tokens, shell and sidebar rules in `admin.css`, following the prototype's `.m-shell`, `.m-side`, `.m-srv`.
- [ ] **Step 4: Run** `python -m pytest tests/test_admin_redesign.py tests/test_ui_polish.py tests/test_pwa.py -q`. Expected: PASS, after moving any top-bar string guards.
- [ ] **Step 5: Commit** "Admin: sidebar replaces the top bar".

### Task 3: Addresses wired in

**Files:**
- Modify: `mudhut/static/admin-shell.js`, `mudhut/static/app.js` (`boot`, `select`, `renderDetail`, `showHome`, `showPlayers`, `showSuggestions`, `showContainers`, `openSettingsDialog`)
- Create: `tests/admin_nav_smoke.cjs`

**Interfaces:**
- Consumes: `Route`.
- Produces: `Nav.create({current, apply, write, unsaved, ask, drop}) -> {sync(), onHashChange(hash)}`:
  - `current()` returns the route of what is on screen;
  - `apply(route)` shows a route;
  - `write(href, replace)` sets the address without firing navigation;
  - `unsaved()` returns the draft count;
  - `ask()` resolves `"stay"|"discard"|"save"`;
  - `drop()` forgets the draft.

- [ ] **Step 1: Write the smoke.** `sync` writes the current route and writes nothing when unchanged; `onHashChange` calls `apply` when the route differs and not when it is our own write; moving between tabs of one server with a draft does not ask; leaving the server with a draft asks; `"stay"` writes the previous href back and does not apply; `"discard"` calls `drop` then applies; `invite` routes are ignored; an unknown server id applies Home; a server that vanishes while open applies Home and calls `drop`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement `Nav.create`.** Then wire it: call `Nav.sync()` at the end of each navigator listed above; add one `hashchange` listener; in `boot`, apply the route from the address instead of always calling `showHome`, keeping the `#admin-invite=` branch first. `select(id, key = "overview")` gains the optional key. Replace the `#suggestions` handling with the route. Moderators pass through `Route.allowed` using `MOD_TABS` and `can`. After `refreshList`, if `S.current` is not in `S.servers`, apply Home.
- [ ] **Step 4: Run** the smoke and `tests/test_admin_redesign.py tests/test_tab_groups.py`. Expected: PASS.
- [ ] **Step 5: Commit** "Admin: every page has an address".

### Task 4: Home

**Files:**
- Create: `mudhut/static/admin-home.js`, `tests/admin_home_smoke.cjs`
- Modify: `mudhut/static/app.js` (`showHome`, remove `overviewHTML` and helpers no other code uses), `mudhut/static/index.html`, `mudhut/static/admin.css`

**Interfaces:**
- Produces: `homeHtml(h, removed, view) -> html`, `filterServers(servers, filter, query) -> servers`, `filterCounts(servers)`, `attentionOrder(list) -> list`, `attentionTarget(a) -> href`, `homeSummary(h) -> string`.

- [ ] **Step 1: Write the smoke.**
  - `homeSummary`: "21 servers, 2 running, 4 players on. 3 things want a look." and the last sentence left out at zero; "1 thing wants a look" at one.
  - `attentionOrder`: `bad`, `warn`, `info`, stable within a level.
  - `attentionTarget`: `health` and `job` → `#s/<id>`; `pending` → `#s/<id>/settings`; `backup` → `#s/<id>/backups`; `suggestions` → `#requests`; `claims` → `#people`; `disk` → `#home`.
  - `filterServers`: `all`, `running`, `asleep`, `off` (stopped, missing, or never applied); search on name, address and type in any case.
  - `homeHtml`: no search at 8 servers, search at 9; a failed or missing last backup has class `bad`; "Needs a look" is absent when empty; the table has the spec's columns; the removed list is there when `removed` has entries.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** in `admin-home.js`. `showHome` draws `homeHtml`, binds rows, keeps today's `Dashboard.mount`, `overviewCharts`, `overviewStart`, `wireRemoved` and the start, stop and backups row menu. The filter is stored in `localStorage` under `mudhut-admin-filter`. A redraw from the 10-second refresh keeps the search text and focus.
- [ ] **Step 4: Run** the smoke plus `tests/test_ui_polish.py` and every test naming `dashboard_smoke`. Expected: PASS.
- [ ] **Step 5: Commit** "Admin: new Home".

### Task 5: Server header, six tabs, Overview

**Files:**
- Modify: `mudhut/static/app.js` (`TAB_GROUPS`, `tabNav`, `renderDetail`, `renderOverviewInPlace`, `tabOverview`, `tabHealth`, `tabStats`, `tabHistory`, `LEAVE_SEL`, `refind`), `mudhut/static/admin-shell.js`, `mudhut/static/admin.css`
- Create: `tests/admin_tabs_smoke.cjs`
- Rewrite: `tests/test_tab_groups.py`

**Interfaces:**
- Produces: `tabHints(detail, server, draftCount) -> {overview?, console?, players?, backups?, content?, settings?}`, `tabsHtml(sid, top, hints, visibleTops) -> html`.
- Each of `tabOverview`, `tabHealth`, `tabStats`, `tabHistory` becomes `(host = $("#tab"))`, with every lookup inside it scoped to `host`.

- [ ] **Step 1: Write the smoke and rewrite `test_tab_groups.py`.**
  - Hints: Overview "N warnings" only when `server.health` is `warn` or `bad` and the count is known; Console "live" only when running; Players "N on, M allowed" from `players.online` and `whitelist.length`; Backups from a known last backup; Settings "N not saved"; a key is absent when its value is unknown.
  - `tabsHtml` has exactly six links, is `href`-based, and has no `subtabs`.
  - Python guards: `TAB_GROUPS` and `.subtabs` are gone; `LEAVE_SEL` no longer lists `#detail .tabs button`; the `TABS` list and `MOD_TABS` keep every key.
  - The refresh: `renderOverviewInPlace` redraws only the stat cards host, never the Health, graphs or history hosts.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Header and breadcrumb per spec Part 3. `renderDetail` dispatches on `TOP_OF[S.tab]`. The Overview tab builds hosts `#ov-cards`, `#ov-health`, `#ov-graphs`, `#ov-history` and calls each renderer. Change links go to `settings/gameplay`, `resources` and `version`. History shows five lines with a See all that opens the full list in place. `S.tab` of `health`, `stats` or `history` scrolls to that card. Moderators only get the hosts their permissions allow.
- [ ] **Step 4: Run** the smoke, `tests/test_tab_groups.py`, and the smokes for overview, health_stats, history and detail_race. Expected: PASS.
- [ ] **Step 5: Commit** "Admin: six flat server tabs and the new Overview".

### Task 6: Content and Backups

**Files:**
- Modify: `mudhut/static/admin-shell.js`, `mudhut/static/app.js` (`renderDetail`, `tabBackups`), `mudhut/static/admin.css`
- Test: `tests/admin_tabs_smoke.cjs`

**Interfaces:**
- Produces: `contentCards(detail, can) -> [{part, title, line}]`, `contentGridHtml(sid, cards) -> html`.

- [ ] **Step 1: Add to the smoke.** Five cards in the order Modpack, Updates, World, Live map, Files; the first is titled "Server pack" for `CUSTOM`; Live map is left out for `CUSTOM`; a moderator without `versions_packs`, `world` or `files` loses the matching cards; each Open is `#s/<id>/content/<part>`. A Python guard that `tabBackups` links to `settings/backups`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** `#s/<id>/content` draws the grid. A part draws "Back to Content" and `#tab` with the existing renderer inside. Add the "When backups run" card to `tabBackups`.
- [ ] **Step 4: Run** the smoke and the smokes for serverpack, modtools, mod_version, update_preview and world_quick. Expected: PASS.
- [ ] **Step 5: Commit** "Admin: Content cards and the backups schedule card".

### Task 7: Settings sections and drafts

**Files:**
- Create: `mudhut/static/admin-settings.js`, `tests/admin_settings_smoke.cjs`
- Modify: `mudhut/static/app.js` (`FIELDS` stays; `readForm`, `tabSettings`), `mudhut/static/admin.css`
- Rewrite: `tests/test_settings_layout.py`

**Interfaces:**
- Produces:
  - `SERVER_SECTIONS: [[key, name, line, mode]]`, with the 14 keys, names and modes from spec Part 4, where `mode` is `"draft"`, `"instant"` or `"view"`;
  - `sectionsFor(can, isMod) -> sections`;
  - `Drafts.edit(sid, key, raw, savedRaw)`, `Drafts.count(sid)`, `Drafts.keys(sid)`, `Drafts.raw(sid, key)`, `Drafts.clear(sid)`, `Drafts.clearAll()`;
  - `coerceField(f, raw)`, moved out of `readForm`, which then calls it. It throws today's error on a bad env line;
  - `rawOfField(f, value)`, the form's display form of a saved value;
  - `draftBody(saved, sid, fields, blockedKeys) -> settings`.

Drafts hold raw form values and are only coerced at Save, so a half-typed value never throws while typing.

- [ ] **Step 1: Write the smoke and rewrite `test_settings_layout.py`.**
  - `Drafts`: editing back to the saved value removes the key; the count follows; drafts are per server.
  - `draftBody`: a field changed on the server and not edited takes the new saved value; an edited field keeps the draft; a key in `blockedKeys` is left as saved; a bad env line throws "needs KEY=value"; `bool`, `number`, `csv` and `env` coerce as `readForm` does today.
  - `sectionsFor`: `settings`, `schedule` and `advanced` permissions filter their sections, and a moderator never gets `remove`.
  - Python guards: every `FIELDS` title maps to one draft section; "Saves straight away" and "Changes collect in the bar below" are present.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** `tabSettings` draws the section list and one open section. A draft section draws `fieldHtml(f, draft ?? saved)` and records `input` and `change` into `Drafts`; a dot marks sections with draft keys. `schedule`, `compose` and the instant cards use their existing code. Under 760 px the list is a select. `S.unsaved` is `{count, save, where}` backed by `Drafts` and survives `renderDetail` within one server; it resets when the server changes.
- [ ] **Step 4: Run** the smoke, `tests/test_settings_layout.py`, and the smokes for gamerules, custom_type and duplicate. Expected: PASS.
- [ ] **Step 5: Commit** "Admin: sectioned Settings with drafts".

### Task 8: Action bar

**Files:**
- Modify: `mudhut/static/admin-shell.js`, `mudhut/static/admin-settings.js`, `mudhut/static/app.js` (`renderDetail`, `renderPower`, `renderPending`, `applyNow`, `tabConsole`, `CONSOLE_TIMER` check), `mudhut/static/admin.css`
- Create: `tests/admin_bar_smoke.cjs`

**Interfaces:**
- Produces:
  - `saveState(draftCount, detail) -> {kind:"draft"|"pending"|"queued"|"none", count}`;
  - `saveAreaHtml(state, detail) -> html`;
  - `saveAndApply({save, apply, showError}) -> Promise<boolean>`;
  - `tabConsole(host = $("#tab"))`;
  - `Bar.draw(html)`, which writes only when the HTML changed.

- [ ] **Step 1: Write the smoke.**
  - `saveState` priority: draft over queued over pending over none. `"(never applied)"` is not "N saved".
  - `saveAreaHtml`: draft has Discard, Save, Save and apply; pending has Apply, Apply when empty, Test first; queued has Apply now and Cancel queue; a moderator without `settings` gets nothing for a draft.
  - `saveAndApply`: Apply is not called when Save fails, and the draft is kept; when Save works and Apply is refused, the result is false, the draft is cleared and the error is shown.
  - `Bar.draw` writes once for repeated identical HTML.
  - Python guard: the console poll's stop condition no longer requires `S.tab === "console"` when the drawer is open.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** The bar goes after `#tab` inside `#detail`, holding `#power`, Backup now, the Console button and `#pending`. `renderPending` writes `saveAreaHtml`; `#apply-btn`, `#test-btn`, `#queue-btn`, `#unqueue-btn` keep their ids and handlers. A never-applied server shows Create and start in `#power`, calling `applyNow`. The preflight note is one small line above the bar. The drawer calls `tabConsole(drawerEl)`, and its button is hidden on the Console tab. `Drafts.clearAll()` runs at sign-out and on a 401.
- [ ] **Step 4: Run** the smoke and the smokes for console, overview and detail_race. Expected: PASS.
- [ ] **Step 5: Commit** "Admin: action bar".

### Task 9: The other pages, the look, the release

**Files:**
- Modify: `mudhut/static/app.js` (`openSettingsDialog`, page headers), `mudhut/static/admin.css`, `mudhut/static/changelog.js`, `mudhut/__init__.py`
- Test: `tests/test_admin_redesign.py`
- Outside the repo: `D:\Projects\mudhut-redesign-preview\harness\admin52.py`

- [ ] **Step 1: Add Python tests:** `admin-shell.js`, `admin-home.js`, `admin-settings.js` and `admin.css` return 404 on the player port (use the app from `main.player_only`) and 200 on the admin port; no `border-radius` above 6 px in `admin.css` other than the `50%` dots; no `color: var(--faint)` in `admin.css`.
- [ ] **Step 2: Run.** Expected: FAIL on whatever is unfinished.
- [ ] **Step 3: Restyle** People, Requests, Containers, Mudhut settings (`#settings/<section>`, list and open section), dialogs and the sign-in forms in `admin.css`. Finish the phone rules: stacked Home rows, and at 320 px the bar shows the dot, icon-only power and the save area, wrapping if needed. Set version 0.52.0 and add a matching changelog entry.
- [ ] **Step 4: Write `admin52.py` and run it** with `demo.py` at 5, 21 and 50 servers (`MH_SERVERS`), at 320, 390, 768 and 1440 px, light and dark, including a 40-character name. Visit Home, each tab, each Content part, each Settings section, People, Requests, Containers and Mudhut settings. Expected output: `problems: 0`, covering horizontal overflow, the bar covering the last element, missing focus rings and console errors. Compare Home and the server page against `admin.html` by eye.
- [ ] **Step 5: Run the full suite.** Expected: all pass.
- [ ] **Step 6: Commit** "Mudhut 0.52.0: new admin pages".
