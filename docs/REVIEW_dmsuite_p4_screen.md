# Review: DM suite Phase 4, the DM screen (T4.4–T4.7)

Branch `feat/dmsuite-p4-screen`, one commit over `origin/feat/lean-facets`. The three target test files
pass (85 passed). "Confirmed" means I ran code; "reading" means I only read it. Probe scripts are in
`/tmp/claude-0/s/545933634910/scratchpad/review_p4b/`.

## Findings

### R1. Important. A roll made with `show: true` sends `problems` and `nested` to every player
`software/dmsuite/server/routes/rolltables.py:135-138`. The `/show` route (line 155) strips the copy down to
`table, die, roll, text` because "the problems list can name GM-only tables". The direct path
(`POST /roll` with `show: true`, which is what the "show to the table" checkbox and the e2e test use)
stores the whole payload with audience `all`. Confirmed: a pack table whose text holds
`{{table:Secret Ambush Plans}}` (missing) and `[[1d99999]]`, rolled with `show: true`, gave the player's
event feed `problems: ["[[1d99999]]: ...", "no table 'Secret Ambush Plans'"]` and a `nested` list naming
every sub-table that was rolled. A loop or a broken sub-table also puts GM-table names into `problems`
(`"X can't be rolled: ..."`, `"X refers back to itself"`). The e2e flow doesn't look at the payload, and
`test_a_shown_roll_reaches_everyone` only checks `text`.
Fix: build the player-visible payload in one helper used by both routes (`table, die, roll, text`, plus
`shown`, `of`), and keep `problems`/`nested` in a GM-only event or return them only in the HTTP response.
Add a test that a shown roll's player payload has exactly those keys, with a nested broken reference.

### R2. Important. Table fan-out is unbounded, and the roll runs on the event loop
`software/dmsuite/table/rolltables.py:308-336` and `server/routes/rolltables.py:126-130`, also
`server/routes/codex.py` `set_weather`. Depth is capped at 5 and loops are cut, but width isn't. An entry may
be 2000 characters, so about 180 `{{table:b}}` references, and each can lead to another table of the same
shape. Confirmed: six chained tables with 20 references each took 17.8 s and 3.4 million `nested` entries;
10 each took 0.6 s and 111k entries; 150 each won't finish. `roll()` and `set_weather` are `async def` and do
this work (and the file reads in `library()`) synchronously, so one such roll freezes the whole server, all
tables and sockets, until it ends. The `nested` list is also the response and event payload, so a result
that does finish can be megabytes in the event log.
Fix: count expansions per top-level roll (say 50 nested rolls, 20 inline dice) and stop with a problem
message when exceeded; cap `len(nested)` in the payload; make the two routes plain `def` or run the roll in
a thread. Add a test with a wide table.

### R3. Important. A heading line with a long run of spaces freezes the server (cubic regex)
`software/dmsuite/table/rolltables.py:37` (`HEADING`), used at line 162. `^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$`
backtracks cubically when a heading has a run of whitespace followed by a non-space. Confirmed:
`"# a" + " "*n + "x"` takes 0.012 s at n=200, 0.084 s at 400, 0.67 s at 800, 10.7 s at 2000. The regex
holds the GIL, so the whole process stalls. It runs for every book entry whose body contains a `|` and
every SRD rule with one, on the first call per snapshot, and again on any book change. A hand-edited entry
with an aligned or pasted heading can trigger it, with no error to point at.
Fix: strip the line first and use a linear form, e.g. `m = re.match(r"\s{0,3}(#{1,6})\s+(.*)", line)` then
`.rstrip().rstrip("#").rstrip()`; or skip lines over, say, 300 characters.

