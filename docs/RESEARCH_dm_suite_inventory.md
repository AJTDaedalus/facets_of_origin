# Inventory: what exists toward a 5e DM suite and online tabletop

Date: 2026-12-15. Branch read: `feat/mapgen-camp` working tree (no checkout, no edits). Factual only; no
recommendations. Line counts are `wc -l`; test counts are `def test_` greps (parametrized cases not expanded,
because a full `pytest --collect-only` did not finish inside the 120 s tool limit).

## 1. The web app (`software/app/`)

### Size and layout

About 10,500 lines in total. Python 6,900, JS/HTML/CSS 3,600.

| Path | Lines | Role |
|---|---|---|
| `app/main.py` | 119 | FastAPI wiring, security headers (CSP), CORS limited to localhost and `external_url`, static mount, `/api/health` |
| `app/config.py` | 76 | pydantic-settings from env or `.env`: host, port, debug, `external_url`, `secret_key`, token lifetimes, `data_dir`, `maps_dir`, rate limits |
| `app/auth/tokens.py` | 165 | bcrypt password hashing, HS256 JWTs (MM, invite, session) |
| `app/api/routes/` | session 171, character 354, enemy 110, encounter 99, rolls 72, facets_route 43 | REST |
| `app/api/websocket.py` | 1,738 | Single `/ws` endpoint; about 75 event handlers registered with an `@on(event, mm_only=)` decorator |
| `app/game/character.py` | 1,352 | Character model, `.fof` (YAML) load/save, level-up, HP, Wounds, slots |
| `app/game/combat.py` | 562 | Combat rules (attack, enemy attack, armor, morale, mob bonus) |
| `app/game/session.py` | 409 | `GameSession`, `SessionStore`, per-viewer state projection, `active_map` |
| `app/game/engine.py` | 218 | 2d6 roll resolution (`resolve_roll`), avoid roll |
| `app/game/magic.py` | 271 | Workings, casting costs, readied intents |
| `app/game/enemy.py`, `encounter.py`, `toolbox.py`, `dice.py` | 227, 137, 194, 50 | Monster cards, encounter budget, MM tables and oracle, dice parser |
| `app/facets/` (schema, loader, registry) | 786, 138, 332 | Loads and validates the ruleset YAML (`software/facets/base/facet.yaml`) into pydantic models |
| `app/static/` | index.html 130; js: app 506, play 639, builder 549, tools 279, components 188, map 191; css 382 | Vanilla-JS SPA, no framework, no build step |

### Which rules system it implements

**Lean Facets v1.0 (2d6 + stat, three-tier results, HP and Wounds, damage dice, levels 1 to 10).** It is not Facets
d20 and not 5e. Evidence: `facets/base/facet.yaml` (1,392 lines) encodes `dice: "2d6"`, `max_level: 10`, grit dice, Wounds,
facets (Body/Mind/Soul), lineages, a Val'loh optional facet module (`facets/valloh/facet.yaml`, 258 lines).
`COMPARISON.md` states it plainly: Lean Facets is "`software/app/` — the running app"; Facets d20 is "rules engine
+ simulator (no app yet)".

5e support inside the app: none. A grep of `app/` for initiative, spell slots (5e sense), proficiency, armor class,
saving throw and advantage finds only the Lean "avoid roll" (described in a comment as "the old saving throw") and
a reference string in `tools.js`. There is no d20 roller, AC, ability-score model, 5e class, 5e spell list, 5e
condition list, or initiative tracker. The dice parser (`app/game/dice.py`) does accept `NdS+M` (added for the MM
table roller), and `toolbox.py` rolls tables, oracle, hoard, NPC and "stuck" helpers.

### Auth and roles

- Single Mirror Master (MM) account: first-run `POST /api/sessions/auth/setup` sets one password. The bcrypt hash
  is held **in a module-level variable** (`routes/session.py:23`), so it is lost on restart and must be set up again.
- `POST /auth/mm-login` returns an 8 h JWT (`role=mm`). MM-only REST routes use `Depends(require_mm)`.
- Players: MM calls `POST /invite` (player name + session) for a 24 h single-use invite JWT; `POST /join` redeems it for
  a session token. Used-invite tracking is in memory. Player names must match `^[A-Za-z0-9 _\-]{1,32}$`.
- No user accounts, no email, no OAuth, no per-user persistent identity, no co-DM role. Roles are exactly MM and player.
- slowapi rate limits on rolls (10/min) and auth (5/min) per IP.

