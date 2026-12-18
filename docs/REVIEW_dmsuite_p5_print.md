# Review: dmsuite Phase 5 print (T5.10-T5.11, commit d6aa580)

Scope: `GET /codex-print`, `PrintPage.svelte`, the App route, the Codex print buttons and `python -m dmsuite print`.
Tests: `tests/dmsuite/test_codex_print.py` passes (13 passed, including the real Playwright PDF test; Playwright and pypdf are installed here).
"Confirmed" below means I ran something against the branch; probes are in `/tmp/claude-0/s/545933634910/scratchpad/review/`.

No finding breaks the core rule. Hidden entries, unrevealed secret blocks, hidden link targets, hidden images and hidden counts all stay out of the players' version and out of any non-GM response. Details are under "Probed and found fine".

## P1. Entry paths containing a comma cannot be printed (Important, confirmed)

`software/dmsuite/server/routes/codex.py:185` splits `paths` on `,`, and `Codex.svelte` (`printOut`) and `printing.py:68` both join or send paths that way. An entry file called `Smith, John.md` has the path `Smith, John`. The codex lists it, and the Print button sends `paths=Smith%2C%20John`, which the server decodes and splits into `Smith` and ` John`. Neither exists, so the response is 200 with `entries: []`, and the page reads "Nothing to print". Confirmed: with a `Smith, John.md` in the book, `paths=Smith, John&version=gm` returns `[]`. Surname-first names are common in a codex, so this will be hit.

Fix: accept repeated `paths` parameters (`Query(None)` as `list[str]`), have the web page and CLI send one `paths=` per entry, and drop the comma split. Keep the 200 cap on the list length. If the single comma-joined form must stay, document that commas are unsupported and return 404/422 for an unknown path instead of silently skipping it.

## P2. `kind` mode cuts at 200 before the visibility filter, so a handout can omit shown entries (Important, confirmed)

`codex.py:188-192`. The `[:200]` slice applies to every entry of that kind, hidden or not, and `shown` is computed afterwards. With 205 npc entries titled A000-A204 and one revealed npc titled "Zed", `kind=npc` for a player returns no entries, and the GM's players-version also returns none with `left_out: 200`. The revealed entry sits past the cut. Two consequences: the handout is wrong (the "Print every npc" button prints nothing for a player), and the set a player receives depends on how many hidden entries sort before theirs, which is a weak signal about hidden counts. The GM-side `left_out` is also off, since it counts against the truncated list. The GM version of the same request silently drops everything past 200 with no message.

Fix: filter by visibility first, then sort, then cap, and tell the GM when the cap was hit (for example `truncated: true`). 200 is generous, so a 422 above the cap is also acceptable.

## P3. The 200 cap counts duplicates (Nit, confirmed)

`codex.py:185-187`. `paths` of 201 copies of `inn` returns 422 even though the deduplicated list has one entry. Dedupe first, then cap. An empty `paths=` returns 200 with an empty list; `python -m dmsuite print 1 --paths ,` therefore writes a PDF that says "Nothing to print" and exits 0. The CLI should refuse an empty selection and exit non-zero.

## P4. `data-print-ready` is set before images have loaded (Nit, not run)

`PrintPage.svelte:34-37`. Blob URLs are created and `ready = true` is set in the same tick as `doc`. The `<img>` elements are added to the DOM by the next flush and decode asynchronously, so `wait_for_selector` can return, and `page.pdf` can run, while an image is still loading. The test entries have no images, so nothing covers this. I did not reproduce it. Fix: after setting `doc`, `await tick()` and then wait for every `img.decode()` (or count `complete` images) before setting `ready`; or expose a second marker the CLI waits on.

## P5. Overlapping loads and unreleased object URLs (Nit)

`PrintPage.svelte:24-39`. (a) If `query` changes while a load is in flight, two `load()` calls overlap and the older response can overwrite `doc` and `images` after the newer one, and set `ready` early. Guard with a request counter. (b) Object URLs are revoked only when a later load replaces them. They are never revoked on unmount, and if `api` or a `fetch` throws midway the URLs already created in `imgs` are dropped without revoking. Add an `onDestroy`/effect cleanup that revokes `images`, and revoke `imgs` in the catch. The impact is small, since the page is short-lived.

## P6. CLI error handling and the port race (Nit)

