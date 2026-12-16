# Review: dmsuite P2 tokens (feat/dmsuite-p2-tokens)

Checked with throwaway tests against the `table` fixture (deleted afterwards). "Code-read" means not run.

## K1. Players receive token and drawing events for scenes they aren't shown (Important)
`server/routes/table.py` `token_events` (about line 160), `draw` (about line 500), `table/events.py` `can_see`/`_visible`.
The "players" audience means every non-GM, with no scene filter. The same holds for `drawing.added` and `drawing.removed` with audience "all".
Input: the DM adds an npc token "SecretInnkeeper" on scene 2 while the player is shown scene 1, then draws on scene 2.
Observed: the player's `GET /events` returns `token.changed` (audience players) with the full projected token (id, name, x, y, scene 2), plus `drawing.added` for scene 2. The WebSocket broadcast sends the same. Expected: nothing for a scene the player isn't shown, which is the stated rule.
Fix: add the scene to the audience (for example `players:<scene>`), or filter in `broadcast` and `_visible` by `shown_scene_id`. A shown-scene change then needs a refetch, which `GET /table` already provides. The client already reloads on `scene.changed`.

## K2. Hidden tokens are distinguishable from missing ones by status code (Important)
`edit_token` (about line 395) and `damage` (about line 430).
Input as the player, token 1 hidden in the shown scene, token 2 visible on scene 2, id 9999 missing:
- `POST /tokens/{id}/damage` returns 403 for ids 1 and 2 and 404 for 9999. This reveals that hidden id 1 exists.
- `PATCH /tokens/{id}` returns 404 for id 1 (hidden) and 9999, but 403 "you don't control that token" for id 2.
Together they tell hidden from missing from visible-elsewhere. Expected: one answer for any token the caller can't see or control.
Fix: in both routes, return 404 "no such token" unless the token is projected for the caller AND on the scene they're shown. Only then 403. Check the scene before the controller test, since `edit_token` reads `before` and `controllers` first.

## K3. Spectators can ping (Nit)
`server/ws.py` `point` branch (about line 220). Spectators can't roll, but nothing stops a point.
Input: spectator sends `{"type":"point","scene":<shown>,"x":2,"y":3}`. Observed: the player receives the point with the spectator's user id. Expected: refused ("spectators can't point"), or a deliberate decision recorded in the DECISIONS file.
Fix: `if viewer.role == "spectator": raise CommandError(...)`.

## K4. Drawing cap is shared and has no per-user limit (Nit, code-read)
`draw`, `MAX_DRAWINGS = 500`. One player can post 500 strokes of 2000 points (about 1M points stored in the scene row and returned by every `GET /table`), and then no one else, including the DM, can draw until the DM clears. Fix: a per-user cap, and a limit on total points.

## K5. A PC token disappears silently when its character is deleted (Nit, code-read)
`routes/characters.py:185-188` deletes the row. Token FK `ondelete=CASCADE` removes the tokens with no `token.removed` event, so open clients keep a ghost token until the next reload. Fix: emit `token.removed` events from the character delete, or refuse the delete while tokens reference it.

## K6. Frontend: updates skipped during a drag can stick (Nit, code-read)
`MapView.svelte` `load` line 67 (`if (!dragTok) tokens = t.tokens`) and `up` line 201. A load that lands mid-drag is dropped. If the drop doesn't move the token (`to == start`), no PATCH, so no event, so no reload. A token the DM hid during the drag stays visible to the player until the next event. Also `pointercancel` is wired to `up`, so a cancelled gesture commits the move. Fix: remember "reload wanted" and call `load()` in `up`; use a separate cancel handler.

## K7. Pen strokes outside the map reject the whole stroke (Nit, code-read)
`up` posts every point; the server rejects points beyond -1..cols+1 with 422 and the stroke is lost. Fix: clamp points client-side.

## K8. Broadcast order after commit (Pre-existing, code-read)
Routes `await db.write` and then `emit`. Two concurrent writes can broadcast out of seq order, and `Table.accept` drops any `seq <= lastSeq`, so the late event is lost until a reload. Token drags raise the odds. Fix: broadcast from inside the writer thread's ordered queue, or have the client treat a gap or reorder as a resync.

## Checked and fine
- Asset route: art of a hidden or GM-layer token, or on an unshown scene, returns 404 for players.
- `token.removed` is not sent to players for never-visible tokens (`a != b` test).
- PATCH/damage responses go through `project_token`. Players can't change `scene` or any field except x and y (extra=forbid, and the 403 for other fields).
- PC damage: the version bumps, the sheet re-validates, and `db.write` is a single writer thread, so there is no interleaving with sheet edits. A stale sheet editor gets 409, as intended.
- `events._visible` matches `can_see` (existing property test); "players" audience paging is done in SQL.
- Pings reach only GMs and those shown the scene, and are not stored.

## Outcomes (2026-12-16)

All eight are addressed. K1–K5 have regression tests in `software/tests/dmsuite/test_review_p2_tokens.py`.
- **K1:** players' copies of token and drawing events are now a bare `table.changed` notice, and each
  player fetches their own projected table. DECISIONS P2-D3 is amended to match.
- **K2:** for players, a hidden token, a GM-layer token, a token on another scene and a missing token all
  answer 404, for moves and for damage alike.
- **K3:** spectators can't ping the map.
- **K4:** each player may keep 100 drawings on a scene, inside the scene's limit of 500.
- **K5:** deleting a character announces the removal of its tokens.
- **K6:** a reload during a drag still applies, and a drag or selection of a token that has gone stops.
- **K7:** pen strokes are clamped to the map.
- **K8:** the client takes each event once, by sequence number, even when one arrives late, and the log
  keeps sequence order.

Verified with `python -m dmsuite check`: the frontend checks and build, 406 pytest tests, and the browser
flow.
