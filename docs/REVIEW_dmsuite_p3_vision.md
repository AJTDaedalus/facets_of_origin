# Review: DM suite P3 vision (T3.1-T3.6)

Branch feat/dmsuite-p3-vision, diff `5ae652e..HEAD -- software/`. The six slice test files pass (69). Findings marked "confirmed" were reproduced with throwaway tests run from `software/` (deleted afterwards). No regression of K1, K2, F4, F5 or F6 turned up: GM events are `gm` audience, players get bare `table.changed` on `u:<id>`, hidden and unseen tokens answer 404 on PATCH and damage, `project_token` still removes `senses` and `vision` from non-PC tokens, and the asset route filters by the same view. Initiative views use the per-player view and keep the P2-D7 rules. The findings below are what is left.

## V1. Important. A player can see through a wall by standing within 1e-9 of it (confirmed)
`table/vision.py:37` (`t > 1e-9`), with no position rounding in `server/routes/table.py:905-909`.
The ray sweep ignores any hit nearer than 1e-9, so a wall that the origin is on, or within about 1e-9 of, doesn't block anything. The movement check only refuses a path that intersects a wall exactly, so a point 1e-10 short of a wall passes it, and `check_place` accepts any float.
Failing input (dungeon fixture: wall on x=6 from y=0 to 3, goblin at x=8 y=1 in the east room, dynamic vision, bright): the player PATCHes their PC to x=5, then to `x=5.4999999999`. The second returns 200 and `GET /table` then includes the goblin behind the wall. `V.visibility((5-1e-10, 5), [((5,0),(5,10))], (10,10))` has area 75 instead of 50, and at exactly (5, 5) it has area 100 (the whole map). A GM drops a token onto a wall (centre exactly on it) and gets the same result. The property test uses integer squares only, so it never hits this.
Fix: round player-supplied x and y to a lattice (0.01 or 0.5) in `edit_token`, and make the sweep robust: either offset an origin that lies within eps of a blocking segment to the side of its token's previous centre, or test `t >= 0` for segments the origin isn't on and treat the wall the origin is on as blocking the half-plane behind it. Refusing a move that ends within 0.01 of a movement-blocking segment would also close the player route.
Related, same cause: the cache key rounds the origin to 4 places (`vision.py:94`), so two origins on either side of a wall within 5e-5 share an entry and the second gets the first's polygon.

## V2. Important. Unseen light sources cause spurious `table.changed` notices (confirmed)
`table/view.py:100`. The view signature is `sha1(geom.wkb)`, and WKB depends on vertex order and start vertex, not on the shape. In a dark dynamic scene, `sight ∩ lit` goes through `unary_union` of every light, including lights carried by tokens the player can't see, so the same shape comes out with different vertex order.
Failing input: dungeon, `light=dark`, PC with a torch, goblin with a lantern in the closed east room, goblin moved through five positions. The player's visible area stays 48.0 (`g.equals(prev)` is true for every step, area identical) but the player received 4 notices in 5 moves. The player learns that something carrying a light moved behind a door, which is the timing leak the notices were designed to avoid. `test_notices_go_only_to_players_whose_view_changed` runs in a bright scene, where `lit` is None, so it can't see this.
Fix: canonicalise before hashing (`geom.normalize()` after `shapely.set_precision(geom, 1e-6)`), or compare with `equals_exact` against the stored geometry instead of a hash. Add a dark-scene variant of the notice test.

## V3. Important. A door that only touches the player's view is listed and answers 422, not 404 (confirmed)
`server/routes/table.py:798-800` (the `doors` list) and `:1253` (`use_door`). Both use `geom.buffer(0.1).intersects(door_line)`, which is true when the door's end point touches the view's corner. Doors often start where a seen wall ends.
Failing input: dungeon, add a wall (0,5)-(6,5), turn the wall (6,5)-(6,8) into a closed locked door, dynamic vision, PC at (1,3). That door is below the wall the player can see. `GET /table` returns it in `doors` with its coordinates and `locked: true`, and `POST .../doors/2` as the player returns 422 ("stand next to the door") where a missing door returns 404. The same applies under manual fog (the door route) when a door touches the revealed rectangle at a corner.
Fix: require the visible part to be real, for example `view.geom.intersection(line).length > 0.1 * line.length` or the door's midpoint inside the view buffered by 0.1, in both places, and have them share one helper.

