# DESIGN: the 5e DM suite and online tabletop

Planner-tier output, 2026-12-15, for `docs/BRIEF_dm_suite.md`. Phase 0 is broken into tasks in
`docs/TASKS_dm_suite.md`. Later phases get their own task lists when they start, since what Phase 0
teaches will change them.

## 1. Shape of the system

```
browser (Svelte + PixiJS)  <-- HTTPS / WSS via Cloudflare Tunnel -->  dmsuite server (FastAPI)
                                                                        |-- SQLite: accounts, campaigns index,
                                                                        |   characters, sessions, table state,
                                                                        |   event log, compendium
                                                                        |-- campaign folder (private, git):
                                                                        |   codex/*.md, maps/, packs/, art/
                                                                        |-- SRD 5.1 data (bundled JSON)
                                                                        '-- mapgen (renders maps on request)
```

Code layout:

```
software/dmsuite/
  server/          FastAPI app, routes, websocket, auth, config
  rules5e/         2014 rules: abilities, proficiency, AC, attacks, saves, spells, slots, conditions, rests
  compendium/      SRD import, homebrew entries, search
  codex/           campaign entries: parse, index, link, reveal
  table/           scenes, tokens, fog, vision, initiative, event log, per-viewer projection
  storage/         SQLAlchemy models, Alembic migrations, backups
  web/             Svelte + TypeScript frontend (Vite), built into server/static/
  demo_campaign/   an invented, generic campaign used by tests and the verify skill
software/tests/dmsuite/  pytest; software/tests/dmsuite/e2e/  Playwright
```

The Facets app in `software/app/` isn't touched. Where its code is a good start (the dice parser, rate
limiting, invite tokens, `state_for` projection, map loading), the new package copies and adapts it, and
the Facets app keeps its own copy until a later port.

## 2. Key decisions

**D-S1. Separate application.** Reasons are in the BRIEF. The cost is some duplicated plumbing, and in
exchange the live Facets table can't be broken by 5e work.

**D-S2. Files for authored content, SQLite for live state.** Campaign entries (NPCs, places, quests,
handouts, session plans) are Markdown with YAML front matter in the private campaign folder. The owner
can edit them in any editor, keep them in git, and the setting book's own Markdown can be read in
place. The server indexes them into SQLite (full-text search with FTS5) and watches for changes. Live
state (accounts, characters, table, logs) lives in SQLite with WAL mode and is written through a single
writer task, so concurrent WebSocket messages can't corrupt it.

**D-S3. An authoritative server with an event log.** Every table change is an event (`token.moved`,
`hp.changed`, `door.opened`, `roll.made`) appended to the session's log with a sequence number, applied
to the current state, and broadcast as a per-viewer diff. A reconnecting client sends its last sequence
number and gets what it missed. The same log is the session record, from which the recap and the
player journal are built.

**D-S4. Visibility is enforced on the server.** Players never receive what they can't see:
hidden tokens, tokens outside their line of sight, DM-only entries and secret paragraphs, unrevealed
handouts, monster HP and stats. The server computes each player's visibility polygon with shapely
from the scene's walls (closed doors block, open doors don't, windows let sight through) and the
light sources, using the same rules for darkvision and light radii, and sends that polygon so the
browser can draw the fog. The browser does nothing to protect secrets. It only draws.

**D-S5. Frontend stack.** TypeScript and Svelte for the interface, because sheets, the codex editor and
the tabletop panels hold more state than vanilla JS handles well, and Svelte compiles to small bundles
without a heavy runtime. PixiJS draws the map, tokens, fog and lights on WebGL, which stays smooth with
large maps and many tokens. Vite builds everything into static files, so the home server runs no Node
at play time. Rejected: React (bigger, more boilerplate for one developer), vanilla JS (already near its
limit in the Facets app), and a game engine such as Phaser (more than a 2D map needs).

