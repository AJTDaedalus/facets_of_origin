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
