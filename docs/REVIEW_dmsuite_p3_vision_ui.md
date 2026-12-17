# Review: DM suite P3 vision in the browser (T3.7-T3.9)

Branch feat/dmsuite-p3-vision-ui, diff `3c77d20..HEAD`, one commit. `test_dynamic_vision.py` passes (19) and `npm run check` reports 0 errors and 0 warnings. `-k phase3` passed 4 of 4 runs on its own and failed once in a fifth run that shared a process with a scratch probe (see U6). Findings marked "confirmed" were reproduced with throwaway Playwright probes outside the worktree (page errors and request logs read from a real DM page); nothing in the worktree was changed. The server side of `as` holds up (see "Checked and fine"). Most of what is left is in `MapView.svelte`.

## U1. Important. Viewing as a player throws in the scene panel and blanks "Everyone sees" (confirmed)
`MapView.svelte:134`, `:402`, `:410`; `routes/table.py:799-806`.
`load()` does `if (isGm) { active = t.active; overrides = t.overrides; }`. The `as` response is the player's shape, so it has neither key and both become `undefined`. The panel then runs `Object.entries(overrides)` and the page throws `Cannot convert undefined or null to object` (seen as a `pageerror` on the DM page). The same panel reads `active`, so it says "Everyone sees: nothing" and every scene row loses its "shown" tag and offers "Show to all" instead (confirmed: `active-scene` text is `nothing`, 0 `.tag`, 1 activate button after switching on view as). Svelte stops updating the block that threw, so the scene list may stay stale until the component re-renders (not checked beyond the error).
The e2e flow passes anyway, because it only looks at tokens and the walls overlay, and it never listens for page errors.
Fix: `if (isGm && !viewAs) { active = ...; overrides = ... }` (keep the last values), or have the server include `active` and `overrides` for a GM's `as` request. Add `page.on("pageerror")` to the e2e flow and assert it stays empty.

## U2. Important. Walls and fog tools stay live under "view as", and edit what the GM can't see (confirmed for walls)
`MapView.svelte:244-246` (`down`), `:579` (overlay hidden when `viewAs`), `:484-515`.
Nothing stops the GM from picking the Walls tool while looking through a player's eyes. `segs` is empty then (`scene_for_player` has no walls), so `wallDown` starts a chain on any click and the second click POSTs a real `add`. Confirmed: with view-as on, two clicks in the Walls tool returned 200, the server now has the wall, and the page drew 0 `wall` elements. The cursor line and chain preview live inside the same hidden block, so the GM gets no feedback at all. Switching back shows the wall (restored correctly, 1 element). The fog tool is the same: it writes the scene's manual fog while the GM is looking at the player's projection, and the drawn box is the only sign.
Fix: while `viewAs`, treat the tool as `move`: disable the Walls, Fog and Draw buttons (or fall back to `tool = "move"` when the select changes), and ignore `wallDown` and `fogBox` when `viewAs !== ""`. Also clear `chain`, `dragEnd` and `fogBox` when `viewAs` changes.

