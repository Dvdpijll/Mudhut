# Mudhut player-side redesign: design

Date: 2026-11-10. Target release: **Mudhut 0.51.0**, built on 0.50.3 (commit `66802c9` on `newlook`).
Approved in conversation 2026-11-10. The prototype is `D:\Projects\mudhut-concepts-claude\a2.html`. Screenshots are in `shots\a2-*.png`.

This replaces `2026-11-10-player-world-page-design.md` and its plan, which were never started. Their favourites design is
carried over (Part 6). Their "worlds only asked for stay visible" part is dropped (Part 5).

## Intent
Players come to the page to do three things:
- join the first time,
- find the address,
- get the pack.

The user watched four real players fail at this. The popup was cramped, the home rows had four stacked buttons, and the
page "doesn't look like it's built for the page".

The user's decisions, all on 2026-11-10:
- **Direction A2 approved** ("pretty good"). Hearth's look is built on one full-width grid. It takes the Lobby's bottom
  panels (Coming up / Activity / Jump back in), its plain buttons, and the dark **bar along the bottom**. There is no left
  menu on the player side. This supersedes the earlier rule "keep the 0.50.3 home page as it is". A2 keeps that page's
  scene, greeting and warmth.
- **A dedicated setup page** ("nice and easy set up page"), with ticked extras included in this release.
- **Mudhut suggests extras automatically**, aware of the pack. Example: "Foundry already has Oculus, so all you need is a
  shader pack."
- **A player never sees a world they have not been given access to.** It does not show in lists or banners, and a direct
  link does not reveal it either.
- **Access requests should not exist.** The general Requests tab is the only thing players can ask through.
- **Later, not in this release:** players search for extras and save them to their account (memory
  `mudhut-player-extras`). The setup page must leave room for that search box.

## Constraints
- **Keep Mudhut's palette and type.** Use the `style.css` tokens, the serif headings (`--serif`) and Inter text.
  - New tokens are allowed only for the bottom bar (see the shell section), defined for both light and dark.
  - Corners are 2 to 6 px. No pills. Button groups are plain and bordered.
- **Screen sizes.** Every page must hold at 5, 21 and 50 worlds, at 320 / 390 / 768 / 1440 px, in light and dark. There
  must be no horizontal page scroll.
- **The admin UI is untouched**, except where Part 5 removes access requests.
- **Release bookkeeping.** Add a CHANGELOG entry and bump `__version__` in the same change (a test enforces this).
- **Safety.** No production data, Docker volumes or deploys. The user deploys. Use the demo harness for screenshots.

## Part 1: the shell (every player page)
- **Width.** One centred content area: max 1312 px plus 64 px gutters at 1440. Gutters are 16 px below 760 px.
  - The top bar, the hero text, the panels, the tables and the bottom bar all share these left and right edges.
- **Top bar.**
  - Mudhut wordmark.
  - Worlds, Events, People and Requests: the existing views, restyled to the shell.
  - On the right, the player's face, name and "4h 08m this week".
  - On a phone, the links drop onto a second row that scrolls sideways.
- **Bottom bar (fixed, every page that has a world in focus).** It holds, in order:
  - the world picture, name and state ("3 playing of 10", or "Asleep, wakes when you join");
  - "Needs": the loader, version and mod count;
  - the address with **Copy address**;
  - the main action:
    - **Install modpack** / **Install Fabric** opens the setup page;
    - **How to join** opens the world page at Join, for vanilla;
    - **Download for Prism** on the setup page itself.
- **Which world the bar shows.**
  - On the home page: the world the player last played (from `player_seen`), labelled "Last played". If they never
    played: the featured world, else the first world, labelled "Start here".
  - It is not shown when the player has no worlds.
- **Bar colours.**
  - It uses its own tokens (`--bar-bg`, `--bar-ink`, `--bar-muted`, `--bar-line`, `--bar-go`), so it stays dark in both
    themes.
  - Page content gets bottom padding equal to the bar height, so nothing is ever hidden under it.
- **Bar on a phone.** The picture, Copy address and the main action only.

## Part 2: home page (`/play`)
In order, as the prototype shows:
1. **Hero.**
   - The existing pixel scene, with its time-of-day sky.
   - The greeting line ("Good evening, Josh.").
   - The headline is live: "4 friends are playing on 2 worlds."
     - Fallback with nobody on: "Nobody's on right now. Your worlds wake up when you join."
   - A row of who's on: face, name, world and "on for 2h 10m". It scrolls sideways on a phone.
