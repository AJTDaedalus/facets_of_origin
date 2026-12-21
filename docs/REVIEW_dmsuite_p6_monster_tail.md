# Review: Phase 6.10, monster and cleanup tail (T6.61 to T6.65)

Branch `feat/dmsuite-p6-monster-tail` at 322b7dd, compared with `origin/feat/lean-facets`. Line numbers are
under `software/dmsuite/`. "Reproduced" means a throwaway test showed it; the probe file was removed
afterwards. `tests/dmsuite/test_p6_monster_tail.py` passes (26 tests). The full gate and the browser flows
weren't run.

Q1 to Q3 share a cause. `campaign.id` is a plain SQLite integer key, so deleting the newest campaign hands its
id to the next one registered. Each place that remembers something by campaign id has to be found and cleared.
Never reusing an id (AUTOINCREMENT on `campaign`, or a stored high-water mark that registration picks above)
would close all three and whatever comes next. That is the fix I'd take, with the `forget` hooks kept as tidying.

## Q1. Important: a render still running for the deleted campaign writes into the new campaign's log

`server/routes/campaigns.py:267-272`, `table/renders.py:124`, `server/routes/maps.py:82`. Reproduced.

Delete doesn't touch `app.state.renders`. Queued and running jobs carry on, and when one ends `changed(cid, job)`
appends a `map.render` event under the old id and broadcasts it. In the probe, campaign 3 was deleted while a
render ran, a new campaign was registered as 3, and its first stored event (seq 1, audience `gm`) was the old
campaign's job with the recipe path `maps/private-lair.map.yaml`. `GET /map-renders` on the new campaign listed
the job too. The DM and co-DMs of the new campaign can be different people from the old one's. If the id hasn't
been reused yet, the append fails its foreign key and only logs a warning.

Fix: give `Renders` a `forget(cid)` that drops the campaign's history, marks queued jobs cancelled and kills the
running one, and register it in `forget_campaign`. `changed` should also ignore a job that has been forgotten.

## Q2. Important: the new campaign's status page lists the deleted campaign's codex paths

`server/routes/codex.py:52` and `:90-93`. Reproduced.

`forget` pops `books` and leaves `cleared`. In the probe a revealed entry `npcs/secret-villain` was removed from
the old campaign's book, the campaign was deleted and another registered with the same id. The new campaign's
`GET /codex-status` returned `"cleared_reveals": ["npcs/secret-villain"]`. Those paths are often spoilers in
themselves.

Fix: `cleared.pop(cid, None)` in `forget`. No test covers the codex or roll-table `forget`, so removing either
registration leaves the suite green; add one per cache.

## Q3. Nit: a request already past the role check can write a campaign row after the delete

`server/routes/campaigns.py:224-237` (and the same check-then-write shape for journal, audio, weather and
timers). Reproduced for macros.

`require_role` runs before the write is queued. KeyValue rows have no foreign key, so a save queued behind the
delete succeeds. With the writer held, a DELETE followed by a player's `PUT /macros` both returned 200 and left
`macros:1:3` in the table. A campaign that later gets id 1 inherits it, which is H13 again. The window is small.
Never reusing ids fixes it. Otherwise the writer could refuse a campaign-keyed row whose campaign is gone.

The delete itself has the same gap in miniature: `c` and the title are checked outside the write
(`campaigns.py:247-255`). Two deletes queued around a registration would remove the new campaign. Re-reading
the campaign and comparing the title inside `drop` costs two lines.

## Q4. Nit: a campaign with a title over 200 characters can't be deleted

`server/routes/campaigns.py:76`. Reproduced (201 characters gives 422 with the exact title).

Registration stores `str(data["title"])` with no limit, and SQLite doesn't enforce `String(200)`. A title with
leading or trailing blank lines from YAML block style would also be very hard to type. Raise or drop
`max_length` (the comparison is cheap), or trim and bound the title at registration.

## Q5. Nit: an incapacitated barbarian is told it can rage and act

`server/routes/table.py:816-818`, `table/initiative.py:119-121`. Reproduced with a stunned level 7 barbarian.

SRD 5.1 Feral Instinct applies only if you "aren't incapacitated". The log said "Brak is surprised, but has
Feral Instinct: entering a rage first lets them act normally this turn". The same line appears when no rage uses
are left. Check the PC's conditions (incapacitated, paralyzed, petrified, stunned, unconscious) when the turn
arrives and write the ordinary "loses the first turn" note. For spent rages, say so in the note, unless the
barbarian is already raging.

