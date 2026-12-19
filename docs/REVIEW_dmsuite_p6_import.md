# Review: Phase 6.4 importers (T6.32 to T6.36)

Scope: `git diff origin/feat/lean-facets..HEAD` on `feat/dmsuite-p6-import` (tasks rows, then 5cafc7c).
Run: `pytest tests/dmsuite/test_p6_import.py` passes (32). Beyond that I ran small scripts: a symlink probe,
a pack-overwrite probe, hand-edited stat blocks, 1,500 random-garbage inputs and 4,000 one-to-six-character
mutations of the test fixtures across all seven kinds. The only crash they found is I3. Nothing under the
private folders was read.

## Copyright and privacy

Checked and clean: no path to the owner's books, private campaign folders or private audit notes anywhere
in the diff. Fixture names are invented ("Fixture Drake", "Test Adept", "Fixture Warden", "Test Spriteling",
"Fixture Flare", "Path of the Fixture", "Fixture Folk"). I listed every capitalised word in the test file
that is neither SRD vocabulary nor an ordinary word, and found only invented names. The words in the importer
sources that the SRD vocabulary doesn't contain are Python, regex and prose words, plus scan-garble examples
(`Perce ption`, `Creatsword`, `Neeromaneyeantrip`, `Ciass`) that are not book content. The LOG reports pass
rates as shares only. No finding in this category.

## Important

**I1. A symlinked `packs/` folder defeats the git-repo refusal.** `run.py:127-128` checks `git_root` on the
resolved campaign folder only. `write_pack` then writes to `folder/"packs"`, and `report_path` to the same
place, without resolving it. Probe: `camp/packs -> <repo>/leak` with `camp/` outside any repo. The import
succeeded and wrote `x.yaml` and `x.report.txt` into the repo's `leak/` folder (confirmed, mode 0600).
The scenario is contrived but cheap (a user who keeps packs in a synced or shared folder through a link), and
the DESIGN and LOG both state it "refuses to write anywhere inside a git repository".
Fix: after `_ensure_campaign`, resolve `folder / "packs"` and the final pack and report paths, run `git_root`
on each, and refuse. Better, do the check inside `P.write_pack` as well, on `path.parent.resolve()`. Add a test
with a symlinked `packs`.

**I2. Re-running into an existing pack name destroys hand-made entries and flips the audience.**
`packs.py:183-192` (`write_pack`) replaces the whole file and never looks at what is there. Probe: a
`homebrew.yaml` with `audience: all` and one hand-made feat, then `import --kind feat --pack homebrew`. The
file came back with only the imported feats and `audience: gm`. The homebrew editor (`write_entry`) uses the
same `packs/<name>.yaml` files, so `--pack homebrew` (or any editor-made pack) is a one-line way to lose a
GM's work, and a second book imported into the same pack name silently drops the first. Replacement is the
documented behaviour for a re-run, but nothing tells the two cases apart.
Fix: refuse when the existing file lacks a marker the importer wrote (for example a `source: import` key in the
pack document, which the loader ignores), unless `--force` is given. Keep the `--audience` default from the
existing file when re-running, or say in the report that it changed.

**I3. `Challenge 1/0` (or `1/O`) aborts the whole import with a traceback.** `monsters.py:502`:
`Fraction(num(a), num(b))` raises `ZeroDivisionError` when the denominator reads as 0 (`num` maps `O` and `o`
to 0, which is the scan-slip direction the module is built around). `parse` (`monsters.py:982`) only catches
`ValueError`, so one bad block in a 300-block book loses the run, and `main` doesn't catch it either.
Reproduced with the `DRAKE` fixture and `Challenge 1/O (200 XP)`.
Fix: in `_challenge`, treat a zero or None denominator as `ValueError("no challenge rating")`. Also wrap each
block's `parse_block` call (and the equivalent per-entry calls in `spells.py` and `entries.py`) in
`except Exception` that records a skip with the exception's name, so no single block can end the run.

