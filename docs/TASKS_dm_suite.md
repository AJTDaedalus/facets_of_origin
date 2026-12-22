# TASKS: DM suite, Phase 0 (foundations)

From `docs/DESIGN_dm_suite.md` §4. Each task is small enough for one sitting, starts with a failing
test, and records its result in `docs/LOG_dm_suite.md`. Work on a branch in a separate worktree.

| # | Task | Files | Done when |
|---|---|---|---|
| T0.1 | Package skeleton and settings | `software/dmsuite/server/{main,config}.py`, `software/tests/dmsuite/` | `GET /api/health` returns ok in a test; settings load from env and `.env`; the server refuses a campaigns path inside the repo checkout (test) |
| T0.2 | SQLite storage with migrations | `dmsuite/storage/`, Alembic config | `alembic upgrade head` builds an empty database; WAL mode is on; one writer task serialises writes (a test hammers it with concurrent writes) |
| T0.3 | Accounts | `dmsuite/server/auth.py`, `storage/models.py` | Register through an invite only, log in, log out; passwords bcrypt-hashed; the JWT secret is created once and stored; login rate-limited; tests for each, including wrong password and an expired token |
| T0.4 | Campaigns, membership and roles | `storage/models.py`, `server/routes/campaigns.py` | A DM creates a campaign from a folder with `campaign.yaml`; invite links give player, co-DM or spectator; role checks on every route (a property test runs every route with every role) |
| T0.5 | Demo campaign | `software/dmsuite/demo_campaign/` | An invented, generic campaign with three codex entries, one map from an existing mapgen recipe, two characters; loads cleanly; nothing in it names any canon |
| T0.6 | Privacy guard | `software/tests/test_no_private_canon.py` | The scan fails if a tracked file carries the private campaign marker or sits under a configured campaigns path; tested with a temporary fake pack |
| T0.7 | WebSocket, event log and resync | `dmsuite/table/events.py`, `server/ws.py` | Events get sequence numbers and are stored; a client that reconnects with its last number receives exactly the missed events (property test over random disconnect points); per-viewer projection with a test that DM-only events never reach a player |
| T0.8 | Dice notation | `dmsuite/rules5e/dice.py` | Parses and rolls `NdS`, `kh`/`kl`, `dh`/`dl`, `r<N`, `!` (explode), `adv`/`dis`, arithmetic; seeded rolls are reproducible; a property test checks the result bounds for random expressions; a parse error returns a clear message |
| T0.9 | Chat and rolls | `server/ws.py`, `table/chat.py` | Messages and roll results persist in the event log; whispers to the DM; DM secret rolls are visible only to the DM |
| T0.10 | Frontend scaffold | `software/dmsuite/web/` (Svelte, TypeScript, Vite) | `npm run build` writes into `server/static/`; the app shell has login, campaign list, campaign page with chat and a dice box; `npm run check` (svelte-check, tsc) passes |
| T0.11 | `verify` skill and e2e | `.claude/skills/verify-dmsuite/`, `software/tests/dmsuite/e2e/` | One command builds the frontend, starts the server on a temporary database with the demo campaign, and Playwright drives a DM and two players: log in, join, chat, roll, restart the server, reconnect, see the same history. Playwright is required, not skipped |
| T0.12 | Local gate script and run notes | `software/dmsuite/check.sh`, `software/dmsuite/README.md` | One script runs pytest for dmsuite, the frontend checks and the e2e flow; the README covers running at home and exposing it through a Cloudflare Tunnel |

Order: T0.1, T0.2, T0.3, T0.4 and T0.6 first; T0.5, T0.7 and T0.8 in parallel; then T0.9, T0.10,
T0.11 and T0.12. Phase 0 is done when T0.11's flow passes on the commit being merged, and the log
entry says what was run and seen.

## Status (2026-12-15)

All twelve Phase 0 tasks are done. `python -m dmsuite check` passes: svelte-check (0 errors, 0 warnings),
the frontend build, 137 pytest tests (including property tests for the event projection, resync and dice
bounds), and the browser flow, which passed on four consecutive runs.

# TASKS: DM suite, Phase 1 (prepare)

From `docs/DESIGN_dm_suite.md` §4. Phase 1 lands as four PRs, each reviewed and merged on its own:
compendium (T1.1–T1.4), characters (T1.5–T1.8), codex (T1.9–T1.12), and the encounter builder with the
phase exit (T1.13–T1.14).

| # | Task | Done when |
|---|---|---|
| T1.1 | SRD 5.1 data, pinned | A fetch tool downloads the 24 SRD 5.1 (2014) JSON files from `5e-bits/5e-srd-api` at a pinned commit into `software/dmsuite/compendium/srd51/`, recording each file's SHA-256 in `SOURCE.md` with the CC BY 4.0 attribution. A test checks every file against its recorded hash |
| T1.2 | Compendium index and search | Entries load into a `compendium_entry` table with SQLite FTS5. `GET /api/compendium` searches with kind and field filters (monster CR and type, spell level, school and class, item category and rarity). `GET /api/compendium/{kind}/{slug}` returns one entry. Tests cover search ranking, filters, unknown slugs, and a pack entry shadowing an SRD one |
| T1.3 | Private packs | `packs/*.yaml` in a campaign folder add entries for that campaign only, in the same shape as SRD entries, with schema validation and clear errors. A homebrew editor route writes them back. Tests show a pack entry is invisible to other campaigns |
| T1.4 | Stat blocks and spell cards in the browser | Compendium search page, a monster stat block, a spell card and an item card, all rendered from the JSON with no `{@html}`. Roll buttons on attacks and damage send rolls to the table. The browser flow searches for a goblin, opens its stat block and rolls its scimitar attack |
| T1.5 | rules5e core | Ability modifiers, proficiency by level, skills and saves, AC from armour and shields, attack and damage bonuses, spell save DC and attack bonus, single-class and multiclass slot tables, hit dice, rests, conditions and exhaustion effects. Property tests where inputs vary |
| T1.6 | Character schema and API | A versioned 2014 sheet schema; create, edit, delete; the player owns their sheet, GMs see all; derived numbers are computed by the server, never trusted from the client |
| T1.7 | Character sheet in the browser | Every derived number shown, roll buttons for checks, saves, attacks and spells; HP, temp HP, death saves, slots, hit dice, resources, inventory and currency |
| T1.8 | Level-up helper | SRD classes and private-pack subclasses: HP, features, slots and proficiency at each level |
| T1.9 | Codex index over the setting book | Reads the book's Markdown in place (D-S12): front matter, headings as entries (`path#anchor`), `[[links]]`, backlinks, FTS search, and change detection that reports broken links |
| T1.10 | Secrets and reveals | `:::secret` blocks; reveal per entry and per block, stored as live state; the server projects entries per viewer, so players never receive unrevealed text |
| T1.11 | Codex in the browser | Entry view with backlinks, search, the DM's reveal controls, and the player view |
| T1.12 | Quests, handouts, calendar | Quests and clues by front matter status; image handouts revealed to the table; a campaign calendar and a timeline of dated entries |
| T1.13 | Encounter builder | Pick monsters, see XP against party size and level, save the encounter into the pack folder for a session plan |
| T1.14 | Phase 1 exit in the browser flow | The demo campaign's DM writes an NPC, a place and an encounter that link, reveals part of the NPC, and a player sees only that part |

## Phase 1 status (2026-12-15)

All fourteen Phase 1 tasks are done, in five reviewed PRs into `feat/lean-facets`:
- #44: compendium, T1.1–T1.4
- #45: characters, T1.5–T1.8
- #46: codex, T1.9–T1.11
- #47: encounters and the phase exit, T1.13–T1.14
- quests, handouts and calendar, T1.12, on `feat/dmsuite-p1-quests`

Every slice was reviewed by an independent agent and every finding fixed. The browser flow covers the
exit scenario.

# TASKS: DM suite, Phase 2 (the table)

From `docs/DESIGN_dm_suite.md` §4 and the Phase 2 decisions P2-D1 to P2-D5 in `docs/DECISIONS.md`. Four
PRs, each reviewed and merged on its own: scenes (T2.1–T2.4), tokens (T2.5–T2.8), initiative and roll
cards (T2.9–T2.11), fog, handouts and the exit (T2.12–T2.14).

