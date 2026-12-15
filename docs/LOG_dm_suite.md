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