2. **Right now.** Big cards for the online worlds, plus the featured world if it is not online.
   - Each card has the picture, name, favourite star, description, loader line and the people on it.
   - Each card has three actions:
     - **Copy address** (the address itself is the button),
     - **Install modpack** / **Install Fabric** / **How to join**,
     - Open world.
   - Two cards per row on desktop, one on a phone. With more than 4, show the 4 busiest and the rest go in the table.
3. **Three panels.**
   - Coming up: events, with Going / I'm coming.
   - Activity: today's `lately` feed.
   - Jump back in: the player's top 4 worlds by their play time, with this week and all time, and a copy button.
4. **All worlds.**
   - Filters: All / Favourites / Online. Favourites only appears once something is starred. The choice is remembered in
     localStorage.
   - Search appears above 8 worlds. It matches name, description and address, case-insensitively.
   - The table lists every world the player can see except the cards above it.
     - Columns: picture, name + star + description, version + mod count, right now (state plus "Last on: …"), the
       player's own all-time hours, Copy address and Open.
     - On a phone, each row becomes a stacked card.
- Admin preview of the player page: no stars, and the bar uses the featured or first world.

## Part 3: world page (`/play#<id>`, replaces `#srv-dlg`)
- **A real view, not a dialog.**
  - Routing as in the replaced spec: the hash pushes history, Back works, and the first load follows the hash.
  - `#invite=` keeps priority. The list's scroll position is restored when the player comes back to it.
- **Scene header.**
  - The banner picture if the world has one, else the painted scene.
  - "← All worlds".
  - The name, large, in the serif, with the description under it.
  - On the right: the faces of who's on and "3 playing", or the state word.
- **Sticky section links:** Join · Chat · Places · Screenshots · Stats, with Live map and the favourite star on the right.
  - A link only shows if that section exists for this world (see `web_chat`, `places` and `screenshots`).
- **Main column.**
  1. **Status line.** "You're on the whitelist as JoshMC. It's running. Join any time." The asleep and switched-off
     versions are worded to match.
  2. **Get ready to play.**
     - **Pack or loader worlds:** two choices side by side (stacked on a phone).
       - With Prism Launcher (marked "Easiest"): three short steps and a button to the setup page.
       - By hand in the Minecraft launcher: three steps, with the loader link and the mods zip.
     - **Vanilla:** "Nothing to install", and how to add the server.
  3. **Chat**, then **Places**, then **Screenshots**.
     - These reuse today's builders and binders (`bindExtras`, `drawChat`, `drawPlaces`, `drawShots`), restyled.
- **Side column:**
  - On now, with how long each person has been on.
  - Coming up, for this world's next event.
  - Most played this week (`playBoard`).
  - You on this world (stats).
  - About this world: Minecraft, loader, mods, mode, difficulty, running since, played in total.
- **Manage this server** stays at the bottom for managers, unchanged (`bindManage`).
- **Refresh.** The 30 s state refresh re-renders only if the HTML changed.
  - It never rebuilds while focus is in Manage or `[data-keep-typing]`.
  - It keeps the scroll position.
- **Sign-out.** `showGate()` hides the view, empties it and resets the hash.
- **Phone.** One column: header, Join, side panels, chat, places, screenshots. The address is reachable from the bottom
  bar on the first screen.

## Part 4: setup page (`/play#<id>/setup`) with extras and suggestions
- **Entry points.** Every Install modpack / Install <loader> button and the bar's main action.
  - It only exists for worlds with something to install. A vanilla world goes to the world page's Join section instead.
- **Layout.** Four numbered steps on the left (a real sequence) and a sticky "Your download" box on the right. On a phone,
  the box falls in under the steps.
  1. **Get Prism Launcher.**
     - Download for Windows, plus Mac or Linux.
     - "Already have it? Go to step 2."
     - Sign in once with the Microsoft account.
  2. **The pack.**
     - Name, Minecraft version, loader version and mod count, marked Required, with "See all N mods".
     - "Already in it for your game: Oculus, Embeddium, …": the pack's client-side mods (`CustomMod.client`), so
       players don't add duplicates.
  3. **Pick extras (optional).**
     - A suggestion tip at the top (see Suggestions below).
     - Then grouped ticks: Shader packs / Looks / Handy / the admin's own groups. Each row has its name, a one-line
       description, its kind and its size.
     - Ticking something ticks what it needs. Unticking takes away whatever depended on it, and a toast says so.
     - Leave room above the groups for the later search box.
  4. **Download, then add the server.**
     - Drag the file into Prism, then Launch, then Multiplayer and Add Server.
     - The address with Copy address.
  - **Folded at the bottom:** "Not using Prism? Set it up by hand". This holds the loader link and the mods zip,
    including the ticked extras.
