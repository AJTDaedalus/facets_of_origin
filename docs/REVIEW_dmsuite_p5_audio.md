# Review: DM suite phase 5, ambient audio (T5.5, T5.6)

Scope: the uncommitted change on `feat/dmsuite-p5-audio`: `table/audio.py`, `server/routes/audio.py`, migration 0011, the `Scene.playlist` column, the two Svelte components, the CampaignPage wiring, `test_audio.py` and `test_phase5_ambient_audio`. I read all of it and ran `python -m pytest tests/dmsuite/test_audio.py -q` (43 passed). I did not run the browser flows. The privacy side holds up: I found no way for a player or spectator to learn a file name or fetch a track other than the playing one through the routes, events, replay or scene serialisation (details at the end). The findings are mostly about the playback loop depending on one GM tab, races in the player component, and memory and CPU cost.

## Findings

**A1. Important. The playlist only advances while a GM browser is open, unblocked and playing.**
`AudioPlayer.svelte:76-85` and `:65-69`. `advance()` is called from the `ended` handler and from `sync()`, and only when `isGm`. `sync()` runs only on `load()`, which runs only on an `audio.changed` event, so there's no timer.
Scenarios:
- (a) The GM closes the tab or the laptop sleeps. The track ends, nothing calls `next`, the server state still says "playing, started at T". Players hear silence until a GM returns. With `loop` on a one-track list the music stops after one pass.
- (b) The GM's own browser is blocked from autoplay (a GM who never clicked, or a fresh co-DM tab). `el.play()` rejects, so `ended` never fires and nothing advances. Players with sound enabled get one track and then silence, and the GM sees only "music is playing".
- (c) A player joining after the track's end sees status "ended" and nothing else.
The log entry admits (a), but (b) is a silent failure with no signal anywhere.
Fix: derive the advance from the clock, not from the element. Cheapest: have every client compute `pos >= duration` and, for loop-on-single-track, set `el.loop` locally. For multi-track, have the server learn the duration (the first GM browser that loads a track could PUT it, or read it with a small header parser) and compute the current track lazily in `read_state` ("if now - started >= duration, step the state") so a late `GET` and a late joiner both land on the right track without any browser. At minimum, show the GM a visible warning when their element is blocked while a track is playing.

**A2. Important. Overlapping `sync()` calls can leave the wrong track loaded, and one of them hangs forever.**
`AudioPlayer.svelte:53-74`. The `seq` guard in `load()` (`:45`) only protects `st = s`. Once `sync()` is past it, nothing stops an older call. Sequence: event 1 starts `sync()` A, which awaits `trackUrl(h1)` (a whole-file blob download, so seconds on a 50 MB track). Event 2 (the GM skipped) starts `sync()` B for `h2`. If B's download finishes first, B sets `el.src = url2`, and A then finishes and sets `el.src = url1; srcTrack = h1`. The element now plays the old track while `st.track` says `h2`. It's only repaired by the next event. Also, both calls assign `el.onloadedmetadata`, so the earlier promise (`:61`) never resolves and that async function leaks suspended. A's `pos` is read from the latest `st` but applied to the stale source.
Fix: take a ticket at the top of `sync()` (`const mine = ++syncSeq`) and return after every `await` if `mine !== syncSeq`. Wait for metadata with `addEventListener(..., {once: true})` plus a timeout, and remove the listeners when superseded.

**A3. Important. Tracks are downloaded whole into memory, cached forever and the object URLs are never revoked.**
`AudioPlayer.svelte:20, 27-36`. Every distinct track played through the component stays in `urls` as a resolved blob URL for the life of the page, and nothing revokes them (no `URL.revokeObjectURL`, no `onDestroy`). Failure case: a three-hour session with a 20-track rotation of 8 to 50 MB files leaves hundreds of MB to a GB of blobs resident on a phone. Playback also can't start until the full file has arrived (a late joiner on a poor connection hears nothing for a long time, then seeks). The `src` variable (`:18`) is dead.
Fix: keep at most the current track (and maybe one prefetched next), revoke on change and on unmount. If streaming is wanted, the server could accept a short-lived signed URL, since `<audio src>` can't send a bearer header; the hash is already a per-campaign capability only for the playing track, so a `?t=` query token tied to the playing hash would work.