**D-S6. 5e data and licensing.** SRD 5.1 is CC BY 4.0. Its monsters, spells, items, conditions, classes
(one subclass each), races and rules text are imported from the 5e-database project's JSON into the
compendium, with the attribution notice shown in the app and kept in the repo. The first ingest task
checks that project's licence and the SRD version of each file before anything is bundled. Anything
else (PHB 2014 subclasses, Xanathar's, Tasha's, the owner's homebrew) is a private pack in the campaign
folder, created in the homebrew editor or imported from a JSON or YAML file the owner prepares. Private
packs never enter the public repo.

**D-S7. Rules engine scope.** `rules5e` computes what a sheet and the table need: ability modifiers,
proficiency, skills and saves, AC from armour, attack and damage rolls, spell save DC and attack bonus,
spell slots by class level (including multiclass), hit dice, rests, conditions and their mechanical
effects (advantage, disadvantage, speed 0), exhaustion levels, concentration checks, death saves, and
CR and XP encounter budgets. Spell effects aren't automated beyond attack, save and damage. The DM
applies anything else by hand with one click.

**D-S8. Accounts and roles.** Accounts have a username and a hashed password (bcrypt, as now). A DM
creates a campaign and invites players with a link. Roles per campaign are DM, co-DM, player and
spectator. Sessions persist and a JWT secret is generated once and stored, so a restart logs no one out.

**D-S12. The setting book is the single source of truth** (owner, 2026-12-15). The codex indexes the
book's Markdown files in place, and an entry's identity is its book path plus heading anchor. Book text
is never copied into the suite. The suite's own data (reveal state, secret markers, session plans,
encounters, table notes) lives in the pack folder (for Val'loh, a `suite/` folder beside the setting book in the owner's private series
repo, named only in their local `.env`), and refers
to book entries by that identity. If the book needs structured fields the codex can't infer, they go in
the book's own front matter, edited in the book. Renamed or moved book sections are detected at index
time and reported to the DM instead of silently dropping links.

**D-S9. Private campaign folders.** `DMSUITE_CAMPAIGNS` names one or more folders outside the repo,
each with a `campaign.yaml`. The server refuses a path inside the public repo checkout. The existing
private-canon scan (`software/tests/test_no_private_canon.py`) gets a check that no file with a
campaign pack's marker is tracked.

**D-S10. Remote play from a home connection.** Map images and token art are content-addressed (by hash),
sent once with long cache headers, and fetched by the browser on demand. WebSocket messages carry diffs
only. The target is a 140x100 ft map with 30 tokens and six players running smoothly over a 10 Mbit
home upload.

**D-S11. No LLM in core paths.** Recaps are built from the event log and the DM's notes. An optional AI
helper can come later behind a setting that's off by default.

## 3. Data model (first cut)

- `user` (id, username, password hash, created)
- `campaign` (id, slug, title, folder path, created) and `membership` (user, campaign, role)
- `character` (id, campaign, owner user, sheet JSON in a versioned 2014 schema, portrait hash)
- `compendium_entry` (id, source: srd5.1 or a pack id, kind: monster, spell, item, condition, class,
  race, feat, background, rule; name; data JSON; search text)
- `codex_entry` (id, campaign, path, kind, title, tags, links out, reveal state, hash of file); the
  body stays in the file
- `scene` (id, campaign, map asset hash, grid size and offset, walls, doors, windows, lights, from the
  `.dd2vtt` or drawn in the app)
- `token` (id, scene, kind: pc, npc or monster, refers to a character or compendium entry, position,
  size, hidden, vision and light settings, HP and conditions for monsters)
- `session` (id, campaign, number, date, plan entry, state) and `event` (session, sequence, time, actor,
  type, payload JSON, visibility)
- `fog_memory` (scene, player, explored polygon)

### Pack mechanics (T6.21–T6.25)

A pack is `packs/<name>.yaml` in the campaign folder. Its class, subclass, feat, race, subrace and background
entries can carry the keys below, and the engine (`rules5e/classes.py`) reads them the same way it reads the
bundled SRD data, so a pack class levels up with features, resources and increases like an SRD one. Every key
is optional, and an entry in the SRD's own shape still loads. A pack entry with the same kind and slug as an
SRD entry replaces it, and keeps the SRD rules for any key it leaves out. The schema is checked when the pack
loads (`rules5e/packschema.py`): a bad key keeps the entry out and shows a readable line on the pack status,
such as `homebrew.yaml entry 3 (class test-warden): resources[1].refill must be short, long or long_part_short`.
Sheets only see packs marked `audience: all`.

- **class:** `hit_die` (4 to 12), `saves` (two abilities), `subclass_level`, `asi_levels`, `features` (each
  with `level`, `name`, `desc`, an optional `slug`, and an optional `choose` with `count` and `options`),
  `resources`, `multiclass` (`{wis: 13}`, or `{any: {str: 13, dex: 13}}`), `spellcasting_type` (`full`,
  `half`, `half_round_up`, `third`, `pact`), `spellcasting_ability`, `cantrips_known` and `spells_known` (tables
  by level), `prepares` (`{ability: int, divisor: 2}`), and `skill_choices` (`{count: 2, from: [nature, survival]}`,
  any skill without `from`) for the character builder.
