# LOG: DM suite

## 2026-12-15 — Plan

- Inventory of the existing pieces: `docs/RESEARCH_dm_suite_inventory.md`, written by a delegated agent
  from the working tree.
- Owner answers: remote-only play, an own tabletop, self-hosted at home, Val'loh first.
- Plan written: `docs/BRIEF_dm_suite.md`, `docs/DESIGN_dm_suite.md`, `docs/TASKS_dm_suite.md` (Phase 0).
- Verification: docs only. No code changed. The plan docs were run through `prose_lint.py`, with no
  banned patterns left.
- Open for the owner: where the Val'loh pack lives, and whether the codex reads the setting book's Markdown
  in place (BRIEF, last section).

## 2026-12-15 — Owner answers on the open questions

- Val'loh pack location: a `suite/` folder beside the setting book in the private series repo (accepted as
  proposed). The path is kept out of tracked files; it goes in the local `.env` as `DMSUITE_CAMPAIGN_ROOTS`.
- The setting book is the single source of truth. Recorded as D-S12 in DESIGN, and the BRIEF's open
  questions are marked resolved.

## 2026-12-15 — Phase 0 built (branch feat/dmsuite-p0)

- T0.1–T0.12 done: settings with the private-root refusal, SQLite with Alembic and one writer thread,
  accounts (one-time bootstrap, invite sign-up, logout by token epoch, login rate limit), campaigns from
  folders with roles checked on every route, the demo campaign, the private-pack guard, the event log with
  per-viewer projection and resync, dice notation, chat and rolls over the WebSocket, the Svelte frontend,
  the `verify-dmsuite` skill and `python -m dmsuite check`.
- The canon scan caught the private series repo's name in the plan docs before anything was pushed. The
  docs now describe the location without naming it, and the unpushed history was rebuilt so no commit
  carries it.
- Verified by `python -m dmsuite check`: svelte-check clean, build ok, 137 pytest passed, and the browser
  flow passed four runs in a row. The flow covers a DM and two players in Chromium: setup, invites, chat,
  rolls, a secret roll hidden from players, a server restart with automatic reconnect, unchanged history,
  and a page reload replaying it.
- Not verified yet: a real Cloudflare Tunnel connection, and play from a second machine.

## 2026-12-15 — Phase 0 review and fixes

- An independent review (Sonnet, briefed only with the design intent) found 12 issues, 6 of them
  Important. Details are in `docs/REVIEW_dmsuite_p0.md`. The worst were these: a removed or demoted co-DM's
  open socket kept getting GM-only events; one stalled client could block a whole campaign; behind the
  tunnel every visitor shared one rate-limit bucket.
- All twelve are fixed, with regression tests in `test_review_p0.py`.
- Verified on the commit being merged with `python -m dmsuite check`: svelte-check clean, the build, 155
  pytest tests, and the browser flow on three consecutive runs. The whole repo suite (2716 tests) passed
  before the review fixes. The fixes touch only `software/dmsuite`, and the shared canon guard is
  unchanged since that run.

## 2026-12-15 — Phase 1, compendium slice (T1.1–T1.4), branch feat/dmsuite-p1-compendium

- T1.1: SRD 5.1 (2014) JSON from `5e-bits/5e-srd-api`, pinned to commit `ed73ede`, in
  `software/dmsuite/compendium/srd51/`. The structure is MIT; the content is used under CC BY 4.0, with
  the attribution in `SOURCE.md` and shown in the app. A test checks every file's SHA-256.
- T1.2: an in-memory FTS5 index, built once per process (under a second). Search ranks exact names first,
  then kinds by how often a DM looks them up. Filters cover CR, type, spell level, school, class, rarity
  and category.
- T1.3: private packs (`packs/*.yaml`) are indexed per campaign in an overlay, reload on change, and
  report errors without failing. GMs can write entries back. Campaign folders inside the repo are
  read-only.
- T1.4: the Compendium tab, with stat blocks, spell cards and item cards. Their roll buttons send rolls
  to the table.
- Verified by `python -m dmsuite check`: svelte-check clean, the build, 178 pytest tests, and the browser
  flow. The flow now has the DM search for a goblin, open its stat block, and roll its scimitar attack,
  which the players then see.

## 2026-12-15 — Compendium merged (PR #44); characters slice (T1.5–T1.8), branch feat/dmsuite-p1-characters

- The compendium review found 13 issues (`docs/REVIEW_dmsuite_p1_compendium.md`), all fixed. Packs are now
  GM-only unless marked `audience: all`. This was my call, recorded in the PR for the owner. Merged as PR
  #44, and the gate was re-run on the merged commit.
- T1.5: `rules5e/core.py` covers modifiers, proficiency, checks and saves, AC (armour, shield, unarmoured
  defence), weapon attacks (finesse, ranged, magic), spell DC and attack, slots for one class, multiclass
  and pact magic, fixed HP, long rests, and the effects of conditions and exhaustion. Unit and property
  tests cover it.
- T1.6: `rules5e/sheet.py` and `routes/characters.py`. Sheets are validated, every derived number is
  computed by the server, and edits are versioned (a stale edit gets 409). The owner and GMs see full
  sheets; other members see a summary. This added migration 0002 (characters).
- T1.7: character creation and the sheet in the browser. Every derived number is a roll button, with live
  edits to HP, conditions, slots, inventory, currency and notes.
- T1.8: level-up help. It previews the HP gain, features, ability score improvements and slot changes,
  asks for a subclass at the right level, and checks multiclass prerequisites (including fighter's
  STR-or-DEX).
- Verified by `python -m dmsuite check`: svelte-check clean, the build, 240 pytest tests, and the browser
  flow. The flow now has a player create a fighter (AC 18 from chain mail and a shield), roll Athletics,
  which another player sees, and level up to gain Action Surge.

## 2026-12-15 — Phase 1 completed

- Characters merged as PR #45, after review H1–H16. Sheets use only content the whole table can see (the
  SRD and `audience: all` packs). Players change classes only through Level up.
- Codex merged as PR #46, after review X1–X14. Secret blocks fail closed. A reveal is cleared when its
  entry leaves the book.
- Encounters merged as PR #47, after review N1–N9. XP comes from the 2024 budget per character (SRD
  5.2.1, CC BY 4.0), checked against the free rules page.
- T1.12 on `feat/dmsuite-p1-quests`:
  - quests with their clues
  - handout images (only from inside the book, only when revealed)
  - a configurable calendar with GM time advance announced at the table
  - a timeline of dated entries
- Verified on each slice's head commit with `python -m dmsuite check`. The last run had 319 pytest tests
  and the browser flow through the Phase 1 exit.

## 2026-12-16: Phase 2, scenes to fog

- Scenes merged as PR #49. Tokens merged as PR #50, after review K1–K8. K1 was a leak: when the party was
  split across scenes, players' events carried token names and positions from scenes they weren't shown.
  Players now get bare `table.changed` notices for scene content (P2-D3 amended).
- Initiative merged as PR #51, after review N1–N12. Per-player copies of the tracker go through a new
  audience, `u:<id>` (P2-D6). Monster initiative numbers are hidden from players (P2-D7).
- Fog and handouts (T2.12–T2.13) on `feat/dmsuite-p2-fog`, after review F1–F9. While fixing them, I
  found that map pings never faded. The removal compared a Svelte proxy with the raw object, and the
  effect re-added the ping. I also fixed an ordering race in the flow's initiative loop, which now
  decides from the log line.
- Verified on each slice's head commit with `python -m dmsuite check`. The last run had 445 pytest tests
  and the browser flow through fog and a shown handout. T2.14, the Phase 2 exit flow, is next.

## 2026-12-16: Phase 2 completed

- Fog and handouts merged as PR #52, after review F1–F9.
- T2.14 on `feat/dmsuite-p2-exit`:
  - Adds a second browser test. Two players and a DM play two full rounds against two goblins, one of
    them hidden.
  - Adds quick attacks with a target on a player's own token, and damage cards from the sheet.
  - Fixes tokens stacking when the DM added them quickly.
  - Reviewed as X1–X7.
- The test's flakiness came from the test itself and from the stacking bug, and both were fixed at the
  root: clicks outside the scrolled viewport, moves onto occupied squares, and claims released too early.
  It then passed 8 runs in a row.
- Verified with `python -m dmsuite check`: 445 pytest tests and both browser flows.

## 2026-12-16: Phase 3 planned; vision on the server (T3.1–T3.6)

- Phase 2 merged as #49–#53. The Phase 3 plan is in `docs/TASKS_dm_suite.md` (T3.1–T3.18, five PRs) with
  decisions P3-D1 to P3-D9.
- T3.1: `table/walls.py` turns the stored `.dd2vtt` walls into typed segments (wall, door, window) and
  lights in feet, with a `rev` for caching. A raw file always gives the same rev.
- T3.2: `table/vision.py`. A first version subtracted each wall's shadow with shapely. It was exact but
  took 44 ms on a mapgen cave (173 segments), so I replaced it with an angular ray sweep in numpy
  (6 to 14 ms on the cave, under 1 ms on a cellar). The differential test against a brute-force ray cast
  caught one bug in the sweep: where two walls cross, or a wall leaves the map, no ray was aimed, so
  the polygon cut the corner. The lines are now noded with shapely first. I ran the differential test
  once at 1,500 random layouts, and it passed. The suite runs 60.
- T3.3: `table/light.py`, covering ambient light, scene lights and carried lights blocked by walls,
  darkvision from the stat block or the race (moved into `rules5e/core.py`), blindsight, and blindness.
- T3.4: `table/view.py` and the routes. Each player's view is the union of what their tokens see, plus
  any area the GM revealed. Under dynamic vision, players get bare `table.changed` notices on `u:<id>`,
  only when their own view or the tokens they get changed. Explored areas are kept per player and
  scene (migration 0006). The API tests found a real bug: where a wall meets a lit area, the
  intersection left zero-area lines, which were stored as "explored". Only polygon parts are kept now.
- T3.5–T3.6: wall, door and light editing for GMs. Players open unlocked doors they can see and
  stand next to. Secret doors look like walls to players. Players' moves need a path that crosses no
  wall, window or closed door, within the straight distance plus half again.
- Sheet edits and level-ups didn't tell the table anything, a Phase 2 gap. They now send the token
  events, so a PC who becomes blinded loses their view.
- Review V1–V11 (`docs/REVIEW_dmsuite_p3_vision.md`). Four Important findings, all reproduced and fixed
  with regression tests. A player could see through a wall by standing within 1e-9 of it. Unseen lights
  sent notices, because WKB hashes aren't canonical. A door touching the view at one corner was listed.
  Changes to door flags sent no notice. V5 and V6 (performance) are deferred to the T3.17 measurement.
- PR #54 merged (vision on the server, T3.1–T3.6).

## 2026-12-16: vision in the browser (T3.7–T3.9)

- T3.7: under dynamic vision, players' maps have three layers. Unexplored ground is black, explored
  ground is dimmed, and what they see now is clear. Doors they know of are drawn with a handle that
  opens or closes them. GMs set the scene's light and vision mode beside the map, see walls, doors and
  lights outlined, and can pick "view as" a player. That reads `GET /table?as=<id>`, which returns
  exactly that player's table.
- T3.8: a Walls tool for GMs. Click corners to draw walls, doors or windows, and click the last corner
  again to stop. A click at a wall's end starts a new line there, since walls join end to end. A click
  on a wall's middle picks it, and the GM can drag its ends, change its kind and door flags, or delete
  it. Lights are placed with a radius in feet.
- T3.9: the token panel sets a token's carried light and darkvision. The new browser flow draws a wall
  with a door in the editor, places and removes a light, and drags a wall's end. It then darkens the
  scene and has a human PC see only herself until the DM gives her a torch. She walks to the door,
  opens it and sees the goblin, while the DM views the table as her. Then she shuts the door again.
  Writing the flow turned up two ordering traps, both mine. Switching to dynamic vision before
  darkening the scene lets the party explore it by daylight. Clicks on the map's bottom edge can miss.
- Review (`docs/REVIEW_dmsuite_p3_vision_ui.md`, U1–U11) found 4 Important issues. "View as" threw in the scene panel and left the wall and fog tools live. The darkvision field lost typing on every reload. Editor state outlived a scene change, and the server reused wall ids. All four are fixed, along with the nits that were cheap. For U11 I took the reading closest to P3-D1: players are now told only of doors in sight. Remembered doors drop their handles, so a player can't watch a far door open. Two new server tests failed before the fix and pass after it. The browser flow failed on page errors and waited for each scene change on the server, and it passed three runs in a row.
- PR #55 merged (vision in the browser and the wall editor, T3.7–T3.9).

## 2026-12-17: combat help (T3.10–T3.13)

- T3.10: an attack card's target can be a token id. The server checks that the roller can see the
  token and judges the attack against its AC: a natural 20 always hits and a natural 1 always misses.
  GMs get a copy of the event with the AC; players get the verdict without it. A player who can't see
  the target, for example a GM's open roll at a hidden token, gets the bare roll with no target and no
  verdict. Plain-name targets still work as labels, as in Phase 2.
- T3.11: damage cards carry a type and whether they are magical. Weapons with a bonus count as magical.
  New module `rules5e/damage.py` reads stat block entries such as "bludgeoning, piercing, and slashing
  from nonmagical weapons". It passes entries it can't read ("damage from spells") to the GM as notes.
  Order follows PHB 2014 p. 197: immunity first, then resistance halves and vulnerability doubles.
  Sheets gain resistances, immunities and vulnerabilities, with a per-type picker on the character page.
  The damage endpoint applies a card by its seq, once (409 on a second try). GMs may set the
  multiplier. The log shows an Apply button to GMs, and to a player on a card aimed at their own PC.
- T3.12: sphere, cone, cube and line templates (`table/templates.py`), stored on the scene (migration
  0007). P3-D8 decides who is caught: a covered square centre, plus a clear line from the origin that
  crosses no move-blocking wall. A template placed on a wall reaches both sides. A property test checks
  that `caught` agrees with the covered squares. Players see their own templates and those that reach
  ground they know, and a template's hits name only tokens the viewer can see.
- T3.13: group saves on the table state. Monsters roll at once from the stat block, using their
  proficiency value or the ability modifier. A PC's player gets a Roll button with normal, advantage or
  disadvantage. The server rolls it, so totals can be trusted. GMs can roll for anyone. Apply damages
  each rolled entry once, in full on a failure and halved or not at all on a success, then through
  the token's defences. Players see outcomes for tokens they can see, totals only for PCs, and no
  bonuses.
- Misses that became rules: twice now a new event type didn't make the GM's map reload (walls and doors
  in 3B, templates here). `test_client_events.py` now reads the event types the table routes emit and
  checks each against the client's reload regex. It caught `save.changed` the first time it ran.
- Review (`docs/REVIEW_dmsuite_p3_combat.md`, C1–C17) found 5 Important issues, all confirmed:
  - a damage card could be applied twice, once per audience copy
  - the order of a save roll's errors told players which hidden tokens were in the save
  - player table loads took 13.8 s with many saves under dynamic vision
  - a save on hidden tokens showed its label, DC and damage to players
  - templates tested every wall on the map

  All five are fixed. Each has a test that failed before the fix, including the two speed guards, which I tightened until they did. Cheap nits are fixed too, and the review file says which ones are not.

## 2026-12-17: condition timers, death saves and concentration (T3.14–T3.16)

Decisions P3-D10 to P3-D13 are in `docs/DECISIONS.md`.

- **Timers (T3.14).** Timers live in the initiative tracker (`table/initiative.py`). Moving the turn records turn starts and ends, at most one of each per combatant per round, and `tick()` counts them. A timer set during its anchor's own turn skips that turn's end, so "until the end of its next turn" means the next one. Delays, Previous, reorders, removed combatants and the end of combat each have a test. Save-ends conditions and concentration checks are one-token group saves with a `link`, settled when rolled. Players see timers on tokens they can see, without the DC, and a hidden anchor is named "another combatant".
- **Death saves (T3.15).** These follow the 2014 rules on the sheet: Unconscious at 0 HP, massive damage, one failure for damage at 0 HP (two on a crit), a natural 1 as two failures, a natural 20 back at 1 HP, three successes to stable (which resets the count), and three failures to dead. A player rolls once a round on their PC's turn; a GM rolls any time. Players can't heal a dead PC.
- **Concentration (T3.16).** It's stored on the sheet for PCs and on the token for others (migration 0008). Damage asks for a CON save at max(10, half). Dropping to 0 HP, or an incapacitating condition, ends it without a save, as does a new spell. Players never get a monster's spell: the token field is hidden and the save shows only "concentration".
- **Log notes.** A new `note` event puts lines in the log, such as "Goblin 2 is no longer prone". Notes about PCs go to everyone, the rest to GMs.
- **Tests.** `test_durations.py` (17, pure) and `test_combat_state.py` (25, API). The Phase 3 browser flow adds Aria concentrating on Bless and rolling the check, a prone timer running out after a round, and Aria dropping to 0 and rolling a death save from the tracker. The Death save button hides after her roll. Two of the flow's first failures came from my test: Aria has 12 HP at level 1, so 12 damage ended concentration outright, and her log skips a hidden goblin's turn.
- Review (`docs/REVIEW_dmsuite_p3_conditions.md`, D1–D12) found no rules bugs and 4 Important issues:
  - a PC sheet that no longer validated broke `GET /table` once a timer touched it
  - scene delete skipped the timers
  - a condition put back by hand revived its old timer
  - a monster's concentration check showed players that it was concentrating, plus the DC and the outcome

  All four are fixed, and each has a test that failed before the fix. I also fixed four nits: a crit box for damage at 0 HP, linked checks kept when old saves drop off, the death count cleared when a sheet edit sets HP above 0, and the P3-D12 wording. The review file says which were left and why.

## 2026-12-17: performance check (T3.17)