## V4. Important. Changes to a door's flags don't notify players (confirmed for `locked`)
`server/routes/table.py:357-365` (`snapshot`) holds only the view signature and the projected tokens, but the `doors` list a player gets also holds `closed`, `locked` and presence (not secret). Failing input: a player sees a door, the GM sets `locked: true` through `/walls`. Zero events reach the player (observed 0 new) and their `doors` stays stale until some other change. The same happens when `secret` is switched on or off, when a wall is turned into a door, and when a door opens onto a dark, unlit room (view unchanged, `closed` changed).
Fix: add the player's door list (id, closed, locked) to the snapshot tuple, computed from the same code that fills `/table`.

## V5. Nit. `/table` cost: triple geometry and per-token queries
- `server/routes/table.py:797-806` sends `visible`, `explored` and `fog.revealed` (their union), up to 20000 points each, and builds `known.geom.buffer(0.1)` on every GET.
- `full_token` (`:343-350`) calls `watchers()` per non-PC token, and `watchers` runs `player_ids` plus `shown_scene_id` per player, so the GM's `/table` is tokens x players queries.
- `Views` is rebuilt for each `full_token` call without `views`. Measured with two PCs: a GM moving a goblin runs `derive` 8 times, a player move 10 times, a GET /table twice. Six PCs would be about 30 per move. `edit_token` (`before`, `after`, the returned `seen(after, ..., Views(...))`, `snapshot`, `scene_notices`), `visible_here`, `tracker_view` (a `base_token` per entry per player) and the asset route each build their own.
- `View.token` and `remember` (`view.py:118-131`) do a `buffer(1e-6)` of the whole explored polygon on every event.
Fix: build one `Views` per write and pass it through (`token_events` and `character_changed` already take values that could carry it), cache `derive` per token inside `Views`, and send `explored` only, letting the client union.

## V6. Nit. Sweep cost grows fast with wall count
`table/vision.py:51-67`. 1000 random crossing segments take 0.38 s per origin, 3000 take 6.3 s, 3600 non-crossing pillar segments take 1.7 s. Any rev change (door toggle, wall edit) empties the cache, then each player's token and each light recomputes inside the write transaction. A cave map from mapgen can reach this. `clean_walls` caps imports at 20000 items, and `MAX_SEGMENTS` (5000) only applies to the add edit. Fix: lower the import cap or merge collinear runs on normalize, prefilter segments by the light radius before noding (already done for radius), and compute for a player's tokens off the request path.

## V7. Nit. Explored memory can exceed its own cap
`table/view.py:127-131`. The simplify loop stops at the first tolerance that fits, and if 0.5 still doesn't fit it stores the oversize geometry. A map with thousands of pillars grows past 20000 points, goes into every GET and is re-buffered per event. A tolerance of 0.5 can also move the explored edge half a square past a wall. Fix: after the loop, replace with the convex hull of rows, or drop to a coarse grid union, and log.

## V8. Nit. Players stuck on or beside walls, large tokens, off-lattice
`table/movement.py:37-65`.
- A token whose centre is exactly on a movement-blocking segment can't be moved by its player: every line from it intersects (confirmed: GM places a PC at x=5.5 on the wall x=6, so the centre is on it, the player gets 422 moving anywhere). A size-2 token on whole squares has its centre on a grid line, which is where mapgen puts walls, and a closed door on that line traps it.
- Size 2+ tokens move as a point, so a 2x2 token goes through a one-square doorway (documented by `test_large_tokens_use_their_centre`).
- `MAX_NODES = 20000` ends the search at about 70 squares out, so a long legitimate detour on a 100-square map is refused without an error message that says why.
Fix: ignore segments within eps of the start point, and for size over 1 test the footprint's corners as well.

## V9. Nit. Stale fog geometry joins the view under dynamic vision
`table/view.py:98`. `F.geometry(fog)` ignores `enabled`, so a scene that was once on manual fog and has "fog on" switched off still adds the old revealed area to every player's dynamic view. Fix: use the area only when `fog.get("enabled")`, or document that the GM must hide all first.

## V10. Nit. Token `vision` PATCH replaces the whole object, and PCs' `vision` and `senses` reach other players
`server/routes/table.py:884` (`model_dump(exclude_none=False)`). Setting `{"darkvision": 60}` after `{"light": "torch"}` drops the light (the existing test relies on this by accident: `test_darkness_needs_light_or_darkvision` sets the second after the first and only tests darkvision). `table/tokens.py:44` only strips `notes` from a PC, so every player who sees a PC also gets its `vision` and `senses`, including a GM override such as `blindsight`. Probably intended for the party, but P3-D1 doesn't say so. Fix: merge keys the body set, and pop `vision` for PCs the viewer doesn't control.

