# Review: DM suite Phase 5, map library, renders and export (T5.1 to T5.4)

Scope: `table/renders.py`, `server/routes/maps.py`, the new `export_scene` route and `export_uvtt` in `table/scenes.py`, `uvtt_problems` in `mapgen/export.py`, the settings and lifespan hook, `MapLibrary.svelte`, the `MapView.svelte` and `CampaignPage.svelte` wiring, `lib/assets.ts`, and the tests for them. I read the code against TASKS T5.1 to T5.4 and DECISIONS P5-D1 and P5-D2, and ran `tests/dmsuite/test_map_renders.py`, `test_scene_export.py` and `tests/mapgen/test_m5_export_cli.py` (82 passed). Where a finding says "confirmed by running", I used a throwaway script in the scratchpad `review/` folder. Everything else is from reading. The path and role checks held up: I couldn't get a recipe or thumbnail path out of `maps/`, and players and other campaigns' GMs get 403 or 404 on every new route. Events use audience `gm`, which `can_see` and `_visible` hide from players.

## Findings

### M1. Important: the thumbnail effect re-attaches handlers on every state write, and fetches every library file at once
`web/src/components/MapLibrary.svelte:30-37`. The effect reads `thumbs[key]` (so it tracks `thumbs`) and its `.then` writes `thumbs = {...}`. Each write re-runs the effect. Every key whose request is still in flight still reads `undefined`, so `thumbUrl(...)` returns the same cached promise and a new `.then` is attached to it. With N maps and N pending requests, completion k adds N-k more handlers, so handlers grow as roughly N squared. Every handler later does an O(N) object spread and triggers another run. There's also no limit on concurrent requests: the library holds up to 2000 files and all of them are requested on mount. Failure and success also use the same path, so a failed key is cached as `""` forever for that version. Not run (no browser here); this follows from Svelte 5's tracking of reads in an effect.
Fix: record "requested" keys in a non-reactive `Set` (or `untrack` the read of `thumbs`), request only keys not in the set, and load lazily (`loading="lazy"` with the fetch done on intersection, or a small concurrency pool).

### M2. Important: thumbnail version bumps on every job state change, and blob URLs are never freed
`CampaignPage.svelte:104` bumps `mapChanges` on every `map.render` event, which is three per render (queued, running, done or failed). `MapLibrary` uses it as the thumbnail version, so each bump refetches every library thumbnail under a new key and creates a new `URL.createObjectURL`. `lib/assets.ts:22-39` keeps the promise map forever and never calls `revokeObjectURL`, and `thumbs` state also keeps every old `${v}/${path}` key. A GM who renders a dozen times with 100 maps leaks thousands of blobs. The comment in `assets.ts` says the version "changes when a render finishes", which isn't what the page does.
Fix: bump a separate counter only when `payload.state === "done"` (and for the path concerned), key the cache by path only plus that path's own version, and revoke the previous URL when replacing it.

### M3. Important: thumbnail decoding skips the `DECODE` semaphore
`server/routes/maps.py:358-363`. Image import and export take `async with DECODE` (two decodes at once, per review S4). `make_thumb` runs in `asyncio.to_thread` with no limit, and the UI requests every thumbnail together (M1). A PNG under the 36 Mpx cap decodes to about 110 to 145 MB, and `convert("RGB")` runs before `thumbnail()`, so a copy of that size is made again. Six to a dozen concurrent requests (browser limit per host, plus several GMs) can reach one to two GB. A `.dd2vtt` adds the JSON text, the base64 decode and the image on top.
Fix: wrap the call in `async with DECODE` (import it from `routes.table`, or move the semaphore somewhere shared), and call `thumbnail()` (or `reduce`) before `convert`, using `im.draft` for JPEG as already done.

### M4. Important: the render child is spawned with `preexec_fn` from a threaded server
`table/renders.py:220-223` and `_limits` at 174-182. `preexec_fn` runs Python code between fork and exec. The server uses threads (`asyncio.to_thread`, SQLite writer), and the Python docs warn this can deadlock if another thread holds a lock (import lock, logging, allocator) at fork time. The failure would be a render that hangs before exec; the 600 s timer starts after spawn returns, so it wouldn't catch it. The limit itself is small.
Fix: skip `preexec_fn` and apply the limit in the child, for example by running `[sys.executable, "-c", "import resource, runpy, sys; resource.setrlimit(...); sys.argv=...; runpy.run_module('mapgen', run_name='__main__')"]`, or use `prlimit` from util-linux when present.