### REST routes (about 25)

Sessions: `auth/setup`, `auth/mm-login`, create, list, delete, `invite`, `join`. Characters: create, upload (`.fof`),
export, delete, list, notes (PUT), inventory (PUT). Enemies: `preview-card`, create, list, delete. Encounters: create,
`preview`, list, delete. Others: `POST /api/rolls/`, `GET /api/facets/available`, `/api/health`.

### WebSocket events (all in `websocket.py`)

Grouped, handler names as registered:

- Table: ping, chat, roll, avoid.
- Combat: start_combat, end_exchange, end_combat, telegraph, attack, choose_option, enemy_attack, defend, morale_check.
- Magic: cast_preview, cast, choose_complication.
- Harm and rest: hold_on, tend, death_choice, rest, hp_adjust, wound_add, wound_remove, usage_roll, talent_use.
- Progression: level_up, level_pick, respec, character_sync, scene_end, session_end, next_session.
- Sparks and narrative: award_spark, spend_spark, peer_call, act_break (+ nominate), graceful_fail (+ confirm).
- Foes: bestiary_load, enemy_spawn, enemy_update, enemy_remove.
- MM toolbox: toolbox_roll, toolbox_reveal, reaction_roll, pressure_roll, oracle, stuck, hoard, npc; threat clocks
  (create, advance, wind_back, delete).
- Map board: map_list, map_set, map_clear, token_move, token_remove, fog_set, fog_reveal.

Combat is "exchange"-style (players roll to act, enemies roll in the open), explicitly no initiative and no grid
movement rules. Chat is a simple broadcast message. State is pushed per viewer with `state_for(session, identity, is_mm)`
which hides MM-only data (enemy HP, notes, fogged foes).

### What the SPA does today

Three tabs in `index.html`: **Build**, **Play**, **Tools** (the task text said play/tools/builder; the nav has
Build, Play, Tools).

- **Build** (`builder.js`): a character wizard (facet, stats, class, background, kit, magic, lineage, review), level-up
  and respec UI, character export, and for the MM an enemy-card builder and encounter builder.
- **Play** (`play.js`, `map.js`): sheet, roll form (stat, difficulty, sparks, help, borrowed trouble), attack/cast/defend/
  avoid forms, party and foe panels, exchange tracker, threat clocks, MM toolbox panel, session/invite panel, session-end
  and level-up flow, and the **map board**.
- **Tools** (`tools.js`): rules reference pages (rolling, sparks, combat, harm, magic, levels, talents, classes,
  backgrounds, gear, monsters, tables), inventory, private and shared notes.
