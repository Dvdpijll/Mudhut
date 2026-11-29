# Mudhut admin redesign: design

Date: 2026-11-10. Target release: **Mudhut 0.52.0**, built on 0.51.0 (branch `newlook`).
Approved in conversation 2026-11-10. The prototype is `D:\Projects\mudhut-concepts-claude\admin.html` (`admin.js`, `admin.css`).
Screenshots of today's admin are in that folder's `shots\` (`home.png`, `srv-*.png`).

## Intent
The brief: "A dashboard for home lab users: see it all and change it all, but simple, not tabbing through 20 buttons."
It can be crude and mechanical. The left server list stays.

The user's decisions, all on 2026-11-10:
- **Direction 1** from the admin prototype: flat server tabs, one home for each setting, a fixed action bar.
- **Everything in one release.** Every admin page changes in 0.52.0, in one deploy.
- **Re-house, don't rewrite.** The working tab contents move into the new frame. Only the frame, Home and the save model are new code.

Success means:
- An admin can see every server's state from Home, and reach any setting in at most three clicks.
- No sub-tabs anywhere.
- No admin behaviour is lost. Moderator permissions, the leave guard, jobs, Apply when empty and Test first all still work.
- The admin looks like the same product as the 0.51.0 player pages.
- It works at 320 px.

## Out of scope
- The player pages.
- New admin features. Only what the frame needs is added.
- Backend behaviour. `/api/home`, `/api/dashboard/metrics` and the server detail response already carry what the pages need.
  A field may be added only if a page below cannot be drawn without it. No route changes meaning.

## Part 1: shell and navigation
- **The sidebar replaces the top bar.** From top to bottom:
  - the brand, linking to Home;
  - Overview, People, Requests (with a count when any are waiting), Containers;
  - "Servers" with an Add button;
  - the server list in two groups: **Running** and a folded **Not running**. The Not running group opens by itself when the open server is in it. Each row has a dot, the name, and "N on" when running or "set up" when never applied;
  - a footer with Mudhut settings, What's new (keeps its unseen dot), Install app when offered, the signed-in name and Sign out.
- **Every page has an address** (hash routes):

  | Hash | Page |
  | --- | --- |
  | `#home` or empty | Home |
  | `#s/<id>` | Server, Overview tab |
  | `#s/<id>/<tab>` | `overview`, `console`, `players`, `backups`, `content`, `settings` |
  | `#s/<id>/content/<part>` | `pack`, `updates`, `world`, `map`, `files` |
  | `#s/<id>/settings/<section>` | a section from Part 4 |
  | `#people`, `#requests`, `#containers` | those pages |
  | `#settings/<section>` | a Mudhut settings section |

- Back and Forward work, and a reload stays on the same page.
- `#admin-invite=…` stays with the sign-in form and is not a route. The old `#suggestions` link goes to `#requests`.
- An unknown server id goes to Home. An unknown tab, part or section goes to the first one the person may open.
- **Old jump names keep working.** The code sets `S.tab = "health"` and similar in many places. One table maps every old tab key to its new place:
  - `overview`, `health`, `stats`, `history` → `overview`;
  - `console` → `console`; `people` → `players`; `backups` → `backups`;
  - `pack`, `updates`, `world`, `map`, `files` → `content/<key>`;
  - `settings` → `settings`; `tasks` → `settings/schedule`; `compose` → `settings/compose`.
- **Phone (under 760 px):** the sidebar is a drawer behind a menu button in a slim top strip with the brand. Choosing anything closes it.
- **Moderators:** only the servers they were given, and only what their permissions allow (`MOD_TABS`, `can()`). They get no Home, People-wide or Containers pages beyond what they get today. Home sends them to their first server, as now.

## Part 2: Home
From top to bottom:
1. **Header.** "Overview", then one line: "21 servers, 2 running, 4 players on. 3 things want a look." The last sentence is left out when nothing does. An Add server button sits on the right.
2. **Getting started**, when not finished: one folded line with "5 of 9 done", a progress bar and the next step. Opening it shows today's checklist.
3. **Needs a look**, shown only when `attention` has entries: one clickable line per entry, worst first (`bad`, `warn`, `info`). Each goes to the right place:
   - `health` → the server's Overview;
   - `pending` → its Settings;
   - `backup` → its Backups;
   - `job` → the server's Overview;
   - `suggestions` → Requests; `claims` → People;
   - `disk` → the graphs row.
