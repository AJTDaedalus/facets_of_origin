# Review of slice 6.9 (T6.55 to T6.60), round J

Scope: `git diff origin/feat/lean-facets...HEAD` at 9c855c3. I read the diff, ran
`tests/dmsuite/test_p6_loose_ends.py` (33 passed) and ran small scripts against the new code. I did not run the
full gate. Fixtures in the diff use invented or SRD names, and I found no book text or non-SRD names in code,
tests or docs (a grep of the added lines for non-SRD subclass, class and book names came back empty).

Counts: 4 Important, 6 Nit, 1 Pre-existing.

## Important

**J1. A pre-6.9 campaign still moves its timers if the calendar is edited before the first write.**
`software/dmsuite/codex/calendar.py:187-196` (`clock_minutes`) and `software/dmsuite/server/routes/table.py:1022-1025`.
Until `pin_clock` runs, the count is derived from the current calendar (`cal.ordinal(date) * DAY + minute`), and
only an advance or a new timer pins it. `GET /timers`, `GET /calendar` and the hourly tick never write. The
failure: an old campaign has a timer with 600 minutes left, the owner upgrades, edits a month length in
`campaign.yaml` and reloads the table. The count is now computed on the new calendar, so the timer's `left`
jumps by (ordinal difference x 1440), or goes negative and ends on the next tick. This is the G11 problem that
P6-D12 says it fixes, left open for exactly the campaigns that need the fix. The test
`test_t655_a_timer_stored_before_the_upgrade_keeps_its_time` advances five minutes (which pins) before it edits
the calendar, so it never covers the window. Fix: pin on the first read the server does after startup (or in
`calendar_of` when it loads a campaign, inside a write), or have `clock_minutes` return the seeded value and also
flag that a write is owed so `GET /timers` pins it. Add the missing test (edit first, then read).

**J2. A subclass can be swallowed by an empty heading before it (`shares()` matches any two headings of the same style).**
`software/dmsuite/importer/entries.py` in `_sort_blocks.shares` (the final `x0[:3] == y0[:3]` clause) and the
`elif not cur["features"]` branch. `_key` strips only a leading "the", so "Path of the Fixture" and "Path of the
Test" both start "pat" and `shares` is true for every pair of headings in a group that use the same style
("Path of ...", "Oath of ...", "Circle of ...", "College of ..."). Run on an invented book: a group heading, a
prose heading with no features ("Path of the Fixture"), then a real subclass with three levelled features
("Path of the Test") gives one entry, "Path of the Fixture", and a report line "folded into Path of the Fixture
(a sidebar after the subclass's heading)". The real subclass is lost as a separate entry and its name survives
only in a description paragraph. The old code skipped the featureless heading and kept the real one. Fix: drop
the 3-letter-prefix clause, or require it to hold only for headings that don't share the group's style, and add
a test where two same-style headings follow each other with the first having no features.

**J3. Raw-text class lists give false positives through substring matching.**
`software/dmsuite/importer/spells.py`, the `raw_class_lists` matching loop (`k in n or k in pair`, length >= 6).
A spell with no class from the layout text is given a class when its name merely sits inside a longer name on a
raw list. With a wizard list holding "True Polymorph" and "True Resurrection", the result is
`{'polymorph': {'wizard'}, 'resurrection': {'wizard'}}` (confirmed by running it), though neither plain spell is
on the list. Real SRD pairs of this shape include Polymorph/True Polymorph, Resurrection/True Resurrection,
Cure Wounds/Mass Cure Wounds and Teleport/Teleportation Circle, and the pairs differ in their class lists. The
`pair` clause (two lines joined) adds a second source: the end of one name plus the start of the next can
contain a short spell's name. Since these spells were left with no class precisely because the layout text lost
the list, nothing downstream corrects them, and the report only says "classes read from the raw text's lists".
Fix: match whole lines (after the bracket note is cut and two-to-a-line splitting) by equality or a high fuzzy
ratio, and use the joined-pair match only for a line that matches no spell on its own. Add a test with a spell
whose name is a suffix or prefix of another spell's name.

**J4. Unknown-key warnings cost seconds on a large pack and are unbounded in size.**
`software/dmsuite/rules5e/packschema.py:343-352` (`unknown`) and `software/dmsuite/compendium/packs.py:105-120`.
Each unknown key runs `difflib.get_close_matches` against `sorted(known)`, with the sort repeated on every call.
A pack of 3,000 monster entries with 20 stray keys each took 7.1 s in `read_pack_full`, and the same 7.0 s in
`read_pack`, which discards the warnings (it is what `write_entry` and the import validator use, so the cost is
paid even when nobody looks). The result was 60,000 warning strings, all of which `GET /packs` returns. This
isn't a leak (the route is GM-only, and warnings hold only the pack's own key names, which the GM wrote), but a
pack with long key names or a data dump makes the status reply and `store.status` huge, and the index rebuild
that holds the store lock does the 7 s of work. Fix: sort the known keys once per kind (cache a tuple), skip the
fuzzy match when more than a few keys are unknown in one object, make `read_pack` skip the warning pass, cap the
list per pack (say 200, with a "N more" line), and truncate the key's repr.

