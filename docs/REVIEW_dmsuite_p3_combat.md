# Review: Phase 3 combat help (T3.10 to T3.13)

Slice: `git diff 4639567..HEAD` on `feat/dmsuite-p3-combat` (attacks against a target, typed damage, templates,
group saves). Earlier rounds: `REVIEW_dmsuite_p3_vision.md` (V1-V11), `REVIEW_dmsuite_p3_vision_ui.md` (U1-U11).

Method: read the whole diff, then probed the running app through the test client (probe files live in
`/tmp/claude-0/s/545933634910/scratchpad/probes/`, nothing in the worktree). The unit tests named in the brief
pass (43 passed) and `npm run check` is clean (0 errors, 0 warnings). I did not run the e2e flows.

Tags: Important, Nit, Pre-existing. "Confirmed" means a probe or a timed run showed the failure.

## Important

### C1. A damage card can be applied twice, once per audience copy (confirmed)
`server/ws.py:300-317` (record_many writes one event per audience, each with its own seq) and
`server/routes/table.py:1130-1133` (the "applied once" check looks for `damage.applied` with `card == body.card`).

A GM's open damage roll at a PC becomes two events: seq 5 for audience `gm` and seq 6 for `players`. The GM's
Apply sends `card=5`, the player's Apply sends `card=6`, and each sees no earlier `damage.applied` for its own
seq. Probe: GM applies seq 5 (200, hp 20), the player applies seq 6 (200, hp 12), a second try on seq 6 gives
409. The same happens with two copies for `u:{id}` audiences. The log can't show it either: the
`damage.applied` event is `gm` or `gm+uid`, and `applied` in CampaignPage.svelte is keyed by the viewer's own
seq, so the other copy keeps its Apply button. This is exactly the "two GMs" double-click the 409 was meant to
stop, only through different copies. It also hits the normal flow of a trap card aimed at a PC.

Fix: give all copies of one roll a shared id (for example `card.id`, the first copy's seq or a token) and
dedupe `damage.applied` on that. Emit the applied marker to the audience of every copy (or one `damage.applied`
with audience `all` that carries only `{card_id, token}`, no amount) so every log hides its button. Add a test
that applies the GM copy and then the player copy and expects 409.

### C2. Rolling a save returns 403 for a hidden token that is in the save and 404 for one that isn't (confirmed)
`server/routes/table.py:1731-1740` (roll_saving_throw).

The 404 `that token isn't in this save` comes before the player check, although the comment says the check is
made "before saying anything about the entry". A player can POST `/saves/{id}/roll` with any token id and read
the answer. Probe: hidden goblin in the save gives 403, a visible goblin not in the save gives 404. With
guessable sequential token ids, a player learns which hidden tokens the GM asked a save of (a hidden ambusher,
a trap token). The same order exists for the missing save (`find_save` 404, which is fine since ids are random).

Fix: for non-GMs run the controller and visibility check first (a token that isn't theirs gives one generic
403 or 404 whether or not it is in the save), then look up the entry.

### C3. GET /table takes 13.8 s with 20 saves of 50 tokens under dynamic vision (confirmed)
`server/routes/table.py` `save_view` (about 1670-1690) calling `target_of` per entry; `target_of`
(about 684-700) calls `visible_here`, which builds a fresh `Views(s, Looks(...))` and recomputes the player's
view each time. Probe (dungeon fixture, dark, dynamic vision, 50 goblins, 20 saves): GET /table as a player went
from 0.014 s with no saves to 13.8 s, with all entries hidden from that player. KEEP_SAVES (20) and
MAX_SAVE_TOKENS (50) allow it, saves persist until dismissed, and every table event makes every client reload.
A GM can reach it by accident (a few "Fireball" saves left undismissed on a big fight). `target_seers` has the
same shape per roll (players times one view each), which is smaller but grows with the party.

Fix: build one `Views` and one `Looks` per request in GET /table (and in `target_seers`) and pass them into a
`target_of` variant that takes them; or compute the set of visible token ids once per request and filter
entries with it. Add a perf guard test (20 saves x 50 tokens under 1 s).

### C4. A player sees a save whose entries are all hidden, with its DC, label and damage (confirmed)
`server/routes/table.py` `save_view` (about 1670): filters entries but always returns the save's `label`,
`dc`, `half` and `damage`.

Probe: the GM asks a save for one hidden goblin with label "Trap" and 9 damage. The player's GET /table has
`saves: [{label: "Trap", dc: 10, damage: {amount: 9, ...}, entries: []}]`. The player learns that something
unseen is being tested, and its DC and damage. Players also see `damage.amount` and `type` of saves they are in
before the GM applies them, which may be intended, but the all-hidden case isn't.

Fix: drop saves with no visible entries from a player's view (and consider hiding `damage` until applied).

### C5. `caught` has no spatial filter on walls, so templates cost a lot at the wall cap (confirmed timings)
`table/templates.py:80-100` and `routes/table.py` `templates_for` (about 650-660).

Every token cell does `LineString.intersection(MultiLineString(all walls))`. Timed: a 1000 ft sphere on a map
with 5000 random walls (MAX_SEGMENTS) and 100 tokens takes 0.5 s per call. `templates_for` runs it for every
template, for every viewer, on every GET /table, and players may place 10 templates each (100 per scene). Ten
templates by one player already mean 5 s per reload per viewer at that wall count. At a few hundred walls it is
fine, so this matters only on wall-heavy maps. `squares()` (3.5 s for the same sphere) is only used by tests.

Fix: restrict walls to those that intersect the template's bounds first (an STRtree or a bounds filter built
once per request), skip tokens outside `polygon.bounds` before building cells, and cache `caught` per
(template, tokens, wall rev) for the duration of a request so each viewer doesn't redo the GM's work.

