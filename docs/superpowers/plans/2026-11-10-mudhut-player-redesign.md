# Mudhut 0.51.0 Player Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the approved A2 player side: the shell and bottom bar, a new home page, a world page that replaces the popup,
a setup page with ticked extras and pack-aware suggestions, players only ever seeing their own worlds, access requests
removed, and favourites.

**Architecture:**
- **Backend.** Changes stay in `main.py` (routes and state), `db.py` (the new table and a startup migration) and one new
  pure module, `suggest.py`, which holds the catalogue and the logic. It reuses `extras.resolve` / `extras.extend_mrpack`.
- **Frontend.** The player page is split into small files loaded by `play.html`:
  - `play-shell.js`: top bar, bottom bar, routing;
  - `play-home.js`;
  - `play-world.js`;
  - `play-setup.js`.
  - `play.js` keeps `api()`, state loading, the gate, dialogs, chat/places/shots builders and Manage.
  - `play.css` is rewritten around the A2 grid.
- **The prototype is the visual reference:** `D:\Projects\mudhut-concepts-claude\a2.html`, plus `a2.css` / `a2.js` and
  `shots\a2-*.png`. Match it.

**Tech Stack:** FastAPI, SQLite (`mudhut.db.DB`), pydantic, plain JS (no build step), pytest with xdist, Node DOM smokes
(`tests/*.cjs` run from pytest), Playwright (Chrome channel) for the visual pass.

**Spec:** `docs/superpowers/specs/2026-11-10-mudhut-player-redesign-design.md`

## Global Constraints
- **Repo.** Work in `D:\Projects\mudhut-newlook`, branch `newlook`. The baseline is `b128597` (0.50.3 plus the spec).
  Never deploy, never touch production data, never push unless the user asks.
- **Release bookkeeping.** `mudhut/__init__.py` `__version__ = "0.51.0"` and a new top entry in
  `mudhut/static/changelog.js`, in the same task (a test enforces that they match).
- **Look.**
  - Keep the palette, the serif headings (`--serif`) and Inter text.
  - New tokens are allowed only for the bar: `--bar-bg`, `--bar-ink`, `--bar-muted`, `--bar-line`, `--bar-go`, defined
    for light and dark.
  - Corners are 2 to 6 px. No pills.
- **Layout.** Content max 1312 px plus 64 px gutters at 1440. Gutters are 16 px below 760 px. No horizontal page scroll at
  320 / 390 / 768 / 1440, in light and dark, with 5, 21 or 50 worlds.
- **Copy rules.**
  - Plain words, sentence case, no jargon.
  - People only ever see the live clock time, never slot labels.
  - Bar labels: "Last played" or "Start here". Buttons: "Copy address", "Install modpack", "Install <Loader>",
    "How to join", "Download for Prism", "Download <world> for Prism".
- **Visibility.** A player only ever sees worlds assigned to them (`player_servers`). A hidden id and a non-existent id
  must give identical responses.
- **Admin UI.** Untouched except the access-request removal (Task 1) and the `suggest_extras` switch (Task 5).
- **Test command.** `.venv/Scripts/python.exe -m pytest -q -n 8 -p no:cacheprovider` (about 2.5 min).

## Review Focus
1. **Access taken away mid-session.** The player's world page is open when an admin removes their assignment. The next
   30 s refresh must show "No world here", with no name, picture or address left on screen. (Task 7 smoke
   `world_page_smoke.cjs`, case "revoked".)
2. **The pack changes under ticked extras.** The admin applies a new pack snapshot while a player has suggestion extras
   ticked. Their download must not 500. `custom.mrpack` answers 404 "That extra is not offered", and the setup page drops
   ticks that are no longer listed. (Task 5 test `test_stale_suggestion_id_after_new_snapshot`, Task 8 smoke case
   "stale ticks".)
3. **Modrinth down or the cache cold.** `/api/play/state` must never wait on Modrinth. With no cache it returns admin
   extras only and starts one background resolve. (Task 5 test `test_state_never_waits_on_modrinth`.)
4. **A player with zero worlds.** Home shows the empty state ("No worlds yet. An admin will add you."), with no bar and no
   JS error. (Task 3 test `test_bar_none_without_worlds`, Task 6 smoke case "empty".)
