# Review: dmsuite Phase 5 performance pass (T5.9), commit 548dab6

Scope: `software/dmsuite/table/view.py`, `table/vision.py`, `server/routes/table.py`, `server/main.py`, and
`tests/dmsuite/test_perf.py`. Tests run: `tests/dmsuite/test_perf.py` (55 passed) and the vision, token,
door and review-p2 files (65 passed). Scratch probes are in
`/tmp/claude-0/s/545933634910/scratchpad/review/` (`race.py`, `leak.py`, `leak_nofreeze.py`, `rplug.py`).

No information leak and no cross-player cache collision turned up. The findings are one memory-safety hazard
that the pool makes more likely, one resource leak from `gc.freeze()`, and smaller items.

## Findings

### T1 (Important, pre-existing in T3.17 but widened by this change): `View.__init__` prepares a geometry that is shared between threads

`software/dmsuite/table/view.py:36` (`prepared.prep(geom)`), reached from `cached_views` at
`view.py:254` (`View(hits[u][0], ...)`), with the shared store at `view.py:151-156` and the comment at
`view.py:149-150` ("prepared geometry isn't shared between threads").

In Shapely 2, `prepared.prep(g)` calls `shapely.prepare(g)`, which builds the GEOS prepared index on the
geometry object itself. The object in `_VIEWS` is the one every request's `View` wraps, so the comment is
wrong: each request gets its own `View` but not its own geometry. Two threads that both get a cache hit for
the same key, for example the GM's table (`full_token` calls `views.get` for every watcher to work out
`fogged`) and that player's own refetch after the same move, run `prepare` on the same object at once. A
thread that is still reading it (`wire_of`/`to_wire`, `known()`'s `unary_union`, `door_seen`) can overlap
the build as well.

Confirmed by running `race.py`: 6 threads on one 4000-vertex polygon, mixing `prep(g).covers(...)` with
`g.wkb`, `g.intersection(...)` and `set_precision(g.simplify(...))`, segfaulted (exit 139). Three
`prep`-only threads on the same polygon gave `tcache_thread_shutdown(): unaligned tcache chunk detected`
on one of three runs. Read-only threads were fine across three runs. So the failure is specific to
preparing a geometry other threads can see.

This commit makes the window wider: moves now end with the writer thread, the GM's refetch and each
player's refetch all asking for the same cached views within a few milliseconds, and the pool threads read
the geometries through `wire_of`.

Fix: prepare each view geometry once, before it is published. In `work()` (`view.py:246-249`), call
`shapely.prepare(view.geom)` on the pool thread before returning and before `_remember(_VIEWS, ...)`. After
that `prep()` finds it already prepared and only reads. Alternatively, give each `View` its own copy
(`shapely.from_wkb(shapely.to_wkb(geom))`), which costs more per request. Fix the comment either way. The
same applies to geometries in `_LITS`, which are read but never prepared, so they are fine as long as it
stays that way.

### T2 (Important): `gc.freeze()` in `create_app`'s lifespan leaks about 5 MB per app start and never undoes the threshold change

`software/dmsuite/server/main.py:25-34`, with the test at `tests/dmsuite/test_perf.py:353-358`.

`gc.freeze()` moves everything alive into the permanent generation, and nothing calls `gc.unfreeze()` at
shutdown. Every `TestClient(app)` in the suite (464 tests take `client` or `app`) starts the lifespan, so
each test's whole object graph (app, routes, SQLAlchemy mappers, compendium) is frozen and, once the test
ends and those cycles become garbage, never collected. `leak.py` starts and stops eight apps in one process:
`gc.get_freeze_count()` goes from 171k to 404k and max RSS from 145 to 180 MB, about 5 MB per app. The same
script with `gc.freeze` stubbed out stays flat at 151 MB (`leak_nofreeze.py`). Across the dmsuite suite that
could be a couple of GB of retained memory on a CI machine. The threshold stays at 20,000 for the rest of
the process too, which also affects anything else sharing it.

`python -m dmsuite print` is affected the same way: `printing.py:46-62` calls `create_app` and runs it with
`uvicorn.Server` on a thread, so the freeze happens mid-process with Playwright loaded. That is harmless
for a one-shot command, since it exits afterwards.

Fix: do this only when serving (`__main__.py:73-79`, just before `uvicorn.run`), or keep it in the lifespan
and restore on exit (`old = gc.get_threshold()` before, then `gc.unfreeze(); gc.set_threshold(*old)` after
`yield`). The `test_the_server_freezes...` test would then need to check inside the `with TestClient`
block, which it already does through the fixture.

### T3 (Nit): `wire_of` runs inside the write path for every missing view, and an exception there now fails the move

`software/dmsuite/table/view.py:246-249`.

`work()` calls `wire_of(view.geom)` for every view it computes, in every caller of `cached_views`,
including the snapshots taken by damage, conditions, death saves and token creation, where no player
refetch of the wire form may follow (a view that didn't change sends no notice). That is CPU spent on the
writer thread for nothing in those cases. It also moves a failure: `to_wire` raises `GEOSException` on an
invalid polygon (confirmed with a bow-tie ring), and `cached_views` previously raised that only in a
player's `GET /table`. Now the exception propagates out of `_POOL.map` and the `db.write` transaction
rolls back, so a token move returns 500. `player_view` already calls `signature()` (`set_precision` too), so
a geometry reaching this point is probably valid and the risk is low.

Fix: do the wire precompute only from `prefetch`/the `GET` path, or wrap it in `try/except Exception: pass`
so it is purely an optimisation.

### T4 (Nit): `_WIRES` can hold a lot, and `wire_of(known_view.geom)` mostly misses

`software/dmsuite/table/view.py:266-280`, `server/routes/table.py:1286-1289`.

The cache is 512 entries of `mapping(...)` output (nested tuples of floats). On a mapgen cave a single wire
form was 170 KB of JSON (see `to_wire`'s docstring), which is several times that as Python objects, so the
worst case is in the hundreds of MB. `known_view.geom` is a fresh `unary_union` on every GET, so its WKB
only repeats when nothing changed, and each miss adds an entry and evicts a useful one. Fix: a smaller cap
for `_WIRES` (say 64), or skip caching for `known_view`/`explored`.

### T5 (Nit): `snapshot` still calls the module-level `watchers`

`software/dmsuite/server/routes/table.py:486`. The `Views.watchers` memo was added for the GM table, but
`snapshot` runs `watchers(s, cid, sid)` straight away, and the move handler calls it twice (before and
after). One extra query per snapshot, so it only matters for consistency. Fix: use `views.watchers(cid, sid)`
there. Note the memo is safe to use in the `post` views since a token write can't change who watches a
scene.

### T6 (Nit): unlocked `OrderedDict` in `fog._parsed` is now hit from the pool threads

`software/dmsuite/table/fog.py:30-45`. `player_view` calls `F.geometry(fog)` in `work()`, so `fog._CACHE` is
read and written from up to 8 pool threads plus request threads with no lock (`get`, `[]=`, then
`popitem(last=False)` after a `len` check). Under the GIL each C-level call is atomic, and two threads
over the limit just evict twice, so I found no failure; it is the same shape of bug that review P3 fixed for
`_NODED`. Fix: take a lock around the lookup/insert, as `view._remember` does. Pre-existing for request
threads; only the concurrency level rises.

### T7 (Nit, pre-existing): `Looks` is shared across a retried `save`

`software/dmsuite/server/routes/table.py:1387` (`looks = Looks(cid)` outside `save`). Sheets are cached by
`(id, version)`, and the handlers bump `version` in Python before the flush. If `db.write` ever re-runs
`save` after a rollback, a stale `(id, version+1)` entry from the first attempt could be reused. I found no
retry in `storage/db.py:75-81`, so this is latent only. Passing `looks` into `token_events` (new in this
commit) doesn't change that.

## Probed and found fine

- **View key coverage (`_digest` in `cached_views`).** `_scene_key` has scene id, walls rev, light, vision,
  cols, rows, fog enabled and fog rev (or the revealed shape). `_token_key` has id, x, y, size, layer,
  hidden, light, senses, blinded and controllers, which are the inputs of `sight`, `eyes`, `scene_lit` and
  `on_table`. The player id is in the key. Scene ids are primary keys, and identical keys mean identical
  inputs, so two campaigns can only share a key when the views really are the same.
- **DOORS key (`routes/table.py:493-503`).** `doors_for` reads `sc.vision`, the normalised walls
  (secret flag, closed, locked, door ids and endpoints) and the view geometry. The vision is in the key,
  the geometry is a function of the key, and the walls come in through `rev`: every door toggle or wall edit
  goes through `W.bump` (`table.py:1903`, new `uuid4`) and an import normalises with a content hash of the
  raw file, so the same rev means the same segments. `normalize` returns an already-normalised dict
  unchanged, so there is no path that edits segments and keeps the rev. The cache is only used to compare
  snapshots, never sent to a client, and the key includes the player.
- **Wire cache (`wire_of`).** Keyed by SHA-1 of the geometry's WKB, so equal key means equal geometry and
  equal wire form. The shared dict is only serialised, never mutated.
- **Stale `Views`.** In `edit_token`, `pre` is built before any change and used for `before`, `visible_here`
  and the before-snapshot. `post` is built after `s.flush()` and used for `after`, the `token_events` call
  and the reply. The other handlers pass only `looks`, so `scene_notices` builds a fresh `Views` after the
  change as before. `Looks.derived` is keyed by `(ch.id, ch.version)` and every sheet write bumps the
  version before the next lookup, so sharing `looks` into `token_events` can't hand back a pre-change
  sheet (damage, death save, delete and create all paths checked).
- **Sweep keys.** `_sweep_eyes` uses the same segments (`blocking(walls, "sight")`), bounds, radius and key
  as `light.sees`, and the same eye selection and blind rules, so it fills the cache entries `sees` will
  read. A mismatch would only cost time, since `visibility` is keyed by rev, origin, bounds and radius.
- **`visibility` lock (`vision.py:213-227`).** Compute outside the lock, insert and trim inside; a duplicate
  compute is harmless and trimming uses `while`. `_NODED` already had its own lock.
- **Pool failures and shutdown.** `work` never waits on the pool, so there is no nested-wait deadlock. An
  exception from one task propagates from `list(_POOL.map(...))`, the other tasks finish in the background,
  and nothing is left half-written because `_remember` runs after the `map`. The idle workers are joined at
  interpreter exit. No `fork`/`ProcessPool` in `dmsuite`, so a forked child can't inherit a dead pool.
- **No SQLAlchemy objects in pool threads.** `work` reads only the plain `scene` dict and token dicts, and
  `prefetch` builds those on the calling thread.
- **`JSONResponse` output.** Against `jsonable_encoder` it rejects `set`, `datetime`, `Decimal` and pydantic
  models and keeps NaN as an error (both paths raise). I ran the dynamic-vision, vision, token, door and
  review-p2 test files with a hook comparing every `JSONResponse` body to `jsonable_encoder` output
  (`rplug.py`): no differences across 65 tests. Non-ASCII text is written unescaped, as before. The handler's
  data is plain dicts, lists, ints, strings and floats from JSON columns; a future `set` or `datetime` in
  `out` would now be a 500.
- **`gc` settings and `print`.** Python is 3.12, where the threshold semantics match the code. `print`
  starts the app on a daemon thread; the freeze and threshold affect that process only, which exits after
  printing (see T2 for the test-suite cost).
- **Tests.** `test_perf.py` passes alone (the freeze test needs the `client` fixture, so it doesn't depend on
  test order).

## Outcomes

- **T1 (not reachable; pinned).** A `View` is built inside `player_view` on the thread that worked out the
  shape, which prepares it before `cached_views` stores it, and the fog cache prepared its shape when it
  was parsed. So no shared shape reached two threads unprepared, and `prep` on a prepared shape only
  reads. A test now checks that every shape the view and fog caches hand out is prepared. It passes
  with and without the change below. The view threads also call `shapely.prepare` explicitly before
  publishing, so the guarantee doesn't rest on `View`'s constructor.
- **T2 (fixed).** The collector is tuned by `tune_gc()`, called by `python -m dmsuite serve` after it
  makes its one app, and by the perf check. `create_app` and the lifespan leave it alone. Tests check
  both cases. The serve test uses a temp data folder and puts the collector back afterwards.
- **T3 (fixed).** A failure making the wire shape on a view thread is ignored; the refetch makes it, or
  reports it, as before.
- **T4 (fixed).** The wire cache holds 64 entries.
- **T5 (fixed).** `snapshot` uses `views.watchers`.
- **T6 (fixed).** The fog cache takes a lock, and a second parse of the same fog keeps the first entry.
- **T7 (noted).** `db.write` doesn't retry, so a `Looks` reused across a retried `save` can't happen
  today. If retries are added, each attempt needs its own.