## Nit

**J5. `merge_class_lists` fuzzy matches silently.** `software/dmsuite/importer/run.py` (`merge_class_lists`,
`get_close_matches(..., cutoff=0.9)`). A near miss in the owner's file is accepted with no warning, and on long
names one wrong character still passes. The file is the owner's authority, so say so in the report ("Fixture
Flar read as Fixture Flare"). Also the squashed-key dict means two spells whose names squash alike overwrite one
another (last wins), and a non-SRD class gets a made-up `url` of `/api/2014/classes/<slug>` that resolves to
nothing.

**J6. `--class-lists` YAML keys are coerced by YAML first.** `read_class_lists` runs `slug(str(k))`, so a key
written `no:` or `on:` arrives as `False`/`True` and becomes the class "false"/"true"; `1: [...]` becomes "1".
These are rare but the refusal path ("doesn't name a class") never fires for them. Refuse non-string keys.

**J7. The "every SRD entry loads with no warnings" test cannot fail.** `tests/dmsuite/test_p6_loose_ends.py:198-203`.
The known keys for a kind are built from the union of the SRD's own keys (`srd_keys`), so the SRD passes by
construction, and the nested shape checks only run on `class`, `subclass`, `race` and `subrace`, whose SRD
entries carry no `features`, `resources` or `prepares`. A no-op `unknown_keys` for those kinds' nested shapes
would pass it. The tests that carry weight are the explicit invented-typo ones. What would catch a real
regression is a test that collects every key the loader reads (the `.get("...")` calls in `rules5e/classes.py`,
`play.py`, `saves.py`, `core.py` for class, subclass, race, feat and background data) and asserts none warns.
I ran that comparison for `packschema.py` itself and found nothing missing there, but the other modules are not
covered by any check.

**J8. Nested shapes outside the checked list give no warnings (false negatives).** `unknown_keys` descends only
into `features`, `choose`, `options`, `resources`, `prepares` and a race's `ability_bonus_options`. Items inside
`ability_bonuses`, a feat's `prerequisites` and `ability_increase`, a spell's or monster's nested objects, and a
subclass's `spells_by_level` are unchecked, so a typo such as `ability_scor` in a race bonus still does nothing
silently. T6.56 lists the nested shapes "the schema knows", so this fits the task text, but the TASKS wording
and the LOG should say these are out of scope.

**J9. Missing-tool and failed-second-pass paths of T6.59 are untested.** `software/dmsuite/importer/run.py`
(`parse_book`, the `except SourceError` branch) is not exercised: `test_t659_a_pdf_import_reads_the_raw_text_too`
replaces `read_source` with a function that never raises. A test where the raw call raises `SourceError` and
the layout call succeeds should assert the import completes and carries the "raw text not read" warning. The
subprocess itself is safe (argument list, absolute path, 600 s timeout, SourceError on failure), but on a
book where `-layout` takes minutes the second pass can double the wait before a dry run reports anything.

**J10. `read_clock` accepts dates the old parser rejected.** `software/dmsuite/codex/calendar.py:135-144`.
`parse_moment` returned None for "1203-3-0" or a day above the month, so `now_of` fell back to the calendar's
start. `read_clock` now clamps these to day 1 or the month's last day with no GM note unless the clamped date
differs, and `clock_moved` reports it as an edited calendar. It is harmless in effect but changes the corrupt-value
behaviour; the weekday also shifts whenever month lengths change (the ordinal moves), which P6-D12 should
mention beside "the same date under its new names".

## Pre-existing

**J11. Clock keys are never removed.** `timers:<cid>`, `calendar:<cid>` and the new `clock-minutes:<cid>`
rows live in `KeyValue`; there is no campaign deletion route that clears them. The new key is covered by
backups (it is in the database), and nothing exports a campaign, so I found no export gap. Only the lack of
cleanup is worth recording.

## Checked and found sound

- Advance and timer creation both run inside `db.write`, which serialises, and both pin before they read, so
  concurrent writes add up. A rest goes through `advance_in`, so it moves the count too; no other code moves
  the clock.
- Negative and huge advances: bounded by `MAX_MINUTES` at both the model and the route. When the count and the
  calendar position have drifted apart after edits, a backward move can take the count below zero, which the
  tick and `timer_view` handle (they only compare and subtract).
- G3 application ids: the new `pin_clock` call precedes the condition handling inside the same write, and
  the `app` id logic is untouched. The `HTTPException` paths raise inside `db.write`, so a refused timer
  doesn't leave a pinned count behind.
- `GET /packs` and the homebrew save reply are GM-only (`require_role(... ("dm","codm"))`), and `store.status`
  is read nowhere else, so warnings can't reach a player. Warnings never refuse an entry: `validate` is
  unchanged and `entry_warnings` runs after it.