5. **Long names and addresses at 320 px.** A 40-character world name and address at 320 px must wrap rather than widen
   the page, including inside the bar. (Task 9 Playwright check.)

---

### Task 1: Players see only their worlds, and access requests are removed

**Files:**
- Modify: `mudhut/main.py`:
  - `visible_to` (~5085);
  - `play_request` (~5222);
  - `/api/requests` and approve/decline (~4995–5030);
  - `mail_decision` access branches (~4961);
  - the Overview waiting count (~1615);
  - notification kind `access_request` (~4076, ~4085);
  - `push_event` (~5243);
  - the account-changed cancel (~5213);
  - `/api/play/state` request rows (~6112).
- Modify: `mudhut/db.py` (`_migrate`: close waiting requests, write the history line, drop the table).
- Modify: `mudhut/static/app.js` (remove `approveRequest`, `declineRequest`, the `[data-approve]` / `[data-decline]`
  wiring at ~3685–3700, and the access-request list on the Requests page). Modify `mudhut/static/access-ui.js` only
  where it renders access requests.
- Test: `tests/test_player_redesign.py` (new).
- Modify tests:
  - `tests/test_access.py`: delete `test_request_approve_flow_with_emails`,
    `test_changing_account_cancels_requests_and_names_are_unique`, `test_open_server_needs_no_request...` and
    `test_deleted_player_takes_assignments_and_requests_with_them`. Keep the name-uniqueness assertion as a new small
    test.
  - `tests/test_managers.py::test_manager_answers_requests_for_their_server_only`: delete.
  - `tests/test_webpush.py::test_join_requests_follow_the_players_permission`: delete.
  - `tests/access_ui_smoke.cjs`: drop the request cases.

**Interfaces:**
- Produces: `visible_to(me, server_id, s) -> bool`, true only for an admin preview or an assigned server.
  - `POST /api/play/{sid}/request` → 410 `{"detail": "Ask on the Requests page"}`.
  - `/api/requests/{id}/approve|decline` → 404 (routes removed).
  - The `access_requests` table no longer exists after startup.

- [ ] **Step 1: Write the failing tests** in `tests/test_player_redesign.py`:

```python
def test_unassigned_world_is_invisible_everywhere(admin):
    mine, other = create(admin), create(admin, "other")
    _, josh = player(admin, mine)
    st = josh.get("/api/play/state").json()
    assert [s["id"] for s in st["servers"]] == [mine]
    for path in (f"/api/play/{other}/picture/banner", f"/map/{other}/", f"/api/play/{other}/chat",
                 f"/api/play/{other}/places", f"/api/play/{other}/screenshots"):
        hidden, missing = josh.get(path), josh.get(path.replace(other, "nosuchworld"))
        assert hidden.status_code == missing.status_code and hidden.status_code in (403, 404)
        assert hidden.text.replace(other, "X") == missing.text.replace("nosuchworld", "X")
    assert josh.post(f"/api/play/{other}/wake").status_code == josh.post("/api/play/nosuchworld/wake").status_code
    admin.app.state.db.log(other, "dave", "whitelist add", {})
    assert all(i.get("server_id") != other for i in josh.get("/api/play/state").json().get("lately", []))
    assert all(other not in p.get("online_on_ids", []) for p in josh.get("/api/play/people").json())

def test_asking_to_join_is_gone(admin):
    mine, other = create(admin), create(admin, "other")
    _, josh = player(admin, mine)
    assert josh.post(f"/api/play/{other}/request").status_code == 410
    assert admin.c.post("/api/requests/1/approve").status_code == 404

def test_startup_closes_waiting_requests_quietly_and_drops_the_table(env_factory):
    # env with a pre-made access_requests table holding 2 waiting rows, reopened through DB()
    ...  # assert: table gone; history has "access requests removed (2 closed)"; FakeMail sent nothing
```

Build the third test the same way existing migration tests do: find one with `grep -n "_migrate" tests/`, create the
old table by hand on a temp DB, then open `DB(path)`.