`python -m dmsuite perf [--rounds N] [--seed S] [--json FILE]` runs the app in-process on a 28×20-square
scene (140×100 ft), made by tiling the `proof_cave` mapgen walls 2×2: about 700 wall segments, 8 doors,
6 PCs with torches and 24 goblins, dark and with dynamic vision, a DM and six players. It moves tokens
and opens doors, captures what each viewer is sent, and has each player refetch `GET /table` when told
to, as the client does. "Settled" is the action plus every refetch it caused, one after another, which
overstates a real server where the refetches overlap. Decision P3-D14 is in `docs/DECISIONS.md`.

Results from 5 rounds with seed 1 on this WSL machine, in ms, p95 unless noted:

| action | before | after | action alone (median) | refetch (median) |
|---|---|---|---|---|
| player move | ~1000 | 458 (median 359) | 223 | 42 |
| DM moves a goblin | ~430 | 380 (median 265) | 166 | 46 |
| door opened or closed | ~1300 | 493 (median 326) | 247 | 48 |

A p95 over five samples moves by about 70 ms from one run to the next on this machine.

A player's table was 173 KB and is now under 2 KB. The target of 250 ms isn't met for a player's move
or a door. What's left is mostly each player's sight recomputed when a torch moves (a torch lights the
others' view too) and the before and after snapshots that decide who gets a notice. Next steps, if
play shows it's needed: compute a viewer's sight only inside the lit area plus darkvision, and compare
snapshots only for players whose view inputs changed.

What changed, in order of what it bought:
- Shapes on the wire are simplified (P3-D14): the payload fell by 99% and refetches from ~85 to ~35 ms.
- Views are cached across requests by everything they depend on (tokens' positions, senses, lights and
  controllers, the walls' rev, and the scene's light, vision and fog), so a refetch after a notice reuses
  the view the notice was computed from.
- Walls are noded once per rev, and the ray sweep only tests the segments whose angle range overlaps a
  chunk of rays: about ten times fewer tests on the cave.
- A token's sight is cut to each light's box before it's intersected with the light. A cache of each
  token's share of each light was tried and removed after review, because its fallback never filled it.
- Wall distance checks in sight and movement are vectorised (movement went from 37 to 2 ms a move).
- `derive` runs once per character version per request, and scene walls are stored parsed (migration
  0009). The door test clips the view to a box around each door before growing it.

Tests: `test_perf.py` (47). Differential tests compare the culled sweep with every ray against every
wall, keyed visibility with uncached, the boxed clip with a plain intersection, and the vectorised
distances with shapely, on random layouts. Others check that the view cache notices doors, tokens, torches, fog and
light, the wire shape stays within tolerance, the explored slack, and migration 0009. One of my own
first tests was wrong, because a ray that misses comes back as (inf, nan) rather than (inf, inf). The gate passes (unit suite and
three browser flows).

Review (`docs/REVIEW_dmsuite_p3_perf.md`, P1–P6) found no leaks and no stale views, using two
differential scripts of its own over random layouts and changes. P1 (a light on the map border lit
nothing) turned out to be older than this change for the uncached path too. Now the origin is kept a hair
inside the map, and the cached path no longer adds the edges twice. The per-light cache came out (P2,
P5), the noded cache takes a lock and keeps busy entries (P3), and each has a test. Peak memory over a
five-round run is 224 MB. P4 and P6 are left, with reasons in the review file.

## 2026-12-17: Phase 3 exit (T3.18)

The demo campaign has a dungeon now, `lantern_road/maps/old_cellar.map.yaml`. It's a 50×35 ft cellar of
two dark rooms joined by one door, invented for the demo and marked as not canon. The browser flow's
fixture renders it as a draft, the same way it renders the ruined cottages.

`test_phase3_exit_the_old_cellar` plays it with a DM and two players. Aria is a human with a torch and
Bram a dwarf, whose darkvision comes from his race.
- In the dark Aria sees only herself, and Bram sees her too. Once Aria lights her torch she sees Bram and
  the door, and neither of them sees a goblin behind the closed door.
- Bram walks to the door and opens it. Through the doorway he sees both goblins, while Aria, from her
  corner, sees only the one in line with the door.
- He steps through. The west room stays in his explored area, drawn dim, though he no longer sees it.
- He attacks a goblin as a targeted card. Aria's 10 ft sphere catches both goblins and Bram, and the
  DM's DEX save rolls for the goblins on the server while Bram rolls his own. Aria then concentrates on
  Bless and rolls the check when the DM hurts her.

Two of my first failures were in the test. A GET ran before Bram's move had landed, and I'd assumed
70 px a square when the draft renders at 35. The flow passed four runs in a row after that.
`test_demo_campaign.py` adds a check that the dungeon renders with one closed door and is marked
invented. `click_square` takes the map's size now, and `make_fighter` a race.

Review (`docs/REVIEW_dmsuite_p3_exit.md`, E1–E11) found the flow proved less than it said in four places:
- the dim explored area was only checked through the API
- the group save's damage was never read back
- the check that Aria sees only what she can ran one way
- nothing showed Bram saw no goblin at the shut door

All four are fixed. The flow now compares screen brightness where Bram sees, remembers and never saw,
reads the HP drop after the save, and checks Aria's page and `/table` for the unseen goblin. No leak
turned up. It passed four runs in a row after the changes.

Phase 3 is complete. Next is Phase 4, running sessions, which needs its task list first.

## 2026-12-18: Phase 4 planned

Phase 4 (running sessions) is broken into T4.1–T4.14, four PRs, in `docs/TASKS_dm_suite.md`, with
decisions P4-D1 to P4-D9. Before writing them I checked what earlier phases left to reuse: the calendar
counts days and has an advance route, encounters are saved as files in the pack folder, `rules5e` has a
long rest, sheet resources say whether they reset on a short or long rest, and the bundled SRD
rule sections hold the rules text a quick reference needs. SRD 5.1 has no treasure, weather or name
tables, so those come from the campaign (P4-D3). Events have no session yet, which T4.1 adds first.

## 2026-12-18: T4.1–T4.3, sessions and plans

The owner's table levels by milestones, so P4-D7 now defaults to `advancement: milestone`, with XP still
supported.

**T4.1.** A `game_session` table (migration 0010) holds each session's number, title, status, real start
and end times, and in-world dates. A partial unique index lets only one session per campaign be
`running`, so two starts racing each other can't both win. Events carry the running session's number,
set in `events.append`, so every route that writes an event tags it without knowing about sessions. I
first stored the session's row id on the event and switched to its number, because reading the log
would otherwise need a join for every page of events. The number never changes, and only a planned
session, which has no events yet, can be deleted. `codex.calendar.today_of` now gives the in-world date
to both the codex and the sessions route.

**T4.2.** A plan is `sessions/<n>.md` in the campaign folder. Its front matter lists scenes by name,
saved encounters by slug and book entries by `[[link]]`, and its `- [ ]` lines are the checklist. The
plan route resolves each one (an encounter with its XP and rating, a book entry with its first
paragraph, front matter fields and secrets) and lists any that don't resolve as problems. Ticks are
kept in SQLite keyed by the item's text, and a `[x]` in the file counts until someone ticks it in the
app. A sessions folder that leads out of the campaign folder is refused, and so is writing a plan in a
campaign inside the repo. The codex's book and the encounter evaluator are shared with the sessions
route through `app.state`.

**T4.3.** A Sessions tab lists sessions for everyone. GMs get the plan page with the checklist,
Activate buttons for scenes, encounters with an "Add to table (hidden)" button, NPC quick references
with their secrets, the notes, and Start and End. Players see only the list and the session's status.
The demo campaign gains an invented plan (`sessions/1.md`) and encounter (`encounters/cottage-goblins.yaml`).
The new browser flow `test_phase4_session_plan` opens the plan, ticks an item and sees the tick come
back after leaving the tab, activates the scene, adds two hidden goblins that players can't see, and
starts the session. My first run failed because coming back to the tab forgot which session was open.
The tab now reopens the running session, or else the next planned one. The Phase 1 flow counted one
saved encounter and now counts two, since the demo ships one.

Gate: 756 unit tests and 5 browser flows pass.

Review (`docs/REVIEW_dmsuite_p4_sessions.md`, S1–S13) found no leak or path escape. It found a deleted
session's ticks passing to the next session given its number, two 500s on bad files or a missing
folder, and plan saves tightening the file's mode to 0600. All of those are fixed with tests, along
with duplicate checklist lines, stale answers on the plan page, and players seeing a planned session's
title, which could give the night away. Adding an encounter to the table posts one token at a time,
so a failure halfway leaves part of it on the map. Ending a session stays final.

## 2026-12-18: T4.4–T4.7, the DM screen

**T4.4.** `GET /api/rules` lists the SRD 5.1 rule sections and conditions, which were already bundled.
They come in book order, and a search ranks a match in a section's name above one in its text. Any
logged-in user can read them, since they're SRD text, and the response carries the CC BY 4.0
attribution. A rule section lists the rollable tables inside it.

**T4.5.** `table/rolltables.py` reads tables from the pack's `tables/**/*.yaml`, from Markdown tables in
the setting book (read in place from the codex snapshot), and from the SRD rule sections. A Markdown
table counts when its first header cell is a die (`d8`, `d%`, `2d6`). Ranges accept en dashes, bold and
`00` for 100. Overlapping rows, or rows outside the die, break a table. A gap is reported, and a roll
that lands in it says so. Entries may hold `[[dice]]` and `{{table:ref}}`, resolved by id, then by pack
path, then by name, with loops stopped and nesting limited to five. Pack tables are cached by file mtime
and size, and book tables by codex snapshot. A pack file or folder that links outside the campaign is
skipped. A roll is a `table.rolled` event, secret to the GMs unless shown, and `POST /rolltables/show`
shows an earlier secret roll. That copy holds only the result, since the problems list can name
GM-only tables. The SRD's madness tables parse cleanly, with no gaps.

**T4.6.** A DM screen panel sits in the table's side column, with Rules, Tables, Names (the pack's
`tables/names/` lists) and Today panes. Players get only the Rules pane. Table rolls and weather changes
appear in the log.

**T4.7.** The calendar keeps minutes, stored as `y-m-d hh:mm`. Dates stored before this change still
read, taking the calendar's `start_time` (08:00 by default). `advance` takes days, hours and minutes,
up to ten years either way, across midnight and year ends. The weather is set by hand, rolled from the
table that `campaign.yaml` names in `weather_table`, or cleared. It's shown to everyone in the header,
and a `weather.changed` event records it. The demo campaign gains an invented villager name list and a
road weather table.

One older calendar test compared the date exactly and now expects the time of day too. Gate: 840 unit
tests and 6 browser flows. The new flow `test_phase4_dm_screen` checks that a secret name roll doesn't
reach players until the DM shows it.

Review (`docs/REVIEW_dmsuite_p4_screen.md`, R1–R11) found GM-only details reaching players through a roll
made with "show to the table": its problems and nested rolls can name hidden tables. It also found
three ways to stall or crash the server from a campaign file: a table that fans out widely, a heading
with a long run of spaces (a cubic regex), and a deeply nested YAML file. A weather roll could publish
"(nothing on the table for 3)". All eleven are fixed with tests, and the roll event is now
`rolltable.rolled` so the map stops reloading on every roll.

## Phase 4: rests, loot and advancement (T4.8–T4.10), 2026-12-18

**T4.8.** `rules5e/rests.py` applies the 2014 rests to a sheet. A long rest gives back all HP, clears
temporary HP, returns half the total hit dice (at least one, largest first), every slot and pact slot,
and short and long resources, clears death saves and takes off one level of exhaustion. A PC at 0 HP or
dead gets no benefit and the GM is told why. A short rest restores pact slots and short-rest resources
and opens a window (KV `rest:{cid}`) in which each player spends their PC's hit dice one at a time,
rolled on the server with the CON modifier and never below 0 (P4-D11). `POST /rest` is GM-only, moves
the clock 1 or 8 hours through the calendar's own advance (now shared as `app.state.advance_in`, with a
`why` on the event), and takes the PCs' tokens out of a running initiative tracker.

**T4.9.** `POST /loot/award` splits coins evenly among the ticked PCs, one denomination at a time, and
returns what doesn't divide to the GM only. Items go to one PC each and merge by name into the
inventory. `POST /loot/parse` turns lines into a parcel (`20 gp and 15 sp`, `2 x Potion of healing`)
from typed text, a roll-table result, or a saved encounter's new `loot:` list. `POST /loot/magic-item`
draws by rarity from the SRD and the campaign's pack magic items.

**T4.10.** `campaign.yaml` `advancement:` is `milestone` (default) or `xp`; anything else falls back to
milestone with a problem shown to the GM. Sheets gain `xp` and `levels_granted`, which only GMs set. XP
is awarded by hand or from an encounter's monster XP, split evenly with the remainder reported, and the
Level up preview says whether a level is due by the SRD 5.1 thresholds. A milestone grant adds a pending
level that taking a level uses up. Levelling isn't locked (P4-D10).

The browser gets a GM-only Party tab (party list, rests, the loot builder, XP or milestones), a rest
prompt for players beside the map, log lines for every new event, and the granted level on the sheet.
The demo campaign gains `advancement: milestone` and loot lines on its goblin encounter. New tests:
`test_party_rules.py` (49, thresholds at all 20 levels), `test_party.py` (30) and the browser flow
`test_phase4_rests_loot_and_levels`.

## Phase 4: the session record and the exit (T4.11–T4.14), 2026-12-18

**T4.11.** `table/timeline.py` turns a session's events into lines: chat (marking whispers to the GM),
rolls and attack cards, table rolls, reveals and handouts, time, weather, rests, loot, XP, levels,
turns, scene changes, notes and the session's start and end. A run of changes to one token collapses
into one line with its last position and HP. Events that only drive the map have no line, and an odd
payload is left out rather than failing the page. `GET /sessions/{n}/timeline` reads the session's
events through the live feed's audience filter (`events.session_events`), so a player's timeline has
only what they received (P4-D8). Players get nothing for a planned session.

**T4.12.** The recap is `sessions/<n>.recap.md` beside the plan, written through the plan's atomic
writer (now shared as `write_text`) and refused for in-repo campaigns. Publishing is a KV flag and a
`recap.published` event. Players get 404 until it's published, and unpublishing hides it again.
`GET /sessions/{n}/journal` gives the caller's own journal: entries and handouts revealed (quests,
found by the book entry's `kind: quest`, listed apart), loot and XP for PCs they own, levels granted,
the time that passed, the published recap and their notes. `?user=` for anyone else is 403, a GM
included (P4-D9). Notes open once the session starts. Past reveals stay in the record (P4-D12).

**T4.13.** The session page gains view tabs: Plan, Timeline, Recap and Journal for GMs, and Journal and
Timeline for players. The default view follows the role once the socket reports it. The record
refreshes on the events that change it, through a counter separate from the plan's, so chat doesn't
reload the plan.

**T4.14.** `test_phase4_exit_a_whole_session` plays a session from the plan to the published recap:
scene, hidden encounter, a short fight, a secret name roll and a roll shown to the table, a whisper,
a reveal, loot, a milestone level (the demo levels by milestones; XP awards are covered in
`test_party.py`), a short rest with a hit die, an hour and the weather. Each player's journal and
timeline then hold their loot, level, the reveal, two hours passed and the recap. Neither holds the
secret roll, and only Bram's holds Bram's whisper. Notes saved by one player don't show for the other
or for the DM.

## Phase 5: maps (T5.1–T5.4), 2026-12-18

**Plan.** The owner asked for every Phase 5 item (2026-12-18). TASKS gains T5.1–T5.12 in five PRs and
DECISIONS gains P5-D1 to P5-D7.

**T5.1.** `table/renders.py` keeps the render queue: one child process at a time (`python -m mapgen
render`), started in its own process group so a kill takes the whole render, with the time limit and an
address-space limit from config (`render_timeout`, `render_memory_mb`). A render that exits 0 without
writing its PNG and `.dd2vtt` counts as failed. Errors come back with the campaign folder's path taken
out. Each campaign keeps its last 20 jobs; a restart drops the queue (P5-D1). Recipes are `*.map.yaml`
anywhere under `maps/` (the demo keeps them at the top), outputs go to `mapgen/` beside the recipe as on
the command line, and a recipe edited after its render is marked stale. Routes in `routes/maps.py`:
`GET /map-recipes`, `POST /map-recipes/render` (202, 409 while that recipe is queued or running) and
`GET /map-renders`, all GM only, with a `map.render` event to the GMs on each state change.

**T5.2.** `GET /map-library/thumb?path=` makes a 256 px PNG of a map file (an image, or a `.dd2vtt`'s
embedded image) and caches it under `<data>/thumbs/` keyed by the path, size and modification time. The
browser's map library (`MapLibrary.svelte`) lists recipes with Draft and Render buttons, the job's
state or error, a thumbnail and an Import button for the output, then the other map files. The output
rows keep the old `library-row` test ids, so the earlier flows run unchanged.

**T5.3.** `scenes.export_uvtt` writes a scene as Universal VTT from its stored image (re-encoded as PNG
when it was a JPEG) and normalized walls. Doors become portals in their current state; windows and secret
doors become walls, as mapgen writes them, and a lock isn't kept; a light's range is its dim radius in
squares (P5-D2). The Foundry importer conformance checks moved into `mapgen.export.uvtt_problems`, which
mapgen's own tests now also run, and every export test runs it. `GET /scenes/{sid}/export.dd2vtt` is GM
only. Exporting the demo import and reading it back gives the same walls, doors and lights.

**T5.4.** Each scene row gains Export, which downloads through an object URL (the request needs the login
token). `test_phase5_render_import_and_export_a_map` renders the Old Cellar from the app, imports it,
exports it and runs the Foundry check on the download.

**Review (M1–M15).** `docs/REVIEW_dmsuite_p5_maps.md`. Fixed: thumbnail requests and object URLs in
the library panel, thumbnail decoding, the render child setting its own limits instead of a
`preexec_fn`, one path per recipe, renders into a hidden folder so a failure keeps the last map, a
bounded error tail without traceback frames, the recipe limit, events for finished renders only and a
duplicate PNG row. A light's bright radius doesn't survive UVTT (one range per light) and is documented.
An export of a very large JPEG scene builds the PNG and its base64 in memory, so it can take a few
hundred MB for a moment.

