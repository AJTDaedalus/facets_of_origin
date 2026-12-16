# Review: DM suite P2, initiative tracker and roll cards (T2.9-T2.11)

Branch feat/dmsuite-p2-initiative. Each finding was run against the test fixtures unless marked "code-read".
Checked and found sound: the "gm" and "u:<id>" copies reach only the right roles via `_visible`, and the GET /events
history is correct for dm, codm, player and spectator. Token delete drops its entries and re-announces. A player
can't end another player's turn, and spectators get 403. Hidden and other-scene entries are absent from player
views and from every u: copy.

## Important

**N1. A GM's roll for one entry goes to everyone, so it leaks a hidden monster's name and secret roll.**
server/routes/table.py `init_roll` (the `append(... "gm" if gm and body.who == "monsters" else "all")` line).
Input: hidden goblin token in the tracker, DM POSTs `/initiative/roll {"who": "<its entry id>"}`.
Observed: the player's GET /events holds `roll` audience "all", label "Goblin: initiative", total 22, with
`secret: true` in the payload. Expected: a GM roll for a non-PC entry stays on "gm". The `initiative.changed` copy
is correctly cut, so only the roll event leaks. The fix is to use "gm" for any roll the GM makes on an entry that
isn't a PC entry, or at least one the player's view doesn't show. Other GM rolls for visible PCs can stay "all".

**N2. Delay copies the next combatant's initiative onto the delaying player, including a hidden one's.**
initiative.py `delay` sets `e["init"] = after["init"]`, where `after` comes from the full order.
Input: PC init 15, hidden goblin init 7, combat started, player POSTs `/initiative/delay` for the PC.
Observed: the player's view and u: copy show their own entry at `init: 7`, and `current` becomes None
(the hidden goblin now holds the turn). The player learns the hidden creature's exact initiative. The same happens
for an entry on another scene. Expected: delay never takes a value from an entry the viewer isn't shown. Fix:
choose `after` from the entries visible to the player, or move the entry by tiebreak and a fractional
position rather than by copying `init`.

**N3. A player can re-roll their own initiative at any time, including mid-combat, until they like the result.**
`init_roll` has no check that `e["init"]` is None. Input: combat active, player POSTs `/initiative/roll`
for their PC three times, and all return 200 and each rewrites `init`. Expected: players roll once (the UI
already shows Roll only when `init === null`). Fix: 409 for players when init is already set. A GM can still re-roll.

**N4. The tracker shows the monster initiative values the GM rolled in secret.** `tracker_view` includes `init` for
every visible entry. After "Roll for monsters" (audience "gm", `secret: true`) the visible goblin's init shows in
the player's tracker and in their u: copy (the existing test even asserts it). This defeats the rule that a
player must not learn a monster roll made in secret. If the intent is that visible combatants' initiative is
public, the roll event should be "all" as well and this is only a doc point. Otherwise the player view should drop
`init` for non-PC entries, and show order only. Needs an owner ruling; I'd drop it (the player already sees order).

## Nit

**N5. Players can infer that a hidden combatant holds the turn.** `tracker_view` returns `active: true,
current: null` when the turn is hidden (test_hidden_combatant_turn_shows_no_one asserts it). The player
learns "it's someone's turn I can't see". Fix: when the current entry is hidden, show the last visible holder, or
omit `current` only when nothing visible has moved. Needs a ruling. Name-only entries (`names: [...]`, no token) are
always visible to every player, so the GM has no way to add a hidden "Ambusher" without a token. Code-read.

**N6. Removing the current combatant when it is last in order wraps to the top without starting a new round.**
initiative.py `remove`. Input: entries a(20), b(10); start, next, remove b. Observed round 1, current a.
Expected round 2.

**N7. Delay lands after ties, not just after the next combatant.** initiative.py `delay`. a(20), b(10), c(10) with
equal tiebreaks: delay a gives order b, c, a (expected b, a, c). Delay on the last combatant is a silent no-op that
returns 200 and keeps the turn; the UI button does nothing visible.