- [ ] **Step 2:** Run `pytest tests/test_player_redesign.py -q`. Expected: 3 FAIL.
- [ ] **Step 3: Implement.**
  - `visible_to` = `me.get("admin") or server_id in assigned_ids(me["id"])`.
  - Every route listed under Files changes as described.
  - `_migrate` checks `sqlite_master` for `access_requests`, counts the rows `WHERE state='waiting'`, writes the history
    entry with `server_id=""`, `who="mudhut"`, action `access requests removed (N closed)`, then runs
    `DROP TABLE access_requests`.
  - Remove the `CREATE TABLE IF NOT EXISTS access_requests` block so it isn't recreated.
- [ ] **Step 4: Delete and adjust the tests** listed under Files. Add `test_mc_names_stay_unique` with the kept assertion.
- [ ] **Step 5:** Run the full suite. Expected: all pass.
- [ ] **Step 6: Commit**: "Players only see their own worlds; access requests removed".

### Task 2: Favourites on the player account

**Files:** Modify `mudhut/db.py` (schema) and `mudhut/main.py` (state and two routes). Test: `tests/test_player_redesign.py`.

**Interfaces:**
- Produces:
  - table `player_favourites(player_id INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE, server_id TEXT NOT
    NULL, added_at REAL NOT NULL, PRIMARY KEY(player_id, server_id))`;
  - `state["me"]["favourites"]: list[str]`, ordered by `added_at` and filtered by `visible_to`;
  - `PUT` / `DELETE /api/play/favourites/{sid}` → `{"favourites": [...]}`. Admin preview gets 400. Not visible gets 404.

- [ ] **Step 1: Write the failing tests**:
  - `test_favourites_idempotent_and_ordered`: star B then A, twice each, so the list is `[B, A]`. Delete A twice, so
    `[B]`.
  - `test_favourites_hidden_world_404_and_not_listed`.
  - `test_favourites_admin_preview_400`.
  - `test_favourites_cascade_on_player_delete`.
  - `test_favourites_signed_out_401`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.** Use `INSERT OR IGNORE`. A `DELETE` of a non-favourite still returns 200.
- [ ] **Step 4:** Run them. Expected: PASS.
- [ ] **Step 5: Commit**: "Player favourites".

### Task 3: Which world the bottom bar shows

**Files:** Modify `mudhut/main.py` (`/api/play/state`). Test: `tests/test_player_redesign.py`.

**Interfaces:**
- Produces: `state["bar"]`, which is one of:
  - `{"server_id": str, "label": "Last played"}`: the newest `player_seen.last_seen` for this player's `mc_name` among
    visible servers;
  - `{"server_id": str, "label": "Start here"}`: the featured world if visible, else the first in the state order;
  - `None` when no servers are visible.
- Admin preview: the featured world, else the first, labelled "Start here".

- [ ] **Step 1: Write the failing tests**:
  - `test_bar_last_played`: two worlds, `player_seen` rows dated so B is newer, so the bar is B, "Last played".
  - `test_bar_start_here_featured`.
  - `test_bar_none_without_worlds`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement** in the state builder.
- [ ] **Step 4:** Run them. Expected: PASS.
- [ ] **Step 5: Commit**: "Player state picks the bar's world".

### Task 4: Suggestion catalogue and logic (`suggest.py`, pure)

**Files:** Create `mudhut/suggest.py`. Test: `tests/test_suggest.py`.

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) Entry(id: str, kind: Literal["mod","resourcepack","shader"], role: str, title: str,
    note: str, loaders: tuple[str, ...], mc_min: str, mc_max: str, popular: bool = False)`.
  - `CATALOGUE: tuple[Entry, ...]`.
  - `PROVIDES: dict[str, str]`: project id → role, covering pack mods that already fill a role.
  - `CLASHES: dict[str, set[str]]`: role → roles it clashes with (renderer clashes with renderer and with `optifine`).
  - `offer(mc: str, loader: str, pack_ids: set[str], admin_ids: set[str]) -> list[Entry]`.
  - `needs(e: Entry, mc: str, loader: str, pack_ids: set[str]) -> list[str]`: ids of catalogue entries it needs that the pack lacks. A shader
    pack needs shader support.
  - `tip(world: str, mc: str, loader: str, pack_ids: set[str], offered: list[Entry]) -> Optional[dict]`, returning
    `{"text": str, "add": list[str], "label": str}`.
- Roles: `shader_support`, `shader_pack`, `renderer`, `animation`, `sound`, `keybinds`.
- Loader names match `mods.loaders_for()` output.

- [ ] **Step 1: Write the failing table tests.** Look up the Modrinth project ids once at authoring time and write them
  into `CATALOGUE`. The tests refer to entries by `role` and `title`, not ids:

```python
@pytest.mark.parametrize("mc,loader,want", [
    ("1.20.1", "forge", "Oculus"), ("1.19.2", "forge", "Oculus"), ("1.16.5", "forge", "Oculus"),
    ("1.21.1", "neoforge", "Iris Shaders"), ("1.21.10", "fabric", "Iris Shaders"), ("1.20.1", "fabric", "Iris Shaders"),
])
def test_shader_support_fits_loader_and_version(mc, loader, want):
    assert [e.title for e in offer(mc, loader, set(), set()) if e.role == "shader_support"] == [want]