## U3. Important. The TokenPanel's darkvision field loses what the GM is typing on every reload (confirmed)
`TokenPanel.svelte:42-43`.
`$effect(() => { tokId; dv = token.vision?.darkvision ... })` reads `token`, not only `tokId`. `sel` in MapView is `tokens.find(...)`, and `tokens` is replaced on every load, so `token` is a new proxy each time and the effect re-runs and overwrites `dv`. Confirmed: typed `6` in `tp-darkvision` without leaving the field, a token PATCH arrived (any other user's move does this), and 1 s later the input read `''`. The change event only fires on blur or Enter, so a GM who types slowly while players move loses the value without a message.
Fix: reset only when the token changes, using `untrack` for the read: `$effect(() => { tokId; untrack(() => { dv = ... }); })`, or also skip the reset while the field has focus. This is the "objects are recreated on reload, depend on derived primitive ids" rule applied to the read as well as the trigger.
Related, same file, `:83-90`: both controls are one-way (`value=`). If the PATCH fails (the 0-300 check, a 404 from a token that went away), the light select keeps the choice the GM made while the stored value is unchanged, and nothing re-renders it. A reload that doesn't change `lightName` doesn't fix it either. Nit: reset the select from `lightName` in the catch.

## U4. Important. Scene selection and the open chain survive a scene change, and ids repeat across scenes
`MapView.svelte:142-143`, `:259-282`, server `routes/table.py:1196-1197` (`nid = max(...) + 1`).
`load()` clears `selSeg` and `selLight` only when the id is absent from the new scene's list. Wall and light ids are per scene and start at 1, so after the GM previews or activates another scene (the scene list is on the same screen) a selected wall 2 is "selected" again, as a different wall, and `wall-panel` shows it. `seg-delete`, a kind change or an endpoint drag then edits a wall in a scene the GM didn't pick. `chain` doesn't depend on the scene at all, so a chain started in scene A continues in scene B from A's coordinates (`wallEdit` reads `scene.id` at click time).
The same shape exists with two GMs: ids are reused after the highest one is deleted (`max + 1`), so GM A holding `selSeg = 3` after GM B deletes wall 3 and draws a new one still has 3 selected, now pointing at B's new wall. A's next drag or delete hits it.
Fix: key the editor state by scene id: clear `selSeg`, `selLight`, `chain` and `dragEnd` in the effect on `sceneId` (the derived id already exists at `:370`), and compare `rev` for the two-GM case (send `rev` with edits, or never reuse ids on the server).

## U5. Nit. Under "view as" the GM panels act on the player's projection
`MapView.svelte:631-635`, `Initiative.svelte:35`, `:47`.
`TokenPanel` and `Initiative` get `isGm` and the player's tracker and tokens. The tracker is filtered, so `current` is `null` while a hidden monster has the turn. "Next turn" is still offered and sends `{from: null}`, which skips the N10 guard (`routes/table.py:1150`) and advances the turn of a combatant the GM can't see in this view. "Start combat" is disabled when the player sees no entries. `TokenPanel` shows "none" and a blank darkvision for a monster (the projection strips `vision` and `senses`), and a PATCH from it merges rather than replaces, so nothing is dropped (checked: V10 fix holds). Conditions, hidden and layer survive too, because the projection keeps conditions and only shows token-layer, visible tokens.
Fix: pass `isGm={isGm && !viewAs}` to both, or mark the whole mode read-only (U2).

## U6. Important. The e2e flow races its own settings, and can go red (observed once)
`e2e_flow.py:603-609` (the new test), `MapView.svelte:480-486`.
`select_option("dark")` followed by `expect(scene-light).to_have_value("dark")` proves nothing: the DOM value changes the moment the option is picked, before the PATCH leaves. `select_option("dynamic")` then starts the second PATCH while the first may still be in flight; two requests can reach the server in either order. The code comment and the log entry both say that dynamic before dark lets the party explore the map by daylight, so the flow depends on an order it doesn't wait for. In one run (alone, 4 of 4 others passed) it failed at `expect(p1.get_by_test_id("door")).to_have_count(0)` with the player seeing a door in the dark, which is what an early dynamic does (Aria's daylight view of the room is stored as explored, so the door is listed). I did not capture which request landed first, so the cause is by inference, but the dependency is real.
Fix: after the first select, wait for the server (`call(dm, "GET", ".../table")` until `scene.light == "dark"`, or `with dm.expect_response(...)`), then pick dynamic. The same wait is cheap for `scene-vision` before the player assertions. Pre-darkening in the setup through `call(PATCH)` is the simplest.

## U7. Nit. Parts of the new test don't prove their line
`e2e_flow.py:598` (`fog-explored`), `:638-641`, `:610-613`.
- "where she has been stays on the map, dimmed" asserts `fog-explored` is attached. The rect renders whenever `vision` is non-null, so it was attached from the first dynamic load and the assertion can't fail. Check the dim mask path instead: `#dimmask-N path` first `d` non-empty after she has moved, or sample a pixel.
- After `view-as`, `expect(dm token).to_have_count(2)` is true before the `as` load returns (the DM already saw 2). What proves the projection arrived is the later 1-token check after she shuts the door. That check does work, so the flow is sound overall, but the first count is decoration.
- T3.9 says the player "sees only its torch's radius". The flow tests dark with no light and with a torch beside a door, but nothing outside the radius (a second goblin 10 squares off). Locked door feedback, the secret flag, Escape, the darkvision field, "Forget explored" and a spectator under `as` aren't exercised.
- The endpoint drag is proven: the move from y=0 to y=0.5 only produces `y1='35'` if the drag fired, since a plain click on the end sends a no-op move to y=0. Good.
Fix: add the two assertions above and one lit-radius check; keep the rest.

