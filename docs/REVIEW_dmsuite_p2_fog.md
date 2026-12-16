# Review: DM suite P2 fog and handouts (T2.12-T2.13)

Branch feat/dmsuite-p2-fog against origin/feat/lean-facets. Checked with throwaway tests run from `software/` (deleted afterwards). No leak of a wholly fogged non-PC token or token-layer drawing to a player turned up through events, `/events` history, initiative views, the turn announcement, or PATCH/damage/404 behaviour. In those paths `project_token` returns None for fogged tokens, so before/after comparison in `token_events` behaves (fog to fog sends nothing, fog to light and back sends one `table.changed`). The findings below are what is left.

## F1. Important. The GM's own map never reloads after a fog edit
`web/src/pages/CampaignPage.svelte:85`. The GM receives only `fog.changed` (audience `gm`, `server/routes/table.py:901`). `table.changed` is audience `players`, which GMs are excluded from (`table/events.py:68`). The reload regex `/^(scene|token|drawing|table|initiative)/` does not match `fog.changed` (checked in node: false), and `setFog` in MapView doesn't call `load()`.
Failing input: the GM drags a reveal, ticks "fog on", Reveal all or Hide all. Observed: the GM's fog mask, the `fog-on` checkbox state and any co-DM's map stay as they were until some other token or scene event arrives. Expected: the GM sees the change at once. The e2e only asserts the player side, so it doesn't catch this. Code-read plus the regex check, not run in a browser.
Fix: add `fog` to the regex, or have `setFog` call `load()`.

## F2. Important. Stale pings come back on every table reload
`web/src/components/MapView.svelte:120-127`. The effect reads `scene`, and `load()` assigns a new `scene` object on every reload. Each reload re-runs the effect with the same old `point`, appends it to `pings` again and starts another 2 s timer. Failing input: ping, wait 5 s, move any token. Expected: nothing. Observed (code-read only): the old ping is drawn again for 2 s, and the duplicate is added under the same `at` key. The `untrack` fix stops the self-loop but not this one.
Fix: remember the last handled `point.at` and return early if it matches, or compare `scene?.id` through `untrack` and read `scene` untracked.

## F3. Nit. A token-layer drawing that crosses the fog edge is sent whole
`server/routes/table.py:548-549` (`any(F.visible(...))`). Input: fog revealed `[0,0,2,2]`, drawing `[[1,1],[8,7]]`. The player gets all points, including `[8,7]` deep in fog, so the stroke shows where the GM drew in the dark. The stated rule only covers drawings wholly in fog, so this follows the rule as written, and it is a design choice. Fix, if wanted: clip the polyline to the revealed geometry (`LineString.intersection`) before sending, or drop the points outside it.

## F4. Nit. Tokens of size 2+ are tested by centre only
`server/routes/table.py:223`. Ogre (size 2) at x=4: reveal `[0,0,4.5,8]` covers half its squares, but the player gets no token (`[]`). Reveal `[0,0,5,8]` puts the centre exactly on the edge and the ogre is shown (`covers` includes the boundary). A token with a visible edge disappears, which the GM will read as a bug. Fix: test whether the token's footprint `box(x, y, x+size, y+size)` intersects the revealed area. That is stricter than "wholly in fog" but matches what the player can see.

## F5. Nit. A player-controlled non-PC token and a player's own fog drawing vanish from that player
`server/routes/table.py:220-223`, `:549`. A familiar (`kind: npc`, `controllers=[player]`) at x=7 in fog is absent from that player's `/table`, and PATCH on it returns 404, so the player can't move their own companion once it is in the dark. A player's own token-layer drawing wholly in fog is also not returned to them (it still counts toward the 100-drawing cap). Fix: exempt tokens whose `controllers` include the viewer, which needs the viewer id in `full_token`, or in `project_token`.

## F6. Nit. `/assets/{h}` ignores fog for token art
`server/routes/table.py:361-365`. The check requires `hidden = false` and layer `token`, but not fogged. A player who has the hash can fetch the art of a fogged monster (observed 200). The hash can't be learnt from projections, so this isn't exploitable today, but it is the gap the `hidden` clause was added for. Fix: apply the same `F.visible` test, or note the reason in the code.