- `--class-lists` uses `yaml.safe_load`, is refused before the campaign folder is created (the test asserts
  `camp` doesn't exist), and only accepts `--kind spell`.

## Outcomes

Fixed on `feat/dmsuite-p6-loose-ends` after the owner's rulings. The regression tests are in
`tests/dmsuite/test_p6_loose_ends_review.py` and were written first. 16 of the 23 failed on 9c855c3. The seven that
passed are the J7 planted-key test and the two J9 tests, which cover paths that worked but had no test, and
four guards for cases the old code got right (a featureless peer after the real subclass, a new campaign
edited before any advance, peers whose level lines name one subclass, and the 6.9 raw fixture).

- **J1, fixed.** The server's `calendar_of`, which every path that reads the clock goes through (the calendar
  view, the timers, a rest, an advance, the timeline), now stores the minute count the first time it finds
  none, inside a write. `GET /calendar` does the same. Inside a write it leaves the pin to the writer, which
  pins anyway (`Database.in_writer` tells it), so it can't wait on itself. The tests store an old-style timer, read once, then
  edit the calendar before any advance, and the timer keeps its time left and ends on time. Others cover a
  player's calendar view pinning it and a new campaign edited before any advance. The window that stays open
  is an edit made while the server is down before 6.9 has ever read that campaign, which can't be told apart
  without the old calendar, as P6-D12 now says.
- **J2, fixed.** Two headings set in the same style ("Path of ..." twice, or both ending in the group's noun)
  are peers and never fold, so a featureless one is dropped with a report line on its own, whichever side of
  the real subclass it falls. Dropping is safer than keeping an empty entry, which would show the GM a
  subclass with nothing in it. Two exceptions came from the private run and are tested. The same heading
  twice (a title page, then the subclass, or a scan slip of it) isn't a pair of peers, and peers whose level
  lines name one subclass are that subclass (a garbled spell-table heading had split one subclass in two
  without it). The three-letter clause stays, but is only asked of headings that aren't peers: dropping it
  lost a subclass whose heading is followed by a feature in a different style. A group heading set in the
  singular now opens its group when the book has no plural heading for that class, which found the subclass
  the 6.9 run missed.
- **J3, fixed.** A raw list matches whole names only, after case, spacing and a hyphen at a line's end are set
  aside: a line that is a name, a name wrapped onto one or two more lines, or a line holding two names, the
  second of which may wrap. The names it matches against are the book's spells and the SRD's, so "True
  Polymorph" on a list is read as itself even in a book without it, and its parts can't match a shorter
  spell. The fuzzy match is gone. Tested with invented names where one holds another, the two SRD pairs
  above, two names to a line, a hyphenated wrap, and the end of one line with the start of the next.
- **J4, fixed.** `read_pack` skips the warning pass. The pass sorts a kind's known keys once, looks for a close
  key only when three keys or fewer in an object are unknown and once per key, cuts a long key to 40
  characters, folds a warning repeated across entries into one line with the count, and stops at 200 lines
  with a count of the rest (`pack_warnings`). On 3,000 monster entries with 20 stray keys each the pass took
  about 3 s here before and 0.1 s now, with 20 lines. Tests bound the time loosely, the fuzzy calls and the
  line count.
- **J5, fixed.** A close spelling in the owner's file is a report line ("Fixture Flar: read as Fixture Flare
  ..."). Two spells whose names squash alike both get the class, with a warning naming them. A class the SRD
  lacks gets no `url`.
- **J6, fixed.** A key that YAML reads as a bool or a number is refused, with a hint to quote it.
- **J7, fixed.** The new test plants a key in every SRD entry of every kind and in each nested shape the schema
  checks, and expects one warning for it. The suggested scan of every `.get` in the rules modules wasn't
  added. The review found no gap in `packschema.py`, and the planted-key test lets the SRD check
  fail.
- **J8, documented.** The unchecked nested shapes are listed in TASKS 6.9 and in DESIGN "Importing your
  books". Checking them is left for later.
- **J9, fixed.** Tests for a failed `pdftotext -raw` (the import completes from the layout text, with the
  warning) and for a missing `pdftotext` (refused before anything is written). The doubled wait on a slow
  book is left as it is, because the raw pass reads the lists the layout pass loses.
- **J10, documented.** P6-D12 now says the weekday follows the date's place in the edited year and that a
  stored day of 0 or past its month reads as the nearest day. The clamping stays, since a nearby date is
  more use to the GM than the calendar's start.
- **J11, pre-existing.** Noted only.

Also in this round: the raw pass adds a class to a spell the layout text put on some lists when the layout
text read no list for that class, and reports each addition. Where the layout text read the class's list
and the raw one names more, the layout reading stands and the report says so. On the owner's books the SRD
contradicted the raw text in all but one of the checkable cases of that second kind, which is why it isn't
applied. DESIGN "Importing your books" covers `--class-lists`, the raw pass, the warnings and the subclass
sorting, and the sentence about a sidebar becoming a feature is gone.