## U8. Nit. Door handles
`MapView.svelte:602-614`, `routes/table.py:360-364`, `:1283`.
- The handle is live under every tool and any mouse button: `onpointerdown` calls `useDoor` for a right click, for the Ping and Draw tools, and for a touch that was meant to pan. It sits after the tokens in the SVG, so a token whose edge passes under a handle (1-square doors on grid lines put the handle on the edge of the token beside it) can't be grabbed there. Restrict to `tool === "move"` and `ev.button === 0`.
- `stopPropagation` on pointerdown does skip `down`, so no pointer capture happens and the later `pointerup` bubbles to `up()` with all drag state null, which is harmless. Checked.
- The player's list is `doors_for(sc, geom)` with `geom` = visible plus explored, but `use_door` requires the door in the current view, so a remembered door out of sight gets a handle that answers 404 "no such door" (`:1283`). The handle should be inert unless it is inside `vision.visible`.
- Locked doors look like any closed door. The only signs are the tooltip and a 409 message in the `.error` line at the bottom of the component, below `.under`, wiped by the next reload. Show a lock mark (the server sends `locked`) and put the message near the handle.
- GM handles (`shownDoors` for the GM) show in manual-fog scenes and for secret doors, with no distinction from a plain door when the walls overlay is off. Harmless, but nothing marks secret ones.
- Players' handles do come only from the server's `doors`; a manual-fog scene sends `[]`, so none appear. Checked.

## U9. Nit. Editor input details
`MapView.svelte:259-282`, `:287`, `:295-297`, `:309-313`; `walls.ts:6-8`.
- Points off the map aren't clamped. A click in the letterbox beside the image (the SVG is wider than the image: 808 vs 670 px in the probe) snaps to `x = -0.5`. Confirmed: the add answered 422, and `chain` had already moved on to the new point, so one segment silently went missing. The error is cleared by the next `wallEdit` (`error = ""`), so the GM never sees it. Clamp to `[0, cols] x [0, rows]` in `wallDown` and `move`, and only advance `chain` after the POST succeeds.
- A click that misses every wall by more than 0.25 squares starts a chain (`:277-279`), so there is no way to deselect without making a corner, and the next stray click then creates a wall. Escape doesn't clear the selection. Also `chain` survives switching tools.
- `keydown` is on `window` and cancels on any Escape, including one pressed to leave a text input (darkvision, monster search, chat), and does so silently. Guard with `ev.target` being an input/textarea/select.
- `onpointercancel={up}` commits the endpoint drag (a cancelled touch or an alt-tab moves the wall). A click on an end without moving sends a `move` to the same point, which still bumps `rev`, emits `walls.changed`, drops the vision cache and recomputes every player's view. Skip the request when the point didn't change, and drop `dragEnd` on cancel.
- Zero-length: the client avoids it for adds (clicking the same point ends the chain) and the server refuses it for `add` and `move` with 422 (`routes/table.py:1193`, `:1211`), so it isn't reachable. Dragging one end onto the other shows the server's message. Alt-free snapping at 0.01 allows 0.01-long walls; harmless.
- The Walls tool never pans (`down` returns before `drag` is set), so a zoomed-in GM has to leave the tool to scroll.
- `lightFt` bound to a number input can be `null` when cleared, and the server answers 422 "needs its dim radius"; fine, but the same error disappears as in the first bullet.