## Nit

### C6. "that aren't silvered / adamantine" is parsed as plain "nonmagical" and the tests lock it in
`rules5e/damage.py:17-18, 49-51`; `tests/dmsuite/test_damage_rules.py:14-20`.
31 SRD entries (werewolf family, and others) end "that aren't silvered" or "that aren't adamantine". `parse`
only looks for the word `nonmagical`, so a silvered or adamantine weapon is still resisted or ignored, and the
GM gets no note. The sheet has no way to say a weapon is silvered. The GM override covers it, but nothing tells
them to use it.
Fix: keep a `unless` field on `Rule` (silvered or adamantine) and put "unless silvered" into the notes (or into
a per-weapon flag later). Change the test so it doesn't assert the unconditional parse.

### C7. Spell and monster damage cards carry no type or magic flag
`web/src/components/CharacterSheet.svelte` (spell rolls still use `r(...)` with no `typed`), and monster quick
attacks use `a.magical`, which stat-block attacks don't set. A fire spell applied from its card is never
resisted. Monster blows against PCs are unaffected because sheets have no "nonmagical" conditions.
Fix: type spell cards from the spell data, and set `magical: true` for spell cards.

### C8. Resistance and vulnerability together report multiplier 1 while the amount is not unchanged
`rules5e/damage.py:88`: 7 fire with both gives 6 (halve, then double) and reports `1`. The reported
multiplier shows in `applied` and the log. Fix: report `out / amount` or the two steps.

### C9. A string-valued `damage_*` field is read one character at a time
`rules5e/damage.py:34`: `for e in entries or []` on `"fire, cold"` yields notes "resistant to f", "i", ...
SRD entries are all lists (checked), but a homebrew pack may use strings. Fix: split a str on `;` and `,`.

### C10. Monster save bonus ignores Open5e-style `dexterity_save`
`rules5e/saves.py:11-17`. Only the SRD `proficiencies[].proficiency.index` form is read (all 334 SRD monsters
use it, and the value is the full bonus), so a homebrew block with `dexterity_save: 6` rolls with the bare
ability modifier. Fix: also read `<ability_name>_save` when present.

### C11. Oversized integers give a 500 on the new endpoints (confirmed)
`routes/table.py` models `SaveAsk.tokens`, `SaveAsk.scene`, `Damage.card`, `SaveRoll.token` have no upper bound.
Probe: `tokens=[10**30]`, `scene=10**30` and `card=10**30` raise `OverflowError` from SQLite (500). `SaveRoll.token`
is fine because the entry lookup comes first. Authenticated users only; same class of bug exists on older path
ids. Fix: `Field(le=2**31 - 1)`.

### C12. Saves are dropped or truncated without telling the client
`routes/table.py` `store_save` keeps the last 20 and drops the oldest silently, with no `save.removed`, so a GM
who hasn't reloaded keeps a card the server no longer has (its buttons then 404). A pending, unapplied save can
be the one dropped. `ask_save` also cuts a template's catch to the first 50 tokens without saying so.
Fix: emit `save.removed` for dropped saves, and refuse (422) or report when a template catches more than 50.

### C13. Template tool details
`web/src/components/MapView.svelte` (about 273-285, 352-376, 582).
- `onpointercancel` calls `up`, which posts the draft, so a cancelled touch gesture places a template. Drop
  `tplDraft` on cancel instead.
