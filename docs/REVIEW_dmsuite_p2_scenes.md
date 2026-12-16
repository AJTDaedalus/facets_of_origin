# Review: DM suite Phase 2, scenes slice (feat/dmsuite-p2-scenes)

Checked with throwaway tests (deleted) against the fixtures in tests/dmsuite. "Code-read" means not run.
The access rules held under probing: players got no scene, image or `walls` they weren't shown, symlinks out of
`maps/` were refused at import, `..` and hidden folders were refused, chunked uploads are capped, and scene.* event
audiences are correct (`gm`, `gm+<uid>`, `all`). Defects follow.

## Important

**S1. Unhandled exceptions on crafted import sources (500).** `software/dmsuite/table/scenes.py:178` (`resolve_source`).
Input: POST `/scenes` `{"source": "maps/a\u0000.png"}` raises `ValueError: embedded null character` from `Path.resolve()`.
`{"source": "maps/" + "a"*260 + ".png"}` raises `OSError [Errno 36] File name too long` from `resolve()`/`is_file()`.
Observed: exception out of the handler. Expected: 404. Only GMs can send it, so it is a robustness bug, not an escalation.
Fix: catch `(OSError, ValueError)` in `resolve_source` and re-raise `FileNotFoundError`; reject `\0` up front.

**S2. Deeply nested dd2vtt crashes the import with RecursionError.** `scenes.py:105`. `read_dd2vtt` catches only
`ValueError`/`UnicodeDecodeError`. Input: a file `{"a":[[[[...` nested 200000 deep, under `maps/`. Observed: `RecursionError`
escapes (500). Expected: 422. Fix: add `RecursionError` to the except tuple (and `MemoryError` is not worth catching).

**S3. 16-bit grayscale PNGs turn out solid white.** `scenes.py:63`. Input: a PNG of mode `I;16` with value 300 (or
40000). Observed: `convert("RGB")` clips to 8 bits, so every pixel is (255,255,255). Expected: the picture, scaled.
Hit by real heightmap or scan style maps. Fix: for modes `I;16*`/`I`/`F`, scale to 8-bit first
(`im.point(lambda v: v / 256)` after `convert("I")`, or numpy-free `ImageMath`), or reject those modes with a 422.

**S4. A 275 KB file costs about 520 MB and 1.3 s on the event loop's thread pool.** `scenes.py:46-71`.
Input: a solid-colour 8192x8192 RGBA PNG (275,067 bytes). Measured `ru_maxrss` growth 524 MB for one `clean_image` call
(decode plus `convert` plus encode copies). `MAX_SIDE` allows 67 Mpx, just under Pillow's 89 Mpx bomb threshold, and
`MAX_IMAGE_BYTES` doesn't bound pixels. Several GM uploads or imports in parallel (each goes through
`asyncio.to_thread`) multiply this. Fix: cap pixels (about 25-35 Mpx) in addition to side length, and gate
`clean_image` with a small semaphore.

