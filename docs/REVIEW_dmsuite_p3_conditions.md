# Review: DM suite P3, T3.14-T3.16 (condition timers, death saves, concentration)

Scope: `git diff origin/feat/lean-facets..HEAD`, one commit. Rules checked against 2014 5e / SRD 5.1.
Tests run: `test_durations.py`, `test_combat_state.py`, `test_client_events.py` (42 passed). Probes live in
`/tmp/claude-0/s/545933634910/scratchpad/probes/test_p3d_probe.py` (run from `software/`; a probe "fails" when the bug is present).

## Rules verdict

No rules bugs found in the paths below; each was read against the 2014 text.
- Death saves: d20 >= 10 success, nat 1 is two failures, nat 20 gives 1 HP and clears the count and Unconscious, three successes make the PC stable, three failures kill. Damage at 0 HP is one failure (two on a crit), and it ends stability. Massive damage is `dealt >= max HP` at 0 HP, and `dealt - hp >= max HP` when dropping to 0, both after resistances and temp HP. Healing from 0 clears the count.
- Concentration DC is `max(10, amount // 2)` on the post-defence amount, no save at 0 HP, and incapacitating conditions end it without a save. A new spell replaces the old one.
- Timer semantics: "until the start of X's next turn" counts X's next start. "Until the end of X's next turn" skips the current turn when X holds it (`after`). A delay doesn't end a turn, and marks stop a start or end from counting twice a round (`Previous` included). Removing the current combatant starts the next turn. All of this holds up.
- Client reload guard: no new event type is emitted (`note` is log-only), so the `test_client_events.py` regex isn't missed.

## Findings

### D1. Important: one PC with an invalid sheet takes down `GET /table` and every initiative change once a timer targets that PC
`software/dmsuite/server/routes/table.py:744` (`pc_sheet`) calls `Sheet.model_validate(ch.sheet)` with no guard. It is reached from `conditions_of`, which `tracker_view.live()` (line 568) and `run_timers` (the sweep, expired and dropped loops) call for every timer. `full_token` wraps the same validation in try/except (about line 366) and falls back, so this slice is the first path where an unparseable sheet turns a map read into a 500.
Scenario: a PC's stored sheet stops validating (old data after a schema change, a hand-edited file, or a pack change). The GM puts a timed condition on that PC. From then on `GET /table` returns 500 for the GM and for players whenever the effect is in the tracker, and `POST /initiative/next` returns 500, so the fight can't advance. `hurt` and token PATCH already validated unguarded, but those hit one action, not the whole table.
Confirmed: probe `test_bad_sheet` sets `sheet["classes"] = "oops"` through the DB and gets `ValidationError` from `GET /table` at `tracker_view -> live -> conditions_of -> pc_sheet`.
Fix direction: make `pc_sheet` return None, or fall back to the token's own conditions, when validation fails. Make `live` tolerant too.

### D2. Important: deleting a scene mid-combat tears combatants out of the tracker without ticking timers
`table.py` around line 1085 (scene delete) builds a `Tracker`, calls `tr.remove()` for the scene's combatants, and saves `tr.to_dict()`. It never calls `run_timers`, unlike token delete (line 1412) and `change_initiative`.
- `Tracker.remove()` records a `start` boundary in `fired` for the new current combatant and sets its mark for the round. `fired` isn't stored, so the boundary is lost, and the mark makes `_boundary` ignore the real start later. Timers anchored to that combatant's start expire a full round late.
- `tr.dropped` (timers anchored to the removed entries) is never read, so the GM gets no "timer dropped; the condition stays" note.
Confirmed: probe `test_scene_delete`. A `frightened` timer ("until the start of Goblin 1's next turn") on Aria. A second-scene goblin holds the turn, and its scene is deleted. Goblin 1 becomes current but `frightened` stays on Aria and the effect is still in the list.
Fix direction: call `run_timers` there, as token delete does, or route it through the same helper.