## Q6. Nit: a short rest in mid-fight forgets the lair action used this round

`rules5e/monsters.py:337` (`short_rest` starts from `end_of_combat`, which calls `forget_lair`). Read from the
code, not reproduced.

A party that splits, or a GM who presses the token's Short rest button during combat, clears `lair` and
`lair_was`. A second lair action can then be used in the same round, the previous round's pick can be repeated,
and an undo of the first one is refused. `long_rest` already did this through the party route. Keeping `lair`
and `lair_was` across a short rest is enough.

## Q7. Nit: odd digit strings crash the slot key and the migration

`rules5e/monsters.py:371-372`, `storage/migrations/versions/0014_campaign_keys.py:34`. Migration case
reproduced.

`"²".isdigit()` is true and `int("²")` raises. A GM posting `{"op": "use", "action": "slot:²"}` gets a 500, and a
`timers:²` row stops 0014 with `ValueError`, so the server wouldn't start. The app never writes such a key. Use
`isdecimal()`, or a `[0-9]+` match, in both places. The migration otherwise did the right thing on `timers`,
`timers:`, `timers:x`, `timers:-1`, `timers: 5` and unknown prefixes by leaving them alone.

## Q8. Nit: two of the new tests can pass without the thing they test happening

`tests/dmsuite/test_p6_monster_tail.py:344` and `:360`.

The slot and recharge leak test doesn't assert that any of its five `mop` calls succeeded or that the GM sees
their notes, so it would still pass if casting returned an error. Assert the statuses and one GM-side string
per secret. The prefix scan only matches `f"<prefix>:{cid}"` and `{campaign_id}`, so a key built with
`{conn.campaign_id}` or `{c.id}` slips past it (none does today).

## Checked and found sound

- Delete permissions: co-DM, player, spectator, a member of another campaign and a non-member are refused; the
  DM or an admin gets through only with the exact title.
- KeyValue matching is `<prefix>:<cid>` or `<prefix>:<cid>:...`, so ids that share digits and server-wide keys
  are safe. Every campaign-keyed prefix in the code today is in both lists. Migration 0014 keeps every row of a
  live campaign, and the database is copied aside before it runs.
- A socket can't join a room after the close loop: there's no await between its membership read and `hub.add`.
- The view, fog and wall caches are keyed by content or random revisions, so reused scene ids don't get stale
  shapes.
- Slot spending reads and writes inside the single writer, so two casts of the last slot can't both succeed.
  Players can't call the token ops, `slots` lives in `monster_state`, and the new notes are GM-only.
- Slots wait for a long rest and recharge actions come back on a short one, as the 2014 rules have it.
- The stat block remounts when the token changes, so the "cast at" pick doesn't carry over. New styles use
  palette variables.
- The diff adds no private paths or non-SRD book names.

## Outcomes

- **Q1 to Q3 (cause), fixed.** A campaign's id is never given out twice: deleting one records its id under a
  server-wide key, and registration picks above both that and the highest id in use. I took the stored mark
  over AUTOINCREMENT, which would have meant rebuilding the `campaign` table on live databases.
- **Q1, fixed.** `Renders.forget` drops the campaign's list, skips its queued jobs, kills the running one and
  announces nothing. It's called when the campaign is deleted.
- **Q2, fixed.** The cleared-reveals list goes with the book. A test fills every cache behind the delete hook
  and checks each one is emptied.
- **Q3, fixed as above.** A write queued behind the delete can still leave a row, but no later campaign will
  have its id. The delete reads the campaign and compares the title again inside its own write.
- **Q4, fixed.** The typed title has no practical length limit, and runs of white space count as one space on
  the server and in the box.
- **Q5, fixed.** An incapacitated barbarian gets the plain "loses the first turn" line with the condition
  named. With no rages left the note says so, since one who's already raging still acts.
- **Q6, fixed.** A short rest keeps the round's lair action. The end of the fight still clears it.
- **Q7, fixed.** The slot key, the lair key, the key-value lookup, the migration and the rules modules that
  read numbers from pack keys use `isdecimal()`.
- **Q8, fixed.** The leak test asserts each call worked and that the GM was told. The prefix scan also sees
  `{x.campaign_id}`, `{c.id}` and `{campaign.id}`.

All the new tests failed on 322b7dd first, apart from the two Q8 changes, which make existing tests stricter.