4. **Servers table.**
   - Filters: All, Running, Asleep, Off or new, each with its count. The choice is remembered in the browser.
   - Search box above 8 servers. It matches name, address and type, in any case.
   - Columns: Server (picture, name), Type and version, State (dot and word), Players, Memory (meter and "9.7 / 14 GB", or a dash when off), CPU, Last backup (red when failed or missing), then Settings and Open buttons.
   - A "not applied" note follows the type when `pending > 0`.
   - The per-row actions in today's menu (start, stop, backups) stay in a small menu at the end of the row.
   - Under 760 px each row becomes a stacked card.
5. **One row of three graphs:** players online, memory, CPU, from today's `Dashboard` code.
6. **Recent activity:** five lines and See all, which shows all twelve in place.
7. **Removed servers**, folded, as today.

Today's update banner stays at the top of the main area on every page.

## Part 3: the server page
- **Header:** picture tile, name, a line with dot, state, type and version, and the address with a copy button. A breadcrumb above it reads Overview / Servers / name.
- **Job strip, interrupted-job note and health note** stay directly under the header, as today.
- **Six tabs with a small hint under each name. No second row.** A hint is left out when its number is not known yet:
  - Overview: "N warnings" when the health check has any;
  - Console: "live" when running;
  - Players: "N on, M allowed";
  - Backups: the time of the last backup;
  - Content: "N mods, M updates" when a pack is set;
  - Settings: "N not saved" when a draft exists.
