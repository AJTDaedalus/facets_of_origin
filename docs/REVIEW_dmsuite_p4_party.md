# Review: DM suite P4 party commit (06c8963), rests, loot, XP and milestones

Scope: `git diff origin/feat/lean-facets..HEAD` (T4.8 to T4.10). The rules code matches the 2014 PHB on the points I checked (long rest hit dice, the 0 HP rule, temp HP, exhaustion, pact slots, hit die clamping). The handlers do their read-modify-write inside `db.write`, `db.write` rolls back on any exception (`storage/db.py:58`), and every sheet change goes through `store()`, which bumps the version. I found no atomicity or version bug there. The two real problems are authorization and privacy. A player can still create a character with any `xp` and `levels_granted`, which the PUT guard was meant to prevent. And the `xp.awarded` event, which goes to everyone including spectators, publishes every recipient's XP total although sheets are owner/GM-only. The rest are edge cases and test gaps. Tags: 2 Important, 11 Nit, 1 Pre-existing. Confirmed items below were reproduced with a throwaway test against the repo fixtures (since deleted).

## Important

**P1. Important. A player can create a character with any `xp` and `levels_granted`.**
`characters.py:76-95` (`create`) parses the raw dict with `parse(raw, look)` and stores it; the new check at `characters.py:105-106` is only in `edit`. Reproduced: `POST /characters` as a player with `{..., "xp": 99999, "levels_granted": 5}` returns 200 and the sheet holds both values. Scenario: in an `xp` campaign a player makes a new PC with 99999 XP, and the GM's Party table shows "level ready". In a milestone campaign the Level up panel announces five granted levels. P4-D10 says only the GM sets these fields, and `test_players_cannot_award_or_set_their_own_xp` covers only PUT. Fix: for non-GM creators, zero both fields before `settle` (or reject non-zero with 403), and add the test.

**P2. Important. `xp.awarded` leaks every recipient's XP total, and the remainder, to all members including spectators.**
`party.py:374-375` appends the event with audience "all" and `chars: [{id, name, gained, xp, ready}]`, `remainder`, `total`. Sheets are readable only by the owner and GMs (`characters.py:45-46`), and `GET /party` is GM-only. Reproduced: a spectator's `GET /events` shows `'xp': 301` for Aria. Scenario: player B reads player A's total XP and the GM's undistributed remainder from the log. The task text says only that XP is "an event for the journal"; nothing requires totals in it. Fix: put `total`, `each`, `encounter` and names in the "all" event, and drop `xp`, `remainder`, and probably `ready`, or send the full row only to GMs. (`loot.awarded` going to everyone is stated in T4.9, so I did not flag it.)

## Nit

**P3. Nit. A 4301-digit number in a loot line gives a 500.** `advancement.py:160` and `:166` call `int()` on `\d[\d,]*`. Reproduced: `POST /loot/parse` with `"9"*5000 + " gp"` raises `ValueError: Exceeds the limit (4300 digits)`. `ParseBody.lines` caps the count (200) but not each line's length (`party.py:43`), and the `min(10**9, ...)` clamp comes after the `int()`. Scenario: a pasted blob of digits breaks the parse button with an unhelpful error. Fix: cap each line (the encounter validator uses 200) or limit the regex to `\d{1,10}`. The regexes themselves are linear: both are anchored, `_JOIN` always advances `pos`, and `_QTY` ends in `.+` under `fullmatch`.

**P4. Nit. An award that nobody receives still succeeds, bumps versions and logs an empty event.** `party.py:309-314`: 2 cp split between 2 PCs gives `each = {}`, `remainder = {cp: 1}`; the check `coins and not body.split` passes. Reproduced: the response is `{'shares': [], 'remainder': {'cp': 1}}`, and an empty `loot.awarded` is appended and broadcast; the loop at `:326-334` also calls `store` for each PC with no change, which bumps their versions and so makes any open edit by a player fail with 409. The log line renders as "loot" followed by nothing. Fix: skip `store` when `g` is empty, and 422 or skip the event when `shares` is empty.

**P5. Nit. Silent clamps are not reflected in the response or event.** Coins clamp at 10^9 (`advancement.py:139`), merged item quantity at 9999 (`:178`), XP at 10^7 (`party.py:369`). Reproduced for qty: awarding 9999 "Rope" and then 5 more reports `qty 5` in the event and 200, while the sheet stays at 9999. In practice the 10^9 and 10^7 cases need very large numbers, but the qty case is reachable by stacking arrows. Fix: refuse with 422 when the merge would clamp, as the 200-item overflow already does.

**P6. Nit. A stale sheet PUT by a player gets a misleading 403.** `characters.py:105-106` compares the posted `xp`/`levels_granted` to the stored sheet, before the version check at `:113`. Reproduced: the player loads the sheet, the GM grants a milestone, the player saves any edit (say HP) and gets 403 "XP and granted levels come from the GM" instead of the 409 "reload it". The `Edit` flow sends the whole sheet, so every GM XP award or grant makes the next save from an open sheet fail this way, and the message doesn't tell the player to reload. Also `old` is read outside `db.write`, so the comparison can be against a sheet that is already superseded (no escalation is possible, because the version check still runs). Fix: do the XP comparison inside `save`, after the version check, or return 409 when `body.version` is stale first.