## F7. Nit. Fog geometry: degenerate rectangles, precision and growth
`table/fog.py:31-45`, `server/routes/table.py:886-895`.
- Zero width or height is accepted. `reveal [5.5,0,5.5,8]` stores a zero-area polygon, and a goblin centred on x=5.5 becomes visible (observed True). `reveal [5,5,5,5]` stores a degenerate polygon that is non-null. `simplify(0.001)` turns a 0.0005-wide rectangle into a triangle. Fix: reject rectangles with `x1 == x2` or `y1 == y2` (422), or snap to a grid of 0.5 or 1.
- No cap on stored size. 300 random float rectangles (API accepts any floats) gave 60 KB of GeoJSON and took 4.4 s to build (each edit reparses the whole union); a 30x30 checkerboard is 65 KB. Fix: round coordinates to 2 decimals or snap, and cap vertices.
- Speed of `visible`: `geometry()` runs `json.dumps(sort_keys=True)` of the whole GeoJSON on each call just to key the `lru_cache`. On the 65 KB checkerboard, 200 calls took 0.42 s (2 ms each). `/table`, `player_views` (per player, per entry, before and after) and `full_token` each call it per token, so a large fog with 60 combatants costs about a second per initiative change inside the write transaction. Fix: parse once per request, or cache on the stored dict's identity or a hash saved next to it, and `shapely.prepared.prep` the geometry.
- Checked and fine: NaN and inf (422), `|v| >= 1e4` (422), inverted corners, hide on empty fog, huge negative and positive rectangles, reveal-all on a 10x8 scene.

## F8. Nit. Fog edits and drawings in fog are not silent
`server/routes/table.py:901`, `:932-933`. An empty body `{}` to `/fog` still emits `fog.changed` and a `table.changed` for every player (observed 1 extra player event). A GM token-layer drawing wholly in fog also sends players a `table.changed` (observed +1). The content is empty, but it tells players that something changed. Fix: for fog, skip events when the stored value is unchanged; for drawings, send the notice only if the drawing is visible.

## F9. Nit. Handout modal
`web/src/pages/CampaignPage.svelte:124-131`. `showHandout` has no `catch`, so a network error is an unhandled rejection, and two handouts in quick succession can resolve out of order so the older one overwrites the newer. The `live` flag is correct for replay: welcome and backlog use `accept(e)` with `live=false`, so a reconnect doesn't reopen old handouts. Server side, an unrevealed entry gets 409, an entry with no image 422, a player 403, and a missing path 404; `image_path` blocks traversal. Spectators receive it (audience `all`) and may fetch the image because the entry is revealed. Fix: wrap in try/catch and guard with a request counter, as Codex does for images.

## Pre-existing, not changed here
- The map image is sent whole (P2-D4), so a player can read the fogged map from `/assets/{scene.asset}`.
- Initiative: a player sees that the turn passed to someone hidden (`current: null`, extra `initiative.changed` events).
- Grid pattern and pings are painted above the fog.

## Outcomes (2026-12-16)

All nine are fixed. The server-side regression tests are in `software/tests/dmsuite/test_review_p2_fog.py`, and the browser flow covers F1 and the ping fade.
- **F1:** GMs reload the table on `fog.changed`. The flow now checks that the DM's own map shows the fog.
- **F2:** the ping effect tracks only the incoming ping, adds each ping once, and removes it by key.
- **F3:** players get only the lit points of a drawing.
- **F4:** a token shows when the centre of any square it covers is lit.
- **F5:** a fogged token still reaches the players who control it, and they can move it. Event notices take controllers into account.
- **F6:** token art is served under the same projection as the token, so a fogged monster's art gets 404.
- **F7:** rectangles with no width or height get 422. The revealed area is capped at 20,000 vertices, and over that the GM gets 422 and resets it. Each edit stores a `rev`, and parsed, prepared geometry is cached by it.
- **F8:** an empty fog request gets 422. A drawing added or removed wholly in fog sends players nothing.
- **F9:** handout loading catches errors, and only the newest handout opens.

Verified with `python -m dmsuite check`: the frontend checks and build, 445 pytest tests, and the browser flow.