- **Your download box.**
  - The pack plus each ticked extra with its size, the total, and **Download <world> for Prism**.
  - Note: "Your extras are saved in it. They only change your own game, never the server."
- **What each kind of world gets on the setup page:**

  | Join kind | Setup page shows |
  |---|---|
  | Custom pack (built in Mudhut) | All four steps, with extras and suggestions (uses the existing `custom.mrpack?x=`) |
  | Modrinth pack | Steps 1, 2 and 4 with the `.mrpack` download. No extras this release |
  | CurseForge pack | Step 1 (CurseForge app or Prism), then the pack page link, then step 4 |
  | Loader only (Fabric/Forge, no pack) | Step 1, "install <loader> <version>", then step 4. No extras this release |
  | packwiz | Step 1, the `pack.toml` link, then step 4 |

- **Admin-picked extras (existing `extras.py`)** stay as they are: added by the admin and resolved on Modrinth with
  their dependencies.
  - Their `recommended` flag still means "ticked to begin with".
  - The admin's extras page is untouched apart from one new switch (below).
- **Suggestions (new, `mudhut/suggest.py`).**
  - **The catalogue** is a small built-in list, curated in the code. Each entry has:
    - a role: shader support, shader pack, renderer/performance, animation, sound, keybind search;
    - Modrinth project ids;
    - the loaders and Minecraft ranges it fits.
  - **Role facts the logic relies on:**
    - Oculus provides shader support on Forge 1.16.5–1.20.1.
    - Iris provides it on Fabric/Quilt 1.16+ and NeoForge 1.21+.
    - Embeddium / Rubidium / Sodium are renderers. Each clashes with the others and with OptiFine.
    - A shader pack needs shader support.
    - OptiFine is never offered, because it is not on Modrinth.
  - **What a player is offered.** For a world, the suggestions are the catalogue entries that fit its Minecraft version
    and loader, minus:
    - anything the pack already has (matched by project id),
    - anything that clashes with what it has,
    - anything the admin already offers.
  - **Resolving.** Each one is resolved with the existing `extras.resolve` (newest fitting version plus its required
    dependencies). Anything that does not resolve is skipped quietly.
    - Results are cached per server and pack snapshot for 24 h, in meta `suggested:<sid>:<snapshot>`. Players never
      wait on Modrinth: if the cache is cold, the page shows the admin's extras, and the suggestions appear on the next
      load once a background resolve finishes.
  - **The tip** is worded from the role facts:
    - If the pack has shader support: "Shaders are ready to go. The <world> pack already has Oculus…, so all you need
      is a shader pack. <Most popular> is the one most people pick." with [Add <it>].
    - If not: "Want shaders while you're here? <world> is on <loader> <mc>, so shaders need <Iris|Oculus>." with
      [Add <support> and <pack>].
    - No tip if neither applies.
  - **The download.** `custom.mrpack?x=` accepts suggestion ids as well as admin extra ids. It looks up the cached
    `Extra` objects and refuses ids that are in neither list.
  - **The admin switch.** A new per-server MUDHUT_ONLY setting `suggest_extras` (default on): "Suggest extras to
    players automatically". It lives in the extras area of the admin.
- **Errors.**
  - If the pack file isn't ready, the download box says "The pack file is still being made. Try again in a minute."
  - A failed build shows a toast with the reason. The ticks are kept.

## Part 5: access: players only ever see their own worlds
- **`visible_to()` becomes "admin, or assigned"** (`player_servers`), and nothing else.
  - The `access_requests` clause goes.
  - Every player route that uses it changes behaviour to match: state, picture, map, wake, chat, places, screenshots,
    stats, people and lately.
- **Unknown or hidden world links** (`/play#skyblock`) show "No world here" and a button back to the player's worlds.
  - The page is the same whether the world exists or not, so it never confirms the world's name or picture.
- **Access requests removed everywhere.**
  - **Player:** the "Ask to join" button and the waiting/declined notes go. `POST /api/play/{sid}/request` returns 410.
  - **State:** `/api/play/state` no longer reads `access_requests`.
  - **Admin:**
    - The request list and approve/decline go: `GET /api/requests` (the access part),
      `POST /api/requests/{id}/approve|decline`, and its UI in `access-ui.js`.
    - The Overview's "players asking to join" count goes (main.py ~1615), and so does the notification kind
      `access_request` (~4076, `push_event` ~5243).
    - `mail_decision`'s access branches go.
    - Suggestions, mod requests and problem reports are untouched.
  - **Data.** At startup, waiting requests are closed silently, with no emails, and `access_requests` is dropped. A
    one-line history entry "access requests removed (N closed)" is written.
  - The "account changed → cancel waiting requests" code (~5213) goes with it.
