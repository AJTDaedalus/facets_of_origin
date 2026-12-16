# Review: DM suite T2.14 (Phase 2 exit flow), branch feat/dmsuite-p2-exit

Run: `-k exit` 4 times plus once in the full file (2 passed): 5 of 5 green, 21 to 35 s each. `open_table` is a verbatim move of the old setup block, and the older test still passes. A throwaway test (deleted) backed X1. The rest is code-read unless marked.

## Findings

**X1. Important (verified by run). TokenPanel attack effect re-runs on every table reload.**
`TokenPanel.svelte:24-35`. `sel` in `MapView.svelte:52` is a new object after every `load()`, so the effect (which reads `token.kind` and `token.character`) fires each time. It sets `attacks = []` and refetches the character, so the `quick-attacks` block (and its target `<select>`) is removed and re-added on each table event.
Input: a player selects their PC, then the DM damages a goblin. Observed: one `/characters/` refetch and the `quick-attacks` node was detached and re-attached (MutationObserver). Expected: no refetch, no flicker. A click or select landing in that gap is lost. Playwright's auto-retry hides this in the test, so the test can't catch it.
Fix: key the effect on primitives, using `$derived` for `cid` (`const cid = $derived(token.kind==="pc" && mine ? token.character : null)`) and have the effect read only `cid`. Don't clear `attacks` when `cid` is unchanged.

**X2. Nit. Hidden-token name can reach the table through a roll card (DM only).**
`MapView.svelte:447`, `TokenPanel.svelte:77-80`. `targets` comes from the full `tokens` list, which for a GM includes hidden tokens. A GM controlling a PC token who unticks Secret and picks "Goblin 2" sends `card.target` to everyone (`ws.py:71-75` passes any string). Players can't leak anything: their list never contains hidden or fogged tokens, since the server projection drops them. Fix: for a GM, filter `!t.hidden` and gm-layer tokens out of `targets`, or force secret when the target is hidden.

**X3. Nit. Claimed squares can go stale.**
`MapView.svelte:277-294`. A claim is cleared only when a later loaded token list has a token on that square, or when the POST throws. It stays when (a) the add succeeds but the token is then deleted or moved before the next applied load, (b) the scene or preview changes between add and load, since claims aren't keyed by scene, so the claim persists in the new scene or is wrongly cleared by an unrelated token, (c) `load()` throws after a successful POST, because the catch deletes the claim although the token exists, so the next add can double up. Effect: a skipped free square (a, b) or a repeat of the original stacking bug (c, narrow). Nothing grows without bound beyond one entry per abandoned add. Fix: key as `${scene.id}:${x},${y}` and clear claims on scene change. Move `claimed.delete(key)` to a `catch` around the POST only. Alternatively, drop the claim after the POST resolves and rely on an optimistic local push into `tokens`.

**X4. Nit. Exit test checks that a card exists, not that it matches the damage applied.**
`e2e_flow.py` (loop body). The DM applies a hard-coded 2 damage regardless of the rolled total or the attack outcome, so the roll cards and the HP track never meet. If cards showed the wrong total or the target were dropped from damage cards on the server side, only the "vs Goblin" substring would catch it. Fix: read the damage card total and apply that, or assert a total in range 1..10 for longsword d8+3.

**X5. Nit. HP-number check is narrow and the PC HP check is weak.**
`e2e_flow.py` (loop and after-loop). "No goblin HP number" is checked only through `tp-hp` absent on p1's Goblin panel (and p2's Goblin 2 once). It doesn't scan players' initiative entries, log or token labels for the HP value, and p2 never opens Goblin during the rounds. The final `not_to_contain_text("HP 12 ")` for Aria is loose: with the element missing it fails (checked), so it isn't blind, but it passes for any HP other than 12. Fix: assert exact `HP 8 ` (two goblin turns of 2 on 12), or compute it from the count of goblin turns seen. For leaks, assert `p.locator("body")` doesn't match `/\b7\s*\/\s*7\b/` and similar after the first hit.

**X6. Nit. Hidden-goblin reveal reaches the "0 HP" step only through the DM.**
T2.14 says "bring it to 0 HP", which the test does, but the revealed goblin's death is never shown to players as anything but "Looks down" on p2. Same panel type is asserted on p1 for Goblin only. Acceptable; noted so nobody reads the test as covering player attacks on a revealed token.

**X7. Pre-existing. Roll card `target` is free text from any member (max 80 chars).**
`ws.py:71-75`. A player can label a card with any name. No leak, but cards can name nonexistent or hidden targets if a client is hand-written. Fix if wanted: have the server check the target against names the sender may see.

## Looked at, no finding
- Player picker contents: `tokens` is the server's per-viewer list (hidden, gm-layer and fogged dropped), so a hidden goblin's name never reaches a player. `players_never_see_the_hidden_goblin` also scans body text (options included) for "Goblin 2".
- Target reset effect (`TokenPanel.svelte:36`): reads and writes `target` only; no loop. It resets on rename or removal as intended.
- Flakiness: 5 of 5 passes; `step()` picks free squares from the DM's view and waits for the transform to change. The server wait is now a 45 s deadline and reports an early exit.

## Outcomes (2026-12-16)

- **X1 fixed:** the attack fetch depends on the character id, which is a number, so a reload doesn't rebuild the panel. The exit flow keeps a handle on the quick-attack block across a reload and checks that it's still connected.
- **X2 fixed:** the target picker leaves out hidden, GM-layer and fogged tokens for everyone, the GM included.
- **X3 fixed:** claims lapse after ten seconds and clear on a scene change, and a failed load releases its claim. My first try at the scene-change clear depended on the scene object, which is new on every reload. That cleared every claim on each reload and brought the stacking back. The flow's distinct-squares check caught it, and the effect now depends on the scene id.
- **X4 and X5 fixed:** the DM applies the damage the card rolled, and the goblin's HP is checked against the total. Aria's HP is checked exactly against the goblin's turns. Players' pages are checked for any "HP n / 7" text.
- **X6 fixed:** Kell's longsword attacks bring the revealed goblin down.
- **X7 recorded, not changed:** a card's target is a label the roller chooses, like the card kind (see review N11 in REVIEW_dmsuite_p2_initiative.md).

Verified with `python -m dmsuite check`: the frontend checks and build, 445 pytest tests and both browser flows. The exit flow also passed 8 runs in a row after the last change.