## U10. Nit. View-as details
`MapView.svelte:124-125`, `:131`, `:498-500`, `:537`.
- The fog rect is `opacity={isGm ? 0.5 : 1}`, so under view-as the GM sees the player's black areas at half strength and the map through them. The point of the mode is to see what they see: use `asPlayer ? 1 : 0.5`.
- `?scene=<preview>` is ignored by the server when `as` is set, so clicking a scene name to preview it does nothing while viewing as; and if the viewed player leaves the campaign the `as` load answers 404, `preview` is reset instead (or the error shows) and `viewAs` stays on an option that is gone. Reset `viewAs` on a 404 for it.
- `q.size` (`URLSearchParams.size`) is Chrome 113 / Safari 17; older browsers get `undefined`, so the query string is dropped and preview and view-as silently stop working. Use `q.toString()`.
- Switching back restores tokens, fog, walls and `active` after one reload, but `selSeg` is lost (the player's scene has no walls, so `load` clears it). Minor.
- Spectators are in the `view as` list (`players` includes them). The server allows it and a spectator sees what their own GET gives them, so it's consistent.

## U11. Pre-existing. A remembered door's open/closed state follows the door live
`routes/table.py:360-364` (`doors_for(sc, known)`), V4 fix in `snapshot`.
`known` is visible plus explored, so a door a player saw earlier stays in `doors`, and since V4 every flag change sends them a notice and a fresh list. They can watch a door they passed an hour ago open and close from across the map, which shows that someone is moving through it. P3-D1 says players see what their tokens see; whether remembered doors should freeze at the state last seen is a ruling, not a bug I can settle. If they should freeze, store the door state in `Explored` or list only doors in `visible` and draw the rest from the map art.

## Checked and fine
- `GET /table?as=`: GM-only (403 for players and spectators), 404 for a GM id, a non-member and an unknown id. It reads `shown_scene_id` and `views.get` with the viewed user's id throughout, and calls `known()` which only reads (explored is written by the event paths, not the GET). The response is the player's own shape plus `as`; there is no walls, `vision`, or `fog` field a player doesn't already get. The `scene` preview parameter is ignored on that path, which is the safe choice.
- Mask ids are per campaign and there is exactly one `MapView` per campaign page (`CampaignPage.svelte:179`), so `fogmask-N`, `dimmask-N` and `grid-N` can't collide. Token clip ids use token ids as before.
- Even-odd fill: `fogPath` puts every ring of a polygon, and every polygon of a MultiPolygon, into one path, so holes open and disjoint polygons don't cancel. Points and lines in a GeometryCollection are skipped. With `vision.explored` null the explored path is empty, the dim mask is all black and nothing is dimmed, which is right for a player who hasn't stored anything yet. The mask's default bounding-box region is the scene rect, so nothing is cut off.
- Phase 2 flows: the event regex still matches `scene`, `token`, `drawing`, `table`, `initiative`, `fog`, and now `walls.changed` and `door.changed`. The tool union and the fog tool are unchanged apart from the extra button. `K6` holds for the new drag (`dragEnd` is separate state, and a reload that deletes the segment only makes the final `move` answer 404 with "no wall N").
- Token PATCH from TokenPanel's vision controls sends only `{vision: {...}}`, merged on the server; a blank darkvision sends `null`, which clears the override (V10 semantics); `0` sends 0.

## Outcomes

- U1 fixed. `load()` keeps `active` and `overrides` when the response is a player's table (`t.as`). The browser flow now fails on any page error, and it checks "Everyone sees" while viewing as Aria.
- U2 fixed. Under "view as", the Fog and Walls tools are hidden. A tool left on either switches to Move, and `down` ignores them. The flow checks that the Walls button is gone.
- U3 fixed. The darkvision reset reads `token` inside `untrack`. If the PATCH fails, the light select goes back to the stored value.
- U4 fixed on both sides. The editor's chain, selection, end drag and fog box are cleared when the scene or "view as" changes. The server never reuses a wall or light id: it keeps `next_seg` and `next_light` counters in the stored walls. Test: `test_wall_and_light_ids_are_never_reused`.
- U5 fixed. TokenPanel and Initiative get `isGm && !viewAs`.
- U6 fixed. The flow waits for each scene PATCH response before the next one.
- U7 fixed, partly. The dimmed-memory check now reads the mask's explored path. The radius check uses a candle (10 ft), which keeps a goblin four squares off and the door hidden, and then a torch, which shows both. The vault is too small to put anything beyond a torch's 40 feet. Locked-door feedback, secret doors, Escape and Forget explored are still only covered by server tests or not at all.
- U8 fixed. Door handles answer only under the Move tool and only the left button. Locked doors carry an "L" mark. The remembered-door 404 went away with U11.
- U9 fixed, partly. Corners are clamped to the map. A line goes back to its last corner when the add fails, so the error stays on screen and no segment goes missing. Escape is ignored in text fields and also clears the selection. An end drag that didn't move sends nothing, and a cancelled pointer drops the drag. Panning inside the Walls tool is left for later.
- U10 fixed. View-as fog is drawn at full strength. The query uses `q.toString()`. A 404 for the viewed player resets "view as".
- U11 decided and fixed. Players are told only of doors in sight now, which follows P3-D1 ("players see what their tokens see"). Remembered ground stays dimmed, without door handles. Test: `test_players_are_told_only_of_doors_in_sight`.