def test_no_shader_support_on_1_12_2():
    assert not [e for e in offer("1.12.2", "forge", set(), set()) if e.role == "shader_support"]

def test_pack_with_oculus_gets_no_support_and_no_renderer_clash():
    have = {OCULUS_ID, EMBEDDIUM_ID}
    got = offer("1.20.1", "forge", have, set())
    assert not [e for e in got if e.role in ("shader_support", "renderer")]
    assert [e for e in got if e.role == "shader_pack"]

def test_admin_offered_items_are_not_repeated():
    comp = next(e for e in CATALOGUE if e.title == "Complementary Reimagined")
    assert comp not in offer("1.20.1", "forge", {OCULUS_ID}, {comp.id})

def test_tip_when_pack_has_shader_support():
    t = tip("Foundry", "1.20.1", "forge", {OCULUS_ID}, offer("1.20.1", "forge", {OCULUS_ID}, set()))
    assert t["text"].startswith("Shaders are ready to go.") and "Oculus" in t["text"] and t["label"] == "Add Complementary"

def test_tip_when_support_missing_adds_both():
    t = tip("TheBoys", "1.21.10", "fabric", set(), offer("1.21.10", "fabric", set(), set()))
    assert t["text"].startswith("Want shaders while you're here?") and "Iris" in t["text"] and len(t["add"]) == 2

def test_shader_pack_needs_support_only_when_missing():
    comp = next(e for e in CATALOGUE if e.title == "Complementary Reimagined")
    assert needs(comp, "1.20.1", "forge", {OCULUS_ID}) == []
    assert [e.title for e in CATALOGUE if e.id in needs(comp, "1.20.1", "forge", set())] == ["Oculus"]
    assert [e.title for e in CATALOGUE if e.id in needs(comp, "1.21.10", "fabric", set())] == ["Iris Shaders"]