**P7. Nit. Hit dice can be spent at 0 HP.** `rests.py:62-77` only refuses the dead. A dying or stable PC at 0 HP, unconscious under the PHB, can have a player spend dice, heal above 0 and reset death saves (`sheet.py:139-140`). The function does not touch the `conditions` list, so an "unconscious" condition set by the GM would stay (not confirmed with a test). PHB 2014 does not let an unconscious creature take the actions a short rest involves. At minimum this deserves a decision note, since P4-D5/D11 are silent.

**P8. Nit. `spend_hit_die` treats `hp.current is None` as 0.** `rests.py:73`. Reproduced with a direct call: a sheet with `current=None` and max HP 28 ends at 5 HP, a loss. The API always settles `None` to max HP before saving (`sheet.py:272`), so only a legacy sheet in the DB could reach it. The same `or 0` appears at `rests.py:37` and `:43`, where it just reports a wrong `hp_regained`.

**P9. Nit. One sheet that no longer validates blocks the whole batch.** `sheet_of` raises 409 inside the write (`party.py:99-103`), so `/rest`, `/xp`, `/milestone` and `/loot/award` roll back for every ticked PC. The Party UI avoids this by filtering `broken` rows from `chosen`, but only if `/party` reported them; a sheet that breaks between the poll and the click (or a crafted API call) blocks the rest. The 409 names the character, so it is recoverable. Mentioned because the task asked.

**P10. Nit. Malformed KV `rest:{cid}` JSON that parses to a non-dict gives a 500.** `open_rest` (`party.py:121-126`) catches `ValueError` only. A value such as `[1]` passes `not cur`, then `cur.get("chars")` in `hit_die` (`:220`) raises `AttributeError`, and `cur["chars"]` in `rest_state` (`:197`) raises `TypeError`; `/party` returns the list as `rest`. Only the server writes this key, so this needs a corrupted DB. Fix: `return v if isinstance(v, dict) else None`.

**P11. Nit. Item merging drops the new item's notes and weight.** `advancement.py:176-178`: if the PC already has "Potion of healing" (or the same-named item the GM tagged `uncommon magic item` via the Party UI), the award only adds quantity, so the notes are lost and the player can't tell the stack from the plain ones. Case-insensitive merging itself is fine.

**P12. Nit. Party tab state is lost on tab switch, and any token event reloads the party and rest panels for everyone.** `CampaignPage.svelte` renders Party in `{:else if tab === "party"}`, while the map is kept in a hidden div, so a half-built loot parcel (coins, items, ticked PCs) disappears when the GM looks at the Table tab. Separately, the `partyChanges` regex includes every `token.` event (`CampaignPage.svelte:99`), so each token move triggers `GET /party` (derives every sheet) on the GM client and `GET /rest` on every client, since `RestPrompt` is mounted for all roles. The `token.` match is needed for HP changes, but `token.moved` is not. Fix: keep Party mounted and hidden like the map, and narrow the regex.

**P13. Nit. No in-flight guard on Party and RestPrompt buttons.** `Party.svelte` `act()` (`:58-61`) lets a double click on Long rest send two rests: 16 game hours, exhaustion reduced twice, two events. `RestPrompt.svelte` `spend` does the same; the second call usually gets a 409 once dice run out, but otherwise burns a second die. Also `last` in RestPrompt survives the rest closing, so a stale "rolled 6 + 2" can reappear on the next rest for the same PC (`:229` only resets it on campaign change).

## Pre-existing

**P14. Pre-existing. Hit dice and rest windows are not enforced against the player.** `PUT /characters/{id}` lets a player edit their own `hit_dice_used`, `hp`, `resources`, `slots_used` and `exhaustion` (only classes and, now, xp/levels_granted are guarded), so the short-rest window in P4-D11 only gates the convenient route. Not introduced here, and P4-D10 accepts self-service sheets, but worth knowing when reading "keeps hit dice from being spent outside a rest".

## Checked and fine