| # | Task | Done when |
|---|---|---|
| T2.1 | Assets | Images are stored by SHA-256 under the data folder, never in the repo or the campaign folder. Uploads are checked and re-encoded with Pillow (PNG, JPEG or WebP in; at most 20 MB and 8192 px a side). `GET /api/campaigns/{cid}/assets/{hash}` serves one with an immutable cache header, only to members who may see it (GMs always; players only the map of a scene they're shown, and token art on it) |
| T2.2 | Scenes | A `scene` table (name, map asset, size in pixels, grid pixels, columns and rows, walls and portals and lights kept for Phase 3, drawings, fog). GMs import a scene from the campaign folder's `.dd2vtt` files (the image is inside) or a PNG with a grid size, list, rename and delete scenes. The map library lists importable files under `maps/`. Tests cover a mapgen `.dd2vtt`, a bad file, a path out of the folder, and roles |
| T2.3 | Active scene | Campaign table state holds the scene shown to everyone and per-player overrides. Changes are events (`scene.changed` to all, or to one player and the GMs). `GET /api/campaigns/{cid}/table` returns what this viewer sees: their scene and nothing about scenes they aren't shown |
| T2.4 | Map view | A Table tab draws the scene in SVG: map image, grid, pan and zoom. GMs get a scene list with Activate, and Show to one player. The browser flow imports the demo map, activates it, and both players see it |
| T2.5 | Tokens | A `token` table: kind (pc, npc, monster, marker), name, link to a character or a compendium monster, position in squares, size, layer (`token` or `gm`), hidden flag, HP, temp HP, max HP, AC, conditions, art asset, controllers. GMs add tokens from characters, compendium monsters (HP, AC and size from the stat block) and as plain markers. Server projection for players drops hidden and GM-layer tokens, and shows monster and NPC health only as `unhurt`, `hurt`, `bloodied` or `down`. A property test checks no player message carries a hidden token's id or a monster's HP |
| T2.6 | Moving tokens | WebSocket commands to move, update and remove. GMs move any token; players move tokens they control (their character's PC token, or a token naming them as a controller). Moves stay on the map. Snap to grid by default, with Alt to move freely. A move is one event when the token is dropped |
| T2.7 | Ruler, pings and drawings | A ruler measuring in feet with the 5e diagonal rule from `campaign.yaml` (`diagonals: five` by default, or `alternating` for 5-10-5). Pings are broadcast but not stored. Freehand drawings are stored on the scene, on the table layer or the GM layer; their authors and GMs erase them |
| T2.8 | Token panel | HP bar, temp HP, conditions as badges, a damage and healing box, and an Open sheet or Open stat block link. Players see their own PC's numbers and a health word for monsters |
| T2.9 | Initiative | Table state holds the tracker: combatants (token or name), initiative, Dex for ties, a stored tiebreak, the round, and whose turn it is. GMs add combatants, roll for monsters (d20 + Dex mod from the stat block), and start, advance, go back and end combat. Players roll for their own PCs. Delay moves a combatant after the current one. Hidden tokens' entries are GM-only. The current turn's token is highlighted on the map |
| T2.10 | Initiative in the browser | A tracker panel beside the map, with the round, turn order, and Next turn for the GM and for the player whose turn it is |
| T2.11 | Roll cards | A roll may carry a card: `attack` (with natural 20 and natural 1 marked), `damage`, `save`, `check`, the source, and an optional target. The chat log draws cards. Sheet and stat block roll buttons send cards |
| T2.12 | Manual fog | A scene's fog is a revealed area (shapely polygons, in squares). GMs reveal and hide rectangles and turn fog on or off. Players get the revealed area, and tokens outside it are dropped from their projection. The map art under fog is still sent whole (P2-D3) |
| T2.13 | Shown handouts | A GM shows a revealed codex handout to the table, which opens for everyone as a pop-up. Unrevealed handouts can't be shown (409) |
| T2.14 | Phase 2 exit in the browser flow | DM and two players: import and activate the demo map, add two PC tokens and two goblins (one hidden), roll initiative, run two rounds with moves, attacks as cards and damage, reveal the hidden goblin, bring it to 0 HP, and end combat. Players never see the hidden goblin before it's revealed, or any goblin's HP number |

## Phase 2 status (2026-12-16)

All fourteen Phase 2 tasks are done, in five reviewed PRs into `feat/lean-facets`: scenes (#49), tokens
(#50), initiative and roll cards (#51), fog and handouts (#52), and the exit flow (#53).

# TASKS: DM suite, Phase 3 (vision and combat help)

From `docs/DESIGN_dm_suite.md` §4 and the Phase 3 decisions P3-D1 to P3-D9 in `docs/DECISIONS.md`. Five
PRs, each reviewed and merged on its own: vision on the server (T3.1–T3.6), vision in the browser
(T3.7–T3.9), attacks, damage and areas (T3.10–T3.13), conditions, death saves and concentration
(T3.14–T3.16), and the performance check with the exit (T3.17–T3.18).

Geometry is in squares throughout, as in the `.dd2vtt` and the manual fog.

| # | Task | Done when |
|---|---|---|
| T3.1 | Wall model | `table/walls.py` turns a scene's stored walls into segments with a kind (`wall`, `door`, `window`) and, for doors, `closed`, `locked` and `secret` flags. Walls and closed doors block sight and movement, open doors block neither, and windows block movement only. Each scene stores a `walls_rev` that changes on every edit. Tests cover a mapgen `.dd2vtt`, the flags, and a scene with no walls |
| T3.2 | Line of sight | `visibility(origin, segments, bounds, radius=None)` returns the polygon seen from a point (an angular sweep over segment endpoints, in shapely). A differential test compares it with a brute-force ray cast on random wall layouts; property tests check the origin is inside, the result stays in bounds, and no wall is crossed. Results are cached by origin, `walls_rev` and door state |
| T3.3 | Light and vision | A scene has ambient light (`bright`, `dim` or `dark`) and lights with bright and dim radii, each blocked by walls. A token has vision settings: darkvision range (from the stat block's senses or the PC's race, or set by the GM) and a carried light (none, torch, lantern, light cantrip or custom radii). A token sees the part of its sight polygon that is lit, plus darkness within its darkvision; a blinded token sees nothing. Unit tests for each case |
| T3.4 | Per-player vision and memory | A scene has a vision mode: `manual` (Phase 2 fog) or `dynamic`. In dynamic mode a player sees the union of what their tokens see, plus any area the GM revealed by hand, and players' projections keep only tokens in that area (P3-D1). Explored areas are stored per player and scene (migration), updated on the write path when tokens move or doors change, and cleared by the GM. Players get their vision and explored polygons from `GET /table`. The leak property test is extended: with random walls, tokens and doors, no player's state or events carry a token outside their vision |
| T3.5 | Doors and wall editing | GMs add, move and delete wall segments, doors, windows and lights (`POST /scenes/{sid}/walls` with a list of edits), and set door flags. Anyone may open or close a door their token can see and stands within 5 ft of; locked doors only by GMs. Secret doors look like walls to players until a GM reveals them. Events go to GMs with a players' notice. Tests for each role and flag |
| T3.6 | Movement through walls | A player's move is refused (422) if no grid path within the move's length plus 50% leads there without crossing a wall, a window or a closed door (P3-D4). GMs move freely. Tests with a corridor corner, a closed and an open door, and a window |
| T3.7 | Vision in the map view | Players' fog is drawn from their vision and explored polygons: unexplored black, explored dimmed with no tokens, visible clear. Doors show as handles players can click to open or close. GMs see everything, can switch on "view as" a player, and see walls, doors and lights outlined |
| T3.8 | Wall and light editor | A GM tool draws walls, doors and windows (click points, double-click to end), drags endpoints, deletes, toggles door flags, and places lights. Works on a PNG scene with no `.dd2vtt` |
| T3.9 | Token vision panel | The token panel shows and edits vision settings and carried light. The browser flow: a player's token in a dark corridor sees only its torch's radius, a closed door hides the room behind it, and opening it shows the goblin inside |
| T3.10 | Attacks against a target | A roll card's target is a token id that the roller can see, checked by the server, which closes the Phase 2 note that targets were only labels. The server marks an attack card `hit` or `miss` against the target's AC (a natural 20 always hits and crits, a natural 1 always misses). Everyone sees hit or miss, and only GMs see the AC. Tests for each case and for a target the roller can't see |
| T3.11 | Damage types and resistances | Damage rolls carry a type. The sheet gains resistances, immunities and vulnerabilities, and monsters read theirs from the stat block. An Apply button on a damage card applies it to its target, halving, ignoring or doubling as needed and taking temporary HP first. GMs apply to anything, and a player applies only to their own PC. Tests over every damage type and combination |
| T3.12 | Area templates | Cone, sphere, cube and line templates, placed on the map by GMs and players, stored on the scene and shown to everyone who can see them. A template picks the tokens with a covered square centre and a clear line from its origin (P3-D8). Tests per shape against hand-checked square sets, and a wall that shelters a token |
| T3.13 | Group saves | A GM rolls a save (ability and DC) for a set of tokens, picked by hand or from a template. Monsters roll on the server from their stat block, and each PC's player gets a prompt with a Roll button (the GM can roll for them). One save card collects the results, and damage applies in full or by half on a success. Players see outcomes for the tokens they can see, not monsters' bonuses (P3-D9) |
| T3.14 | Condition durations | A condition on a token can last N rounds, until the start or end of a named combatant's next turn, or until a save at the end of each turn. The initiative tracker removes expired conditions and prompts for save-ends saves as turns advance. Tests with turn order changes, delays and removed combatants |
| T3.15 | Death saves | A PC at 0 HP gets a death save prompt at the start of its turn, and the result goes to the sheet: a natural 20 brings them back with 1 HP, a natural 1 counts two failures, damage at 0 HP adds a failure (two on a critical), and massive damage kills outright. Three successes stabilise, three failures kill. Healing clears the count. Tests for each rule |
| T3.16 | Concentration | A token or sheet can concentrate on one named spell. Damage prompts a CON save at DC 10 or half the damage, whichever is higher (monsters roll on the server). A failed save, incapacitation or a new concentration spell ends it, with an event. Tests for each |
| T3.17 | Performance check | A scripted check: a 140x100 ft scene with mapgen-like walls, 30 tokens and six simulated players. Each move's server time, the events and fetches it causes, and the bytes sent are recorded in the log. Target: a move settles for every player within 250 ms on the home server. If SVG drawing is the bottleneck, P2-D1 is revisited |
| T3.18 | Phase 3 exit in the browser flow | The demo campaign gains a small invented dungeon from a mapgen recipe, with doors and dark rooms. DM and two players (one with darkvision, one with a torch) explore it with dynamic vision. Each sees only what their character can, a closed door hides a room until opened, explored areas stay dim, and a fight there uses targeted attacks, a template with a group save, and a concentration check |

Order: T3.1 and T3.2 first, then T3.3–T3.6; the browser tasks after their server tasks. T3.10–T3.16 don't
depend on vision except T3.12's walls, so they can start once T3.2 is in.

## Phase 3 progress

- T3.1–T3.6 (vision on the server) merged as #54, after review V1–V11.
- T3.7–T3.9 (vision in the browser) merged as #55, after review U1–U11.
- T3.10–T3.13 (attacks, damage, templates, group saves) merged as #56, after review C1–C17.
- T3.14–T3.16 (condition timers, death saves, concentration) merged as #57, after review D1–D12.
- T3.17 (performance check): `python -m dmsuite perf`; a move or a door settles in a median of 265 to 360 ms and a p95 of 380 to 490 ms, down from about 1000 to 1300 (p95). The 250 ms target isn't met yet. Results in the log.
- T3.18 (Phase 3 exit): the demo campaign's Old Cellar, played in the browser flow. Phase 3 is complete; Phase 4 (running sessions) needs its task list.

# TASKS: DM suite, Phase 4 (running sessions)

From `docs/DESIGN_dm_suite.md` §4 and the Phase 4 decisions P4-D1 to P4-D9 in `docs/DECISIONS.md`. Four
PRs, each reviewed and merged on its own: sessions and plans (T4.1–T4.3), the DM screen (T4.4–T4.7),
rests, loot and XP (T4.8–T4.10), and the session record with the exit (T4.11–T4.14).

What earlier phases built and this one reuses: the calendar and `time.advanced` (T1.12), saved encounters
in the pack folder (T1.13), `rules5e.core.long_rest`, sheet resources with a `reset` of short or long,
secret rolls in chat, and the event log with its audiences.

| # | Task | Done when |
|---|---|---|
| T4.1 | Sessions | A `session` table (migration 0010): campaign, number, title, status (`planned`, `running`, `ended`), started and ended times, the plan's path, and the in-world date at start and end. Events gain a nullable `session_id`, set while a session runs. GMs create, start and end sessions; one runs at a time per campaign (409 otherwise). `session.started` and `session.ended` go to everyone. Tests for the roles, the one-at-a-time rule, event tagging, and a server restart mid-session (P4-D1) |
| T4.2 | Session plans | A plan is `sessions/<n>.md` in the pack folder (the file name gives the number), with front matter: `title`, `scenes` (scene names), `encounters` (slugs), `links` (codex `[[...]]`), and a body whose `- [ ]` lines are the checklist. `GET/PUT /sessions/{n}/plan` reads and writes it atomically, GM only. Checklist ticks are live state, keyed by the line's text, so editing the file doesn't lose them. The response resolves every reference and lists the ones that don't resolve (a renamed scene, a missing encounter, a broken link) instead of dropping them. Tests for each kind of reference, a missing plan, a path out of the folder, and players getting 403 (P4-D2) |
| T4.3 | Plan page in the browser | A Sessions tab lists sessions with status. The plan page shows the checklist with ticks, the scenes with Activate buttons, the encounters with their XP rating and an Add to table button (tokens for each monster on the active scene), NPC quick references (each linked codex entry's first paragraph, front matter fields, and its secrets, GM only), and the notes. Start and End session buttons. The browser flow opens the demo plan, ticks an item, activates its scene and starts the session |
| T4.4 | Rules quick reference | `GET /api/rules` lists the SRD rule sections already bundled (`5e-SRD-Rules.json`) and conditions, searchable by name and text, rendered with the codex's Markdown renderer (no `{@html}` of raw input). Everyone may read it, since it's SRD text. Tests for search, an unknown section, and the attribution line |
| T4.5 | Roll tables | `table/rolltables.py` reads tables from three places (P4-D3): YAML files under the pack folder's `tables/` (weighted entries, a die such as `d8` or `d100`, or `pick` for a uniform list such as names), Markdown tables in the setting book whose first column is a die range (`01–05`, `6`), and the SRD rule sections' tables of that shape. An entry may hold dice (`[[2d6]]`) and a reference to another table (`{{table:names/dwarf}}`), resolved to a depth of 5. Rolls are made on the server. Rolling sends a chat card, secret to the GM unless they choose to show it. Tests: range parsing (gaps, overlaps, `00` as 100), weights, nested tables, a cycle, a die that doesn't cover the ranges, and a book table found in place. The demo campaign gains an invented names list and an invented weather table |
| T4.6 | DM screen in the browser | A DM screen panel beside the map, GM only, with tabs for rules, tables (search, roll, show to the table), names (one click per list), and today's date and weather. Players get a Rules tab of their own. The browser flow rolls a demo table secretly and a player doesn't see it |
| T4.7 | Time of day and weather | The calendar keeps minutes as well as days (`advance` takes `minutes`, `hours` or `days`, and the date stays valid across midnight and year ends). The current weather is live state set by the GM, by hand or from a table chosen in `campaign.yaml` (`weather_table:`), and shown to everyone with the date. Changes are `time.advanced` and `weather.changed` events. Tests across midnight, month and year ends, a calendar with odd month lengths, and a missing weather table (P4-D4) |
| T4.8 | Rests | A GM calls a short or long rest for chosen PCs (P4-D5). A long rest applies the 2014 rules through `rules5e.core.long_rest`: full HP, half the total hit dice back (at least one), all slots and pact slots, long and short resources, death saves cleared, exhaustion down one, temp HP gone. A short rest restores pact slots and short resources, and each player gets a prompt to spend hit dice one at a time, rolled on the server with the CON modifier (at least 0 HP regained per die). The rest advances time (1 hour or 8 hours) and ends any running combat for those PCs. Tests for each rule, a PC at 0 HP (a long rest needs at least 1 HP to benefit), a PC with no hit dice left, and players calling a rest (403) |
| T4.9 | Loot | A GM builds a loot parcel (coins, compendium or pack items, free-text items) by hand, from a saved encounter's notes, or by rolling a loot table, and awards it: coins split evenly among chosen PCs with the remainder shown to the GM to place, items to one PC's inventory. A random magic item by rarity draws from the SRD and pack magic items. `loot.awarded` goes to everyone with what each PC got. Tests for the split, the remainder, an item to a PC not in the campaign, and quantities (P4-D6) |
| T4.10 | XP and milestones | `campaign.yaml` sets `advancement: milestone` (the default, which the owner's table uses) or `xp`. With XP, the sheet gains an `xp` field, a GM awards XP to chosen PCs by hand or from an encounter's monster XP split among them, and the level-up helper offers a level when the 2014 threshold is reached. With milestones, a GM grants a level to chosen PCs. Both are events for the journal. Tests for the thresholds at every level, a split with a remainder, multiclass total level, and the mode switch (P4-D7) |
| T4.11 | Session timeline | `GET /sessions/{n}/timeline` turns the session's events into readable lines (moves collapsed, rolls with results, reveals, rests, loot, XP, time and weather), filtered with the same audience rule as the live feed, so a player's timeline holds only what they received. Tests that a player's timeline has no GM-only or other player's whisper events, and that collapsed moves keep the last position (P4-D8) |
| T4.12 | Recap and journal | A GM writes a recap (Markdown, kept in the pack folder beside the plan as `sessions/<n>.recap.md`) and publishes it to players. Each player's journal for a session lists what was revealed to them (codex entries and blocks, handouts shown, quest changes), loot and XP their PCs got, time passed, the published recap, and their own notes, which only they and no GM can read (P4-D9). Tests for each part, an unpublished recap, and one player reading another's notes (403) |
| T4.13 | Session record in the browser | The session page gains Timeline, Recap and Journal views. GMs see the whole timeline and edit and publish the recap; players see their journal and write notes |
| T4.14 | Phase 4 exit in the browser flow | The DM opens the demo session plan, starts the session, activates its scene, adds its encounter, rolls a secret table and shows a second roll to the table, runs a short fight, awards loot and XP, calls a short rest where a player spends a hit die, advances time an hour, sets the weather, writes and publishes a recap, and ends the session. Each player's journal shows the loot, XP, reveal and recap, and nothing whispered to the other player or rolled in secret |

Order: T4.1 first, since events need a session to belong to. T4.4–T4.7 and T4.8–T4.10 don't depend on
each other and can follow in either order. T4.11–T4.13 need T4.1 and read the events the others write.

## Phase 4 progress

- T4.1–T4.3 (sessions and plans) merged after review S1–S13.
- T4.4–T4.7 (the DM screen: rules, roll tables, names, time and weather) merged after review R1–R11.
- T4.8–T4.10 (rests, loot, XP and milestones) merged as #63 after review P1–P14.
- T4.11–T4.14 (timeline, recap, journal and the exit) merged as #64 after review Q1–Q16. Phase 4 is
  complete.

# TASKS: DM suite, Phase 5 (pipeline and polish)

From `docs/DESIGN_dm_suite.md` §4 and the decisions P5-D1 to P5-D7. The owner asked for all of it
(2026-12-18). Five PRs, each reviewed and merged on its own: maps (T5.1–T5.4), audio (T5.5–T5.6),
backups and phones (T5.7–T5.8), performance (T5.9), and print with the exit (T5.10–T5.12).

| # | Task | Done when |
|---|---|---|
| T5.1 | Map renders as a job | `GET /map-recipes` (GM) lists the `*.map.yaml` recipes under `maps/` with their last outputs and whether the recipe changed since; `POST /map-recipes/render` queues a render, draft or full. One child process renders at a time with a time limit (10 minutes, set in config); the rest wait in order. `GET /map-renders` lists jobs with state (queued, running, done, failed), the error for a failure and the outputs for a success. `map.render` events go to the GM. Tests: a recipe renders and its `.dd2vtt` appears in the map library, a broken recipe reports mapgen's error, a path out of `maps/` or not ending in `.map.yaml` is refused, a second render of the same recipe while one is queued is refused (409), a render past the time limit is killed and reported, and players get 403 (P5-D1) |
| T5.2 | Map library in the browser | The GM's map library lists recipes and map files together with a thumbnail of each rendered map (`GET /map-library/thumb?path=`, a small PNG cached by the file's hash), whether it's imported, and Render and Import buttons. A running render shows its state and a failed one its error. Tests for the thumbnail (cached, a path out of the folder refused) |
| T5.3 | Universal VTT export | `GET /scenes/{sid}/export.dd2vtt` (GM) writes the scene's image, walls, doors with their current state and lights in Universal VTT. Tests: exporting an imported mapgen map and importing the export again gives the same walls, doors and lights; the export passes mapgen's Foundry importer conformance test; a scene from a plain image exports with no walls; players get 403 (P5-D2) |
| T5.4 | Export in the browser | The scene panel gains an Export button that downloads the file. The browser flow renders the demo recipe, imports it, and exports it |
| T5.5 | Audio library and playlists | Tracks are files under `audio/` (P5-D3). `GET /audio` (GM) lists them with their sizes; browsers report a track's length when it loads, and the server moves the playlist on from those. A scene has a playlist (migration 0011) the GM edits. Playback state is live (`PUT /audio/state`: play a playlist from a track, pause, resume, next, stop, loop, shuffle), sent to everyone as `audio.changed` with the track's hash and start time and no file name. `GET /audio/track/{hash}` serves a track to a player only while it's playing in their campaign. Tests: a player never sees a file name, a player can't fetch a track that isn't playing, a file outside `audio/` or of another type is refused, and a track hash from another campaign is refused |
| T5.6 | Audio in the browser | The GM gets an audio panel (library, the active scene's playlist, play controls). Each browser plays the current track from its start time, with a one-time Enable sound button, and its own volume and mute that persist on that device. The browser flow plays a demo track and a player's page reports it playing at the right position |
| T5.7 | Backup and restore | `python -m dmsuite backup [--no-packs] [--out DIR]` and `python -m dmsuite restore ARCHIVE [--force]` as P5-D4 sets out, and a daily backup in the server keeping the last N (config, off by default). Tests: a backup taken during writes restores to a database that opens and has every committed row, a changed file in the archive is refused, restore refuses while the database is locked by a server, `--force` moves the old folder aside, a backup folder inside the repo is refused, and rotation keeps N |
| T5.8 | Sheets on a phone | The player's views fit a 375 px wide screen as P5-D6 sets out. A browser flow at a phone viewport opens the sheet, rolls a check, sends chat and reads the journal, and checks that no element is wider than the screen and that buttons are at least 40 px tall |
| T5.9 | Performance pass | Profile `python -m dmsuite perf` and change what the profile points at. Done when the median and p95 for a move settling for six players are both at or under 250 ms, with the results in the log, or after three rounds with the numbers and options taken to the owner (P5-D5) |
| T5.10 | Print view | A print page renders chosen codex entries with the codex renderer and print CSS: one entry or a category, GM version (secret blocks marked) or a players' handout (what players see in the codex; reveals are campaign-wide, so one handout serves every player). `python -m dmsuite print` saves it as PDF through Playwright, or says to print from the browser when Playwright isn't installed. Tests: a handout has no block or entry the player hasn't been shown, the GM version marks every secret, and a player can't ask for the GM version (P5-D7) |
| T5.11 | Print in the browser | A Print button on a codex entry and on a category, with the version to choose. The browser flow prints a handout and checks its text |
| T5.12 | Phase 5 exit in the browser flow | The DM renders the demo recipe from the app, imports it, sets its playlist and plays a track, prints a handout for one player, exports the scene and takes a backup. A player on a phone viewport hears the track, reads the handout and rolls from their sheet. The backup restores into an empty folder and the server starts on it with the campaign intact |

Order: T5.1 before T5.2, T5.3 before T5.4, T5.5 before T5.6. The PRs don't depend on each other, except
that T5.12 needs all of them.

## Phase 5 progress

- T5.1–T5.4 (map renders, the library, Universal VTT export) merged as #65 after review M1–M15.
- T5.5–T5.6 (audio) merged as #66 after review A1–A19.
- T5.7–T5.8 (backup and restore, phone-sized player views) merged as #67 after review B1–B16.
- T5.10–T5.11 (print) merged as #69 after review P1–P7. #68 fixed two races behind a flaky Phase 4 flow.
- T5.9 (performance) merged as #70 after review T1–T7. Median ~250 ms, p95 306–333 ms: over target after
  three rounds; the owner accepted it (P5-D5, 2026-12-18).
- T5.12 (the Phase 5 exit flow) on `feat/dmsuite-p5-exit`. With it, Phase 5 is complete.

# TASKS: DM suite, Phase 6 (the table's real tool)

From `docs/DESIGN_dm_suite.md` §4 Phase 6 and decisions P6-D1 to P6-D6. Each slice is one PR with a
review. Slices after 6.1 get their task rows when they start.

## 6.1 Fixes

| # | Task | Done when |
|---|---|---|
| T6.1 | Encounter loot survives the editor | A PUT without `loot` keeps the saved loot (test), and the editor shows the loot lines and saves edits to them (browser flow) |
| T6.2 | Readable errors | A request the server can't validate answers with a `detail` string naming the field and the problem, not a list; the browser shows it. Tests for a missing field, a wrong type and a nested field |
| T6.3 | Connection loss is visible | When the table's socket drops after it was open, a banner says the connection was lost and that it's reconnecting, and goes when it's back. The restart flow checks both |
| T6.4 | Sidebar buttons keep their size | The DM's add-token buttons and scene names don't shrink below their text. The flow checks each add-token button is at least 40 px wide |
| T6.5 | Typing an initiative number | P6-D6: the GM sets any entry, a player a blank entry for their own token once (tests for each role, a second try refused, and a player refused for someone else's); the tracker turns the number into a field to edit. Browser flow |
| T6.6 | Advantage and disadvantage on every roll | P6-D3: `mode` on the roll command (tests: a d20 check, an attack, cancelling, a roll with two d20s refused, a damage roll refused); the switch in the browser applies to the sheet, stat blocks and the dice box, then resets. Browser flow |
| T6.7 | Critical damage | P6-D4: `crit` on a damage card doubles the dice (tests: `1d8+3`, `2d6+1d4+2`, a flat number, a property test that a crit's minimum is twice the dice count plus the modifiers); an attack card carries its damage; a stat block's attack sends it; the log shows a Damage button under such an attack for its roller and the GM, rolled as a crit after a natural 20. Browser flow |

## 6.1 progress
- T6.1–T6.7 merged as #73 after review F1–F12.

## 6.2 Look and layout

From the UX audit's "lantern and ink" direction (P6-D7). Two PRs: 6.2a (T6.8–T6.11) and 6.2b (T6.12–T6.15).

| # | Task | Done when |
|---|---|---|
| T6.8 | Design tokens and components | `app.css` holds the palette, type scale, spacing and radii as variables, and button (primary, secondary, quiet, danger), tab, tool toggle, chip, input, textarea and focus-visible styles. Components drop their own copies of `.small` and `.tag`. A test reads the variables from `app.css` and checks the contrast of each text and control pair against WCAG (4.5:1 for text, 3:1 for control borders and focus) |
| T6.9 | One primary per area, labelled fields | Tabs are tabs (`role="tab"`, an underline when selected), tools are toggles (`aria-pressed`), and each panel has at most one gold primary. Fields that had only a placeholder get a label (visible or `aria-label`). A browser check finds no input, select or textarea without an accessible name on the DM's and a player's table, sheet and encounter screens |
| T6.10 | The table at full width | On the Table tab the page uses the full width. The map fills the height left by the header, the DM's tools sit in a rail that folds, and initiative (with HP, AC and conditions for the GM), the log and the dice sit in a right rail. Rules, tables, names, weather, audio and invites move to a Screen drawer. At 1440×900 the browser flow finds the map, the current initiative row, the last log line and the dice box all on screen during combat, with no page scroll |
| T6.11 | Roll toast and turn banner | Every roll a user makes shows a toast with its total, label and breakdown on whatever tab they're on, with a natural 20 or 1 marked in words. When a player's character comes up in initiative, a banner says it's their turn, and the page title changes until the turn passes. Browser flow on a phone and a desktop |
| T6.12 | Dialogs and confirms | The handout is a native `<dialog>` that Escape and a backdrop click close, shows the handout's text with the picture, and holds focus. End combat, delete scene, clear drawings, forget explored, remove token, grant a level and long rest use an in-app confirm. Browser flow |
| T6.13 | Signals that aren't colour alone | Token health, hit and miss, crits, hidden tokens and GM-only log lines each carry a word, icon or pattern as well as a colour. The log shows character names for players with one character |
| T6.14 | Phone layout | Below 600 px, tabs become a bottom bar, the map comes first on the Table tab and fits its own shape, and the DM's rail is a drawer. The phone flows check no horizontal overflow and that the map, the roll toast and the turn banner are visible |
| T6.15 | Header, campaign list, empty states, small fixes | A brand mark and breadcrumb in the header, campaign cards, first-run guidance on an empty table, "No matches" in the compendium, codex links without slugs or ids, themed textareas. Before-and-after screenshots in the log |

- T6.8–T6.11 merged as #74 after review L1–L15.
- T6.12–T6.15 merged as #75 after review P1–P10. Undo for damage and heal was left: it needs server support, since damage also rolls concentration, counts death saves and changes PC sheets.

## 6.5 A live sheet

The owner ruled that the suite's sheet is the table's live sheet (P6-D1), so the sheet has to be played from as well as read. Under P6-D8, the server derives everything it can from the class, the level and the player's recorded choices. The player marks only what they decide. Two PRs: 6.5a (T6.16–T6.20) is the sheet in play with SRD classes, and 6.6 (T6.21–T6.25) lets private packs carry the same mechanics.

| # | Task | Done when |
|---|---|---|
| T6.16 | Spells known and prepared | A caster's sheet lists their spells by level, picked from the compendium (SRD and packs) and filtered to their class's list where the data names one. Prepared casters see the prepared count against their limit (level and modifier, by the class rule). Known casters see known against the class table. Cantrips count separately. The server refuses a prepared list over the limit and says why. Each spell opens its card |
| T6.17 | Casting from the sheet | Each prepared or known spell has Cast. Cast picks a slot level at or above the spell's, shows which are free, spends the slot (pact slots for warlock levels) and rolls the spell's attack or shows its DC through the existing spell card, as one roll card. A ritual spell can be cast as a ritual without a slot. With no free slot, Cast is disabled with the reason given. A concentration spell sets concentration through the existing route. Unit tests for spending, upcasting and pact slots; browser flow |
| T6.18 | Class resources | The server derives each SRD class resource's maximum from class and level: rage, ki, sorcery points, channel divinity, bardic inspiration (Cha), superiority dice, wild shape, action surge, second wind, lay on hands (pool), arcane recovery, divine sense (1 + Cha) and indomitable. It also derives the refill (short, long, or "long, and part on short"). They appear on the sheet with spend and restore buttons and a count. Spending is a server route that refuses below zero. Rests refill them by their rule. The player's own resources stay alongside, and the numbers come from bundled SRD data, tested per class at levels 1, 5, 11 and 20 |
| T6.19 | Features, attacks and equipment on the sheet | The sheet shows class and subclass features up to the character's level, with names and text from the compendium. It also shows the weapons as attack rows (to-hit, damage, versatile damage when the weapon has it) and the inventory with weight carried against capacity. A fighter made from the builder has its attacks listed: the audit's empty Attacks case gets a test. Long lists fold |
| T6.20 | Inspiration, attunement, conditions on rolls | Inspiration is a toggle the GM can grant and the player can spend, and spending it notes the log. Items can be attuned, at most three, and a fourth is refused with the reason. The sheet's roll buttons apply the character's condition effects: poisoned or frightened rolls get disadvantage through the existing roll mode, with a word on the button saying why. The defence selects fold into one "Resistances and immunities" line when empty (audit UX #18) |
| T6.21 | Pack mechanics schema | A pack's `class` and `subclass` entries can carry `features` (by level), `resources` (with max by level and refill), `asi_levels`, `subclass_level`, `saves`, `multiclass` prerequisites and, for subclasses, `spellcasting_type`. The schema is checked when the pack loads, with readable errors. The engine reads these exactly as it reads the bundled SRD data, so a pack class levels up with features, resources and ASIs. Tests use invented fixture content only |
| T6.22 | Subclass caster types and the artificer | Caster type can come from the subclass, so a third-caster subclass gets slots from its subclass level. A class whose pack entry says `half_round_up` gets slots that round up, with slots at level 1, both alone and in multiclass. Tests use invented fixtures named for their shape, not for book content |
| T6.23 | Feats and ability increases | A sheet records feats and ability increases taken at each ASI level. Level-up offers "increase abilities (+2, or +1 and +1)" or "a feat" from the compendium (SRD and packs), and checks prerequisites where the data has them. Increases apply to the derived scores with a cap of 20. A feat can carry simple mechanics in its pack data (ability increase, HP per level, initiative bonus, passive bonus), and the engine applies them. The audit's Tough-style and Alert-style cases are covered by fixture feats |
| T6.24 | Race and background mechanics | A race or subrace's ability bonuses, size, speed, darkvision, languages and traits apply to the derived sheet. A background's skills, tools and languages apply as proficiencies. The sheet gains tools and languages. Pack entries can carry the same keys. A sheet made before this keeps its scores, because existing sheets get a `base_abilities` migration that subtracts nothing |
| T6.25 | Level-up choices | Level-up records the choices the level asks for: subclass, ASI or feat, new spells known, and the class's named choices from data (fighting style, expertise, invocations, maneuvers, metamagic), as a list of `{feature, choice}`. The sheet shows them. Browser flow: a fighter levelled 1 to 4 picks a fighting style, an archetype and an increase |

- T6.16–T6.20 merged as #76 after review S1–S15.
- T6.21–T6.25 merged as #77 after review K1–K12 (LOG "Phase 6.6").

## 6.3 Monsters in combat

Running a monster's turn shouldn't mean searching the compendium and doing the arithmetic by hand. The server already judges PC attacks, applies damage with resistances, and runs group saves; this slice gives monsters the same path. Monster data comes from the SRD and private packs in the SRD shape (P6-D2), and anything a pack adds that the SRD lacks (lair actions) is read when present. Two PRs: 6.3a (T6.26–T6.28) and 6.3b (T6.29–T6.31).

| # | Task | Done when |
|---|---|---|
| T6.26 | Stat block from the token, aimed monster attacks | A monster token's panel opens its stat block (SRD or pack) for the GM, with the token's own HP and conditions. An attack button there asks for a target token (the selected one, or a pick) and sends a targeted attack card judged against the target's AC, with the damage type and a magical flag from the data, so Apply runs resistances. Multiattack, read from the data's structured `actions` where present, is one button that rolls each attack in turn against the chosen target. Players never see the monster's bonus or the target AC. Unit tests and a browser flow: a goblin attacks a PC, hits or misses by AC, and the damage applies with the PC's resistance |
| T6.27 | Action saves and their conditions | An action with a DC (breath, gaze, a spell-like effect) has a save button that opens the existing group save with the DC, ability, damage and half-on-success filled from the data. A group save can carry a condition to apply on a failure, and Apply adds it, honouring condition immunities. Per-target mode: monsters roll with advantage or disadvantage from their conditions, and Str and Dex saves auto-fail when paralyzed, stunned, unconscious or petrified. The GM can tick advantage for a target (Magic Resistance and the like). Condition immunities refuse a condition on any token with a readable reason |
| T6.28 | Recharge, uses, legendary actions and resistance | Recharge actions show their range, are marked spent when used, and roll to recharge at the start of the monster's turn, with a note in the GM's log. Per-day uses (including innate spells) have counters. Legendary actions show a per-round pool that refills at the start of the monster's turn, and each action shows its cost. When a monster with Legendary Resistance fails a save, the GM gets a "use Legendary Resistance" choice that turns it into a success and spends a use. Lair actions show when the pack data has them. Spellcasting traits link each spell to its card |
| T6.29 | Effects on the target | An attack card against a target applies the target's conditions: advantage when the target is prone (within 5 ft), restrained, blinded, paralyzed, stunned or unconscious; disadvantage against a prone target at range; a hit within 5 ft on a paralyzed or unconscious target is a crit. The card says why. Half and three-quarters cover can be set on the card (+2 or +5 to AC and Dex saves) |
| T6.30 | A monster at 0 HP, and stabilising | A monster that drops to 0 is marked dead (or knocked out when the attacker chose that), leaves the initiative after its turn ends, and its token is shown as fallen until the GM removes it. A dying PC can be stabilised from the sheet or token (a Medicine check at DC 10, or a GM button for spare the dying or a healer's kit), which sets stable and stops death saves |
| T6.31 | Spawning encounters | A saved encounter can be placed on the active scene as numbered tokens, near a point the GM clicks. HP is average by default or rolled per token, each roll shown to the GM. Monsters of one kind can share one initiative roll. A surprise toggle per side marks the surprised entries, and the tracker skips their first turn with a note |

- T6.26–T6.28 merged as #78 after review M1–M14. Open: a recharge attack used through its attack button isn't marked spent; lair actions aren't added to initiative; monster spell slots aren't counted.
- T6.29–T6.31 merged as #79 after review N1–N11, with M14. Open: lair actions at initiative 20; a recharge attack doesn't mark itself spent; surprise isn't rolled from Stealth against passive Perception.

## 6.4 Importers

The owner asked for their own books in play (P6-D2). The importers are public code that reads a book the owner supplies and writes a private pack into a campaign folder. The repo never holds book text, extracted data, or numbers from a non-SRD book. Tests run on invented stat blocks and entries set in the books' layout. The real books are only read on the owner's machine, and the results go only to private folders.

| # | Task | Done when |
|---|---|---|
| T6.32 | Import command and safety | `python -m dmsuite import <book.pdf or .txt> --kind monster|spell|item|feat|subclass|race|background --pack <name> --campaign <folder>` extracts the text (pdftotext when it's there, or a supplied text file), parses it, and writes `packs/<name>.yaml` in the campaign folder through the existing pack writer, with `audience: gm` by default. It refuses any output path inside the git repo. `--dry-run` prints counts and the first problems without writing. A report file (parsed, skipped with reasons, warnings) goes beside the pack and never into the repo. Re-running replaces the pack atomically. The written pack loads with no errors, and the schema runs on it |
| T6.33 | Monsters | The parser reads 2014-style stat blocks: name, size, type and alignment, AC and its source, HP and dice, speeds, the six scores, saves, skills, damage and condition lists, senses, languages, CR and XP, traits, actions, reactions and legendary actions. It produces the SRD JSON shape, including structured attacks (bonus, reach or range, damage dice and type), DCs with ability and success effect, recharge and per-day uses, multiattack where the text names its attacks, and spellcasting lists. Blocks split across columns or pages are joined. A differential test runs on SRD stat blocks set as text (from the bundled SRD data, CC BY): parsing them must give back the bundled numbers. Invented blocks cover the layouts the SRD lacks |
| T6.34 | Spells | Spell entries: level and school (or cantrip), casting time, range, components with materials, duration and concentration, ritual, classes where the book lists them, text, and "At Higher Levels". Damage dice and types, save ability and attack type are pulled from the text into the SRD shape where they're plain. The SRD differential applies as in T6.33 |
| T6.35 | Items, feats, subclasses, races and backgrounds | Magic items (type, rarity, attunement and who can attune, charges and recharge, text). Feats (prerequisite, text, and an ability increase where the text states one plainly). Subclasses (class, features by level, spell lists by level). Races, subraces and backgrounds into the 6.6 pack schema, with ability bonuses, speed, size, darkvision, languages, skills and tools where the text states them. Anything the parser can't turn into mechanics stays as text, and the report lists it |
| T6.36 | The owner's books, privately | The importers run on the owner's books on this machine, writing into a private campaign folder the owner names (or a private scratch campaign if none is named yet). A private coverage report in that folder gives counts per book and kind, the failures by reason, and a differential check of the books' SRD-overlap entries against the bundled SRD. The repo's LOG says only that the run happened and the overall pass rate, with no names or numbers from the books |

- T6.32–T6.36 merged as #80 after review I1–I5.

## 6.7 Maps and table extras

The last slice of Phase 6, from the VTT and platform audit: the gaps a home group meets every session that
the earlier slices left. Some of it was partly there already (`POST /assets`, the member endpoints, the
calendar's advance, the HP bar's pattern from T6.13); a row says so where it builds on that, and checks it
rather than rebuilding it.

| # | Task | Done when |
|---|---|---|
| T6.37 | Map and token art from the browser | The GM can upload a map (PNG, JPEG, WebP, `.dd2vtt` or `.uvtt`) from the Table tab and it becomes a scene, and can upload art for a token from its panel (or clear it). The browser refuses a file of the wrong type or over the size limit before sending it, and the server refuses the same with a readable `detail` naming the limit (tests: each type, too large, not an image, a player refused). Browser flow |
| T6.38 | Lining up the grid | `PATCH /scenes/{sid}` takes `grid` (8 to 1024 px, fractions allowed), `offset_x` and `offset_y` (0 up to one square) and `show_grid`. Changing the grid keeps walls, lights, drawings and revealed fog where they were on the picture, while tokens keep their squares; players get the new grid and the toggle (migration 0013). Export to Universal VTT still lines up. The map's grid form previews the change live before it's saved, and a toggle hides the grid lines per scene. Tests for each field, the transform, export and refusals; browser flow |
| T6.39 | Condition markers and a readable health bar | Each condition on a token shows its own lettered badge on the map (up to four, then "+n"), and the token's tooltip lists the conditions and, for those who may see numbers, its HP. The HP bar keeps the T6.13 pattern for bloodied, so it doesn't rest on red and green alone (verified, not rebuilt). What players get of a monster is unchanged: its conditions and a health word, never HP, AC or concentration (test). Browser flow |
| T6.40 | Members, passwords and reset links | The DM changes a member's role and removes a member from the Screen drawer, through the existing endpoints (tests for those are checked, not rewritten). Anyone can change their own password with the current one, which ends their other sessions. The DM can make a one-time reset link for a member of their own campaign: it expires after 48 hours, works once, is stored only as a hash, and a newer link replaces an older one. The DM never sees or sets the password. The link refuses admins and anyone who is also in a campaign this DM doesn't run (tests for each case); browser flow |
| T6.41 | The clock and timers | The DM advances the in-game clock by +1 min, +10 min, +1 h, +8 h, +1 day or a typed amount. Named timers ("Torch, 1 h") run on that clock, and may put a condition on a token for their length ("poisoned for 1 hour"). When time passes them, by hand or by a rest, they end: the condition comes off and the log says so, to the GM or to the table as the timer says. Tests for ticking, rests, conditions already gone, a clock moved back and refusals; browser flow |
| T6.42 | Secrets for one player | The GM can reveal a codex entry or one of its secrets to one chosen player, and show a handout to one player. Players can whisper to one other member in chat, and the GMs see whispers too. Leak tests over the socket, REST `/events` and backlog pages, and the codex routes (list, read, search, print, image, timeline) show another player gets nothing of them; browser flow |
| T6.43 | Saved rolls | A sheet holds saved rolls (name, dice, kind and damage type, such as "Sneak Attack 1d8+3d6 piercing") that roll as cards from the sheet, and every member has their own saved rolls beside the dice box. The server checks the dice and the type when they're saved (tests); browser flow |
| T6.44 | The 6.7 flow | `test_phase6_maps` uploads a map and token art, lines up the grid with the preview, shows condition markers, changes a role, makes a reset link that a player uses once, advances the clock past a timer, reveals a secret and shows a handout to one player, whispers, and rolls a saved roll, with screenshots looked at |

- T6.37–T6.44 merged as #81 after review G1–G15.

## 6.8 Combat loose ends

What 6.3a and 6.3b left open, and two gaps the table meets mid-fight. Lair actions come only from data that has
them: SRD 5.1 has no lair actions, so in practice that's a private pack's `lair_actions` (P6-D2), read in the
shapes `rules5e.monsters` already accepts. Recharge rolls at the turn start, per-day counters and the GM's
surprise toggle exist from 6.3a and 6.3b; the rows build on them and don't rebuild them.

| # | Task | Done when |
|---|---|---|
| T6.45 | Lair actions on initiative 20 | Adding a monster whose data has lair actions to the initiative (by token or by spawning) adds one lair entry for that kind of creature at count 20, which loses ties to every other 20. When the turn reaches it, the GM's tracker lists that creature's lair actions with a use button and the reminder that the same one can't be used two rounds running; the server refuses a second lair action in a round, and the one used last round when there's more than one to pick from. The GM can add a lair entry by hand for any monster token, with or without actions in its data. Players see a row named "Lair" and nothing of the creature, its actions or its use. A lair entry leaves with its creature. Unit tests for the order, ties, delay past it, the refusals and the players' view; browser flow |
| T6.46 | Recharge and uses from the attack button | An attack sent from a monster's stat block names its action, and the server spends it before rolling: a recharge action is marked spent (a spent one is refused with the reason), a counted one uses one. A save asked from an action already does this. At the start of the monster's turn each spent action rolls its d6, the result goes to the GM only, and a success marks it ready (checked, not rebuilt). The token panel shows each recharge action as spent or ready, and per-day counters, as the stat block does. Leak tests: players' copies of the attack and the turn's notes carry nothing of it, over the socket, REST `/events` and the backlog |
| T6.47 | Surprise from Stealth | Starting combat, the GM can name the side that's sneaking and pick a group or individual check. The server rolls each sneaker's Stealth (a PC's from the sheet, with its check mode and its armour's disadvantage; a monster's Stealth skill, or its Dex modifier) against each opposing creature's passive Perception (the sheet's, or the stat block's), and by SRD 5.1 a creature that notices no threat is surprised. With a group check the group hides from an observer when at least half its rolls reach that observer's passive Perception. The rolls replace the side toggles. The GM's log gets every roll and score; a surprised PC's player is told at the start, and players never see a monster's roll, Stealth, passive Perception or whether it's surprised. Leak tests over the socket, REST `/events` and the backlog; browser flow |
| T6.48 | Undo damage and healing | The GM, or the player who applied it to their own PC, can undo the last damage or healing applied to a token, including one applied from a damage card (which can then be applied again). The server restores HP, temporary HP, death saves, and the conditions and concentration the change caused (falling unconscious, a knock-out, concentration lost at 0), and drops a concentration save it asked for that hasn't been rolled. It keeps the last five changes per token, refuses an undo after any newer change to that token with the reason, and logs each undo (to the GMs for a monster). Tests for each kind of change, the refusals, who may undo, and that players learn nothing of a monster's history |
| T6.49 | The 6.8 flow | `test_phase6_combat_open` adds a lair creature to the initiative and uses a lair action on 20, spends a recharge attack from the stat block and sees it recharge at the turn start, starts a fight with the monsters sneaking and checks what the GM and a player see, and undoes damage applied from a card, with screenshots looked at |

- T6.45–T6.49 merged as #82 after review H1–H13.

## 6.9 Timers, packs and importer loose ends

Loose ends from the 6.4 and 6.7 reviews (`docs/REVIEW_dmsuite_p6_import.md`, `docs/REVIEW_dmsuite_p6_maps.md`
G11) and the owner's private import run. Tests use invented fixtures or SRD data only, and the private
re-run reports shares, never names or text from the books.

| # | Task | Done when |
|---|---|---|
| T6.55 | Calendar edits keep the clock and timers | Under P6-D12, editing `campaign.yaml`'s months (lengths, names, how many) or weekdays mid-campaign doesn't move a running timer's time left, and the clock keeps its date where the calendar still has it (a day the edited calendar lacks reads as the nearest day it has, and the GM is told). Timers made before the change keep working. Tests: lengths changed, a month removed, names and weekdays changed, a timer made before the upgrade, the clock moved back |
| T6.56 | Unknown pack keys warn | Loading a pack warns, without refusing anything, about keys it doesn't know: at the top level, on an entry, in an entry's `data` for its kind, and inside the nested shapes the schema knows (features, choices, resources, `prepares`, a race's bonus options). Known extension keys (`imported`, the importer's own keys) don't warn. The warnings show in the pack status (`GET /packs`), the homebrew editor's save reply and the import report. Every bundled SRD entry, the DESIGN example pack and the test packs load with none. Tests for each place and each level |
| T6.57 | Subclass sidebars and fragments | The subclass parser folds a sidebar or a short headed fragment into the subclass before it, or drops it with a report line, by structural signals only: a heading with no features of its own, features whose level lines name the subclass before or a class, features that start below the class's subclass level, a subclass cut short, levels that run backwards, and the heading's style against its group. Invented fixtures for each case; the existing subclass tests pass unchanged |
| T6.58 | Spells with no class | `import --kind spell` takes `--class-lists FILE`, a YAML the owner writes mapping a class name to spell names, and merges it into the spells' classes (a name that matches no spell in the book is a warning). The report lists every spell still without a class. Tests with invented spells, including a bad file refused before anything is written |
| T6.59 | Class lists the layout text loses | For a PDF, the spell import also reads `pdftotext -raw` and takes classes from its lists for spells the layout text left without one. Whether OCR (`pdfimages` and `tesseract`) is needed is checked on the owner's books; OCR is adopted only if it recovers lists the text layer lacks, and only when the tools are installed. Tests on invented raw text |
| T6.60 | The private re-run | The subclass packs, and the spell pack of the book whose lists the layout text lost, are imported again (`--replace` only for importer-made packs) and COVERAGE.md is updated. The LOG gives shares only |

- T6.55–T6.60 merged as #83 after review J1–J11.
- Review J (`docs/REVIEW_dmsuite_p6_loose_ends.md`) fixed on the same branch. T6.56's nested shapes are the
  ones listed; a race's `ability_bonuses` items, a feat's `prerequisites` and `ability_increase`, a spell's
  or monster's nested objects and a subclass's `spells_by_level` aren't checked for unknown keys (J8).

## 6.10 Monster and cleanup tail

What the 6.8 review left as pre-existing or out of scope (`docs/REVIEW_dmsuite_p6_combat_open.md` H7, H12 and
H13), and the monster spell slots 6.3a left uncounted. Surprise exemptions come from structured keys on class
features and feats (P6-D8), never from matching their text. Monster content in tests is SRD 5.1 or invented.

| # | Task | Done when |
|---|---|---|
| T6.61 | Creatures that can't be surprised | A class feature or a feat can carry `no_surprise: true` (pack schema, and the unknown-key list), and a PC whose derived sheet has one is never marked surprised, by rolled surprise or by the GM's side toggle; the GM's surprise line names who was exempt and why. SRD 5.1 Feral Instinct is set from structured data on the SRD feature: advantage on initiative (on the sheet's button and on the tracker's roll, which now uses the sheet's initiative bonus), and a surprised barbarian's first turn isn't skipped but carries a note that raging first lets them act. Tests: a fixture feat, a pack class feature, a level 7 SRD barbarian, the manual toggle, and players learning nothing of the monsters |
| T6.62 | Rests recharge monsters | A short rest, for the party (`POST /rest`) or for one token (`op: short_rest`), readies spent recharge actions and gives back uses that recharge after a short or long rest (the SRD's `usage.rest_types`, or a pack's name). A long rest, for the party or one token, also gives back per-day uses, legendary resistance and spell slots. Tests on SRD 5.1 monsters (octopus, boar, adult red dragon, mage) and the token panel's buttons |
| T6.63 | Monster spell slots | A monster whose spellcasting trait has `slots` (the SRD shape) shows slot pips by level in its stat block and the token panel. Casting a slotted spell from the block spends a slot of its level (or a higher one picked to upcast), a level with none left is refused with the reason, and a slot can be given back. Cantrips cost nothing; innate per-day spells keep their counters. Only a long rest restores slots (2014 rules). Slot state lives in `monster_state`, so players get none of it; leak tests for slots and recharge state over the socket, REST `/events` and the backlog |
| T6.64 | Deleting a campaign | The campaign's DM (or an admin) can delete it with its title typed to confirm. Every row keyed to it goes: the tables with a `campaign_id`, rows keyed through its scenes, and every `KeyValue` row under a campaign prefix (undo history, timers, clock, calendar, weather, rest, macros, journals, session ticks and recaps, audio). Open sockets for it close. Its folder and asset files stay on disk. A test walks every table for leftover rows, and a source scan fails when a new campaign `KeyValue` prefix isn't registered. A migration removes `KeyValue` rows left by campaigns that no longer exist, with a data test |
| T6.65 | The 6.10 flow | `test_phase6_monster_tail` starts a fight where a pack-feat PC can't be surprised, casts a mage's slotted spell from the stat block until a level runs out, rests the token, and checks the players see none of it, with screenshots looked at |

- T6.61–T6.65 merged as #84 after review Q1–Q8.

## 6.11 Spell and sheet tail

What the live sheet still lacked after 6.5 and 6.6: casting at tokens, spells whose damage comes later, the
class choices that don't change a number, and the 6.2b review's open nits (`docs/REVIEW_dmsuite_p6_polish.md`
P5, P6, P8, P10). Spell and option rules come from structured data (the SRD's own fields, or small tables
keyed by SRD slug); nothing reads a spell's prose at runtime. Tests use SRD data or invented fixtures only.

| # | Task | Done when |
|---|---|---|
| T6.70 | Casting at targets | The `cast` command takes `targets`, token ids the caster can see on their scene, up to the spell's count at the slot level: one for most spells, the SRD's "one more creature for each slot level" from a table keyed by slug, beams, rays and darts by their count, and any number for a spell with an area. Too many, or a token the caster can't see, is refused before the slot is spent. An attack spell rolls one attack card per target (beams and rays cycle through them), judged against each AC. A save spell asks a group save of the targets through the existing machinery, with the spell's DC and ability and its damage rolled once (half or none on a success, from the data); monsters roll at once and players roll their own. A damage spell with no attack or save (Magic Missile) gives each target a damage card with its share of darts. Without targets, a cast does what it did. Per-viewer tests: the AC, a monster's save roll and a hidden target don't reach players over the socket, REST `/events` or the backlog |
| T6.71 | Picking targets on the sheet and the stat block | The sheet's cast dialog lists the tokens on the caster's scene that they can see, and lets them tick up to the spell's count for the picked slot (repeats for beams and darts). A GM's live stat block has Cast beside each spell it can resolve: an attack spell rolls against the targeted token as the monster (`by`, so players see the verdict only), and a save spell opens the group save filled in with the stat block's DC, the spell's ability, damage and half, spending a counted use when asked. Browser flow |
| T6.72 | Damage that comes later | A table keyed by SRD slug says which spells deal their damage later (at the start or end of a turn, when a creature enters the area, on the next hit) and whether any comes at cast. Casting one sets concentration and rolls no damage it doesn't deal yet; its log line carries the later damage, worked out at the cast's slot level, and a "Roll damage" button that the caster or a GM uses when it happens. A spell that also deals damage at cast (Acid Arrow, Wall of Fire) still rolls that. Tests for no damage at cast, upcasting the later dice, the button's card and who sees it |
| T6.73 | Fighting styles that act | A fighting-style option carries a structured `effect` (SRD styles from a table keyed by slug, pack options from their data). Defense and Archery are checked. Dueling adds +2 to one-handed melee damage, with a note that it needs no other weapon in hand. Two-Weapon Fighting gives a light melee weapon's off-hand damage its ability modifier (the off-hand damage shows on the row either way). Great Weapon Fighting rerolls 1s and 2s on two-handed and versatile two-handed damage (`r2`), said on the row. Protection is a reaction reminder with the SRD text, noting the shield it needs. Tests per style |
| T6.74 | Maneuvers from packs | `packschema` takes an option `effect` with `spends` (a resource id) and `adds` (attack, damage or roll), and `desc`, checked when the pack loads, and the unknown-key check knows them. The sheet lists the character's maneuvers with the dice left; using one spends a die on the server (refused with none left) and adds the resource's die to the next attack or damage roll, or rolls it on its own card. Invented fixture pack only |
| T6.75 | The 6.2b nits | P6: a tab set whose selected key has gone keeps one tab focusable and the page goes back to the table, and only Left, Right, Home and End move along a horizontal tablist. P8: the DM rail folds or opens again when the window crosses 1100 px, and Escape closes the drawer. P5: the DM's seven tabs fit a 375 px bar without scrolling. P10: a co-DM's member list hears of role changes and removals (`member` and `member.gone` notices to the GMs). Tests for each |
| T6.76 | The 6.11 browser flow | `test_phase6_spell_tail`: a wizard casts at two goblins and the player sees hits without AC; a save spell asks the goblins' saves; Moonbeam's later damage is rolled from its log line; a fighter's Dueling, Great Weapon Fighting and a fixture maneuver show and roll; the nits' keyboard and resize cases. Screenshots in the scratch folder, looked at for layout and palette |

- T6.70–T6.76 merged as #85 after review R1–R18.

# TASKS: DM suite, Phase 7 (closing the audit)

Phase 6 was chosen from an audit, but its last slices followed review leftovers and no one went back to the
audit's own list. This phase does (P7-D1). Every P2 in the five reports was checked against the code on
2026-12-22; most are done, and the rows below are what was still open. P3 rows are included only where they sit
on the same code. Three PRs, then a rehearsal. The phase ends the build. What comes after it should come from
playing.

## 7.1 Gear and features that move numbers

Items on the sheet are lines of text, and several features are shown but not counted. A player with a Cloak of
Protection, a fast monk or a paladin's aura has wrong numbers today unless they fudge a bonus field.

**Status: done** (2026-12-22). Notes in `LOG_dm_suite.md`.

| # | Task | Done when |
|---|---|---|
| T7.1 | Items know what they are | An inventory item can carry the `slug` of a compendium entry. Awarding a found magic item sets it, the sheet can link one by name, and the item's card opens from the sheet. An item stored before this is stored and sent as it was (test). An item whose data says it needs attunement does nothing until attuned, and says so |
| T7.2 | Items that change numbers | An item can be worn or put away. A worn (and, where needed, attuned) item applies its `effects`: `ac`, `saves`, `checks`, `speed`, `initiative`, `ability_set`, `ability_add`, `unarmored_ac` and `resist`. A pack's magic item can carry them, checked by the pack schema and known to the unknown-key check. SRD items get theirs from a table by slug (P6-D8: no text is read at runtime). `ability_set` never lowers a score. Two copies of one item count once. The sheet lists where each change came from. Tests per key, with property tests that putting an item away restores every number |
| T7.3 | Features that change numbers | SRD Fast Movement, Unarmored Movement, Draconic Resilience, Aura of Protection and Remarkable Athlete count, with their conditions (no heavy armour, no armour or shield). A feat's `speed`, which the schema accepts and nothing reads, counts. A pack class or subclass feature can carry the same `effects` keys as an item, plus `hp_per_level`. Tests against the SRD's level tables |
| T7.4 | Mage Armor | Casting it with no target, or a toggle on the sheet, sets an unarmoured base of 13 + Dex until a long rest, armour goes on or it's switched off |
| T7.5 | Charges | An item with charges shows a counter. The use and give-back route refuses to go past either end. Charges come back at dawn, when the clock passes 6:00 by an advance or a rest, by the item's own dice, once for each dawn passed. SRD items' charges come from the table; a pack item's from `charges` and `recharge` |

## 7.2 The DM's desk

**Status: done** (2026-12-22). Notes in `LOG_dm_suite.md`.

| # | Task | Done when |
|---|---|---|
| T7.6 | 2014 encounter difficulty | A private campaign folder can hold `encounter_rules.yaml` (thresholds by level, group multipliers, party-size steps). With it, encounters are rated easy, medium, hard or deadly on the multiplied XP, and awarded XP stays unmultiplied. Without it the 2024 budget stays. The public code and tests hold no DMG numbers (P7-D2) |
| T7.7 | Pack rules in the Rules pane | `rule` entries in the campaign's packs show beside the SRD's, marked with their pack. Players see only packs shared with all (test) |
| T7.8 | Quest status from the app | The DM sets a quest open, done or failed from the quest list. It's stored as game state and never written to the book (D-S12). Players see it for quests they can see |
| T7.9 | A roll becomes a fight | A rolled table result that names monsters ("2d4 bandits", with its dice already rolled) offers to open them in the encounter builder. Names are matched against the compendium and what didn't match is said |
| T7.10 | Travel | A travel panel takes a distance or a time, and a pace, from the SRD's table. It moves the clock, says what the pace does to stealth and passive Perception, and warns past 8 hours with the forced march DCs. It can roll an encounter table once per chosen interval, for the GM only |
| T7.11 | Backups without setting them up | Daily backups are on by default beside the data folder, an empty `DMSUITE_BACKUP_DIR` turns them off, and an admin sees the last one's time and a "Back up now" button |
| T7.12 | Party at a glance, reactions | The Party tab shows each PC's AC, passive Perception, Insight and Investigation. A combatant can be marked as having used its reaction, and the mark clears when its turn starts |

## 7.3 The first night

**Status: done** (2026-12-22). Notes in `LOG_dm_suite.md`.

| # | Task | Done when |
|---|---|---|
| T7.13 | A builder that helps | Standard array and point buy (27 points) with the count shown, the class's own skill list and how many to pick, weapons as a checklist, and AC, HP and attacks shown before Create, worked out by the server |
| T7.14 | A sheet as a file | Export a sheet as JSON and import one, with a readable reason when it's refused. XP and granted levels from a player's file are dropped |
| T7.15 | Keys and fingers | Tokens take focus and move with the arrow keys under the same rules as a drag. N is next turn for the GM, and keys do nothing while someone types. Two fingers zoom the map |
| T7.16 | Several damage types, one hit | An attack with two damage types is applied as one hit, so it asks one concentration save. The spell importer keeps every damage type a sentence deals together |
| T7.17 | Who's here | The member list shows who's connected |

## 7.4 Rehearsal

**Status: done** (2026-12-22). Notes in `LOG_dm_suite.md`, with what's left for the owner.

| # | Task | Done when |
|---|---|---|
| T7.18 | A whole evening | One browser flow from an empty database to a recap: build characters, award and wear an item, travel, roll an encounter into a fight, play it, rest past dawn, back up and restore. The same run is tried by hand on a copy of the owner's private packs, and problems are fixed or listed. The owner's own table is the test after that, and isn't a task here |