- **subclass:** `class` (required), `features`, `resources`, `spellcasting_type`, `spellcasting_ability`, and
  for a subclass that makes its class a caster `spell_list` (the class whose list it learns from, such as
  wizard), `cantrips_known`, `spells_known` or `prepares`. A third-caster subclass gets slots once it's chosen;
  without a `spell_list` any class's list is allowed, and the sheet says so.
- **choice options** may carry `requires` (`{level: 5, feature: some-option, spell: some-spell}`), checked when
  offered and when taken, as the SRD's invocation prerequisites are.
- **resource:** `id`, `name`, `max` (a number, a table by level, or `{ability: cha, min: 1}`), `refill`
  (`short`, `long` or `long_part_short` with `short_regain`), and optionally `level` (the first class level it
  appears at), `die` (a die or a table of dice by level), `unit` and `detail`. A subclass resource counts its
  class's level.
- **feat:** `desc`, `prerequisites` (`{str: 13}`), `ability_increase` (`{str: 1}`, or
  `{from: [int, wis], amount: 1}` for the player to pick), `hp_per_level`, `initiative`, and `passive`
  (`{perception: 5}`, also `investigation` and `insight`).
- **race and subrace:** `ability_bonuses` (`{dex: 2}`), `ability_bonus_options`
  (`{choose: 2, from: [str, dex, con], amount: 1}`), `size`, `speed`, `darkvision`, `languages`, `traits`,
  `skills` and `tools`. A subrace names its `race` and adds to it.
- **background:** `skills`, `tools` and `languages`.
- **effects (T7.2, T7.3):** a magic item, a feat, or a class or subclass feature can carry `effects`, which count while
  the item is worn (and attuned, where needed) or the feature is had. The keys are checked in
  `rules5e/packschema.py` and listed in `rules5e/effects.py`: `ac`, `saves`, `checks`, `speed`, `initiative`,
  `ability_set`, `ability_add`, `unarmored_ac`, `resist` and a few more. A feature may also give `hp_per_level`.
- **rule and condition entries (T7.7)** show in the Rules pane beside the SRD's, marked with their pack.

#### Encounter rules (T7.6)

The suite rates encounters by the 2024 budget. A campaign folder can hold `encounter_rules.yaml` to use thresholds
instead, the 2014 way. The public repo has no numbers from the book, so these are invented:

```yaml
name: House thresholds
thresholds:            # each level 1 to 20: easy, medium, hard, deadly
  1: [10, 20, 30, 40]
multipliers: {1: 1, 4: 1.2, 9: 1.7}  # from this many monsters up
small_party: 2         # fewer characters than this: one step up the multipliers
large_party: 9         # this many or more: one step down
above: 2.2             # the step past the last multiplier, and `below` the one before the first
```

A file that can't be read is named on the encounter, which falls back to the budget.