**A4. Important. Hashing runs on the single DB writer thread, and the library endpoint hashes everything.**
`routes/audio.py:238-245, 339-340, 247-256, 347-358`, `audio.py:72-86`. `set_state` calls `gm_view` and `player_view` inside `change()`, which runs on `db.write`'s one writer thread (`db.py:61`). A cold `track_hash` of a 50 MB file reads and hashes the whole file there, so every write in the app (chat, rolls, token moves) waits behind it. The cache usually hides this because the GM panel's `GET /audio` hashed it first, but the panel is optional: playing a playlist via the API, or after a restart (the cache is in memory), or after the file is touched, takes the cold path. Separately, `GET /audio` hashes every file under `audio/` (up to 2000 files at 50 MB, so up to 100 GB on a first call), and `GET /audio/track/{h}` for a GM calls `A.library` and `A.hashes` on all of it each time to find one path. Confirmed by reading only; I didn't time a cold run.
Fix: compute the hashes before entering `db.write` (the path is known from `st`/`sc.playlist`, so do it in `asyncio.to_thread` first and pass the results in), and have the GM track route try the current state's path first and fall back to the scan. Consider hashing lazily in the library listing (return path, size, mtime, and fill the hash when the track is played or previewed). The cache can also take a lock so two threads don't hash the same file at once.

**A5. Important. `AudioPanel` reloads the library, scenes, table and playlist on every table event.**
`CampaignPage.svelte:320`, `AudioPanel.svelte:139`. `changes={audioChanges + tableChanges}` re-runs `loadAll()` (five requests including `GET /table`, and a directory walk) on every token move, fog change or door toggle while the panel is open. During a drag-heavy combat, with the panel left open, that's a request storm per GM. It also races: `loadAll` and `loadPlaylist` aren't sequence-guarded, so an older response can overwrite `tracks` after the GM has just saved a reorder.
Fix: pass only `audioChanges` and reload the scene list on `scene.*` events specifically; add a sequence guard like `AudioPlayer`'s.

**A6. Nit. `next` and `previous` while paused start playback.**
`audio.py:130-131`. `_goto` sets `paused: None`. Confirmed by running: `A.next_track(A.pause(A.play({},1,PL,0,0.0),5.0),9)["paused"]` is `None`. A GM who pauses to talk, then skips ahead, restarts the music for the table. Probably intended for "next", but the UI shows a Resume button right beside it and nothing says so. Decide and test it either way.

**A7. Nit. Loop plus shuffle can replay the same track back to back at the wrap.**
`audio.py:143-147`. The order is reshuffled in full when it wraps, so the first entry can be the track that just ended. Confirmed by running: with three tracks, 166 of 500 wraps repeated the last track. Fix: reshuffle until `order[0] != last` when `len(order) > 1`.

**A8. Nit. The end of a non-looping list drops loop and shuffle.**
`audio.py:141-142`, `routes/audio.py:314-315`, `AudioPanel.svelte:169-172`. `next_track` at the end and `stop` both return `{}`, which loses the settings, and the checkboxes are `disabled` while nothing plays, so a GM can't set loop or shuffle before pressing Play. Fix: keep a separate `KeyValue` or a `prefs` object, or accept `loop`/`shuffle` on the Play button (the route already does).

**A9. Nit. `loop` and `shuffle` actions with no `value` silently turn the setting off.**
`routes/audio.py:330, 337`. `bool(None)` is `False`. Reject a missing `value` with 422 for those two actions.

**A10. Nit. No-op actions still write two events.**
`routes/audio.py:338-341`. A second `pause` returns the same state (`audio.py:119-120`) but still appends a gm and a players event and broadcasts them. Each change also stores the full `playlist` (up to 200 paths) in the GM copy. A one-hour session with a 5-minute rotation and a pause or two writes only a few dozen of these, so it's small, but a zero-length or undecodable track with loop on is a storm (see A12). Fix: return early when `new == st`, and drop `playlist` from the event payload (the GM client re-fetches state anyway).

**A11. Nit. The `error` text in `AudioPlayer` is never cleared.**
`AudioPlayer.svelte:16, 49, 79`. A GM pressing Stop as a track ends gets a 409 "nothing is playing" from the pending `advance()`, and a player whose fetch lost the race with a skip gets "track 404". Both messages stay on screen until reload. Fix: set `error = ""` at the start of a successful `load()` and `sync()`.