**I4. Wrong numbers are accepted without a warning where the book itself gives a cross-check.** Probes on the
`DRAKE` fixture, each returned one entry with no warning and no skip:
- `Hit Points 20 (16d12 + 96)` kept `hit_points: 20` beside `16d12+96`.
- `Hit Points 200 (16d12 + 9)` (a dropped digit) kept the dice as written.
- `Challenge 15 (450 XP)` kept `xp: 450` for CR 15.
- `25 (+1)` kept score 25 with no complaint about the modifier.
- `Armor Class 180` and `+120 to hit` were kept; `Challenge 1/l` became CR 1 (read as 1/1).
Scanned digits are the main failure of this importer, and these are cheap, local sanity checks (HP against the
dice average, XP against the CR table, modifier against the score, AC 1 to 30, attack bonus within about
-5 to +20). The numbers feed the encounter builder and the live sheet directly.
Fix: add the checks as warnings in `parse_block`, so the report lists them, and skip the block when HP is
outside the dice's min and max range plus bonus. The report already has a warnings list for this.

**I5. Imported entries silently shadow SRD entries, and the report doesn't say so.** `run.py:139-147` only
de-duplicates inside the pack. A book's own printing of an SRD monster or spell gets the same slug as the SRD
entry (the slug is `slug(name)`), and `search_merged` (`packs.py:~140`) hides the SRD entry whenever a visible
pack entry has the same kind and slug. Sheets read packs for every audience. So one misread Fireball or
Goblin from a scan replaces the correct bundled one for the campaign, with nothing in the report. The same
slug in two packs (two books) is also allowed by the index, and the first row wins.
Fix: have `run` list every imported slug that matches a bundled SRD entry as a warning ("replaces the SRD
entry"), and, with the numbers it already has, add the field differences. T6.36's overlap check is a
one-off private run, so the command itself should carry it. At least report it; refusing is probably wrong
because replacing may be the owner's intent.

## Nit

**N1. `--class` is stored unvalidated.** `run.py` passes `cls` straight into `parse_subclasses`; a probe with
`--class "Not A Class!!"` and `--class ../../etc` parsed two subclasses with that string as `class`. It's a
data field, not a path, so not a security issue, but the sheet and `packschema` would look up a class by that
string. Fix: `slug()` it and refuse if it's empty, and ignore or reject `--class` for other kinds.

**N2. Possible lost update beside a running server.** `write_pack` doesn't take `PackStore.write_lock`, and
`write_entry` reads the file, appends, and replaces it. An import landing between the read and the replace
of a homebrew edit on the same pack is lost one way or the other. Rare, and I2's marker check largely removes
the exposure. State in the DESIGN that the server should be idle.

**N3. Report and pack are written separately.** `run.py:158-160`: the pack is replaced, then the report. An
interruption between them leaves a new pack with the old report; a `PermissionError` or `FileExistsError`
(campaign path is a file, `_ensure_campaign` mkdir) gives a traceback because `main` catches only
`ImportRefused` and `PackFileError`. Fix: catch `OSError` in `main`, write the report first or pass both through
one function.

**N4. No fsync before `os.replace`.** `packs.py:170-180`. Atomic against concurrent readers (same-directory
temp file, `os.replace`, temp removed on any exception, old file untouched on failure; read through and
correct), but not against power loss. Cheap fix: `f.flush(); os.fsync(f.fileno())`.

**N5. `--pages` on a `.txt` book.** `text.py:136` numbers pages by form feeds only, so `--pages 12-40` on a text
file with none keeps nothing and the user sees "nothing of the kind was read". Say so in the refusal when
`--pages` was given and the text has one page.

**N6. pdftotext argument.** `text.py:38` passes the path as given after `is_file()`; a file named like an
option (`-upw`) in the working directory would be read as one. Pass `path.resolve()`, which starts with `/`.
There is also no timeout on the subprocess.

**N7. Page-number filter drops any line that is 1 to 3 digits.** `text.py:91`. In a table or a wrapped
stat-block line a bare number on its own line vanishes. Low frequency, but worth a warning count in the report.

**N8. Quadratic time in `_subcolumns`.** `spells.py:237-263`. A page with a few thousand characters on one
line (`"1 " * 3000`) takes 2 s per call; 20,000 spaces took 20 s in the spell parser. Real OCR lines are short, so
this only matters for a damaged page. Fix: skip lines over a few hundred characters in `starts` and cuts.

**N9. `--audience all` has no confirmation.** One flag puts a copyrighted book's text in front of every player
in the campaign. It is documented in the DESIGN, so only a suggestion: print a one-line notice, or require
`--audience all` together with `--yes`.

## Tests

**T1 (Nit). The atomicity claim isn't tested.** `test_re_running_replaces_the_pack_atomically`
(`test_p6_import.py:476`) checks the second run's content and that no `.tmp` is left. Nothing makes the write
fail. Add a test that monkeypatches `os.replace` (or `yaml.safe_dump`) to raise during a re-run, then asserts
the first run's pack is byte-identical and no temp file remains. Same for `report`.

**T2 (Nit). `test_dry_run_writes_nothing` starts from an existing campaign folder.** The case that matters
(a not-yet-existing folder, where a wrongly placed `_ensure_campaign` would create it) is covered only for the
git refusal. Add a dry run with `tmp_path / "fresh"` and assert it still doesn't exist.

**T3 (Nit). The round trip is weaker than the title says, in known ways.** `test_every_srd_monster_...`
(line 431) takes the text from `srd_text.py`, which is written by the same author as the parser, from the same
fields, in a layout the parser was tuned against. It would pass a parser that misses a field the helper doesn't
render. `monster_diff` also skips cases: `w is None` actions, a save the SRD data lacks, damage beyond the
first term, a hand-checked allow-list (`SRD_TEXT_SLIPS`, `SRD_MULTIATTACK_SLIPS`, `SPELL_TEXT_SLIPS`), and
`monster_key` does not compare trait or action descriptions. None of that is wrong, since the comments give the
reasons, but the I4 inputs (corrupt HP, XP, scores) have no test at all, and the parser silently takes them.
It would not pass if the parser returned nothing: the test asserts every SRD monster and spell is present.

**T4 (Nit). `test_every_kind_imports_to_a_pack_that_loads_clean` (line 943) asserts `entries` is non-empty,
not how many.** A parser that returned one of three feats would pass. Compare the slug sets as the
per-kind tests do.

**T5 (Nit). `test_import_refuses_this_repository` (line 495) depends on the test file living in a git checkout.**
In a tarball export of the repo it would write into a path under `tests/` and then fail. Create a temporary
repo as `test_import_refuses_a_folder_inside_a_git_repository` already does, and drop this one or mark it.

## Pre-existing

**P1. `write_entry` and `PackStore` allow the same (kind, slug) in two packs** (`index.py` has no uniqueness on
`entry`). It is how I5's second half arises; nothing in this change makes it worse except that two imports
now make it likely.

**P2. `path.parent.mkdir(exist_ok=True)` in `_atomic_write` has no `parents=True`** (was in `write_entry`
before the refactor). `run` creates the folder first, so the importer is fine.

## Checked and found sound

- The refusal runs before the book is read: `run` checks the folder (line 128) before `parse_book`; `--pages`
  syntax is checked after, which doesn't matter. A relative path, a symlinked campaign folder (resolved before
  the walk), a folder below a worktree's `.git` file, and a folder inside `.git` itself are all refused.
