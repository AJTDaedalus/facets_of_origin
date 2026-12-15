# BRIEF: the 5e DM suite and online tabletop

Brain-tier output, 2026-12-15. The inventory this rests on is `docs/RESEARCH_dm_suite_inventory.md`.
The architecture and phases are in `docs/DESIGN_dm_suite.md`, and the first phase's tasks in `docs/TASKS_dm_suite.md`.

## Problem

The owner writes and runs their own D&D 5e campaigns (2014 rules at their table) and wants one self-hosted
suite to write a campaign in, prepare sessions with, and run those sessions online with remote players.
Today the pieces are scattered:

- The web app in `software/app/` runs Lean Facets (2d6), not 5e, and keeps almost nothing across restarts.
- Map building works well (`software/mapgen`, the `/build-map` skill) but its output is only half used.
  The app's map board shows the image and tokens, and ignores the walls, doors and lights in each `.dd2vtt`.
- Campaign material lives as Markdown prose with no structure behind it. An NPC, a location and the
  encounter that uses both can't be linked, searched or revealed to players piece by piece.
- There's no 5e data in the repo beyond 61 trimmed monsters and a list of spell names.

## Owner decisions (2026-12-15)

| Question | Answer |
|---|---|
| How games are played | Remote only. Every player joins from their own browser. Voice runs in Discord or similar. |
| Tabletop scope | Our own tabletop: maps, tokens, fog, line of sight, initiative. Exports to other tabletops are a bonus. |
| Hosting | Self-hosted at home, on the owner's machine. |
| First campaign | The Val'loh 5e setting, which is private and loads as a private campaign pack. |

## Goals

1. **Write the campaign in the suite.** A campaign codex holds NPCs, locations, factions, items, lore,
   quests and handouts as linked entries, each with DM-only secrets and player-visible parts.
2. **Prepare sessions quickly.** Session plans gather scenes, encounters, maps, NPC quick references and
   notes. An encounter builder works from monsters, CR and party level.
3. **Run 5e (2014) online.** Character sheets that do the arithmetic, an initiative tracker, rolls from
   sheets and stat blocks, conditions, concentration, death saves and rests.
4. **A real tabletop.** Maps from mapgen with walls, doors and lights; dynamic line of sight; fog that
   remembers what was seen; tokens, measuring, templates, pings.
5. **Nothing lost on restart.** Campaigns, sessions, table state and logs persist, and a crash or a
   dropped connection costs nothing.
6. **Private stays private.** The suite is public GPL code. Campaign content and any non-SRD rules text
   never enter the public repo.

## Non-goals (for now)

- Voice or video. Discord does that.
- Bundling content beyond the SRD 5.1 (CC BY 4.0). The owner's PHB, Xanathar's and Tasha's content goes
  only into their private packs, typed in or imported by them.
- The 2024 rules. The engine is built for 2014 with room to add 2024 later.
- Moving Lean Facets onto the new suite. The Facets app keeps working as it is. A later brief can port it
  once the core has settled.
- Public multi-tenant hosting, mobile apps, or importing from D&D Beyond (its terms forbid scraping).
- An LLM in any core path. The owner prefers low token cost, so any AI helper comes later, stays
  optional and is off by default.

## Approach

**A new application beside the Facets app, not a retrofit of it.** The current app is built around
Facets rules (exchange combat with no initiative, Facets characters) and keeps its state in memory.
Teaching it 5e and persistence would mean rewriting most of it while keeping Facets working through the
change. A new package, `software/dmsuite/`, starts clean and borrows proven parts: the FastAPI and
WebSocket patterns, the per-viewer state projection, invite links, the rate limiting, and the mapgen
output it already loads.

Rejected: extending `software/app/` (too entangled with Facets, and risky for the Facets table); building
on `software/facets_d20/` (a 5e variant with house rules, made for simulation); adopting Foundry with
our own modules (the owner chose an own tabletop, and Foundry's licence and update churn would set the
pace).

**Tool and library decisions** (reasons in DESIGN):

| Layer | Choice |
|---|---|
| Server | Python 3.11+, FastAPI, one WebSocket per client, pydantic models |
| Storage | SQLite (WAL) through SQLAlchemy 2 with Alembic migrations for live state and accounts; campaign content as Markdown files with YAML front matter in the private campaign folder, indexed into SQLite for search |
| Frontend | TypeScript, Svelte and Vite, built to static files that FastAPI serves |
| Tabletop canvas | PixiJS (WebGL) for map, tokens, fog and lighting |
| Line of sight | Computed on the server with shapely from the map's walls, so a player's browser never receives a token it can't see |
| 5e data | SRD 5.1 JSON from the open-source 5e-database project, bundled with attribution |
| Browser tests | Playwright, required (no longer skipped when missing) |
| Remote access | Cloudflare Tunnel for HTTPS to the home machine |

## Robustness

- **Privacy.** The app refuses to use a campaign folder inside the public repo. The existing private-canon
  scan gains the campaign pack paths, and the demo campaign used by tests is invented and generic.
  Hidden tokens, DM notes and secret text are filtered on the server, not hidden in the browser.
- **A home server on the internet.** Real accounts (hashed passwords, invite-only sign-up), HTTPS only
  through the tunnel, rate limits on login, no open ports, and a backup script for the database and the
  campaign folder.
- **Remote play over home upload.** Map images are cached in the browser by hash and sent once. Table
  updates are small diffs with a sequence number, so a client that drops out resyncs from where it left
  off.
- **Scope.** This is a large build. Each phase ends with something the owner can use at the table, so
  value arrives early and the plan can stop or change direction at any phase boundary.
- **Parallel sessions.** Other Claude sessions share the checkout, so all of this work happens on
  branches in separate worktrees.

## Constraints and open questions for the Planner

1. Pick the visibility model per feature: which state the server filters, and which the browser only hides
   for convenience (DESIGN has a first answer).
2. Decide how much 5e automation Phase 3 attempts. Attacks, damage, saves and conditions are in scope;
   automating every spell effect isn't.
3. **Resolved 2026-12-15:** the Val'loh pack lives in a `suite/` folder beside the setting book, in the private series
   repo next to the setting book.
4. **Resolved 2026-12-15:** the setting book is the single source of truth. The codex reads the book's
   Markdown in place and never keeps its own copy of book text. Suite-only material (session plans,
   encounters, reveal state, table notes) lives in the pack folder and links to book entries by path and
   heading.