### M5. Nit: recipe spelling defeats the "already queued" check, and a symlinked recipe renders under another name
`table/renders.py:118` compares the raw `rel` strings. Confirmed by running: with `maps/b.map.yaml` queued, `maps/./b.map.yaml` and `maps//b.map.yaml` are both accepted as new jobs (all three show `queued`), so a double click through a different path, or a script, queues duplicate renders, and the UI's `lastJob(r.path)` match misses them. Separately, `submit` passes the symlink-resolved path to mapgen, whose output stem comes from the target's file name (`stem_of`), while `outputs_for(rel)` uses the link's name. Confirmed by running: `maps/a.map.yaml` -> `b.map.yaml` resolves to `b.map.yaml` but `outputs_for` says `maps/mapgen/a.*`. Rendering the link writes `b.png` and then fails with "mapgen finished but wrote no map" (or, worse, looks successful if an older `a.*` was newer than `started - 1`).
Fix: normalise `rel` to `p.relative_to(root).as_posix()` of the lexical path (`os.path.normpath`) before comparing and storing, and either pass mapgen the link path, or reject recipe symlinks, or take the stem from the resolved file.

### M6. Important: exported lights lose their bright radius
`table/scenes.py:204-210`. Universal VTT has one `range`; export writes `dim / 5`, and import (`walls.normalize`) rebuilds `bright = dim / 2`. Confirmed by running: a light with `dim=30, bright=10` comes back from `export_uvtt` -> `read_dd2vtt` as `dim=30, bright=15`. The docstring says "radii go back to squares from the dim radius", but the round-trip test (`test_export_round_trips_walls_doors_and_lights`) only uses imported lights, whose bright is already `dim/2`, and `test_export_of_gm_edits` adds `bright: 10` but only asserts `range`. So the one case where it differs is untested. This matters if the export is later re-imported (the stated round-trip purpose); for Foundry itself it only loses information.
Fix: either say in P5-D2 and the README that bright is not kept, or write it in a field the importers ignore (for example `"bright"` on each light, and read it back in `normalize`). Add a test with a non-default bright.

### M7. Nit: `export_uvtt` takes `cols` and `rows` and ignores them, and `uvtt_problems` can't see the mismatch
`table/scenes.py:185`, route at `table.py:1067-1074`. Size comes from the image and `grid` only. That's right while `cols == w/grid`, but the signature suggests otherwise, and nothing checks that the scene's stored `cols`/`rows` agree with the image (`uvtt_problems` compares image to `map_size`, which export itself derived from the image, so the check is circular for exports). Drop the parameters or assert on them.

### M8. Nit: lossy edges in the export that aren't covered by P5-D2's list as far as I could see
Windows and secret doors become plain walls (documented), but a closed window therefore blocks sight in the other VTT. A scene image that is JPEG is re-encoded to PNG at `compress_level=3`, which for a 30 Mpx scene gives a file and base64 string in the tens of MB, all built in memory (file bytes, PNG, base64, `json.dumps`, response body). A palette image with transparency keeps the "P" mode and falls outside the `("RGBA","LA","PA")` check, so alpha is dropped; `clean_image` already converts these to RGBA, so only unusual stored files hit this. Door `locked` is dropped (documented). I'd note the size cost in the README.

### M9. Nit: the kill path is tested only for the direct child, and the orphan case isn't handled
`tests/dmsuite/test_map_renders.py:166-182, 202-215`. Both tests run `python -c "sleep(30)"` and check elapsed time. Neither starts a grandchild, so `killpg` isn't proved, and `test_close_kills_a_running_render` never checks the process is gone, only that `close()` returned in under 5 s. Also `start_new_session=True` means a SIGKILLed or crashed server leaves the render running until it finishes (up to unbounded, since the timer lives in the parent). Suggest asserting `os.kill(pid, 0)` raises after `close()`, with a shell child that backgrounds a sleep, and on Linux adding `PR_SET_PDEATHSIG` or a child-side `signal.alarm(timeout + 5)`.

### M10. Nit: child output is read without a size bound, and error text can still show server paths
`renders.py:220-225` collects all stdout and stderr in memory until exit (`communicate`). A recipe or library that prints in a loop for 600 s could grow the parent's memory (the RLIMIT_AS only covers the child). `_clean` rewrites the recipe, campaign folder and `software/` paths, but the last six traceback lines can still contain site-packages or interpreter paths, which any co-DM sees in the job error. Read stderr with a cap (keep the last few KB) and discard stdout (`DEVNULL`); also strip `sys.prefix`.

### M11. Nit: `recipes()` limit only stops the inner loop
`renders.py:57-58`. `break` leaves the file loop but `os.walk` continues into the next directory, so more than `limit` entries can be returned, and each costs a `resolve()`. Use `return sorted(out)` as `map_library` does.

