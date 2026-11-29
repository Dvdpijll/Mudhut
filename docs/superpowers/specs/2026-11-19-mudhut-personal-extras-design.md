# Personal extras: players search for their own extras and keep them

Status: **decided by the owner 2026-11-19. Built as Mudhut 0.53.0 on branch `release/0.53`** (off `release/0.52.4`; the 0.52.4
branch and its staged image are not changed). What was built, and what was checked, is in
`docs/reviews/2026-11-19-0.53.0-personal-extras.md`. Where the build differs from the first draft of this spec, the text below
is the one that matches the code. Follows the player redesign
(`2026-11-10-mudhut-player-redesign-design.md`), which left a gap in step 3 of the setup page for exactly this.

## Decisions (made)

1. **The per-world switch is off to begin with.** Staff turn it on for each world with one click. Nothing changes for any
   player the day this ships.
2. **What a player can add:** mods that only matter on their own game, shader packs and resource packs, all from Modrinth.
3. **Mods the server also needs, or that Modrinth is unclear about:** the "server needs it too" ones are refused. Unclear
   ones are allowed with a plain warning ("This might stop you joining. If it does, take it out here").
4. **Limits per player per world: 20 extras and 250 MB.** They are per-world settings with those defaults, changeable by an
   admin or the owner next to the on/off switch.
5. **No block list in the first version.** The first version has the switch, staff can see what each player added, and staff
   can remove any item.
6. **Two ways to get the result, both in the first version:** the file download (drag into Prism) and **a private
   auto-updating Prism link** (packwiz) that updates the pack and the player's extras on Launch. The owner wants both.
7. **The ticks players make from the admin's and suggested lists are saved to their account too.** Today they live only in
   the browser tab and are lost when it closes.

## What a player sees

Only on a world that has a custom pack and has the switch turned on. For every other world nothing changes.

The setup page, step 3 ("Pick extras"), gains:

- **A search box** above the groups, with three small buttons beside it: Mods, Shader packs, Resource packs.
- **Search results** for that world's exact Minecraft version and loader. Each shows the name, one line about it,
  the size and a button. Anything already in the pack is shown as "Already in the pack, you have it" and has no
  button. Something that clashes with the pack (two renderers, say) says why and has no button.
- **A group called "Yours"**, at the top of the list, holding what they have added. Each row shows the name, its
  kind, its size and a Remove link. Adding something that needs another mod ticks the other mod too and says so.
  Removing it takes the needed one away unless something else uses it. A row Modrinth was unclear about carries the
  warning in words.
- **A small line under the group:** "3 of 20 extras, 41 MB of 250 MB. Only you can see these. They change your own game,
  never the server." (The numbers are the world's limits.)
- **The download box** on the right counts them with the rest and its button gives the pack plus everything ticked.
- **A box called "Keep it up to date in Prism"** (step 4, below the download button), see "The private Prism link".
- **When a world has no build for an extra** (after the pack moves to a new Minecraft version): the item moves to
  "Waiting for a version", greyed out, with the words "Comes back by itself when it has one." It is never thrown away.
- **When something failed to resolve** (Modrinth was unreachable): the search says "Couldn't reach Modrinth just now.
  Try again in a minute." Nothing is saved half-done.

The look follows the rest of the player page: the original palette, serif headings, square corners. Phone width gets one
column with the search box on top. A player only ever reaches worlds an admin gave them; asking about any other world
gets the same "No such server" answer as a world that does not exist.

## The private Prism link

For players who would rather not drag a file in every time. It is a web address Prism can follow, so the pack and the
player's extras are refreshed each time they press Launch.

**What the player sees** (inside the step 4 box, only while signed in, only for this world):

- The link itself, with a **Copy** button.
- Short steps, shown with the link when it is made. Prism has no "paste a packwiz link" button, so these are packwiz's own
  documented way of using a link with Prism: (1) make an empty instance with the world's Minecraft version and loader (and do not
  also import the downloaded file, or everything is installed twice); (2) put `packwiz-installer-bootstrap.jar` in that instance's
  Minecraft folder (the page links to it); (3) in the instance's Settings, Custom commands, paste one line into Pre-launch command
  (the page shows it with a Copy button): `"$INST_JAVA" -jar packwiz-installer-bootstrap.jar <the link>`; (4) press Launch, and
  from then on the pack and the extras update by themselves each time. These steps follow packwiz's documentation; they have not
  been run against a real Prism install from here (see the review).