An invented example (no book content, as every pack in the public repo's tests):

```yaml
pack: homebrew
audience: all
entries:
  - kind: class
    slug: test-warden
    name: Test Warden
    data:
      hit_die: 10
      saves: [con, wis]
      subclass_level: 2
      asi_levels: [4, 8, 12, 16, 19]
      multiclass: {wis: 13}
      features:
        - {level: 1, name: Watchful Start, desc: "You notice what others miss."}
        - level: 2
          name: Warden Style
          choose: {count: 1, options: [{slug: style-a, name: Style A}, {slug: style-b, name: Style B}]}
      resources:
        - {id: vigil, name: Vigil, max: {1: 2, 6: 3}, refill: short}
        - {id: focus, name: Focus, max: {ability: wis, min: 1}, refill: long, die: {1: d6, 11: d8}}
  - kind: subclass
    slug: test-warden-path
    name: Test Warden Path
    data:
      class: test-warden
      features: [{level: 2, name: Path Gift, desc: "A gift of the path."}]
      resources: [{id: path-dice, name: Path dice, max: {2: 4, 10: 5}, die: d8, refill: short}]
  - kind: feat
    slug: sturdy
    name: Sturdy
    data: {desc: "Two more hit points per level.", hp_per_level: 2}
  - kind: race
    slug: test-lineage
    name: Test Lineage
    data: {ability_bonuses: {dex: 2, wis: 1}, size: Small, speed: 25, darkvision: 60,
           languages: [common, Test Tongue], traits: [Quiet Step], skills: [stealth]}
```

The sheet stores what the player decided: `advances` (an increase or a feat at an ASI level, or one owed with
`pending: true` until the player fills it through `POST .../advances`), `choices`
(`{cls, level, feature, choice}` for each named pick), `bonus_choices` (a race's ability choice), and the
extra `languages` and `tools`. A sheet carries `base_abilities: true` when its scores are base scores, which
the builder sets on every new character, so racial bonuses and the race's and background's skills apply on
top. A sheet stored before 6.6 doesn't have the flag and keeps its typed scores (P6-D8). A GM can switch the flag
on the sheet; the server then takes the race's bonuses off the stored scores (or puts them back), so the
derived numbers stay where they were.

### Importing your books (T6.32–T6.36)

The owner's own books can be read into private packs, so their monsters, spells, items, feats, subclasses,
races and backgrounds show up in the compendium and the sheets like SRD entries. From `software/`:

```
python -m dmsuite import <book.pdf or book.txt> --kind monster --pack my-monsters --campaign <folder>
```

`--kind` is one of `monster`, `spell`, `item`, `feat`, `subclass`, `race` or `background`. A PDF goes through
`pdftotext -layout`, and a text file is read as it is. The pack is written to `<folder>/packs/<pack>.yaml`
with `audience: gm`, so only the GM sees it until they change that. If the folder has no `campaign.yaml`,
one is written, marked private. A report goes beside the pack as `<pack>.report.txt`, listing what was read,
what was skipped and why, and what was guessed (an untitled block, a level taken from a class list).
`--dry-run` prints the report and writes nothing. Running it again replaces the pack in one step.
`--pages 12-40` reads part of a PDF (a text file needs form feeds between its pages for that), `--audience
all` shares the pack with players and prints a notice saying so, and `--class wizard` names the class for
subclasses whose group heading isn't an SRD term.

For spells, a PDF is also read through `pdftotext -raw` (T6.59). Some books set their class lists beside
pictures, and the layout mode keeps only the lists' headings, while the raw mode keeps the names in the
order they're stored. A spell is put on a raw list only when its whole name is there (case, spacing and a
hyphen at a line's end aside), so a name inside a longer one never counts. The raw lists give classes to a
spell the layout text left on no list, and add a class to one it put on some lists when the layout text read
no list for that class. Where the layout text read a list for the class and the raw one disagrees, the
layout reading stands and the report says so. Every class the raw text gives or adds is a line in the
report, and if `pdftotext -raw` fails the import goes on from the layout text with a warning. `--class-lists
FILE` (spells only) takes a YAML the owner writes, mapping a class to spell names (`wizard: [Fire Bolt,
Shield]`, a class the SRD lacks too). Its names match a spell exactly, or through one close spelling the
report names, and a name that matches no spell is a warning. The file is refused before the book is read if
it isn't such a mapping. The report ends with the spells still on no class list, ready to copy into one.

Subclasses are read by group: a heading the SRD names ("PRIMAL PATHS"), or the same heading in the singular
when the book has no plural one for that class. Within a group, a heading with text and no level starts a
block, and the blocks are sorted into subclasses by structure (T6.57, review J2). A sidebar or a headed
fragment folds into the subclass before it as a paragraph of its description, with any features it holds.
The signals are the level lines ("7th-level Oath of ... feature" names a subclass, "2nd-level paladin
feature" a class), features that start below the class's subclass level, a subclass with features at one
level so far, levels that run backwards, levels where the class gains no subclass feature, and whether a
heading shares a word with the one before. Two headings set in the same style ("Path of ..." twice) are
peers and never fold, unless their level lines name the same subclass, so a featureless one is dropped
alone. Every fold and drop is a line in the report.

Every pack load warns about keys nothing reads (T6.56), at the top of the file, on an entry, in its `data`
for its kind and inside the nested shapes the schema checks, and suggests a close key when one exists.
Nested shapes it doesn't check yet: a race's `ability_bonuses` items, a feat's `prerequisites` and
`ability_increase`, a spell's or monster's nested objects and a subclass's `spells_by_level`. The warnings
show in the pack status (`GET /packs`), the homebrew editor's save reply and the import report, and never
refuse an entry. A warning repeated across entries is one line with a count, a pack shows 200 lines at
most, and loads that show nothing (the editor's write, the importer's check) skip the pass (review J4).

An imported pack carries a top-level `imported: {book, kind}` key, which the loader reads past. A re-run
replaces only a pack with that mark. A pack made or edited in the homebrew editor loses the mark (an edit
drops it), and the import refuses to overwrite it unless `--replace` is given. Without `--audience`, a re-run
keeps the existing pack's audience, and the report says what the audience is whenever it's `all` or has
changed. Run imports while the server is idle: the importer doesn't take the server's write lock, so an
import landing in the middle of a homebrew edit to the same pack would lose one of the two.

The report also lists, as warnings, numbers a stat block contradicts (hit points that aren't the dice's
average, XP that doesn't match the challenge rating, a modifier that doesn't fit its score, an AC or attack
bonus outside the published range), with the value read kept for the GM to check. It lists every imported
entry whose slug matches a bundled SRD entry, because the pack's entry replaces the SRD one for the
campaign, and every slug another pack in the folder has too. A block or entry whose parse raises is
skipped with its page in the report, and the rest of the book is still read.

The command refuses to write anywhere inside a git repository, so a pack can't end up in this repo or any
other by accident. It checks the campaign folder, the `packs` folder, the pack file and the report with any
links followed, and `write_pack` repeats the check itself. The parsers are plain code in `dmsuite/importer/`, with no model in the loop and no book
text. Their tests use invented entries and the bundled SRD data, set as text by a helper and parsed back.
Each entry goes through the pack schema before it's written. An entry the schema refuses is skipped, with the reason in the report.

What it can't do:

- Scanned books are read through their text layer, with its misread letters and digits. The importer fixes
  the common ones against the SRD's vocabulary, but some names and phrases come through garbled. A
  stat block whose title isn't in the text layer gets a name from a nearby heading when one fits, or is
  called "Untitled Block Page N" for the GM to rename.
- Tables, sidebars and art captions are skipped or left as text. A subclass's features are split by their
  headings and the level each one names, and a heading with no level takes the level before it.
- A class list set as an image isn't in the text layer at all, so its spells come in with no classes and a
  warning, for the owner to fill in with `--class-lists`. A list the layout text loses but the text layer
  holds is read from the raw text, as above.
- Lair actions, regional effects, variant rules and anything not listed above stay out.

## 4. Phases

Each phase ends with something usable at the table and a recorded verification. Sizes are rough:
S is a few working sessions, M about a week of sessions, L two weeks or more.

### Phase 0: foundations (M)

- The package skeleton, SQLite with migrations, and accounts with invites and roles.
- Campaign folders, and an invented demo campaign for tests.
- The event log and resync, and the Svelte and Vite scaffold served by FastAPI.
- Chat and a dice roller with full notation (`4d6kh3`, advantage, `2d20kl1+5`).
- A `verify` skill that boots the app and drives a DM and two players in Playwright, and a local gate
  script that runs every check.

Exit: a DM and two players log in from three browsers, join a campaign, chat and roll, the server
restarts, and they reconnect to the same history.

### Phase 1: prepare (L)

- **Compendium:** SRD 5.1 import, search and filters, stat block and spell card rendering, a homebrew
  editor that writes private pack files.
- **Characters:** a 2014 sheet that computes every derived number, with attacks and spells as roll
  buttons. It tracks slots, hit dice, resources, inventory and currency, and helps with level-ups for
  SRD classes and private-pack subclasses. Players own their sheets and the DM sees all of them.
- **Codex:** read from the setting book in place (D-S12): entries by kind, with wiki links and backlinks,
  tags and full-text search. `:::secret`
  blocks show to the DM and not to players, and the DM reveals whole entries or single blocks. It also
  holds quests and clues with their status, handouts, and a calendar and timeline.
- **Encounter builder:** monsters from the compendium, XP budget against party size and level, saved to
  the codex for a session plan.

Exit: the Val'loh pack loads, and the DM writes an NPC, a place and an encounter that link to each other,
reveals part of the NPC, and a player sees only that part.

### Phase 2: the table (L)

- **Scenes** from mapgen output: the PNG, the grid from the `.dd2vtt`, a map library per campaign,
  switching scenes for everyone or for one player.
- **Tokens** with art, size, HP bar, conditions, ownership and the hidden flag, plus snap to grid, a
  movement ruler with 5e diagonals, pings, freehand drawing, a DM layer.
- **Initiative tracker** with rolls, ties, delay, round count and turn highlights on the map.
- **Rolls in chat** as cards (attack, damage, save, check), whispers to the DM, the DM rolling in secret.
- **Manual fog** by area, as now, plus handout reveal and a shared image pop-up.

Exit: a full 5e combat played remotely from first initiative roll to the last hit.

### Phase 3: vision and combat help (L)

- **Walls, doors, windows and lights** read from the `.dd2vtt`, and an editor for maps from elsewhere.
- **Server-side line of sight**, darkvision and light radii, fog that remembers explored areas, doors the
  DM or a player can open.
- **Combat help:** click an attack on a sheet or stat block to roll against a target's AC, then apply
  damage with resistances. Roll saving throws against a DC for a group of targets, and place area
  templates (cone, sphere, cube, line) that pick their targets. Track condition durations, temporary HP
  and death saves, and prompt for concentration checks when a caster takes damage.

Exit: a mapgen dungeon played with dynamic vision, where each player sees only what their character can.

### Phase 4: running sessions (M)

Broken into tasks T4.1–T4.14 in `docs/TASKS_dm_suite.md`, with decisions P4-D1 to P4-D9.

- **Session plan** page: scenes, encounters, maps, NPC quick references, a checklist, notes.
- **DM screen:** SRD rules quick reference, random tables (the campaign's own and SRD ones), name lists,
  in-world time, calendar and weather, rests, loot and treasure.
- **Session record:** the event log turned into a timeline, the DM's recap, a player-facing journal of
  what was revealed, and XP or milestone tracking.

### Phase 5: pipeline and polish (M)

- Render mapgen recipes from the app as a background job, with a map library per campaign.
- Universal VTT import and export, with a Foundry import check.
- Ambient audio playlists per scene.
- Backups and restore, a performance pass, sheets that work on a phone.
- Exporting codex entries to the print pipeline.

### Phase 6: the table's real tool (L)

Chosen by the owner on 2026-12-18 from a feature and UX audit made after Phase 5 (kept privately, since it
cites the owner's books). The suite's sheet is the table's live sheet, so sheet work is core.

- 6.1 Fixes: data loss, layout bugs, readable errors, connection loss, initiative entry, crits, advantage.
- 6.2 Look and layout: one visual system (palette, type, buttons), the table screen at full height with a
  combat rail, a roll toast on every tab, a turn banner.
- 6.5 and 6.6 A live sheet: spells known and prepared, class resources, features, equipment and attacks,
  feats and ability increases; pack classes, subclasses, feats and resources that carry mechanics.
- 6.3 Monsters in combat: stat blocks from tokens, targeted monster attacks, condition effects on rolls,
  group saves with advantage and auto-fail, recharge, legendary and lair tracking, spawning encounters.
- 6.4 Importers: the owner's own books read into private packs. The parsers are public code with no book
  text; what they produce lives only in private campaign folders.
- 6.7 Maps and extras: upload, grid alignment, status markers, member management, timers, private reveals.

### Phase 7: closing the audit (M)

What the Phase 6 audit rated as friction every session and no slice had taken (P7-D1): items and features that
change the sheet's numbers, the DM's between-fights tools, and a first night that needs no explaining. It ends
with a rehearsal of a whole evening. After it, new work comes from what the table runs into.

## 5. How it's verified

- **TDD** for every rules function, with property tests where inputs vary: modifiers, AC, slot tables,
  XP budgets, dice notation, and the per-viewer projection, checking that hidden data never appears in
  any player's state for generated scenes.
- **Differential tests** for line of sight: shapely visibility against a brute-force ray cast on random
  wall layouts.
- **End to end:** the `verify` skill runs the real app with the demo campaign and Playwright drives a DM
  and two players. Each phase adds its exit scenario to it, and it runs before every push.
- **Security checks:** a player socket fuzzed with DM-only events gets refused, and a player's received
  messages are scanned for any hidden token id or secret block text.
- **Performance check** (Phase 3 on): the 140x100 ft map with 30 tokens and six simulated players,
  measured message rates and frame times.
- **Privacy check.** The campaign-pack guard runs in the pytest suite before any push.

## 6. Risks

| Risk | Mitigation |
|---|---|
| Scope grows past what's useful | Phase exits are usable; the owner reorders phases at each boundary |
| Lighting and LOS are slow on big maps | Compute on wall changes and token moves only, cache per token, test against the performance target |
| A secret leaks to a player | Server-side filtering with tests that scan every outgoing message |
| Private canon reaches the public repo | Campaign folders outside the repo, refusal in config, the guard test, the pre-push scan |
| Home server exposed to the internet | Tunnel only, accounts, rate limits, no open ports, backups |
| SRD data licence or version mix-up | The first ingest task verifies the licence and version per file and records it |
| Two sessions editing one checkout | Worktrees per branch, as in the shared-checkout note |
