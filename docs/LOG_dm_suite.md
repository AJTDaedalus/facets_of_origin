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