**A flaky exit flow, fixed.** `test_phase4_exit_a_whole_session` failed at "recap published" in this
slice's first gate, as it had once during Phase 4. The cause was in `SessionRecord.svelte`: opening the
Recap view fetches the recap, and when that answer came back after the DM had started typing it wiped
the text (and the publish then had nothing to publish). A load no longer replaces text the GM has
typed, and saving or publishing drops any load still in flight. `test_recap_typed_before_a_slow_load_is_kept`
holds that GET for 1.5 s; it fails without the fix and passes with it.

## Phase 5: ambient audio (T5.5–T5.6), 2026-12-18

**T5.5.** `table/audio.py` lists tracks under `audio/` (MP3, Ogg, Opus, WAV, M4A, AAC, FLAC, at most
50 MB, no hidden folders or links out) and names each by its SHA-256, cached by path, size and time.
Scenes gain a `playlist` column (migration 0011). Playback is one state per campaign in the KV table
(`audio:{cid}`): the playlist copied at play time, the index, the play order, the server time the track
started and the pause position, loop and shuffle. Copying the playlist means editing it or deleting the
scene leaves the music playing. `PUT /audio/state` plays, pauses, resumes, moves, stops and sets loop or
shuffle, GM only; `if_index` makes a "next" from a track that already moved on a no-op. Each change is
two `audio.changed` events: the full state for GMs and the public one (hash, start, pause, loop) for
everyone else. `GET /audio/track/{hash}` serves a GM any track in the library and anyone else only the
track that's playing or paused. The track's length isn't read on the server (MP3 needs a decoder for
that); the browser knows it once the file loads.

**T5.6.** `AudioPlayer.svelte` runs in every browser: it fetches the current track as a blob (the request
needs the login token), seeks to the server's position and plays, with an Enable sound button when the
browser blocks sound and a volume and mute kept per device. It reports each track's length, and the
server moves the playlist on from those (see the review entry below). `AudioPanel.svelte` gives
GMs the library, a scene's playlist (add, reorder, remove, play from a track) and the controls.
`test_phase5_ambient_audio` plays a generated tone: both players and a late-joining tab play it in step
(within a second), pause and stop reach them, and no page holds the file's name.

**Review (A1–A19).** `docs/REVIEW_dmsuite_p5_audio.md`. The biggest change: the server now moves the
playlist on. Browsers report each track's length, and reads settle the state past ended tracks, so
music continues with no GM tab open (the earlier design needed the GM's browser to ask for the next
track). Also fixed: overlapping loads in the player, one object URL kept at a time, hashing off the
writer thread, a quieter GM panel, pause kept across skips, no repeat at a shuffled wrap, loop and
shuffle kept across a stop, no events for no-op changes, and playing by path.

**Gate after merging #65.** `test_phase5_ambient_audio` failed on every run: the page's
Content-Security-Policy had no `media-src`, so `default-src 'self'` blocked the `blob:` URL the player
plays from, and every player showed "can't play this file". The CSP now allows `media-src 'self' blob:`,
with a unit test. With playback working, one run in two had the late joiner 1.5 s behind, because a seek
made before the file had buffered landed short. The player now puts itself back in step (more than 0.5 s
off) when playback starts and every 5 seconds. Five runs in a row passed after that.

## Phase 5: backups and phones (T5.7–T5.8), 2026-12-18

**T5.7.** `dmsuite/backup.py` and `python -m dmsuite backup|restore`. A backup is one 0600 `.tar.gz`:
the database through SQLite's online backup, the image store, each campaign folder outside the repo
(without `.git` and render scratch folders), and a manifest of SHA-256 hashes plus anything left out,
such as links. Restore checks every file against the manifest, takes campaign folders from the restored
database, builds the new data folder beside the old one and swaps it in, undoing every step if one
fails. It refuses a data folder that isn't empty without `--force` (which keeps the old one beside it)
and refuses while a server runs: every open `Database` now holds a shared `flock` on `dmsuite.db.lock`,
and restore needs it exclusive. `--packs-to DIR` restores campaign folders somewhere new and points the
database at them. `backup_dir` and `backup_keep` in config turn on a daily backup in the server, which
waits until the newest backup is a day old and keeps the last N by time. Backup folders inside the repo,
the data folder or a campaign folder are refused (P5-D4).

**Review (B1–B16).** `docs/REVIEW_dmsuite_p5_backup.md`. The first version trusted the manifest for
folder paths, left archives world-readable, could leave a half-built data folder on failure, hashed pack
files and then read them again, and released the lock before writing. All fixed, with tests.

**T5.8.** Below 600 px, buttons, selects and inputs are at least 40 px tall, checkboxes 22 px, and
images, SVG, tables and code blocks stay inside the screen. The sessions page stacks its two columns.
`test_phase5_a_player_on_a_phone` drives a player on a 375 px phone through joining, making a character,
rolling from the sheet, chatting, the rules, the codex and the journal, and checks at each stop that the
page is no wider than the screen and every visible button is at least 40 px tall. When the width check
fails, it names the elements that overflow. The map stays desktop-first (P5-D6).

## Two flaky steps in the Phase 4 exit flow, 2026-12-18

The print branch's gate failed `test_phase4_exit_a_whole_session`, and so did feat/lean-facets itself:
3 runs in 8 of that flow alone. Two separate races, each found by tracing requests and the component's
state in a failing run:

- **A published recap showed as unpublished.** Sessions passes `number={row.number}` to the record, and
  `row` is a new object after every list reload. That re-ran the record's reset effect with the same
  session and view, which cleared `published` (and the text). When the list's reload landed after the
  recap's, the mark stayed cleared. The reset now runs only when the session or view really changes.
  `test_a_published_recap_survives_a_session_list_reload` holds the list's answer so it lands last. It
  failed 3 of 3 without the fix.
- **An encounter added straight after Activate was dropped.** "Add to table" read the table before the
  activation had landed, found no active scene and stopped with "activate a scene first". It now waits
  for a pending activation. `test_an_encounter_added_straight_after_activate_lands` holds the activation
  and fails without the fix.

After both fixes the Phase 3 vision and Phase 4 exit flows passed 8 runs in a row. During one slow gate
run (the browser stage took 600 s against the usual 230 s, with normal machine load), the Phase 3 vision
flow also failed once, waiting for a third turn line. That didn't recur in 11 later runs, and I haven't
found its cause.

## Phase 5: print (T5.10–T5.11), 2026-12-18

**T5.10.** `GET /codex-print?paths=a,b|kind=npc&version=gm|players` returns the chosen entries (by path in
that order, or by kind in title order, at most 200). The GM version renders every secret block marked as
a secret; the players' version is what players see in the codex, revealed entries and revealed blocks
only, with links resolving only to shown entries. Reveals are campaign-wide, so one handout serves every
player. Players get only the players' version and aren't told how many entries were left out. The print
page (`#/campaign/<id>/print?...`, `PrintPage.svelte`) renders them with the codex's renderer and print
CSS: one entry to a page, links as plain text, images fetched with the login token, and a
`data-print-ready` mark. `python -m dmsuite print` starts the app on a free local port, signs in as the
campaign's DM with a 15-minute token, and saves that page as an A4 PDF through Playwright's Chromium
(P5-D7). A test reads the PDF's text back: the shown entry is there, and the secret and the hidden entry
aren't.

**T5.11.** The codex entry view gains Print and "Print every <kind>" buttons, with a version choice for
GMs. They open the print page in a new tab.

**Review (P1–P7).** `docs/REVIEW_dmsuite_p5_print.md`. No leak in the players' version. Fixed: paths
with commas (now a repeated `path` parameter), a cap that ran before the visibility filter, duplicates
counted toward it, an empty PDF from an empty selection, readiness before images decoded, overlapping
loads, the CLI's port race and unhandled browser errors, and a print tab without `noopener`. Browser
flow `test_phase5_print_a_handout` prints a handout and the GM version from the codex. T5.10's wording
and P5-D7 were amended: reveals are campaign-wide, so the handout is the players' view, not one
player's.

## Phase 5: performance pass (T5.9), 2026-12-18

`python -m dmsuite perf --rounds 9` on this WSL machine (12 cores), in ms. "Settled" is the action plus
every refetch it caused, one after another, which is the number P5-D5 holds to 250. "Parallel" is the
action plus the slowest refetch, closer to real browsers, which refetch at the same time.

| player move | action (median) | refetch (median) | settled median | settled p95 | parallel p95 |
|---|---|---|---|---|---|
| before (feat/lean-facets after #69) | 212 | 40 | 338 | 439 | 340 |
| after review fixes, seeds 1–5 | 153–183 | 30–31 | 243–271 | 306–333 | 227–262 |

The spread is five runs with seeds 1 to 5 on a quiet machine; one run to the next moves the median by
about 20 ms. Before the review fixes, two runs measured 224–227 median, which I took at the time for the
result, so the range is what to go by. A DM moving a goblin went from 251/323 to about 196–211/255
(median/p95), and a door from 347/497 to about 264–295/330–400. The median is at the target, not
reliably under it, and the p95 is over, after three rounds. So it goes to the owner with the options
below.

What changed, in order of what it bought:
- **Players' views side by side.** After a torch moves, every player's view changes, and six of them one
  after another were most of a move. `view.cached_views` works out the lit area once, then the views on
  a small thread pool, since shapely lets go of the GIL. The line-of-sight sweeps run first, one after
  another, because they're mostly Python and on threads they made a door slower (280 → 600 ms) before
  that split. The sweep cache now takes a lock.
- **One set of views per side of a move.** The move handler built views four times (the visibility
  check, the snapshot before, the snapshot after, the reply), and the after-snapshot used a fresh rules
  lookup that derived every PC's sheet again. Now there's one before the change and one after.
- **The garbage collector.** Full collections walked everything loaded at startup and paused a move for
  40–80 ms, about once a move. `python -m dmsuite serve` (and the perf check) now freeze what's loaded
  at startup and collect gen 0 every 20,000 allocations instead of 700. GC time over a run went from
  1066 to 215 ms. Making an app doesn't do this, because frozen objects are never freed and the tests
  make hundreds of apps (review T2).
- **Smaller wins.** The GM's table answers as plain JSON (FastAPI's encoder walked every wall point on
  each refetch) and works out the players' views for `fogged` together. `watchers` is looked up once a
  request, not once a token. A view's door list and its wire shape are remembered by the view's key, and
  the wire shape is made on the view's thread.

Tests: `test_perf.py` gains a differential test of views on threads against views one at a time (random
walls, lights, senses and blindness, dark and bright), the sweep cache under eight threads with a tiny
cache, `wire_of` against `to_wire`, and the collector settings.

**For the owner (P5-D5).** The p95 left over is moves that notify four players instead of three, plus
the occasional slow action. Options:
1. Accept it: the median is under 250, and the parallel p95, which is what a table feels, is about 210.
2. Let the GM's browser apply `token.changed` in place instead of refetching the whole table, which
   takes one refetch (the largest) out of every move.
3. Keep going on the server: work out a player's sight only inside the lit area and their darkvision,
   or move the sweep to a process pool. Both are bigger changes with more to test.

**Review (T1–T7).** `docs/REVIEW_dmsuite_p5_perf.md`. No leak and no cache key shared where it shouldn't
be. The memory growth from freezing in every app (T2) is fixed by freezing only when serving. T1, a crash
from two threads preparing one cached shape, turned out not to be reachable: the view and fog caches only
ever held shapes already prepared on the thread that made them. A test now pins that, and the view
threads prepare explicitly before publishing. The rest are fixed: a wire-shape failure no longer fails a
write, the wire cache is smaller, the snapshot uses the request's watcher list, and the fog cache takes a
lock. T7 (a `Looks` reused if a write were retried) can't happen today, since writes aren't retried, and
is noted.

## Phase 5: the exit flow (T5.12), 2026-12-18

`test_phase5_exit_render_play_print_export_back_up_and_restore` drives the whole phase in one session.
The DM renders the demo cellar's recipe from the app, imports it, adds a track to the scene's playlist
and plays it. A player on a 375 px phone hears it (no file name on the page), reads Mira once the DM
reveals her, and prints the handout. The DM prints it too, and both copies hold what players see and not
her secret. The player rolls Athletics from the sheet. The DM exports the scene, and the file passes the
Foundry importer check. Then a backup is taken while the server runs, a restore onto that server's data
folder is refused, and the backup restores into empty folders with the campaign folder moved. A second
server started there has the campaign, Aria, the scene, its playlist and Mira's reveal. It passed three
runs in a row.

**Phase 5 is complete.** Maps #65, audio #66, backup and phones #67, the flaky-flow fixes #68, print
#69, performance #70 and this exit flow. The performance target is the one item handed to the owner:
a move settles in a 243–271 ms median and 306–333 ms p95 against 250 (P5-D5), with options in the T5.9
entry above.

**Owner ruling on T5.9, 2026-12-18.** The owner accepted the performance result as it stands (option 1).
Recorded under P5-D5 in `docs/DECISIONS.md`.

## Phase 6.1: fixes (T6.1–T6.7), 2026-12-18

Phase 6 comes from the feature and UX audit made after Phase 5 (P6-D1). The audit stays private because it
cites the owner's books. 6.1 takes its quick fixes:

- **T6.1:** saving an encounter from the browser no longer wipes its loot, and the editor shows the loot.
- **T6.2:** a request the server can't validate gets a sentence naming the field.
- **T6.3:** a lost connection shows a banner until it's back.
- **T6.4:** the sidebar's add-token buttons no longer shrink to slivers.
- **T6.5:** initiative can be typed, by the GM for anyone and once by a player for their own character, and
  the log records it.
- **T6.6:** an Advantage and Disadvantage switch applies to the next d20 roll and resets. The server applies
  it, and opposite modes cancel.
- **T6.7:** an attack carries its damage, and the log's Damage button rolls it at the same target, with
  doubled dice after a natural 20.

A Sonnet review found three Important problems, all fixed with tests:

- a cleared initiative field posted 0
- Enter, Escape and blur each committed the number, so it was sent twice
- a GM's attack sent its damage dice to players

The other findings are fixed or noted in `docs/REVIEW_dmsuite_p6_fixes.md`. `test_p6_fixes.py` has 58 tests,
and `test_phase6_fixes` in the browser flow passed four runs before review and two after.


## Phase 6.2a: look and layout (T6.8–T6.11), 2026-12-18

The "lantern and ink" direction from P6-D7, on `feat/dmsuite-p6-look`.

- **T6.8:** `app.css` now holds the palette (ink, surface, raised, hairline, control, text, muted, brass,
  blood, verdigris, arcane, focus, parchment and its inks), a type scale, 4 px spacing, radii, and the shared
  components: buttons, toggles, tabs, chips and tags, fields, `.field` labels, panels, parchment and a global
  `:focus-visible` ring. The old names (`--bg`, `--line`, `--accent` and so on) are aliases, so nothing broke.
  Control borders use `--control` (3.6:1) instead of the old 1.3:1 line. The per-component copies of
  `.small`, `.tag`, `.small-text` and `.grow` are gone. `tests/dmsuite/test_design_tokens.py` reads the hex
  values from `app.css` and checks 22 text pairs at 4.5:1 and 9 edge and focus pairs at 3:1; it failed
  against the old `app.css` (32 of 34) before the palette went in. Stat blocks, spell cards and compendium
  entries are parchment with a serif heading and ink-coloured buttons.
- **T6.9:** a plain button is now secondary (outlined); gold `.primary` is kept for one action per area
  (Roll, Next turn or Start combat, Make link, Create, Save, Log in). `.quiet` and `.danger` exist, and
  End combat and Remove token use danger. Campaign tabs, the DM screen's panes and the codex and session
  views are `role="tab"` with `aria-selected` and an underline. Map tools, wall kinds, the roll-mode switch
  and the Screen button are toggles with `aria-pressed`. Every field that had only a placeholder has a label
  or an `aria-label`; the login, invite, new character and encounter forms got visible labels.
- **T6.10:** on the Table tab the page is one screen tall and full width: the DM's tools in a left rail that
  folds, the map filling the height, and a right rail with initiative over the log, chat and dice. The
  selected token, group saves and templates sit in a fixed strip under the map, so selecting a token can't
  resize the map in the middle of a drag (the Phase 3 flow caught that). The scene's light, vision and
  view-as settings moved to the left rail. The GM's initiative rows show HP, AC, conditions and
  concentration, and the current row has `aria-current`. The log shows a player's character name when they
  have exactly one, with the account name beside it when it differs. Rules, tables, names, weather, the
  DM's audio, the member list and invites live in a Screen drawer from the header, docked beside the page.