### D3. Important: a timer is revived when the same condition is put back by hand
`run_timers` only drops a timer whose condition is missing when an initiative change happens, and `tracker_view.live()` only hides it. Nothing in token PATCH (`set_conditions`) or the sheet drops the timer when the condition comes off. P3-D10 says "a condition taken off by hand drops its timer".
Scenario: the GM removes `poisoned` from Goblin 1 (the timer is hidden, not dropped), later applies `poisoned` again from another source with no timer, and before any turn change the old timer is live again. It then lifts the new, unrelated condition at the old boundary.
Confirmed: probe `test_revive`: start timer on `poisoned`, PATCH `conditions: []`, PATCH `conditions: ["poisoned"]`, advance two turns to Goblin 1's start. `poisoned` is gone. The existing test `test_a_condition_removed_by_hand_drops_its_timer` never re-adds the condition, so it passes anyway.
Fix direction: drop timers in `set_conditions` when a condition leaves the set (that function already sees old and new). The sheet-edit path for PCs needs the same hook, or a timer-id stamp.

### D4. Important: a monster's concentration save is visible to players (existence, DC, outcome), against P3-D13
P3-D13: "Players see what a PC concentrates on, but nothing of another token's concentration." `hurt` (about line 735) creates the CON save for non-PC tokens with `public_label=f"{name}: concentration"`. `save_view` (about line 2037) then shows players the label, the DC and each visible entry's `success`.
- Players learn the monster is concentrating on something, because a monster not concentrating gets no save.
- They learn the pass or fail, so they know when it drops.
- DC = max(10, half damage), so a DC above 10 gives a lower bound on the damage the monster took. That includes damage the players didn't deal (traps, GM adjustments, an ally's spell).
The test `test_a_monster_concentrates_and_damage_checks_it` asserts this label on purpose (`view(... "player")["saves"][-1]["label"] == "Goblin 1: concentration"`), so the test encodes the leak. Either the decision needs to say existence is public, or monster concentration saves should be GM-only (`save_view` returns None when a flag says so), with the server rolling silently.
Confirmed by reading `save_view` plus the existing test. This is the "monster numbers reach players" class from earlier rounds.

### D5. Nit: the crit-at-0-HP rule isn't reachable from the UI or from damage cards
`Damage.crit` is a body flag only. `from_card` (line 1349) never reads a crit from the attack card, and no client code sends `crit` (grep over `web/src`). In the real flow a critical hit on a dying PC counts as one failure, not two. The API test passes because it sets `crit=True` by hand.

### D6. Nit: the death count and the "dead" guard can be sidestepped by players
- A player may apply damage and healing to their own PC (`damage` route, line 1371). Healing 1 HP at 2 failures resets the count. That needs no GM, and "only GMs heal the dead" only blocks `dead`.
- A player with a sheet edit (`PUT /characters/{id}`) can set `death_saves.dead` back to false or HP above 0, because `Sheet` doesn't tie HP and the death state together. Probably acceptable at a trusting table, but D12 reads as a rule.

### D7. Nit: timers key on condition name, not on source
- Two timers on one condition (frightened from two casters): the first expiry lifts the condition while the second timer is still counting. The second is then swept silently with no note.
- `add_effect` on a token that already has the condition (line `if cond in conditions_of(...): return []`) attaches a timer to a condition from some other source, and it will be lifted at expiry.

### D8. Nit: linked saves can be pushed out by KEEP_SAVES (20)
`store_save` evicts the oldest saves. An unrolled concentration save for a PC that gets evicted is never rolled, so the PC keeps concentrating with no prompt and no GM note. Pending save-ends saves recover (the next end of turn makes a new one, `waiting` is then false). `apply_save` on a many-target save can evict several at once, since each concentrating target adds a save.

### D9. Nit: Unconscious and the death state can go stale outside `hurt`
Only the damage route clears `unconscious` and the death count on healing. A PC at 0 HP who is brought up by a sheet edit, a rest, or hit-dice spending keeps `unconscious` and any `stable`/`dead` flags (the UI hides them unless HP is 0, so it is only visible as the condition and as `concentrate` returning 409 "incapacitated"). `characters.py` has no reset hook.

### D10. Nit: `tracker_view` validates a PC's sheet once per effect per viewer
`GET /table` runs `live()` for every effect for every player (`conditions_of` re-parses the sheet each time, and the player branch also builds `base_token` via `seen`). It is O(effects x viewers), not quadratic in combatants, and effects are GM-only inputs with no cap (`POST /initiative/effects` has no limit). Worth a memo of `conditions_of` per request if timers grow.