- **Overview** stacks, in order:
  - four stat cards: State, Players, Memory, Version. Players, Memory and Version each have a "Change" link to the exact Settings section (`gameplay`, `resources`, `version`);
  - today's overview content that is not one of those cards;
  - the Health card (today's `tabHealth`);
  - graphs with 6 h, 24 h and 7 d (today's `tabStats`);
  - the last five history lines with See all, which opens the full `tabHistory` in place.
- **Console, Players, Backups** are today's `tabConsole`, `tabPeople` and `tabBackups`. Backups gains a "When backups run" card with the current schedule and a link to `settings/backups`.
- **Content** is a grid of summary cards: Modpack (or Server pack for CUSTOM), Updates, World, Live map, Files.
  - Each has one line of what it holds and an Open button.
  - Open goes to `#s/<id>/content/<part>`, which shows that card full width with a "Back to Content" link and the existing renderer inside. Only one is open at a time.
  - Cards the person's permissions forbid, or that do not apply to the server type, are left out.

### How the renderers move
- The existing renderers stay in `app.js` under their current names, because 34 test files cut code out of that file by name.
- Each renderer that must share a page (`tabOverview`, `tabHealth`, `tabStats`, `tabHistory`) takes an optional host element, defaulting to `$("#tab")`. Everything it looks up stays inside that host.
- The `tabGone` check (`S.tabSeq`) keeps protecting against answers that arrive after the page has moved on.
- `TAB_GROUPS`, the `.subtabs` row and their handlers are removed.

## Part 4: Settings
- A list of sections on the left, with one section open on the right. Each list item has a name and one line saying what is in it. Under 760 px the list is a select at the top.

  | Section | Holds | Saves |
  | --- | --- | --- |
  | `server` | FIELDS "Server" | draft |
  | `version` | FIELDS "Version" | draft |
  | `resources` ("Memory and sleep") | FIELDS "Resources" | draft |
  | `gameplay` | FIELDS "Gameplay" | draft |
  | `rules` ("Game rules") | today's game rules | straight away |
  | `access` | FIELDS "Access" | draft |
  | `playerpage` ("Player page") | FIELDS "Player page" | draft |
  | `picture` | today's picture card | straight away |
  | `backups` | FIELDS "Backups" | draft |
  | `schedule` | today's daily restart and `tabTasks` | straight away |
  | `safety` ("Crash guard") | today's crash guard | straight away |
  | `compose` ("Docker compose") | today's `tabCompose`, read-only | no saving |
  | `advanced` | FIELDS "Advanced" | draft |
  | `remove` ("Remove server") | today's remove card | straight away |

- Sections that save straight away carry a "Saves straight away" label. The others say "Changes collect in the bar below".
- **Permissions:** `settings` for the draft sections, `schedule` for `schedule`, `advanced` for `compose`. Moderators never get `remove`, as today.
- `FIELDS`, `fieldHtml`, locked fields, `only` and `hideFor` rules stay as they are.

## Part 5: the action bar and saving
A fixed dark bar along the bottom of every server page.

**Left to right:**
- dot, server name, state and uptime;
- power buttons, drawn by today's `renderPower` into `#power`. A never-applied server shows "Create and start" instead (the existing Apply);
- Backup now;
- Console, which opens a drawer over any tab with the live console and command box. Only one live console exists at a time: on the Console tab, the drawer button is hidden;
- the save area.

**The draft:**
- One draft per server: a map of field key to edited value, held in memory by `admin-settings.js`.
- Editing a field that returns to its saved value removes it from the draft.
- The draft survives switching sections and tabs, and the 20-second refresh.
- It is drawn over the latest saved settings, so only fields the admin edited override what is on the server.
- A section holding a draft change has a dot in the list, and the changed field is marked.

**The save area shows one of these, in priority order:**
1. **A draft exists:** "N changes not saved", then Discard, Save, Save and apply.
   - Save sends the settings exactly as today's Save does and clears the draft.
   - Save and apply saves and, only if that succeeded, runs today's `applyNow`.
   - A failed save keeps the draft and shows the error in the bar.
2. **Saved changes waiting:** "N saved, not applied", with the changed field names on hover or tap, then Apply, Apply when empty, Test first. Today's preflight note appears as one small line above the bar when there is one.
3. **Queued:** "N changes queued, will apply when empty", the status line, then Apply now and Cancel queue.
4. **Nothing pending:** the area is empty.

These replace today's `#pending` banner. `renderPending` keeps its name and writes the bar's save area.

**Leaving with a draft.** Leaving the server (another server, Home, People and so on, by click or by Back) asks with today's leave guard: Save, Discard or Stay. Choosing Stay puts the hash back. Switching tabs inside the server does not ask. Signing out, or a session ending, drops all drafts.

**Refresh rule.** The bar and the tab hints are only redrawn when their HTML changes, so focus and hover are not lost.

**Moderators** without the `settings` permission have no save area. Power and Backup now follow today's rules.

## Part 6: the other pages
- **People, Requests, Containers:** same content and behaviour, restyled to the new tokens inside the frame. Page header, cards and tables match Part 7.
- **Mudhut settings** is already a page with sections (`SETTINGS_SECTIONS`). It gets the same list-and-open-section layout as server Settings and the `#settings/<section>` address. Each section keeps saving on its own, and does not use the bar.
- **Add a server, What's new** and other dialogs keep working and pick up the new look.
- **Sign-in, setup and invite forms** are restyled and otherwise unchanged.

## Part 7: look
- Same tokens as the player pages (`style.css` `:root`): serif headings, `--panel`, `--line`, `--muted`, `--accent`, light and dark.
- Corners 2–6 px. No pills: a state is a dot and a word.
- Plain bordered cards and tables, matching `admin.css` in the prototype.
- Text never uses `--faint`.
- Long names and addresses are cut with an ellipsis or wrap. Nothing overflows its box or the page at any width from 320 px up.
- The bar never covers the last thing on the page.
- At 320 px the bar shows the dot, icon-only power buttons and the save area. Discard, Save and Save and apply stay as words and may wrap to a second row.
- Focus rings are visible on every control.

## Part 8: code
New files, loaded by `index.html`:
- `admin-shell.js`: routes, sidebar, drawer, the old-key table, the action bar frame, tab hints.
- `admin-home.js`: the Home page, its filters and search. Pure helpers for filtering and for ordering "Needs a look".
- `admin-settings.js`: the section list, drafts and the save area's states.
- `admin.css`: loaded after `style.css`, on `index.html` only.

Rules:
- `style.css` is shared with the player pages. Changes the admin needs go in `admin.css`.
- The new files stay off the public player port. `PLAYER_PATHS` does not change.
- `app.js` keeps the renderers. It loses the top bar wiring, `TAB_GROUPS`, the sub-tab row and whatever moves to the new files.

## Part 9: tests
- **Existing tests stay green.** Where a test pins markup this design removes (the sub-tab row, the hero, the banner), it moves to the new markup. It is not deleted unless the behaviour is gone.
- **New Node smokes, on the real scripts:**
  - routes: every address, Back, unknown ids, the old-key table, `#admin-invite=` left alone;
  - drafts: edit, un-edit, survive tab changes and refresh, overlay on newer saved settings, Discard, Save, Save and apply, a failed save keeping the draft, and Apply not running after a failed save;
  - save-area states and their priority;
  - leave guard: asks when leaving the server, not between tabs, and Stay restores the hash;
  - hints left out when unknown;
  - Home: filters, search, "Needs a look" order and targets;
  - moderators: tabs, Content cards and Settings sections follow permissions.
- **A Python test** that the new files are not served on the player port.
- **Playwright visual pass** on the demo harness at 320, 390, 768 and 1440 px, light and dark, with 5, 21 and 50 servers and a 40-character name:
  - no horizontal overflow;
  - the bar never covers the last element;
  - no console errors;
  - compared with `admin.html`.

## Release
`mudhut/__init__.py` to 0.52.0, with a matching "What's new" entry in `changelog.js`. One commit per plan task. Nothing is pushed or deployed: the user deploys.