- **T6.11:** each of your own rolls shows a parchment toast (label, total in the serif, breakdown, "a natural
  20!" or "a natural 1" in words) on any tab, in an `aria-live` region, gone after five seconds. A player
  whose character is up gets a "Name, it's your turn" banner with End my turn on every tab, and the page
  title starts "Your turn" until the turn passes.

Flows: `test_phase6_look` is new. It checks tabs, toggles and accessible names on the DM's and a player's
table (drawer open and closed), sheet and the encounters screen, at most one gold button per panel, the
toast on the sheet (only for the roller, then gone), natural 20 and 1 wording over a run of d20 rolls,
typed initiative, the GM-only HP and AC in the tracker, the banner and title for Aria on desktop and then
Bram on a 375 px phone, and at 1440×900 in combat the map, the current initiative row, the last log line
and the dice box on screen with `scrollY` 0 and no page scroll, for the DM and for Aria. Existing flows open
the Screen drawer (`open_screen`) before using the rules, tables, audio or invites; no check was changed.

What I looked at: Playwright screenshots before and after of the DM's table in combat, a player's table,
the sheet with a toast, the compendium stat block, the encounters screen and the phone table and sheet.

The first full gate failed once in `test_route_renders_into_the_map_library`: a recipe written just before
its render read as stale. Linux's multigrain timestamps (this machine runs 6.18) don't order mtimes across
files, so an output written later can carry an earlier coarse time. The staleness check now allows half a
second of slack, with a unit test that sets the mtimes by hand. It passed five runs alone before the fix too,
so the full suite is the only place it showed.

The second gate failed `test_phase2_exit_two_rounds_of_combat` once: a player's page "contained" `Goblin 2`
because the visible Goblin's row ended in its name and the next row began with Aria's 20, and the text
check reads the two together. That could happen before this change whenever a roll of 20 to 29 followed the
goblin. Each initiative row now starts with a visually hidden "initiative", so the rows don't run together
and a screen reader hears what the number is. The check is unchanged.

Gate: `python -m dmsuite check` passed after both fixes: check 0 errors and 0 warnings, 1234 unit tests, 18 browser flows.

**6.2a review (L1–L15).** `docs/REVIEW_dmsuite_p6_look.md`. Two Important findings, both fixed:

- the GM's Roll for monsters stacked toasts over the map
- a GM with one sheet was named as that character in players' logs

A new token test refuses literal colours outside the palette. It found thirteen, now replaced. The GM badge
now marks only GM-only lines, and the Table tab counts news that arrives while you're elsewhere.
`test_phase6_look_review` covers the browser fixes.



## Phase 6.2b: dialogs, phones and polish (T6.12–T6.15), 2026-12-18

The rest of the "lantern and ink" work (P6-D7), with the 6.2a review's leftovers L3, L9, L10 and L11, on
`feat/dmsuite-p6-polish`.

- **T6.12:** the handout opens in a native `<dialog>` on parchment, with the entry's text under its picture
  (fetched from the codex, links shown as words). Escape and a click on the backdrop close it, the Close
  button has the focus while it's open, and the focus goes back where it was. One confirm dialog
  (`ConfirmHost`, `lib/confirm.svelte.ts`) replaces `window.confirm()` for End combat, deleting a scene,
  Clear all drawings and Forget explored, and now also asks before Remove token, Grant a level and Long
  rest. A harmful action's dialog starts with the focus on Cancel and fills only its own button red. Undo
  for the last damage or healing isn't in: the damage route also rolls concentration, counts death saves
  and changes PC sheets, so putting the old HP back would leave those behind. It needs a server-side undo
  and is left for later.
- **T6.13:** a bloodied HP bar is hatched and carries a blood drop, a downed token gets a cross, and the
  players' health ring is solid, long-dashed or short-dashed as well as green, yellow or red. Each token
  has `data-health`. A hidden token has a dashed edge and a struck-through eye as well as the fade.
  Conditions show a count in their dot. Hit and miss get a tick or a cross, and natural 20 and 1 a star
  or a skull. The GM badge on GM-only log lines and the character names in the log were already in from
  6.2a.
- **T6.14:** on a phone (600 px and under) the campaign tabs are a bar along the bottom with short names
  (Sheets, Fights, Lookup), the header is one line (the lantern, the campaign's name in the crumb, the
  account button), and the campaign row keeps only Normal/Adv/Dis, Screen and the status. The map comes
  first on the Table tab at the full width and in the map's own shape. Between 601 and 1100 px the DM's
  tools are a drawer over the page, shut at first, so the map keeps its height (L10); on a phone the same
  drawer covers most of the screen. Roll toasts sit above the tab bar. The strip under the map shows a
  brass shadow at an edge when there's more to scroll to (L9). Its height stays at 24% of the board, because a taller strip took the 1440×900 map under the 500 px that `test_phase6_look` asks for.
- **T6.15:** a lantern drawn in inline SVG with the serif wordmark, a breadcrumb (Campaigns / the
  campaign), and an account menu holding Log out. The campaign list is cards: title, your role in words,
  the players, and for GMs the folder in small type. An empty table gives a DM a three-step card (import
  a map, invite players, make characters) with buttons that open the DM's tools, the invite form or the
  Characters tab, and each step ticks itself off. A player whose map is all fog reads "The DM hasn't
  revealed any of this map yet." The compendium and the codex search say "No matches". The codex names
  secrets "Reveal secret 1: “She knows the wagon driver…”" instead of by their hash, the GM's text heads
  them "Secret 1", links and "Linked from" show entry titles, session plans show [[links]] as titles, and
  print shows titles or plain words in place of slugs. Textareas were already themed in 6.2a; the raw plan
  editor keeps its monospace on purpose. The map library shows file names with the path on hover and a
  running render as a brass chip with a spinner and the time it has taken. Level-up's Apply reads "Apply
  anyway (GM's say-so)" when the level isn't due (the server allows it, and the first browser flow relies
  on that). Codex, sessions, compendium, characters, party, encounters and the campaign list say they're
  loading while they fetch.
- **L3:** a log line from someone whose one character the page doesn't know yet reloads the character
  list, at most every three seconds.
- **L11:** campaign tabs, the codex and session views and the Screen's panes take arrow keys, Home and
  End, with a roving tabindex, and each has a `tabpanel` named by its tab.

Server changes, each with a test in `tests/dmsuite/test_p6_polish.py` written first and seen failing:
`GET /api/campaigns` lists each campaign's players and gives GMs the folder; codex entries give each
secret its first six words (`first`), resolved links their entry's `title`, and `backlink_titles`;
`Entry.render` numbers secrets whose id is a generated hash; print links carry titles when that version
may name them; session plans return `body_links`; and joining through an invite sends the GMs' open sockets
a `member` notice, so the DM's member list and the first-run card notice a new player without a reload.
The notice isn't stored. A first try logged it as a `member.joined` event, but that shifted every
campaign's sequence numbers and failed the R3 backlog test, and joining isn't something that happened at
the table anyway.

Existing flows: five steps now press the confirm's button after End combat, Grant a level and Long rest.
In the Phase 4 exit flow the old browser confirm on End combat was dismissed by Playwright, so combat went
on and the next check expects that; the flow now presses Cancel, which keeps the same path. No check was
changed or removed. One unit assertion in `test_codex.py` now also expects the secret's `first` words.

`test_phase6_polish` is new. On a desktop it checks the brand, crumb and account menu, the first-run card
(the invite step ticked, the map step not, its button opening the invite form), the fog note for a
player, arrow keys and Home and End on the tabs with the tabpanel's name, "No matches", L3 with a
character made mid-session, file names in the map library, the hidden mark, bloodied for the DM and a
player, the hit or miss mark, Remove token's confirm (Escape gives the focus back, then it removes), Clear
all's confirm, the handout dialog (its text, focus in and back, Escape and the backdrop), the codex's
secret, link and backlink names, a plan's [[link]] as a title, the recap textarea's colours and font, the
level-up label, and the campaign cards for a player and the DM. On a 900×1100 tablet the DM's map is at
least 450 px tall with no page scroll and the drawer opens and shuts. On a phone the DM's drawer opens and
shuts with nothing wider than the screen, and a player's phone has a header 56 px or less, the tabs along
the bottom, the map above the log at the map's own shape and on screen, and in combat the turn banner, the
map and a roll toast all on screen with the toast above the tab bar.

What I looked at: before and after Playwright screenshots of the campaign list, the DM's empty table, the
handout, a confirm, the codex entry, the compendium's empty search, the map library, the DM's table with
tokens, a fogged player's map, the phone table and sheet, the phone DM's drawer and the 900×1100 tablet.

Gate: `python -m dmsuite check` passed on this commit: svelte-check and the build clean, 1246 unit tests and 20 browser flows. The first gate run failed on the R3 backlog test (the stored `member.joined` event above) and was fixed by making the notice transient.

**6.2b review (P1–P10).** `docs/REVIEW_dmsuite_p6_polish.md`. The one Important finding was that a handout opened on a
co-DM's screen in the GM's version, secret blocks and all. It now loads the players' version for everyone, and
`test_phase6_polish_review` checks it with a co-DM. Nits fixed: the character reload no longer runs on GM lines,
the confirm dialog refocuses a replacing question and ignores the tail of a double click, secret buttons read as
text, and Escape closes a dialog before the Screen drawer. P5, P6, P8 and P10 are noted in the review.



## Phase 6.5a: a live sheet (T6.16–T6.20), 2026-12-19

Under P6-D8 the server works out the sheet's numbers from what the player chose, on `feat/dmsuite-p6-sheet`.
Most of the rules live in a new `rules5e/play.py`, and `derive` gains `spells`, `spell_limits`,
`class_resources`, `roll_modes`, `features`, `versatile`, `carried` and `attuned`.

- **T6.16:** a spell on the sheet can name its class (`Spell.cls`). Without one it goes to the first casting
  class whose list has it. Clerics, druids and wizards prepare level + modifier and paladins half their level +
  Cha, at least one, and none before paladin 2. Bards, rangers, sorcerers and warlocks count against the SRD
  table, and cantrips count on their own. A write is refused, with the reason, when a spell is unknown, off the
  class list or above the level the class learns, or when a count goes over its limit. The count check only
  fires when the count went up, so a lower limit (a lower score, a level the GM took back) doesn't trap a list
  that was right before. A wizard's unprepared spells are the spellbook. The sheet lists spells by level with
  ritual and concentration marks, a prepared box, the count against the limit and the reason a spell can't be
  cast. Each name opens its spell card, and an "Add spells" search runs on the compendium filtered to the class.
- **T6.17:** casting is a new WS command, `cast` (`char`, `spell`, `level` or `pact` or `ritual`, `mode`). The
  server checks it, spends the slot, sets concentration on the sheet (a new spell ends the old, with a log line)
  and saves through `character_changed`. It then rolls through the same code as `roll`, so targets, modes and
  the GM's hidden damage behave the same way. A spell attack is an attack card carrying its damage at the slot
  or character level, so the log's Damage button and crits work. A save spell with damage is a damage card with
  `dc` and `dc_type`. A healing spell rolls its dice with the modifier, and anything else is one log line. The
  roll's label names the slot ("level 2 slot", "pact slot, level 2", "as a ritual", "cantrip"). The roll path
  in `ws.py` became `Hub.roll()` so both commands use it. A mode on a spell that has no attack is refused before
  anything is spent. The sheet's Cast opens a dialog listing the free slots (and the ritual option), and a
  cantrip casts straight away.
- **T6.18:** `class_resources` derives rage, bardic inspiration (Cha, its die, short rest from bard 5),
  channel divinity (cleric and paladin share one pool), wild shape, second wind, action surge, indomitable, ki,
  divine sense, lay on hands, sorcery points and arcane recovery from SRD class data, with the refill. Uses
  spent are stored apart, in `Sheet.class_resources_used` keyed by resource id, so a level change re-derives
  the maxima and the player's own `resources` stay as they were. `POST .../resources/{id}` spends or restores
  (`amount` for lay on hands), refuses going below zero or over the maximum, and logs a line. Rests refill by
  the rule, and sorcery points at sorcerer 20 get 4 back on a short rest ("long, and part on short"). The sheet
  shows pips, the count, the refill, Use and +1, and the player's own resources with an add form.
- **T6.19:** features up to each class's and subclass's level come from the SRD with their text, folded.
  Attacks show versatile damage as its own button, and everyone gets an unarmed strike, so a fighter made in
  the builder without a weapon still has an attack row. Weapons can be added and removed on the sheet. The
  inventory shows the weight carried (items, worn armour, shield and weapons) against Str × 15.
- **T6.20:** `inspiration` moves only through `POST .../inspiration`: the GM grants it and the player or a GM
  spends it, each with a log line. A PUT keeps the stored value, as it does for `class_resources_used`. Items
  have `attuned`, and a fourth is refused with the reason. `roll_modes` gives the mode for attacks, checks and
  each save from the conditions and exhaustion, with the reason. The sheet sends it with each roll, the switch
  and the condition cancel each other as the rules say, and each button says "disadvantage" or "advantage"
  with the reason in its title. A line under the stats names the conditions and what they do. The damage
  defences fold into one "Resistances and immunities" line that lists what's set.

The sheet reloads when the server changes it: a rest, a spend, a cast, inspiration, loot or a level all bump a
counter in `CampaignPage`. A checkbox the server refuses (a fifth prepared spell, a fourth attunement) goes back
to unticked, and removing a spell asks first. Order on the sheet: the header with inspiration, the stats with
HP, the conditions line, then attacks and resources side by side, spells, abilities and skills, conditions, and
the folded sections.

Design calls P6-D8 didn't settle:

- Superiority dice aren't derived, because the Battle Master isn't in SRD 5.1. A pack subclass can carry them
  once T6.21 adds `resources` to packs.
- Arcane Recovery is tracked as one use per day. Picking which slots come back is left to the player.
- Cleric and paladin Channel Divinity is one pool, taking the larger number.
- Spends and inspiration are separate routes, and a sheet PUT keeps their stored values, so a stale page can't
  undo them.
- Cast has no target picker yet. The server accepts a target on the roll path, but the sheet doesn't send one.

Tests: `tests/dmsuite/test_p6_sheet.py` (94 tests) covers resource tables per class at levels 1, 5, 11 and 20,
refills, the spend route and who may use it, prepared and known limits, cantrips, class lists and spell levels,
casting with upcasting, pact slots, rituals, concentration, healing and modes, the builder fighter's attack,
versatile damage, features, weight, inspiration, attunement, roll modes and an old stored sheet loading.
`test_phase6_sheet` is the new browser flow. Bram prepares spells and casts Magic Missile with a level 2 slot,
and both other screens see the one card. Aria spends Second Wind and the DM's short rest refills it on her open
sheet. She attunes three items and is refused a fourth. The DM grants inspiration and she spends it, and her
attack while poisoned rolls `2d20kl1`.

What I looked at: Playwright screenshots of a wizard 5 and a fighter (desktop and 375 px), the cast dialog on
both, and the log after a cast. Those showed that the log card didn't give the DC, so the card now shows
"DC 14 DEX save" and a concentration mark. They also showed long reasons wrapping the attack buttons and spell
rows on a phone, so the buttons now carry one word and spell rows became a grid.

The first full unit run failed six older tests. `test_party_rules.py` hands the rest functions its own derived
dicts with no `class_resources`, so the rests now read that key with a default. `test_party.py` compares stored
items exactly, so an item that isn't attuned is dumped without the `attuned` key, which keeps old and new
sheets the same on disk. Neither test was changed.

Gate: `python -m dmsuite check` passed on this branch: svelte-check and the build clean (0 errors, 0 warnings),
1341 unit tests and 22 browser flows.

Left for later: a target picker on Cast, choosing the slots Arcane Recovery brings back, and pack resources
(superiority dice and the like) with T6.21.

### 6.5a review (S1–S15), 2026-12-19

The independent review in `docs/REVIEW_dmsuite_p6_sheet.md` found four Important gaps and eleven Nits; its Outcomes section has one line per finding. Sheet spells now carry a source, so domain and oath spells are always prepared and racial or item spells don't count against the class's limits. Eldritch Blast and Scorching Ray roll one attack card per beam or ray, and Magic Missile names its darts; the counts come from a small table in `play.py` because the SRD data has none. Monks get Martial Arts on the unarmed strike and monk weapons. A refusal now shows in a sticky alert at the top of the sheet, which a phone can see. Smaller fixes: auto-failing Str and Dex saves say so, casting is refused when down, the restore message gives the count used, the spell search filters by level on the server, rows have their own accessible names, backdrops use a `--scrim` token, the phone's character list folds to the open sheet, and only the casting character's sheet reloads. Left noted: use-counted features such as Divine Intervention (with T6.21), spells whose damage comes later, the single-class reading for multiclass spell levels, and players' logged restores. The 6.5a flow's short rest also clicked "All" before the party rows loaded, which could pick no one; it now waits for both rows.

## Phase 6.6: pack mechanics (T6.21–T6.25), 2026-12-19

On `feat/dmsuite-p6-packs`, under P6-D8 and P6-D2. Packs can now carry the mechanics the SRD classes have, and
the sheet records the choices a level asks for.

- **T6.21:** a new `rules5e/classes.py` turns any class or subclass into one shape: hit die, saves, caster
  type and ability, subclass level, ASI levels, features by level with any named choice, resources, multiclass
  prerequisite and spell tables. For an SRD class it's worked out from the bundled Classes, Levels and
  Features; a pack entry's own keys are laid over that. `levelup.py`, the sheet's features and the class
  resources all read through it, so the SRD calls give what they gave before (their tests are untouched) and a
  pack class levels up the same way. `rules5e/packschema.py` checks the keys when a pack loads; an entry with a
  bad key stays out and the pack status shows a line such as `fixture.yaml entry 1 (class test-warden):
  resources[1].refill must be short, long or long_part_short`. Pack resources (a max that's a number, a table by
  level or an ability modifier, a refill, a die) join the derived `class_resources`, so spending, rests and the
  sheet's pips work for them unchanged. The simple SRD use-counted features from review S6 go through the same
  specs: Divine Intervention, Cleansing Touch, Mystic Arcanum 6th to 9th, Eldritch Master, Stroke of Luck and
  Signature Spells.
- **T6.22:** caster type can come from the subclass, so a third-caster subclass gets slots once chosen and adds
  a third of its levels in a multiclass. `half_round_up` uses the full table at half the level rounded up:
  slots at level 1 alone, and half rounded up in a multiclass. A pack class can give `cantrips_known`,
  `spells_known` or `prepares`.
- **T6.23:** the sheet stores `advances` (an increase or a feat at a class's ASI level). Level-up offers +2 to
  one ability, +1 to two, or a feat from the SRD and the packs, with prerequisites checked against the scores
  before it. Increases cap at 20 and a score already at 20 is refused. Feats can carry `ability_increase`
  (fixed, or one the player picks from a list), `hp_per_level`, `initiative` and `passive`, and the engine
  applies them. Players can't type advances or choices into a sheet; GMs can correct them.
- **T6.24:** races and subraces give ability bonuses (either shape), a chosen bonus such as the half-elf's,
  size, speed, darkvision, languages, traits, skills and tools, and an SRD hill dwarf gets Dwarven Toughness.
  Backgrounds give skills, tools and languages. The sheet gains `languages` and `tools` lists the player adds
  to, and shows them with feats, increases, choices and traits in a new fold.
- **T6.25:** the level-up plan lists the named choices still open for the class and its subclass up to the new
  level (SRD fighting styles, expertise, invocations by the warlock table, metamagic, and pack `choose`
  features), plus the new spells a known caster learns. Apply records `{cls, level, feature, choice}` and the
  new spells, all checked; every pick is optional, so the older level-up calls still work. Expertise choices
  raise the skill, and the Defense and Archery styles move AC and ranged to-hit.

Design calls:

- T6.24's migration is a flag instead of a rewrite. A sheet gets `base_abilities: true` when the builder makes
  it (and only a GM can change it afterwards); then racial bonuses, the race's and background's skills and
  racial hit points apply on top. Sheets stored before this don't have the flag, so their typed scores and
  skills stay as they were (`test_t624_old_sheets_keep_their_scores`, which uses the old acolyte fighter
  fixture). Increases and feats apply to every sheet, because they only come from level-up records, which no
  old sheet has. The new keys are left out of a stored sheet while empty, so old sheets stay the same on disk.
- A level's named choices stay open until made, so fighter 1's Fighting Style is offered at the level-up to 2,
  and a sheet made before this is offered its old picks too. None of them is required.
- A pack entry that replaces an SRD class keeps the SRD rules for keys it leaves out.
- Rogue Expertise in the SRD data is "two skills, or one skill and thieves' tools"; it's offered as two picks
  from all of them.
- Divine Intervention refills on a long rest, with the 7-day wait in its detail line, because the sheet has no
  calendar refill.

Tests: `tests/dmsuite/test_p6_packs.py` (57) uses an invented fixture pack: a class with features, a choice,
resources, ASI levels, a subclass level and a multiclass prerequisite; its subclass with a resource; a
third-caster subclass; a round-up half caster; fixture feats for HP per level, initiative, a picked increase
with a passive bonus, and a fixed increase with a prerequisite; a test lineage and subrace; and a background.
Twenty schema errors are checked for their wording. New browser flow `test_phase6_packs`: a hill dwarf
acolyte fighter made in the builder shows CON 16 and WIS 11 from base 14 and 10, Dwarvish and Dwarven
Toughness, adds a tool and a language, then levels 1 to 4 picking Defense, Champion and +2 Str, each shown on
the sheet; the same sheet fits a phone; and a pack class levels to 2 with its subclass, its style choice and a
subclass resource.

What I looked at: screenshots of the level-up panel with the fighting style, the increase and the pack class's
choice, and of the sheet on desktop and a 375 px phone. They showed the header giving the race's slug, granted
skills without a proficiency mark, no Dwarven Toughness in the hit points and no AC from Defense; all four are
fixed and tested.

Left for later: Dueling and other fighting styles stay text; maneuvers and other pack choices are recorded and
shown but don't change numbers; the builder doesn't pick a race's or background's language options (the sheet's
language list does); feats taken outside an ASI level (a variant race's) aren't modelled.

Gate: `python -m dmsuite check` passed on 7eebf6c: svelte-check and the build clean (0 errors, 0 warnings),
1415 unit tests and 24 browser flows.

### 6.6 review (K1–K12), 2026-12-19

The review in `docs/REVIEW_dmsuite_p6_packs.md` found five Important gaps and seven Nits; its Outcomes section has a line for each. An ASI level taken without a pick now leaves an owed improvement on the sheet, which the player fills later through `POST .../advances` with the level-up checks. The pack schema checks every key the engine reads, and anything odd that still gets through reaches the player as a readable 422, not a 500; a fuzz test runs eight bad values through every key of five kinds. Invocation prerequisites come from the SRD data and filter the offer and the apply. A caster subclass can carry `spell_list` and its own spell tables, and without a list any list is allowed with a note. A GM switching `base_abilities` gets the stored scores converted so the numbers stay put, from a checkbox on the sheet; a granted skill the old sheet never marked still becomes proficient. Smaller fixes: racial bonuses cap at 20, expertise only in proficient skills, the SRD list shape for `multiclass: any`, Dwarven Toughness by trait, a hidden text reason on raised scores, and `Lookup.all` without the 200 limit. Unknown pack keys still load silently (no warning level on the pack status yet). The browser flow gained the owed-improvement step, and the screenshots were taken again.

Gate after the review: `python -m dmsuite check` passed on c3d2df2: svelte-check and the build clean (0 errors,
0 warnings), 1433 unit tests and 24 browser flows.

## Phase 6.3a: monsters in combat (T6.26–T6.28), 2026-12-19

On `feat/dmsuite-p6-monsters`. A monster's turn now runs from its token, through the same server paths the PCs
already had (hit against AC, damage through defences, group saves).

- **Rules:** a new `rules5e/monsters.py` reads what a stat block offers from its data: recharge ranges (the SRD
  `usage` or a pack's "Recharge 5-6" name), per-day uses (including "recharge after rest" as one use, and each
  innate spell's), legendary action costs and the round's pool (three, or a pack's
  `legendary_actions_per_round`), Legendary Resistance, multiattack as its attacks in order, whether weapon
  attacks are magical, lair actions from a pack, spell lists, and the group save an action with a DC calls for.
  The same module holds a token's state changes (`use`, `undo`, `turn_start`) and a monster's save mode.
- **T6.26:** a GM's monster token panel has a Stat block button and a target pick. The block opens over the
  map's right side (in the flow on a phone), with the token's HP and conditions in its header, and is the
  Compendium's `StatBlock` with live controls. Attack and damage buttons aim at the target, carry the damage type
  and the magical flag, and Multiattack is one button that rolls each attack in turn. The target defaults to
  the token selected before this one. A roll card can carry `by`, a monster token's id, which only a GM may
  send; players' copies of those rolls lose the expression, dice and text, and an attack card's total, so the
  goblin's +4 doesn't show. A damage card keeps its total, so a player can still apply it to their own PC.
- **T6.27:** an action with a DC has a save button that fills the group save form: ability, DC, damage dice and
  type, half on a success, and a condition read from the text ("or be knocked prone"). The server rolls dice
  damage once when the save is asked. A save can carry a condition, which Apply puts on each token that
  failed, except immune ones (the entry says "immune"); a condition-only save applies too. Monsters roll with
  disadvantage from their conditions (restrained on Dex), fail Str and Dex saves on their own when paralyzed,
  petrified, stunned or unconscious, and the GM can tick advantage per token; for a PC the tick is the default
  when the player rolls. Condition immunities refuse a condition on a token from the panel or a timer with
  "Skeleton is immune to poisoned".
- **T6.28:** `Token.monster_state` (migration 0012) holds spent recharge actions, uses today and legendary
  actions this round; it's in `HIDDEN_FROM_PLAYERS`. `GET/POST /tokens/{id}/monster` give GMs the block and
  change the state (use, undo, reset). A save asked from an action spends it, or is refused with the reason
  ("Fire Breath is spent; it recharges on a 5–6 at the start of the monster's turn"). At the start of a
  monster's turn the server rolls a d6 for each spent recharge action and refills the legendary pool, with a
  GM-only note per line. When a monster with Legendary Resistance uses left fails a save, the GM's copy of the
  entry offers "Use Legendary Resistance (n left)", which `POST /saves/{id}/legendary` turns into a success and
  spends a use, with a GM note. Lair actions show when a pack's entry has them. Spells in a spellcasting trait
  open their spell card in the block, and per-day innate spells have counters.

Design calls:

- The SRD's `success_type` says "none" for some breath weapons whose text says half, such as the adult red
  dragon's Fire Breath, so half on a success comes from the data or the text.
- The condition prefill is the first condition named after "saving throw" in the action's text. It's a
  prefill, so the GM can change it in the form.
- Legendary Resistance isn't offered on a linked save (concentration, save-ends), because those settle when
  rolled. Auto-fail and condition modes apply to monsters, which roll on the server; PCs still roll their own.
- The block sits over the map, not in the band under it, because that band is a short scroll area shared with
  the save form; a GM closes it to reach a token it covers.
- A save from a legendary action spends its cost from the pool; using a recharge attack by its attack button
  doesn't mark it spent, so the GM ticks its ready/spent button.

Tests: `tests/dmsuite/test_p6_monsters.py` (48): the reading rules on SRD 5.1 monsters (goblin, adult red dragon,
lich, cloud giant, skeleton) and invented shapes, and the API: the block for GMs only, state hidden from
players, a goblin's attack judged against a PC's AC with the players' copy stripped, only a GM rolling `by`,
resisted damage applied by the player, dice damage on a save, conditions and immunities, condition-driven
modes and auto-fail, a PC's advantage tick, a save spending its action, uses, recharge at the turn start with
GM-only notes, Legendary Resistance, and a fixture pack monster's lair actions. New browser flow
`test_phase6_monsters` does the round described in the task. Unit suite before the gate: 1471 passed, 3
skipped. The new flow failed twice in about twenty runs while I
was writing it. One failure's output I kept: a natural 20 labels the damage "Scimitar damage (critical)", so the
filter for the damage card found nothing; it now takes either label. Reading the loop for the other, the
recharge check could count before the start-of-combat turn line had landed and press Next twice, so the flow
now waits for the round 1 line first.

What I looked at: the goblin's block over the map on desktop, the target pick, the dragon's actions with the
ready/spent button and save buttons, the legendary pool, the Wing Attack save form, the Legendary Resistance
choice, and the token panel with the dragon's block on a 375 px phone. The first version put the block inside
the token panel, in the short band under the map, where only its first lines showed; I moved it over the
map. The save form in that band is narrow at 1280 px, as before this change.

Left for 6.3b or later: effects on the target on attack cards (T6.29), 0 HP and stabilising (T6.30), spawning
encounters (T6.31). Lair actions are shown, not put in the initiative at 20. A monster's spell slots aren't
counted, only per-day innate spells.

Gate: `python -m dmsuite check` on b473a9c passed: frontend check and build clean, 1481 unit tests passed,
25 browser flows passed.

### 6.3a review (M1–M14), 2026-12-19

The review (docs/REVIEW_dmsuite_p6_monsters.md) found three leaks and a bad prefill. Players' copies of a monster attack no longer carry the natural d20, a save's damage reaches players as an amount without dice or roll text, and a condition refused for immunity stays on the GM's copy. The condition prefill now skips negated mentions, so the Pit Fiend's Fear Aura gives frightened and the Basilisk's and Medusa's gazes give restrained. Among the nits, legendary actions have their own key, a monster's exhaustion level is kept GM-only and counts at level 3, and a legendary action on the monster's own turn or while it's incapacitated is refused with the SRD rule (we chose refusal over a confirm, because the rule has no exception the GM would need). Ending combat readies recharge actions and refills legendary pools, and a long rest gives monsters their day back. The GM's resistance count is fresh on each read, the stat block clears while it loads, and the flow's player-log check now waits for the player's copy of the turn lines first. M13 is the P3-D6 design and M14 is left for 6.3b. Twenty new tests in test_p6_monsters.py, one strengthened check in the flow.

## Phase 6.3b: effects on the target, falling, spawning (T6.29–T6.31), 2026-12-19

On `feat/dmsuite-p6-monsters-b`, with review M14.

- **T6.29:** an attack card aimed at a token now reads the target's conditions before the dice are rolled. A new
  `rules5e/attacks.py` lists the effects: advantage against a blinded, paralyzed, petrified, restrained, stunned
  or unconscious target, and a prone one within 5 ft, disadvantage against a prone one further off. The server
  folds those with the roller's own mode (one advantage and one disadvantage cancel, however many there are)
  and turns the result into dice as in 6.1. The card carries `effects` (each with its words), and a hit from
  within 5 ft on a paralyzed or unconscious target is a crit with `crit_why`, so the log's Damage button rolls
  critical damage. Distance comes from token positions on the scene, edge to edge, under the campaign's
  diagonal rule (`table/tokens.edge_feet`). The attacker is the card's `from` (a token the roller controls),
  the monster `by`, or a player's one token on the target's scene; without one, a prone target gives a
  reminder and no mode. Cover (`half`, `three-quarters`) can be set on an attack card and adds 2 or 5 to the
  AC it's judged against; a group save can carry cover per token on a Dex save. The token panel's quick
  attacks and a monster's stat block send `from` and the cover pick.
- **T6.30:** a monster or NPC that drops to 0 is dead, or knocked out (unconscious) when the damage carries
  `ko`, which the GM ticks on the token panel or on a damage card's Apply. A PC knocked out is unconscious and
  stable. Such a token gets `fallen` ("dead" or "knocked out"), is drawn greyed on the map for everyone, and
  stays until the GM removes it. At the next turn change every fallen non-PC leaves the initiative, with a GM
  note. `POST /characters/{id}/stabilise` takes a Medicine check at DC 10 by another character (the roll goes
  to everyone's log), or the GM's spare the dying or healer's kit; it sets stable, which stops death saves.
  The control sits on a dying PC's token panel and on the sheet's death saves.
- **T6.31:** `POST /scenes/{sid}/spawn` places a saved encounter as numbered tokens ("Goblin 1", skipping names
  already on the scene) in the free squares nearest the point the GM clicks, with average HP or rolled HP
  (`hit_points_roll`, or a pack's hit dice), each roll a GM-only note and in the GM's reply. They join the
  initiative, and with "one roll per kind" share a `group`: rolling for monsters gives each group one roll,
  and `Tracker.share` gives the members one number, Dexterity and tiebreak, with a new last key `sub` that keeps
  them in the order they were made. Before combat starts the GM toggles a side surprised
  (`POST /initiative/surprise`); when the turn reaches a surprised entry it passes on at once, its turn still
  starting and ending for timers, with a note ("Goblin 1 is surprised and loses the first turn").
- **M14:** a PC in a group save fails a Str or Dex save on its own while paralyzed, petrified, stunned or
  unconscious, when the save is asked or, if the condition came later, when the player rolls. The sheet's
  save buttons for those abilities are disabled with the reason.

Design calls:

- A fallen monster leaves when the turn it fell in ends, not at once, so the order doesn't shift mid-turn and
  a mistaken hit can be healed back before Next. If it fell on its own turn, it leaves when that turn ends.
- Knocking out is the GM's tick on Apply (the attacker says so at the table). The server doesn't check that the
  hit was melee, because a card doesn't know melee from ranged; the label says "melee". A knock-out wins over
  massive damage on a PC.
- Invisible isn't among the target effects, since whether it applies depends on the attacker's senses; the GM
  picks the mode for it.
- Players who can't see the target get the card without effects, cover or `crit_why`, and a crit there is
  only a natural 20's. `from` is never in a player's copy. The roller's own dice still show 2d20, as before.
- Surprise is set per side before combat, not per creature; an entry added surprised mid-fight isn't offered.

Tests: `tests/dmsuite/test_p6_monsters_b.py` (56): edge distance, target effects, net mode and cover; cards
from adjacent and at range, a player's one token as attacker, the roller's mode cancelling, crits on paralyzed
and unconscious targets (a goblin's attack on a dying PC), cover on AC and Dex saves, refusals, a hidden
target's blind copy; M14 at ask and at roll; dead and knocked-out monsters, a knocked-out PC, KO from a card,
leaving the initiative, stabilising by spell, kit and Medicine and its refusals; the tracker's surprise skips
and group sharing; spawning with average and rolled HP, numbering, hidden spawns, grouped and single rolls,
no initiative, refusals, and surprise for either side. New browser flow `test_phase6_monsters_b` does the round
the task describes.

What I looked at: the attack cards with "advantage: target is prone, within 5 ft" and with half cover and
disadvantage, the greyed goblin with its cross on the map, the token panel's "dead" tag, the stabilise row on
a dying PC, the spawn form and its rolled-HP list, five surprised entries in the tracker, and the spawn form on a
375 px phone. Before the roll, spawned entries sat mixed by their random tiebreaks; a group now shares its
tiebreak from the start, so the list reads Goblin 1 to 3 then the wolves.

Left: lair actions on initiative 20 and a recharge attack marking itself spent (from 6.3a); surprise from
Stealth against passive Perception isn't rolled, the GM toggles it.

### Changed assertions in older tests

`test_phase2_exit_two_rounds_of_combat` (e2e_flow.py) plays two rounds in which the party brings the visible
goblin to 0 HP. Before T6.30 a fallen goblin stayed in the initiative and kept taking turns, so the flow
asserted `goblin_turns == 2` and, after the DM reveals the hidden goblin, four initiative entries on each
player's page. T6.30 removes a fallen monster when the turn it fell in ends, so both checks failed (one goblin
turn, three entries). The coordinator approved the behaviour change and asked for the flow to assert the new
rule exactly. After:

- the flow records the initiative order at the start and the round and attacker of the hit that drops the
  goblin, and asserts `goblin_turns == round - 1 + (goblin acts before that attacker)`, so it counts the turns
  the goblin takes while standing and no more;
- any goblin turn asserts the goblin hasn't fallen yet;
- at the turn change after the fall, the DM's log shows "Goblin leaves the initiative" once and the DM's
  tracker has three entries, and the note is still there once at the end of the two rounds;
- after the reveal, players see three initiative entries (was four). The four tokens check is unchanged.

Every other assertion in the flow is as it was, and each changed line carries the comment "T6.30: a fallen
monster leaves the initiative after the turn it fell in (approved behaviour change, see LOG)". The flow passed
four runs in a row alone, with different dice each time.

Gate: the first run of `python -m dmsuite check`, on 9fa7aeb, failed two flows. `test_phase6_polish` failed on
my own mistake (a step meant for the new flow had been pasted into it too), fixed in f71f1b4. The phase 2 flow
failed as above.

## 6.3b review (N1–N11), 2026-12-19

The independent review (`docs/REVIEW_dmsuite_p6_monsters_b.md`) found seven Important issues and four nits. All
eleven are fixed, with one line each under the review's Outcomes. A failing test came first for each, in
`software/tests/dmsuite/test_p6_monsters_b_review.py` (19 tests). The leak tests read what a player and a
spectator get from `/table` and from the `/events` backlog, which is what their sockets were sent.

- The server now refuses `ko` from players. Copies of an attack for viewers who can't see the target carry the
  roller's own mode and expression, and no dice. Surprise marks stay the GM's until the lost turn is
  announced. Surprising the monsters side marks monster tokens only.
- Advantage and disadvantage are netted once on the server, across the roller's pick, the attacker's
  conditions and the target's. A monster's own conditions now count on its attacks, and frightened shows as a
  reminder because the app can't tell whether the source of fear is in sight. For an attack on a token the
  client sends the switch as `mode` and the sheet's conditions as `own`. The server uses `own` only when it
  can't tell who the attacker is.
- A Medicine check needs a healer who can act. There's no retry limit, since by rule each try is an action
  and a failure doesn't stop another. Every try is a card for everyone, and the GM sees the count of failed
  tries in the stabilise row (`death_saves.tries`, left out of the record while it's 0).
- Removing a token, deleting a scene and leaving combat after a rest now log the turns of surprised entries
  they pass over. Total cover is an option on attacks: the card says the target can't be targeted directly and
  gives no verdict. The "To initiative" button already put a healed monster back, and its tooltip now says so.

The phase 2 flow read the round after Next. When the PC that dropped the goblin was last in the order, that
was already the next round. It now reads the round before Next. It passed ten runs in a row alone
(`scratchpad/monsters_b/phase2_x10.log`), each with its own random initiative.

The first gate run on 45c0649 failed `test_phase6_packs`, which this branch doesn't touch. Alone it failed two
runs in four. The cause was in the level-up form. Picking a subclass fetched a new preview, and when the reply
came back it reset every named pick, so a choice made while the request was in flight was lost. Now only the
newest preview is used, and picks that still fit are kept. The flow then passed six runs in six.

### Changed assertions in older tests

Two assertions in this branch's own 6.3b tests changed, both from review rulings:

- `test_t631_a_surprised_party_is_told`: before, a player's tracker showed `surprised` on their PC
  (`[True, False]`). After, the GM's view shows `[True, False]` and the player's shows `[False, False]` (N3).
  The note that the PC loses the first turn is still checked.
- `test_t629_bad_cover_and_attackers_are_refused`: the case that refused `"total"` cover now refuses `"full"`,
  because total cover is accepted as a reminder (N11). The check that bad cover gets an error is the same.

## Phase 6.4: importers (T6.32–T6.36), 2026-12-19

What changed:

- `python -m dmsuite import <book> --kind <kind> --pack <name> --campaign <folder>` reads a PDF (through
  `pdftotext -layout`) or a text file into `packs/<name>.yaml`, with `audience: gm`, and writes a report beside
  it. It refuses any folder inside a git repository before it reads the book, writes nothing with
  `--dry-run`, and replaces a pack in one atomic write when it's run again. A book with nothing of the kind
  in it writes no pack. DESIGN has a short "Importing your books" section.
- In `dmsuite/importer/`, `text.py` splits two-column pages at the gutter and drops page numbers, running
  feet and scan specks. `mend.py` fixes misread letters and digits against the SRD's own vocabulary.
  `monsters.py`, `spells.py` and `entries.py` read stat blocks, spells, magic items, feats, subclasses, races
  and backgrounds into the SRD's data shape and the pack schema's keys. No model is in the loop.
- `packs.write_pack()` writes a whole pack atomically, through the same atomic write the homebrew editor uses.

There are 32 tests in `tests/dmsuite/test_p6_import.py`. Every bundled SRD monster and spell is set as text by
`tests/dmsuite/srd_text.py`, laid out in two columns with page breaks, parsed back, and compared with the
bundled numbers through the engine's own reader. The allow-list holds SRD entries whose data and text
disagree, each with its reason. Invented blocks cover split columns, a block broken across a page, two
blocks set in bands, legendary actions, spellcasting, recharge, per-day uses, scan noise and an untitled
block. Invented entries cover spells, items, feats, subclasses (with and without `--class`), races,
subraces and backgrounds, and each kind goes through the command into a pack that loads with no errors.
The refusal, dry-run, atomic re-run and empty-book cases have their own tests.

The private run (T6.36) wrote one pack per book and kind to a campaign folder outside any repository, with
a coverage report beside them. All its packs load through `PackStore` with no errors. Pass rates, as shares
only:

- Monsters: 95% of the stat blocks read. Where a block's name matches an SRD monster, the key numbers (AC,
  hit points, hit dice, scores, speed, CR) match on 95%, and 79% match on saves, skills, attack bonuses and
  XP as well. The rest are misread header lines, titles missing from the scan's text layer (so a block is
  named from a nearby heading or left "Untitled" for the GM), and actions the scan broke. Some differences
  are the printing against the SRD text.
- Spells: 99% read. On SRD names the header fields match on 94% and the class lists on 97%.
- Items: every entry with a type-and-rarity line was read. On SRD names the rarity matches on 96%.
- Feats: about 90% of the feats found.
- Races and subraces: all found, with a few increases left as text where the scan garbled them.
- Backgrounds: about 70% found. The rest lost their labels in the scan.
- Subclasses: about nine in ten found. Some sidebars come through as extra features, and a feature whose
  text names no level takes the level before it, with a warning.

Before the commit: `pytest tests/test_no_private_canon.py` passed, and the staged diff was searched for every
name in the private packs that isn't in the bundled SRD. The few hits were ordinary words or SRD names.

### 6.4 review fixes, 2026-12-19

The review (`docs/REVIEW_dmsuite_p6_import.md`) found five important problems, and all five are fixed with
regression tests in `tests/dmsuite/test_p6_import_review.py`. The git-repository refusal now follows links,
and `write_pack` checks the pack folder, the pack file and the report itself. An imported pack carries an
`imported` mark, and an import won't overwrite a pack without it (a hand-made pack, or one edited in the
homebrew editor, which drops the mark) unless `--replace` is given. A re-run keeps the pack's audience unless
told otherwise, and the report says when it's `all` or has changed. One unreadable block or entry is now
skipped with its page named, where before a bad challenge rating could end the run. The monster
parser warns, keeping the value it read, when hit points aren't the dice's average, XP doesn't fit the
challenge rating, a modifier doesn't fit its score, or an AC or attack bonus is out of range. The report
lists every entry that replaces a bundled SRD entry or shares a slug with another pack. Most nits are fixed
too. The review's Outcomes section says which were left and why.

The private run was repeated. With the first run's flags every pack was refused, as it should be, because
the old packs had no mark. With `--replace`, and once more with no extra flags, every pack was rewritten
and loads with no errors. The shares read, skipped and matched against the SRD are the same as before. The
new checks flag about 3% of the monster blocks for their numbers, and they mark about half of the monster
blocks and about four in five of the spells and magic items as replacing an SRD entry.

## Phase 6.7: maps and table extras (T6.37–T6.44), 2026-12-19

On `feat/dmsuite-p6-maps`, under P6-D9 to P6-D11. These are the things a home group runs into every session
that the earlier slices left out.

What changed:

- T6.37: the GM uploads a map from the Table tab (PNG, JPEG, WebP, `.dd2vtt` or `.uvtt`) and it becomes a
  scene. `POST /scenes/upload` reads the body as it streams, sniffs the type from the bytes, and refuses a
  picture over 20 MB or a map file over 60 MB with a `detail` that names the limit. A picture needs its
  square size in pixels. Token art is picked in the token panel, sent through the existing `POST /assets`,
  and can be cleared. The browser checks the type and size before it sends anything (`lib/uploads.ts`).
- T6.38: migration 0013 makes a scene's grid a float and adds `offset_x`, `offset_y` and `show_grid`. The
  grid panel on the map previews the new grid in yellow before it's saved, and a player's map doesn't
  move until it is. Saving moves walls, lights, drawings, fog and explored areas so they stay on the
  picture (`dmsuite/table/grid.py`), while tokens and templates keep their squares. The grid lines can be
  hidden for everyone. Export rounds the grid and moves the walls to match.
- T6.39: a token shows a small lettered badge for each condition (Bl, Pr, Po and so on), up to four, or
  three and a count of the rest past four, and its tooltip names them with the HP or the health word. The HP bar's
  hatch pattern from T6.13 was already there and was only checked.
- T6.40: in the Screen drawer the DM changes a member's role, removes them (with a confirm), or makes a
  one-time reset link that runs out in 48 hours. The link page (`#/reset/<code>`) names the account and
  signs the member in once the new password is set. Anyone can change their own password from the
  account menu. Both end the user's other sessions, open sockets included. Links are stored as a hash,
  and a newer link cancels the older ones.
- T6.41: the clock goes forward by one minute, by the existing buttons, or by a typed amount in minutes,
  hours or days. Timers run on the clock and end when it passes them, by hand or by a rest. A plain timer
  tells the GM, or the table if asked. A timed condition on a token goes on at once and comes off when
  its time is up. If someone took it off by hand first, its timer ends without a message. Combat doesn't move the
  clock, and moving the clock back doesn't bring timers back.
- T6.42: the GM can reveal a codex entry and its secrets to one player, and show that player its handout.
  The entry lists who has seen what alone. Chat has a recipient list, and a whisper reaches one person
  and the GMs. Reveals for one player reach the listing, search, reading, print, images, timeline and
  quests for that player only, and the events go nowhere else (tested over REST, the socket and the
  reconnect backlog).
- T6.43: saved rolls (a name, dice, a kind, and a damage type for damage) live on a character's sheet
  and, for each member, as buttons in the quick-roll row, with an editor that opens below it. The server checks the dice when they're saved, and a roll
  goes out as an ordinary roll card with its type.
- T6.44: the Playwright flow `test_phase6_maps` runs the slice end to end with three browsers.

Fixed on the way: the Screen drawer's Today pane had a height cap but no scroll, so a long pane ran under
the next panel. It scrolls now. The hidden file inputs inside the new upload buttons first made the DM's page
52 px too tall at 1440 by 900, which `test_phase6_look` caught, so the button label now anchors its input. The
Phase 4 flow's step that ticked "to GM" now picks GM from the new recipient list, with the same check after it.

There are 36 tests in `tests/dmsuite/test_p6_maps.py`, one or more per row, including the leak tests for
one-player reveals and whispers.

### 6.7 review fixes (G1–G15), 2026-12-19

The review (`docs/REVIEW_dmsuite_p6_maps.md`) found four important problems, and each now has a regression
test that failed before the fix. The worst was migration 0013. Turning the grid into a float makes Alembic
rebuild the `scene` table, and with foreign keys on, dropping the old table deleted every token and explored
area and cleared the table's current scene. Migrations now run on their own engine with foreign keys off, in
a real transaction that also holds the DDL, and `PRAGMA foreign_key_check` runs before the commit, so a broken
reference undoes the upgrade. `tests/dmsuite/test_migrations_data.py` builds a 0012 database full of
rows, upgrades it and checks that every row and pointer is unchanged, and checks a downgrade and a forced
violation too. No earlier upgrade rebuilt a table (they only added columns), but several downgrades did, and
the guard covers those as well. The app had no backup before migrating, so `Database.migrate()` now copies a
database that's behind head to `<db>.before-<head>` first.

Reset links are checked by one rule when they're made and again inside the write that uses them, and a
member's open links are deleted when their role or memberships change or they're removed. A condition timer
belongs to the application that put the condition on: a second timer on the same condition extends it, a
timer doesn't lift a condition it didn't put on, and a condition taken off or put on afresh by anything else
ends the old application. Changing the grid moves any token it would strand onto the nearest square inside
the map and tells the GMs which ones, the grid panel counts them before saving, and a token's HP and
conditions can be edited wherever it stands.

Most nits are fixed as well: whispers in the timeline, a warning and a player notice when hiding from the
table erases a private reveal, the reset code kept out of URLs and given its own rate limit, rounding after a
regrid, member clean-up on removal, accessible names and alerts, badge colours from the palette, and no
whispers from spectators. The review's Outcomes section lists the ones left and why. The earlier entry said
36 tests in `test_p6_maps.py` when there were 35. There are now 56, with 5 more in the migration file.

## Phase 6.8: combat loose ends (T6.45–T6.49), 2026-12-19

On `feat/dmsuite-p6-combat-open`. This slice closes what 6.3a and 6.3b left open, and adds an undo for
damage, which the table needs whenever someone clicks Apply on the wrong card.

What changed:

- T6.45: SRD 5.1 has no lair actions in the bundled data (334 monsters, none with a `lair_actions` field, and
  the word "lair" turns up only in other text), so lair actions come from a private pack's `lair_actions`, in the
  shapes `rules5e.monsters` reads. Adding such a creature to the initiative, by token or by spawning,
  adds one entry named "Lair (Fixture Lair Beast)" at 20, one for each kind of creature. The tracker's sort key
  has a new place for it after the count, so it loses ties to every other 20, and a combatant that delays to
  just after it stays behind it. When the turn comes to the lair, the GM gets a note listing the actions and
  the rule, with last round's pick, and the tracker shows the actions with a use button. The server refuses a
  second lair action in a round, and last round's action again when there's more than one to choose from.
  The GM can add a lair by hand for any monster or NPC token. A lair leaves with its creature, whether it's
  removed or falls. Players see a row named "Lair" while they can see the creature, and nothing else of it.
- T6.46: an attack sent from a stat block now names its action, and the server spends it before the roll is
  recorded. A recharge action is marked spent and a spent one is refused with the reason, a counted one uses
  one, and a plain attack changes nothing. The action never goes on the card. The stat block's attack button
  is disabled while its action can't be used, and the token panel shows each recharge action as spent or
  ready and each per-day action's count. The recharge roll at the start of the turn existed before and was
  checked, not rebuilt.
- T6.47: Start combat takes a sneaking side and a group or individual check. The server rolls each sneaker's
  Stealth: a PC's skill from the sheet, with the mode its conditions give and disadvantage for armour that
  carries it, or a monster's Stealth skill or Dex modifier. It compares each total with every opposing
  creature's passive Perception, from the sheet or the stat block (or 10 plus Perception or Wisdom). A
  creature that notices none of the sneakers is surprised, and with a group check the group hides from a
  creature when at least half of it does. The rolls replace the side toggles from 6.3b. The GM's log gets one
  line with every total and score, and each surprised PC gets a line for the table ("Aria is caught by
  surprise"). Players get no monster's roll, score or mark.
- T6.48: every damage or healing applied through `POST /tokens/{id}/damage`, cards included, is recorded
  with what it touched before and after: HP, temporary HP, conditions, concentration and a PC's death saves.
  `POST /tokens/{id}/hp-undo` puts the last one back and drops a concentration save it asked for that no one
  has rolled. It's refused once anything else has changed those fields, and only the last change can be
  undone, back through the five kept per token. The GM can undo anything, and a player only what they applied
  to their own PC. A card's undo sends `damage.undone`, so every log shows its Apply button again and the card
  can be applied once more. Each undo goes in the log, to the GMs for a monster. The token panel shows the last
  change with an Undo button when it can be undone.
- T6.49: the browser flow `test_phase6_combat_open`.

Design calls:

- One lair for each kind of creature, tied to the first token of that kind. Two lair beasts from one pack get
  one lair entry, since a lair belongs to a place. If that token falls, the lair goes with it, and the GM can
  add it back by hand.
- A Stealth total that meets the passive score goes unnoticed, as a check meeting its DC succeeds.
- Players learn when their PC is surprised as the fight starts, because the result is settled by then. The
  toggles from 6.3b still keep their marks for the GM until the lost turn (review N3), since a toggle is the
  GM's call and can change before the start.
- The lair's row follows its creature's visibility for players. Otherwise a lair row would announce a hidden
  creature.
- The undo history lives in a `KeyValue` row per campaign, so there's no migration. Removing a token or its
  scene drops its history.
- Damage from a group save's Apply isn't recorded, but it counts as a newer change, so an older damage
  undo is refused after one. A fallen monster that left the initiative doesn't come back to it on undo. The
  token panel's To initiative button does that.

Tests: `tests/dmsuite/test_p6_combat_open.py` has 36, each written to fail first. The pure ones cover the
tracker's order with a lair, a delay past it, the lair use rules and the surprise rule. The API ones cover lair
entries from adding and spawning, the players' row, the turn note and the refusals, a lair by hand and a lair
leaving with its creature, then actions spent from the attack button with their refusals, then surprise for
each side, group and individual checks, armour disadvantage, a pack monster's Dex, replaced toggles and
refusals. For undo they cover damage, a kill, a knock-out, a PC falling and being healed, temporary HP,
concentration and its save, a card applied again, the refusals, the five kept, and who may undo. The leak
tests read REST `/events`, the socket's welcome and backlog pages, and `/table` for a player and a spectator.
No existing assertion changed.

What I looked at: the sneak form under the tracker, the lair's turn with Rumble used and Fog disabled, the
fixture beast's block with Lash spent and its attack button greyed, the token panel's "Lash:
spent" chip, the undo row, and the GM's and player's whole tables after the round. The first run of the undo
note read "dungeonmaster undid…" under a log line that already names the actor, so it now reads "undid the
last damage to Aria". The stat block's lair actions ran the name into the text ("Rumble.The ground"), which
was older than this slice and is fixed. The flow passed five runs in a row alone, with different dice.

Review fixes, 2026-12-19. `docs/REVIEW_dmsuite_p6_combat_open.md` found three Important issues and eight
nits, and its Outcomes section has the detail. Lair state is now cleared for every monster in the campaign
when a fight starts or ends, so a creature that left early no longer blocks the next fight's first lair
action. Removing a creature's row takes its lair with it, or hands the lair (and this round's pick) to
another creature of the same kind that's still fighting. An automatic lair doesn't count against the
60-combatant cap, so a lair creature can take the 60th seat. On the nits: a change that changes nothing
isn't kept for undo, a lair action can be taken back during its round, a creature that's dead or down
doesn't sneak or count in a group check, a monster's passive Perception moves by 5 with its conditions,
the GM's surprise line explains ties and lost reactions, and a player can't undo their own PC's death. The
undo history moved to one `KeyValue` row per token, with no migration because the old row never left this
branch. Feral Instinct and "can't be surprised" features are left, as is a time limit on a player's undo.
`test_p6_combat_open.py` has 13 more tests, each seen failing first, and the browser flow now takes a lair
action back and uses it again. The gate (`python -m dmsuite check`) passed on the committed tree.

## Phase 6.9: timers, packs and importer loose ends (T6.55–T6.60), 2026-12-19

On `feat/dmsuite-p6-loose-ends`, under P6-D12. These are the nits the 6.4 and 6.7 reviews left open, and two
gaps the owner's private import run showed.

What changed:

- T6.55: the clock keeps a count of in-game minutes beside its date (`clock-minutes:<campaign>`), and timers
  end on that count, so editing the months or weekdays in `campaign.yaml` mid-campaign leaves every timer's
  time left alone (review G11, the calendar half). The clock keeps its year, month number and day. When the
  edited calendar doesn't have that day any more, it reads as the nearest one and the GM's calendar view
  says so until the clock moves on. A campaign from before this has no count yet, so the count starts from
  the old minute count its timers were stored in, and the first advance or new timer stores it. No migration
  was needed, since it's one new key-value row.
- T6.56: a pack key nothing reads is now a warning. The loader checks the top of the file, each entry, each
  entry's `data` against its kind, and the nested shapes the schema knows (features, choices and their
  options, resources, `prepares`, a race's bonus options), and suggests the close key when there is one
  (`hp_per_lvl`, did you mean `hp_per_level`). A kind's known keys are the SRD's keys for it, the schema's,
  and a short list of extension keys the importer writes (an item's attunement and charges, a feat's
  prerequisite as text, a background's language choices, a subclass's spell table) plus `imported`. The
  warnings go to the pack status (`GET /packs`, a new `warnings` list beside `errors`), the homebrew
  editor's save reply and the import report. No entry is refused for one, so older packs load as before. Every SRD
  entry of every kind, the DESIGN example pack and the 6.6 test packs load with no warnings.
- T6.57: the subclass parser now reads a group's headings into blocks first and then sorts them. A sidebar
  folds into the subclass before it as a paragraph of its description, and its features (if any) join that
  subclass. The signals are structural: a heading with no features before the next one, level lines that
  name the subclass before ("7th-level Oath of ... feature"), level lines that name a class (dropped as class
  features), features that start below the class's subclass level (dropped), a subclass with features at
  only one level so far, levels that run backwards (the rest is cut), most of a block's levels being levels
  where the class gets no subclass feature (dropped as a list of options), and whether the heading has the
  group's style ("Path of ...", "... Domain", or the first two words of a subclass already read). A heading
  repeated across the book is no longer taken for a running head when its text names a level, so a
  subclass's own "Channel Divinity" is kept. When a subclass's level lines all name it, that name replaces a
  misread heading, with a warning. Every fold and drop is a line in the report.
- T6.58: `import --kind spell` takes `--class-lists FILE`, a YAML the owner writes mapping a class to spell
  names. The importer adds those classes to the spells (non-SRD classes too), warns about a name that matches
  no spell in the book, and refuses a malformed file before it reads the book. The report ends its summary
  with the spells still on no class list, ready to copy into such a file.
- T6.59: for a PDF, the spell import also runs `pdftotext -raw`. Some books set their class lists beside
  pictures, and the layout mode drops the list and keeps only its heading, while the raw mode keeps the names
  in stored order. A small reader takes the lists from that text (level headings two to a line, names two to
  a line or wrapped, notes in brackets) and gives classes only to spells the layout text left on none, so a
  class read the usual way is never changed. OCR wasn't adopted. `tesseract` and `pdfimages` are installed
  here, but the book in question has the lists in its text layer, so the raw mode gets them.

There are 33 tests in `tests/dmsuite/test_p6_loose_ends.py`, written first. All but three failed on the old
code. The three that passed (two calendar cases the old code got right, and the T6.57 test that a
short subclass stays when the next heading has the group's style) stay as guards. They cover calendar edits of every
kind with a running timer and a condition timer, a timer stored the 6.7 way, the clock moved back after an
edit, unknown keys at each level and in each place they're shown, the SRD and the example packs, every
importer kind writing no unknown keys, invented subclass layouts for each folding and dropping rule, the
class-lists file (merge, warnings, the summary line, five kinds of bad file, the CLI flag) and the raw
lists. The existing subclass, spell and pack tests pass unchanged.

The private re-run (T6.60) imported the three subclass packs again from the same extracts, and the spell
pack of the book whose lists the layout text loses, this time from its PDF. All four packs carry the import
mark, so no `--replace` was needed. The campaign's packs all load with no errors and no unknown-key
warnings, and COVERAGE.md has a new section. As shares only: the subclass packs held 116% as many entries
as the books have subclasses, because 16% of the entries were sidebars or fragments and some subclasses
were split in two. Now they hold 100%, with 99% of the subclasses present as entries of their own and 1%
of the entries a fragment. The one subclass still missed sits under a group heading set in the singular,
which the parser doesn't treat as a group. In the re-imported spell pack every spell now has a class
(before, 62% had none). Two other spell packs that weren't re-run still have a few spells on no list.

Before the commit: `python -m dmsuite check` passed on the committed tree (1,747 unit tests and 27 browser-flow
tests), and the diff was searched for every capitalised name. The ones that aren't invented are SRD
names. One fixture first borrowed a book's preamble wording for a spell list; it was rewritten in invented
words before anything was committed.

### 6.9 review fixes (J1–J11), 2026-12-19

The review of this slice (`docs/REVIEW_dmsuite_p6_loose_ends.md`, round J) found four Important problems, six
nits and one pre-existing gap, and the owner ruled on each. The fixes are in the review's Outcomes section.
The regression tests went into `tests/dmsuite/test_p6_loose_ends_review.py` before any fix, and 16 of the 23
failed on 9c855c3. Of the seven that passed, three cover paths that worked but had no test (a planted key in
the SRD check, a failed raw read, a missing `pdftotext`), and four are guards for cases the old code got
right: a featureless peer after the real subclass, a new campaign edited before any advance, peers whose
level lines name one subclass, and the 6.9 raw fixture.

In short, a campaign from before 6.9 now stores its minute count the first time anything reads the clock, so
editing `campaign.yaml` after that can't move its timers. The subclass parser treats two headings in the same
style as peers that never fold, unless their level lines name one subclass, and a group heading set in the
singular opens its group when the book has no plural one. The raw-text class lists match whole names only,
against the book's spells and the SRD's, and they can now add a class to a spell the layout text put on some
lists, when the layout text read no list for that class. Unknown-key warnings are computed only by the loads
that show them, fold repeats into one line with a count, stop at 200 lines and cost about 0.1 s on a
3,000-entry pack where they cost 3 s. The owner's class-lists file reports a close spelling it accepted and
refuses a key YAML reads as a bool or a number. DESIGN "Importing your books" now covers `--class-lists`,
the raw pass, the warnings and the subclass sorting, P6-D12 covers the first-read pin and the weekday, and
TASKS 6.9 lists the nested shapes the key check leaves out (J8).

One change to the ruling on J2 came from the private run. Read literally, "peers never fold" split one
subclass in two, because a garbled heading for its spell table looked like a second "Circle of ..." heading,
though both blocks' level lines named the same subclass. Shared level lines now win over the style. The same
run showed that dropping the three-letter name check outright lost a subclass, so the check stays for
headings that aren't peers.

The private re-run imported the three spell packs from their PDFs, so each read the raw text, and the three
subclass packs from the same extracts as before. Given as shares only, every subclass in the three books (100%) is
now an entry of its own with the right class, against 99% after 6.9, and 1% of the entries is still a
fragment. Spells on no class list are 0.6%, 1.1% and none of the three spell packs, as
before. In the pack whose lists the layout text loses, 38% of the spells gained a class from raw lists the
layout text kept only the headings of. Where the layout text read a class's list and the raw list names more, the layout reading
stands and the report says so, and the SRD contradicted the raw text in 98% of the cases it could check.
COVERAGE.md has a new section. All packs load with no errors and no unknown-key warnings.

Before the commit, `python -m dmsuite check` passed on the merged tree (this branch with 6.8 merged in), with
1,819 unit tests and 28 browser-flow tests. The added lines were searched for capitalised names, and the ones
that aren't invented are SRD names. Two fixtures first echoed a book's wording for a group's opening line and
were rewritten in invented words before the commit.

## Phase 6.10: monster and cleanup tail (T6.61–T6.65), 2026-12-21

On `feat/dmsuite-p6-monster-tail`. This slice takes the 6.8 review's leftovers (H7, H12 and H13 in
`docs/REVIEW_dmsuite_p6_combat_open.md`) and the monster spell slots that 6.3a left uncounted.

What changed:

- T6.61: class and subclass features in a pack can carry `no_surprise`, `initiative_advantage` and
  `surprise_rage`, and feats the first two, as true or false. The schema checks them and the unknown-key
  list knows them. SRD 5.1 Feral Instinct gets `initiative_advantage` and `surprise_rage` from a small table
  in `rules5e/classes.py`, the same way the SRD resources table works, so no feature's text is matched. The derived sheet has a `surprise` block (who can't be surprised, and who acts by raging first) and a
  new `initiative` roll mode, which is the check mode with that advantage added, so poison still cancels it.
  Rolled surprise and the GM's side toggle leave unmarked a PC whose sheet says it can't be surprised. The
  GM's surprise line names the feature, and the toggle leaves a GM note. A surprised PC with Feral Instinct is
  marked "rage": the tracker doesn't skip that turn, and the table is told the PC can act normally by raging
  first or else loses the turn. The tracker's initiative roll for a PC now comes from the sheet, so a feat's
  initiative bonus counts there too (it only counted on the sheet's own button before), and the sheet's Init
  button uses the new mode.
- T6.62: `rules5e.monsters` reads which rest gives an action back, from the SRD's `usage.rest_types` or a
  pack's "(Recharges after a Short or Long Rest)" name. A short rest readies spent recharge actions, gives
  back the uses that come back on a short rest and refills the legendary pool. Uses a day, Legendary
  Resistance, spell slots and exhaustion stay as they were. The party's short rest does this for every monster token in
  the campaign, as the long rest did for its own, and the token panel has Short rest and Long rest
  buttons for one creature, each with a GM note.
- T6.63: a spellcasting trait's `slots` (the SRD shape) become the block's slots, and each spell in that
  trait of 1st level or higher is cast from a slot. Casting spends a slot of the spell's level, or of a higher
  level picked in the block's "cast at" list to upcast. The server refuses, with the reason, a level with
  none left, a slot below the spell's level, a level the block doesn't have, and a cantrip. A slot can be given back
  by level. The block shows pips by level and the token panel a count by level. Only a long rest, the GM's
  reset or a new day restores slots, following the 2014 monster rules. The state lives in `monster_state`
  as `slots`, which is kept from players with the rest of that state. Innate per-day spells keep their
  counters, and each cast is a GM-only note ("Mage: Fireball with a 3rd-level slot (2 of 3 left)").
- T6.64: there was no way to delete a campaign at all, so H13's leak had no trigger yet beyond a row deleted
  by hand. `DELETE /campaigns/{id}` now takes the title typed to confirm, from the campaign's DM or an admin,
  and the Screen drawer has a box for it. The campaign row goes, and with it every table that has a
  `campaign_id` (by its foreign keys), the explored areas of its scenes, and the `KeyValue` rows under a
  campaign prefix. The prefixes live in `storage.models.CAMPAIGN_KEYS`, and a test scans the code for
  `f"<prefix>:{cid}"` keys that aren't listed. Open sockets for the campaign close with a reason, and the
  caches keyed by campaign id (packs, roll tables, the codex book) forget it, since SQLite gives a new campaign
  the highest free id again. The folder and the asset files stay on disk, so the campaign can be opened again,
  empty. Migration 0014 deletes `KeyValue` rows whose campaign no longer exists, with its own frozen prefix
  list, and leaves server-wide rows alone.
- T6.65: the browser flow `test_phase6_monster_tail` is described below.

Design calls:

- Feral Instinct is a mark on the tracker entry rather than a skipped turn with a note, because the barbarian
  may well act and the GM shouldn't have to put the turn back. The rule says the barbarian must rage first.
  The suite doesn't check that, but the note says it.
- Besides Feral Instinct, the one SRD source of "can't be surprised" for a PC is the Ioun Stone of Awareness. Inventory items on
  the sheet are free text with no slug, so items aren't read for it. A pack feat or feature covers the rest.
- A party rest changes every monster token in the campaign, as the long rest did before this slice. A creature that
  didn't rest with the party can be put back by hand, and the token buttons rest one creature on its own.
- One "cast at" list for the block, rather than a level picker on every spell, keeps the spell list readable
  on parchment. A cast button shows the level when it upcasts.
- Deleting asks for the exact title instead of a yes or no, since it can't be undone and the server keeps no
  copy. Asset files are kept because they're stored by hash and another campaign may use the same picture.

Tests: `tests/dmsuite/test_p6_monster_tail.py` (26 tests) covers the schema and the Feral Instinct data, the
derived sheet, rolled and toggled surprise, the Feral Instinct turn, the tracker's initiative from the sheet,
rest recharge read from SRD 5.1 octopus and adult red dragon data, the party and token rests, the SRD mage's
slots, casting, upcasting, refusals and giving back, and per-viewer leak checks for slots, recharge and rest
notes over the socket, REST `/events` and the backlog. For H13 a test walks every table and key-value row
for anything left keyed to the deleted campaign, checks a neighbour whose id shares digits keeps its rows,
and fails on any table it doesn't know how to key. `test_migrations_data.py` gains the 0014 data test, and
its backup test now names 0014 as the head. A spell gets `level` and `slot` keys in the block's features
only when its trait has slots, so the innate-spell expectations in `test_p6_monsters.py` and
`test_p6_import.py` hold as they were.

The browser flow adds a fighter with a fixture Alert feat to a fight where the monsters sneak, and checks the
GM's line says she can't be surprised and the player gets no surprise note. The GM opens an SRD mage's stat
block, casts Fireball until the 3rd-level pips are empty and the button is disabled with the reason, sees
the server refuse a fourth, upcasts with a 4th-level slot, gives a 3rd-level slot back, rests the token short
(slots stay) and long (they return), and checks neither player's log has any of it. Then the DM deletes the
campaign by typing its title, and both DM and player are back at an empty campaign list.

What I looked at: the mage's block with pips and the "cast at" list, the token panel's slot counts and rest
buttons, the surprise line in the GM's log, the delete box and the player's table. The "cast at" label
first took the dark panel's text colour and nearly vanished on parchment, a per-spell level picker
cluttered the spell list, and the delete box's prompt broke over three lines with the button touching the
field. All three are fixed. The token panel's row wraps its rest buttons at 1280 px, which reads fine.

Gate: `python -m dmsuite check` passed on the committed tree, with the frontend check and build clean, 1,847
unit tests and 29 browser flows. No flow failed while I wrote this one. Not verified: a migration run on a
real database with orphaned rows, since no such database is to hand; the data test builds one.

Review (`docs/REVIEW_dmsuite_p6_monster_tail.md`, Q1 to Q8): two Important findings, both from SQLite handing
a deleted campaign's id to the next one registered. A render still running for the old campaign wrote its
recipe path into the new one's log, and the new one's codex status listed the old one's cleared entries. Ids
are now never reused, a deleted campaign's renders are stopped without a word, and the codex forgets its
cleared list. The nits are fixed too: long titles can be typed to confirm, a stunned barbarian isn't told to
rage, a short rest in mid-fight keeps the lair action used that round, and odd digit characters are refused
rather than crashing.

Two older races turned up when the browser flows ran side by side, and both were in the app. A scene's
activation ending re-enabled "Add to table" while an encounter was still being added, so a second click could
have added it twice. And "Make link" left the last invite showing until the new one arrived, so a DM could
have copied a used link, or one for another role. Each button now minds its own state, and the box clears
first. The two flows hold the requests back so that both races would show every time. A third failure was the
flows' own: they pressed Next again after the log line and before the tracker had reloaded, and the server
ignores a Next for a turn that has passed (it guards against double clicks). They now wait for the tracker through one helper.

The gate for the merged commit is in the pull request.

## Phase 6.11: spell and sheet tail (T6.70–T6.76), 2026-12-21

On `feat/dmsuite-p6-spell-tail`, under P6-D8. The rows went in as their own commit first. Every rule here
comes from structured data, either the SRD's own fields or two small tables keyed by SRD slug in the new
`rules5e/spell_rules.py`, and the code doesn't read a spell's prose at runtime. A test checks that every slug in
those tables is an SRD spell.

What changed:

- T6.70: the `cast` command takes `targets`, token ids the caster can see on their scene. How many a cast
  may pick comes from `spell_rules.target_count`: beams and rays by their count, Magic Missile's darts, the
  SRD's "one more creature for each slot level" spells from a table, anyone at all for a spell with an area
  (capped at 50, the group save's limit), and one otherwise. Too many, the same creature twice for a spell
  that can't, or a token the caster can't see is refused inside the same write as the slot, so the slot
  stays unspent. An attack spell rolls one card per target (beams and rays go round the picks in order),
  each judged
  against the target's AC through the existing roll path, so players get the verdict and not the AC. A
  save spell asks a group save through the existing machinery, made in the same write as the cast, with the
  spell's DC and ability and its damage rolled once (half on a success when the data says `half`).
  Monsters roll at once and players roll their own from the save panel. Magic Missile's darts spread over
  the picks, one damage card per target. With no targets a cast does what it did before. Spell rows now say
  how many targets each slot level allows and whether picks may repeat.
- T6.71: the sheet's cast dialog lists the tokens the caster sees (a GM sees hidden ones, marked), with
  checkboxes up to the count, or a number per token for beams and darts. A cantrip with something to aim at
  opens the dialog when there are tokens to pick, and goes at once when there aren't. A GM's live stat block
  has "cast" beside each spell. A spell attack rolls as the monster (`by`) at the token the panel targets, so
  players see hit or miss but not the bonus. A save spell opens the group save filled in with the
  stat block's DC, the spell's ability, damage and half, and a counted spell spends its use when the save is
  asked. Scorching Ray's rows now say it's an attack, which the data alone didn't.
- T6.72: `spell_rules.DELAYED` lists the SRD spells whose damage comes after the cast (Moonbeam, Cloudkill,
  Spirit Guardians, Flaming Sphere and so on), says when, and says whether any damage comes at cast too (Acid
  Arrow's hit, Wall of Fire's first save). Casting one doesn't roll damage it hasn't dealt yet and asks
  no save that waits for it, though Phantasmal Killer still asks its fear save. The log line or card
  carries `spell.later`, worked out at the cast's slot level (Moonbeam from a level 3 slot is 3d10), and
  shows a "Roll damage" button to the caster and the GMs. Spirit Guardians and Acid Arrow's later damage
  have dice in the table, since the SRD data lacks them or gives a different amount.
- T6.73: a chosen option can carry an `effect`. The SRD's fighting styles get theirs from a table keyed by
  the style's slug, so the fighter's, paladin's and ranger's copies read the same. Defense and Archery still
  count as before. Dueling turned out not to change anything until now, and it now adds 2 to one-handed
  melee damage, with a note that it holds only with no other weapon in hand. Two-Weapon Fighting was the
  same, and a light melee weapon now shows its off-hand damage, with the ability modifier only under that
  style (or when the modifier is a penalty). Great Weapon Fighting rerolls 1s and 2s once (`r2`) on
  two-handed damage and on a versatile weapon's two-handed damage, and says so on the row. Protection is a
  reaction reminder with the SRD text, greyed with "needs a shield" when the sheet has no shield.
- T6.74: `packschema` takes an option's `effect` (`armored_ac`, `ranged_to_hit`, `one_hand_damage`,
  `offhand_mod`, `reroll_below`, `reaction`, `needs_shield`, `spends`, `adds`) and `desc`, checks them when
  the pack loads, and the unknown-key check knows them. The SRD has no maneuvers, so the tests use an
  invented subclass. The sheet lists the character's maneuvers with the dice left. "Add" readies one for the
  next attack or damage roll it goes on, and that roll first spends the die on the server (refused when
  they're used up) and then carries `+1d8`, or whatever the resource's die is at that level. A maneuver
  whose die
  stands alone spends and rolls it on its own card.
- T6.75: the 6.2b review's open nits. P6: the campaign tabs come from one list, and a tab that disappears
  (a GM demoted off Party) sends the page back to the table, so a tab stays in the Tab order. Arrow keys
  follow the tablist's orientation, so Up and Down no longer move a horizontal one. P8: the DM's rail folds
  or opens again when the window crosses 1100 px, and Escape shuts it when it's a drawer, unless a dialog
  has the key. P5: the DM's seven tabs share a 375 px bar without scrolling, at caption size. P10: a role
  change sends the GMs' sockets a `member` notice and a removal a `member.gone`, so a co-DM's list keeps
  up, and neither is stored.

Design calls. A cast at targets validates them inside the write that spends the slot (the sheet write now
takes an optional "more of the same write" step), so a bad target can't cost a slot and a save spell can't
spend a slot without its save. The note a cast leaves carries the spell as data (`spell`, with `later`),
which the log reads for its button, and its text says only "damage later" so the line doesn't repeat itself.
Dueling and the off-hand damage can't know what's in the character's hands, so the numbers assume the usual
case and the note says when they hold. Maneuvers spend through their own route rather than the roll command,
so a refused spend doesn't leave a roll in the log. The stat block's Cast doesn't know the later-damage
table, since it works from the compendium entry in the browser, so a monster's Moonbeam fills the save
panel and the GM decides. No sheet field was added, so there's no migration. Choice rows, spell rows and
attack rows gained keys, all derived.

Tests: `tests/dmsuite/test_p6_spell_tail.py` was written first and failed on the old code (the module it
imports didn't exist, then each row's tests failed until its code went in). It covers target counts from
data, the attack cards and their AC over the socket, REST `/events` and the backlog, a hidden target a GM
aims at, too many or unseen targets refused with the slot kept, the save spell and its hidden monster rolls,
darts, no-target casts, the later damage and its upcasting, each fighting style, the schema's `effect`, the
maneuver route and a short rest giving the dice back, and the co-DM's member notices. The browser flow
`test_phase6_spell_tail` drives the same from three browsers, plus the mage's stat block, the tab keys, the
rail at 1000 and 1440 px, and the DM's phone bar. I looked at its screenshots for layout and palette, and
changed the cast dialog's hint and the log line's wording after the first look.

Not done: the stat block's Cast offers a button on spells with no roll (Light, Mage Hand) and says
so when pressed, rather than knowing beforehand. Maneuvers that add to a check, a save or AC roll the die on
its own card. A Two-Weapon Fighting off-hand row shows for any light melee weapon, not only when two are
carried.

The gate for the merged commit is in the pull request.

**Review fixes** (`docs/REVIEW_dmsuite_p6_spell_tail.md`, R1–R18). The review found wrong timing, saves and target
counts in about a dozen spells, so every bundled SRD spell was read again and the two short tables became one:
`SPELLS`, a row per spell for what the cast does now, the save, the targets at each slot level and the damage
that comes later, and `PLAIN`, the ones that roll nothing. 82 of the 319 changed. The data's own fields were
wrong or thin more often than expected. Call Lightning and Flaming Sphere have no save in them, Disintegrate has
an area though it takes one target, and five spells had no dice for higher slots, so their rows carry the dice.
Prismatic Spray asks its save and leaves the damage to the log's button, because each creature's own d8 picks the
ray. A pack's spell has no row, so what it does comes from its fields and it takes several targets.

The rest of the fixes: a fighting style counts once across classes and can't be picked twice, one tap on a
maneuver spends one die (a guard on the page and a key the server takes once), an armed maneuver goes when the
sheet changes character, targets come from the caster's scene, a GM's cast counts the caster's conditions,
healing for several creatures is one roll, a player's spell saves don't push out the GM's, and a stat block's
Cast reads the same spell table as the sheet.

Tests: `tests/dmsuite/test_p6_spell_tail_review.py` (32, of which 31 failed on the old code) pins every spell's
row and compares it with the SRD's text. One assertion in `test_p6_spell_tail.py` changed. It checked that the
slugs in the two old tables were SRD spells, and it now checks that the new table covers all of them and nothing
else. No assertion was wrong by the SRD. `test_phase6_spell_tail` gained the double tap, the switch between two
characters with the same maneuver, a cast the DM makes for a player and a mage's Magic Missile, and its
screenshots were looked at again. Left alone: the maneuver keys live in memory, so a restart forgets them. R18 has its
own entry below.

**One Cast on the stat block** (after merging 6.10). 6.10's button spent a monster's slot and 6.11's resolved the
spell, so the merged block had two. They're one button now. It asks the server what the spell does at the slot
level picked (`?caster=N&slot=M` on the compendium route), so dice, rays, darts and later damage are upcast. Then it
spends the slot or the counted use, and rolls only if the server accepts. A save spell fills in the group save, and the
slot goes when the save is asked, since the save's `source` can now name a `slot`. Cancelling the form costs nothing. A
spell with nothing to roll still spends its slot. A counted spell's separate "use" button went, and an "undo"
took its place. Six of the ten server tests in `tests/dmsuite/test_p6_one_cast.py` failed first.
`test_phase6_monster_tail` pressed 6.10's button and now goes through the save form for the same slots, then covers a
slot that ran out while the form was open, an upcast Magic Missile, a refused one that rolls nothing, Misty Step, and
a drow's counted spells.

**Spells with several types of damage** (R18). Casts used the first `damage` entry only, so Flame Strike lost its
radiant damage, Ice Storm its cold and Meteor Swarm its bludgeoning. A scan of the SRD's data and text found no
others that deal two types together. The rest that name several are a choice or one type after another (Fire Shield,
Glyph of Warding, Spirit Guardians, the prismatic spells, Storm of Vengeance), and their rows said so already.

- A group save with several types stores them under `parts` beside the total, and a save with one type keeps the old
  shape, so saves asked before this still show and apply. A success halves the total once, rounding down, and then each
  part meets the target's resistances and immunities by itself. What's left is dealt as one hit, so there's one
  concentration save.
- `POST /saves` takes a list of up to four damages, the save form shows a row for each, and players see the amounts
  without the dice. The solar's Searing Burst, the one SRD monster action with two types on a save, fills both rows.
  The form now also passes on that a spell's damage is magical, which it had dropped.
- The data has Flame Strike's higher slots as "4d6 OR 5d6", so its row carries the dice and the choice. The `cast`
  command takes `grows`, and refuses a type the spell doesn't offer before the slot is spent. On a stat block the fire
  grows, and the GM can change either row in the form.
- Left alone: with no save to hold them together, two types are still two cards and so two hits when applied, as a
  monster's bite with poison has always been. An imported pack spell has only the first type its text names.

Tests: 28 of the 29 in `tests/dmsuite/test_p6_multi_damage.py` failed first, and the other checks that an old stored
save still applies. `test_phase6_monster_tail` casts Ice Storm from a mage and `test_phase6_spell_tail` a 6th-level
Flame Strike with the radiant damage raised.

## The suite on Windows, 2026-12-22

On `feat/windows-port`. The owner is moving the project from WSL to Windows, so the software has to run on both.

- `dmsuite/osdep.py` holds what differs: the server's lock (`flock`, or `LockFileEx`), ending a render, and a
  render's memory limit and its end when the server ends (`setrlimit` and `prctl`, or a job object and a thread
  that waits on the server). On Windows the lock file sits beside the data folder, because a folder with an open
  file in it can't be renamed there and a restore swaps the folder while it holds the lock.
- Every text file the software opens names UTF-8, and every one it writes names its line ending, since Windows
  defaults to cp1252 and CRLF. A test reads the code for any that don't. `.gitattributes` keeps LF in the work tree.
- File lists that decide an order (the generated books, a campaign's packs) sort by name, because Windows paths sort
  without regard to case and the Index came out in another order.
- An archive path is checked by both systems' rules, so a backup made on one can't step outside the folder on the
  other.
- `requirements.txt` didn't list SQLAlchemy or alembic, and its pins for FastAPI, pydantic, python-multipart, pytest,
  pytest-asyncio and playwright were older than the versions every gate had run on. It now names the versions tested.
- `python -m dmsuite check --jobs N` runs the same gate N files at a time, with the timed tests alone at the end. It
  replaces a shell script that lived outside the repo. `--no-timing` leaves out the tests marked `timing`, for a
  busy machine, at the owner's request.

Tests: `tests/dmsuite/test_osdep.py`. Tests that make links skip on Windows without Developer Mode and say so. Three
that check Unix permissions or process groups skip there too, and one checks everything but the permissions.

A browser flow failed twice on a loaded machine, with two causes. The Party page dropped a click made while it was
still refreshing, with its buttons looking live, so a DM's Short rest could be lost; they're off until it's done. And the
flow started combat before the players' rolls were in, which the server refuses. It holds the refresh back now, so the
first would show every time. Its All button ticked no one if pressed before the party had loaded, and it's off until then.

Two more flows failed on Windows, both from the tests. One hung a timer on whoever went first, and a downed goblin that
won initiative took the timer with it when it left. The other looked for a tick that a quick refusal had already undone.

An independent review found that a backup taken in WSL couldn't be restored on Windows: each campaign's folder didn't
count as an absolute path there, so it was skipped, `--packs-to` or not. Restore reads the folder by either system's
rules now, and asks for `--packs-to` when it belongs to the other one. Also from the review: backups leave out Windows
junctions, a data folder at the top of a drive keeps its lock in the temp folder, the check notices a second edit to a
changed file, and scripts are served as scripts whatever the registry says. The Facets app stopped at startup when the
`.env` it shares with the suite held the suite's settings; it ignores them now.

Starting both apps from the new folder showed the reverse: the suite took the Facets app's `PORT` from that file for its
own, even over `DMSUITE_PORT`, so both wanted port 8010. It reads only its own lines now and starts on 8100.

The gate for the merged commit, and what ran on Windows, are in the pull request.

## Phase 7.1: gear and features that move numbers, 2026-12-22

- `rules5e/effects.py` finds every effect in force (items in use, features, feats, Mage Armor) and `derive` adds them up.
  `rules5e/item_rules.py` has the SRD's magic items by slug: 70 with effects, 176 that need attunement and 49 with
  charges. The tests read the SRD text and compare it with the tables, so a wrong row fails.
- The vocabulary grew past the plan's list where a common SRD item or feature needed it: `spell_attack`, `spell_dc`, `pb`,
  `speed_min`, `save_prof`, `half_prof_checks`, `ability_max`, and `when` for a condition on the sheet (armour, a shield,
  conscious). Diamond Soul, Slippery Mind and Primal Champion came with them.
- What an item lends doesn't count when a level is taken. Feat and multiclass requirements and the limit of 20 on an
  increase go by the character's own score (`own_abilities`), because the item can come off again.
- An item in a pack only the GM reads can still be awarded. The sheet shows its name and says its text isn't shared.
- Loot typed into the parcel is matched to a magic item by its exact name, and the row says "linked".
- A character who raised the AC bonus field to stand in for an item or feature now counts it twice. The sheet lists
  what's counted and where it's from, so that shows, but nothing corrects it.
- Left on the card, because it hangs on something the server can't see: ranged-only AC, the helm's ruby, a rod's light,
  and the d20 for a wand's last charge.

Tests: `tests/dmsuite/test_p7_gear.py`, 84 written before the code, with property tests that putting items away restores
every number, that a second copy adds nothing and that dawns never overfill an item. `test_phase7_gear` drives a DM and
two players through all five tasks.

## Phase 7.2: the DM's desk, 2026-12-22

- Encounter difficulty reads `encounter_rules.yaml` from the campaign folder when it's there. The awarded XP stays
  unmultiplied. The owner's file isn't written: the DMG isn't among the books on this machine, and its numbers can't come
  from memory into a file that would be trusted.
- Travel takes seven hours or fewer as hours and eight as the SRD's day, so the pace table's own rounding is kept.
- A quest's status is game state and never touches the book. It goes when the entry does.
- A rolled result is matched on whole names, commas included. A shapechanger's bare name means its hybrid or own form.
- Backups are on from the next start, in `dmsuite-backups` beside the data folder, unless that's inside the repo.
- A spent reaction shows to players as well. Nothing enforces it, because the server can't see what a reaction was for.

Tests: `test_p7_desk.py`, and `test_phase7_desk` in the browser. The full gate passed on that commit: 2116 passed, 23
skipped.

## Phase 7.3 and 7.4: the first night and the rehearsal, 2026-12-22

- The builder's numbers come from `derive` through `POST /characters/preview`, so they can't differ from the saved
  sheet. Its notes advise and refuse nothing, since a table may roll scores or bend a rule. A weapon the class and race
  don't know is still offered, marked, and saved as not proficient.
- An exported file holds the sheet's choices only. Import goes through the same checks as a new sheet. In a player's
  file XP and granted levels are dropped and the page says so. A class level can still be anything, as in the builder.
- Arrow-key steps close together are sent as one move. The player's walls and turns are judged as for a drag, because
  it's the same request.
- A ping or a spawn by touch waits for the finger to lift, so the first finger of a pinch doesn't place monsters.
- Who's here is told only to clients that ask in their hello, and it's never stored.
- An attack of several damage types is one card with its parts. Older cards still apply as they did. The importer
  reads a second type only where the text joins it to the first ("and", "plus"). Over the SRD it finds the three spells
  the SRD's data gives two types to. Packs already imported keep what they have until they're imported again.

Tests: `test_p7_first_night.py`, `test_phase7_first_night`, and `test_phase7_exit_a_whole_evening`, which goes from an
empty database to a recap and restores the page's own backup onto another server.

### The same evening on a copy of the private packs

Every class at three levels, race, background and subclass in the packs went through the builder's preview, 171 sheets,
and all 338 items were each worn and attuned on a sheet. All of them derived once the packs were shared with the
table. The builder, a sheet, a level-up and an encounter were then done by hand in a browser. Found and fixed:

- The first page of a campaign with the books imported took about 14 seconds. The packs are now read with libyaml's
  safe loader, which gives the same result in under 2. PyYAML's own loader is used where libyaml isn't there.
- The level-up page asked for a class's whole spell list in one search, which stops at 200. A wizard with the books has
  over 300, so the end of the alphabet couldn't be picked. It asks a level at a time now.
- A GM making a sheet was offered races, classes and feats from packs only GMs can read, and saving was refused. Pickers
  for a sheet ask with `shared`, which leaves those out.
- An imported race lists its traits by name, so its weapon training was missed. The builder finds a trait by name now,
  and has a tick for training the data doesn't hold.
- The attack preview kept the old answer on proficiency after the class changed. It asks again.

Left for the owner:

- Every imported pack is marked for GMs only. For players to use book races, subclasses, feats, spells or items on a
  sheet, `audience: all` goes at the top of those packs. The monster pack should stay as it is.
- About 90 monsters in the monster pack are still untitled blocks, and a few names were garbled by the scan. The pack's
  report lists them.

### The independent review

`REVIEW_dmsuite_p7.md` has seven important findings and thirteen small ones, all fixed. The worst was from the rehearsal's
own fix: libyaml's loader builds nested YAML in C, and a pack nested thousands of levels deep ended the server. Packs
past 100 levels are refused before they're built.
