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
