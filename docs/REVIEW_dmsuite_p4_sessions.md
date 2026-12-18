# Review: DM suite Phase 4 slice A (T4.1-T4.3, sessions and plans)

Range `c6de73a..HEAD`. Probes live in `/tmp/claude-0/s/545933634910/scratchpad/review_p4a/test_probe.py`. "Confirmed" means I ran it; "reading" means I only read the code.

## Important

**S1. Deleting a session leaves its plan ticks, so a new session with the same number inherits them.** Confirmed.
`sessions.py` `delete` (line ~330) removes the row only. `plan-ticks:<cid>:<n>` stays in `KeyValue`, and the number is reused by the next auto-numbered create (`max+1`). Scenario: write plan `1.md`, tick "Recap last session", delete session 1, create a new session (it becomes 1 again). `GET /1/plan` returns "Recap last session" already done, and the title is the old plan file's. The new night starts with the last one's checklist state. Fix: delete the `plan-ticks` key in the same `save()` as `s.delete(g)`. Also clear it in `start` (ticks are night state). Decide separately whether the leftover `sessions/<n>.md` should survive. If it should, say so in the log.

**S2. `POST .../plan/ticks` returns 500 when `sessions/<n>.md` is not a readable file.** Confirmed.
`put_tick` (line ~272) catches only `FileNotFoundError` and `UnicodeDecodeError`. With `sessions/1.md` a directory, `IsADirectoryError` escapes. This is the "hand-edited file crashes a route" class. `get_plan` catches `OSError` and returns 409, so the two routes disagree. Fix: catch `OSError` in `put_tick` and answer 409 like `get_plan`.

**S3. `PUT .../plan` returns 500 when the campaign folder is gone.** Confirmed.
`p.parent.mkdir(exist_ok=True)` has no `parents`, and nothing catches `OSError` around mkdir or the temp-file write. A campaign whose folder was moved or deleted gives a `FileNotFoundError` traceback. A read-only filesystem or full disk does the same. Fix: wrap mkdir and the write in `try/except OSError` and answer 409 "the plan can't be written: ...".

## Nits

**S4. A saved plan is rewritten with mode 0600.** Confirmed (file at 0644 became 0600).
`tempfile.mkstemp` creates 0600 and `os.replace` carries that over. For a pack that is edited by other tools, or shared through a group-readable git checkout, this silently tightens permissions. It also replaces a symlink at `sessions/<n>.md` with a regular file (an in-folder link is allowed by the containment check). Fix: `os.chmod(tmp, existing_mode or 0o644 & ~umask)` before `replace`, or write via `NamedTemporaryFile` and copy the mode.

**S5. Front matter `session:` is never read or checked (spec T4.2).** Reading.
The task lists `session` (number) among the front-matter keys. `parse_plan` ignores it, so a plan copied to `3.md` with `session: 1` raises no problem. Add "front matter says session 1 but the file is 3.md" to `problems`, or drop the key from the spec.

**S6. Tests don't pin the visibility and containment rules they exist for.** Reading.
There is no test that a player's event feed and `GET /events` omit `plan.ticked` (I checked it by hand: the feed returned only `session.started` for a player, so the behaviour is right but unguarded). There is no test that `PUT /plan` on the in-repo demo campaign returns 409 (the read-only rule). The symlink test at test_session_plans.py:193 covers only a symlinked `sessions/` folder, not a symlinked `1.md` (I checked: 409 on GET, PUT and tick, so it holds). The restart test restarts the app but never covers a tick surviving it.

**S7. Duplicate checklist lines share one tick.** Reading.
Ticks are keyed by text (P4-D2), so two lines "- [ ] Roll initiative" toggle together. Likely acceptable, but the plan page could flag duplicate items in `problems`.

**S8. The plan page doesn't follow ticks or edits made elsewhere, and a failed tick leaves the box checked.** Reading.
`CampaignPage` bumps `sessionChanges` on `plan.ticked`, but `Sessions.svelte` reacts only by calling `load()` (the list), never re-reading the open plan. A co-DM's tick does not appear until the page is reopened. In `tick()` the checkbox is uncontrolled; on a failed POST the box stays in the new state while `item.done` is unchanged. Fix: on `changes`, re-fetch the plan when `current` is set and not editing, and reset `e.currentTarget.checked` in the catch.