- Pack names: `PACK_NAME.fullmatch` is applied in both `run` and `write_pack`, so `../x`, an absolute path or a
  name with a dot can't reach the filesystem. The report name `<pack>.report.txt` can't collide with a pack
  because pack names have no dots and the store only globs `*.yaml`.
- `--dry-run` returns before `_ensure_campaign` and before any write; the tmp-dir listing is unchanged.
- Entries pass `P.validate` (the loader's own check, with `packschema`) before writing; duplicates within a
  pack and a slug that doesn't fit `SLUG` are skipped with a reason; an empty result refuses to write, so a
  bad book can't wipe an existing pack. Written packs load through `read_pack` with no errors and
  `audience: gm` by default (tested for all seven kinds).
- Fuzzing (random text with stat-block keywords, 1,500 cases; fixture mutations, 4,000 cases) found no
  IndexError, KeyError or hang beyond I3 and N8; `NUM`, `SCORE` and `mend` regexes ran in milliseconds on
  5,000-character lines.

## Outcomes

Fixed on `feat/dmsuite-p6-import` with regression tests in `tests/dmsuite/test_p6_import_review.py` (44 tests),
each seen failing before its fix except where noted.

- **I1, fixed.** `packs.write_pack` now resolves the `packs` folder, the pack file and the report (links
  followed) and refuses with `PackFileError` if any of them is inside a git repository. `run` makes the same
  check, with the campaign folder, before it reads the book. `git_root` moved to `packs.py`, and `run.git_root`
  still names it. Tests cover a linked `packs` folder, a linked pack file, a linked report, and `write_pack`
  called directly.
- **I2, fixed.** An imported pack carries a top-level `imported: {book: <basename>, kind: <kind>}` key, which
  the loader reads past. `write_pack` and `run` both refuse to overwrite an existing pack without the mark
  unless `--replace` is given, and a refused run writes nothing. `write_entry` drops the mark, so a pack edited
  in the homebrew editor is protected the same way. `--audience` now has no default: a re-run keeps the
  existing pack's audience, and the report says when the audience is `all` or has changed, and when
  `--replace` overwrote a pack the importer didn't write.
- **I3, fixed.** `_challenge` treats a missing or zero denominator as no challenge rating, so `1/O` skips that
  block. Every parser (monsters, spells, items, feats, subclasses, races, backgrounds) now catches any exception
  from one block or entry, records a skip naming the page and the exception, and carries on.
- **I4, fixed, as warnings.** The monster parser checks hit points against the dice's average, XP against the
  challenge rating (CR 0 may be 0 or 10 XP), each modifier against its score, AC against 5 to 25 and attack
  bonuses against +0 to +20. Each finding is a report warning, and the value read is kept (no block is skipped
  for it, unlike the review's suggestion). A test sets every SRD monster as text and checks that only the four
  monsters whose bundled XP disagrees with the CR table are flagged. `Challenge 1/l` still reads as CR 1, but
  its XP then fails the check.
- **I5, fixed.** The report warns for every imported entry whose kind and slug match a bundled SRD entry
  ("replaces the SRD entry"), and for every slug another pack in the same folder has. It doesn't refuse, since
  replacing may be the GM's intent, and it doesn't list field-by-field differences.

Nits:

- **N1, fixed.** `--class` is slugged, refused when it slugs to nothing, and refused for any kind but subclass.
- **N2, documented.** DESIGN says to run imports while the server is idle. The importer still doesn't take the
  server's write lock, because it runs in another process, but I2's mark keeps an import away from edited packs.
- **N3, fixed.** The report is written first, then the pack, both through `write_pack`. `main` turns an
  `OSError` into a one-line message and exit code 1.
- **N4, fixed.** `_atomic_write` flushes and fsyncs before the rename.
- **N5, fixed.** `--pages` on a text with no form feeds is refused with a message saying why.
- **N6, fixed.** pdftotext gets the resolved absolute path and a 600-second timeout.
- **N7, left.** Counting dropped page-number lines would need a count passed from the text layer through
  every parser's result. It's rare in practice, and the private run's SRD differential shows no sign of it.
- **N8, fixed.** `_subcolumns` leaves a line over 400 characters whole and out of the column search.
- **N9, fixed as a notice.** With audience `all`, the command prints a one-line notice to stderr, and it doesn't
  ask for `--yes`.

Tests:

- **T1, done.** A test makes `os.replace` fail during a re-run and checks the first pack and report are byte
  for byte the same, with no temp file left. It passed on the old code too, so this adds a test rather than
  fixing a bug.
- **T2, done.** A dry run into a folder that doesn't exist leaves it not existing (passed on the old code).
- **T3, partly.** The I4 inputs now have tests. The round trip's known gaps (the helper renders what the parser
  reads, descriptions aren't compared) are left as they are, since the comments give the reasons.
- **T4, done.** A new parametrised test compares each kind's written slugs with the parser's output. The
  existing test is unchanged. It passed on the old code.
- **T5, left.** `test_import_refuses_this_repository` still relies on running from a checkout. The temp-repo
  test covers the logic, the gate runs in a checkout, and dropping or skipping the test would loosen it.

Pre-existing P1 and P2 are unchanged. I5's cross-pack warning reports P1's case when an import causes it.

The private run (T6.36) was repeated after the fixes. With the first run's flags every pack was refused,
because those packs had no mark. With `--replace`, and then once more with no extra flags, all packs were
rewritten and load with no errors. Read and skipped shares and the SRD differential are the same as before.
The new checks flag a few percent of monster blocks for their numbers, and about half of the monster blocks,
four in five spells and four in five items as replacing an SRD entry.