- The warning, in words, directly above the link: "**Anyone who has this link can download your pack, with your extras.
  It is a private link. Don't post it anywhere public.**"
- A **Regenerate** button: "Make a new link. The old one stops working at once."
- A player who has never made one sees a button "Make my link" and nothing else. Links are made on request, not for everyone.

**What it serves:** the world's pack as a packwiz pack, plus that player's saved extras (their own and the offered ones they
ticked), so a new extra appears on their next launch. Read-only, and nothing else: no other player's extras, no other world,
no admin data, no server address or settings. Both mods and the shader and resource pack files are listed with their
Modrinth CDN addresses and checksums, the same way the existing packwiz pack lists the pack's own mods.

**The address:** a long random token (32 bytes from the system's secure generator, written in URL-safe letters). It has no
player name, account number or world name in it. Only a **hash** of it is stored, so nobody who can read the database can
recover a working link. The player sees the full link **when it is made or regenerated**, with Copy. On later visits the
page shows "You have a link (made on 3 Nov, last used yesterday)" and a Regenerate button, because Mudhut cannot show a link
back: it never kept the token. That is the price of storing only a hash, and the page says it in a few words ("Lost it?
Make a new one.").

**When it stops working,** at once, with the same plain answer in every case:

- the player pressed **Regenerate** (the old one stops, the new one works);
- **staff revoked it** from the admin Players page (written to the history log with who did it);
- the world's **switch is off**;
- the player is **switched off** or **deleted**, or is **no longer given the world** (a player only ever reaches worlds they were given);
- the world is **deleted for good**, or removed from Mudhut (it comes back to life if the world is brought back and the
  switch is on, unless the link was regenerated or revoked meanwhile).

**One answer for every failure:** a token that is unknown, revoked, regenerated, expired, for a switched-off world or for a
disabled player all get the same plain "404 Not found" with the same words and the same shape, so the answer gives no hint
which of them it was.

**Rate limits:** one link may be fetched 600 times a minute (a launch fetches roughly one file per mod, so a 100-mod pack fits
easily); past that it answers 429. Separately, after 60 wrong tokens in ten minutes (from anyone: behind Docker every client looks
like the same address, so this is counted overall, not per caller) further wrong tokens answer 429 instead of 404, while real links
keep working. 256 bits of randomness makes guessing hopeless in any case; the limits also protect the server from a looping Prism.
Making links is limited to 10 a minute per player, and searching to 30 a minute per player.

**Why it is only "private", not secret:** anyone holding the link can download that player's pack and extras. It is like a
private link to a shared document. The page says so in plain words (above), and so does this spec.

## What is stored, and where

Two new tables in Mudhut's own database (`mudhut.db`, the same file as everything else). They are **additive only**: no
existing table is changed, so the previous release (0.52.4) opens a database that already has them and ignores them.

**`player_extras`**

| Column | Meaning |
|---|---|
| player_id | The player. Deleting the player deletes their rows (like their favourites do today). |
| server_id | The world. No link to the server table, so removing a world and bringing it back keeps the rows. |
| project_id | The Modrinth project. With the two above, the key: one row per extra. |
| source | `own` (they searched for it) or `offered` (they ticked something from the admin's or suggested list). |
| kind | mod, shader or resource pack. |
| resolved | For `own` rows only: the exact files to download, as the existing extras code produces them (name, address, checksums, size). |
| warn | Empty, or the plain reason Modrinth's fields were unclear. |
| for_minecraft, for_loader | What it was resolved for, so a change is noticed. |
| state | `ready` or `waiting` (no version yet). |
| added_at, checked_at | When added, and when last re-resolved. |

One more kind of row lives here, with source `marker` and project `_ticks_set`: it records that the player has chosen their ticks at
least once, so an empty list afterwards means "none" and not "start with the admin's suggestions". It is never shown or counted.
The first time the page loads, whatever it shows ticked (the admin's suggestions) is saved, so the download holds exactly what the
page says.

**`player_pack_links`**

| Column | Meaning |
|---|---|
| token_hash | SHA-256 of the token. The key. The token itself is never stored. |
| player_id | The player. Deleting the player deletes their links. |
| server_id | The world it serves. Never read from the request: the link decides it. |
| created_at | When made. |
| last_used | When Prism last fetched it (day precision is enough, kept to help staff spot a leaked link). |
| revoked_at, revoked_by | Empty while live. Staff or the player (Regenerate) set them. Rows are kept, not deleted, for the history. |

One live link per player per world. Regenerate revokes the old row and makes a new one in one step.

What is **not** stored: what a player searched for. Search words are used once and forgotten.

**Download addresses are checked every time they are stored or used.** A stored file address is accepted only if it is HTTPS
on Modrinth's CDN host (`cdn.modrinth.com`), with its checksums kept (the SHA-1 and SHA-512 are stored with each file). A row
that points anywhere else is refused at save time and ignored at download time, and the existing outbound rules still apply
to anything Mudhut itself fetches.

**What Modrinth's "client side" and "server side" fields decide** (for mods; shaders and resource packs are always allowed):

| Modrinth says | Mudhut does |
|---|---|
| Server side `required`, client `required` or `optional` | **Refused**: "<mod> is needed on the server as well, so it can't be a personal extra." |
| Server side `required` or `optional`, client `unsupported` | **Refused**: "<mod> only works on the server, so there is nothing to install on your own game." |
| Server side `unsupported`, client `required` or `optional` | Allowed. |
| Server side `optional`, client `required` or `optional` | Allowed (client-side mod that also works on the server). |
| Either field missing, empty, `unknown` or anything else; or both `unsupported` | **Unclear**: allowed, with the plain warning. |

Mudhut never guesses "client only". If the two fields cannot be read cleanly, the extra is unclear.

**How it is kept current:** whenever the player opens the setup page or downloads, any row older than 24 hours is checked
again. Same Minecraft version: it moves to the newest build. A different Minecraft version or loader: it is resolved again
from scratch, and if there is no build it becomes `waiting`. If Modrinth cannot be reached, the last good answer is used and
nothing is changed. The packwiz link uses the stored answers and does not call Modrinth when Prism asks (it is quick and
works if Modrinth is slow); the re-check happens when the player opens the page.

**The routes:**

- Signed-in player: search, list, add, remove (with limits and rate limit of 30 searches a minute), the file download
  (`mine.mrpack`: the pack plus their ticked offered extras plus their own), and make or regenerate the Prism link.
- Staff (signed in, with access to the world): list a player's extras for a world, remove one, revoke the link.
- Public, but only by token: the packwiz files (`pack.toml`, `index.toml`, the `.pw.toml` files). Nothing else.
- The existing public pack route stays as it is and still accepts only ids the admin offered or Mudhut suggested, so it can
  never be used to make Mudhut fetch an arbitrary project.

**Per-world settings** (admin and owner only, next to the existing extras controls, saved with the other world settings):

- `player_extras` — the switch, off by default.
- `player_extras_max` — most extras per player, default 20.
- `player_extras_mb` — most megabytes per player, default 250.

Turning the switch off hides the box and the download falls back to the plain pack; saved rows stay, so turning it on again
brings them back. The Prism links stop working while it is off and work again when it is on.

## What staff can see and do

- **On the admin Players page, per player and world:** a list, "Their extras": name, kind, version, when added, and
  which are waiting. And whether the player has a Prism link and when it was last used. Moderators see only the worlds they
  are allowed (`staff_servers`).
- **Where:** in each player's sheet on the Players page ("Own extras and Prism links": per world, the link line, a Remove on each
  item and "Turn the Prism link off"), and in the world's Modpack tab under "Players' own extras", which also holds the switch and
  the two limits.
- **Remove** on any item. It goes from that player's list at once and they see it as removed the next time they open the page.
- **Revoke link** per player and world. It stops that link at once, and the player sees "Your link was turned off by staff.
  Make a new one if you still want one." Staff cannot see the link itself (they never could: only a hash is stored).
- **The history log records** each staff remove and each link revoke with who did it, and each player add, remove, link
  made and link regenerated (actor: the player's name, detail: the extra's name or "Prism link").
- Staff **cannot** see what players searched for, cannot add things for a player, and other players see none of it.
- The per-world switch and limits live next to the existing extras controls on the world's page.

## What happens on a restart or a restore

- **Mudhut restarts or is updated (including to 0.52.4 and to 0.53.0):** nothing. The data is in the database file on `/data`;
  no game server is touched and none is recreated.
- **Going back to 0.52.4 after 0.53.0:** the older code opens a database that already has the two new tables and works
  normally, ignoring them. (A test covers this.) Players lose nothing; the new features just are not there while it is old.
- **A world is restored from a backup:** extras are not part of a world, so they are not touched. If the restore brings back
  an older Minecraft version, the next visit re-resolves each extra for it, and `waiting` covers anything without a build.
  Prism links keep working (they are decided by the token, not by the world's files).
- **A world is removed and later brought back:** rows and links are kept (there is no link to the server table) but nobody can
  use them while it is gone, because the link serves nothing for a world that is not there and players only see worlds
  they are given. When a world is deleted for good, its rows and links must go with it. Today nothing clears a player's
  per-world rows (favourites, say) at that point, so the build adds this for the new tables and tests it.
- **Mudhut's own database is restored** (the rollback in the release notes): player lists and links go back to that copy.
  Nothing breaks; a player may have to add back what they added since, or make a new link.
- **A player is deleted:** their rows and links go with them. **A player is switched off:** rows stay but nothing is reachable,
  and the link stops working at once.
- **The pack changes:** if the pack now includes something a player had added, that row is shown as "Now part of the pack"
  and is dropped from their download and link so it is not doubled.

## Privacy

- **Nothing is public except the private link, and the link is only as public as the person holding it.** Search, the list
  and the file download all need the player to be signed in. The Prism link needs no sign-in (Prism cannot sign in), which
  is why it is a long random token, stored hashed, shown only to its owner and revocable by them and by staff.
- **Anyone holding the link can download that player's pack, with their extras.** It is like a private link to a shared
  document. The page, this spec and the release notes say so in plain words.
- **The link reveals nothing else:** no player name, other players, other worlds, the server's address, settings or admin
  data. A bad token gets one plain 404.
- **Nothing is sent out about it.** No email, no push notification, no webhook, no admin alert is created when a player
  adds or removes an extra or makes a link. Staff only see it if they open the page.
- **The only outside traffic** is from the Mudhut server to Modrinth to search and look up versions, through the existing
  outbound rules (checked addresses, HTTPS only). It carries the search words and the project, with no player name, email
  or account number. When the player's own PC downloads the files (by the file or by Prism), it fetches them from Modrinth's
  CDN, as with any Modrinth download.
- **No world is revealed.** A player can only search or list for a world that was assigned to them. Other worlds answer as if
  they did not exist.

## The first version (what is being built, as 0.53.0)

- The per-world switch (off by default), the two limits, and their effect on the setup page.
- The search box for the three kinds, filtered to the world's version and loader, with the "already in the pack" and
  "clashes" markers, and the side rules above.
- The "Yours" group: add, remove, dependencies, the counts and limits.
- Saved to the account: both their own extras and the ticks of the admin's and suggested extras.
- The signed-in file download that includes all of it.
- **The private Prism link:** make, copy, regenerate, the plain steps and warning.
- The 24-hour re-check, `waiting` for anything with no build, and "Now part of the pack".
- Staff: the list per player, Remove, Revoke link, and the history entries.
- Tests (written first): the side rules including missing and contradictory fields, the limits, only the Modrinth CDN host is
  accepted for a stored address, keeping `waiting` rows on a version change, no leak across players or worlds, no leak when the
  switch is off, history entries, the restore and removal behaviour, **the link stops working in each case above**, one
  identical 404 for every bad token, the token is stored only as a hash, the link serves nothing but that player's pack, the
  rate limit, and that **the 0.52.4 code opens a database that already has the new tables**.
  A real browser check at phone and desktop width, light and dark.
- Version 0.53.0 with its own CHANGELOG entry ("What's new") and the version bump together.

## Later (not in the first version)

- A block list per world, and an "only these are allowed" mode.
- Telling a player when a waiting extra has come back (a note on the page first; email and push only if they opt in).
- A "what is different since last time" line on the download.
- Extras for worlds that use a Modrinth pack or only a loader (the redesign left these out too).
- CurseForge as a source (needs its key and its download rules).
- Letting a player share their list with a friend, or copy a friend's. The first version keeps everything private.
- Links that expire by themselves after a set time (the first version's links last until regenerated or revoked).

## Rules this keeps to

Original palette and serif headings, square corners. A player never sees a world they were not given. There are no
per-world access requests. Removing a world still takes its final backup, and that is unchanged.
