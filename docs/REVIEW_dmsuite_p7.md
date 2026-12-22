# Review: DM suite Phase 7 (T7.1 to T7.18)

Reviewed `origin/feat/lean-facets..6c1cafe` on 2026-12-22. "Reproduced" means a throwaway script or test against
the real code, kept outside the repo. "Read" means it comes from the code alone. The full gate and the browser
flows weren't run by this review. How PR #88 writes pack, encounter and session files was left out.

I found no new route that lets a player do a GM's job, and no secret reaching a player apart from an item's slug (R12).

## Important

**R1. A deeply nested pack file kills the server process (reproduced).** `compendium/packs.py:134`. The switch to
`CSafeLoader` moves YAML's recursion from Python to C. A 10 KB pack holding `entries:` and 5,000 nested `[`
overflows the C stack, and the process exits with no exception and no log line. With the old loader the same file
raised `RecursionError`, which `_read_pack` doesn't catch either, but the server lived. 3,000 levels still load. Packs
are read whenever a campaign opens, so one bad downloaded or generated pack takes every campaign down again after
each restart. Fix: scan nesting depth with `yaml.parse(text, Loader=CSafeLoader)`, which streams events and doesn't
recurse, and refuse the pack past about 100 levels. Catch `RecursionError` in `_read_pack` as well, for the fallback
loader.

**R2. The sheet's inventory offers items that saving then refuses (reproduced).** `web/src/components/Inventory.svelte:33`.
T7.18 added `shared=true` to the pickers for a sheet, and this search didn't get it. A GM who types a GM-only pack's
item sees it in the list, picks it, and gets 422 `unknown item '...'` from `check_references`. The typed name has been
cleared by then. The log says every imported pack is GM-only today, so this happens for each item from the owner's
books. The same item through the loot award returns 200. Fix: add `&shared=true` to the search. If a GM should be able to
link such an item, let `check_references` accept from a GM what the award accepts.

**R3. Exported sheets don't come back as they were (reproduced).** `server/routes/characters.py:107`, with `:147` and
`:149`. Import goes through `create`, which calls `settle(new=True)` and clears `class_resources_used`. A fighter at 5 of
28 HP with Second Wind spent has both in the file and comes back at 28 HP with nothing spent, and `dropped` is empty, so
the page says nothing. `test_a_sheet_goes_out_and_comes_back_the_same` passes because its character is fresh. Fix: on
import keep the file's HP (clamped, as `settle(new=False)` does) and its spent uses, or list both in `dropped`. Run the
round-trip test on a hurt character who has spent something.

**R4. A character holding a GM-only item can't be imported, even where it was exported (reproduced).** Same route. The
award may link a GM-only item (R2). Export writes its slug, and import refuses the whole sheet with `unknown item
'cursed-ring-of-doom'`. The player can't fix that without editing JSON, and it's likely when a sheet moves to a table
without the pack. Fix: on import, unlink an inventory item the campaign doesn't know, keep its name and notes, and name it
in `dropped`.

**R5. "Open as a fight" reads distances and times as monster counts (reproduced).** `table/fights.py:123`. `UNITS` is
checked only when a count finds no monster. When a monster's name follows within three words, the number is taken
whatever it measured:

| Text | Read as |
|---|---|
| A camp 30 feet from bandits | 30 bandits |
| 2d4 hours before wolves arrive | 7 wolves |
| 10 minutes later wolves | 10 wolves |
| 4 gp and wolves | 4 wolves |
| DC 13 wolf | 13 wolves |

Nothing is said about it, because the count "matched". Related misreadings are "1-3 goblins" and "a dozen goblins", which
each give 1. Fix: drop a pending count when the word after it is a unit, when the word before it is "DC", or when a word in
`STOP` comes between it and the name. Read "dozen", and list a range as unmatched. Add these lines to the parametrised test.

**R6. Bonuses to saving throws don't reach death saves (reproduced).** `server/routes/table.py:2943`. A death save is
a saving throw, so a Cloak or Ring of Protection, Luckstone and similar add to it, and Diamond Soul adds proficiency. The
route still rolls a bare `d20`. A dying character wearing an attuned Cloak of Protection who rolls 9 is told "failure"
where 10 succeeds. The gap was harmless until T7.2 made `saves` a number the sheet applies. Fix: have `derive` give a
`death_save` bonus (the `saves` total, plus the proficiency bonus for Diamond Soul) and roll `d20+N`, judging 1 and 20 on
the natural die as now. Aura of Protection drops out by its own "conscious" condition.