## V11. Nit. Tests that don't prove their names
- `test_secret_doors_are_walls_to_players` (`test_dynamic_vision.py:189`) never makes a door secret. It asserts the single door is not secret and is listed, which is the opposite of its name. `test_locked_and_secret_doors` covers the list and the 404, but nothing checks that a closed secret door blocks sight, or that an open one doesn't list.
- `test_origin_on_a_wall_still_sees_its_side` (`test_vision.py:51`) asserts `not v.is_empty`. A token on a wall sees 100 squares of a 10x10 map (both sides), as V1 shows.
- `test_property_players_get_only_tokens_their_tokens_can_see` uses integer squares, bright light, no doors and no moves, and it skips a 0.01 band around each wall, which is exactly where V1 lives. Add off-lattice positions and dark scenes.
- `test_notices_go_only_to_players_whose_view_changed` is bright-only (V2).
- `test_cache_returns_the_same_object` doesn't check that a new rev gets a new entry.

## Checked and fine
- Door route: secret, plain-wall and missing doors all 404 for players; locked answers 409 only after the door is seen and near. Spectators get 403.
- K1/K2: `walls.changed`, `door.changed`, `scene.settings`, `fog.changed` are GM-audience; `scene_for_player` adds only `light` and `vision`; `scene_for_gm` is reached only through GM routes.
- Cache: every edit goes through `bump`, an imported file's rev is a content hash, so a cached polygon is never reused after walls or doors change. The movement tree cache is keyed the same way.
- Scene deletion cascades `explored` (FK pragma is on), token removal and sheet-change events snapshot before and after, and a PC deleted with its character sends the old bare notice.
- Zero-area and multi-part results go through `areal`; MultiPolygon from `_compute` keeps the part nearest the origin (could drop a far sliver, a false negative only).
- Migration 0006: `batch_alter_table` with server defaults, covered by `test_migrations_match_models`.
- Explored memory doesn't drift under repeated union and simplify (300 overlapping updates settled at 86.2 squares, 65 points).

## Outcomes (2026-12-16)

- **V1, fixed.** A token within 1e-3 of a wall now sees the intersection of the views from eight points
  just around it, so it sees through neither side. A player's move can't end with the token's centre
  within 0.05 of a wall. The cache key keeps six decimal places. Tests:
  `test_standing_on_a_wall_sees_through_neither_side` (four positions, including 1e-10 short),
  `test_a_move_cant_end_on_a_wall`, and `test_v1_a_player_cant_stand_on_a_wall_to_see_through_it` (the
  review's own case, through the API).
- **V2, fixed.** The view signature hashes a canonical form: simplified at 1e-6, snapped to a 1e-6 grid,
  collinear vertices dropped, and normalized. `normalize()` alone wasn't enough, because a lantern's
  light left extra collinear vertices along the door. Test: `test_v2_an_unseen_light_moving_sends_no_notices`
  (the review's case, in the dark).
- **V3, fixed.** `view.door_seen()` needs a real stretch of the door (0.2 squares, or half a short door)
  in the area, and the door list and the door route both use it. Test:
  `test_v3_a_door_touching_the_view_at_one_end_is_not_listed`. A door the player explored while it was
  still a wall is listed once the GM makes it a door. The map art shows it anyway (P3-D5).
- **V4, fixed.** The snapshot includes the player's door list, so changes to door flags send a notice.
  Test: `test_v4_door_flag_changes_reach_the_players_who_see_it`.
- **V5, deferred to T3.17.** The performance check will measure the repeated `derive` and `Views`
  builds on the target map before anything is optimised.
- **V6, deferred to T3.17**, for the same reason.
- **V7, fixed.** If simplifying at 0.1 still doesn't fit, the memory starts again from what is seen now,
  rather than storing an oversize area or simplifying through walls. Test:
  `test_v7_explored_memory_never_passes_its_cap`.
- **V8, partly fixed.** A token standing on a wall can step off it to either side
  (`test_a_token_on_a_wall_can_step_off_either_side`). Large tokens still move as a point, and a long
  detour past the node limit is still refused. Both are left for now.
- **V9, fixed.** Revealed fog joins the dynamic view only while fog is switched on. Test:
  `test_v9_fog_switched_off_adds_nothing_to_dynamic_vision`.
- **V10, fixed.** A vision PATCH merges into the stored settings, and an explicit null clears one. A
  PC's `vision` and `senses` go only to its controllers. Test:
  `test_v10_vision_settings_merge_and_stay_with_the_party`. `test_darkness_needs_light_or_darkvision`
  had relied on the old replace behaviour, so it now clears the torch explicitly.
- **V11, fixed.** The secret-door test now makes the door secret and checks that it blocks sight while
  closed and isn't listed while open. The on-wall test checks both sides. The cache test checks that a
  new rev gets a new entry. The leak property test now covers off-grid positions and dark scenes with
  a torch. I ran it once at 150 examples, and it passed.
