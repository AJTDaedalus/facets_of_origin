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