### D11. Nit: a GM's death save doesn't mark the round
`death_round` is set only on the player path, so after a GM roll the player can roll again in the same round. P3-D12 says "GMs roll any time", so this may be intended. Say so in the decision.

### D12. Test weaknesses
- No test covers scene delete mid-combat (D2), re-adding a removed condition (D3), a PC sheet that fails validation (D1), or the evicted linked save (D8).
- `test_a_condition_removed_by_hand_drops_its_timer` and `test_players_see_timers_on_tokens_they_see_without_the_dc` would pass with the stated P3-D10 behaviour half-implemented, as D3 shows.
- The death-save once-a-round test passes `face(12)` before the first save and never checks that `death_round` survives a token PATCH or a `set init`. Low risk, since entries keep the key.
- There is no test that a player sees nothing about a non-PC token's concentration beyond the label, and the label test locks in D4.

## Checked and found fine
- 403/404/409 oracles: `death-save` and `concentration` check `visible_here` first (404 for hidden, fogged, other-scene, GM-layer), then controller (403), so the status code doesn't tell a player whether a hidden token exists. The 409 "dead" on healing comes after both checks.
- Double application: both routes and the save roll run inside the single-writer `db.write`, so a second request sees `death_round`, `settled` and `e["roll"]`. `waiting` stops duplicate save-ends prompts. `marks` stop double ticks.
- `tr` versus stored state: `run_timers` and `settle` act on the tracker in hand; the roll route's own tracker in `settle` is saved with `st.initiative`; `apply_save` re-reads `st.saves` after `hurt` added saves. I found no path where the two disagree except D2.
- Token delete mid-timer: `tr.remove` plus `run_timers` handles effects anchored to or targeting the token (target-only timers are dropped silently, which is reasonable since the condition went with the token).
- Concentration set by a player on an incapacitated PC: 409 on set, and the `Sheet` validator clears it on every read, so even a stale value can't persist.
- Migration `0008` (batch add/drop column) and `HIDDEN_FROM_PLAYERS` including `concentration` for non-PC tokens.

## Outcomes

- D1 fixed. `pc_sheet` returns None for a sheet that doesn't validate, and the token's own fields stand in. Test: `test_a_pc_sheet_that_no_longer_validates_doesnt_break_the_table`.
- D2 fixed. Scene delete runs `run_timers` after it removes combatants, as token delete does. The next turn's start counts, and dropped timers get their note. Test: `test_deleting_a_scene_mid_combat_still_starts_the_next_turn`.
- D3 fixed. `forget_timers` drops a token's timers when their condition comes off. This covers token edits, sheet edits through `character_changed`, healing from 0, a natural 20 and lifts by other timers. Tests: `test_a_condition_put_back_by_hand_doesnt_revive_its_old_timer`, plus `test_a_sheet_edit_that_lifts_a_condition_drops_its_timer`. The second also passes on the old code, because the view hid lapsed timers.
- D4 fixed. A monster's concentration check is stored as `gm_only` and never sent to players. The test now expects players to see no save at all.
- D5 fixed. The token panel shows a "crit" box when damaging a PC at 0 HP. Damage cards still don't carry a crit, because the damage roll isn't tied to its attack roll.
- D6 not changed. Players can still heal their own PC and edit their own sheet, as in Phase 2 (C17). A trusting table is the design, and the GM sees every change in the log.
- D7 not changed. Timers are keyed by condition. Two timers on one condition end when the first runs out. Sources would need a condition model with stacking, which 5e mostly doesn't have.
- D8 fixed. When saves exceed KEEP_SAVES, finished or unlinked saves go first, ahead of an unrolled linked check. Test: `test_an_unrolled_check_outlasts_older_finished_saves`.
- D9 partly fixed. A sheet with HP above 0 clears the death count in the `Sheet` validator. Test: `test_hp_above_0_on_the_sheet_clears_the_death_count`. Unconscious isn't cleared there, because a sleeping PC can have HP.
- D10 left for T3.17's performance check.
- D11 fixed in the decision: GMs roll any time, without the once-a-round limit.
- D12: the new tests above cover D1–D4, D8 and D9.
