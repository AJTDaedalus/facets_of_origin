# Review: dmsuite P1 quests, images, calendar, timeline

Checked and found sound: hidden quest or clue never reaches players via /quests, /timeline, /codex-image or the
`image` flag; `..`, absolute paths, symlinks out of the book, SVG and non-image suffixes all 404; wrong-typed
`status`, `quest`, `date`, `image` front matter and a bad `calendar:` value don't raise. `nosniff` is set globally.

## Q1 Important: advance loses updates (codex.py ~237-250)
`today()` is read before `db.write(save)`, so concurrent GM advances all start from the same date.
Input: 8 parallel `POST /calendar/advance {"days":1}` (two GM tabs, or double-click). Observed: today moved +2, yet
8 `time.advanced` events were broadcast, each with a label that doesn't add up. Expected +8.
Fix: read today and compute the new date inside `save(s)` (same session as the write), and build `desc` there.

## Q2 Important: symlink loop in an `image:` gives HTTP 500 (codex.py:195)
Input: `book/loop.png -> loop.png` (self link, or a cycle), plus `image: loop.png` on any entry. Path.resolve()
raises RuntimeError on Python 3.12, and only OSError/ValueError are caught. `GET /codex/{entry}` (which calls
`image_path` for the `image` flag) then 500s for everyone, so the entry can't be opened. Fix: catch
`(OSError, ValueError, RuntimeError)` in `image_path`; also wrap `p.stat()`/`is_file()` the same way.

## Q3 Important: stale or leaked object URL in Codex.svelte (loadImage, ~42-50)
Open A (has image), then B quickly: A's fetch resolves after B's `loadImage` started, so A's blob lands in
`imageUrl` while B is selected (wrong handout under B). The earlier URL is overwritten without revoke, so it leaks.
`load()` also re-runs `open()` on every codex event and refetches the image each time, and nothing revokes
`imageUrl` on destroy. Fix: keep a request counter and drop results from older calls, revoke before every
assignment, revoke in `onDestroy`, and only refetch when `entry.path` changed.

## Q4 Important: one failing list request blocks the whole codex (Codex.svelte `load`)
`load()` awaits `/quests` and `/timeline` in sequence before `open()` and the GM status. Any error from either
(or Q2-type 500s) leaves the page without status and the open entry unrefreshed. Fix: `Promise.allSettled`, or
fetch quests/timeline lazily when their tab is chosen.

## Q5 Nit: images in hidden folders are served (codex.py:195-203)
The book skips `.`-prefixed folders for entries, but `image: .trash/x.png` resolves and returns 200 (tested with
`book/.trash/x.png`). Only the DM can write the path, so it's not a player leak, but `.obsidian`/`.git` contents
become reachable by a revealed entry. Fix: reject any path part starting with ".".

## Q6 Nit: calendar fallbacks and clamping are silent (calendar.py:35, :63)
`start: 2024-02-29` on the default calendar (or any start outside the months) parses to None and becomes 1-1-1
with no warning. `add()` clamps at ordinal 0, so advancing -3650 from year 3 lands on "1 January 0" (year 0 is
accepted by `parse`, `0-1-1`) while the event payload still says `days: -3650`. Changing the months after play
started makes the stored date unparsable, and today silently resets to `start`. Fix: report these in
campaign status, require year >= 1, and have advance return 400 when clamped.

## Q7 Nit: `status` is stringified from any type (codex.py quests)
`status: [1]` shows as `"[1]"` to the DM. Fix: show it only if it is a str, else "open".

## Outcomes (2026-12-15)

All seven are addressed. Q1, Q2, Q5, Q6 and Q7 have regression tests in
`software/tests/dmsuite/test_quests_calendar.py`.
- **Q1:** advancing the date reads today inside the database write, so eight parallel +1 day calls move
  the date eight days.
- **Q2:** a symlink loop named as an image gives 404 for the image, and the entry still opens.
- **Q3:** only the newest image request is shown, and every object URL is released when it's replaced
  and when the codex closes.
- **Q4:** the codex loads its list, quests, timeline and status independently, so one failure doesn't
  stop the rest.
- **Q5:** images inside hidden folders (such as `.trash`) aren't served.
- **Q6:** calendar settings that can't be used are listed for the DM (`problems` on `/calendar`), instead
  of falling back silently.
- **Q7:** a quest `status` that isn't a string shows as "open".

Verified with `python -m dmsuite check`: the frontend checks and build, 324 pytest tests, and the browser
flow, which now includes a quest view and a day passing at the table.