- The draft is not cleared when the scene changes mid-drag, so `up` posts the old origin to the new scene.
- The origin is not clamped to the map (draw clamps); a press near the edge gives a 422 shown as an error.
- `tplSize` bound to a number input can become `null`, and the draft then draws NaN and posts null.
- Spectators get the Template tool and a 403 on use (the server is right; hide the tool).
- A template that reaches known ground but has its origin in fog is shown whole (`templates_for` uses
  `intersects`), which reveals where the caster stands. Consider clipping the outline to the known area.

### C14. SavePanel form state
`web/src/components/SavePanel.svelte`. `picked` and `from` survive a scene change and removal of a template or
token; Ask is then enabled and returns 404 (`from` points at a template that no longer exists, so the select
shows blank but the button is live). One `mode` select is shared by every save card. Monsters always roll
"normal", so a GM can't give a monster advantage (Magic Resistance, Gnome Cunning). Fix: prune `picked` and
`from` against the props in an effect; consider a mode on ask for monsters.

### C15. Tests
- `tests/dmsuite/test_templates.py` property test: `squares()` and `caught()` both use `_cover(polygon)`, so a
  mistake in `polygon` (a cone's orientation, a line's width) passes the property. The hand-worked tests do
  cover this, so the property mostly guards the token/cell mapping. An independent check (distance to the origin
  for spheres, a half-plane test for cubes) would give it teeth. It also uses 1x1 tokens only.
- `tests/dmsuite/test_attacks.py`: the `Fixed` rng makes every die show one face, so no test could tell a kept
  die from a dropped one. In fact `natural()` is right (probe: `2d20kh1+5` gives 11 with dice `[11 kept, 4
  dropped]`, `2d20kl1` gives the 9 and ignores the 15, `d20+d20`, `2d20`, `3d20kh2` and `d20!` give none), but
  nothing in the suite proves it for the attack verdict.
- No test applies a card through two copies (C1), or probes the 403/404 order of save rolls for a hidden token
  (C2; `test_saves.py` only checks a non-controlled visible PC).
- `tests/dmsuite/test_client_events.py`: the scan reads only `routes/table.py` and a fixed suffix list
  (`changed|added|removed|cleared|imported|settings|applied`). It misses `.moved`, `.updated` or a type built in a
  variable, and events emitted from other route files (`characters.py` emits `token.removed` and
  `table.changed`). It does check `save.changed`. It is a decent tripwire, not a proof.
- e2e (`e2e_flow.py` phase 3): `expect(seen.locator(".muted")).to_have_count(0)` passes vacuously if the class
  is renamed. `save-from` uses `select_option(index=1)` and `tpl-remove` has no `.first`, so both assume a single
  template. Nothing there looks flaky: the steps wait on server-driven state, not sleeps.

### C16. Foreign template ids answer 403, unknown ones 404
`own_template` (about 1600): for a player, an id that exists but belongs to someone else gives 403, so a player
can learn that a template (possibly in ground they can't see) exists. The ids are 8 random hex digits, so this
is not guessable. Say 404 for templates the player can't see.

## Pre-existing

### C17. Players can heal themselves
A negative `amount`, or a damage card whose roll total is negative (`-20` as the expression), heals the player's own
PC to the maximum. Phase 2 allowed negative amounts for the owner already; the card path adds nothing new but
does make it a log button.

## Checked and fine

- Roll audiences in `ws.py`: GM copy `gm` with `ac`; open roll gives one `players` copy when every member
  sees the target, otherwise one `u:{id}` copy each (cut or blind); secret player roll gives `gm` plus
  `u:{roller}`; secret GM roll gives `gm` only. Blind copies drop `target`, `target_id`, `hit` and `ac`. I
  followed all four combinations. `can_see` hides `players` and `u:` copies from GMs, so GMs don't see
  duplicates, and the resync property test covers gaps in seq. The ack carries the last copy's seq, which the
  roller may not be able to see; nothing uses it.
- Hidden and missing targets give the same `no such target` error; a boolean target is refused; plain name targets
  still work (Phase 2 quick attacks). Spectators get verdicts under the same rules as players.
- `target_of` for the damage path: hidden tokens answer 404 before the 403 and the card lookup; a card the
  player can't see is 404; the `applied` block is returned to a player only for their own PC and its `notes` are
  emptied for them.
- Damage order and rounding: immunity, then resistance (floor), then vulnerability (x2), matching PHB 2014
  p. 197. Healing skips defences and stops at the maximum; temp HP soak first and aren't healed. GM override of
  0.5 floors. Unknown types and multipliers are refused (NaN included). Players can't send a multiplier.
- SRD parse: I listed every distinct `damage_*` string (35 distinct entries). All plain types, the nonmagical
  forms and "(from stoneskin)" parse; "damage from spells" and "piercing from magic weapons wielded by good
  creatures" go to notes. Only the silvered/adamantine reading is wrong (C6).
- Nat 20 and 1: auto-hit and auto-miss, no verdict when the target has no AC, and `nat` taken from the kept die.
- Concurrency: `db.write` is single-writer, so two applies of the same save or the same card seq give a 409 for
  the second. Saves are copied with `json.loads(json.dumps(...))` and written back as a new list, so SQLAlchemy
  sees the change. A token deleted between ask and apply is skipped (`applied = 0`); a PC with no HP too.
  `apply` rolled entries only, so late rolls can be applied by a second call.
- Template validation: `extra=forbid`, NaN and inf are refused by `clean`, origin must be on the map, size and width
  1 to 1000, colour must match the pattern, 10 per player and 100 per scene. A template placed on a wall reaches
  both sides; a hidden token isn't in a player's `hits` or in the placer's reply.
- Players' own templates are always shown; others only if they touch known ground (manual fog included: probe with
  fog on and a template in the unrevealed corner gave `[]`).