- "Allowed" (pre-approved assignment) and the whitelist flows stay as they are.

## Part 6: favourites (carried over unchanged from the replaced spec)
- **Table** `player_favourites(player_id → players ON DELETE CASCADE, server_id, added_at, PK(player_id, server_id))`.
- **State.** `me.favourites` in `/api/play/state`: ids ordered by `added_at`, filtered by `visible_to`.
- **Endpoints.** `PUT` and `DELETE /api/play/favourites/{sid}`.
  - Both are idempotent and return `{"favourites": [...]}`.
  - Admin preview gets 400. A world the player can't see gets 404.
- **UI.** A star button with `aria-pressed` and a label ("Add Foundry to favourites"). It updates straight away and rolls
  back with a toast if the call fails.

## Part 7: the other player views
- **Events, People, Requests, Account and Sign-in** keep their content and behaviour. They move into the shell (top bar,
  grid and type sizes) and lose their pills and rounded bubbles.
- **Requests** is now the only place to ask for anything. Its wording is updated to say so: "Ask for a mod, a new world,
  or tell us something's broken".

## Testing
- **pytest, new `tests/test_player_redesign.py`.**
  - **Visibility:**
    - Unassigned worlds never appear in state, picture, map, wake, chat, places, screenshots, stats, people or lately.
    - A hidden id and a non-existent id give identical responses.
  - **Access removal:**
    - `POST /api/play/{sid}/request` gives 410.
    - The admin approve/decline routes are gone.
    - The startup migration closes waiting requests without email, drops the table, and writes the history line.
  - **Favourites:** idempotent, ordered, visibility-filtered, admin 400, cascade on player delete, signed out 401.
  - **Suggestions:**
    - Filtered by loader and version, as table tests: Forge 1.20.1 gets Oculus, Fabric 1.21 gets Iris, 1.12.2 gets no
      shader support.
    - Skips what the pack has and anything that clashes.
    - Unresolvable entries are skipped. The cache is keyed by snapshot.
    - `custom.mrpack?x=` accepts suggestion ids and refuses unknown ones.
    - `suggest_extras` off means none are offered.
  - **Bar world:** last played, then featured, then first.
  - The version and changelog match.
- **Rewrite** the tests that assert the old markup:
  - `test_ui_polish` (popup scroll, player smoke),
  - `popup_scroll_smoke.cjs` (becomes a world-page refresh smoke),
  - `play_signout_smoke.cjs`.
  - Delete the access-request tests, and list them in the plan.
- **Node smokes:**
  - deep link and Back;
  - the setup page's tick/untick dependency logic;
  - "No world here".
- **Full suite** green apart from deliberate rewrites.
- **Playwright on the demo harness** at 5, 21 and 50 worlds; 320, 390, 768 and 1440 px; light and dark.
  - Pages: home, world (top and Join), setup, No world here.
  - Checks: no horizontal scroll, the bar never covers content, keyboard focus is visible.
  - Screenshots go in the kit.

## Out of scope (recorded for later)
- **Personal extras** (search, saved to the account, re-resolved on updates, packwiz auto-update link, per-world switch
  and block list). It is the next feature (memory `mudhut-player-extras`).
- **Extras for Modrinth-pack and loader-only worlds.**
- **Admin redesign.** Its own spec comes next, from the decisions below.

## Appendix: admin redesign decisions so far (for its own spec)
- **Brief.** "A dashboard for home lab users: see it all and change it all, but simple, not tabbing through 20 buttons."
  It can be "crude and mechanical". The left server list stays.
- **Direction 1 chosen.**
  - **Server pages.** Six flat server tabs, each with a hint line ("107 mods, 3 updates", "1 not saved"). No sub-tabs.
    - Health, stats and history fold into Overview.
    - Pack, world, map, updates and files fold into Content.
    - Schedule and compose become Settings sections.
  - **Settings** is sectioned, one section open at a time, with a dot marking unsaved sections.
  - **One home per setting.** Overview cards link to the exact section.
  - **Fixed dark action bar:**
    - power controls, Backup now, and a Console drawer over any page;
    - "N changes not saved: Discard / Save / Save and apply". Unsaved changes survive tab switches.
    - Settings that save straight away are labelled.
  - **Home.**
    - Getting started folded to one line.
    - A Needs a look row.
    - The server table with filters (All / Running / Asleep / Off or new), with players, memory, CPU and last backup.
    - One row of graphs, and five activity lines.
    - Mudhut settings move to the sidebar foot.
  - Prototype: `D:\Projects\mudhut-concepts-claude\admin.html`.
- **Order after the player release.**
  1. Admin Overview and server page.
  2. People and Requests restyle.
  3. Containers and Mudhut settings.