**A12. Nit. A failed or zero-length track is handled poorly.**
`AudioPlayer.svelte:61, 63-73`. `onerror` resolves the wait, then `el.play()` rejects and the UI shows "Enable sound" (`blocked = true`), which is misleading and can't be fixed by clicking. The GM never advances past it. In the other direction, a valid file with duration 0 makes `pos >= dur` true on every `sync()`, so with the GM present it calls `advance()`, the event arrives, `sync()` runs again, and with loop on that's an unbounded event loop. Fix: read `el.error` and show "can't play this file"; guard `dur > 0`; rate-limit `advance()`.

**A13. Nit. The GM stalls forever on a track whose file is gone.**
`routes/audio.py:242`, `AudioPlayer.svelte:55-57`. `track` is `None`, status is "missing", `advance()` is never called, and the playlist doesn't move on. Test `test_a_playlist_track_deleted_later_plays_nothing` only checks that the hash is `None`. Fix: the GM client should advance after a short delay when its own state says "missing" (or the server's lazy-step from A1 should skip unresolvable entries).

**A14. Nit. Non-finite volume in `localStorage` throws.**
`AudioPlayer.svelte:22, 24`. `Number("abc")` is `NaN`, and `el.volume = NaN` throws in the effect. Guard with `Number.isFinite` and clamp to 0..1.

**A15. Nit. Clock offset ignores latency.**
`AudioPlayer.svelte:46`. `offset = s.now - Date.now()/1000` is taken when the response lands, so each browser is behind by about half its round trip. A 300 ms mobile RTT gives a 150 ms skew against the GM, within the 0.5 s tolerance and the test's one second. Fix if it ever matters: sample before and after the request and use the midpoint.

**A16. Nit. Player-side metadata can still give names away.**
`routes/audio.py:362`. The route sends the file bytes, so ID3, Vorbis comment or M4A tags (title and artist) are readable by the player's browser, and the hash of a well-known file confirms what it is. Neither reveals the file name, which is what the requirement says, but a track tagged "The Betrayal" defeats the purpose. Worth one line in the GM-facing docs, or strip tags on serve.

**A17. Nit. `AudioPanel` edits are read-modify-write from a stale local list.**
`AudioPanel.svelte:141-155, 182`. Two quick clicks on "Up", or a co-DM editing at the same time, make the second `PUT` overwrite the first, and the Play button sends an index into the server's current list, which may now differ from what's on screen. Fix: send `play` with the path rather than the index, or add a version check to the playlist `PUT`.

**A18. Nit. A symlinked `audio/` folder or symlinked files yield an empty library with no message.**
`audio.py:43-49`. Rejecting links that leave the folder is right, but a user who links `audio/` to their music directory sees "No audio files under audio/" with no reason. Confirmed by reading, and `test_library_skips_a_link_out_and_an_oversized_file` pins the behaviour for files. Add the reason to the empty-library message.

**A19. Pre-existing. `db.write` has no per-campaign serialisation beyond the single writer.**
Concurrent GM `PUT /audio/state` calls are safe (one writer thread, read-then-write inside one transaction), and `if_index` works for the "two tabs both saw track 0 end" case I traced: for lists of two or more the second `next` is skipped. For a one-track loop both calls pass `if_index` (the index is 0 again) so the track restarts twice in a row; harmless but audible as a skipped beat. `if_index` could carry `started` instead of the index.

## Tests: do they prove what they claim?

- `test_player_fetches_only_the_playing_track` and `test_a_track_hash_from_another_campaign_is_refused` are real checks, but the second uses a different file body ("other" bytes) so it would pass even if the lookup were by content hash across campaigns. Add one with byte-identical files in two campaigns (the route would still refuse it because lookups are per campaign, which is the right behaviour, but the test would then prove it).
- `test_play_a_scene_playlist_and_players_get_only_a_hash` checks that "betrayal" doesn't appear in the player's events. It doesn't check for `audio/` or the playlist keys, so a leak of a different name would pass. Assert on the payload keys instead (`{"playing","track","started","paused","loop"}`).
- There's no test for: a player's WebSocket not receiving the `gm` copy, backlog replay with `since=0` for a player, `next` while paused, the loop-plus-shuffle wrap, the single-track loop double-advance, an unreadable `audio.state` row, or the cold-hash path inside `set_state`. `test_state_survives_a_restart` covers persistence only.
- The e2e test is the only coverage for AudioPlayer, and it drives a good tone, so it can't see A1(b), A2, A3, A12 or A13. I didn't run it.