### R4. Important. A deeply nested pack YAML file turns every table route and the weather route into a 500
`software/dmsuite/server/routes/rolltables.py:80-83`. The `except` lists `OSError, UnicodeDecodeError,
ValueError, yaml.YAMLError`. `yaml.safe_load("[" * 100000)` (about 100 KB, under the 512 KB cap) raises
`RecursionError`, which isn't caught. Confirmed through the app: `GET /rolltables` raised
`RecursionError` (a 500 in production). Since `library()` reads every pack file on each call, one bad file
breaks the list, every roll, and `POST /weather` with `roll`, and it can't be fixed from the UI. This is the
"hand-edited file crashes a route" case. Related, from reading: `str(e).splitlines()[0]` on line 85 raises
`IndexError` if an exception message is empty.
Fix: catch `RecursionError` and `MemoryError` as well, and use `(str(e).splitlines() or [type(e).__name__])[0]`.
Pre-existing in the same spirit: `campaign_meta` (`codex.py:43`) catches only `OSError, yaml.YAMLError`, so
a non-UTF-8 or deeply nested `campaign.yaml` still 500s the calendar and weather routes.

### R5. Important. Rules lazy-load isn't guarded, so concurrent first requests can double the list
`software/dmsuite/server/routes/rules.py:198-203`. `if not sections: sections.extend(load())` runs in
threadpool workers with no lock (`rolltables.py` has one for the SRD list, this file doesn't). Two first
requests can each see an empty list and each extend it, giving every section twice. The client keys the list
with `(s.kind + s.slug)`, so a duplicate breaks the Svelte `each` (duplicate key error) and the Rules tab
for everyone until restart. From reading; I didn't force the race.
Fix: build the list once at `build()` time, or take a lock and build into a local list first.

### R6. Important. A weather roll publishes whatever it lands on, including gaps and error text
`software/dmsuite/server/routes/codex.py` `set_weather` (the `rolled["text"][:200]` line). The roll's
`problems` are dropped and the text goes straight to everyone as `weather.changed` and the header.
Confirmed: with a `d6` weather table that covers 1-2, a roll that lands on 3 set the weather to
`(nothing on the table for 3)` for all players (seen 7 times in 12 rolls). A broken nested reference
publishes `(Foo?)`, and a loop publishes `(table loop: X)`. The table pointed at can also be a book table
inside a `:::secret` block, which then reaches players with no reveal and no preview.
Fix: refuse to apply (409, or return the roll with `applied: false`) when `problems` is non-empty or the row
is missing, and consider returning the roll for the GM to confirm. If the weather table is in a book entry,
check the secret case (see R9).

### R7. Nit. `time.advanced` now has two meanings for `days`
`codex.py` `advance`. The payload carries `days: body.days` (0 for `{hours: 8}`) and `minutes: delta`.
Anything that reads `days` later (the T4.11 timeline, a journal) will say "0 days" for a night's rest. Also
`{}` (all zeros) is accepted and logs an event, and a move before year 0 is clamped by `add_minutes` while
the event still reports the full `delta`.
Fix: write only `minutes` (derive days for display), reject an all-zero body, and report the applied delta.

### R8. Nit. DM screen UI edge cases
`web/src/components/DmScreen.svelte`.
- Line 132: the result panel is hidden when `pane === "rules"`, so "Roll <table>" from a rule section
  (line 82) makes a secret roll the GM can't see or show, apart from the log line. It also uses the Tables
  pane's `showRoll` checkbox (line 40), so a ticked box silently makes that roll public.
- `names` (line 61) filters `tables`, which the Tables search box (`tq`) also filters, so searching in
  Tables empties the Names pane.
- `CampaignPage.svelte:95`: `table.rolled` matches `^table` and bumps `tableChanges`, so every roll makes the
  map view reload. Harmless but wasted work; exclude it from the regex.

### R9. Nit (design question). Book tables inside `:::secret` blocks aren't flagged or tied to reveal state
`rolltables.py` route lines 104-106 read `e.body` (whole file, secrets included). The spec says players must
not get book text they haven't had revealed. Only the GM can list or roll these, and showing a roll is a
deliberate GM act, so there's no automatic leak, but `show: true`, `/show` and the weather route can publish
secret-block text while the codex still records it as unrevealed. Suggest tagging such tables (`secret: true`
in the summary, shown in the UI) and a confirm step before showing; at minimum, say in the decision that
showing a roll counts as the GM's reveal. The test fixture has a secret-block table ("Hidden") but no test
rolls or shows it.

### R10. Nit. Markdown parsing edges
Checked by running `from_markdown`:
- A table written without a leading pipe (`d6 | Result` / `-|-`) is ignored without a note, because line 167
  requires `lstrip().startswith("|")`. Valid GFM; the table is silently missing from the list.
- A `d10` table with rows `0` to `9` is "outside d10 (1-10)" and broken; 0-based d10 tables are common in
  published books. Same for `d100` tables ending `00` only if written `0`.
- `body[:MAX_ROWS]` (line 188) truncates silently; a 1500-row table reports gaps, not "truncated".
- A fenced code block holding a table is parsed as a table.
None crash.

### R11. Nit. Test gaps against the task text
- No test covers width (R2), a long heading line (R3), a nested YAML file (R4), or what a player receives
  from `show: true` beyond `text` (R1).
- T4.5 asks for "a die that doesn't cover the ranges"; `test_a_gap_says_so` covers a gap, and the outside-die
  case is in `test_overlap_and_out_of_range_rows_break_the_table`, so that's met.
- `test_depth_is_limited_to_five` passes while total work is unbounded.
- `test_demo_tables_are_marked_invented_and_roll` only asserts `w` is truthy, so a gap text would pass.

## Things I checked and found fine
- Secret rolls: audience is `gm` (so co-DMs see them); `GET /events` uses `_visible`, and a player's event
  list had no `table.rolled` for a secret roll (confirmed by the existing test and my probe).
- `/show` is atomic inside `db.write`; a second show gets 409; it refuses non-`table.rolled` events and other
  campaigns' seqs; the copy holds only `table, die, roll, text`.
- All table routes (list, read, roll, show) are GM only; `/api/rules` is login-only and serves SRD text only.
- Symlinked files or folders in `tables/` are skipped (`is_inside` on the resolved path), the 512 KB cap and
  500-file cap apply, and the cache key includes mtime and size.
- Dice inside tables are bounded by `rules5e.dice` (100 dice, 1000 sides, 60-character inline expressions);
  ranges and rows are capped (4 digits, 1000 rows, 2000 characters).
- Calendar: advance reads and writes inside `db.write`, so concurrent advances add up; arithmetic through
  midnight, month ends, year ends and odd month lengths is right (checked in code and by the odd-calendar
  test); pre-T4.7 stored dates still parse; `sessions.py` uses `today_of` and still gets a date.
- `weather_table` and `problems` go to GMs only in `GET /calendar`; the weather is shown to all by design.
- Client: `time.advanced` and `weather.changed` reload the header; both new types are in `LOGGED` and
  rendered; rule text goes through `renderCodex` with HTML off; players only get the Rules pane.
- Demo tables are marked invented and the weather table parses with no problems.

## Outcomes

- R1 fixed: a shown roll, either way, gives players only the table, die, number and result. The GM's HTTP
  answer keeps the problems and nested rolls (`test_r1_...`).
- R2 fixed: at most 50 nested table rolls and 40 inline dice per roll, with a problem when cut. File reads
  and rolls run in the threadpool, off the event loop (`test_r2_...`).
- R3 fixed: the heading pattern is linear and the tail is trimmed in code. A line over 400 characters
  isn't a heading (`test_r3_...`).
- R4 fixed: a pack file that makes the YAML parser recurse, or a message-less error, is reported on the
  table. `campaign_meta` also catches undecodable and deeply nested files (`test_r4_...`).
- R5 fixed: the rules list loads once when the app starts.
- R6 fixed: a roll that lands on a gap now says so in its problems, and the weather route refuses any roll
  with problems (409) rather than publishing it (`test_r6_...`).
- R7 fixed: `time.advanced` carries the minutes that passed after the year-0 clamp, with no `days`, and
  an advance of nothing is refused.
- R8 fixed: the roll result shows on every pane, a rule's table rolls secretly whatever the Tables
  checkbox says, the Names pane keeps its own list, and the event is now `rolltable.rolled` so the map
  doesn't reload on a roll.
- R9 fixed: book tables inside `:::secret` blocks are marked `secret` in the list and on the DM screen,
  and P4-D3 now says that showing a roll is the GM's reveal of that result.
- R10 fixed: tables without outer pipes, d10 tables numbered 0–9, tables inside code fences (skipped),
  and a note when rows past 1000 are dropped (`test_r10_...`).
- R11 fixed: the tests above, and the demo weather test checks the result is one of the table's rows.