**R7. The public files held numbers that looked like the DMG's (read).** `docs/DESIGN_dm_suite.md`,
`rules5e/encounters.py`, `tests/dmsuite/test_p7_desk.py` and `tests/dmsuite/e2e/e2e_flow.py`. P7-D2 and T7.6 say the code,
docs and tests hold none, and DESIGN calls its example invented, but some multipliers and the party cut-offs matched the
2014 table as I remember it. The DMG isn't on this machine, so I couldn't check a copy. Fix before the push, since history
keeps them: use values that can't be mistaken for it.

## Nits

**R8. A huge number in `encounter_rules.yaml` breaks the encounter list (reproduced).** `rules5e/encounters.py` in
`_number`, `server/routes/encounters.py:137`. `math.isfinite` raises `OverflowError` on a 401-digit integer, which `rules()` doesn't
catch, so `GET /encounters` is a 500 instead of the named problem. Fix: bound numbers to 10 million or so in `_number`.

**R9. A 4,500-digit number sent to `/encounters/read` is a 500 (reproduced).** `table/fights.py:77`. Python refuses to
convert it. The route is GM-only. Fix: treat a number over 6 digits as no count. The "any text is read without error"
property test doesn't generate one that long.

**R10. Turning the clock back and forward recharges items (reproduced).** `server/routes/codex.py:516`. At 08:00 with 3
charges spent, going back 3 hours and forward 3 passes 06:00 a second time and refills the item. A GM correcting an
overshoot gives the party a free dawn. Fix: keep the latest dawn already counted in KeyValue and count only later ones.

**R11. A quest's status is lost when the book folder is missing for a moment (reproduced; root cause pre-existing).**
`server/routes/codex.py:133`. Renaming the book folder, refreshing, and renaming it back leaves a "done" quest at the
book's "open", and the status page doesn't list it. A sync tool or an unplugged drive does the same. Reveals have always
behaved this way, and quest status now shares it. Fix: skip `forget_vanished` when the root folder doesn't exist, and list
cleared quest paths.

**R12. A GM-only item's slug reaches the player (reproduced).** The stored sheet is sent whole, so an item shown as
"Plain Ring" carries `slug: cursed-ring-of-doom` in the player's JSON and export. It needs a pack whose slug says more than
its name, or a GM who renames the entry. Fix: for non-GMs, send a placeholder for a slug `Lookup` can't resolve and restore the
stored one on save.

**R13. Halving a two-type hit loses a point (reproduced).** `server/routes/table.py:909`. With the GM's ×½, a hit of 5
piercing and 5 fire applies 4, because each part is floored. Halving the hit gives 5. The reply and the
`damage.applied` event also say `multiplier: 1` for it. Fix: with an explicit multiplier, sum first and multiply once.
Without one, keep each part meeting its own defences.

**R14. Mage Armor cast on someone else goes on the caster (reproduced).** `rules5e/play.py:486`. `plan_cast` with a target
still sets the caster's `mage_armor`. The sheet's cast dialog offers no target for this spell (`aims` is false), so casting it
for a rogue raises the wizard's AC until someone unticks it. T7.4 says "with no target". Fix: skip it when `targets` is given,
and let the dialog ask "on yourself?".

**R15. Who's here can end up stale (reproduced on the hub).** `server/ws.py:237`. If a client's queue is full when
presence is told, `push` kills it, which tells the new list from inside the loop. The outer loop then goes on sending the
old one. With four clients and the first stalled, the last message two of them could get is `[1, 2, 3, 4]` after 1 has gone,
and it stays until the next change. Fix: stop the loop when `self.present[campaign_id] is not now`.

**R16. A half-elf is told they picked too many skills (reproduced).** `rules5e/builder.py:89`. Skill Versatility gives
two skills of choice that `granted_skills` doesn't know about, so a legal half-elf bard sees "A Bard picks 3 skills; 5 are
picked." It's advice only. Fix: add a race's skill choices to the allowed count and the list.

**R17. The first finger of a pinch still draws walls (read).** `web/src/components/MapView.svelte:516`. Pings and spawns
wait for the finger to lift, but `wallDown` runs at once, so pinching with the walls tool adds a light, or a wall when a chain
is open. A new chain's start point also survives the pinch. Fix: route it through `tap` for touch.