## What I checked and found sound

- Path handling: `resolve_track` rejects `..`, absolute paths, backslashes, NULs, non-`audio/` prefixes, hidden components, unknown suffixes, non-regular files, and any symlink resolving outside `root/audio` (checked against the resolved path, so an `audio` symlink to another folder fails closed). The `track` route re-resolves from the server's own path, never from the client's string.
- Player visibility: `track` takes the player's path from `read_state` only, so a hash from another campaign, an old hash after a skip or stop, and a guessed hash all return 404 with the same message. Players' `GET /audio/state`, the `players`-audience event, the live WebSocket (`can_see`), backlog replay (`_visible`, SQL filter) and the session event feeds all exclude the `gm` copy. `Scene.playlist` is not in `scene_for_player`/`scene_dict`, which build their dicts field by field. `FileResponse` sets no filename header. Error strings carrying a path (`set_playlist` 422) are GM-only.
- `read_state` tolerates bad JSON and a missing or out-of-range index. The 5000-entry hash cache is only a perf cache; clearing it is safe. Cache keys include size and mtime, so a replaced file rehashes.
- The `$effect(() => { changes; load(); })` doesn't loop: `load()` reads no state synchronously before its first `await`. The volume and mute effects only re-run on those values and `el`.

## Outcomes

Fixed on the branch unless marked otherwise, with regression tests in `test_audio.py` named after the
finding.

- **A1 (fixed).** The server moves the playlist on. Browsers report a track's length when it loads
  (`POST /audio/duration`; a GM's report wins, anyone else's counts only while none is known), and every
  read settles the state past ended tracks with `audio.settle`, writing it back with events when it
  moved. Each browser asks again when its track should end, playing or blocked, so no GM tab needs to be
  open once a track's length is known. The GM-only `advance()` is gone.
- **A2 (fixed).** `sync()` checks after each wait that it's still the newest call, and waits for
  metadata with listeners that are removed, plus a 20 s limit.
- **A3 (part fixed).** Only the playing track's object URL is kept, and the old one is revoked on change
  and when the page closes. Tracks still download whole before playing, since `<audio>` can't send the
  login token. A signed short-lived URL would allow streaming; noted for later.
- **A4 (fixed).** Hashes are worked out before the write, off the writer thread. `GET /audio` lists
  paths and sizes without hashing, and the track route checks the playing track before scanning.
- **A5 (fixed).** The panel reloads on audio events only and ignores answers older than its last
  request or save.
- **A6 (fixed).** Next and previous keep a paused state paused, at the start of the new track.
- **A7 (fixed).** A shuffled wrap swaps the track that just ended away from the front.
- **A8 (fixed).** Loop and shuffle are kept beside the state, survive a stop and can be set while
  nothing plays; Play uses them.
- **A9 (fixed).** Loop and shuffle without a value are 422.
- **A10 (fixed).** A change that changes nothing writes no events, and the GM payload has no playlist
  copy or order.
- **A11 (fixed).** A successful load clears the error.
- **A12 (fixed).** A file the browser can't decode says so, and a zero length is never treated as ended.
- **A13 (fixed).** A missing file counts as zero length, so the server skips it; a list where every file
  is gone stops.
- **A14 (fixed).** A stored volume that isn't a number in 0..1 falls back to 0.6.
- **A15 (fixed).** The clock offset uses the midpoint of the request.
- **A16 (not changed).** The file's own tags reach the player's browser. Noted in the README for DMs:
  strip title tags from tracks whose names are secrets.
- **A17 (fixed).** Play sends the track's path, so a reordered list plays what the GM clicked.
- **A18 (fixed).** The empty-library message says links out and files over 50 MB are left out.
- **A19 (pre-existing, not changed).** With the server stepping tracks, browsers no longer race to call
  next at a track's end.