**N8. `start` accepts a tracker where no one has rolled.** Two entries with `init` None: start returns
active, round 1, current = the first entry. Expected 422 or a prompt; the order is arbitrary tiebreak.

**N9. Deleting a scene leaves its tokens' entries behind.** `delete_scene` cascades the tokens but never touches
`TableState.initiative`. Observed: DM view still lists "Goblin" with `token: 1` after the scene is deleted. If it
holds the turn, only the GM can advance (`controls` returns False for a missing token), and the
GM can still remove it with the X button. Fix: prune dangling entries in delete_scene, as the token delete path does.

**N10. Two "next" calls at once skip a turn.** `/initiative/next` takes no expected current id. A GM and a
player (or a double click) each advance once, so the second call moves past the next combatant. Code-read: the writes
serialize, so each call is safe, but the second isn't conditional on the first. Fix: accept optional `from` (entry id) and
return 409 when `tr.cur != from`; the UI sends `tr.current`.

**N11. Roll card `nat`/crit detection misses and misreads some d20 expressions.** ws.py `roll_card`.
Observed: `d20r1` (reroll), `d20!` and `2d20dh1` get no `nat`, so no crit or fumble flag; `d20+d20` reads
only the first group; `d20*2` and `100d20` report a "natural" from the first kept die and can flag a crit that
isn't one; `2d20` with no keep reports the first die as `nat` although both count. `card.target` is
a free string a player may attach to any roll, and the client picks `kind`, so a card proves nothing about the roll.
Fix: take `nat` only from a single kept d20 (`count - kept == ...`, or one-die terms) and skip multi-group or
scaled expressions; match the term with a regex on `^\d*d20` instead of splitting on "k".

**N12. The UI shows "End my turn" and "Roll" for tokens the player controls but the server rejects.**
Initiative.svelte `mine()` (MapView `mineToken`) checks controllers only; the server also requires `kind == "pc"`.
A GM can set `controllers` on an NPC or monster token, so the owner sees a button that always returns 403. Fix: pass `kind`
into `mine`. Code-read.

## Pre-existing

None found beyond what the new code touches. Frontend log autoscroll and stale-tracker checks found no defect:
`initiative` reloads on any `initiative`, `token`, `scene` event.

## Outcomes (2026-12-16)

The regression tests are in `software/tests/dmsuite/test_review_p2_initiative.py`.
- **N1 fixed:** a GM's roll for anyone but a PC goes to GMs only.
- **N2 fixed:** a player's delay places them after the next combatant they can see, and copies nothing from a hidden combatant or one on another scene.
- **N3 fixed:** a player who has already rolled gets 409. GMs can still re-roll.
- **N4 ruled and fixed (DECISIONS P2-D7):** players see the order and whether a monster has rolled, but not monsters' numbers.
- **N5 kept as is, recorded in P2-D7.**
- **N6 fixed:** removing the last combatant while it's their turn starts the next round.
- **N7 fixed:** tiebreaks are renumbered so a delay lands directly after the next combatant. Delaying the last combatant gets 409.
- **N8 fixed:** combat can't start until everyone has an initiative.
- **N9 fixed:** deleting a scene removes its combatants from the tracker and announces it.
- **N10 fixed:** `next` takes an optional `from`, and returns 409 if the turn has already moved. The UI sends it.
- **N11 fixed:** the natural d20 now comes only from a single d20 term that keeps one die, with no multiplier. The card is still a label the roller chose. It doesn't prove anything, and the log shows the dice.
- **N12 fixed:** the turn buttons appear only on PC tokens the player controls, which matches the server.

Verified with `python -m dmsuite check`: the frontend checks and build, 433 pytest tests, and the browser flow (which now runs initiative from the first roll to the end of Aria's turn).