- **Map board** (`map.js`, 191 lines; server side `websocket.py` lines 1440 to 1738): the MM picks a rendered `.dd2vtt`
  found under `maps_dir` (default the repo root, scanning `**/mapgen/*.dd2vtt`), the map image is sent to the table as a
  data URI, tokens for each PC and non-defeated foe are draggable and positions sync over WebSocket (throttled
  flushes), and the MM can reveal named fog areas (areas come from the map's `meta.json` `fog_areas`). Players do not
  receive foes standing in unrevealed areas. The `.dd2vtt` walls, doors and lights are **not used** (no line of sight,
  no dynamic lighting, no door state). No grid-snapping rules, measurement, drawing, pings, or token art (initials only).

### Persistence

- `SessionStore` is an in-memory dict. `GameSession` docstring: "All state is lost on server restart." `db_path`
  (`data/facets.db`) and `aiosqlite` are declared in config and requirements but **no SQLite code exists**.
- Only characters are written to disk, as `.fof` YAML under `software/data/sessions/<session_id>/characters/`
  (60 session folders currently exist locally from tests and play). Nothing else survives a restart: session record,
  roster, invites, enemies in play, combat state, map and token positions, chat, clocks, MM password hash, JWT
  secret (unless `SECRET_KEY` is set in `.env`; one is).
- There is no chat or roll-log persistence beyond the in-memory session record.

### Not present in the app

Campaign or adventure objects; maps or scenes as stored entities; handouts or image sharing; journals; NPC or location
databases; audio or voice or video; dynamic lighting; initiative; a 5e anything; GM screen; undo; multiple GMs; per-user
login.

## 2. Rules engines and data outside the app

### `software/facets_d20/` (Facets d20 v0.2 engine, Python, about 5,400 lines)

`dice.py` (66; d20 with advantage and disadvantage), `data.py` (301; loads and validates the YAML, effect vocabulary),
`build.py` (1,390; characters from picks, computed numbers, build legality), `combat.py` (563; attack, save, damage,
conditions, morale, side initiative), `monsters.py` (246), `spells.py` (163; combat effect models: attack, save, area,
heal, aura, buffs), `social.py` (76), `profile.py` (143), `analysis.py` (812), `sim.py` (1,615; Monte Carlo fight
simulator with a documented tactical AI). Tests drive it; `tools/d20_sim.py` (777) is the CLI. **No web app uses it.**
Its docstring says it "includes material adapted from the SRD 5.2.1 (CC BY 4.0)".

Data (`software/facets_d20/data/`): `srd_monsters.yaml` (1,982 lines, **61 monsters**, CR 1/8 to 12, curated; each has
AC, HP, six save modifiers, attacks reduced to `to_hit`/`fixed`/`dice`/`mod`/`dtype`, a `special` field, no traits,
actions, legendary text or full ability scores), `srd_baselines.yaml` (283; SRD-derived baselines by CR). The 61 are
produced by `software/tools/build_srd_monsters.py` from the Open5e v2 API (document `srd-2024`, SRD 5.2) fetched
once and cached.

### `facets_d20/` at repo root (the Facets d20 book and rules data, not code)

Eleven Markdown chapters (about 2,200 lines) plus `data/facets_d20.yaml` (1,648 lines: facets, tracks, talents, edges,
advancement) and `data/facets_d20_spells.yaml` (501 lines: Common list, domains, slot tables, and the spells the
simulator models; **spell names only, rules text lives in the SRD**).

### `software/facets/`

`base/facet.yaml` (1,392) and `base/tables.yaml` (713; MM random tables) are the **Lean Facets** ruleset the app loads.
`valloh/facet.yaml` (258) is an optional setting facet. This is not 5e data.

### Reusable for 5e?

Reusable in principle: d20 and advantage/disadvantage dice (`facets_d20/dice.py`), the monster loader and the 61-row
ladder (AC/HP/saves/attack numbers only), the combat-effect models for about a dozen spell patterns, the simulator
for encounter balance. Not reusable as-is: Facets d20 is a **variant** of 5e (Facet/talent/edge character model, no
preparation, side initiative, boss turns, morale), not 5e itself, so its character builder and combat rules
do not encode 5e classes, subclasses, spell preparation, or the 5e condition list. There is no 5e class
table, no 5e spell text, no ability-score character model, and no SRD item/equipment table anywhere in code.

## 3. 5e content tooling

### Scripts in `software/tools/`

| Script | Lines | Does | 5e relevance |
|---|---|---|---|
| `build_srd_monsters.py` | 215 | Fetches Open5e v2 `srd-2024` creatures (network, cached), emits the 61-monster ladder YAML | Only existing code that ingests SRD data; one hand-picked list (`LADDER`), not the full SRD set |
| `build_scene_cards.py` | 265 | Fills `<!-- statline: id -->` and `<!-- pregen: slug -->` blocks in the Lean-Facets adventure `adventures/oraga_night/` from `enemies/*.fof` and `characters/*.fof` | Lean Facets only |
| `build_bestiary.py` | 274 | Fills `<!-- statblock: id -->` blocks in `bestiary/B*.md` and `Finding_Aids.md` from `enemies/*.fof` | Lean Facets only |
| `build_toolbox.py` | 148 | Renders `facets/base/tables.yaml` into `mm_manual/MM6`, same tables the app rolls on | Pattern (data to book and app from one source); content is Lean |
| `build_index.py`, `build_table_register.py` | 256, 248 | Generated PHB index and list of tables | Lean |
| `combat_sim.py`, `d20_sim.py`, `build_d20_threat_table.py` | 317, 777, 144 | Simulators and threat table | d20 one is Facets d20 |

None of these produce a 5e stat block in SRD format. The 5e Oraga bestiary is hand-written Markdown.

### `conversions/dnd5e/oraga_night/` (5e Oraga Night, SRD 5.1 / 2014 rules, 62 tracked files, 196 MB mostly art)

There is **no `book/guide.yaml`** (searched the repo; none exists). Structure:

- Chapters, about 108,000 words in 11 numbered Markdown files: `01_Overture` through `06_Aftermath` (story),
  `07_Cast_of_the_Ball`, `08_Handouts`, `09_The_Snakes` (14 fight cards S1 to S14, about 24,800 words),
  `10_Bestiary` (about 18,400 words, 31 headed entries, SRD 5.1 stat block format, hand-written, with a CR and XP
  budget for four 4th-level characters), `11_Pregenerated_Characters` (five 4th-level pregens).
  Also `INVENTIONS_5e.md`, `STYLE_5e.md`, `README.md`, `facts.yaml` (continuity bible with machine-checkable rules).
- `art/`: 147 images (129 MB): cast portraits, bestiary, handouts, items, pregens, scenes, maps, plus `_superseded_legacy`;
  manifest `art/ART_AND_MAP_MANIFEST.md`.
- `maps/`: five keyed palace maps and a public-rooms handout as SVG+PNG (3.8 MB), built by `maps/build_maps.py`; mapgen
  recipes at `maps/recipes/crystal_court.map.yaml`.
- `flow/`: `flow.json` + `build_flow_page.py` generate a standalone HTML flow chart (`oraga_night_flow.html`).
- `player_characters/taven_olmarin.md`: one player character sheet.
- `print/` (61 MB, generated, git-ignored): `oraga_night.html/.pdf`, `dm_packet`, `player_packet`, `card_deck`,
  `pregen_sheets` (each HTML + PDF), `oraga_dm_guide.html`.
- `tools/` (build and QA, 11 test files with about 651 tests): `build_print.py` (stdlib Markdown-subset to HTML, PDF via
  headless Chromium/Playwright or WeasyPrint; refuses to write packets that leak repo paths, private canon or DM text
  into player material), `lint_5e.py`, `fact_check.py` (against `facts.yaml`), `bestiary_check.py`, `pregen_check.py`,
  `copyright_scan.py`, with allow and baseline files.

Output formats: **HTML and PDF** (print packets), SVG/PNG maps, one interactive HTML flow chart. The book is source
Markdown only; it is not structured data (no machine-readable monsters, encounters, scenes or NPCs).

The Lean-Facets version of the module lives at `adventures/oraga_night/` (nine chapters including `09_Scene_Cards.md`;
`characters/` and `enemies/` subfolders) and uses `.fof` cards.

### SRD data available

- `software/facets_d20/data/srd_monsters.yaml`: 61 monsters (reduced), SRD 5.2.1, CC BY 4.0.
- `software/facets_d20/data/srd_baselines.yaml`: CR baselines.
- `facets_d20/data/facets_d20_spells.yaml`: SRD 5.2.1 spell **names** by list, slot tables, sim effects. No spell
  descriptions.
- `docs/RESEARCH_facets_d20_srd_check.md` (cross-check against Open5e), `docs/RESEARCH_5e_reference_catalog.md`,
  `docs/RESEARCH_5e_module_conventions_structure.md` and `_voice.md` (module-writing conventions).
- Top-level `data/` is empty. `software/data/` holds only `sessions/` (runtime). **No bundled SRD JSON** (monsters, spells,
  items, conditions, classes, races, backgrounds). The PDFs of PHB14, Xanathar's and Tasha's are on the owner's machine
  (per memory notes), not in the repo, and book text is not to be committed.

## 4. `software/mapgen/` (interface facts only)

- About 5,500 lines of Python: `engine.py`, `recipe.py`, `ops/` (city, geometry, linework, fields, masks, common),
  `export.py`, `layers.py`, `registry.py`, `quality.py`, `docs.py`, `styles/` (`inked_parchment.yaml`, `mists_region.yaml`).
- CLI (`python -m mapgen`, run from `software/`): `render <recipe> [--out DIR] [--draft] [--only-png]`, `ops [--markdown]`,
  `quality <png> ...`, `sheet <png> --vs <png> --out ...`.
- Recipe: YAML `*.map.yaml` with a `map:` block (`title`, `width_ft`, `height_ft`, `feet_per_square`, `px_per_square`,
  `supersample`, `seed`, `include` of a style), `fog_areas:` (names of geometries the app can reveal), `measure:` (declared
  sizes in feet for tests), and `steps:` (a list of `{op: ..., ...}`: rect, path, union, floor_fill, wall, door,
  secret_door, stairs, prop, fill, shadow and others). Seeded, deterministic. 12 recipes in `maps/recipes/` (plus Oraga).
- Outputs (git-ignored `mapgen/` folder beside the recipe): `<name>.png`; `<name>.dd2vtt` (Universal VTT JSON:
  `resolution`, `line_of_sight` wall polylines, `portals` doors/windows, `lights`, base64 `image`); `<name>.meta.json`
  (named geometries in feet and measurements).
- Speed: `LOG_mapgen.md` says about 1 s per 100 ft² at 70 px/square for a full render; cave 23 s after optimizing; `--draft`
  is 35 px/square without supersampling.
- Consumed by app code: **yes, partly.** The map board (`websocket.py` `_scan_maps_sync`, `_load_board`, `_map_meta`) scans
  `maps_dir` for `**/mapgen/*.dd2vtt` with a sibling `.meta.json`, loads the image and fog areas, and ignores walls,
  doors and lights. The app never invokes the renderer.
- Open item in `DESIGN_mapgen.md` section 9: Foundry import of a proof `.dd2vtt` has not been verified by the owner.
- Skill `.claude/skills/build-map/` drives it from plain language (Claude writes recipe, renders, views, revises).

## 5. Tests

`software/tests/` has 35 entries and about **2,221** `def test_` functions (grep, unparametrized), plus 651 in
`conversions/dnd5e/oraga_night/tools/`. By area (def counts):

| Area | Count |
|---|---|
| Facets d20 engine/data/spells/threat/social/chapters/edges (`test_facets_d20_*`) | 338 + 77 + 65 + 63 + 51 + 30 + 21 = 645 |
| WebSocket (`test_websocket.py`) | 197 |
| Characters | 151 |
| REST API (`test_api.py`, `test_api_enemy.py`) | 93 + 27 = 120 |
| Combat, combat sim, engine, dice, magic | 75, 18, 31, 16, 34 |
| Facet loader (`test_facets.py`) | 74 |
| Session, auth, config, enemy, toolbox, generators | 47, 36, 22, 41, 34, 45 |
| Map board (`test_map_board.py`) | 44 |
| Docs-consistency invariants, index, private-canon guard | 37, 15, 5 |
| `tests/mapgen/` (18 files) | about 560 |
| `tests/e2e/test_ui_flows.py` | 13 |

E2E: `tests/e2e/test_ui_flows.py` drives the real app in Chromium via Playwright against a live uvicorn (MM sign-in,
invites, two players build characters, enemy card, a fight, session end, level-up), and is **skipped unless Playwright and
its Chromium build are installed**. Playwright was not found installed on this machine (search was shallow).
`software/pytest.ini` configures pytest; no CI config exists (`.github` absent). Memory notes record the last known
totals as 1,734 tests + 79 e2e before later work. Running the full suite takes more than two minutes.

## 6. Existing docs that bear on this

- `docs/RESEARCH_frontend_audit.md` (2026-07-31): audited the SPA against the old v0.3 ruleset. 9 broken (payload key
  mismatches, unreachable technique select), 20 missing-UI, 17 UX items; headline was that the MM had no way to apply a
  Condition. It predates the Lean Facets rewrite of the app, so most specifics are stale; the method (trace every WS event
  to a control) is reusable.
- `docs/DESIGN_production_apparatus.md`: about the PHB/MM book apparatus (glossary, index, renumbering, front matter).
  Not about the app or VTT.
- `docs/DESIGN_agentic_playtests.md` (2026-07-31): earlier agentic playtests had dice written by an LLM rather than rolled,
  and the real dice were over-counted 4x by a harness bug (broadcast read from every socket). Proposes a corrected
  harness that drives the live engine. Relevant as a testing method; "not yet implemented" at writing.
- `docs/TODO.md`: open follow-ups, mostly v0.3 combat items (T2 no MM UI to apply a Condition, T3 `resolve_strike` has no
  production caller). Largely stale after the lean overhaul.
- `docs/BRIEF_mapgen_phase3.md` (draft, 2026-11-13): states the owner "wants to run 5e from the Facets web app". Recommends a
  map board in the SPA (option A) over image-only or embedding an open-source VTT; non-goals: no rules automation on the map,
  no dynamic lighting in v1, not a Foundry/Roll20 replacement (export stays the route). The v1 board in section 1 implements
  this. `DESIGN_mapgen.md` section 8 says the web app phase "needs its own BRIEF under the '5e in the Facets app' initiative";
  no such BRIEF exists in `docs/`.
- `COMPARISON.md`: three rulesets side by side; Facets d20 is the one built on 5e SRD; "software engine: no app yet".
- `docs/BRIEF_facets_d20.md`, `DESIGN_facets_d20_engine.md`, `RESEARCH_facets_d20_sim.md`: engine design and simulation.
- `docs/BRIEF_oraga_5e*.md`, `DESIGN_oraga_5e_*.md`, `RESEARCH_oraga_5e_2014_*.md`: how the 5e Oraga module was converted and
  balanced (2014 rules, four-player baseline).
- `docs/RESEARCH_5e_reference_catalog.md`, `RESEARCH_5e_module_conventions_*.md`: reference material for writing 5e modules.
- `software/research/self_hosting_best_practices.md`, `security_audit.md`: hosting and security notes for the app.
- Docs that mention VTT/Foundry/Roll20 in passing: `DECISIONS.md`, `RESEARCH_comparative_combat_landscape.md`,
  `RESEARCH_lean_mm_variety.md`, `RESEARCH_lean_fun_evidence.md`, several REVIEW_pr* files.

## 7. Deployment

- Run: `cd software && python run.py` (uvicorn, reads `HOST`, `PORT`, `DEBUG`, `EXTERNAL_URL`, `SECRET_KEY` from env or
  `software/.env`; default bind `127.0.0.1:8000`, `reload` follows `debug`) or `python -m uvicorn app.main:app`. Warns if
  `EXTERNAL_URL` is not https.
- No Dockerfile, compose file, Procfile, reverse-proxy config or systemd unit in the repo (searched to depth 3).
- HTTPS: none in-app; the server speaks plain HTTP. `software/README.md` recommends a **Cloudflare Tunnel** for remote play
  (public HTTPS URL without opening ports) and describes other options under "Deployment Options". CSP allows `ws:`/`wss:`.
- Accounts: one MM password plus single-use invite links; no signup, no database, no recovery. A restart drops the MM
  password and all live state.
- Python 3.11 or later; deps pinned in `requirements.txt` (fastapi 0.115, uvicorn, pydantic 2.8, python-jose, bcrypt,
  aiosqlite, PyYAML, slowapi, plus numpy/scipy/shapely/Pillow/contourpy for mapgen). `requirements-dev.txt` for tests.
- Frontend assets are served as plain static files; CSP permits inline scripts. No bundler, no TypeScript, no tests for JS
  outside the Playwright flows.

## 8. Gaps (what is missing or stubbed, stated flatly)

1. No 5e rules in the app: no ability scores, proficiency, AC, d20 roller or advantage, initiative, 5e classes, spells,
   conditions, death saves, rests, or XP/CR encounter math. The app is Lean Facets 2d6 only.
2. No 5e data set in the repo: 61 reduced monsters, spell names only, no items, conditions, classes, races, backgrounds or
   full stat blocks. The ingestion script is a single curated fetch from the Open5e API, not a general importer.
3. Facets d20 engine is not wired to anything but its own tests and simulator, and is a 5e variant rather than 5e.
4. Persistence is mostly absent: sessions, MM password, invites, enemies, combat, map and tokens are memory only; SQLite is
   configured but unimplemented; only characters save (as `.fof` files).
5. No campaign model: no campaigns, adventures, scenes, NPCs, locations, handouts or notes as stored, linked entities; the
   5e Oraga module is Markdown prose with no structured data behind it, and `guide.yaml` does not exist.
6. Map board is v1 only: image, tokens, named-area fog. It does not use `.dd2vtt` walls, doors or lights; there is no line of
   sight, dynamic lighting, measurement, drawing, pings, token art, or map upload from the UI. Maps are found by scanning the
   repo checkout.
7. No image/handout sharing, audio, voice or video; chat is plain broadcast text.
8. Auth is single-MM with an in-memory password; no user accounts, no co-DM, no spectator role, no persistent player identity.
9. Deployment: no container, no TLS, no hosting recipe beyond a README note on Cloudflare Tunnel.
10. Testing: large Python suite, but the browser e2e is 13 flows, optional and skipped when Playwright is missing, and the
    SPA has no unit tests; frontend audit predates the current app; no CI.
11. Build outputs for books: Markdown to HTML/PDF only; no structured export of an adventure into the app.
12. Mapgen to app: the app does not call the renderer; a map must be pre-rendered by CLI. Foundry import of its `.dd2vtt`
    is unverified.