- Long rest (`rests.py:26-45`, `core.py:177-189`): half of total max hit dice rounded down, minimum 1, largest dice first, capped by room; HP to max; temp HP 0; slots, pact slots, short and long resources reset; death saves cleared; exhaustion minus one; refused at 0 HP or dead. The 0 HP check is on the HP before the rest, as the PHB says.
- Short rest: pact slots and short-reset resources only. `spend_hit_die`: heal `max(0, roll + con)`, capped at max HP, can't go below the current HP, temp HP untouched, a used die can't be reused, `left` computed from `hit_dice_used` (a stale die type not in the class gives a 409).
- Authorization: `/party`, `/rest`, `/rest/finish`, `/loot/*`, `/xp`, `/milestone` are GM-only; `/rest/hit-die` requires the owner or a GM, and the membership check in the `rest:{cid}` list runs before the owner check (a non-owner learns only that the PC is, or is not, in the window). `GET /rest` hides HP and dice for PCs the caller doesn't own, including from spectators. `chars_of` rejects other campaigns' characters and dedupes ids (`party.py:91-97`), and `/loot/award` dedupes `split` before dividing.
- Atomicity: all sheet changes, the KV window, the clock move and events are inside one `db.write`; 409 or 422 raised after earlier `store()` calls roll everything back (inventory overflow, a broken sheet). Events are broadcast only after commit. Concurrent hit-die calls serialize on the single writer thread and each re-reads the sheet.
- `advancement:` that isn't a string, or a mapping or list in `campaign.yaml`, falls back to milestone with a problem message (`advancement.py:185-191`; `campaign_meta` already returns `{}` for a non-dict file).

## Test gaps (behaviour in the spec or the task list with no test)

1. A player creating a character with `xp`/`levels_granted` (P1).
2. Event audience and contents: no test asserts what a spectator or another player can read in `xp.awarded`, `rest.taken` or `rest.hit_die` (P2).
3. Duplicate ids in `chars`/`split`/`items.to`, over HTTP (the dedupe code exists, `party.py:92,317,321`).
4. A sheet that doesn't validate: `/party` `broken` row, and the 409 with nothing changed on `/rest`, `/xp`, `/milestone`, `/loot/award`.
5. Limits: coins at 10^9, an inventory at 200 items (422 and no PC changed, including earlier ones in the same award), merged quantity past 9999, a loot line over the cap or with 4300+ digits (P3), an encounter `loot:` list at 100 lines or a 201-character line.
6. A GM spending another PC's hit dice, and a PC outside the open window (`body.char not in cur["chars"]`).
7. `/rest` GET as a spectator; malformed or non-dict `rest:{cid}` (P10).
8. The mode switch in the T4.10 test list: `milestone` to `xp` with granted levels pending, and the reverse. No test sets the mode twice.
9. The level-up preview's `advancement` block when not ready, and `levels_granted` never going below 0 when a player levels with none granted (the code uses `max(0, ...)`, `characters.py:185`).
10. Long rest for a PC who is in the initiative tracker but whose rest has no benefit (`leave_combat` still removes it, `party.py:175`), and a short rest for a PC at 0 HP (P7).
11. Frontend: `RestPrompt` has no component test, and the e2e flow does not cover a second player or a spectator seeing no prompt.

## Outcomes (2026-12-18)

- **P1 fixed.** Creating a PC as a player with `xp` or `levels_granted` set is refused (403), as an edit
  already was. Test `test_p1_players_cannot_create_a_pc_with_xp_or_granted_levels`.
- **P2 fixed.** The public `xp.awarded` event carries each PC's name, the XP gained and whether a level
  is ready. The totals and the remainder go only in the GM's response. Test `test_p2_the_public_xp_event_has_no_totals`.
- **P3 fixed.** Counts in loot lines are capped at 16 characters for coins and 8 for item counts, so
  `int()` never sees thousands of digits. A line that doesn't fit becomes a single named item. Test
  `test_p3_huge_numbers_in_loot_lines_do_not_crash`.
- **P4 fixed.** An award in which no one would receive anything (the coins don't divide and there are
  no items) is refused with 422 and changes no sheets. Test `test_p4_an_award_that_gives_nobody_anything_is_refused`.
- **P5 left.** The clamps are far past any real parcel or XP total, and a refusal there would add a
  second error path for no table benefit.
- **P6 fixed.** The version check runs before the XP guard, so a stale edit gets 409 and the message to
  reload. Test `test_p6_a_stale_player_edit_gets_409_not_403`.
- **P7 left.** The 2014 rules don't forbid spending hit dice at 0 HP, and many tables allow it, so the
  DM decides by whom they include in the short rest. Recorded here, not as a rule.
- **P8 left.** Only a sheet saved before HP were settled could have `None`, and treating it as 0 is
  the safe reading.
- **P9 left as designed.** A batch is one transaction: one broken sheet refuses the rest with that
  PC's name, and nothing is half-applied.
- **P10 fixed.** A rest record that isn't an object with a list of ids reads as no open rest. Test
  `test_p10_a_bad_rest_record_reads_as_no_rest`.
- **P11 fixed.** Merging items with the same name keeps both notes. Test `test_p11_merging_keeps_new_notes`.
- **P12 partly fixed.** The party list and rest prompt reload only on rest, loot, XP and level events,
  not on every token change. The loot parcel still clears when the GM leaves the tab, the same as
  other tabs' unsaved input.
- **P13 fixed.** The Party tab and the rest prompt send one request at a time.
- **P14 pre-existing, left.** Players edit their own sheets freely by design (P1 decisions). The rest
  window governs the guided hit-dice flow, not hand edits.