```

  The catalogue at minimum covers:
  - shader support: Oculus (Forge 1.16.5–1.20.1); Iris (Fabric/Quilt 1.16+, NeoForge 1.21+);
  - renderers: Embeddium (Forge 1.20.1); Rubidium (Forge 1.16.5–1.19.2); Sodium (Fabric/Quilt, NeoForge 1.21+);
  - shader packs: Complementary Reimagined (`popular=True`), BSL;
  - Fresh Animations;
  - Not Enough Animations;
  - Sound Physics Remastered;
  - Controlling.

  OptiFine is never an entry. It sits only as the clash role `optifine` in `PROVIDES`.
- [ ] **Step 2:** Run `pytest tests/test_suggest.py -q`. Expected: FAIL (no module).
- [ ] **Step 3: Implement.** Compare Minecraft versions by the numeric tuple (`26.1` > `1.21.10`).
- [ ] **Step 4:** Run it. Expected: PASS.
- [ ] **Step 5: Commit**: "Pack-aware extras suggestions (catalogue)".

### Task 5: Suggestions served: resolve, cache, join info, download, admin switch

**Files:**
- Modify: `mudhut/main.py`:
  - `extras_for_join` (~5847) and `join_info` (~5856);
  - `custom_mrpack` (~3528);
  - `MUDHUT_ONLY` (line 51);
  - the extras admin routes (~3473) for the switch.
- Modify: `mudhut/models.py` (`ServerSettings.suggest_extras: bool = Field(True, description="Suggest extras to players
  automatically")`).
- Modify: `mudhut/static/app.js`, the extras admin area. Add one checkbox for `suggest_extras` that saves straight away,
  the same way the other MUDHUT_ONLY switches do.
- Test: `tests/test_player_redesign.py`.

**Interfaces:**
- Consumes: `suggest.offer`, `suggest.needs` and `suggest.tip` (Task 4); `extras.resolve` / `extras.view` /
  `extras.extend_mrpack`.
- Produces: `join_info(...)` for custom packs gains three keys:
  - `client_mods: list[str]`: titles of pack mods whose `client` side isn't `"unsupported"` and whose `server` side is
    `"unsupported"`, sorted;
  - `suggested: list[dict]`: `extras.view(x)` plus `"group": str` and `"needs": list[str]`;
  - `tip: Optional[dict]`.
- Cache: meta `suggested:<sid>:<snapshot>`, holding `{"at": float, "items": [Extra json], "needs": {id: [ids]}}`, kept for
  24 h.
- Background resolve: `suggest_warm(sid)` runs in a daemon thread and is started at most once per sid at a time.
- `custom.mrpack?x=` accepts ids from admin extras and cached suggestions. An unknown id gives 404 "That extra is not
  offered".

- [ ] **Step 1: Write the failing tests.** Use a fake Modrinth `get`, the way `tests/test_extras*.py` does (find with
  `grep -ln "extras.resolve\|def fake_get" tests/`).
  - `test_state_never_waits_on_modrinth`: cold cache plus a `get` that sleeps 5 s. State returns in under 1 s with
    `suggested == []`, and exactly one warm thread is started.
  - `test_suggested_listed_after_warm`: Forge 1.20.1 pack containing Oculus and Embeddium. After the warm: no
    support/renderer, Complementary present, and the `tip` starts "Shaders are ready to go."
  - `test_client_mods_listed`.
  - `test_custom_mrpack_accepts_suggestion_ids`: the zip index contains the shader file under `shaderpacks/`.
  - `test_stale_suggestion_id_after_new_snapshot`: 404 "That extra is not offered".
  - `test_suggest_extras_off_offers_none`.
  - `test_unresolvable_entry_skipped`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Group names come from the role:
    - `shader_support` / `shader_pack` → "Shader packs";
    - `renderer` → "Performance";
    - `animation` → "Looks";
    - `sound` / `keybinds` → "Handy".
  - Admin extras keep their kind-based group.
- [ ] **Step 4:** Run them. Expected: PASS. Then run the full suite.
- [ ] **Step 5: Commit**: "Serve extras suggestions to players".

### Task 6: Player shell and home page

**Files:**
- Modify: `mudhut/static/play.html`. New structure:
  - `<header class="x-top">`;
  - `<main id="view">` containing `#home`, `#world` and `#setup` views (sections, `hidden` toggled);
  - `<div id="bar" class="x-bar" hidden>`;
  - the gate, dialogs and toast as today;
  - delete `<dialog id="srv-dlg">`;
  - script tags in this order: pwa, scene, play, play-shell, play-home, play-world, play-setup.
- Create: `mudhut/static/play-shell.js` and `mudhut/static/play-home.js`.
- Modify: `mudhut/static/play.js`:
  - `load()` calls `Shell.render(state)` instead of `renderServers()`;
  - delete `openServer`, `restoreDlgScroll`, `row`, `renderServers`, `joinServer`;
  - keep `card()` builders only as far as Tasks 7 and 8 reuse them.
- Rewrite: `mudhut/static/play.css` around the A2 grid. Port the rules from the prototype's `a.css` + `a2.css`, keeping
  only selectors the new markup uses. Add the bar tokens to `style.css` `:root` and its dark block.
- Test: `tests/play_home_smoke.cjs` (new, run from `tests/test_ui_polish.py` as `test_player_home_smoke`, replacing
  `test_player_page_smoke`).

**Interfaces:**
- Consumes: `state.servers`, `state.me.favourites`, `state.bar`, `state.events`, `state.lately`, plus the play-time
  fields `state` already has per server.
- Produces:
  - `window.Shell` with:
    - `render(state)`;
    - `go(hash)`;
    - `bar(server, opts?: {label?: string, setup?: boolean})`;
    - `installAction(server) -> {label: string, href: string}`. Pack or loader worlds get `#<id>/setup` with "Install
      modpack" / "Install <Loader>". Vanilla gets `#<id>/join` with "How to join".
  - `window.Home` with `render(state)`.
  - Routing: `''` → home, `#<id>` → world, `#<id>/join` → world scrolled to Join, `#<id>/setup` → setup. `#invite=`
    keeps priority.

- [ ] **Step 1: Write the failing smoke** `tests/play_home_smoke.cjs`, following the existing jsdom-style harness in
  `tests/player_page_smoke.cjs`. Cases:
  - **21 worlds, 2 online:**
    - the "Right now" cards are exactly the online worlds plus the featured one;
    - the table holds the rest;
    - the headline reads "4 friends are playing on 2 worlds.";
    - the bar shows `state.bar`'s world with "Last played".
  - **Filters:** Favourites appears only when `me.favourites` is non-empty; Online filters the table; the choice persists
    in localStorage key `mudhut-play-filter`.
  - **Search** appears above 8 worlds and matches the address case-insensitively.
  - **More than 4 online:** only the 4 busiest get cards, and the rest are in the table.
  - **Empty:** zero servers gives "No worlds yet. An admin will add you.", no bar, no throw.
  - **Admin preview:** no star buttons.
  - **Star** click: `aria-pressed` flips straight away, and rolls back plus shows a toast when `api` rejects.
- [ ] **Step 2:** Run `pytest tests/test_ui_polish.py -q -k home`. Expected: FAIL.
- [ ] **Step 3: Implement** the shell and home to match `shots\a2-home.png` (desktop) and `shots\a2-phone-home.png`.
- [ ] **Step 4:** Run it. Expected: PASS.
- [ ] **Step 5: Commit**: "Player shell and home page".

### Task 7: World page view (replaces the popup)

**Files:**
- Create: `mudhut/static/play-world.js`. Modify `play.js` (move the section builders it needs onto `window.PlayParts`).
- Rewrite: `tests/popup_scroll_smoke.cjs` as `tests/world_page_smoke.cjs` and update its pytest caller in
  `tests/test_ui_polish.py` (`test_the_server_popup_keeps_its_scroll_position_on_refresh` becomes
  `test_world_page_keeps_scroll_on_refresh`). Update `tests/play_signout_smoke.cjs` for `#world`.

**Interfaces:**
- Consumes: `Shell.go`, `Shell.bar`, `Shell.installAction` (Task 6); `PlayParts.{steps, playBoard, extrasSections,
  bindExtras, bindStats, bindManage, drawChat, drawPlaces, drawShots}`.
- Produces: `window.World` with `render(server, state, section?: "join")` and `notFound()`.

- [ ] **Step 1: Write the failing smoke cases**:
  - **Deep link:** `#foundry` renders the header, then Back to `''` restores the home scroll position.
  - **Hidden link:** `#nosuchworld` and a hidden id both render the "No world here" copy exactly: "This link doesn't lead
    to a world you can play on. If someone sent it to you, ask them to get an admin to let you in."
  - **Refresh:** keeps the scroll position, skips the rebuild while an input inside `[data-keep-typing]` has focus, and
    skips it when the HTML is unchanged.
  - **Revoked:** the state refresh no longer lists the open world, so the view switches to `notFound()` and no address
    stays in the DOM.
  - **Sections:** a world with `web_chat=false` has no Chat link or section.
  - **Status line** wording for running, asleep and stopped.
  - **Sign-out:** `#world` is emptied and the hash is reset.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement** to match `shots\a2-world.png` and `shots\a2-phone-world.png`. On a phone, the "All worlds"
  button sits in the flow above the title, never over it.
- [ ] **Step 4:** Run them. Expected: PASS.
- [ ] **Step 5: Commit**: "World page replaces the popup".

### Task 8: Setup page

**Files:** Create `mudhut/static/play-setup.js`. Test: `tests/setup_page_smoke.cjs` with the pytest caller
`test_setup_page_smoke` in `tests/test_ui_polish.py`. Replace the old folded `extrasBlock` in `play.js` (delete it and
the `EXTRA_PICKS` / `EXTRA_OPEN` maps). Update `tests/extras_ui_smoke.cjs` to drive the new page.

**Interfaces:**
- Consumes: `join` (`download`, `extras`, `suggested`, `tip`, `client_mods`, `extras_url`, `manual`, `kind`, `page`,
  `packwiz`); `Shell.bar(server, {setup: true})`.
- Produces: `window.Setup` with `render(server, state)`.
  - The download link is built as `${extras_url}?x=${ids.join(",")}`, or `download` when nothing is ticked.
  - Ticks are kept in sessionStorage key `mudhut-extras-<sid>`, filtered against the current offer on every render.

- [ ] **Step 1: Write the failing smoke cases**:
  - **Steps:** custom pack shows steps 1 to 4. A Modrinth pack shows steps 1, 2 and 4 and no extras. CurseForge shows
    the pack page link. Loader-only shows "install <loader> <version>".
  - **Client mods:** `client_mods` renders "Already in it for your game: Oculus, Embeddium. You don't need to add
    these."
  - **Ticking:** a suggestion with `needs` ticks the needed item and toasts "<A> needs <B>, so that's ticked too".
    Unticking B unticks A.
  - **Summary:** the box total and count update. The link equals `extras_url + "?x=" + ids`.
  - **Tip button:** the tip's [Add …] button ticks `tip.add` and the tip disappears.
  - **Stale ticks:** sessionStorage holds an id no longer offered, so it is dropped silently.
  - **Bar:** the main action reads "Download for Prism" and uses the same link.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement** to match `shots\a2-setup.png`, `shots\a2-setup-tip.png` and `shots\a2-phone-setup.png`.
- [ ] **Step 4:** Run them, plus `tests/test_ui_polish.py`. Expected: PASS.
- [ ] **Step 5: Commit**: "Setup page with extras and suggestions".

### Task 9: Other views restyled, release, and the visual pass

**Files:**
- Modify: `play.html` / `play.css`. The Account, Requests (`#sug-dlg`) and People dialogs plus the gate move to the shell
  type and buttons, with no pills. The Events link scrolls to Coming up.
- Requests intro copy becomes: "Ask for a mod, a new world, or tell us something's broken".
- Modify: `mudhut/__init__.py` (`0.51.0`) and `mudhut/static/changelog.js` (new top entry, dated on the day of the
  commit, plain admin-facing words). Items:
  - the new player pages and bottom bar;
  - setup page with extras and suggestions;
  - players only see their own worlds;
  - access requests removed;
  - favourites;
  - the "Suggest extras to players automatically" switch.
- Visual harness: `D:\Projects\mudhut-redesign-preview\harness\demo.py` (outside the repo, never committed). Set
  `MH_SERVERS` to 5, 21 or 50.

- [ ] **Step 1:** Run `pytest tests/test_ui_polish.py -q -k "plain_wording or heavier or widen"`. Expected: PASS.
- [ ] **Step 2: Restyle** the dialogs and gate, then run that command again. Expected: PASS.
- [ ] **Step 3: Bump the version and changelog**, then run `pytest -q -k version`. Expected: PASS.
- [ ] **Step 4:** Run the full suite. Expected: all pass.
- [ ] **Step 5: Playwright pass.**
  - The demo runs at 5, 21 and 50 worlds. Use one demo world with a 40-character name and address.
  - Pages: home, world (top and `#…/join`), setup and No world here.
  - Sizes 320 / 390 / 768 / 1440, light and dark.
  - Assert `document.documentElement.scrollWidth <= innerWidth` on every page.
  - Assert the bar never covers the last element: scroll to the bottom, then check the last child's bottom edge is at
    or above the bar's top.
  - Tab through each page and confirm the focus ring is visible.
  - Save the screenshots to `D:\Projects\mudhut-redesign-preview\player-0.51\` and compare them side by side with the
    prototype's `shots\a2-*.png`. Fix differences until they match.
- [ ] **Step 6: Commit**: "Mudhut 0.51.0: new player pages".