**S5. The map shows the previous scene's picture under the new scene's frame.** `web/src/components/MapView.svelte:36-44`.
`scene = t.scene` is assigned before `image = await assetUrl(...)`. While the new image downloads, or if it fails
(a player's scene changes between `GET /table` and `GET /assets/<h>`, which gives 404, and the catch only sets `error`),
`image` is still the old scene's object URL, drawn at the new scene's `width`/`height` with the new grid. Observed by
code-read only. Fix: set `image = ""` (or load into locals and assign `scene` and `image` together) before awaiting.

**S6. Overlapping `load()` calls can leave the wrong scene on screen.** `MapView.svelte:31-50` (code-read only).
Each `scene.changed` event, `preview` change and `activate` starts a `load()`; nothing orders them. If GM switches scenes
twice quickly, the response for scene A can resolve after the one for B and overwrite it, and the player's view then
stays on A until the next event. Fix: a request counter (`const n = ++seq; ... if (n !== seq) return;`) after each await.

## Nit

**S7. Previewing a deleted scene gets stuck.** `MapView.svelte:31-34`. A second GM deletes the scene that this GM is
previewing: `GET /table?scene=<id>` now returns 404, `preview` is never reset, and the effect only re-runs when
`preview`/`changes` change, so the map shows "no such scene" until the GM clicks something. Deleting a non-active scene
also emits no event, and rename emits none (`table.py:170-196`), so other GMs' scene lists go stale. Fix: on a 404
from `/table?scene=` set `preview = null`; emit a `scene.deleted`/`scene.renamed` event with audience `gm`.

**S8. Map library lists symlinks that import then refuses.** `scenes.py:152`. `maps/leak.png -> ../outside.png`
appears in `GET /map-library` (checked against `root`, not `root/maps`) and POST gives 404 (checked against
`root/maps`). Also `maps/vis.png -> maps/.hidden/x.png` imports successfully, bypassing the hidden-folder rule.
No data leaves the campaign folder in either case. Fix: use one check in both places (resolve, `is_relative_to(root/"maps")`,
no hidden component in the resolved relative path).

**S9. `walls` is stored unbounded and returned from the list route's query each time.** `scenes.py:117-120`,
`table.py:139`. Only the list lengths are capped (20000), not item size or depth, so a 60 MB file stores up to about 60 MB
of JSON per import, repeatable ("Import again"). `GET /scenes` loads every scene's `walls` blob just to count them, and
the UI calls it after every change. Code-read only. Fix: validate items as `{x,y}` points or known light/portal shapes,
cap the serialised size, and use `defer(Scene.walls)` plus a stored count for the list.

**S10. No upload quota.** `table.py:77-90`. Unique images are stored forever (no delete route, `Asset` rows never
removed when scenes go), so a GM can fill the data volume with 20 MB images. Also `store.put` and `p.read_bytes()` (up to
60 MB) run synchronously on the event loop at `table.py:77` and `table.py:131`; use `to_thread`.

**S11. Zoom buttons are unclamped.** `MapView.svelte:~113`. `zoom()` multiplies `vw`/`vh` with no limits (the wheel
clamps to `grid*3`..`4*width`), so repeated "+" drives `vw` to 0 and the SVG stops rendering; "Fit" recovers it. Panning
is unclamped too, so the map can be dragged out of view. Pan/zoom maths itself checked by hand: `toMap` letterbox offset
and the wheel's zoom-about-cursor update are consistent.

**S12. Log line shown to players with an override.** `CampaignPage.svelte:~140`. A global `scene.changed` (audience
`all`) prints "the table moves to a new scene" to a player who has an override and sees no change. Cosmetic.

## Pre-existing
None found in the touched lines.

## Outcomes (2026-12-16)

All twelve are addressed. S1–S4, S8, S9 and S12 have regression tests in
`software/tests/dmsuite/test_review_p2_scenes.py`.
- **S1:** import paths with a NUL byte or an over-long component return 404.
- **S2:** deeply nested JSON is refused as unreadable.
- **S3:** 16- and 32-bit grey images are scaled to 8 bits instead of clipped.
- **S4:** images are capped at 36 million pixels as well as 8192 px a side, and at most two are decoded at
  once.
- **S5–S7:** the map view drops the old image as soon as the scene changes. Only the newest load may change
  the screen, and a deleted preview falls back to the shown scene.
- **S8:** the library and the import both resolve links and refuse anything that lands outside `maps/` or
  in a hidden folder.
- **S9:** walls, portals and lights are rebuilt from their numeric fields only, with a cap of 200,000 points
  in total.
- **S10:** file reads and writes run off the event loop. A storage quota isn't added, since only GMs
  upload. This is noted for Phase 5's backups work.
- **S11:** the zoom buttons share the wheel's limits.
- **S12:** a global scene change lists the players who keep their own scene, and their log skips the line.

Verified with `python -m dmsuite check`: the frontend checks and build, 383 pytest tests, and the browser
flow (which imports the rendered demo map and shows it to both players).