`printing.py`. (a) `_free_port` binds and releases the port before uvicorn binds it. If another process takes it in between, uvicorn exits in its thread and the CLI reports "the local server didn't start" with no retry. Passing a pre-bound socket (`server.run(sockets=[sock])`) removes the race. (b) `page.wait_for_selector` raising Playwright's `TimeoutError`, or a failed `goto`, is not converted to `PrintError`, so `__main__` prints a traceback instead of `dmsuite: ...`. (c) `create_app` opens the DB before the `try`, so an early `PrintError` ("no campaign", "no DM") leaves the DB open; lifespan only closes it when the server ran. The process exits right after, so this matters only if `print_pdf` is called as a library function. (d) The DM lookup takes `.first()` of an unordered query; fine while a campaign has one `dm`.

## P7. Print buttons open the page with `window.open(..., "_blank")` and no `noopener` (Nit)

`Codex.svelte` `printOut`. Same-origin, so there is no cross-origin risk, but `"noopener"` is free. Also, the GM's selected version is read at click time, which is correct.

## Probed and found fine

- Players' version content (confirmed by test and by reading): `shown` is filtered by `path in vis` for non-GM-version requests; `e.render(mine, gm=False)` drops unrevealed secrets and prints revealed ones as plain text, matching `read`. `links` comes from `visible_links(mine, as_gm)` over that same render, and `resolved` is null unless the target is in `vis`. This is the same exposure as `read`.
- A non-GM asking for `version=gm` gets 403 (tested). A non-GM omitting `version` gets `players`. An outsider gets 403 from `require_role`. `left_out` is only added for GMs, so players never see a hidden count. A player asking for a hidden path gets an empty 200, the same as a nonexistent path, so there is no existence oracle. I confirmed that with `paths=inn,inn` for a player.
- A GM asking for `version=players` gets exactly the players' view, including image flags only for revealed entries.
- Images: the print page loads them through the existing `/codex-image` route, which re-checks reveal status and path containment. The `image` flag is only set for shown entries.
- XSS: `markdown.ts` uses `html: false`, `linkify: false`, and markdown-it's default link validation (rejects `javascript:`, `vbscript:`, `file:`, most `data:`). Titles, kind, campaign title and `alt` go through Svelte text and attribute escaping. The print page rewrites every link to `resolved: null`, so no `#codex:` anchors are generated. Entry text is DM-authored in any case.
- Route regex: `/^\/campaign\/(\d+)(\/print)?(?:\?(.*))?$/` accepts `#/campaign/1`, `#/campaign/1/print` and `#/campaign/1/print?...`. Non-numeric ids and a trailing `/print/` no longer match and fall through to the campaign list, the same outcome the old `Number(...)` NaN path gave. A print route with no query gives `""`, so the server's 422 is shown as an error. Percent-encoded queries pass through unchanged to the API.
- CLI token: minted for the campaign's DM only, 0.25 hours, signed with the app secret and the user's current epoch, held only in the headless context's localStorage, never printed or written. The uvicorn server binds 127.0.0.1 and is stopped in `finally` (`should_exit`, `join(10)`); the app lifespan closes the DB. Running uvicorn in a non-main thread worked in the real PDF test.
- Print CSS: `:global(header)` and `.noprint` are hidden, body and `main` backgrounds and max-width are reset, entries break per page. This matches the App's markup, where the only chrome is `<header>` and `<main>`. The PDF test confirms hidden text and the hidden entry title do not appear.
- Empty `paths`, unknown paths, a `version` outside gm/players, both `paths` and `kind`, and neither, return the expected codes.

## Outcomes

All fixed on the branch, with regression tests in `test_codex_print.py` named after the finding.

- **P1 (fixed).** Entries are chosen with a repeated `path` parameter, so a path can hold commas. The
  page, the codex buttons and the CLI all send it that way.
- **P2 (fixed).** The 200 cap applies after hidden entries are dropped, so a player's revealed entry
  can't be pushed out by hidden ones. When the cap cuts the list, the response says how many more there
  were (`more`) and the page says so. `left_out` counts only entries hidden from players.
- **P3 (fixed).** Duplicates are dropped before the cap is counted. The CLI fails with "nothing to
  print" instead of saving an empty PDF.
- **P4 (fixed).** The page marks itself ready only after its images have decoded.
- **P5 (fixed).** Only the newest load lands, and object URLs are released when the page closes.
- **P6 (fixed).** The CLI hands uvicorn a socket it has already bound, so the port can't be taken in
  between. Playwright errors become `PrintError`, and the database is closed when the campaign isn't
  found.
- **P7 (fixed).** The print tab opens with `noopener`.