**S9. Stale-response race in `open()`.** Reading.
`open(n)` sets `current = n` then awaits the plan fetch with no check that `current` is still `n`. Clicking session 2 and then 1 quickly can render session 2's plan under session 1's header, with working tick buttons that post to session 1.

**S10. "Add to table (hidden)" is not atomic and ignores existing tokens.** Reading.
`addToTable` posts one token per monster in sequence starting at the top-left cell. A failure partway leaves half the encounter on the map with an error message, and a second click adds the full set again. Tokens can also stack on whatever already sits in row 0. Acceptable for T4.3, but worth a line in the log.

**S11. Planned session titles are visible to players.** Reading.
`listing` gives players the title of every planned session. The task says the tab lists sessions for everyone, so this follows the spec. A DM who titles a planned night "The Duke is the Traitor" spoils it. Consider showing players "Session N" until the session starts.

**S12. `ended` is terminal.** Reading.
An accidental End cannot be undone (`start` requires `planned`), and the next events go untagged. Tested as intended ("ended is final"). Mention in the UI, or allow reopening if no other session is running.

## Pre-existing

**S13. `app.state.codex_book` and `app.state.encounter` are set as a side effect of route building, so `sessions.build` depends on build order in `main.py`.** Reading.
It works today because they are read per request, not at build time. A missing attribute would be an `AttributeError` 500.

## Checked and fine

- Visibility: plan, ticks, quick references and secrets are behind `require_role(GM_ROLES)`. Player, spectator and outsider get 403 (tested). `plan.ticked` is audience `gm`, and a player's event list contains only `session.started` (confirmed by running). `session.started` and `session.ended` carry only number and title.
- Event tagging: `append` is the only place events are created, and every writer goes through it. `start` flushes the status change before appending, and `end` appends before ending, so both events carry the session number. Verified by reading all `append(` call sites and by `test_events_are_tagged_only_while_a_session_runs`.
- One running session: the partial unique index in both the migration and the model, plus the explicit pre-check; a lost race becomes 409 through `IntegrityError`. All state changes run on the single writer.
- Path escapes: symlinked `sessions/` folder and symlinked `<n>.md` both give 409 on GET, PUT and tick (ran it). Plan files are named from an int, so no traversal through `n`. Encounter slugs are checked against `SLUG` before any path is built. In-repo campaigns are refused in `put_plan` after the resolve.
- Hand-edited plans: broken YAML, wrong types, BOMs and CRLF are reported as `problems` without losing the body; PUT refuses a plan that wouldn't parse (422). Unresolvable scenes, encounters and links are listed, not dropped.
- Atomic write: temp file in the same directory, `os.replace`, cleanup on error, under a lock.
- Migration 0010 matches the model, keeps old events (tested), and the downgrade drops the column and table.
- Client reaction to new events: `session.*` and `plan.ticked` bump `sessionChanges`, and `session.started`/`ended` render in the log.
- Notes are rendered with markdown-it with HTML off, so plan text can't inject markup.

## Outcomes

- S1 fixed: deleting a session removes its ticks (`test_s1_...`).
- S2 fixed: a tick on an unreadable plan answers 409, as reading it does (`test_s2_...`).
- S3 fixed: a plan write that fails on disk answers 409 (`test_s3_...`).
- S4 fixed: a saved plan keeps its file's mode, and a new one is 0644 (`test_s4_...`). Replacing an
  in-folder symlinked plan with a plain file is left as it is.
- S5 fixed in the spec: the file name gives the number, so T4.2 no longer lists a `session` key.
- S6 fixed: tests for players never getting `plan.ticked`, a symlinked plan file, and ticks across a
  restart. The read-only demo campaign was already covered by `test_demo_campaign_in_the_repo_is_read_only`.
- S7 fixed: a duplicate checklist line shows once and is reported (`test_s7_...`).
- S8 fixed: the open plan refetches on `plan.ticked` and session events unless it's being edited, and
  a failed tick puts the box back.
- S9 fixed: a plan answer for a session no longer open is dropped.
- S10 left: adding an encounter isn't atomic. Noted in the log; the DM sees the error and the tokens.
- S11 fixed: players see "Session N" for a planned session until it starts (`test_s11_...`).
- S12 left: ending a session is final, as T4.1 intends. Revisit if it bites at the table.
- S13 left: build-order coupling through `app.state`, read per request.