### M12. Nit: a render writes its three files in place, and a timed-out one can leave a mismatched pair
mapgen writes `.png`, `.meta.json` and `.dd2vtt` directly. A kill between the PNG and the `.dd2vtt` leaves a new PNG beside an old `.dd2vtt`. `recipe_entry` then reports both as present, and `stale` uses the older mtime so it may say "changed since this render" for a recipe that wasn't edited. Failed jobs don't clear `outputs`. Low impact; mention in the UI text or write to a temp folder and move on success.

### M13. Nit: three events per render are stored for good
`maps.py:328-330` appends an `events` row for each state change, and the browser keeps them all in `events`. They never appear in the log, but they count against replay on reconnect. Consider not persisting `queued` and `running`, or using a broadcast-only path. Also `changed()` can raise (for example during shutdown after `db.close()` is imminent) and the exception is only seen by `gather(..., return_exceptions=True)` in `close()`; during normal running the done callback discards the task and Python logs "Task exception was never retrieved".

### M14. Nit: the library list shows a recipe's PNG as a separate "map file"
`MapLibrary.svelte:41-42`. `fromRecipe` holds only each recipe's `.dd2vtt` output, but `map_library` also lists the matching `mapgen/<stem>.png`, so every rendered recipe shows a second "Map files" row for the PNG (importing it makes a scene with no walls, which is easy to click by mistake). Add `outputs.png` to `fromRecipe`.

### M15. Pre-existing: mapgen includes resolve outside the campaign
`mapgen/recipe.py:119-123` resolves `include:` as `base / name`, so `../../x` or an absolute path reads any YAML-ish file, and a parse error is echoed in the job error. It's only reachable by someone who can write a recipe in the campaign folder, which no route here lets a GM do, so I'm not calling it a hole in this change; worth a note if recipe upload is ever added.

## Checks that held

Recipe and thumbnail path handling: `..`, absolute, backslash, NUL, hidden folders, symlinks leaving `maps/` all return 404 (read plus the existing tests). Roles: all five new routes call `require_role` with the GM roles first. The thumbnail cache key includes campaign id, path, size and mtime_ns, and the write is atomic and runs on the loop thread, so two requests in one process can't interleave on the temp file. `submit` is only called from an `async def` route, so `get_running_loop()` is valid. A job that fails before spawn (bad command) is caught in `_run`, marked failed and notified, and the worker continues. After `close()` cancels the worker, a later `submit` starts a new one (`self._worker.done()`). The export filename is reduced to ASCII.

## Outcomes


Fixed on the branch, with regression tests in `test_map_renders.py` and `test_scene_export.py` named
after the finding:

- **M1, M2 (fixed).** `MapLibrary` asks for each thumbnail once per file and finished render, keyed by the
  id of the last done job for that file, in a plain set the effect doesn't track. Replaced object URLs are
  revoked, and the rest when the panel goes. `thumbUrl` no longer caches.
- **M3 (fixed).** Thumbnails shrink before converting, and decode two at a time behind their own
  semaphore.
- **M4 (fixed).** No `preexec_fn`. The child is `python -m dmsuite.table.render_child MB ...`, which sets
  its address-space limit itself before importing mapgen (`test_m4_...` checks the limit in a child).
- **M5 (fixed).** A job's path is the recipe file's own path relative to the campaign, so other spellings
  and links are the same job and the outputs follow the real file's name.
- **M6 (no change, documented).** UVTT has one range per light. The dim radius is kept and bright reads
  back at half, as for every imported light. The export's docstring says so and `test_m6_...` pins it.
- **M7 (fixed).** `export_uvtt` takes the image, grid and walls only; the map size comes from the image.
- **M8 (part fixed).** A palette image with transparency keeps its alpha. Windows, secret doors and locks
  stay as documented. The memory cost of a very large export is noted in the log.
- **M9 (fixed).** `test_m9_...` starts a grandchild and checks the process-group kill reaches it. The
  child asks Linux to kill it if the server dies (`PR_SET_PDEATHSIG`).
- **M10 (fixed).** Child stdout goes nowhere and stderr keeps only its last 64 KB; traceback frames are
  dropped from the error.
- **M11 (fixed).** `recipes()` stops at its limit.
- **M12 (fixed).** mapgen writes into a hidden `.render-<id>` folder, and the files move into `mapgen/`
  only when the render succeeds, so a failed or killed render keeps the last good map.
- **M13 (fixed).** Only done and failed are events; a failure to record one is logged, not raised.
- **M14 (fixed).** A recipe's PNG is no longer listed as a separate map file.
- **M15 (pre-existing, not changed).** No route writes recipes. Worth closing if recipe upload is added.