**R18. Opening a roll as a fight throws away an unsaved encounter (read).** `web/src/components/Encounters.svelte:72`. The
effect calls `fresh()` over whatever is in the builder with no question. Fix: ask first when the builder has unsaved picks.

**R19. The daily backup doesn't take the lock (read).** `backup.py:248`. `take` says it's what both the daily task and the
button do, but `daily` calls `backup` and `rotate` itself. Pressing the button at that moment can have both rotate the same old
file, and the loser reports a failure for a backup that worked. Fix: have `daily` call `take`.

**R20. Two worn suits of magic armour add up (reproduced).** `rules5e/item_rules.py`. Dwarven Plate, +3 armour and Elven
Chain all marked worn give chain mail AC 22, and Dwarven Plate adds its +2 to leather. The sheet lists the sources, so it can
be seen. Fix: count only the best source of a magic suit's bonus.

## Checked and found sound

- **Roles.** I called travel, the encounter reader, quest status, import, preview, reactions, backups and campaign rules as a
  player, a spectator and an outsider, and each refused as it should. Quest events reach only those who can see the quest, and
  travel's table rolls go to GMs. By reading, GM-only pack rules stay with GMs, and import drops the owner, XP and granted levels.
- **Rules.** Item and attunement tables against the bundled SRD text. Set scores never lower and additions stop at 20 (24 for
  Primal Champion). Unarmoured bases don't stack. Fast and Unarmored Movement conditions, Draconic Resilience by class level, Aura
  of Protection's minimum and consciousness, and Remarkable Athlete rounding up and covering initiative. Point costs, array, armour
  and shield proficiency names, the pace table, difficult terrain and forced march DCs.
- **Encounter multipliers.** The step up and down, `below`, `above`, and awarded XP staying unmultiplied.
- **Concurrency.** Charges, dawns, travel and quest status are read and changed inside the write. A sheet edit made before a dawn is
  refused as stale (tested). A rest stores its sheets before the dawn reads them. A damage card can be applied once, and asks one
  concentration save for its total.
- **Damage parts.** At most four, each parsed and typed, with the dice limits kept. Players' copies of a monster's roll lose the
  dice and expression, and keep each part's amount and type.
- **Backups.** The default folder is refused inside the repo, the data folder or a campaign folder, and the routes are the
  admin's. I didn't run a restore.
- **Frontend.** Late answers are dropped in the preview, travel plan and item search. N does nothing in a field, a dialog, or for
  players, and sends the turn it saw, so a double press moves once.
- **Public repo.** The added lines hold no personal paths, usernames or names from the owner's campaigns that I know of. R7 is the exception on
  book numbers.

## What was done, 2026-12-22

All twenty were fixed before the branch was pushed. The tests are in `test_p7_review.py`, `test_p7_first_night.py` and
`test_p7_desk.py`. R2, R17 and R18 are changes to the pages with no test of their own. Choices worth knowing:

- R3, R4: an import keeps hit points and spent uses. An item the campaign doesn't have, or keeps from players, comes in as
  text, and the page names it.
- R5: a range such as "1-3 goblins" adds the low number and is listed for the GM to check.
- R7: the values were replaced, and the unpushed commits that held the old ones were folded into one.
- R10: going back more than a day counts as a new date, so dawns count from there again.
- R12: a player's copy of the sheet carries a stand-in for the slug, and saving puts the real one back.
- R14: the cast dialog has a box for casting Mage Armor on someone else.
- R16: a half-elf's two extra skills are added to the count.
- R20: only the best worn suit counts. Dwarven Plate still adds to whatever armour the sheet has picked.

## Second look at the fixes

The reviewer reran its reproductions: nineteen held and R18 was half done. The fixes had brought in one important bug
and left some small ones, all fixed with tests except the last:

- N1, important: a player whose sheet held a GM-only item beside a plain one got an error on every request for it.
- N2: "3 or more bandits" and "4 of the bandits" lost their count.
- N3: a clock put back a day at a time stopped recharging items for as many days.
- N4: a sheet open while its pack was being shared couldn't be saved.
- N5: a long chain of YAML aliases got past the depth check and stopped the campaign from opening.
- N6: unsaved changes to an encounter saved earlier were still replaced without asking.