- Migration 0007 adds both columns with a server default; downgrade drops them.
- Client: `ownPcs` effect writes inside `untrack` and reads only `tokens` and `me`, so no loop; `mult` is keyed
  by seq and an empty value sends no multiplier; the Apply button shows for GMs on any aimed damage card and for
  players only on cards aimed at a PC they control (the server enforces it again); `npm run check` is clean.
- Phase 2 behaviour: the old damage body `{amount}` still works; quick attacks with name targets still work;
  spectators can't roll saves, place templates or apply damage (403).

## Outcomes

- C1 fixed. Every audience copy of one roll carries the same card `id`, and "applied once" is keyed on it. GMs get `damage.applied` with the amount. Players get a copy with only `card_id`, so every log drops its Apply button without seeing any numbers. Test: `test_a_card_is_applied_once_across_its_copies`.
- C2 fixed. For players, the save roll checks ownership and sight before it looks for the entry. Hidden tokens in the save, hidden tokens outside it, and visible tokens outside it all get the same 403. Test: `test_rolling_says_the_same_for_hidden_tokens_in_and_out_of_a_save`.
- C3 fixed. GET /table passes the player's token projection into `save_view`. `target_seers` builds one set of views for every player. Test: `test_many_saves_load_quickly` runs 20 saves of 49 tokens, dynamic and dark, in under 2 s. It failed before the fix.
- C4 fixed. A save with no entries the player can see isn't sent to them. Test: `test_a_save_on_hidden_tokens_only_isnt_shown_to_players`.
- C5 fixed. Shapes are convex and contain their origin, so `caught` tests only the walls inside the shape's box and skips tokens outside it. Timed at 0.19 s before and 0.01 s after. Test: `test_far_walls_dont_slow_a_template`. Per-request caching across viewers wasn't added. It doesn't seem needed after the filter, and T3.17 will measure it.
- C6 fixed. Silvered and adamantine entries keep their rule and also go to the GM as a note with the entry's text. The test now expects that note.
- C7 not done. The character sheet has no spell damage buttons yet, so there is no spell card to type. Spell damage cards should carry a type when they are added.
- C8 not changed. With resistance and vulnerability together, the multiplier reads 1. That's what 5e calls it, and only the floor rounding differs.
- C9 fixed. A string entry is split on `;` and line breaks. C10 fixed: the `<ability>_save` form is read. Tests cover both.
- C11 fixed. Ids in the new request bodies are bounded, so an oversized id gives 422. Test: `test_huge_ids_are_refused_not_crashes`.
- C12 fixed. Saves dropped to stay within KEEP_SAVES emit `save.removed`. A template that catches more than 50 tokens is refused with a message instead of being cut short. Test: `test_old_saves_drop_off_with_an_event`.
- C13 fixed, except the outline clipping:
  - a cancelled pointer drops the draft
  - a scene change clears it
  - the origin is clamped to the map
  - a cleared size or width falls back to 5 ft
  - spectators don't get the Template tool
  - Not done: clipping outlines to known ground. Players are shown whole templates that touch it.
- C14 fixed. Stale picks and templates are pruned, and each save card has its own roll mode. Advantage for monsters is still not offered.
- C15 partly fixed:
  - A test with real dice shows the attack verdict reads the kept d20 (`test_the_natural_die_is_the_kept_one`).
  - The e2e monster-total check now also proves the DM's row shows a total.
  - Template removal uses `.first`.
  - The property test and the event scan are unchanged: the first is backed by the hand-worked tests, and the second is a tripwire.
- C16 fixed. Another player's template answers 404, the same as a missing one.
- C17 is pre-existing and left as it is. Players could already heal their own PCs in Phase 2.
