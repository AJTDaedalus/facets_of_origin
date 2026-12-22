# DECISIONS

Tradeoffs, rejected alternatives, and rationale — recorded at whatever tier made the call.
Brain decisions (D-numbers) live in the BRIEF. Planner decisions carry P-numbers. Worker decisions carry W-numbers.

---

## v0.3 Ruleset Revision (2026-07-10)

### P1 — Extract `app/game/combat.py` before any D1/D2 work

**Decision:** Insert a workstream (WS-A0) that the BRIEF did not ask for: extract combat resolution into a single pure module consumed by both the WebSocket engine and the combat simulator.

**Why:** Combat resolution is currently implemented twice — `api/websocket.py` and `tools/combat_sim.py` — and the two copies disagree about armor. In the engine, light armor downgrades a Tier 1 condition to nothing (`websocket.py:626-656`); in the simulator, light armor affects Tier 2 only (`combat_sim.py:237-253`). The simulator also carries a 0-Endurance escalation rule that exists nowhere else in the project.

The BRIEF's validation strategy is *"simulation before prose — D1/D2 must be re-simulated before PHB text is rewritten."* That strategy is unsound while the simulator is a re-implementation rather than a measurement of the engine. Every number in `research/simulation_log.md` validated the simulator, not the game.

**Cost:** three tasks (A0.1–A0.3), one new test file, one refactor of two modules.
**Rejected:** patching D1/D2 into both copies in parallel. Cheaper now, but it doubles every subsequent rules change and guarantees the divergence recurs. The permanent parity test in A0.3 is the point.

---

### P2 — Characterize the *simulator's* semantics, not the engine's

**Decision:** The A0.1 characterization tests pin `combat_sim.py`'s behaviour as the pre-refactor baseline, even though the engine is the production code path.

**Why:** Everything in `research/simulation_log.md` — the encounter budget calibration, the chicken baselines, the Veteran Soldier series — was measured under simulator semantics. Pinning engine semantics would make G0 (behaviour preservation) unverifiable against the only recorded data we have.

**Consequence:** the engine's armor behaviour is treated as a defect from the outset rather than a baseline to preserve. It is replaced by D2 two tasks later, so nothing is lost.

---

### P3 — Retire the 0-Endurance rule outright

**Decision:** Delete `is_zero_end_absorb` (the rule that Absorbed conditions become persistent Tier 2 at 0 Endurance). Do not port it into `combat.py`.

**Why:** It was Option A of `research/armored_enemy_breaking_problem.md`, adopted into the simulator to give *armored enemies* a breaking condition. Under D1, enemies have no condition track and no breaking condition — the rule's reason for existing is gone. Under D2, armored PCs are breakable through the per-exchange downgrade cap. The rule survived by inertia and appears in no PHB chapter, no `facet.yaml` key, and no engine path.

**Consequence:** PC lethality drops relative to every recorded simulation. All PC-side win rates in `research/simulation_log.md` were measured with this rule active and are invalidated by its removal — independently of D1. Gate G2 re-baselines them.

**Interaction:** softer combat plus an explicit death policy (D4) is the intended combination, not an accident. But this stacks with the F6 fix (Broken now requires a second Tier 2 *of the same type*), and stacking three durability buffs blind risks unkillable PCs. G2 varies the three factors independently.

**Rejected:** keeping it as a `facet.yaml` variant flag. It would be a rule nobody can find, defaulting to a value nobody chose.

---

### P4 — Armor is a per-scene downgrade budget *(✅ approved by Brain, 2026-07-10 — BRIEF §Q2)*

**Decision:** Light armor downgrades the first **2** Conditions received per **scene** by one tier (T2→T1, T1→none). Heavy armor downgrades the first **4**. The budget does not reset between exchanges; it resets when the scene ends. Starting values for gate G2, not assertions.

**Terminology amendment (Brain):** the word is **scene**, not "fight." The first draft of this entry used both in the same paragraph, and they differ whenever a scene contains two fights — which then share one budget. `facet.yaml` key: `downgrades_per_scene`. Player text says scene.

**Brain accepted responsibility for the unsound candidate:** the BRIEF's per-exchange shape reasoned from the party-focus-fires-a-target threat model, which D1 had already moved to Resolve.

**Superseded first draft (recorded because the error is instructive):** light downgrades the first Condition *per exchange*, heavy the first two. **This does not work.** Broken is only reachable by taking a second Tier 2 while already holding one, and Tier 1 clears at end of exchange — so any rule that downgrades every incoming Tier 2 *within* an exchange prevents accumulation permanently. The question is how many Conditions a target receives per exchange, and `combat_sim.py:698-706` gives each enemy exactly one attack per exchange against one PC, with incoming tier set by enemy tier (Mook 1, Named/Boss 2). **In a boss fight — one enemy — a PC receives at most one Condition per exchange, so a one-per-exchange downgrade absorbs it forever.** The light-armored PC cannot be Broken by a boss.

The first draft reasoned from "a party focus-fires an armored target," which is the *enemy* threat model. Under D1 enemies no longer carry Conditions at all — their armor is flat bonus Resolve (P8). The counter only ever runs PC-side, where the incoming rate is ~1/exchange and it never binds. **The BRIEF's own candidate shape (light = first per exchange; heavy = that plus one per scene) has the identical flaw**, which is why this is escalated rather than decided.

The flaw is currently masked by `combat_sim.py:548-551`, which forces landed hits back to Tier 2 at 0 Endurance. **P3 retires that rule, so P3 plus the per-exchange shape would reopen the loop** — and PT03, the acceptance test for D1/D2, is a single-enemy boss fight: exactly the scenario that surfaces it.

**Why the per-scene budget meets the D2 constraints:** capacity is genuinely finite over the scene, so armored entities are breakable (against a boss landing Tier 2 each exchange: unarmored Broken ~exchange 2, light ~4, heavy ~6). Heavy strictly beats light. Heavy mitigates Tier 2 — it is the same downgrade, twice as often. IV.1's fictional weight is untouched. One integer, one clock, no mid-fight reset.

**Rejected — residue instead of depletion:** armor downgrades every Tier 2 to Tier 1, but a Tier 1 taken *through* armor persists past end of exchange and a second escalates back to Tier 2. Armor never "runs out," which is conceptually cleaner, but it requires tracking two distinct kinds of Tier 1 Condition at the table — the bookkeeping this game exists to refuse.

**Status:** ✅ **Approved by Brain** (BRIEF §Q2). Meets all four D2 constraints; one integer of state the digital layer absorbs; diegetic fiction (armor takes the first blows of a fight, then it is dented and hanging). The "residue" alternative stays rejected for exactly the reason given. **Task A5 is unblocked.**

---

### P5 — First Major Advancement lands at Facet level 3 (~session 12–15) *(✅ approved by Brain, 2026-07-10 — BRIEF §Q1)*

**Decision:** `facet_level_threshold: 6 → 5` and `major_advancement_threshold: 4 → 3`. Leave `session_skill_points: 4` and the cross-Facet cost of 2 SP alone.

**Why these two constants:** a Facet holds 15 rank advances (5 skills × 3). At threshold 5, that is exactly 3 Facet levels — so Tier 3 Techniques become reachable *inside* the primary Facet, which is what D3 needs. At `major_advancement_threshold: 3`, the first Major coincides with Facet level 3. Raising `session_skill_points` instead would inflate skill ranks as a side effect; raising the cross-Facet cost would attack the flavour rather than the math.

**The miss, stated plainly:** DESIGN §6.3 projects Tier 3 and the first Major both landing at session 12 (100% primary-SP efficiency) to session 15 (80%). The BRIEF asked for Tier 3 at 12–15 ✓ and the first Major at 10–12 ✗.

**Why not hit the target:** pulling Major to session 10–12 requires `major_advancement_threshold: 2`, which fires the first Major at Facet level 2 (~session 8) — too cheap for something the PHB describes as "the culmination of a long arc of play," and it decouples Major from the Tier 3 moment. Landing Tier 3 and the first Major together at ~session 12–15 is the stronger dramatic beat.

**Status:** ✅ **Approved by Brain** (BRIEF §Q1). The s10–12 figure was **illustrative**, meaning "much sooner than 25–27" — it could not have been derived from observation, because per P7/F3 no character has ever reached a Major Advancement in code. Brain's ruling: a converging payoff is one milestone session instead of two diluted ones. **`session_skill_points` stays at 4** — rank inflation is a worse cost than a three-session slip on an illustrative number. The BRIEF's pacing target is amended to *"Tier 3 and first Major Advancement land together, roughly session 12–15 for a dedicated character."* **Task B2 is unblocked.**

---

### P6 — Archive Guardian's TR is 14, not 16 *(DESIGN §12 Q3)*

**Decision:** Correct it during the A2/A3 migration.

**Why:** `enemies/archive_guardian.fof` shows `offense(5) + durability(5) + armor(2) + special(phase→2 + immune Tier1→2) = 16`. The `special` term was counted twice under two labels. Under the re-keyed formula (`durability_value = resolve`) the Guardian computes to `5 + 5 + 2 + 2 = 14`.

**Note:** the migration map (`resolve := the old durability_value`) was chosen precisely so that every *other* published TR is preserved exactly — City Watch Sergeant stays 8, Veteran Soldier stays 10. The Guardian is the only enemy whose TR moves, and it moves because it was wrong, not because the formula changed. Encounter Budget arithmetic is therefore stable across the migration.

---

### P7 — Ledger row 9: cross-Facet levels count toward Major Advancement

**Decision:** `II.4:89` ("Facet level advances outside your Primary Facet ... do not count toward your Major Advancement threshold") is the stale sentence. The Major Advancement section at `II.4:207–209` — which counts them and works through an example of primary 2 + secondary 2 = 4 — is canonical.

**Why:** D3 ("any Facet level, primary or cross-trained, grants a Technique pick") is incoherent unless cross-trained Facet levels exist as a tracked quantity. The engine never tracked them at all: `Character._check_facet_level_threshold` (`character.py:215-216`) returns `0` for any non-primary skill, which means `total_facet_levels` cannot exceed 2 and `major_advancement_threshold: 4` has **never fired for any character, in any campaign, at any length.**

This is a ninth row on the D5 contradiction ledger, discovered during code survey and not present in the BRIEF.

---

### P8 — Enemy armor grants flat Resolve; the TR formula keeps its shape

**Decision:** Enemy armor adds Resolve (light +1, heavy +2) rather than downgrading Conditions. Enemies get no Condition downgrade at all.

**Why:** the numbers already agree. `armor_bonus` in the Threat Rating formula is 1 for light and 2 for heavy, so `TR = offense + resolve_base + armor_bonus + technique_bonus` stays structurally correct with `durability_value := resolve_base`, and the Resolve armor grants in play is numerically the armor bonus already printed on the stat block. One number, two uses, no reconciliation.

**Consequence:** armor means different things on the two sides of the screen — flat durability for enemies, Condition mitigation for PCs. That asymmetry is D1's premise ("Conditions replace HP" applies to player characters only), not a new one.

**Status:** ✅ **Approved by Brain** (BRIEF §Q4) as ethos-*consistent*, not ethos-tolerated. The game is already asymmetric at its root: PCs roll, enemies don't; PCs have stories, enemies have stat blocks. "Conditions replace HP" was always a statement about whose body the fiction cares about.

**Binding presentation requirement (task A11):** the PHB and MM1 present these as **two different tools, never as one rule with an exception**. On a stat block, "armor" is a Resolve bonus; on a character sheet, it is a downgrade budget; the app displays each automatically. One sentence in each place, **no cross-reference**.

### P9 — G1 gates fight *length and cost*, not win rate; a solo Boss is not balanced for solo-viability *(Planner resolution of the A8 escalation, 2026-07-10)*

**Decision:** G1's pass condition is revised from "median ≥ 3 exchanges **and PC win rate 45–55%**" to "median ≥ 3 exchanges + defeatable + zero house rules + snowball-doesn't-collapse-below-3 + a recorded **cost signal** (Sparks spent, Endurance remaining, PC-Broken incidence) proving the fight was *survivable but expensive*." The Guardian's base Resolve is retuned upward (≈8, confirm by sim) to clear the length floor; the BRIEF's "working range 2–6" note widens to the confirmed ceiling.

**Why:** A solo, single-target, by-the-book Boss cannot produce a 45–55% *party-loss* rate at any Resolve value — Resolve is durability, and three PCs' aggregate offense grinds through any pool while a lone attacker never sustains the two-same-type-Tier-2-hits cadence Broken requires (Worker A8's proof, `simulation_log.md` Series 7). The 45–55% band was **void-derived** — it traces to the Encounter Budget "Hard ≈ 50% win" multiplier that Brain's Q3 voided wholesale — and the §4.1 napkin check only ever engineered the exchange-length half. The reframe also *conforms to existing canon*: `enemies/archive_guardian.fof:44-47` already says a straight fight is "survivable but very expensive… solved laterally." The coin-flip expectation contradicted canon the user set in March.

**Rejected:** a structural "Bosses act twice / must carry a Technique" rule (Worker Options 1 & 3) — a rules change against the minimize-complexity pillar. Boss-encounter difficulty is produced at the encounter layer (Encounter Budget adds/TR — Gate G4) and via the Boss's authored Techniques and lateral weaknesses (all in its `.fof`, all stripped by the G1 sim — so G1 tests a Boss *below* its TR-14).

**Consequence / handoff to Brain (non-blocking):** the mechanical fix is Planner-owned and canon-grounded; the *player-facing framing* — "a Boss baseline is not solo-viable; difficulty comes from the encounter layer" — is an ethos statement that must land in MM1/III.3 prose (A11, after G1/G2). Flagged for Brain to bless at prose time; blocks nothing now.

**Confirmed by Worker, 2026-07-10:** Resolve 8 is not just adequate but the *smallest robust* value — a 7-vs-8 boundary check across 7 seeds at n=200 shows Resolve 7 flips between median 2 and 3 depending on seed, while Resolve 8 holds median exactly 3.0 in all 7. Canonical n=200/seed=1 run: 100% win rate, median 3.0, mean Sparks spent 6.2/9, mean PC-Broken 0.03. Guardian TR moves 14 → 17 (offense 5 + resolve 8 + armor 2 + techniques 2). A8 is closed; full data in `research/simulation_log.md` Series 7.

**Status:** ✅ Resolved by Planner. A8 unblocked (re-run G1 under DESIGN §5-bis).

### P10 — Encounter difficulty is actor-count-gated; the Recipe Table is calibrated, the TR-budget formula is demoted to a rough check *(Planner resolution of the A10/G4 escalation, 2026-07-10)*

**Decision:** The MM1 **Encounter Recipe Table** (simulation-validated enemy compositions per band) is the authoritative encounter-building tool. The raw `TR × difficulty_multiplier` Encounter Budget formula is **demoted to an explicitly-non-predictive rough sanity check** — non-predictive for 3+ Named/Boss rosters and for Mook swarms. `encounter.py`'s constants are made *honest* (docstrings say "rough heuristic, see Recipe Table"), **not** retuned to hit only the four validated recipes.

**Why:** Worker A10 (Gate G4) proved — five named baselines + a ~20-config sweep, 3 seeds each, `simulation_log.md` Series 9 — that difficulty is a steep, **actor-count-gated threshold** (1–2 Named/Boss actors trivial at any TR; 3–5 a cliff; per-enemy TR only a second-order modulator past that gate; Mook swarms never dangerous). The current formula is linear and separable in weighted-TR-sum, and *no* choice of `difficulty_multiplier` / `action_economy_multiplier` / `group_size_modifier` / `TIER_WEIGHTS` reproduces a threshold that runs orthogonal to weighted TR (1 Guardian TR-17 trivial, 3 Sergeants TR-8 a real fight, 4 Sergeants Deadly — backwards from any TR-sum ordering). This is G1's §5-bis doctrine ("a Boss baseline is not solo-viable; difficulty comes from the encounter layer") confirmed at scale and extended to Named NPCs and multi-enemy math.

**Rejected:** rebuilding `calculate_effective_tr` around actor count (Worker's Option 2). The win-rate→multiplier mapping the formula encodes was **already void** (Brain Q3), so a rebuild resurrects a void artifact; it would fit a smooth continuous model to a cliff function on only ~20 validated configs; and it is an architecture change disproportionate to A10's "retune two constants" scope. **Also rejected:** retuning the constants to hit only the four listed recipes — that reproduces the exact "looks authoritative, silently mis-predicts every other composition" trap the whole ruleset revision exists to stop.

**Deferred (non-blocking, Brain/product-scope):** whether the digital layer should eventually grade an *arbitrary* roster's difficulty (a real actor-count-primary predictive model, with the validation budget that requires) is a product-ambition question for Brain/the user later. It does **not** gate A10.

**Consequence / handoff to Brain (non-blocking):** the prose framing — "multi-enemy difficulty is driven by simultaneously-acting Named/Boss actor count, not total TR; the Recipe Table is the tool, the budget formula is a rough check" — is an *extension of the §5-bis ethos note already handed to Brain*, blessed at A11 prose time. No new Brain round-trip is required to unblock A10.

**Status:** ✅ Resolved by Planner. A10 unblocked under revised scope + Accept (DESIGN §5-ter, TASKS A10).

---

### P11 — Enemies do not react; Boss phases change runtime state, not armor *(Planner resolution of the A13/PT03 escalation, 2026-07-11)*

**Decision:** Four rulings on the PT03 boss stress test (full text: DESIGN §5-quater):
1. **A13 Accept revised.** Drop the void-derived "won at ≈Hard rates" bar (§5-bis: a lone Boss vs. a full party is not an even fight). Gate instead on median ≥ 3 exchanges + cost signal + **the phase change actually firing in a meaningful fraction of by-the-book fights**. Win rate is reported, not gated. Keep it a lone-boss run; do not re-scope to a boss-in-an-encounter.
2. **Enemies do not spend a resource to react.** A Strike depletes enemy Resolve by outcome, full stop — no enemy reaction. Follows directly from settled asymmetry ("NPCs don't roll; PCs react") + Q4 ("Resolve is durability, not an action-economy pool").
3. **Boss phases change runtime state.** Supported effects: raise incoming-tier/offense, grant/revoke a Special (`special_ignores_tier1`-style), second wind (add Resolve), MM-narrated targeting. **Forbidden:** "reduce own armor" / "trade defense for danger" — a no-op under D1's flat one-time armor bonus.
4. **Phase-crossing invariant:** every `resolve_current` mutation routes through `phase_crossed`.

**Why:** A13 ran clean on D1/D2 (Resolve, rider→Easy, per-scene armor, retired 0-End — zero house rules) but exposed the Boss phase subsystem as incoherent: (F3) the canonical "armor cracks" phase pattern is mechanically hollow because enemy armor is a flat starting-Resolve bonus (`combat.py:372`) with nothing to reduce mid-fight; (F5) III.3 never states an enemy's reaction cost, so the sim invented a Resolve-paid Parry (`combat_sim.py:483`) — and that single invented cost swings phase-fire rate from ~0% to 100%; (F8) that Parry is strictly self-defeating (spends the durability pool to defend the durability pool — a partial parry is a wash, a failed one a net loss); (F4) the raw parry decrement stepped over `phase_crossed`, so the flagship phase change fired in ~none of the by-the-book fights. All four verified against source before ruling.

**Rejected:** giving enemies a separate reaction pool (adds an action-economy subsystem the asymmetric model deliberately omits); keeping enemy Parry and fixing only F4 (leaves F8's self-own and F5's ambiguity live); retuning Boss Resolve now to fix the 2.9-exchange borderline (the shortfall is entangled with the buggy parry/phase model — retune only *after* A14, and only if median still lands < 3, using the sanctioned `facet.yaml` scalar per §5-bis).

**Consequence:** new Worker task **A14** (F5/F8/F4 engine+sim cleanup + F3 MM1 rewrite); A13 re-runs against the revised Accept once A14 closes. No Brain round-trip required — every ruling extends already-ratified doctrine (§5-bis, Q4); Brain blesses the phase *feel* at A14 prose time.

**Status:** ✅ Resolved by Planner. Return to Worker at A14, then A13 re-run.

---

### W1 — Adopt K1 (Aggressive reaction surcharge, first reaction of the exchange only) *(Worker, Gate G3, 2026-07-10)*

**Decision:** Adopt K1 as the canonical rule. `facet.yaml`'s `combat.postures.aggressive.reaction_cost_modifier_applies: first_reaction_only`; `app.game.combat.reaction_cost` gains an `is_first_reaction` parameter (default `True`, so callers that don't track per-exchange reaction counts — an enemy's Parry — see unchanged behaviour); `Character.reactions_this_exchange` / `PCState.reactions_this_exchange` track it, reset at end of exchange. PHB III.3 and MM5 updated in the same pass (Aggressive's table entries and prose now say "first reaction only," not "per reaction").

**Why:** Gate G3 passed both required conditions, robustly across 7 seeds (n=3000 each): K1 cuts the Aggressive PC's Broken rate 15.7%–18.7% (bar: ≥15%) while the Aggressive-vs-Measured win-rate delta (the offense-edge check) stayed within 0.1–0.6pp of baseline (bar: ±5pp) in every seed. Full methodology in `research/simulation_log.md` Series 8.

**Methodological caveat, disclosed to the user before adopting:** DESIGN only specified "Unarmored Endurance-3 PC, Aggressive vs Measured, n≥200" — enemy composition, fight length, and the win-rate definition were Worker judgment calls. A fight-to-conclusion design (the first one tried) showed **zero** difference between Aggressive and Measured (~84% Broken either way — attrition swamps posture economics over a long fight); a signal only appeared once the test was bounded to a 2-exchange "opening alpha-strike" window, matching the real-play concern (PT01, BRIEF D8) but a narrower scenario than "a fight." The user was shown this tradeoff directly (three options: adopt now / record-but-don't-adopt / redesign the gate first) and chose to adopt on the 7-seed robustness evidence.

**Consequence:** `combat_sim.py`'s shared `_enemy_attack` (used by every other Series, not just G3) now applies K1 live via `PCState.reactions_this_exchange` — this is now the canonical rule, not an experimental knob, so the C1 "simulator may never reimplement a rule" boundary requires every consumer to reflect it, not just the gate that discovered it. `run_g3_gate`'s baseline/K1 comparison is retained as a historical record (not deleted, per this project's established practice) — its `k1_enabled=False` branch reproduces the pre-adoption rule by forcing `is_first_reaction=True` unconditionally through the *same*, now-canonical function, rather than carrying a second copy of the old rule.

**Status:** ✅ Adopted. A9 closed.

---

### P12 — The D6 acceptance instrument is invalid; D6 is not revisited; the sim's spend policy becomes selectable *(Planner resolution of the WD8/PT04 escalation, 2026-07-11)*

**Decision:** **D6 stands unchanged.** The PT04 result (mean 1.51 Sparks spent/player, n=1,400) is **void as evidence** — it measures the harness, not the Spark cadence. WD8's Accept is not "not met," it is **unmeasured**. WD1–WD7 land; WD8 is voided (banner, not deleted) and reopened as **WD8-R** behind two instrument-repair tasks: **WD9** (recalibrate the PT04 rosters to the P10 Recipe Table) and **WD10** (make the simulator's Spark spend policy selectable, default-preserving).

**Why:** three independent defects, any one of which alone voids the number. (1) **The roster is stale** — `scenario.md` builds all three encounters from the `TR × multiplier` arithmetic that **P10 demoted as non-predictive**, and against the calibrated Recipe Table its "Standard" is Mook-only (Series 9: mean PCs Broken 0.00 through 30 Mooks) and its "coin-flip Hard" climax is a 1-Named roster (Series 9: 1–2 Named/Boss of *any* TR are trivial). The 100% win rate is not an anomaly — it is what Series 9 predicts. A resource-tax session that levies no tax cannot measure a resource tax. (2) **The spend policy is tautological as an instrument** — D6 is a *behavioural* hypothesis ("a richer earning cadence loosens hoarding"); a hardcoded heuristic with no model of hoarding or scarcity can only hand back its own rule. (3) **The harness measures the wrong domain** — `combat_sim` spends Sparks only inside `resolve_strike`, but Sparks are spendable on *any* roll in play, so the metric is a strict subset of what D6's Accept names.

**The real finding:** DESIGN §5 (line 206) already required PT04 to be a **playtest under data hygiene** — "real server rolls, per-player dice, reconciled modifier columns." WD8 was executed as a **1,400-run Monte Carlo**, which touches no server and has no players. The task was *specified* as a playtest and *performed* as a simulation. That substitution — not the 1.51 — is what this escalation actually surfaced. The task text ("Run with the new Spark cadence…") was underspecified about *how*, in a workstream where every neighbouring task is code: **a Planner defect, corrected in WD8-R.**

**Rejected:** *Revisiting D6 on this data* — nothing about D6 was measured; revising a rule against a broken instrument is how a ruleset acquires superstitions. *Retuning `should_spend_spark` in place* (Worker's Option 1 as posed) — every canonical PC starts `sparks=3` and spent Sparks add dice to Strikes, so they move win rates; editing the policy in place silently re-baselines every recorded G0–G4, A-series and Series-9 number. **This project has already been burned by exactly this once** (A14: the F5 fix invalidated the entire Series-9 recipe corpus). Hence WD10's default-preserving, bit-reproducibility-tested design. *Deleting the run* — voided corpora are kept with a banner (Series 9 precedent). *Widening WD8's scope in place* — the Worker was right to stop at its file boundary; that is the escalation protocol working.

**Amended Accept for D6:** the **≥ 2 Sparks spent per player** bar stands, re-scoped — measured **over a session, across all rolls (not only Strikes), from a real server roll log**. The Monte Carlo may report a combat-only **floor** alongside it, labelled as such, and is never the deciding number.

**Status:** ✅ Resolved by Planner. WD1–WD7 land. **Return to Worker at WD9 → WD10 → WD8-R** (DESIGN §8-bis, TASKS WS-D). No Brain round-trip required — D6 is untouched; this ruling only repairs the instrument that was supposed to test it.

---

### R1 — Two canonical combat rules never reached the live engine; both wired through `combat.py` *(PR #5 review, 2026-07-11)*

**Decision:** Fix both, then merge. (1) The **Staggered −1 offensive penalty** becomes machine-readable (`facet.yaml` `combat.conditions.tier2.staggered.offense_modifier: -1`, new `CombatConditionDef.offense_modifier` field) and is applied through a new shared `combat.offense_modifier(posture, conditions, ruleset)` that **both** `_handle_strike` and `resolve_strike` call. (2) **Armor/reaction non-stacking** (PHB III.3) becomes a shared rule, `combat.resolve_incoming_condition(...)`, and the `apply_condition` WebSocket message gains an optional `reaction_downgraded` flag so the engine — not the MM — applies the single greater reduction. Both simulator enemy-attack paths and the live `_handle_apply_condition` now route through it.

**Why:** both rules were canon in the PHB *and* implemented in the simulator, but **never fired at a real table.** The Staggered penalty lived as a literal inside `combat.resolve_strike`, and `resolve_strike` **has no production caller** — `_handle_strike` re-derives the strike inline via `engine.resolve_roll`. So the simulator penalised a Staggered attacker and the live engine did not. Non-stacking was worse than absent: `_handle_apply_condition` received only `{player_name, condition}` and so had no way to know a reaction had already downgraded the hit — it always spent an armor charge, meaning a partial Parry in light armor against a Tier 2 was **negated entirely** (PHB says Tier 1 lands) *and* burned a charge from the D2 budget that is the whole reason an armored PC stays breakable. This is precisely the C1 failure mode ("two implementations that silently diverged") that the WS-A0 extraction existed to end — the extraction moved the rules but left the live strike path outside them.

**Interpretive call, flagged for the user:** when a partial reaction has already applied the greater (equal) reduction, the armor charge is **not** consumed. The PHB fixes the resulting *tier* ("apply the greater reduction only") but is **silent on whether the charge is spent**. Not spending it is the reading consistent with armor being "a finite number of incoming Conditions it can soften" — a charge that softens nothing is not spent — and it is the one that preserves the D2 budget's intended lifetime. **PHB III.3 does not yet say this in prose; it should.**

**Consequence — the calibration corpus is untouched.** Re-running `--series all --seed 42 -n 200` before and after is **byte-identical**: the non-stacking *tier* outcome was already correct in the simulator (`min(1, 1) == 1`), only the budget accounting was wrong, and no recorded series runs long enough for an armored PC to exhaust the budget differently. Gate G1/G3, Series 7–9, Boss Resolve 8 and the encounter multipliers all stand as recorded. The behaviour that changes is **live play**, which now matches the model the corpus was calibrated against instead of diverging from it.

**Rejected:** *Applying the Staggered penalty inline in `_handle_strike`* — that is a third copy of the rule, the exact thing C1 forbids. *Making the MM pre-downgrade the condition before sending it* — the MM cannot see the armor budget, and it puts a rule in a human's head instead of the ruleset.

**Still open:** `resolve_strike`/`resolve_reaction` remain without a production caller (the live strike is split across two player/MM actions; LOG WS-A0 judgment call #3). The offense modifier is now shared, so the divergence that mattered is closed, but the asymmetry itself is not — new rules placed inside `resolve_strike` will still reach the simulator and not the table. There is also **no MM UI for applying conditions to a PC**; `reaction_downgraded` is wired server-side and has no client control yet.

**Status:** ✅ Fixed. 964 tests pass (+24). Sim corpus unchanged.

---

## Production Apparatus (2026-07-12)

Planner-tier calls on `docs/DESIGN_production_apparatus.md` (editorial review §D).
None is a rules change; all are structural. Owner sign-off pending.

### P13 — The glossary and index are *derived* artifacts: generate the index, test both

**Decision:** `Index.md` is emitted by `software/tools/build_index.py` and guarded by an
up-to-date test (regeneration must produce no diff — the lockfile pattern). The glossary is
hand-written but bound by a test that every entry's chapter pointer resolves and the target
contains the term. Both ship with the machinery that keeps them true.

**Why:** an index is a pure function of the finished text and a glossary is, by this project's
own law, a quick reference — "a compression of canonical body text, never a new rule." Both go
stale the moment a chapter moves, and a stale index is *worse than no index*: it misdirects
with full confidence. This repo has already paid once for two copies of a rule drifting apart
(the `combat.py` extraction, P1/C1). Hand-maintaining derived artifacts in a ruleset that is
still moving is the same bet a second time.

**Rejected:** *hand-written index* — cheaper today, rots by the next content branch, and nothing
would catch it. *No index* — the review is right that the cross-references are one-directional;
for a digital-first book the term→section map is the whole navigation layer.

### P14 — Skill text has four copies, not three; the fix nominates two homes and binds them

**Decision:** prose home = II.6's Skill List; data home = `facet.yaml`'s per-skill `description`.
The three Facet chapters drop descriptions entirely and carry name + attribute + a pointer to
II.6. A test asserts the two surviving copies agree.

**Why:** the review's §D5 found three prose copies and prescribed "make II.6 canonical." It
missed the fourth — `facet.yaml:150+` carries a `description` per skill, in the file `CLAUDE.md`
names the single source of truth for mechanics. You cannot collapse to one home without either
stripping data the engine may want or making a doc the authority over `facet.yaml`. So: two
homes, one for prose and one for data, and a test in place of a promise. Four uncoupled copies
become two coupled ones.

**Also found:** II.6:69 and II.6:85 point at II.4b/II.4c for "full descriptions" that do not
exist there — those chapters carry a *shorter* table whose text is byte-identical to II.6's own.
The pointer sends a reader to a lesser copy of what they are already reading. PA-3 reverses it.

### P15 — Write the cross-reference resolver *before* the renumber

**Decision:** PA-1 (a test that every `Chapter X.Y` citation in both books resolves to a real
file) lands before PA-2 (the II.4 → II.4 + II.4a split). It passes on today's text; it is what
makes the renumber safe.

**Why:** renumbering a book by hand and hoping you caught all 26 citations is how a book ships
with dangling references. TDD applied to prose: the invariant exists before the change that
could break it. This turns PA-2 from a careful error-prone task into a mechanical one.

### P16 — Standardize roll markers on `→`, not `>`

**Decision:** roll resolutions use `→` in both books. `>` is reserved for advice callouts.

**Why:** the review framed this as an arbitrary consistency choice. It is not quite: the MM
manual already uses `>` for callout boxes (MM2:42, :70, :165), so `>` there means *two* things
and a reader cannot tell a roll from a sidebar by its marker. `→` is already the PHB's marker
and is unambiguous. Standardizing the other way would deepen the collision.

### P17 — Recommend growing III.2, not folding it *(escalated to Brain — Q1)*

**Planner recommendation, not a ruling.** III.2 is 46 lines and will look vestigial in print,
but both fold-targets are wrong. Threat Clocks exist *because* hazards are not combat — moving
them into III.3 undoes the chapter's own argument. And the death rules ("Broken never kills
you"; the player, never the MM, chooses the scar or the heroic death) are among the strongest
design statements in the book; folding them into a combat chapter buries them and implies death
is a combat outcome, which is precisely what they deny. Grow it with the two worked examples it
lacks. That is a vignette in the recurring cast's voice — Brain/Fable's call and Fable's pen.

### P18 — The index spec assumes digital-first *(escalated to Brain — Q2)*

If a physical print run is actually planned, a page-number index cannot be generated from
markdown and must come from the layout tool instead. PA-10 as specified would be the wrong
artifact. Everything upstream of it is unaffected either way. **Confirm before PA-10 starts.**

### B1 — III.2 grows; it does not fold *(Brain ruling on Q1, 2026-07-12 — resolves P17, unblocks PA-8)*

**Ruling:** grow. The Planner's analysis is correct and is adopted as written: both fold-targets
are self-defeating. Threat Clocks are the book's statement that hazards are not combat — filing
them under Combat erases the statement. And the death rules are the strongest promise the book
makes ("Broken never kills you"; the player, never the MM, chooses the ending). A promise about
how death works does not belong inside the chapter about how fighting works; a reader skimming
for "what happens when I die" must not have to wade through Strike outcomes to find it.

One consideration the Planner did not raise, which settles it independently: III.2 is the only
rules chapter a *novice MM* leans on harder than players do — clocks and recovery are MM-facing
machinery. Folding it into III.3 makes the MM's simplest tool look like a combat subsystem, which
is exactly the misreading MM1's hazard guidance exists to prevent. Short is not vestigial;
III.1 is short too, and nobody proposes folding the resolution system.

**Scope of the growth:** the two worked examples the chapter lacks (a Threat Clock filling; the
scar-or-heroic-death choice), In Play vignettes in the recurring cast's voice. No rules text
changes. Executed by Fable in the same pass as this ruling.

### B2 — Digital-first is confirmed; PA-10's generated index is the right artifact *(Brain ruling on Q2, 2026-07-12 — resolves P18, unblocks PA-10)*

**Ruling:** there is no print milestone. Digital-first is not an assumption this design made —
it is the project's founding constraint (CLAUDE.md, pillar 2; the Introduction's own philosophy
section), and no roadmap file, TODO, or handoff anywhere in the repo schedules a print run. The
review's "print/PDF milestone" phrasing imported an assumption from traditional publishing; it
has no referent here. PA-10 as specified (term → linked-section map, generated by
`build_index.py`, guarded by INV-4) is the correct artifact and may proceed once PA-9 lands.

**Reversal condition, recorded so nobody re-litigates this from scratch:** if the owner ever
schedules a physical print run, that milestone creates a *new* task — a page-number index
emitted by the layout tool — and does not modify PA-10. The linked term index remains the
digital navigation layer regardless. Nothing upstream is affected either way.

### B3 — The sheet gets a name line; II.1's canonical description grows one sentence *(Brain ruling on the PA-5 escalation, 2026-07-12)*

**Question (Worker, PA-5 log):** II.1's six-section sheet description names no Character Name or
Player Name field, and PA-5's rule was "no field II.1 does not name." The Worker correctly
shipped a nameless sheet and flagged it rather than inventing a field.

**Ruling:** add the name line — by amending the canonical text first, then the sheet, in that
order. The engine's `Character` model *requires* both fields (`name` and `player_name` are
non-optional, `character.py:69-70`); INV-2's own philosophy cuts both ways — a sheet that lets a
player record what the engine cannot store lies about the game, and a sheet with no home for
what the engine demands is equally a lie. The defect was never in the sheet; it was in II.1's
description, which specified the six sections and forgot the header every one of those sections
hangs off of.

**Execution:** II.1 gains one sentence naming the sheet's header (character name + player name)
above the six-section table — a header, not a seventh section, so PA-5's section count stands.
The sheet gains the matching header block; INV-2's mapping gains `Character Name → name` and
`Player Name → player_name`. Fable-executed with this ruling.

---

## Ascendant Domain — engine support (issue #8, PR #7 review, 2026-07-12)

Full design: `docs/DESIGN_ascendant_domain.md`. PR #7 added the Ascendant Domain Tier 3
Technique to the PHB, the Glossary, and `facet.yaml`, but the engine honored none of its
three clauses. The prose was right; the software never caught up — the exact failure the
Software-PHB Sync law in CLAUDE.md exists to prevent.

### D-A1 — The domain catalog is data, transcribed from the appendix

`facet.yaml`'s `magic:` section had **no domain catalog at all**, so `get_domain()` returned
`None` for every domain and the engine silently substituted a synthetic `type: "standard"`.
Every prismatic domain therefore rolled the Standard table. The 21 domains, their types, and
their prismatic status are fully specified in `Appendix_Magic_Domains.md`, and `MagicDomainDef`
was already purpose-built to hold them (`requires_tier3` is even documented for exactly this) —
so populating `soul_domains` / `mind_domains` is **transcription of existing canon, not
invention**, and needed no Brain ruling. Tradition follows from the Facet (Mind → `scholarly`,
Soul → `intuitive`, per II.4b/II.4c).

Guarded by **INV-7**: the appendix and `facet.yaml` must agree on the domain set and every
domain's type. A domain whose type differs between them rolls one difficulty at the table and
another in the engine.

### D-A2 — `ascendant_domain` is its own field, not a reuse of `secondary_magic_domain`

The one-step-harder penalty is a property of the *acquisition route*, not of the domain. Second
Domain costs +1 difficulty step; Ascendant Domain pays with the Broad table instead and takes no
step penalty. Reusing `secondary_magic_domain` would have leaked Second Domain's tax onto every
Ascendant cast. A field per route is the honest model.

**Rejected:** a general `domains: list[str]` refactor — it touches persistence, the API, the web
app, and the `.fof` spec, for no gain this change can use. Reconsider if a third route appears.

### D-A4 — The Broad "ceiling" was not a ceiling

`engine.py` ended `resolve_magic_roll` with `if domain_def.type == "broad": difficulty_label =
"Very Hard"`, labelled as ceiling enforcement. It enforced nothing: Very Hard is already the top
of the ladder and `_step_difficulty_harder` saturates there, while `push_scope` is refused
outright for Broad domains. What the line actually did was *raise* a Minor-scope Broad cast from
its canonical Hard to Very Hard. Deleted. This was dormant only because no domain had ever
resolved to `broad` — D-A1 would have made it live.

### D-A6 — Second Domain's choice now reaches `secondary_magic_domain`

Nothing outside `.fof` loading had ever written that field, so the penalty it gates could only
fire for a hand-authored character. Same class of bug as the Ascendant overwrite, same code
path, fixed alongside it — which is what makes the two Tier 3 routes symmetric.

### D-A7 — Cross-Facet Tier 1 grants a second domain, untaxed *(owner ruling, 2026-07-12)*

**Question:** a Mind/Soul mage who cross-trains into the *other* Facet's Tier 1 Technique gains a
domain from that Facet's list. II.3 permits cross-Facet characters to take these Techniques, but
its worked example is a *Body* character with no domain — it never says what happens when the
taker already practises one. The engine silently overwrote the original.

**Ruling:** they hold both, each at its own normal difficulty, neither taxed for the other. At most
one domain per Facet by this route. Written into II.3.

**Accepted consequence, recorded so nobody rediscovers it as a bug:** this makes **Second Domain**
(Soul Communion Tier 3, permanently one difficulty step harder) strictly worse than a Tier 1
cross-Facet pick for any character willing to pay the cross-Facet advancement rate. Second Domain's
value needs a second look — tracked separately, not silently patched here.

### D-A8 — One prismatic domain per character *(owner ruling, 2026-07-12)*

A character who reaches Tier 3 in two Facet trees could take Ascendant Domain twice; the second
prismatic silently overwrote the first. Ruled: the second is **refused**. A character masters one
prismatic territory, however many trees they climb. `ascendant_domain` stays a single field.

### Domain slots, after D-A7 and D-A8

One field per acquisition route, because the route is what sets the price:

| Field | Route | Cost |
|---|---|---|
| `magic_domain` | Background origin, formalized by that Facet's Tier 1 Technique | none |
| `cross_facet_domain` | The *other* Facet's Tier 1 Technique | cross-Facet advancement rate |
| `secondary_magic_domain` | Second Domain (Soul Communion, Tier 3) | one difficulty step, permanently |
| `ascendant_domain` | Ascendant Domain (Tier 3) — prismatic, max one | the Broad table |

Re-selecting the domain a Background already granted is *formalization*, not a duplicate — the
Tier 1 Technique unlocks full scope on a domain the character already has (II.3/II.5). That case
is exempt from the duplicate check; everything else is refused rather than overwritten.

### D-A9 — Mind gets a Second Domain; the +1 step stays *(owner rulings, issue #9, 2026-07-12)*

**Correction first.** Issue #9 was filed claiming Second Domain is *strictly dominated* by the
untaxed cross-Facet route of D-A7. That was wrong, and the error was ignoring which attribute each
route rolls. Soul domains are `intuitive` (roll **Spirit**); Mind domains are `scholarly` (roll
**Knowledge**). A Soul mage cross-training into Mind rolls their off-attribute, and that penalty
roughly cancels Second Domain's difficulty tax. For a typical Soul mage (Spirit 3 → +1,
Knowledge 1 → −1), a Standard domain at Minor scope:

| Route | Attribute | Difficulty | Net |
|---|---|---|---|
| Second Domain (same Facet, +1 step) | Spirit +1 | Hard (−1) | **0** |
| Cross-Facet Tier 1 (other Facet, untaxed) | Knowledge −1 | Standard (0) | **−1** |

Second Domain rolls one better and costs one more Technique pick. A real trade, not a dead option.
It is dominated only for a mage who *invested in the off-Facet attribute* — which reads as a
legitimate build payoff, not a flaw.

**Ruling 1: the +1 difficulty step stays.** No rules change. The routes are near-balanced and the
tax is doing real work.

**Ruling 2: Mind gets a Second Domain.** The genuine defect the corrected math surfaced was an
*asymmetry*, not an imbalance: Second Domain existed only in Soul's Communion branch. A Soul mage
could deepen within Soul or branch into Mind; **a Mind mage could not deepen within Mind at all**,
and their only second-domain route — cross-training into Soul — rolled Spirit, their own
off-attribute. One Facet had two routes; the other had one, and it was the worse-rolling one.

`second_domain_mind` now sits in Archive at Tier 3 (prerequisite `cross_reference`), mirroring
Soul's Communion exactly: a second *standard* Mind domain, rolling Knowledge, one difficulty step
harder.

**One Second Domain per character.** Both trees now offer the Technique, so a cross-trained mage can
reach two Tier 3 gates. The second is **refused**, not silently written over the first — the same
refuse-don't-overwrite rule as the prismatic cap (D-A8), and `secondary_magic_domain` stays a single
field. Stated in II.4b, II.4c, and the Glossary.

## Completeness Audit Remediation — Wave 3 (2026-07-31)

Two findings ruled as-designed rather than fixed, per `docs/BRIEF_audit_remediation.md`'s
Non-goal boundary (no new Technique content, no Background skill-grant changes) and the task's
explicit instruction to record rather than patch. Both are sign-off items — the user may veto
either, which escalates to Brain per the standing D12 veto.

### cre-M7 — Communion Tier 3's non-magic pick count, accepted as-is

**Finding:** Soul's Communion branch offers one fewer non-magic Tier 3 pick than Mind's Archive
branch. Archive Tier 3 has two non-magic Techniques (The Knowledge That Saves, Deep Archive)
*plus* the two magic-extension Techniques (Second Domain, Ascendant Domain) — four total. Communion
Tier 3 has one non-magic Technique (Hold the Line) plus the same two magic-extension Techniques
(Second Domain, Ascendant Domain) — three total.

**Alternative rejected:** Author a fourth Communion Tier 3 Technique to match Archive's non-magic
count. Rejected — authoring new Technique content is outside this cycle's Non-goals (mechanical
correctness and canon-consistency fixes, not new content).

**Ruling: accepted as-is.** The asymmetry is real at the *non-magic* pick count, but both trees
offer the same Tier 3 pick count *overall* once the shared magic-extension Techniques are counted
— a character in either branch who wants a third Technique has exactly as many Tier 3 doors open.
No fix needed to reach parity; the trees were never meant to mirror each other pick-for-pick
outside that shared pair.

### rul-L5 — No pre-built Background grants Survival, accepted as-is

**Finding:** Survival (Mind) is one of the 15 skills but no pre-built Background (II.5) grants it
as a Starting or Secondary Skill.

**Alternative rejected:** Change an existing pre-built Background's skill grant to Survival.
Rejected — this is a content change with real knock-on cost: it would touch the Background's PHB
entry, `facet.yaml`, any test asserting that Background's current grant, and the pre-generated
Quick Start characters that reference it. A one-line "fix" is not actually one line once every
consumer is accounted for, and the Non-goal boundary (no content changes this cycle) applies here
too.

**Ruling: accepted as-is.** The custom Background path (II.5:83 — five steps, choose any skill
from your Primary Facet) already covers a character who wants Survival from the start. No pre-built
Background is required to reach it.

## Completeness Audit Remediation — Wave 4 (2026-07-31)

### sync-L5 — `second_domain` / `second_domain_mind` id asymmetry, accepted as-is

**Finding:** The Soul Communion Tier 3 "Second Domain" Technique uses id `second_domain`, while
the Mind Archive Tier 3 equivalent uses id `second_domain_mind` — an inconsistent naming scheme
(one is bare, the other is facet-suffixed) for what is otherwise the same Technique concept.

**Alternative rejected:** Rename `second_domain` → `second_domain_soul` (or `second_domain_mind`
→ `second_domain`) for symmetry. Rejected per the task's own instruction: both ids are directly
referenced by id string in `tests/test_ascendant_domain.py` and `tests/test_character.py` — over
15 call sites between them (`select_technique("second_domain", ...)`,
`select_technique("second_domain_mind", ...)`, plus assertions on `char.techniques`). A rename
is not a one-line id swap; it is a mechanical find-and-replace across two test files with no
behavioral upside, since Technique ids are looked up per-branch and never collide today.

**Ruling: accepted as-is.** The asymmetric naming is cosmetic, not functional — both Techniques
resolve correctly within their own Facet tree. No fix needed this cycle.

---

### B4 — Technique difficulty composes; the app applies mechanically-scoped steps automatically *(Brain ruling on the style-audit escalation, 2026-08-02; user ruling on the UX question, same day)*

**Source:** `docs/BRIEF_technique_difficulty.md`, escalated from `docs/LOG_style_audit.md`
after the `Normal:` pass found three baselines that did not exist.

**Decision — three rulings and one UX call:**

1. **Q1. Technique difficulty steps compose with the MM's situational call**, in a
   fixed order: the MM declares the situational label per III.1, then any
   character-side "one step easier" effect applies to that label, then the
   four-rung ladder clamps. **Guardrail:** character-side steps never stack with
   each other — at most one per roll, whatever its source.
2. **Q2. The Second Domain penalty rides the grant route, not the domain count.**
   Ascendant Domain's prismatic territory prices off the Broad table alone. The
   Second Domain penalty is one step harder *than normal for that domain*, not
   than the primary domain.
3. **Q3. *The Final Blow* is a licensed override, not a rider.** III.3's "riders
   never defeat" governs rider Conditions and stays verbatim. The removal works on
   any target including Bosses, and is implemented as a **defeat event** through
   the canonical path — never a raw `resolve_current` write (P11 invariant).
4. **UX. Mechanically-scoped Technique steps auto-apply.** Where the trigger is
   data the app already holds — *Weapon Mastery*'s weapon type, *Acclimated*'s
   hardship type, *Field of Mastery*'s field, *Steady Hand*'s Finesse rolls — the
   server applies the step without asking, and the roll banner shows both moves
   ("Hard (MM) → Standard (Weapon Mastery)"). Fiction-scoped Techniques remain a
   player toggle, because their trigger is a judgement call and no data the app
   holds can settle it. **Only *The Uncanny Angle* ships as a toggle.**
   *Pressure Point* was deferred entirely — it is party-wide scene state, not
   roll-time metadata, and needs a store the app does not have (DESIGN §2.5,
   `docs/TODO.md` T7). Five Techniques carry a step, not six.

   Two Techniques the book scopes to one skill — *Acclimated* ("Endurance rolls
   against your chosen hardship") and *Field of Mastery* ("Lore rolls that fall
   within your chosen field") — carry a `requires_skill` conjunct. Without it the
   engine implemented a wider rule than the printed one; caught in review, fixed
   before merge.

**Why:** the full argument is in the BRIEF. The load-bearing points:

- Q1 was **already ruled in print** and never stated as a rule: III.3:513's play
  example reads "Standard difficulty, but Weapon Mastery makes this one step
  easier, so Easy" — the Technique applied *after* the base was set. The ruling
  ratifies existing text rather than choosing against it. The non-stacking
  guardrail is the exact shape of two guardrails already in canon (III.3:175,
  III.3:410), so it costs no new concept.
- Q2 ratifies working, tested code (`character.py:406–410`, `engine.py:330–338`),
  which keeps the two grant routes apart *because the routes cost differently*.
  The alternative prices a prismatic cantrip like the hardest acts in the game.
- Q3's alternative makes a once-per-session Tier 3 capstone do nothing a
  successful Strike does not already do.
- Auto-apply is the bookkeeping-absorption pillar doing its job. A step the app
  can derive from `technique_choices` is a step no human should be asked to
  remember mid-exchange, and the banner keeps it visible rather than silent.

**Rejected:**

- *Q1, inside the budget* — makes Tier 1 signatures evaporate whenever the MM
  applies any hardship, so a Technique's value would depend on the difficulty call.
- *Q1, free composition* — arithmetic at the table, and it compounds with every
  Facet shipped. The guardrail caps total drift at one rung forever.
- *Q3, Boss carve-out* — requires the MM to consult a hidden number and announce a
  diminished result at the most cinematic beat in the game.
- *One-tap confirm for every step* — rejected by the user in favour of auto-apply.
  The confirm survives only where the trigger is genuinely fictional.

**Latent defect fixed in the same ruling:** *Second Domain* reads "one difficulty
step harder **than your primary domain**." Read literally, a Focused-primary
caster's second standard domain prices at Focused-plus-one — which *is* the
standard table, silently deleting the penalty. Five surfaces re-anchor to "harder
than normal for that domain": II.4b, II.4c, `facet.yaml` ×2 roll-texts, MM5.

**Corpus:** intact for all three. `standard_party()` carries no Techniques
(`combat_sim.py:973–981`), so Series 7 and 9 stand as published. MM1 gains one
advisory sentence; no re-run gated.

**Status:** ✅ Resolved by Brain, UX resolved by the user. Planner has produced
`docs/DESIGN_technique_difficulty.md` and `docs/TASKS_technique_difficulty.md`.
Return to Worker at TD-1.

---

### B5 — The Strike's skill is a default, not a restriction *(ratified 2026-08-03, backfilled)*

**Decision:** III.3 names **Combat** for melee and unarmed Strikes and **Finesse**
for ranged ones as *defaults*, not restrictions. Where the fiction supports it, a
player may Strike with the skill that describes what they are doing, and where two
pairings both fit, the player chooses. The MM may name a different attribute where
the fiction clearly supports one.

**Why:** the engine has always accepted any attribute/skill pairing the client
sends (`_handle_strike`). The book said the skill *is* Combat or Finesse, which
read as a restriction the engine does not enforce — and which made a
Finesse-based unarmed character, exactly the monk-adjacent build Zulnut is,
unbuildable by the book while being buildable in the app.

Found by an agentic playtest on 2026-07-31
(`playtest/08_npc_variance/subagent_session/report.md`, finding F1) when a
monk-adjacent PC struck with Dexterity + Finesse, the engine allowed it, and the
book forbade it.

**Status:** ✅ Landed with the style-audit commit and pinned by **INV-8**
(`test_books_do_not_restrict_the_strike_pairing`), which fails if any book line
states the pairing without hedging.

**Backfilled.** This entry is written after the fact. The ruling was recorded in
the INV-8 test docstring and the playtest report but never in `DECISIONS.md`,
which is where a rules change belongs — a reviewer reading only the decision log
would have found a rules change with no ruling behind it. Recording the gap
rather than quietly closing it.

---

### B6 — The scene is a real boundary, and the engine gets one *(2026-08-04)*

**Decision:** add an MM-gated `scene_end` event. On it the engine resets every
character's armor downgrade budget and drops standing Final Blow offers.

*Scene-scoped Technique effects are named in the "Scope held deliberately narrow"
paragraph below and are **not** part of this decision — an earlier draft of this
sentence said they were, which contradicted the same entry three paragraphs
later. There is no scene-effect store yet; `docs/TODO.md` T7 still owns it.*

**Why — this started as T7 and turned up a live rules bug.** Three published rules
are scoped "per scene": armor's downgrade budget (III.3, IV.1), the *Once per
scene* frequency on fourteen Techniques, and *Pressure Point*'s party-wide step.
The engine had no scene boundary at all.

The consequence was not theoretical. `_handle_combat_start` initialises
`armor_downgrades_remaining` **only if it is `None`** — deliberately, so a second
fight inside one scene cannot top the budget back up. Nothing anywhere sets it
back to `None`. So the budget is initialised once per character, ever, and a rule
the PHB prints as refreshing every scene **never refreshes**. A character who
spends light armor's two charges in the first fight of a session plays the rest
of it in effectively no armor.

`tools/combat_sim.py:680` does reset the budget at the start of every simulated
fight, so the two implementations disagree in source.

**Corrected after review — the consequence claimed here was false.** An earlier
version of this entry said "the recipes in MM1 were calibrated against a party
whose armor refreshed; the app gave players one that never did", and escalated the
disagreement to "the exact divergence class that invalidated a research corpus".
Neither holds. **Every PC definition in `combat_sim.py` is `armor="none"`** —
`mordai_def`, `zahna_def`, `zulnut_def`, `drew_def`, all three `advanced_*` defs,
and `_g3_pc_def` — and `armor_budget()` returns 0 for anything that is not light
or heavy. Line 680 assigns 0 to a field already 0. **It has been a no-op in every
simulation ever run**, so no recorded number in `research/simulation_log.md` moves
in either direction.

The honest statement is close to the reverse: MM1's recipes have **no armored-PC
data behind them at all**, because the instrument that produced them has never
modelled an armored PC. The Recipe Table's repeated "fresh party" hedge is doing
more work than it looks like.

The residual divergence is real but declared: the app now resets per *scene*, the
simulator per *fight*, and `combat_sim.py:136-138` documents the
one-encounter-is-one-scene simplification in source. It becomes a live problem the
first time a simulated PC wears armor — recorded in `docs/TODO.md`.

**Bounding the bug's reach, also from review:** `Character.armor` is written in
exactly one place (`from_fof`) and set by no REST route, no WebSocket event, and
no UI control. A character created through the app has `armor = None` forever, so
only an uploaded `.fof` can produce an armored PC today. The bug is real and the
fix is right; the population currently able to hit it is small.

**Rejected:** resetting armor at `combat_start`. That is what the code used to do
and the `is None` guard was added on purpose — two fights in one scene must not
each hand out a fresh budget, because the budget is what makes armor a decision
rather than a number. The bug was never that the guard existed; it was that
nothing ever cleared the flag the guard reads.

**Rejected:** inferring scene end from `combat_end`. A scene is not a fight —
III.3's own armor text says a second fight can happen inside one scene, and plenty
of scenes contain no combat at all. Tying the two would re-introduce the bug the
`is None` guard prevents.

**Scope held deliberately narrow.** *Once per scene* Technique frequency stays
MM-tracked. Most such Techniques have no engine invocation path — they are
narrated, not clicked — so enforcing a counter would police the few that happen to
be wired and ignore the rest. The boundary now exists for whenever that changes.

**Status:** ✅ Decided and implemented. Closes the armor bug; unblocks
`docs/TODO.md` T7.

---

### B7 — A Technique's difficulty step applies on every roll the MM prices *(2026-08-04, resolves T13)*

**Decision:** `apply_character_difficulty_step` is called from every handler that
resolves a roll against an MM-declared difficulty label — Strike, generic roll,
reaction, **Support, Maneuver, and contested rolls**. Magic stays excluded.

**Why:** the printed text says *rolls*. *Weapon Mastery* eases "Rolls using your
chosen weapon type", not Strikes. Under the old three-call-site implementation
Mordai Struck with his sword at Standard and got Easy, then Maneuvered with the
same sword in the same exchange and stayed Standard — same Technique, same weapon,
two labels, and nothing on screen explaining the difference.

**Rejected: narrowing the printed text to "Strikes".** That is a rules change made
to accommodate an implementation gap, and it would quietly weaken a Tier 1
Technique that four other Techniques' scoping already depends on being read
plainly. Fixing the code is cheaper than editing the book, `facet.yaml`, and two
quick references to describe something smaller than what was designed.

**Magic remains excluded**, and this is not an oversight: a magical working's
difficulty comes from the Domain-Type × Scope table (II.3), not from a label the
MM declares. There is no MM call for a character-side step to compose *with*. If a
Technique is ever printed that eases magic, it needs its own rule, not this one.

**The guardrail is unchanged and is what makes widening safe:** at most one
character-side step per roll, whatever the source. Widening the call sites cannot
compound, because the cap is enforced inside the shared function rather than at
each call site.

**Status:** ✅ Decided and implemented. Closes `docs/TODO.md` T13.

---

### B8 — *Weapon Mastery* stays melee-shaped; ranged specialists are served by *Steady Hand* *(2026-08-04, resolves T8)*

**Decision:** no fifth option is added to *Weapon Mastery*. Its four choices
(blades, blunt, polearms, unarmed) stand.

**Why:** the apparent gap dissolves on inspection. *Weapon Mastery* is a **Might**
Technique, and Might is the Strength branch. Ranged weapons are Dexterity (IV.1),
ranged Strikes default to **Finesse** (III.3), and Finesse is the **Grace** branch
— which prints its own step-easier Tier 1 Technique, *Steady Hand*, triggering on
exactly that skill.

So an archer is not short a Technique. They take the Dexterity branch's step, in
the Dexterity branch, for the Dexterity weapon. Adding "bows" to a Strength
Technique would let a ranged specialist take their step from the branch their
build does not use, and would make Might the only branch easing every weapon in
the game.

**Rejected:** adding the option anyway "for completeness". Completeness across a
list is not a design goal; the branch structure is. The plumbing added in the B4
cycle will carry a fifth `weapon_type` the day the setting's author wants one, so
this stays a one-line change if the reading above is ever overruled.

**Consequence, enlarged after review.** The first attempt added only a pointer
sentence to II.4a — and review showed the premise did not hold *in the book*.
*Steady Hand*'s trigger is `skill_id == finesse`, so in the engine it does ease a
ranged Strike; but its printed text read "precision work under pressure (picking
locks, threading a needle, disabling a mechanism mid-crisis)", which covers no
such thing. A player reading the entry got "no" while the engine said "yes", and
the pointer sentence asserted the engine's answer without changing the entry.

So the entry was widened to say what it does — **Finesse rolls** are eased, with
the old examples kept as illustration — in II.4a and `facet.yaml` in the same
commit. That is a rules change, small and in the direction the engine already
went, and B8 depends on it: without it, T8 would have been closed on a premise
true only in code.

**Status:** ✅ Decided. Closes `docs/TODO.md` T8.

---

### B9 — The Bestiary is permanently setting-agnostic *(2026-08-04, resolves T6)*

**Decision:** no creature in the Bestiary is placed in Shattered Origin, now or
later. The book stays portable by design, and the **Adaptation** line on each
family entry is the mechanism by which an MM seats one in any setting — including
this project's own.

**Why:** the Bestiary is a *core* module, shipped alongside the PHB and MM Manual,
not a setting Facet. Its value is that any table can use it. Placing the creatures
would convert a core book into setting canon, oblige every future entry to
justify itself against Shattered Origin's history, and hand the project a
compatibility burden for no play benefit — an MM who wants chalk hounds on the
roads of Svara can put them there in one sentence today.

It also keeps the copyright and canon postures clean: every creature is original
to the project *and* owned by no setting, so nothing in the book can contradict
canon the author has not written yet.

**The one exception stands and is not a precedent:** the Archive Guardian was
already canon before the Bestiary existed, and appears as the Latchmen's Boss
expression because that is what it is.

**Status:** ✅ Decided. Closes `docs/TODO.md` T6. If the author later wants a
creature seated in Shattered Origin, that belongs in the Shattered Origin setting
Facet, which can name and adapt anything here without the Bestiary changing.

---

## Fun & Ease-of-Play Fixes — WS-3 (2026-08-08)

### D6 — The TR budget and action-economy multiplier tables are cut (K-5)

**Decision:** MM1's Encounter Budget section — Table MM1-5 (TR budget, Party
Strength × 1/2/3/4) and Table MM1-6 (action-economy multipliers ×0.75/×1.0/
×1.25/×1.5) — and MM5's compression of both are removed from the books. TR
itself, the TR minimums, the Recipe Table, and the actor-count rule stay.

**Why:** the budget was proven structurally non-predictive by simulation
(`research/simulation_log.md` Series 9): difficulty is gated by the **actor
count of Named/Boss enemies**, not by summed TR. Three TR-8 Named enemies
(24 total TR, "well above Deadly" by budget) are a ~96% party win; the same
roster becomes Standard only once a Mook is added. No set of multipliers can
reproduce the actor-count-gated curve — the earlier "~95/75/50/25%" win-rate
presentation was already withdrawn once, and the tables survived only behind
40 lines of caveats telling the reader not to use them. Tables outlive prose:
a table on the page gets used, whatever the paragraph above it says. The
Recipe Table already does the budget's job with measured numbers.

**Historical record (so the numbers are not lost):**

The cut budget: Skirmish = PS × 1, Standard = PS × 2, Hard = PS × 3,
Deadly = PS × 4, where Party Strength = sum of participating characters'
`career_advances`. The cut action-economy adjustment: single enemy × 0.75,
2–3 enemies × 1.0, 4–6 enemies × 1.25 (Mook-only swarms × 1.1),
7+ enemies × 1.5. Both were rough ordering aids for simple/solo rosters and
explicitly non-predictive for 3+ Named/Boss rosters and Mook swarms.

**Citation:** Series 9 (`research/simulation_log.md`) — Part C measured the
actor-count ladder; Part D re-pinned the recipe rosters after the A14 enemy-
Parry correction (Standard 3×Named+1 Mook 76.0%, Hard +2 Mooks 47.5%, Deadly
+3 Mooks 20.0% / 4×Named+1 Mook 20.0%, seed 1, n=200).

**Status:** ✅ Decided (DESIGN_fun_ease_fixes.md D6). Implemented by T3.6.

## Fun & Ease-of-Play Fixes — design decisions D1–D14 (2026-08-09)

Recorded from `docs/DESIGN_fun_ease_fixes.md` §8 on pipeline completion (Brain
tier; findings and evidence in `docs/RESEARCH_fun_ease_review.md`).

| # | Decision | Chosen over | Rationale |
|---|---|---|---|
| D1 | Sparks reset to 3 each session | carry-over / floor | Anti-hoarding lever; playtest-confirmed hoarding; unspent = wasted drives engagement |
| D2 | One-step cap unified across Techniques + Specialties + future sources | separate caps | Future-proofs the ladder; kills the read-carefully advantage |
| D3 | 7–9 = narration sequencing, no decline-offer | PbtA-style offer | 7–9 fires on ~46% of rolls; a decision point on the most common outcome taxes pace; "never a dead end" already guarantees motion. Revisit on playtest evidence |
| D4 | Rider menu vs enemies → single "Open" tag | keep menu + honesty note | 4 of 5 options mechanically null vs non-rolling enemies; fiction keeps variety at zero rules cost |
| D5 | Withdrawn fixed via uncontested-exchange escalation | recovery nerf / pressure conditionals | Scene rule, applied once by the MM, no per-character bookkeeping; converts the loop into a tempo trade |
| D6 | TR budget + multiplier tables cut to DECISIONS.md | keep with caveats | Proven structurally non-predictive; tables outlive prose; the Recipe Table already does the job |
| D7 | Casting adds the tradition's skill (Spirit→Attune, Knowledge→Lore) | attribute-only | Gives mages the fighter's +0→+4 arc; research names attribute-only's failure explicitly; rehabilitates the Prismatic ladder and Second Domain without touching tables. Wording stays attribute-keyed — no tradition proper nouns in the core PHB |
| D8 | Prismatic ladder numbers unchanged; ceiling sentence rewritten as reach-only | soften to Hard/Hard/VH | Skills-apply restores growth; identity kept; the "Sparks don't work here" misread killed |
| D9 | Second Domain penalty expires at next Facet level | permanent + label | Arc beats tax; permanent difficulty taxes on defining traits are the documented feel-bad shape |
| D10 | Bank ≤2 points + 1 training mark to an unused Primary-Facet skill | forfeit as-is | The banked-pool abuse cannot occur at 4/session; the forfeit's only output was its own example's feel-bad |
| D11 | Never Surprised → warning beat | absolute at a higher tier | Preserves the fantasy at full strength; returns a scene genre to the MM |
| D12 | Enemy blind posture reveal dropped; conduct triggers instead | keep ceremony | A ritual that never surprises is pure overhead; rule-driven stances are cheaper and more readable |
| D13 | "Endurance Pool" print qualifier, no identifier rename | full rename | A full rename churns code/data/YAML for the same table clarity; revisit on playtest evidence |
| D14 | Prismatic is the player-facing term | Broad | The evocative word wins the player-facing slot; Broad survives in one definitional II.3 sentence naming the data type key |

### D15 — The traditions get their setting names: Invocation and Thaumaturgy *(owner ruling, 2026-08-09)*

**Decision:** The two magical traditions of Shattered Origin are named at the
setting layer: **Invocation** is the intuitive tradition (Spirit, Soul-aligned,
casting adds Attune) and **Thaumaturgy** is the scholarly tradition (Knowledge,
Mind-aligned, casting adds Lore). These replace the displaced working names
Channeling and Resonance — "Resonance" is now a Soul *domain* and cannot be
reused as a tradition name.

**Scope:** D7 stands — the core PHB keeps its attribute-keyed wording and
introduces no tradition proper nouns. Invocation and Thaumaturgy live in the
setting layer (the Shattered Origin setting Facet, when written) and in
project-level descriptions.

**There is no third tradition** *(correction, 2026-08-09)*. This entry
originally closed by calling the Body tradition's name "the one open naming
question." That was wrong, and it inherited the error from a stale
open-questions list carrying a shortlist (Wildcraft / The Root / Bloodcraft /
The Waking) for a tradition the ruleset does not have. Verified: the Facet of
the Body has no domains, no domain-granting Technique, and no magic-granting
Background, and `magic.traditions` holds exactly the two entries above. A Body
character who wants magic cross-trains into the Mind or Soul Tier 1 Technique
at the standard cross-Facet cost (II.3, *Acquiring a Domain*). The question is
void, not open.

**Status:** ✅ Decided. Recorded in `research/magic_system_analysis.md` §6
naming note; README project description updated.

---

### D16 — A Facet is a category of archetypes, not an archetype: the primary Facet must not be exhaustible *(owner ruling, 2026-08-09)*

**Decision:** "Everyone masters their primary Facet" is wrong and is retired as a
design goal. Skill advancement must carry opportunity cost inside a single Facet,
so that two characters sharing a Facet end a campaign with different sheets.

**The argument (owner):** *"A lot of different classes fall under each Facet — a
ranger shouldn't be as good at hand-to-hand as a barbarian."* A Facet is a
*category* of archetypes, not an archetype. Body contains the brawler, the scout,
the duellist, the acrobat. Under the rules as written, every one of them arrives at
the identical sheet — Athletics, Combat, Stealth, Finesse and Endurance all at
Master — in roughly eleven sessions. The Facet therefore cannot express the
difference between the archetypes it contains, which is the one job a broad
category most needs to do.

**This is an identity problem before it is a pacing problem.** The measured rate
(one Facet level per 3.75 sessions; full primary mastery at ~11.25) is defensible
against the field — comparable to Savage Worlds' 20 Advances or Apocalypse World's
~12 improvements. What is *not* defensible is the shape: Facets is the only system
surveyed whose advancement track terminates in total completion. Call of Cthulhu 7e
asymptotes (improve only on a d100 roll *over* the current skill value), Apocalypse
World and Savage Worlds offer menus wider than the available picks, D&D 5e forks
exclusively. Evidence and sources: `docs/RESEARCH_advancement_benchmark.md`.

**Supersedes:** `DESIGN_v0.3_ruleset_revision.md` §6.2, which set
`facet_level_threshold: 5` specifically so all three Facet levels would fit inside
the 15-advance ceiling. That choice optimised for the Facet levels landing tidily
and did not weigh intra-Facet differentiation. The coincidence of "Facet level 3"
and "every skill at Master" was deliberate; it is now the defect.

**Known insufficient:** an escalating mark cost per rank tier *alone*. It delays
completion to roughly twenty sessions but the track still completes, so a long
campaign reconverges the ranger and the barbarian. Delivering this ruling needs a
genuine ceiling, with a cost curve underneath it rather than instead of it.

**Explicitly out of scope:** the Technique layer. Three picks from a tree of 18–20,
branch-gated so that reaching Tier 3 costs all three picks in one branch, is the
only genuine exclusive choice the game has today and is preserved intact.

**Also on the table, same root cause:** the cross-training incentive runs backwards
(`RESEARCH_advancement_benchmark.md` §4). A fourth Technique *from your own tree*
requires Facet level 4, which only cross-training reaches — so breadth is the sole
source of further depth, the inverse of the 5e/PF2e convention where breadth costs
depth. Whether to fix this in the same change is handed to Brain.

**Status:** ✅ Decided (whether). Brain holds the *how* —
`docs/BRIEF_advancement_differentiation.md`.

### D16a — The first Technique arriving early is the intent, not a side effect *(owner ruling, 2026-08-11)*

**Decision:** Facet level 1 landing sooner under D16 — a floor of 2.25 sessions
against v0.3's 3.75 — is accepted and intended. *"Facet lvl 1 makes sense to be
faster."*

**Why it was an open question.** D16 was adopted to answer "this seems way too
rapid," and level 1 is the one threshold that moved in the *faster* direction.
Everything else slowed: level 2 from 7.5 to 5 sessions of cheap advances but
then a longer climb, and level 3 from 11.25 to 9.5 (8.75 with a Background) at
the floor, with the realistic window running to 14. The escalating 3/5/8 curve
front-loads the cheap ranks and back-loads the expensive ones, so the opening
accelerates and the endgame lengthens.

**Why the acceleration is worth keeping.** The three advances that buy level 1
cost 3 marks each — they are reachable before a new player has finished working
out what their character is for, and the Technique is what turns the sheet from
arithmetic into a person. The pacing complaint that produced D16 was never about
the first Technique; it was about every character ending identical. The caps fix
that, and they fix it in the back half of the track where Expert and Master are
decided.

**Recorded in the books** so a future MM does not read it as a defect and slow it
down: MM3, *Through the Mirror — the first Technique is supposed to arrive
early*, which also names the correct lever for a longer campaign (stretch the
middle, not the opening).

**Status:** ✅ Decided. Still open from D16: the §4 cross-training inversion
(deferred with a playtest revisit trigger) and veteran pacing under the 2 SP
cross-Facet cost.


## Oraga Night as Starter Module, Lineages, Val'loh (2026-09-08)

Recorded from the Brain fun audit (`docs/RESEARCH_fun_audit_2026-09.md`) and the same-day scoping session. Briefs: `BRIEF_oraga_starter_module.md` (umbrella), `BRIEF_lineage.md`, `BRIEF_valloh_facet.md`, `BRIEF_oraga_rewrite.md`.

### D17 — Magic has no daily limit; it is balanced by per-roll cost, not by counting *(owner ruling, 2026-09-08)*

**Decision:** "Remove the spell complexity entirely; let magic users use magic freely, as is written." No spell slots, no uses per day, no mana, and no setting-level tempo rule for Val'loh's spellforms. The core's II.3 stands unchanged and every setting Facet inherits it.

**Why it holds against the field.** Games that count spells (D&D, 13th Age, Savage Worlds) need the count because a cast spell there is a guaranteed effect. Here nothing is guaranteed: scope sets difficulty (Focused: Easy/Standard/Hard; Standard and Prismatic worse), the 7–9 band costs something on roughly half of all castings and the 6− templates hurt, active opposition floors combat magic at Standard, a magical Strike depletes 2/1 Resolve exactly as steel does, pre-Technique casting is Minor only, and a Background caster spends their first Technique pick formalizing. Free-use magic balanced by consequence is the choice Fate, Forged in the Dark, and Ars Magica's spontaneous casting make; their communities do not report caster supremacy.

**Numbers at +2:** a fighter's Standard Strike is 42/42/17 (full/partial/fail); a Focused caster's Minor at Easy is 58/33/8; any caster in combat is 42/42/17. Casters do *small* things more reliably than fighters hit and do not hit better.

**Where the gap is:** versatility outside combat, not power. If a human playtest shows casters holding more spotlight than martials, the fix is on the martial side (audit R3 Strike riders, R5 Body signatures), never a limit on magic. MM2's adjudication guidance (name the 7–9 cost; judge scope honestly) is load-bearing and goes on every scene card.

**Status:** ⛔ **Superseded by D23** (owner, 2026-09-18). Kept for its reasoning, which D23 answers rather than discards: D17's own "where the gap is" paragraph named the problem D23 fixes.

### D18 — Lineage is a core creation step; a lineage Gift is a domain that formalizes free at the first Facet level *(owner rulings, 2026-09-08)*

**Decision:** Lineage becomes step 3 of seven (II.5; Backgrounds → II.6, Skills → II.7, renumbered). The core ships Human only. A gifted lineage's Gift is a domain (intuitive, Focused, Minor until formalized) that replaces the Background's secondary skill; one domain at creation from Lineage or Background, never both. **A lineage Gift formalizes at the character's first Facet level in any Facet and spends no Technique pick** ("blood is not study"). The tribes of Val'loh are human and are the first non-default lineages. Detail: `BRIEF_lineage.md`.

**Shipped (2026-09-09).** II.5 written; Backgrounds → II.6 and Skills → II.7; `lineages` merged by id with `LineageDefinition`; `lineage` / `gifted` / `domain_source` on the character, defaulted so every pre-existing `.fof` loads and round-trips unchanged; the one-domain rule enforced at creation; `_formalize_lineage_gift` fires on the first Facet level and records no pick; INV-16. The builder's picker hides itself when the ruleset holds only Human. `LOG_lineage.md` carries the renumber post-mortem — a `Chapter II.6`-shaped sweep silently repointed the Glossary's *Rank* entry from Skills to Backgrounds, and **no invariant in this repo can catch a reference that resolves to the wrong existing chapter.**

**Status:** ✅ Decided and shipped.

### D19 — Oraga Night scoping rulings *(owner, 2026-09-08)*

| Ruling | Decision |
|---|---|
| Val'loh has domains | Yes. "No domains / gifts are flair / nobody casts in a crisis" (prior model) retired. ~~Gifts are custom Focused domains~~ — **superseded by D24: a gift is the player's choice of an existing domain.** Spellforms are the scholarly tradition as written; crystal charges are one-use items. |
| The Bought hold the gate | Yes. The Bestiary's contract company, hired through an intermediary, set the diversion fires and hold the gatehouse from first bell to last, with a Second Clause about a woman in Thenya wool. New canon. |
| "Old coin" | Kept as a deliberate red herring pointing at Vell; the aftermath can untangle it, never confirm it. |
| The prelude | Cut. The module opens on the approach and the line, Movement I. |
| One world | Val'loh is a continent of Shattered Origin's world. No rename of the PHB example character: the Gambit's Zahna is never named player-side. |
| Written-word ban | Canon, with both carve-outs (formal invitations; private slates). |
| Krenn and Tyndi | In Facet data, MM-only, never player-facing in 3164. |
| Sequence | Audit R2/R3 are simmed and settled (`BRIEF_fun_second_act.md`) before the module's fights are tuned. |

**Status:** ✅ Decided.

### D20 — Open expires; a 10+ Strike chooses a rider; Cover was cut at the gate *(simulated and settled, 2026-09-08)*

**Source:** `docs/BRIEF_fun_second_act.md`, from the fun audit's §9 R2/R3/R7.
**Evidence:** `research/simulation_log.md` Series 12 Parts A, B, C.
**Problem:** every Named and Boss fight had one shape. The first 10+ hung Open on the enemy, Open came off only when the enemy forfeited its one attack to clear it, so in practice it never came off, and every later Strike from anyone was Easy. A solo Boss had a median of **two** exchanges, and its Resolve-2 phase fired in the exchange the fight ended in three runs out of four — a second act nobody played against.

**R2 — Open clears at the end of the exchange. ADOPTED.**
`combat.enemy_durability.open_clears: end_of_exchange`. Open expires with the Tier 1 Conditions; nothing is spent to end it; and an Open enemy **still acts**. Open becomes a window to crowd into rather than a switch that stays flipped.
Solo Guardian median 2 → **3**, mean 2.68, win rate still 100%, Sparks 5.87, party Endurance drawn further down. Every recipe row moved down and every one held its band within the acceptance's ±5pp: Standard 73.0–78.0%, Hard 38.0–45.0% (now at its floor rather than its middle), Deadly 17.5–26.5%.

> **The prescribed repair was tried and rejected.** The acceptance said to retune Named/Boss Resolve by −1 before touching anything else. At Resolve 2 a Named NPC dies to a single full-success Strike, so it stops having a second exchange at all, and every row overshot on the high side (Standard 88.5–97.0%, Hard 61.5–73.0%). **The Named tier has no −1 step** — MM1's 3–4 authoring band has no interior. Worth remembering the next time an acceptance assumes a one-point Resolve dial: a Boss at 8 has that room, a Named does not.

**R3 — a 10+ Strike chooses one rider. ADOPTED WITH TWO.**
`strike_riders: [open, position]`. A full success depletes 2 Resolve **and** chooses: **Open** (Easy to Strike for everyone until the end of the exchange) or **Position** (the next roll against the target is Easy, this exchange or next). Both are Easy tags and do not stack; neither defeats; the choice is made after the roll, which is the first post-roll decision in combat that is not "pay or don't". Against a Mook a 10+ removes it and no rider applies. PvP is unchanged.

**Cover was cut.** The drafted third rider — a named ally's next reaction is free — undid R2. Waiving reaction Endurance keeps the party's pool high, which drives postures aggressive, which took the solo-Boss fight from a median 3 exchanges back to **2** and dropped phase-lands-before-the-final-exchange from 51–58.5% to **19–23%**. It was not too strong or too weak; it was a length-shortener wearing a defensive rider's clothes. The `free_reaction_ally` effect stays implemented and tested so a setting Facet or a future Technique can offer it deliberately, and the core ruleset refuses it.

> **A note on the acceptance itself.** Cover's gate was "mean PCs-Broken in the Hard row". That metric turned out to be blind: in any multi-enemy encounter the party always has a target that is not yet Open, so the menu collapses to Open and no other rider ever fires. **The riders are a Named/Boss-fight mechanic**, and a gate on a multi-enemy row cannot see them. The cut was made on the solo-Boss numbers instead. Future acceptances for rider-shaped mechanics should measure where the mechanic actually operates.

**R7 — the Archive Guardian re-authored.** Its Reduced Mode used to read "once Open, it stays Open", which under R2 is inert — the simulator returned numbers identical to the decimal with the flag on and off. Re-authored to MM1's *raise its danger* lever (blows land Tier 2 again; it fixes on whoever last opened it) and the threshold moved **2 → 4**, so the phase lands before the final exchange in **99–100%** of runs instead of 20–27%, at no cost in length or win rate. The Guardian now also changes stance once, on a stated conduct trigger: Measured until it is first left Open, Aggressive thereafter. Its III.3 vignette was rewritten to show all of it — the stance change, the enemy acting while Open, both riders being chosen for different reasons, Open expiring unused, a telegraphed Technique that makes Intercept matter, the phase landing mid-fight, and (per the style guide) a 7–9 and a 6− alongside the good rolls.

**Swept and clean:** no other Bestiary Boss (`bought_captain`, `glassback_bull`, `the_unfinished`) had a phase or Technique that assumed persistent Open. Two Named stance triggers that said "once left Open" were tightened to name the exchange.

**Status:** ✅ Decided by simulation. Shipped in `facets/base/facet.yaml`, `app/game/combat.py`, `app/api/websocket.py`, the app, III.3, III.1, MM1, MM5, Quick Start, II.4a, and the Glossary, in one change. `BRIEF_oraga_rewrite.md` §11 tunes S2/S3 against these rules.

### D21 — A setting Facet is additive by construction, and the schema now enforces it *(2026-09-09)*

**Source:** building `software/facets/valloh/facet.yaml`, the game's first setting Facet.

**The bug.** `magic` was a **singleton** section, replaced wholesale by the last module to declare it. The Val'loh Facet as briefed — "the merge appends them to the base list" — would instead have *deleted* the core's twenty-one domains, both traditions, and every domain type the moment it loaded. Nothing would have failed: the ruleset would simply have come back empty of magic, and INV-7 would have compared an empty catalog against the appendix and had nothing to say.

**The fix.** `magic` mixes two kinds of thing, and the merge now treats them as the spec's own vocabulary already distinguishes. `soul_domains` and `mind_domains` are **collections** keyed by id, exactly like `skills`. Everything else — traditions, domain types, the pre-Technique cap, the Spark rules — stays **singleton**. The rules half merges field-by-field on `model_fields_set`, because a setting that lists domains and says nothing about traditions is not asking for traditions to be blank.

**Generalisable, and worth checking before the next setting Facet.** Any schema section that mixes rules with catalogs has this latent. `combat` is the next candidate: it holds `conditions` and `strike_riders` (catalogs) beside `endurance` and `enemy_durability` (rules). Nothing needs it today because no Facet writes into `combat`, and INV-17 forbids Val'loh from doing so — fix it the first time one wants to.

**And the promise is now testable.** A setting Facet's counted-novelty line is a promise about how much a reader has to learn, and it is the first thing to rot. **INV-17** counts the lineages and gift domains claimed in `V0_Ten_Things.md` against the merged ruleset; siblings check that the Facet writes into no rules section, and that loading it leaves every core skill, Background, domain and rule identical. Adding a lineage without updating the pitch fails the suite, and so does the reverse.

**Status:** ✅ Decided and enforced.

### D22 — Key a Boss's second act to conduct when the fight is long, to Resolve when it is short *(2026-09-09)*

**Source:** `research/simulation_log.md` Series 12 Part B (the Archive Guardian) and Series 13 (the Bought captain).

**The pattern.** A phase keyed to a Resolve threshold fires when the arithmetic reaches it, which is reliably later than the author imagined.

- **Archive Guardian**, a three-exchange fight: phase at Resolve 2 of an effective 10 fired *in the exchange the fight ended* in three runs out of four. Fixable by raising the threshold to 4 — 99–100% of runs then see it land before the last exchange (D20/T15).
- **The Bought captain**, an eight-exchange fight: **no threshold works.** Even at 6 of an effective 7, under 1% of runs saw the phase by exchange 3, because the party needs six exchanges to grind him down. Re-authored as a stated conduct trigger — *his second exchange on the field, or the exchange after the party looks like winning* — which is MM1-legal, was already what the module's fiction said, and cannot arrive too late.

**The rule.** Short fight: a Resolve threshold is fine, set it near half the effective pool. Long fight: use a conduct trigger, because a threshold in a long fight is a phase the party reads about rather than plays against. **A second act nobody sees is not a second act.**

**Corollary, from the same two series:** free reactions are not defensive in this system. Three were measured — R3's Cover, the Guardian's old no-clear-Open Special, the Thenya Bond's reaction clause — and two were cut. Waiving a reaction cost preserves Endurance, high Endurance drives aggressive postures, and aggressive postures shorten fights. **Assume anything that waives a reaction cost is an offensive buff until a simulation says otherwise.**

**Status:** ✅ Decided.

### D24 — A gift is the player's choice of an existing domain *(owner ruling, 2026-09-18)*

**Decision:** "No need to map tribes to domains, let players choose." A gifted lineage carries one line saying how its gift **shows itself** in that people — *through grown crystal*, *as a prickle before danger* — and the **player chooses which domain it is**: any Soul or Mind domain in the core catalog that is not Prismatic. Gifts are always cast in the **intuitive** tradition (Spirit + Attune), whatever the chosen domain's own tradition, because blood is not study.

**What this reverses.** The ten custom Val'loh domains (Crystal, Warning, The Bond, Blade-bond, Stone-flesh, Dream, Wildspeech, The Weave, Mindshare, Resonance of Stone), their thirty example intents, and the `lineage_gift` / `draft` domain flags are gone. The owner's reasoning: one domain per tribe counters the flexibility the magic system was built for — it turns ten peoples into ten fixed classes. D19's row "Gifts are custom Focused domains" is superseded; D18 stands otherwise.

**What remains a setting's option.** `gift_domains` survives as an optional restriction list. Empty is the default and the norm; a setting that genuinely wants a people narrower may name a short list, and it is data rather than a special case.

**Effect on Val'loh:** the counted-novelty line is now *ten Lineages and crystal charges; no new domains, no rule changes*, machine-checked (INV-17). Val'loh writes nothing into `magic` at all.

**Status:** ✅ Decided and shipped.

### D23 — Significant and Major magic is prepared for; Minor is free *(owner ruling, 2026-09-18 — supersedes D17)*

**Problem, in the owner's words:** "If players can use magic indiscriminately they can use it to fix anything. Let's find a way to limit its use without the complexity of preparing spells." D17 had already located it — *"the gap is versatility outside combat, not power"* — and chose to fix it on the martial side. The owner reopened it on the magic side.

**Decision — readied intents** (the owner's own idea, refined):

- Every intent has one of five broad **purposes**: Harm · Ward · Mend · Shape · Reveal.
- **Minor scope is free** and unlimited. Small magic is what makes a caster feel like one, and it is not what breaks a campaign.
- A caster whose magic has formalized **readies three intents** at the start of each session, spread across the purposes as they choose. A **Significant or Major** working spends one of its purpose. The domain and what the magic actually does are still chosen in the moment — only the *shape* was committed.
- Nothing readied for the purpose → the working costs **a Spark** instead, and that Spark buys nothing else.
- Readied intents return after a **full rest, which the MM calls**, or at the next session. They cannot be re-readied until then.
- A spent intent stays spent whatever the roll: the commitment is what is paid for.
- **Formalization is what grants them**, so pre-Technique casters are unaffected (Minor only, with the existing Spark push to Significant) and the Tier 1 Technique finally has a concrete payoff beyond scope.

**Alternatives weighed** (mechanics are not copyrightable; licences noted for quoting): a shrinking *usage die* (The Black Hack, OGL) — the runner-up, zero prep but a random budget; *Endurance as cost* (Cairn CC BY-SA 4.0, Blades stress CC BY 3.0) — rejected because Endurance has no out-of-combat refresh, so it limits fights and not the problem; *spells as charged items* (Knave, CC BY 4.0) — Val'loh's crystals already do this; *7–9 backlash menus* (Dungeon World, CC BY 3.0) — price each cast but do not cap them; *spell slots* (SRD 5.1, CC BY 4.0) — the complexity the owner ruled out.

**Why it holds.** The limit comes from guessing: a party that readied Harm and Ward and walks into a negotiation has no Reveal. That preserves every bit of the in-the-moment invention Domain + Intent + Scope was built for — the thing slots would have destroyed — while making "the caster fixes everything" cost a prediction.

**What it does not change.** Per-roll difficulty, the 7–9 costs, and the Series 11 casting curves are untouched; this limits how *many* large workings happen, not how well each one goes. No combat simulation was run, because the simulator models no casters — the effect is on session-level versatility, and **three is a design number to be tested at a human table**, not a simulated one.

**Data:** `magic.prepared_intents` in `facet.yaml` — purposes, capacity, free scopes and the off-purpose price are all data, and a setting may drop the section to restore the unlimited game.

**Status:** ✅ Decided and shipped.

---

### D25 — A magical Strike is a full form *(owner ruling, 2026-09-20)*

**Decision:** four answers, taken together.

1. **Meaningful power or finesse requires a full form.** Scope is assigned by
   what the working asks of the world, not by how impressive it looks. A Minor
   working is small and coarse — it lights, snuffs, marks, stings, dazzles,
   trips. The moment it needs real force or real precision it is **Significant**,
   and Significant spends a readied intent (D23).
2. **A Strike made with magic is therefore always a full form.** A blow aimed at
   putting someone down *is* meaningful power, by definition. A magical Strike
   declares domain, scope and purpose, and spends the intent. Free Minor magic
   still acts in a fight — as a **Maneuver** or **Support**, the actions that
   reshape a fight without ending anyone.
3. **Mooks are unchanged.** A Mook falls to one Strike, magical or not. The
   swordsman's Strike is free because a sword is what he brought; the caster's
   costs an intent. Magic is not the cheapest weapon at the table.
4. **Out of combat, Minor magic stays free and unlimited** — but when a string of
   small workings is adding up to one large result, *that result* is what is
   being cast, and the MM prices it accordingly.

**Why.** D23 priced magic by scope and stopped at the edge of combat. III.3 said
a magical Strike "resolves exactly like a physical one", and Minor is free, so a
formalized caster could attack every exchange, forever, for nothing, at parity
with the character who trained for it — and in the software the Strike path never
asked about scope or purpose at all. The limit existed in print and nowhere else.

**Alternatives rejected.** A numeric clamp on Minor workings (never more than 1
Resolve, never a rider) was the mechanically tidiest and was declined: it prices
the *outcome* where this game prices the *intent*, and it left a second set of
combat numbers to remember. Barring Minor magic from unwilling targets outright
was declined for taking the snuffed torch and the too-hot lock with it.

**The cost we accepted.** "Meaningful" and "finesse" are judgement words, and
every edge case lands on the MM mid-fight. Ruling 2 is what keeps that cost
bounded: the one case that would come up every exchange — *is this attack
Significant?* — is answered in advance, always, yes.

**Implementation note (2026-09-20, after review).** The first implementation
priced the working but left four ways around the price: a declared `spark_use`
was never charged, an unformalized caster reached Significant for nothing, the
Press and the Sparks were spent above four refusals that could still reject the
Strike, and leaving the flag off a Spirit + Attune roll — the pairing III.3
names in print as the magical attack — bought a full Strike for free. All are
closed, and each has a regression test. The scope rule also needed reconciling:
II.3's example box and MM5 both defined scope as "scale of change and duration,
**nothing else**", which the precision clause contradicts; both now read *scale,
duration and precision*.

**Not re-checked:** the encounter recipes and the Threat Rating budget were
calibrated by `tools/combat_sim.py`, which models no casters at all — so the
corpus is not invalidated by D25, but it cannot confirm the recipes still hold
now that a third of a party's offense is capped at three uses per session. Add
it to what the first human table is watching for.

**Status:** ✅ Decided; implemented and reviewed.

---

### D26 — No hit points, for now *(owner ruling, 2026-09-20)*

**Decision:** "HP can be scrapped for now." Characters keep **Conditions**;
enemies keep **Resolve**. The asymmetry stands.

**What was on the table.** Three options: keep Conditions as they are; give
characters a small Resolve pool as well, so both sides of the table share one
vocabulary and players get a progress bar; or replace Conditions with hit points
outright. The case for changing something was real — Conditions answer *what is
happening to me*, not *are we winning*, and the 2026-09-08 fun audit found combat
short but shallow. The case against is that Conditions are the fiction-first
layer (*Staggered* tells you what to narrate; 11 hit points tells you nothing),
that a third tracked number joins Endurance and Sparks, and that Resolve is the
durability term in the Threat Rating formula — so every enemy file, the encounter
recipes and the simulator's calibration move with it.

**Why now is the wrong time to decide it.** Nobody has played this game at a
human table (fun audit R1). Whether combat *feels* shallow is exactly the
question a simulation cannot answer and one session can. Reversing a pillar
first, and finding out second, is the expensive order.

**Revisit when:** a human table has played, and the report is either "we never
knew how the fight was going" or "Conditions carried it".

**Status:** ⏸️ Declined for now, not closed.

---

## Lean Facets v1.0 (2026-09-25)

The owner judged v0.3 "nearly as complicated [as d20] just to be different" and
opened a full overhaul toward early-D&D simplicity with MM-driven variety,
keeping the Facets as parents of classes (Morrowind-style, custom classes
allowed). BRIEF: `docs/BRIEF_lean_facets.md`; DESIGN: `docs/DESIGN_lean_facets.md`.
The owner's `/goal` of 2026-09-25 ("implement a first pass of this, with a pin on
the repo so we can revert if this fails to impress") adopts every BRIEF §9
recommendation for the first pass. **Revert pin: git tag `pre-lean-facets`.**
Everything below is first-pass status: decided for building, reversible by the pin.

### L1 — The overhaul proceeds on `feat/lean-facets`, pinned at `pre-lean-facets`
**Decision:** v0.3's mechanics are salvage, not canon. Canon (Shattered Origin,
the cast, Mordai's scar, the traditions, Val'loh, Oraga Night's story) is kept.

### L2 — Enemies roll their attacks in the open *(supersedes "NPCs never roll" for combat)*
**Decision:** The app rolls 2d6 + the foe's attack bonus; 10+ hard hit, 7–9 hit,
6− miss. Outside combat NPCs still never roll against players.
**Why:** familiarity to the target audience, table drama, foes that visibly try
and fail, variance spread off the player; the app removes the MM-load cost that
justified the old rule. Reasoning in BRIEF §4.6a; `research/dice_system_analysis.md`
§"NPCs Never Roll" is overridden for combat attacks only. No survey evidence
either way; A/B at the first human table.

### L3 — Hit points and damage dice *(supersedes D26, Resolve, Conditions-as-HP)*
**Decision:** HP is grit for everyone; weapons roll damage; armor subtracts. At
0 HP a Wound and a Hold On roll; the death choice is kept.
**Why:** DW2's round trip back to HP; Shadowdark; the fun evidence that HP,
damage dice and levels each serve a measured motive (RESEARCH_lean_fun_evidence §2).

### L4 — Three stats: Body, Mind, Soul *(supersedes nine Minor + three Major attributes)*

### L5 — Magic is paid in Fatigue that fills inventory slots *(supersedes D23, D17)*
**Why:** one attrition track shared with gear and Wounds; Whitehack's evidence
that HP/slot-cost casters are not stronger than others.

### L6 — Signature workings replace domain types; breadth is the Wider Domain talent *(supersedes Focused/Standard/Prismatic, Second Domain, Ascendant Domain)*

### L7 — Inventory slots unify gear, Wounds and Fatigue *(supersedes P4 armor budget, the Endurance Pool, Tier-1 Conditions)*

### L8 — Levels 1–10, called by the MM with session-end prompts *(supersedes skills, marks, skill points, Facet levels, D16 caps, Major Advancement, career advances)*
**Why:** players prefer MM-called levels ~3:1; use-based marks rewarded rolling
(Morrowind's known flaw) against III.1's "roll less".

### L9 — Facets own the numbers; classes own words, kit and picks; 12 presets *(supersedes Techniques and Backgrounds-as-build)*
**Presets:** Warrior, Scout, Guardian, Brawler · Thaumaturge, Investigator,
Physician, Tactician · Invoker, Speaker, Wanderer, Captain. Custom classes use the
same menus; off-Facet talents need a teacher found in play.

### L10 — Relics are usable by anyone and never make a character a caster; Body has no magic

### L11 — The Scars table is in (used by the death choice)

### L12 — Generator tables ship setting-neutral; no new Shattered Origin names

### L13 — Build on `feat/full-form-magic` (contains PR #30 and #31); `fix/engine-housekeeping` is abandoned

### L14 — A gifted lineage gives a gift knack and, optionally, Minor-only workings in one domain of the player's choice *(supersedes D18/D24 formalization mechanics; keeps D24's player choice)*

**Status (all L-rulings):** ✅ Adopted for the first pass; revisit after the first
human session (gate G0).

---

## Oraga Night 5e — official-module pass (Planner, 2026-09-30)

*Scope: `conversions/dnd5e/oraga_night/` only. Full rationale in `docs/DESIGN_oraga_5e_official.md` §3 and §6.*

- **O1 — SRD 5.2.1 casing module-wide.** Game terms in Title Case (Advantage, Hit Points, Short Rest, conditions, light and cover terms, action names including Utilize). Spells and items in italic Title Case. Coin as "GP". Evidence: SRD 5.2.1 term counts (e.g. Advantage 209:9, Hit Points 345:0, GP 396:1). Rejected: 2014 lowercase (FRONT-10), because the module declares 5.2.1 and its stat blocks are already 5.2.1.
- **O2 — The Attendant.** It becomes Focused on the FIXPLAN §5b trigger, and the card fires Idle. It vanishes for the rest of the Movement only, not until the Unmasking. S14's +2 counts only habits the table saw.
- **O3 — The Attendant after owner Q5.** It has three habits, shown in Movements I, II, IV and V. The Movement III "literal answer" sighting is cut, not replaced, because a replacement would be new canon. Owner confirmed on 2026-10-03 (Q22): no replacement.
- **O4 — Leashed return.** A dropped Uninvited returns where it dropped. The Hollow keeps "within 60 feet of the doors he holds".
- **O5 — Detain mercy.** The general rule defers to the Bought Blade's *To the Terms* (1 HP and Grappled).
- **O6 — The agendas move to Chapter II's DM-only half** (owner Q2 said to move them; the Planner chose the destination). Chapter III keeps a player-safe pointer to Handout 2.
- **O7 — The Seating Feud** defaults to Movement II, with Movement III as a fallback, and is over before the toast.
- **O8 — Book organization.** Regroup the README (Before the Night / The Night / Appendices) and don't renumber, pending owner Q3.
- **Owner rulings recorded the same day:** Q1 DM in the 5e edition only; Q2 move the agendas; Q5 remove the Attendant's truthful-answer habit; Q6 Agenda 4 ring-at-doors and a dinner built from Chapter VII only.
- **Owner rulings 2026-10-03:** Q21 approved (the redundancy cuts, done in T2.4); Q22 no replacement Attendant habit.
- **Phase 3a decisions (Worker, T3.4 and T3.3, 2026-10-03).** Numbered from O20 so that O9–O19 stay free for the other Phase 3 tasks (O9 is the Midnight Clock, T3.2).
  - **O20 — Damaris Kovaun is CR 1/2 (XP 100; PB +2)** (BESTIARY-4; DESIGN §6 set the number). Saves, DCs and skills are unchanged, because PB stays +2. *S8's budget does not move*: the Prelate is in the chapel, not in the fight, and S8's roster is four wardens (4 × 200 = 800 XP). BESTIARY-4's "3 × 200 + 100 = 700" assumed she was one of the four.
  - **O21 — Card S4's base roster is two Boranis Honor Guards** (BALL-16, 09 side), to match chapter IV's "two … arrive at once" and the Movement I gate's "two guards". Budget 900 XP (under Low); 2,700 XP once the four from *Call the House* arrive. Rewards 900 XP. The three-character and 3rd-level lines now read "two guards, as printed", since the card says the reinforcements are the fight. S10's "when the guard answers" bullet follows S4. *Unsimulated.*
  - **O22 — Budget labels are the arithmetic, and the play is a separate clause.** Vocabulary: *under Low*, *Low* (1,000–1,499), *between Low and Moderate*, *Moderate*, *High*, *beyond High* (or "nearly twice High"). Where simulation says a fight plays differently from its sum, the card says so after the label ("1,350 XP, between Low and Moderate … plays Moderate"). Relabelled: S1, S4, S7, S8, S9 (both sides), S12, S13, S14.
  - **O23 — Heat 4 per card.** S8 (dark) and S11 and S13 take SNAKES-1's wording. S12 keeps its fourth knife. **S10's line is new**: the half-bell clock starts with one segment filled (the first of the two options the old generic heat-4 rule offered).
  - **O24 — The Wept's *She Arrives*** lets her make one of her Multiattack's two attacks on arrival. It counts toward the Multiattack and is never a third attack (BESTIARY-2), so her *Nastier* dial ("three attacks a turn") is a real change again. `bestiary_check.py` asserts no more than 2 base attacks per turn.
- **Phase 3b decisions (Worker, T3.2 and T3.1, 2026-10-03).**
  - **O9 — The Midnight Clock default.** The Radiant reaches the garden stair **three beats after Raunu falls**. The DM can hold him back while the party is still in the east wing. If the table saves Raunu, count from the beat he would have fallen. *Checked against the sequence:* 05's default beats (dais, then east wing, then the Crossing, then the hall); the Crossing's "If the Wept finished on the dais, she arrives at the water's edge for the end of beat 3" and "The Hollow has already left the doors"; B12's trigger (guests arrive once the Hollow leaves the doors, the bells begin as the first guests reach the court, the party usually arrives once the Uninvited are gone); 08 Table VIII–1 (VI ends with the leash, VII is the gate and then the last bell) and Table VIII–2. With the Wept's default third turn, the Crossing runs at about beats 6–8. That is after the crowd reaches B12 and the bells begin, and before the gate is decided, which is the order the text implies. The block is in 05 *How to Run the Attack*. *Unsimulated.*
  - **O10 — Trampling** (NIGHT-21). Anyone a sleep-type spell leaves on the floor of a crush at the end of the round is trampled: a guest dies, and a character takes 5 (2d4) Bludgeoning damage. The value is the audit's proposal. *Unsimulated.*
  - **O11 — Adjusting the Attack** (NIGHT-5; DESIGN §6 set the values). The lines follow 09's four-line form. Three characters: the Wept arrives on her fourth turn, lump 20. Five characters: lump 40. Four at 3rd level: crossfire 3 (1d6) / 7 (2d6). Four at 5th level: lump 40 *and* crossfire 10 (3d6) / 21 (6d6). The 5th-level line carries both values so that "use one line only" still holds. Five characters at 5th level use the 5th-level line (09's rule, without the extra foe, because the attack has none to add). *Unsimulated.*
  - **O12 — Chapter IV pacing defaults** (BALL-9, -10, -26, the audit's numbers). Raunu summons four guests, at least one and by default two of them characters. An audience lasts about five questions or five minutes. He turns friendly on a true thing he didn't know, or on a guest who sits through the silence, and by default with the second summoned character. The orrery: a Scora reads it without a check; anyone else makes a DC 15 Intelligence check after 10 minutes, or needs no check after an hour. The Root's seam: a failed improvisation can be retried after 10 more minutes, and the study's slate always works. The ladder line in 04's *Social checks* now points to chapter I and no longer restates it (BALL-19's second option), because the ranged form "DC 13–15" is a bare-DC lint hit.
- **Phase 3c decisions (Worker, T3.5, 2026-10-03).**
  - **O13 — Callun's money DC is 20** (CAST-19, the audit's first option). Deceiving her about money is "against somebody's expertise", the ladder's Hard. She is not added to the Very Hard row, which stays "Deceiving Raunu Boranis. Moving Master Vell. Very little else". Her "about anything human, DC 10" is unchanged.
  - **O14 — Chapter VII's default DC names no ability** (CAST-3). The intro reads "the DC to move that guest is 13 behind a mask (the ladder in chapter I)". The skill that moves a guest depends on the approach, so no single ability is right, and the phrasing avoids a bare-DC hit until T4.3 settles the generic-check form (as T3.4 did for the Delay trick). Vell's checks do name Charisma (CAST-4), because his entry lists the levers.
  - **O15 — Andra's arcane focus is a crystal** (CAST-11). It is on the SRD 5.2.1 arcane-focus list, so it adds a rules item, not canon. It replaces "the lattice as focus" in her Spellcasting line (a spellbook is not a focus), and it goes on her Carrying line. `pregen_check.py` now asserts both. Ilesse's focus stays open (TODO-Q16).
- **Phase 4c decision (Planner scope addition to T4.3, 2026-10-03).**
  - **O16 — SRD 5.2.1 Title-Cases equipment, tool and focus names.** In rules contexts (pregen Carrying, Tools, Weapon Mastery, Armor Class and Spellcasting lines; stat-block AC/Gear; item tables; rules sentences) write Longsword, Dagger, Shortsword, Greatsword, Rapier, Chain Shirt, Chain Mail, Shield, Breastplate, Half Plate Armor, Studded Leather Armor, Fine Clothes, Disguise Kit, Jeweler's Tools, Artisan's Tools, Thieves' Tools, Arcane Focus, Component Pouch. Each name was checked against the SRD 5.2.1 extract (e.g. Longsword 23:0, Chain Shirt 9:0, Arcane Focus 14:0, Disguise Kit 1:0). Ordinary description stays lowercase ("a sling and shot worn smooth", "his second dagger"). Names the SRD does not have stay lowercase ("crystal focus", "vehicles (land)", "chalk and a wiping slate"). `pregen_check.py`'s FOCUS string is now "a crystal as Arcane Focus" / "crystal (Arcane Focus)", changed test-first. Extends O1, which covered only rules terms, spells, items and coin. Also written into `STYLE_5e.md`'s rules-term row.

- **Phase 9 final-review decisions (Worker, T9.3 follow-up, 2026-10-03).**
  - **O25 — Card S3's bell clock counts only the rounds the characters spend at the gate** (NEW-NIGHT-2). The bells that begin when the first guests reach B12 (Midnight Clock step 4) are the warning, not the count, so the last bell can never ring during the Crossing. The Midnight Clock's order is kept (7 the leash, then 8 the gate and the last bell). Written into 05 step 8 and S3's *The last bell*; flow.json's `clk-lastbell` already read "Each round at the gate". A pacing rule, not canon.
  - **O26 — S9's clock fills offstage only if the table saw the appointment made** (NEW-SNAKES-3). If no character comes to the terrace and the table saw the Movement IV appointment, the clock fills at the end of Movement V: run *Full* as news, and both houses' heat rises by one. If the table never saw it, it leaves no mark on the tracker (09's standing rule: a line the table was never shown never rises). Chosen because it keeps 09's "If the table does nothing at all" arithmetic true (Draunel 2, Boranis 1, one card live) and matches its "the appointment left to happen" second-card case. The other option (always fill at the end of Movement V) would put Draunel at 3 by default and make S13 live at every table. Sites: S9 card, the Mv V DM Note, Table IX–2 and Table VIII–5 rows ("on the terrace or offstage"), flow.json `clk-circle`. The 09 default paragraph needed no change.
  - **O27 — The Agenda 4 ring's answer comes after the toast, whenever the ring was shown** (NEW-BALL-2). A guard finds the character wherever they are, so the Dinner for Two box holds. Owner Q23 (Raunu at the table when the message is for "Veier alone") stays open.

- **Phase 8 decisions (Worker, owner rulings of 2026-10-05 applied).** The rulings themselves are recorded in `docs/AUDIT_oraga_5e_official_style.md` §5b; the ledger rows are `INVENTIONS_5e.md` #72–#82. Only the choices the rulings left to the Worker are logged here.
  - **O28 — Rough room sizes for B2, B5 and B9** (owner Q13, NIGHT-18). Crystal Court about 140 × 80 feet under a 50-foot vault; main doors 10 feet wide at one end; dais 3 feet high and 30 feet across at the other, about 120 feet from the doors; banquet galleries along both long sides, rails 12 feet up. Three garden terraces, each about 40 × 120 feet, 10-foot balustrade drops, a stair at either end; then about 150 feet of lower garden to the river gate. East wing: cleared corridor 10 × 60 feet from the Court's east doors to the wing's double doors; inside, one 10 × 100-foot corridor with rooms 20–30 feet across and the private stair to the garden at its far end. Checked against every printed distance: S1's 12-foot gallery rail, S6/S9's 10-foot terrace drops, the 5-foot service run and door (S7, S11), the Hollow's 60-foot *Leashed* return and 10-foot *Post*, *A Sealed Door*'s 10-foot limit (the main doors are 10 feet so a charge can still seal one), 30-foot crystal guttering, 200 guests at one per 5-foot square (384 squares of floor, so the crowd fills about half the Court), and 08's diagram (B5 off the Court, B9 through the east doors and a cleared corridor). Sites: 05 *General Features* (Sizes), 04 B2/B5/B9, 08 diagram caption.
  - **O29 — Vell's numbers** (owner Q8, Q8b/Q25). AC 20, HP 285 (30d8 + 150), resistance to all thirteen damage types, *Magic Resistance*, and a once-a-round Reaction that negates one hit. Sanity check: four 5th-level characters (+7 to hit, about 15–20 DPR each against AC 15) land about 40% against AC 20, lose one hit a round to the Reaction, and are halved by resistance: roughly 10–15 damage a round, so about 20 rounds to drop him, against an *Elsewhere* action he can take any turn. The Reaction is a "half-step aside" so it does not show him moving like the Uninvited before the Crossing (BESTIARY-11's canon constraint). Not added to `bestiary_check.py`: Vell has no CR, so the CR estimator cannot run on him, and the checker already skips blocks it has no data for; the HP/hit-dice arithmetic was checked by hand (30 × 4.5 = 135 + 150).
  - **O30 — Which outs are "walk-away" outs** (owner Q14). Marked **(no XP)**: S2 "Let her go", S4 "Going back the way they came", S5 "Let them go", S6 "Walk away", S12 "Let them", S14 "Stop interfering". Test: the party leaves or lets the foes have their way, so nothing is resolved. Not marked: S2 "Make enough noise to lose" (it ends the scene, badly), S3's river gate and wall (each still opens a way out for the crowd, S3's objective), S13 "Let Vorlain go back in" (a check, and it ends the arrest).
  - **O31 — The household count without a new number** (owner Q20a). Undercurrent B now says the household was sixty and was cut four-fold (02's timeline), and Corval recites "every one of the placements". The derived count of servants let go (45) is not printed, so no new number enters canon.
  - **Closed without change:** Q3 (keep the grouping; T8.1), Q16a (no Ideal/Bond/Flaw on the pregen sheets), Q20b (Sella and Corval stay the witnesses). Handout 2's Agenda 2 card keeps the patron's pitch "of frightening size"; the default favor is printed in 02 and 06 (Q15).

## Oraga Night 5e — review-fix pass (2026-10-08 onward)

*Scope: `conversions/dnd5e/oraga_night/` only. Planner decisions O32–O40 are in `docs/DESIGN_oraga_5e_review_fixes.md` §3; owner rulings QR1–QR7 in §4.*

- **O41 — One trigger-line form and one box-label form, both enforced** (Worker, R0.2, 2026-10-10; review P2-20, P2-21). STYLE_5e said only "a plain trigger line ("Read this when…:")", and the book used four forms (plain, italic, bold "When…, read:", bold-italic "***Trigger — read when…:***"). It now pins one: a bold paragraph that starts "Read this when" and ends with the colon inside the bold, **Read this when …:**, with any Movement or card detail folded into the sentence. Bold, because it must stand out from DM prose on the page and the bold form was already the most common one in chapters IV and V. Box labels are pinned to the heading style the review recommended: `> **Species — title**` alone on the first line, no closing period or colon, text from the next line (Sidebar, DM Note, Troubleshooting). Rejected: keeping the plain trigger (it disappears in a dense column) and keeping the cards' "Trigger —" label (a second form for the same job). `lint_5e.py` enforces both (`trigger_format`, `box_label`); the first run lists 30 and 16 sites, fixed in R5.
- **O42 — The Nastier variants the cards field become named blocks; they are not folded into the base blocks** (Worker, R1.4, 2026-10-10; review P1-7, owner QR3). Three variants were printed only as numbers inside a base block's Nastier line, yet were the base roster of a card: the veteran sergeant (S3), the 3160 cousins (S6) and the lead duelist (S9, S13). They are now full SRD 5.2.1 blocks in chapter X, with the numbers the Nastier lines already printed: **Veteran Bought Sergeant** (CR 4, 78 HP, three Company Blade attacks, *Hold the Terms* back each time a Bought Blade it can see drops), **Boranis Cousin of 3160** (CR 1, 33 HP, two Longsword attacks; the name is the review's), **Veteran Draunel Duelist** (CR 2, 44 HP, two Rapier attacks and *Provocation*). The base blocks' Nastier lines now say "use the … block" and reprint no numbers. Why promote rather than fold: every base block is still the roster somewhere (the ordinary sergeant on S3's three-character and 3rd-level lines; the ordinary cousins on S9 and S13 and S6's 3rd-level line; the ordinary duelists as seconds on S9 and S13), so folding would have moved those cards' budgets. The 4th Circle knife and 4th warden were counts, not stat variants: with QR3 (each faction brought four) they are simply the roster. `bestiary_check.py` checks the three blocks like any other and adds `variant_problems` (the block exists with all four card lines; the base Nastier line names it and carries no numbers). The two veterans sit in A-to-Z order under V. The owner can rename any of the three.
- **O43 — New Nastier dials on the blocks that lost theirs** (Worker, R1.4). Each is one concrete change, with no new fiction: *Veteran Bought Sergeant*, *Hold the Terms* is already spoken when the party reaches the wicket (the line is the gate); *Boranis Cousin of 3160*, without Essin they break only when the fight draws a crowd, not at half down; *Veteran Draunel Duelist*, it breaks only when Bloodied, not at the first damage; *Circle Hired Knife*, the knives hold past the first Bloodied knife and break at half down; *Church Warden*, they don't break at two down, only at the Prelate's word; *Damaris Kovaun* (her old dial was "a fourth warden is on the way", now the base roster), S8's lock clock starts with one segment filled. Morale dials were preferred over new numbers because they make a fight harder without changing its XP or inventing a creature.
- **O44 — Each card that had spent its Nastier line gets one again, in *Adjusting the Encounter*** (Worker, R1.4; SRD 5.2.1, four 4th-level characters: Low 1,000 · Moderate 1,500 · High 2,000). S3: the veteran's Nastier line and the captain at the start of round 2 (1,500 XP, Moderate; 2,600 with the captain, over High, now likelier). S6: the cousins' Nastier line and the third cousin out in round 1 whether or not anyone followed (600 XP, under Low). S7: the knives' Nastier line and a three-segment service-door clock (800 XP, under Low). S8: the wardens' Nastier line and the third warden already at the door (800 XP, under Low). S9: the principal's Nastier line and the Boranis side as Cousins of 3160 (850 + 3 × 200 = 1,450 XP against both, just under Moderate). Base budgets re-derived and unchanged: S3 1,100 + 4 × 100 = 1,500; S6 3 × 200 = 600; S7 4 × 200 = 800; S8 4 × 200 = 800; S9 450 + 2 × 200 = 850, 3 × 100 = 300, 1,150 together; S13 700 + 450 + 200 = 1,350. Scaling lines re-derived: S3 three characters / 3rd level 450 + 400 = 850; S6 3rd level 3 × 100 = 300; S9 three characters 2 × 200 + 2 × 100 = 600, 5th level 1,100 + 600; S13 three characters 900, five 700 + 2 × 450 = 1,600. 09's card legend says some cards add a *Nastier* line. No difficulty claim rests on simulation.
- **O45 — How O32 is worded** (Worker, R1.1). An Idle success makes the distractor *furniture* to the Attendant for the rest of the scene: it ignores that creature as if it had never interfered, and goes on acting (and clearing the way) as before. The full rule is printed once, in chapter X's *Can Be Distracted*; S14, 05, 07, 08 and `flow.json` point to it. Arguing its orders is a trick under the same rule ("the skill that fits is usually Intelligence (Investigation) or Charisma (Persuasion)"), folded into S14's first out; it never ends the fight by itself. S14's Objective now names two wins. The Rewards line holds three triggers: the two XP triggers (focus broken four times, 0 Hit Points) and the Heroic Inspiration trigger; TASKS' "three triggers" is read that way, because removing the argument leaves two XP triggers. Hint 5 shows the glance that makes it Focused whenever one of the three next has no Delay. Chapter X's "built to be more than a party can out-slug" became "a boss that can be beaten, and its block and card S14 say how".
- **O46 — "Down, Not Out" copies are found by element count** (Worker, R1.2). `fact_check.py` gains a `rule_copy` check: a paragraph, list item or table row outside the home file (05) that matches more than 2 of the rule's 8 elements (Stable; no Death Saving Throws; help within 5 feet as an action; 1 Hit Point; dragged clear; the haul-up Heroic Inspiration; the last blow; two rounds) is a full restatement. 2 lets a pointer keep its local rule (S13's fire: dragged clear to the doors, Stable). A `forbid` on "round after next" guards S13's timing. 08's DM-sheet line, 10's mercy bullet and 09's after-midnight paragraph are now pointers plus local rules; the first run flagged 08 (7 elements), 10 (6) and S13 (3).
- **O47 — Where R1.3's fixes sit** (Worker, R1.3; O37, O40). The bell default is step 8 of 05's Midnight Clock (the one place the order is stated), and is pointed to from S3's last-bell paragraph, 05's "The last bell", 08's gate line and `flow.json`'s last-bell clock: "If no character reaches the gate by the end of Movement VII, the sect guard arrives, ending 3 plays out offstage, and the last bell rings." The Bought route's in-palace door: in Movement V a sergeant's runner comes to the Gatehouse Court (B1) to look over the ground the company takes at midnight; a character watching the gate, or a gifted Phern, can pick him out of the crowd, with no check (the old route, a gifted Phern seeing the company in the trade district at dusk, came before play starts). Table V–5's grapple row: an Unarmed Strike (Grapple), not the column's check; it works if the Radiant fails his save against the grappler's DC; the grip is the 1 Delay, and he spends his action tearing free (chapter X's table). S3 ending 1 (05 and 09): the Second Clause pulls the company back from the gate to watch the crowd for Thenya wool, and the gate is open; the captain fights on only if the party blocks the search. S4 (P2-10): the Objective says an out ends the fight and the doors stay shut (area B9's "nobody gets through them on a single check" holds), and the first out ends with an escort back to the Court, a warning and no expulsion. The tracker's "second card" list names "Callun's coin refused". QR7: S2 "Make enough noise to lose" and S6 "Shout" are marked **(no XP)** and their Rewards lines say so; this amends O30.
- **O48 — The honor guard's posts before midnight** (Worker, R2.2, 2026-10-10; review P1-2, owner QR2). One table, chapter VIII's Table VIII–7 (the old VIII–7 Rumors and VIII–8 Crystal Charges become VIII–8 and VIII–9; 04's three rumor pointers follow; INVENTIONS rows keep the old numbers as history). Printed positions used as given: all nine on the gate in Movement I (04 B0 omen, the Movement I count), two at the east-wing doors (S4's "two guards at the door, as printed", its Where and when "Mv I–V"), four there in Movement V (Corval doubles them, 04 Mv V), B7 (where the few real guards concentrate), and the QR2 midnight split (seven on the dais, two at the doors). **Placements chosen here, because the text gives none:** (a) the nine hold the gate only "while the line comes in" and take their posts "once the line is in", since the gate count and S4's door guard cannot both be true for the whole of Movement I; (b) three at B7 (a footman counts them on his fingers; "few"); (c) the rest "with the household", four in Movements I–IV and two in V, which is where the alert rule's responders come from. No new post or room is named. B9's box drops "more guards on them than the rest of the palace is using put together" (false with two or four of nine) for "guards on them who are plainly not there for show". 05's Radiant sign is "the lanterns going dark along the gallery" (no guard is posted on the gallery at midnight). S4's Movement I guards are "the two nearest".
- **O49 — Where O33 and O34 are written** (Worker, R2.3). 05 General Features: the east-wing bullet says the wing is upstairs and the corridor starts at the head of a 12-foot stair from the Court's east doors; a new *Elevations* bullet gives the Court and its garden doors at ground level, the Court's railed garden walk above the upper terrace, the banquet galleries and the east wing at gallery level (12 feet), B8 on the second floor in the dark wing, the garden stair as the wing's private stair down its outer wall to the upper terrace (the service passages reach it, per 04 B10), and 10-foot drops between terraces. No height is given for the walk above the upper terrace, because no passage gives one. 04 B2 and B9 and 08's caption carry the same facts in one sentence each. The S9 box, 04's and 09's Draunel tells say "the rail of the Court's garden walk"; both "two terraces below" sites say "down at the river gate". S10 needed no change (its second-floor window and Maiven's service stair down from the doors already agree). **Open for R6 review:** S10's slingers climb 20 feet to a window although the garden stair runs down the same wall; the text never says why they don't use the stair, and inventing a reason (a locked door at its head) would be new fact.
- **O50 — Arrival and tell timing wording** (Worker, R2.4; O35). 01 now says "at midnight the quiet attendant who has been at the ball all evening takes its place beside the Uninvited" (not "came with them", because it arrived in Movement I and they in III). Table V–6: the Hollow's "(any Movement from III)" and "(B10 edges, Mv III–V)"; both "(any social scene)" cells for the Radiant and the Hollow also gain "Mv III–V", so no row of the table can be read as before the crush.
- **O51 — The small continuity fixes, as worded** (Worker, R2.5; review P2-5, P2-7–P2-9, P3-7, P3-8, P3-11, P3-12, P3-16, P3-18). Scora and Kshalo are glossed at first mention, in one clause each, from canon only: "one of the rememberers attached to great houses everywhere, who are the record" (V1 *Scora* "The rememberers"; V3 table "Attached to great houses everywhere / Being the record") and "one of the eastern river country's people of dreams and the herb-lore of sleep" (V3 table; V1 *Kshalo*); `tools/terms.txt` points at both. B4 is a "vast" chamber (two passages against one). B2's box: "It is not long dark." Vell's blade is a broadsword (07 header and 10, against one "greatsword"). The Wept's Fracture takes a witnessed tell like every Fracture, with Table V–1's DC 15 while she has 2 or more Delay (the "or 2 Delay banked" alternative is gone). "Intimidation never works on this check" (05, the Hollow). Tavva: "Gallery Knife for the three knives of her crew". Agenda 2's Pays line notes the card's "frightening size" is the patron's pitch. The Second Clause gets "(the second, sealed clause of the contract's terms, though it is the third task)". Maiven: "If Maiven lived… if not, the Thenya delegation takes her home." Vell "before the boat clears" at 07, 10's intro and 10's block. Household (R2.1, QR1): 02 ×2 and 04 Undercurrent B say "cut by nearly two-thirds"; 04's opening says "Two years ago this palace kept a household of sixty"; 07's Corval header says "the twenty-two who stayed".
- **O52 — Scaffolding out of the book: where the 2014 note and the play advice live** (Worker, R3, 2026-10-10; review P2-1–P2-4, P2-13, P2-19, P3-24; owner QR6). The 2014 multiplier DM Note moves from chapter IX's *Running the Snakes* into chapter X's new **DM Note — at a 2014 table** glossary box, so STYLE's "one DM Note explains the 2014 multiplier" still holds; chapter IX's budget bullet points to it. The per-card "DM Note — how it plays" boxes for S2, S3, S7 and S13 are folded into each card's budget paragraph as one plain-play clause (no box: one sentence doesn't need one); S14 keeps its DM Note, rewritten as table advice. All numbers, with sources, are in `research/oraga_5e_simulation_notes.md`. The box names the 2014 "Deadly" band, so `lint_5e_allow.txt` gains one `deadly_budget` entry for it. README credits the Facets of Origin edition once, in the license section. INVENTIONS #18 is superseded by #75 (struck through, and dropped from *Review These First*); #38 is superseded in part.
- **O53 — The gatehouse heights, reconciled** (Worker, R4.1, 2026-10-10; owner QR5; card S3). S3 gives three heights: the gate-walk "15 feet above the arch", a "15-foot drop to the street" from the walk, and a creature "shoved from the top" of the gatehouse stair that "falls 10 feet". Map VIII–2 reads "above the arch" as above the ground at the arch, which the 15-foot drop confirms, so the walk is 15 feet up. The 10-foot fall is reconciled by drawing the court-side stair (inside the gatehouse, behind the door S3 gives) as a dog-leg with a landing 5 feet up: shoved from the top, a creature tumbles down the upper flight to the landing, 10 feet below. No text changes. **Drawn, not given** (marked approximate on the map): the court's size (about 60 × 45 feet), the gatehouse's (40 × 15), the gate's opening (15 feet, two leaves), the cell on one side of the arch and the stair on the other, and the outer stair along the street face. The wicket is "in the left leaf"; the map takes left as seen from the court, the side the characters face it from. The Bought stand where S3 puts them (the sergeant at the wicket, three Blades 10 feet out across Gate Street, the fourth on the walk).
- **O54 — The Court's layout** (Worker, R4.1). O28 fixes the floor (about 140 × 80 feet), the main doors (10 feet) at one end, the dais (3 feet high, 30 feet across) about 120 feet from them, and the galleries' 12-foot rails; O33 the east doors and the 12-foot stair. Map VIII–3 chooses, and marks approximate: **the galleries are 20 feet deep and stand outside the 80-foot floor**, so the floor keeps its full width (O28's count of 384 squares is exactly 120 × 80 feet, doors to dais) and the Court with both galleries is 120 feet across, the width of the terraces; the dais is 15 feet deep; the **garden doors are in the dais-end wall**, one each side of the dais (the old diagram put B5 off that end), opening on a railed garden walk drawn 10 feet deep; the **east doors are about 30 feet from the main-doors end of the east wall**, with a passage under the east gallery to the stair, which climbs north behind the gallery; S11's 5-foot service door and the way to B4 are on the west wall (the text says "the gallery side" and "off the Court"). The musicians' gallery and B3's own doors are not placed, because the text does not place them. Only east is given ("the east doors", "the east wing"), so the maps mark east alone and draw the dais end at the top, as the old diagram did.
- **O55 — The east wing's layout** (Worker, R4.1; O33). Map VIII–5 runs the 10 × 60-foot cleared corridor north from the head of the east-door stair, behind the east gallery, to the double doors, and the 10 × 100-foot corridor on in the same line. That puts **the wing's west outer wall on the line of the terraces' east end**, so the garden stair (the private stair) runs down that wall from the corridor's far end to the upper terrace, as O33 requires. The rooms are on the east side, each 25 feet across (inside O28's 20 to 30), 30 feet long, in the order Veier's rooms, Raunu's rooms, the nursery; the text gives no order, and the map says so. **The service stair** (S10: Maiven "comes down the service stair from the east wing doors") is drawn beside the doors, east of the cleared corridor, with a door from the corridor, a door out to the garden below the wing, and at its head **the wing's service door** (S7), which opens on the wing's corridor just behind the guarded doors, where "the guard behind it" hears a fight. **The service run is schematic** (5 feet wide, its route from the kitchens and the passages behind the Dance not given), and so is its reach to the garden stair (04 B10). The garden below the east wing (S10) lies on the wing's east side. S10's lit window is not drawn on any one room, because the text says only that it is "somebody's room".
- **O56 — S10's climb against the garden stair: the map's answer, for R6** (Worker, R4.1; O49's open question). Drawn to O33 and O55, the garden stair is on the wing's **west** face, over the terraces, in full view of the rail of the Court's garden walk, and the garden where S10's slingers climb is on its **east** face, dark past the last lantern, round the corner of the building (S10: "comes round into the garden", "watching the corner of the building"). So the map gives a reason the Thenya climb instead of walking up the stair, without new text: the stair is on the watched side. No text says so, and the owner may prefer to say nothing; flagged for R6. **Heights:** the wing's floor is 12 feet above the Court; S10's 20 feet of wall to the window fits if the garden below the wing lies some feet below the Court's floor, which the text never says, so map VIII–5 gives no height for that garden and none for the walk's drop to the upper terrace (O49). Neither is a contradiction; both stay unpinned.
- **O57 — How R5.1 and R5.2 are applied** (Worker, R5a, 2026-10-10; review P2-20–P2-22, P3-5, P3-6; O38, O41). Triggers: every read-aloud in 04, 05 and 09 now has the pinned "**Read this when …:**" line; Movement and card details move inside the sentence, "the party" becomes "the characters", and the boxes introduced by a plain sentence (the orrery's "Both rivers, one spring", Raunu's toast, the epilogue) get the same line; Raunu's Unmasking rite, which had no trigger at all, gets one. Raunu's Unmasking rite is italic like the toast, with stage directions in roman parentheses; its wording is untouched. Chapter VII has no read-aloud. "*If you have time*" is italic everywhere (01's legend was bold; 04's Undercurrents box now says A, B and D are marked *(if you have time)*). Dossiers: chapter IX's six "What they came for" paragraphs keep only what drives the line (Callun's three heads, the Church and the written word, Draunel's four irons, Vorlain's no-plot, Corro's Unmasking move, Maiven's climb) and point to chapter VII by section for want, fear and secret; chapter X's fight boxes drop dossier phrasing from Wants and Tells and keep Breaks and Nastier whole. "The fight aimed at the noble-minded" lives once, in chapter V's looters beat; 04, 07, 09's Tavva note, S5 and the flow summary point to it. **Card S3 is the home of the gate scene's read-aloud and treasure** (chapter V already said "the card is what you run it from"); chapter V keeps the trigger, the objective, the three endings' meaning and the development, and S3's development points back to chapter V. The near-duplicate rule (`near_duplicate`, difflib ratio over words > 0.8, paragraphs of 20+ words, different files) runs with the structure rules so `--check` fails on a new one; its whitelist holds only the SRD attribution, the pregens' reprinted Orthaen trait, and Player Handout 3's reprint of the charge rules.
- **O58 — Pello's tool under SRD 5.2.1** (Worker, R5a; review P3-13). The SRD 5.2.1 tools list (checked against the downloaded PDF) has no vehicle proficiency, so Factor's Nephew, a custom background built in SRD shape, grants **Navigator's Tools** (plotting a course fits his specialty, caravans and smugglers' roads). Gaming Set is capitalized on Serane's and Dassa's sheets. INVENTIONS #86.
- **O59 — The smaller P3 fixes, as worded** (Worker, R5a; review P3-1–P3-4, P3-9, P3-10, P3-14, P3-15, P3-17, P3-19–P3-23). The DC ladder gets one sentence saying its tier names are the module's own (SRD Medium is DC 15; the ladder splits it 13/15 because a mask is worth two points). 01's "nothing else carries an enemy's numbers" now says full blocks live only in chapter X and a card repeats a Passive Perception, AC or HP total where it is needed. Seal items: one italic line under Table X–3 tells *A Sealed Door* (common, touch, 1 hour), *House Seal* (the honor guard's "Seal", 30 feet, the scene) and *Door-Seal* (Tavva's, 30 feet, 1 minute) apart; nothing renamed. Stat-block nits: flat "*Hit:* 3 Bludgeoning damage" on the two Boranis blocks; Vell's Speed and the Uninvited's Languages lose their commentary (chapter X's opening already says their speech is two centuries out of fashion); Vell's explanatory paragraph moves out of the block to after its box; the three Fractures become the last trait of their blocks (***Fracture — Despair (Once).***); *Dominate Person*; the honor guard's "Bright Light"; Vell's triple skill check spelled out per approach. *Mage Armor* is "cast at dusk… lasts past midnight". S3: Hide is possible only behind Three-Quarters or Total Cover (the grille), and the gatehouse stair turns at a landing 5 feet up, so the 10-foot fall is to the landing (O53, now in the text). "Memo" becomes "report" (07 ×2; the 09 copy went with the dossier dedupe); the captain is "a man of business". "(X or Y)" skills are spelled out in 03, 05, 08, 09 and 11. 05's broken italics, 02's doubled "eastern mists", 06's bolted-on Mazaa gloss (terms.txt follows both glosses), 10's doubled "chained", Andra's non sequitur ("Expertise in History and a patient eye") and Pello's cant line are fixed. README's three field lines end with a period, and 01's box list is one list.
- **O60 — The Attendant's furniture status has an exit clause, and furniture doesn't stop *Clears the Way*** (Worker, R6.2, 2026-10-10; review 2 N1; amends O32 and O45). An Idle success makes the distractor furniture "until that creature next attacks it or interferes with one of the three", which is what *Literal Orders* already implies; the old "for the rest of the scene… as if it had never interfered" read as a scene-long immunity. A creature that is furniture to it doesn't count as an enemy within 5 feet for *Clears the Way*, so a furniture fighter parked beside it can no longer switch off the card's only clock. The success still doesn't count toward the four (O32's intent). Worded in chapter X (*Can Be Distracted*, *Clears the Way*, the Breaks line), S14 (the Idle result and the clock paragraph), 05's Attendant bullet, 08's DM sheet and `flow.json`. Rejected: the review's other option (the Idle success is simply wasted), because O32 deliberately gave the Idle trick a payoff and the exit clause removes the exploit without taking that away.
- **O61 — S8's fourth warden arrives up the stair on the clock's third segment** (Worker, R6.2; review 2 N2; amends the QR3 application in O43/O44). "Already inside the room, and has already found something" contradicted the lock clock (a warden inside could open the door or wipe the slate at once). The minimal mechanical fix, with no new fiction: the third warden arrives up the stair on the second segment, as before, and the fourth on the third. No lookout post, no second door. Budget unchanged (4 × 200 = 800 XP). *Three characters* and *Four at 3rd level* say "the fourth never comes (600 XP)". Kovaun's Nastier (the clock starts one segment in) and S8's Nastier (the third already at the door) stand.
- **O62 — The maps print no scaffolding** (Worker, R6.2; review 2 N3, N12). Every decision ID, "?", "not given", "drawn plausibly", "not placed", "schematic" hedge and "the text gives" phrase is gone from `maps/build_maps.py`'s labels. Each map has one caption line: "Distances from chapter V; other positions approximate." (VIII–3 to VIII–5), "Heights, the wicket and the Bought's posts from card S3; other positions approximate." (VIII–2), "Not to scale. Maps VIII–2 to VIII–5 draw the rooms to scale." (VIII–1). The overview's "Level not given" style is "Shown by connection", its list heading "Rooms shown by connection"; the terrace profile no longer marks the walk-to-terrace drop with "?" (it draws it short and unlabelled; the value stays open, review N4). The compass drops "east only". Chapter VIII's frame is two sentences; "Rooms the text does not place" is "Rooms shown by connection"; the `[PNG]` links are gone from the book and the README's file table lists `maps/` with its PNG copies. `tools/test_maps.py` now forbids those patterns on every map label, allows "approximate" only in the caption, requires one caption line, and requires 08 to carry no PNG links. The drawing choices themselves (O53–O56) are unchanged and stay recorded here and in `facts.yaml`.
- **O63 — The Boranis cousins are one set of people with two blocks; a card fields one block for all three** (Worker, R6.2; review 2 N6). The three cousins (blood kin who stood with Vorlain in the missing year) are the same people on S6, S9 and S13. *Boranis Cousin of 3160* is now described as those same cousins "fighting as they fought then", not a second group: its note says a card fields one block or the other for all three, never a mix, and the Cousin's Blade's Nastier says "the same cousins at their hardest". S6 keeps the 3160 block as its base (its O44 budget stands); S9 and S13 keep the Cousin's Blade, with 3160 on S9's Nastier and 5th-level lines. Draunel *Provocation* (both copies) and S9's circle clock now key on "a Boranis cousin (either block)", so the clock ticks under S9's Nastier line. S6's inviter is "one of Essin's cousins". Rejected: the review's "Essin's eldest cousin" veteran (new fiction), and moving S6 to the Cousin's Blade (halves its budget and undoes QR3's weight).
- **O64 — The Fracture rule has one home, chapter V** (Worker, R6.2; review 2 N8; extends O36). Chapter X's full copy is cut to a pointer paragraph that keeps its local DCs (18 with one tell, 15 with two or more, the Wept's 15 at 2+ Delay) and says each block's Fracture trait says what lands. Chapter V's false "(The same rule is printed once in chapter X)" is gone. `facts.yaml` gains `fracture_rule`, a `rule_copy` check (home 05, max 2, 8 elements: Intimidation never works, neither does Deception, the two failure bands, works once, within 30 feet where they can hear, Heroic Inspiration may be spent, not spent). It is scoped to every file except 05 and 08, because the DM sheet is a quick reference and may compress (CLAUDE.md). Run against the old chapter X it reports 4 of 8 elements.
- **O65 — S1's principal is a named variant under the Feuding Kinsman block, and S1 has a real Nastier line** (Worker, R6.2; review 2 N7, P3-29 for this block). The principal's numbers move out of the kinsmen's Nastier line into a run-in line under the block, **Variant: the principal**: 22 HP (4d8 + 4), CR 1/8 (XP 25), and while he stands the others don't step back when hit. CR 1/8 is derived, not chosen: 22 HP sits in the 1/8 band (7–35) and 3 damage a round at +3 is also 1/8. S1's roster names the variant, and its budget and Rewards become 8 × 25 + 25 = **225 XP**, under a quarter of Low (Table of cards: 225). The kinsmen's new Nastier, also on S1's *Adjusting the Encounter*: the second principal swings at the party too, and a 1 rolled in the brawl advances the bench clock by two segments (250 XP). `bestiary_check.py` replaces `NASTIER_OF` with `VARIANT_OF` (variant → base block, line label) and checks the variant line's HP, hit dice and CR; six new tests.
- **O66 — The smaller R6.2 fixes, as worded** (Worker, R6.2; review 2 N5, N9, N10). Sergeant pointers: 05's card S3 paragraph and 07's company note and "If it comes to steel" line name the **Veteran Bought Sergeant**, "(the **Bought Sergeant** at 3rd level or for three characters)". The Radiant's success-and-cost paragraph moves from under *Shadow-Step* (Bonus Actions) into *Fracture — Devotion*, where the Hollow and the Wept keep theirs. S3's two gatehouse stairs are "ladder-steep and one body wide, so a fighter can get over the gate by them and a crowd of two hundred cannot": the review's line, without its "the Blade at the top has drawn it up", which would turn a stair into a ladder.

## Oraga Night 5e — three-player pass (2026-10-20)

*Scope: `conversions/dnd5e/oraga_night/` only. Owner rulings TP1–TP6 and their mechanics are in `docs/DESIGN_oraga_5e_3p_pass.md` §1–§4; the audit behind them is `docs/REVIEW_oraga_5e_3p.md`.*

- **TP1–TP12 — owner rulings** (2026-10-20; TP13–TP26 follow, 2026-10-21):
  - TP1: the owner's table is three players.
  - TP2: up combat risk with all seven REVIEW §7.1 options, under a DM dial (Gentle / Sharp / Merciless, written at Sharp).
  - TP3: the Uninvited use the Slow / Stop / End structure. Delaying, distracting and avoiding reward creativity with no clue gate; only End needs a specific method plus tells.
  - TP4: the Radiant gets a weakness that turns his emotion against him.
  - TP5: the Attendant can kill.
  - TP6: the Uninvited can kill, but rarely see anyone as a threat. A threat rule replaces their blanket "Down, Not Out".
  - TP7: the Radiant's End is "The Last Rite".
  - TP8: the Root was built for gift research; its effect on the Uninvited is a side effect, and they do not know to avoid it. It becomes a trap, not a refuge.
  - TP9: the Hollow's Post holds both the main doors and the garden doors.
  - TP10: the three-player numbers become the printed baseline.
  - TP11 (canon correction): Raunu plans to keep Veier in the palace until the child is born; the boat is Vell's. The audit's "sends her off by boat" was a misreading.
  - TP12 (canon): Vell's boat runs north up the tributary to the foothills, where he has horses waiting; they ride west toward the mountains. The cart and "a factor and his sick daughter" are cut. Applied 2026-10-20 to both editions (5e 02, 05, 06; Facets 02, 05, 06), with a `facts.yaml` escape_route check and INVENTIONS_5e #88.
  - **TP13–TP26 — owner rulings on the findings ledger** (2026-10-21; `docs/LEDGER_oraga_5e_3p.md` §6):
    - TP13 (R-01): Veier is never met directly (owner: "Veier is supposed to remain mysterious, she can be met through the door, but not directly"; confirmed: never directly, all night). Agenda 4 is done through the east-wing door, and its "beside Veier at the Unmasking" note is reworded: at midnight she listens for that character's voice through the door. In the east-wing chase and at the Crossing, Vell and the household move her; the party holds the Radiant off from doors, corridors and garden, and no character escorts or touches her. Rewrite Table V–4 tricks 1 and 5, Table V–5 trick 3, the Crossing steps (05:585–597, the Speed 15 note) and any read-aloud that puts her in reach. Integrator default, to confirm in TASKS: only the double doors at the head of the east stair seal; the service and garden stairs stay open as drawn, as the party's routes to intercept the Radiant
    - TP14 (R-02): Acting early: history holds, with payoffs. Veier and Raunu refuse to move, in character (TP11). Each early act gets a visible midnight payoff: guests moved early are not among the dead, a warned character starts in position, a convinced Corval opens a door. 01:423–425 keeps its promise through those payoffs
    - TP15 (R-03): What the Radiant does at the Crossing is left unstated. "The module does not say." DM line: never narrate an attack on Veier herself; his violence goes to whoever is marked under the threat rule and stands in his way
    - TP16 (R-05): The Wept's End buys Raunu's choice, at a price. When Mercy lands, Raunu spends the twin crystal on himself and lives, so "by his own choice" stays true. The doors behind Veier do not seal: the Radiant gains beats on her, and the party is all that stands between them. Gives L-005 its numbered steps
    - TP17 (R-06): The Attendant enters the Root, unaffected. It goes wherever its three go; the Root traps only the Uninvited. No new safe room
    - TP18 (R-07): Raunu does not know the Root catches the Uninvited. One DM line: nobody has seen the effect until creatures like these stand in it. Supersedes TP8's integrator note
    - TP19 (R-08): Vell's sword stays on his back. He holds the Radiant off without drawing it. Chapters VII (07:520–522, 566) and X (10:2141–2142) change; chapter V and the INVENTIONS #66 read-aloud stand
    - TP20 (R-09): "Both rivers, one spring" stays gated. No echo elsewhere. A DM note says most tables won't see it
    - TP21 (R-10): Cut "and send word to the river". The Second Clause ends at "hold her" (05:965; 07:749)
    - TP22 (R-11): Mid-tier NPCs get speech habits only. One habit each for Kovaun, Callun, Draunel, Essin, Maiven, Anha, Tavva and the two Bought officers, drafted strictly from printed traits, for owner approval. No sample quotes
    - TP23 (R-12): Place the midwife and the two Tithe ministers, unnamed. Positions on Tables VIII–2 / VIII–6; the ministers stay "the elder" and "the younger". Claude proposes positions from the existing map; the owner approves
    - TP24 (R-04): The nursery sale: a midnight beat and an aftermath. At heat 4 the Circle's knives go for the east wing's service door in the dark, into the Radiant's path (a "they come" row reusing S7's roster). Chapter VI gains a line that the Circle knows, as the exception to "the pregnancy never gets out"; the owner words that consequence
    - TP25 (—): History breaks at the boat only by stopping the boat. Follows TP13. A character can stop the boat or bar the river gate, from a distance; "holds Veier back" is removed from ⟨If History Breaks⟩ (05:1110)
    - TP26 (R-13): Handout 1 stays as written, with no note. No change
    - TP27 (E1, 2026-10-22): Cut Dinner for Two. Follows TP13. The face-to-face dinner in B9 is cut. Agenda 4 is done entirely at the east-wing door, a guard carrying word up and Veier's answer back; at midnight she listens for that character's voice. The heir is found only through Undercurrent C's other clues. INVENTIONS #58 and #72 are superseded. How the ring travels (through the guard, or kept at the door) is a derived detail to log for owner review
    - TP28 (C1, 2026-10-22): Only the double doors at the head of the east stair seal at the lights. The service stair and the garden stair stay open as drawn, as the party's routes to intercept the Radiant. The inner doors still lock behind Veier on Raunu's last charge, as printed (TP16 depends on them)
    - TP29 (C2, 2026-10-22): The S4 roster cut is withdrawn too. S4 keeps its full roster; its label is corrected upward (L-016)
  - **Simulation baseline (2026-10-22):** TUNING_3P's scripts were lost; `research/oraga_5e_sim/` is a rebuild that reproduces S14 but not most snake-card or chain absolutes. Every re-sim compares current vs changed rules inside the rebuilt harness and reports the delta; TUNING's absolute card figures are not used as targets.
  - **TPN-1 (T3.5, revised by the integrator 2026-10-22):** the Worker dropped the Attendant's Con 18 → 16 to make 180 HP an exact d8 average. Reverted: Con stays 18 (save +7), and the three-player block prints **178 (21d8 + 84)**; DESIGN §4's "180" was a target, not a fixed number. The four-player 229 is exactly 27d8 + 108 at Con 18. The S14 adjustment lines (260, 210, 300) stay bare numbers until WP5's re-sim.
  - **TPN-2 (T3.9, Worker call for Planner review):** S9's three-player roster has no veteran, so its Nastier line can't use the veteran's own Nastier. At three, Nastier makes the principal a Veteran Draunel Duelist (the Draunel Duelist block's own Nastier line) and the Boranis side two Cousins of 3160 (1,050 XP, just under Moderate); the four-player line keeps the old Nastier (1,450 XP). S3 is handled the same way: at three its Nastier is the Bought Sergeant's Nastier (the veteran holds the gate) plus the captain a round sooner.
  - **TPN-3 (T2.3, Worker call for Planner review):** the Midnight Tracker closes chapter VIII as Tables VIII–10 and VIII–11, after the handouts, rather than as a third DM-sheet page. A third page would renumber Tables VIII–5 to VIII–9, which later tasks and TP23 cite by number (T6.3, T7.x, T8.x). The chapter's opening says to print the tracker with the first three pages. If the owner wants it beside the DM sheet, move it and renumber in WP9 (the print build), once the cited tasks are done.
  - **TPN-4 (T5.2, Worker call for Planner review):** DESIGN §2.1's dial words for the Uninvited ("mark threats slowly" at Gentle, "mark on the first trigger" at Merciless) are read as: **Gentle**, only a landed Fracture marks a threat, and they never finish anyone (a marked creature at 0 HP is set aside like everyone else); **Merciless**, one Delay earned against them is enough to mark (instead of three in a scene), and they finish a marked creature wherever it lies. Sharp is the printed triggers. A marked creature "uses the ordinary rules for dying, like everyone else tonight" so the crowd-rule scope stays with chapter V's last paragraph, which T6.6 rewrites per dial. The "Down, Not Out" heading is kept (08, 09, 10, 01 and the STYLE example point to it); T5.4 renames the block traits. The trigger reads "lands that Uninvited's Fracture" until T4.5 renames Fracture to Stop.
  - **TPN-5 (T4.1–T4.4, Worker calls for Planner review):** (a) T4.1's forbids "Each Fracture works once" (05 *The Fractures*) and "DC 18 with one tell" (08 DM sheet) are live in `facts.yaml` and fire; they are T4.5's worklist (08's line goes with T4.5 or T2.6), and `test_slow_rule_agrees` excludes those two matches until then. (b) The spells-roll sentence printed word for word in 05 and 10: "A spell with an attack roll or a saving throw uses that roll, and *Centuries of Practice* can refuse the save; a spell with neither is a trick check with the caster's spellcasting ability, DC 13." (lint allowlist entries added for its bare DC). (c) The cap counts turns lost; points spent past it still buy Table V–1's "each point" effect. Whether Delay the Radiant carries to the river gate (Table V–1) counts against the Crossing's cap is left to T4.13. (d) Chapter X's list drops *Invisibility* and *Sanctuary* on Veier (touch spells; TP13/TP41 keep her out of reach before the Crossing) and the "just save the saving throw" row (covered by the spells-roll sentence). (e) *Held by Something Else* now ends Prone, laughter and anything that would leave them helpless, scoped to spells and effects of that kind, so a ward-push or shove still knocks them down as printed.
  - **TPN-6 (T4.5–T4.7, T4.16, Worker calls for Planner review):** (a) **Terminology:** DESIGN §3.3–§3.7 name the rules Stop and End and keep "the Fractures" only for the seams (§3.5 "each Fracture's printed Truth"), so in 05, 08 and 10 every rule use of "Fracture" became Stop or End, while the section heading *The Fractures* stays, because 01, 07 and 08 point to it by name. A `facts.yaml` forbid (scoped to 05/08/10) catches "Fracture check/attempt" and "lands/earns/invokes … Fracture". The other chapters and the Facets edition are left for a sweep (LOG T4.5 lists the sites). (b) **End's check:** DESIGN gives the End no DC; it is made like a Stop with words (DC 15, +2 per tell), so with its two required tells it is effectively DC 11. On a failure the result is read against Stop's bands; if that Uninvited was already stopped this scene, nothing lands. (c) **Route (b) and (c):** the third nature trick lands the Stop *instead of* its own 2 Delay (no double count; the Stop pays 2); whoever made it, or brought about a printed freeze, is the one marked. The only printed freeze is the child crying for the Wept. (d) **The Radiant's Stop** keeps the whole printed guilt effect scoped to the scene, including "does not break past Vell" when it lands at the Crossing (the Crossing's "unless guilt is already dragging at him" stays true). A Stop in the east wing no longer carries to the gardens. (e) **End for the Radiant (TP43):** "none that words can reach"; the trap holds him "still hunting" until the last bell, so *Cannot Be Turned* and "nothing short of the leash ends his hunt" stay literal. The trap is pointed to as an End for all three and runs as written in ⟨They trap one of the Uninvited⟩ (no tells, no Heroic Inspiration added; T7.2 rewrites it). (f) The Wept's "DC 15 while she has 2 or more Delay" is retired from Table V–1, her block and the DM sheet (DESIGN §3.7); its spirit survives as "three tricks on her nature in one scene are a Stop". (g) **Facets edition (T4.9):** the Crossing line says "whoever has made themselves its enemy and stands in its way" rather than "marked", because the threat rule is 5e-only. (h) **08:** only the tells line, Table VIII–2's Hollow cell, the Buying Time and Fractures lines of Page Two and two Table VIII–10 rows were changed; T2.6 still owns the tracker refresh (the Hollow's "☐ turned east" box, threat marks).
  - **TPN-7 (T7.4, T7.21, T7.8, T4.10–T4.14, Worker calls for Planner review):** (a) **The Radiant's three beats** from Raunu's fall to the garden stair: the doors that lock behind Veier are worth **two**, *Witnessed* (the household's eyes on him) **one**. Saving Raunu (TP16) removes the two, so he reaches the stair one beat after the beat Raunu would have fallen. (b) **The service door at midnight** does not seal (TP28); its Movement V guard is on the dais or at the double doors by then (Table VIII–7), so "an open route can still be guarded" is honoured by S7's Movement V guard and Corval's key (TP39), and the party can still reach the door through the run without him. (c) **Carried Delay at the gate** is one lost turn and sits inside the three-turn cap (closes TPN-5c). (d) **The gate with no Delay** (TP43): his one turn goes to whoever stands between him and the boat; an unmarked creature is set aside, a marked one he drops is dying and can die there, and he has no next turn to finish it. Gentle: everyone set aside. Merciless: a marked creature anywhere at the gate is the one in his way, and his remaining attacks go into it where it lies. (e) **⟨They save Raunu⟩ step 4:** once the Wept's errand is forfeit, the Midnight Clock runs from the beat Raunu would have fallen (the Hollow turns east, the doors open), read from "the Hollow holds the doors until the Wept's work is done". (f) **Dais ward-steering** at Raunu's side is DC 10 for a character who studied the wards and DC 13 otherwise (L-005 FIX-NEW). (g) **TP41 vs TP40 at the Crossing opener:** "Any character with her (Agenda 4 above all) is welcome company" was left as printed (T4.10's opener rewrite is withdrawn), although TP40 has Vell take her at the garden stair "out of their sight"; the Planner should confirm the opener reads as characters who reach the garden stair, not characters who came through the wing with her. (h) **`veier_unmet`** (04, 05, 07, 08, 09, 11) exempts the household moving her, the Crossing's carry note, Table V–5 trick 3, the boat, Vell in the read-aloud and Raunu's own row; it does not yet forbid "beside Veier" outside 11 (T7.5 extends it to 01–03). No temporary T7.6 `unless` was needed: none of the dinner-complex sites match its patterns.
  - **TPN-8 (T5.3–T5.11, Worker calls for Planner review; WP5):** (a) ***Clears the Way*** costs a turn's action; Focused, the second turn clears only if one of the three in the scene has Delay to take, otherwise it attacks as the second turn did before (with one Uninvited in a scene, a Focused Attendant has nothing to clear by definition). "Struck" in DESIGN §4 is read as "attacked". (b) **The natural 20 while Idle** keeps an effect from the existing outcomes: it costs the Attendant its next turn (so it clears nothing); "a trick already tried" now means tried while it was Focused, since an Idle try isn't spent. (c) **Attendant dial words** (§2.1): Gentle, it never attacks a fallen creature; Sharp, only one that interfered since its last turn (T5.5's words, narrower than *Literal Orders*' new window); Merciless, any fallen creature *Literal Orders* still covers. (d) **Trait names:** the Uninvited blocks' "Down, Not Out" became ***Threats Only*** (pointer to the threat rule, the Wept's shielding mercy kept for a creature that is no threat to her); the Attendant's became ***Removes Interruptions***, and ***Where the Three Go*** carries TP17's Root line and the pointer to S14's scene binding. The chapter V heading "Down, Not Out" stays (TPN-4). (e) **T5.11:** the immunities (Incapacitated, Paralyzed, Stunned, Unconscious) rather than new *Beyond Reach* wording: it is the block's own format and the Uninvited blocks already list them. (f) **The hit-hard line:** the rebuilt harness has no optimized party, so the proxy is the strongest pregen sluggers (C3, C4; at four, Dassa/Pello/Andra/Ilesse). +30 Hit Points brings their slugging wins down to the other trios' level at Sharp, and the line now combines with the party-size line ("30 more, on top of whichever line fits": 208 at three, 259 at four). Five characters 260 / DC 19 and four at 3rd 210 / DC 17 (the base Focused DC fell to 18) keep engaged odds at the three-player level; four at 5th still uses the five line. (g) **Targets met without tuning** (§4's DC 18 and the printed 178 HP); no TUNING round was needed. (h) **Idle-grind XP is not halved** (L-003): with the cap and *Clears the Way* as an action, no run in any cell won by Hit Points while it was mostly Idle. (i) **`facts.yaml` `root`** did not exist (T7.2 creates it); a minimal fact with only T5.7's `require` was added, for T7.2 to extend. (j) **Harness:** T3.1's `s14.py` never rolled *Put Aside*'s recharge (the roll sat after a `return`); fixed as a switch (`put_aside_recharge`, on in the WP5 runs). TP30's cup tricks became "announce its master" (Deception) for Pello and Ilesse. (k) **05 ⟨A player character dies⟩** now lists a Focused Attendant and an Uninvited finishing a threat beside the snakes and the Bought; "a player's own choice at the gate" went with the old sentence (history-breaking at the boat is ⟨The child is taken⟩'s, TP45).
  - **TPN-20 (T7.5–T7.7, Worker calls for Planner review):** (a) **The door errand's home:** *Dinner for Two* is replaced in place by a short 04 subsection, *The Ring at the Door (B9)*, so the flow page's ref and the pointers keep one target; the errand runs in any Movement before midnight (the old after-the-toast timing belonged to the dinner). (b) **Inside the wing:** B9's rooms stay reachable by Undercurrent C or force, and a character who gets in still does not meet her ("the household keeps every stranger from her door"); Agenda 4 is no longer a way in, so the nursery's "Agendas 4 and 8" became "Agenda 8". (c) **What she says through the door:** only the items that need no room: her quote, that she is happy and chose this, and her fear. The pack is a B9 find, not something she tells; the child is never confirmed (TP27). (d) **Maiven's "for Veier alone"** (07) stays: the ring reaches her hand alone through the door. (e) **Acting early (TP14)** is written in 04 Undercurrent D (the refusals, guests not among the dead, a character in position), with pointers from 01's promise, Table I–1 and Agenda 6; "a warned character" is read as a player character who acts on the warning, and "in position" as wherever they chose to stand before the bells. Guests moved early are "told when the night is counted (chapter V)"; chapter V's count is not edited here. (f) **"Fracture" sweep, outside 05/08/10:** 5e rule uses became Stop/End or "tell" (01, 04, 07, 09); 01's prep-box pointer, 07's two *The Fractures* section pointers and README's chapter summary stay as names. The Facets edition keeps its own Fracture rule as printed (no Facets site contradicted a canon ruling), so no F/ Fracture word changed. (g) `veier_door_errand` (a new fact, appended) forbids "beside Veier", "Dinner for Two" and "at dinner" in every 5e chapter except 08, whose Table VIII–6 "B9 — dinner for two" cell belongs to the 08 worker.
  - **Retired:** chapter IX rule 2 (no ambush, no death before midnight); "deadly but not lethal" (FIXPLAN §5); "only ever in mortal danger by choice" (05:27).
  - **Kept:** R3 (the knocked-out come back), R4 (creativity over force), R6 (the heir stays secret), *Leashed*.
  - **Withdrawn:** the REVIEW's own softening recommendations (A13's softening option, TUNING F3, the F5 cap, and the §4 roster cuts for S3, S8 and S10).

### Story-beat review with the owner (2026-10-24)
Owner walked the story beat by beat. Approved as written: the premise (Uninvited + Attendant; Vell's one task), the default ending (Raunu by choice; Veier escapes and dies off-screen; the child lives; characters never learn it), the five never-answered secrets, Raunu's four appearances and Veier never at the ball, Movement II, the Attendant concept (three habits, beaten by distraction; lethal per TP5).
  - **TP30 (Movement I, the Attendant's first habit):** the cup goes. The Attendant keeps the cloak over one arm and stands apart, staring oddly, as if expecting someone to arrive. The habit becomes "it waits for a master who is not there". At midnight the matching trick is posing as, or announcing, the one it awaits ("your master is here", pointing at a doorway); Deception or Performance. Taking its cup is cut. Stays "it" (a made thing). Applies to 04, 07, 08 (tells block), 09 (S14), 10 (block), INVENTIONS and the Facets edition wherever the cup appears.
  - **Approved (Movement II–III):** Movement III as written (Raunu's "second person to ask" stays a mystery; the Uninvited mingle openly from Movement III). The Tithe of Hands stays as written, as the red herring, unrelated to the child. The study stays open any time (no new lead). The Root stays as written (optional thread; safe room, ward controls, the one trap; TP17, TP18, TP20 stand).
  - **TP31 (the third plate):** the usual staff carry the meals for two up to the east wing; Corval takes the third tray up himself, alone. Later all three plates come back down for washing together, which is what Anha notices. Corval already knows the midwife (07 cast entry), so nothing new is added to his knowledge; a guest who sees the majordomo carrying a tray himself has a new clue. Applies to 04 (Undercurrent C, Anha), 07 (Anha, Corval), and the Facets edition where the plates appear.
  - **TP32 (the Church's motive):** one plain sentence joins the two printed reasons: the Church cannot read Raunu, so the wardens mean to search his private room for anything that answers the Prelate's question, or any breach of the writing law to hold over him. Goes in 04 (Movement II Church line or B8 note), 07 (Kovaun) and 09 (the Church's line). No new fact.
  - **Approved:** Movement II (with TP31, TP32) and Movement IV as written, the dinner cut (TP27).
  - **TP33 (the ring, closes TP27's open detail):** at the east-wing door, the door opens a hand's width and Veier's hand takes the ring; her face stays unseen. Her answer comes back through the door. Still "never directly" (TP13): voice and hand, never face to face.
  - **TP34 (the mews omen):** the falcons scream and fall silent because the Radiant slips out to walk the garden route he will hunt Veier down at midnight. The guests never learn it; the DM knows it. Timing: after his blessing over the food, so a table that watches him may notice a gray mask gone from the galleries at the moment the mews erupt (a tell-adjacent clue, not a new Table V–6 tell unless the Planner adds it in WP4). The Uninvited still "do nothing at all until midnight": scouting is not acting. Applies to 04 (Movement IV omen), 07 (the Uninvited), 05 if the Crossing references the gardens' silence, and the Facets edition.
  - **TP35 (Movement V, the Thenya wall):** the slingers' climb stays a threat and an honor-guard fight; a party that joins them gets onto the wall or the window ledge, never into Veier's room: the inner guards turn them back (TP13). Replaces "If the party goes with them… competent company" (04 Movement V; 09 S10; 05 if echoed).
  - **TP36 (the Circle's motive and trigger):** state plainly where the toast's guessing is described: the Circle fears an heir for its margins (Raunu's politics outliving him; they had priced a Vorlain chieftaincy attractive, 07 Callun), Draunel for the seat. The trigger for the knife leaning on Anha is the chain: the knife trailing Corval in Movement II saw him carry a third tray up himself (TP31); the toast's two plates and "two years in the keeping" complete it. Applies to 04 (Movement II Circle line, Movement IV guessing and Circle line), 07 (Callun), 09 (the Circle's line, S7).
  - **TP37 (the duel):** say plainly that Essin's blade accepted the challenge in public, behind Essin's back, and Essin cannot call it off without the house being seen to run; that is why he asks an outsider for help. 04 (Movement IV, V), 07 (Essin), 09 (S9).
  - **Approved:** Movement V (with TP35–TP37).
  - **TP38 (the study's drawer):** the drawer of duplicate invitations with scorched corners is cut everywhere (04 B8, 05 table of the snakes in the dark and ⟨They expose the truth⟩, 09 Church line, S8 and its loot, 10 "The Night's Loot", INVENTIONS, Facets edition). The footman's half-burned card at the gate (04 B0/B1, the Discarded Invitation hook) stays. The Church's targets in B8 become (1) the great table's mist relief, which the wardens cannot carry (it is grown) but can do what only the Church may: write it down, as proof the chief is looking east, answering Kovaun's fear (07); and (2) the work-slate, which they wipe as the law expects (still the Root's key). The snake-on-snake lever (Draunel and Essin paying to read the scorch marks) becomes what the Prelate learns about the mists. The aftermath evidence list swaps the drawer for the wardens' record of the map (or the map itself, seen first-hand).
  - **TP39 (T7.8, which door a convinced Corval opens; closes TP14's open detail):** a Corval the party convinced before midnight gives them the east wing's service door (the key, or he opens it himself), so they start the east-wing chase in position. It never brings them to Veier (TP13).
  - **TP40 (Corval at midnight, "Corval. The stairs."):** Raunu's last order sends Corval to the stairs that reach the east wing. He obeys without needing to understand. He gathers the characters nearest him, seeking out those who helped him earlier if any did, and guides them by the routes he knows (the open service stair, the garden stair; TP28) to intercept the Radiant. A guide, never a fighter. If convinced before midnight he has already handed them the service door (TP39). His survival in the chase is Agenda 1's midnight payoff (the Tithe lives in his head). Neither he nor the party ever reaches Veier or meets Vell: the household moves her through the wing; Vell takes her at the garden stair, out of their sight. Applies to 05 (Movement VI opening, the east-wing bullet, Table V–4), 07 (Corval), 02 Agenda 1's midnight note, 08 (Table VIII–2 if it lists him), and the Facets edition.
  - **Approved:** Movement VI (with TP39, TP40).
  - **TP41 (revises TP13 at the Crossing):** Veier is never met before midnight or in the east wing (the door, her hand, her voice; TP27, TP33). **The Crossing is the one exception:** the party watches Vell's duel, Vell says *"Take her. The gate. Don't stop."* to the characters, and they carry or support her to the boat, as printed (05:597–611, the Speed 15 / carry / Help note stays). T4.10's opener, step 2, Table V–5 trick 3 and the F/05 rewrite are withdrawn; the `veier_unmet` guard exempts the Crossing. The east-wing chase stays household-moved (T4.11, TP40). TP40 is corrected: Corval never meets Vell; the party meets him only at the Crossing.
  - **TP42 (healing Veier):** the Radiant's cut will not close. Healing magic eases her and keeps her on her feet (it can restore Hit Points and end conditions), but the wound does not knit, and nothing explains why. No text says she is dying; a table may guess. One DM line in the Crossing; 07 Veier; Facets edition (narrative only).
  - **TP43 (cuts TP7, the Last Rite):** the Radiant has no Last Rite. His only End is the Root trap (and any trap in the house's deep crystal). TP4 ("use his emotion against him") stays met by his printed weakness: *Witnessed* (he performs, slows and poses when watched) buys Delay everywhere, and his Stop. T4.8 is withdrawn; T4.13's Last Rite clauses, T4.16's pointer and DESIGN §3.6 are void. At the gate he spends carried Delay, or his one turn goes to whoever is in his way under the threat rule.
  - **Approved:** the Snakes in the Dark (with TP38) and Movement VII as written (with TP21).
  - **TP44 (the old-coin herring):** cut the overlap. Vell keeps "old coin" (Agenda 6, the boat, the horses). The Bought were paid half up front in ordinary coin; the contract case and the faceless factor stay. The DM note's coin paragraph (05 B12 "And the coin"), 07's Bought entries, 09 S3 and chapter VI's untangling (the captain's description of the payer can stay; the coin-age test goes) change to match. INVENTIONS rows that rest on the herring are retired.
  - **TP45 (revises TP25, follows TP41):** history breaks at the boat by any deliberate choice, as printed: stopping the boat, barring the river gate, holding Veier back, or taking her to the front gate (where the Second Clause waits). T4.15 is withdrawn; ⟨The child is taken⟩ keeps its printed list. Never by accident, never because the table was elsewhere.
  - **Approved:** the Epilogue and ⟨If History Breaks⟩ as written, with TP16 (saving Raunu), TP38 (evidence), and the PC-death line rewritten for the threat rule and the lethal Attendant (TP5, TP6).
  - **TP46 (T7.14, the nursery-sale aftermath; closes TP24's open wording):** if a character sold the nursery to Callun, chapter VI says the Circle knows there is an heir and quietly starts its own search: Circle agents begin looking west for the child. A campaign threat, never a public fact; "the pregnancy never gets out" stays true of the record.
  - **Approved:** the Aftermath (chapter VI) as written, with TP44 and TP46. **Beat review complete (2026-10-24).**

### Polish review rulings (2026-10-25)
Reviews: docs/REVIEW_oraga_polish_A.md, docs/REVIEW_oraga_polish_B.md.
  - **TP47 (the Root; reaffirms TP8, corrects the beat review):** the beat-review description of the Root as a refuge the Uninvited "will not cross" was the stale text, misdescribed to the owner. TP8 stands: the Uninvited don't know to avoid it; one that enters or is lured in is caught (the trap End). Guests can still shelter there, because the Uninvited only go where their errands are. Raunu doesn't know (TP18). The Attendant goes in unaffected (TP17).
  - **TP48 (Undercurrent C trigger):** "(if you have time)", like the other Undercurrents; its sparks (Anha's plates, Corval's tray, the linens) start it for anyone. No longer gated on Agenda 4.
  - **TP49 (Veier inside the wing):** a character who gets into the wing finds her behind her own bedchamber door with the midwife; the household keeps that one door shut. Voice only, as at the outer door.
  - **TP50 (the second gifted Thenya):** Maiven Nolonaire is the second gifted Thenya at the ball (owner, 2026-10-25). 03:119 stands. Her gift (the Thenya gift: reach, find or protect someone she loves who is in danger) is why she goes straight for the east wing when the lights die. It can be noted in 07 Maiven and on her block in 10 using the existing gifted-Thenya feat text only; no new mechanics, and no claim about how many people know.
  - **TP51 (Agenda 6's darker seam):** cut. The stranger is always Vell; the reveal stands.
  - **TP52 (Raunu's line about Veier):** cut "She chooses her guests herself these days. If she chooses you, you will know." everywhere (04 summons, 07 What Raunu Knows, 04 door scene's "Raunu's line… kept", F/).
  - **TP53 (Veier's room, refines TP49):** players never get into Veier's room. Her room is behind her own shut door with the midwife; it is not a searchable find. B9's "Veier's rooms" bullet is cut, including the marriage-bed and wool description. The pack story (packed by her door for her first year, empty now) survives as something Anha can tell a character who wins her trust (04 Anha / What Anha Knows; 07 Anha); her worn sling is still seen beside Raunu's clumsy new one in his rooms. B9's finds become two (Raunu's rooms, the nursery); fix every "three finds" count and pointer (04 B9, Undercurrent C, 07 Veier "the pack", F/04, F/07, flow). The approach corridor to the double doors stays open; everything behind them is forbidden before midnight.
  - **TP54 (the study's crystal lock):** an Orthaen character can work the study's crystal lock (B8) with their gift in place of Thieves' Tools, at the same DC 18. State it with the existing Orthaen Gift knack wording from chapter III (whatever ability and check that knack already uses); no new mechanic beyond "in place of Thieves' Tools". Reason: the default three-player deal (Dassa, Ilesse, Serane) carries no Thieves' Tools, and the Root is now the Radiant's only End. Applies to 04 B8 (and any pointer that says only Thieves' Tools open it: 04 Undercurrent A, 09 S8 if it names the lock).
  - **TP55 (the Root, easier to find privately):** four changes, each reaching one character, never the room:
    - **Ward study points down:** a character who studies the palace's wards (Agenda 5's gallery work, or the 10 minutes of study at B7) learns that the deepest work isn't in the gallery but below the palace. It is a Root spark, and it sets them up for the improvise route.
    - **Anha volunteers the stair:** the forbidden lower cellar stair becomes one of Anha's unprompted facts for anyone who wins her trust, beside the tally-cords.
    - **Corval mentions the crates (owner-approved new canon):** a befriended Corval, complaining about his logistics, mentions crates sent down a stair nobody but the master uses. He doesn't know what is down there.
    - **Improvise at DC 15:** improvising the Root's key from ward study drops from DC 18 to DC 15 Intelligence (Arcana), still retryable every 10 minutes.
    - **Not adopted:** the staircase in Raunu's mind stays as printed (unexplained), and there is no "show one spark by Movement III" DM line.
    - **Applies to:** 04 (B7, Undercurrent A spark and opening, Anha / What Anha Knows, Corval / What Corval Says), 07 (Anha, Corval), and F/ (lore only: Anha's and Corval's facts, ward study pointing down; no DCs).
  - **TPN-30 (polish B4, Worker call for Planner review): Delay on the Radiant in the east wing pushes back his arrival.** Table V–1's general rule (a spent point is a turn, or a beat, of no progress) wins: he reaches the garden stair at Raunu's fall + 3 beats **plus one beat per point of Delay spent on him in the east wing**, inside the three-turn cap. TPN-7a's split stands (the locking doors are two beats, *Witnessed* the third), so *Witnessed* adds no half-speed slowing of its own in the east wing (no double count); his Stop's slowing and its 2 Delay still count. "You can hold him back…" (fiat) is cut. Written into 05 Clock step 5, the east-wing beat, "Slowing them", Table V–1, 08 Tables VIII–2 and VIII–10, and 10 the Radiant's *Delay* and *Witnessed*. Saving Raunu: one beat after the fall-beat, plus his Delay.
  - **TPN-31 (polish B5): the child's cry.** A *real* child crying where the Wept can hear it is route (c), the printed freeze (a Stop with no check). A *faked* cry is Table V–2 trick 7, now "A cry like a child's, faked": a nature trick (2 Delay) that counts toward "Their nature, three times", never a free Stop. 05 Stop rules, 08 Stop line, 10 the Wept's Stop; guard `wept_freeze`.
  - **TPN-32 (polish S1): the Wept's Stop round doesn't count toward the three-turn cap.** The cap is on turns lost to Delay; a Stop is its own effect (and once a scene), so its frozen round sits outside it. The cap is now printed on every copy of her clock (05 step 3, Table V–1, 08, 10 *Delay*) and gets a tracker row.
  - **TPN-33 (polish S4): denying the Radiant his congregation, "as well".** The deed (dousing lights, emptying the room, a *Darkness* spell) is a trick on his nature and earns its own 2 Delay; when it lands, the one who did it may make his Stop check at once, within 30 feet of him, with Charisma (Performance) or whatever the doing fits (DC 15, +2 per tell). Stated once in 05's Stop rules ("For the Radiant alone, a deed can do the words' work"); 05:419, his 05 entry, 08 and 10 *Stop — Devotion* agree. 10:180's "as well" kept.
  - **TPN-34 (polish S18): a broken focus between the Attendant's two turns.** Not changed to "it skips its second turn". `s14.py` (the WP5 re-sim behind every printed S14 number) re-checks focus at the start of each turn and lets an Idle second turn act Idle (one blow at Disadvantage, or *Clears the Way*). The text now says exactly that (10 *Two Turns*; S14 results line), so a break that lands between the turns costs it the Focused second turn only if one of the three still has Delay. Changing it would need a re-sim (WP5 targets).
  - **TPN-35 (T6.6 DIAL cells, DESIGN §2.1/§2.2-3):** 05 "Down, Not Out" gains *Everyone else's steel*: the snakes and the Bought use the ordinary dying rules and the crowd rule doesn't reach them (an attack that *detains* still detains, per 10's "two mercies"). **Sharp:** a heat-4 snake finishes a downed character who crossed it tonight. **Gentle:** no snake finishes anyone; the crowd rule covers everyone after midnight. **Merciless:** a snake finishes whoever crossed it; the crowd rule reaches nobody while a fight is on; death saves in the open. The crowd rule itself covers only creatures an Uninvited or the Idle Attendant set aside; "Nobody is out for longer than two rounds" and "Someone always comes" are cut. Fire is the one exception at every setting (05 General Features, S13 "a creature the fire drops"). Say-it line: *"From here on the knives are real. A character who goes down in a fight can die."* (Sharp, Merciless). 09 and 10 point to the paragraph. Guard `crowd_rule_scope`.
  - **TPN-36 (polish S10, S13, S14, A-leftovers; smaller calls):** (a) **Corval's end point:** he takes the party up the service stair, or up the garden stair while the upper terrace is still empty (so he is never at its foot when Vell is), then goes back to the head of the service stair and holds the wing's service door for his household; Movement VII's read-aloud finds him counting staff. Printed geography only. (b) **Veier's Speed:** the block keeps 30 ft.; "(15 ft. once she is wounded, at the Crossing)". (c) **2014 box:** S3 850 × 2 (five foes) = 1,700, past the 2014 Deadly line for three 4th-level characters (1,500); S14 3,900 × 1 = 2.6 × Deadly, "more than twice". (d) **TP53 in 09:** the Thenya proof is now the empty pack (Anha's story) or the two slings in Raunu's rooms, not "anyone who has been inside B9"; "unpacked" → "empty" (P9). (e) **TP55/TP54 in 08:** the Root key improvised at DC 15; the study's crystal lock can be worked by an Orthaen's gift in place of Thieves' Tools (Table VIII–3, Page Two). (f) **10:33** "No fight in this module is to the death by default" cut (contradicts TP5/TP6; matches A S1). (g) **Guards:** `root_trap`, `second_clause`, `crowd_rule_scope`, `wept_freeze` (scoped to 05/08/09/10 where the other worker's `tp47_root_trap` / `tp21_second_clause` cover 01–04, 06, 07, 11).
  - **TPN-40 (polish review A, Worker calls for Planner review; INVENTIONS #98):** (a) **TP52 at the summons:** with Raunu's Veier line cut, Agenda 4's question at the summons is deleted outright rather than given a new answer. (b) **TP49/TP53:** B9 reads "one door kept shut: Veier's own" before the two finds; the pack story keeps its printed words and moves to a B10 note and 07 *What Anha Knows* (F/07 as a short Anha paragraph, since F/07 has no list). (c) **TP55:** 04 has no *What Corval Says* or *What Anha Knows*, so Corval's crates went into Movement II's *Agenda beats* (where he is "drowning in understaffed logistics") and Anha's stair into Undercurrent A's spark; both are also in 07. (d) **TP54:** "the Gift Knack applies" is the knack's own Advantage, stated as a pointer, not a new rule. (e) **S6:** the summons now walks two player characters in together at three; four or more may get a second summons of two. (f) **S1/S13:** 01 says "No fight … has to be fought to the end … some of them can kill" and names the dial's three settings in one line; T9.1 may replace it with the "How Hard to Go" box. (g) **B4 safety note:** "a woman in late pregnancy who is wounded during the attack; what happens to her and the child afterward is left offscreen", in both editions. (h) **P10 (review B):** Table I–3 gains "An End landed … The one who spoke it", matching 05's End award. (i) **T7.11 / T7.16 partial:** 07's captain reword and 02/F/03's Agenda 6 reword use the tasks' wording; the 05/09 captain reword and the 05 gate beat are the 05/09 worker's, so T7.11 and T7.16 stay open. (j) **Guards:** `tp47_root_trap`, `tp21_second_clause`, `tp19_vell_sword` and `tp53_veier_room` are scoped to 01–04, 06, 07, 11 and README (the other worker added `root_trap` and `second_clause` for theirs); `tp52_raunu_line` and `tp48_undercurrent_c` scan every chapter. (k) **F/01's "No fight in this module is to the death by default"** is left: TP5/TP6 are 5e-only. (l) **Skipped as OWNER:** P14 (the second exception to the writing law); 07 Maiven "dies there" (P15) waits on T7.20.
  - **TPN-37 (coordinator follow-ups to polish B):** (a) **T7.16's gate beat** (05, the Crossing, after the last-seen line): if the Agenda 6 character unlocked the river gate, or a character helped the escape unasked or shielded Veier at real cost, Vell looks back from the oars and gives that character one sentence, by pointer to 07 "One crack in the ice" (no new quote). Counting the Agenda 6 unlock as earning it is the T7.16 brief's call. (b) **T7.11's captain reword** in 05 (Void the contract) and 09 S3: "the clause the captain was really paid for is dead, and he won't hold a gate for a fee's leftovers" (07's wording). (c) **S7 "The Second Plate" stands**: it is the knife's question (who eats off the second plate at the toast), and 04's gloss now says so; "The Third Plate" is the Undercurrent's own clue (the tray). No retitle. (d) **TP54 in 09 S8:** the crystal-lock bullet adds that an Orthaen can work it open with the gift in place of Thieves' Tools, the same DC 18 Dexterity check. (e) 07:493 (Maiven "dies there") left for T7.20; 05's Thenya section does not settle it.

### Palace brief and the quiet rooms (2026-10-25)
  - **TP56 (the quiet rooms; owner-approved new canon):** the palace gains the non-story rooms of docs/REFERENCE_oraga_palace_visual_brief.md ("The rooms the brief adds"), written into chapter IV (and the Facets edition, lore only) as a short "The Rest of the Palace" section. Nothing points players to them, and nothing in them is worth staying for. Each gets at most one ordinary detail that points back to the story:
    - **Servants' hall** (East Range): a table laid for 22; aprons on pegs; the duty rota on knotted cords by the door, where Corval's cord alone has an extra knot at the east-wing tray hour (→ TP31, the Third Plate).
    - **Servants' dormitories** (above): rows of stripped beds for the 38 sent away, and the few slept-in cots huddled by the stair; a bowl of carters' tokens by the door, full and unused for two years (→ the staff's silence, Anha, Agenda 8).
    - **Laundry:** among the table linen, small soft new-hemmed cloths no ball needs. This is the printed Undercurrent C linen spark, placed where it would be (→ the east wing).
    - **Shut state rooms** (West Range ground floor): chandeliers under dust sheets; two years of dust, except one clean path walked straight through toward the dark-wing stair (→ the study).
    - **The dark wing's corridor** (second floor): shut guest apartments under sheets; at the far end the one door kept free of dust, the study's (the Movement V lamplight under it is already printed) (→ B8).
    - **Garden wing drawing rooms:** dust sheets, cold hearths; tall windows looking straight down the terraces to the river gate (→ the escape route, Agenda 6).
    - **The mews:** hooded falcons, uneasy all night; after the Movement IV omen every bird sits silent facing the garden route (→ TP34).
    - **Bell tower:** the quarter-bell rope and a view over the city; in Movement V the first fires show in two districts at the quarter-bell (→ the Bought's contract task 1, B12).
    - **Stable yard:** guests' grooms with the carriages, trading the ballroom's own rumors (→ back inside; nothing new).
    - **No detail:** the lower gallery, the music room and dining hall, the towers' empty upper rooms, the gatehouse chamber, the falconer's lodge, the roof.
  - The brief's architecture for these rooms is approved as placed. The rest of the brief's §7 extrapolations (heights, facade, palette, costume) remain proposals for the owner's review; they are art direction, not module text.

### Wording confirmations and the garden stair (2026-10-25)
  - **TP57 (one difficulty level; supersedes the Gentle / Sharp / Merciless dial of DESIGN §2.1–§2.2, TPN-35 and T6.1):** the owner rules: "One difficulty level, it's possible to die but you have to get into a fight or do something particularly dangerous. Danger level approximately in line with other dnd modules." The book already describes that level as **Sharp** ("the one the book is written at"), so Sharp's rules become the only rules. The Gentle and Merciless cells, the "Tonight's setting" checkbox and all three names are cut everywhere: 01, 05, 08, 09, 10, facts.yaml and the sims (keep old runs reproducible behind switches). The threat rule, the Attendant's Focused strike, the Radiant at the gate and *Everyone else's steel* all keep their Sharp wording, with no setting named. The say-it line *"From here on the knives are real. A character who goes down in a fight can die."* is now said at every table when the lights die. Before midnight is unchanged: the palace's two mercies (detain, eject) still hold.
  - **TP58 (Corval's end point; replaces TPN-36a's "holds the wing's service door"):** once the characters are in front of the Radiant, Corval leaves them and leads his household out of the palace, through the kitchens and the service passages. Movement VII finds him outside with them, counting his staff; the read-aloud is otherwise unchanged. The household members who move Veier through the wing (TP40) are not with him. He still never meets Vell.
  - **TP59 (Maiven's trait line):** approved as written: "***Thenya Gift.*** Maiven carries the Thenya gift, which shows itself only on behalf of someone she loves who is in danger, and does nothing for her. It is why she goes straight for the east wing when the lights die (chapter V)." It has no mechanics.
  - **TP60 (T8.4, the garden stair's top door):** the door at the top of the east wing's garden stair is **locked from inside all night**. The household unlocks it at midnight to bring Veier down to Vell, which is why it stands open after the lights (TP28). At S10's half-bell it is shut. Picking it from the stair is possible but slow and in plain view, so the slingers go for the wall. This needs one S10 terrain line and a facts.yaml guard.
  - **TPN-50 (WP6, Worker calls for Planner review; INVENTIONS #101–#106):** (a) **Heat-4 rows for non-snakes:** Phern and the Thenya get a *Heat 4* row that says "They come for nobody" and points to their card's existing *At heat 4* line, rather than a target the book doesn't support (both are printed as nobody's snake). (b) **"Every visible snake clock advances by one"** (DESIGN §2.2 option 7) is read as the heat clock: a chapel Short Rest gives one heat to every faction whose line the table has been shown. (c) **Rosters capped by printed headcounts:** S7 takes all four knives (800, Low), S9 three a side (900), S13 Draunel and two duelists (1,100, the line's own "two of his duelists"); S1, S2, S5, S6, S8's dark half, S11 and S12 cannot reach the §2.2 targets without new people and keep their sums (owner question W1 in TASKS). (d) **The CR question (L-016):** SRD 5.2.1 has no CR-building procedure, and the 2014 method is not ours to use, so the five blocks keep their printed CR; 09 *Running the Snakes* says they read a step generous and that each card's play line is the correction. `bestiary_check` unchanged. (e) **Morale after midnight** moves to "half down" where a card's trigger was the first foe (S12, S13); S3, S5 and S8 keep their own printed triggers, which were never first-foe. (f) **The potions** go in one room already described, the kitchens (B10), as a remedy box: one likely place for a party that explores. (g) **T6.17 (TP57):** the sims keep the old settings as `--legacy-dial` so the WP5 tables reproduce; `risk_dial` keeps T6.2's id although the dial is gone. (h) **Lethality (owner question W2):** the heat-4 finish, a Sharp rule TP57 kept, is what makes the re-sim's after-midnight deaths high (S13 1–2% → 14–27% at heat 4).
  - **TP61 (W2; the heat-4 finish is cut):** no snake deliberately finishes a downed character, at any heat. Downed characters use the ordinary 5e dying rules, and the crowd rule still does not reach snake fights. Heat 4 still means the line comes for the party in force (the T6.3–T6.4 rows). Re-sim target: S13 at heat 4 back to about 1–2% deaths. This supersedes the TP57/TPN-35 "a snake at heat 4 finishes a downed character who crossed it". The Uninvited's threat rule and the Focused Attendant are unchanged.
  - **TP62 (W1; printed headcounts stand):** no hired swords are added. S1, S2, S5, S6, S8's dark half, S11 and S12 keep their printed rosters and honest labels (Low or below). Before midnight the fights are survivable scenes with outs.
  - **TP63 (the remedy box; owner-approved new canon):** one Potion of Healing per character, in a remedy box in the kitchens (B10), as WP6 wrote it (INVENTIONS #101–#106).
  - **TP64 (the palace brief's §7):** apply docs/REVIEW_oraga_palace_architecture.md in full: all 13 changes with the reviewer's wording, the §1.4 plan-collision fixes and the non-§7 findings. Tag the 15 items approved. Still open for the owner: masks on staff and guards, the Bought at the postern and kitchen gate, the Root's glow after midnight, and whether Gate Street is inside the district walls.
  - **TPN-51 (WP7, Worker calls for Planner review; INVENTIONS #107–#115):** (a) **T7.3 garden doors:** the Post holds both sets and the Hollow Shadow-Steps to whichever set is tried, so no leak is added (a leak at the unwatched set would reopen L-026). "The one open door" is the gallery-side service door on the Court floor (S11); "the service doors" are the galleries' way into the passages (the printed B3 → B10). After he turns east the crowd goes for the front gate (Clock step 4) and into the gardens only if somebody leads it there; that keeps the Crossing's "dark, empty terraces" as the default and makes TP9's Witnessed reward a deliberate act. (b) **T7.20 S4 in Movement V:** the doors hold four; two come at the party and two keep the doors, so S4's roster and budget stand. (c) **T7.19:** a forced wing's four at midnight come off the dais (five there), since the nine are fixed. (d) **T7.17:** the endings live in a numbered table (Table V–8) rather than a box, because boxes may not carry read-aloud; the Last Rite row is omitted (TP43), and the drawer row is the wardens' map record (TP38). (e) **T7.23:** `crowd_rule_scope`'s forbid of "no snake finishes a downed character" was dropped (TP61 made it true); the sims keep the finish as a legacy switch and add `ChainWP6.tp61()`. (f) **T7.15** and **T7.17's dream line** went into the Facets edition too (canon route; narrative line), though the tasks listed 5e files only.
  - **TPN-52 (WP8, Worker calls for Planner review; INVENTIONS #116–#119):** (a) **T8.1 geometry values** (`facts.yaml` `maps` block and the facts `gallery_geometry`, `second_floor`), taken from the palace brief §1.4–§1.5 and §7 items 4 and 9 (TP64) wherever the printed text is silent: the galleries are a mezzanine over a 20-ft floor-level aisle; the B4 double door and S11's 5-ft service door open from the west aisle at floor level (at 56 and 96 ft from the main-doors wall, the old map positions); two gallery stairs, one in each aisle at the main-doors end, rise 12 ft (the brief's "south corners", not USABILITY's "one at each end"); the musicians' gallery is 15 ft deep over the main doors; the high gallery about 30 ft up; the galleries run the full 140 ft and so overlook the dais. **Rail drops:** the task asked for "one rail-drop value (12 or 10 ft)", but the two printed values are different rails and both stand (gallery rail 12 ft, card S1 and chapter V; terrace balustrades 10 ft, cards S6, S9 and chapter V). The third rail, the garden walk's over the upper terrace, takes the brief's about 8 ft (TP64), and each map's legend now names its own rail. **S10:** "second floor" is gallery level in the American sense (TP64), the window sill about 3 ft above the +12 floor and the garden about 5 ft below the Court, which adds up to the card's printed 20 ft; the dark wing (B8) is on the same storey with no door to the galleries. (b) **T8.2 sightlines:** the slingers' Movement III view of the wing corridor is cut, not moved (no place in the printed geometry gives a clear view of the double doors from where guests stand; they now "time the guard change on its doors"); their Movement II walk goes by the east doors and the stair, the printed route (04 B9), because the east gallery has no door to the cleared corridor (brief §7 item 4). The toast sightline is kept by saying the galleries look down on the dais. (c) **T8.3 overview:** VIII–1 is redrawn as a small-scale plan at the brief's block coordinates, so its caption says "a small-scale plan" instead of "not to scale", and B13 is a marker in the garden wing at terrace level (the brief draws only its door). The two door ward-points flank the main doors inside (the Hollow's post); the brief is silent, so it now carries the placing as [MAP]. The brief was also brought up to the printed text: its public stairs are tagged printed (05 General Features), and its block table gains the two gallery stairs, the musicians' gallery and the door ward-points as drawn. (d) **T8.5:** the ledger's wording, as given.
  - **TP65 (T7.13; the Tithe's carriers and the midwife):** the owner rules: "Just Corval is sufficient, Raunu knows too." The two Tithe ministers are cut as carriers. The Tithe of Hands lives whole in **two heads: Raunu's and Corval's**, replacing "exactly three heads: Minister Corval's and two ministers'" everywhere, in both editions. The ministers are not placed on any table. Generic "ministers" (B4's screen, Callun's "Raunu's ministers call it…", Vorlain's lines) stay as background. The **midwife** is approved as proposed in the LOG's T7.12 block: behind Veier's door all night, down the garden stair with the household at midnight, met by no character, and her fate after that unstated (06 "gone by dawn, never found").
  - **TP66 (S12; the knives go for Corval):** card S12 now targets **Corval**. At Circle heat 3–4, the Circle's two hired knives catch him in the kitchens and service passages as he leads his household out (TP58), and try to carry him off, paid on delivery. Saving him saves the Tithe, since Raunu usually dies at midnight; if they get him out, the Circle owns the Tithe by dawn. The card moves from the burning banquet gallery to B10, the kitchens and service passages. Its retitle, map key, Tables VIII–2 and VIII–5, Table V–8 ("Corval and the ministers" becomes Corval and Raunu), and the 09 Circle line rows follow. He still never meets Vell.
  - **TP67 (art direction; the brief's open questions):** (1) the household staff, Corval and the honor guards wear one simple matching house half-mask in the livery colors, never plain gray; (2) the Root is not drained at midnight and still glows rose afterwards; (3) Gate Street lies inside the Boranis district walls. (2) and (1) touch play, so the module should say them where it describes the Unmasking or the Root, and the household's dress; this is queued for a module task. Still open: the back gates. The owner chose "unwatched", but the printed S3 has twelve Blades "holding the perimeter" (09:919–920), so the choice is being re-asked with that fact.
  - **TP68 (the back gates; supersedes TP67's open item):** nobody stands at the servants' postern or the kitchen-yard gate after midnight, but four Blades of the Bought's printed twelve-man perimeter are outside each (09 S3 Outs). Corval's household (TP58) reaches the kitchen yard and is held there by the perimeter, alive and counted. Movement VII's "outside" is the kitchen yard, inside the walls. S12's knives can't simply walk Corval out through the gate: they have to bargain or fight past the Bought, which buys the party time to catch them.

### Art direction and description refinements (2026-10-25)
  - **TP69 (Master Vell's look; owner's description, both editions plus the brief):** very tall and built like a tank, with old battle scars; well dressed and warm-seeming, but plainly a man it would be a mistake to cross. The sword is large, but he is big enough that it doesn't look ridiculous. Two portraits: the **working coat** (Oraga night: dressed well but for movement, the wrapped sword on his back) and the **formal coat** (when he expects no danger: formal but not noble, the sword hidden in a large musical instrument case). His printed unmemorability ("never once interesting to look at. That is not luck") stands: it is the pressure he puts on minds, not his looks. Module 07's header gains the build and scars; the instrument case is one sentence in *The sword*.
  - **TP70 (the Radiant's and the Hollow's masks, art only):** the owner found them too close. All three stay gray and unornamented (printed), and differ by surface, shape and light: the Wept soft matte porcelain, oval and downcast; the Radiant a true mirror, long, narrow and lifted; the Hollow dead-matte charcoal-slate, broad, flat and level, taking no light.
  - **TP71 (the Unmasking and big Court scenes, art only):** frame for the room's size. At the drain the room goes nearly dark, lit only by a faint failing pink from the crystal, with the crowd as near-silhouettes: eerie but legible. No warm candlelit faces.
  - **TP72 (the study's great table, art only):** it must read as a section of a long coast, not an island. The shoreline runs the table's full length and exits both ends, with land rising inland on the west, sea on the east, and a ragged surveyed shore. The mist-lines are nested bands offshore, the newest farthest out (record lows, 02). No writing.
  - **TP73 (the two-family orrery; module text, both editions):** both lines grow from the one darkened root with the burned-out name, diverge, run apart for generations, and cross only once, at the newest point, where Raunu and Veier meet. This replaces "intertwining as they descend … converge toward a single darkened junction".
  - **TP74 (the crystal's color, art only):** generated images came out light pink and fairy-like. The glow is a deep, dusky purple-pink (magenta into violet), glowing out of darkness, with dim rooms and violet-black shadows: eerie, not sweet or "magical". The module's "inside of a shell" is read as a conch's deep throat, not a pale pearly pink. §0.2 now carries use/avoid prompt words, and every lighting line in the brief points to it.
  - **TPN-53 (WP10, Worker calls for Planner review; INVENTIONS #122–#128):** (a) **T10.3 Dassa's armor:** **Scale Mail** (AC 16 with Defense, Disadvantage on Stealth checks), not chain mail: both validate in `pregen_check`, but scale mail keeps the printed AC 16 that 11's intro, the sims (`skirm.py`) and every fight table already use, and it is within the Fighter's 155 GP option. The charges go to one common charge each (the SRD's one Common item for a character starting at 2nd–4th level): Serane *A Veil of Quiet*, Pello *Steady Light*, Andra *A Held Image*, Dassa *A Chime at a Threshold*, Ilesse *A Sealed Door*; the Facets edition's kits are unchanged. (b) **T10.6 the Gift Knack:** it gives no Advantage on a crystal distraction of the Attendant, because the check is about the Attendant's attention, not the crystal; this keeps the S14 sims' odds (they never modelled it) and the Help action as the one route to Advantage. (c) **T10.1:** the noncombatants' save lines are derived from their printed DCs and descriptions (INVENTIONS #122); the ledger's "noticed on DC 13 Perception" became a DC 13 Dexterity (Sleight of Hand) check by the caster, since NPCs make no checks outside a fight. (d) **T10.6 alignment:** Neutral for the three Uninvited and Vell, the book's form for its other human NPCs. (e) **T10.4:** all three grapples use the shield arm (each block carries a shield), stated as a block exception.
  - **TP75 (Raunu cannot be charmed):** Raunu has Condition Immunities: Charmed (chapter X line). His secrets stay behind the DC 25 wall.
  - **TP76 (alignment of the Uninvited and Vell):** **Unaligned** for the Wept, the Radiant, the Hollow and Master Vell, replacing T10.6's "Neutral": they serve errands, not morals, and it keeps them unexplained.
  - **TPN-54 (WP9, Worker calls for Planner review; INVENTIONS #129–#134):** (a) **T9.2 runtime:** no three-player runtime had ever been measured, so Table I–1's new minutes (5 h 10, VI 70) come from the usability audit's three-player walk, at the low end of each range because the cut list is used; replace them with a real table's times after the first human session. (b) **T9.4 N28:** the Prickle gives the direction of an unseen attacker and nothing more; the attacker keeps its Advantage. (c) **T9.1:** the honest full read is 210 minutes, so the box offers a 60-minute path and a five-item "know these" list instead of pretending the whole read fits an hour; the chapter VII contradiction is resolved by T9.5's cues ("skim its two-line cues"). (d) **T9.6 print output is git-ignored** (`conversions/dnd5e/oraga_night/print/` in the root `.gitignore`): the packets are generated from the chapters on every build, so a committed copy would go stale and would need its own no-diff test; the HTML is also 4–5 MB with the embedded maps. The public-room sketch (Handout 4) *is* committed in `maps/`, like the five keyed maps, because chapter VIII embeds it. (e) **T9.7 the DM sheet's "two pages":** made true rather than reworded: the print build sets the sheet in landscape at about 7 pt, and each of Page One and Page Two prints on one sheet (10 pages for the whole DM packet). (f) **T9.10:** the spell lines and "On your turn" lines live in the build, not in chapter XI, which stays the SRD-shaped sheet; no source line in 11 was needed. (g) **T9.11:** the flow page stays out of the DM's path; it is labelled a contributor tool (README, its own header and footer), its provenance footer is gone, and its references now print as chapter and section names. (h) **Print safety:** every packet is checked before it is written: no repo paths, no INVENTIONS, no private-canon word (the hashed denylist the canon guard uses) and, for player material, no DM-only name or DM line; a packet that fails is not written.
  - **TPN-55 (WP11, Worker calls for Planner review; INVENTIONS #135–#136):** (a) **T11.2 "Midnight Order" not adopted:** the Midnight Clock is named across 01, 05, 08, 10, the flow page and the tests, and 05 already says "the night runs in this order"; the chapter I glossary says "Despite the name, it is a numbered list" instead. (b) **T11.9 DC ladder names kept:** 01 already explains that the tier names are the module's own and why 15 splits into 13 and 15; renaming Standard to Medium would put one SRD label on two DCs, and no check in the body prints a range. (c) **T11.2 "Fracture tell"** is the written name wherever an Uninvited's tell is meant (05 *The Fractures*, Table V–6 *Fracture Tells*, 01 prep box, 08 tracker, 09 Church line); snake tells stay "tell", and the glossary says they differ. (d) **T11.9 the Church's favor** defaults to one, two if the character also gave Kovaun something true about the gray masks to file (the Church line's printed −1 heat trigger), replacing "larger at your discretion" in 06 and 02. (e) **T11.7 similes kept:** Vorlain's "the way other men pocket coins" and the mews omen's "the way a forest does"; read-aloud similes and the Hollow's printed tell were out of scope. (f) **T11.10:** the speech-habit draft (`docs/DRAFT_oraga_speech_habits.md`) carries example sentences for the owner's ear only; TP22's "no sample quotes" governs what T11.11 prints.
  - **TPN-56 (T6.5, Worker call; INVENTIONS #137):** with the dial gone (TP57), the drop cost is one rule: the DM picks the cost that fits the fight, or rolls a d4 on Table IX–4. The four entries keep DESIGN §2.2 option 2's list and use only printed things: a crystal charge or a carried agenda object (Agenda 4's ring, Agenda 5's soul-crystal), the Movement structure (*Held* misses the rest of the Movement, wakes at the start of the next), the dawn inquest (06), and chapter IV's gatehouse cell. *Held* and the cell both follow the cell's Movement V rule (wake as the lights die). Before midnight a drop still never kills.
  - **TP77 (T11.11, the speech habits):** all nine habits in docs/DRAFT_oraga_speech_habits.md approved, printed as one **Speech habit:** line each in chapter VII, both editions. The example sentences stay out (TP22). Essin's "forgettable on purpose" is cut, replaced by his habit; Tavva's stays; Vell's unmemorability stands (TP69).
  - **TP78 (the Church's favor, Agenda 2):** one favor, or two if the character also gave the Prelate something true about the gray masks (INVENTIONS #135), approved.

### Personal beats: Agenda 6, the Gate at Midnight (2026-10-25)
  - **PB1 (the hiring):** (a) Agenda 6 gets a **short prelude scene** for the DM to play one-on-one before the session, or aside at its start, printed beside Agenda 6 in chapter II: a meeting in the city, a heavy purse of old coin, the instruction, and afterwards the character remembers the voice, the coin and the size of the hand, but not the face (Vell's printed unmemorability). There is no written note, because only the Church writes. (b) "Given what they need" is **a plain, newly cut iron key to the river gate**, handed over with the coin. (c) **A nag all night:** whenever the character sees the tall factor, a DC 25 Wisdom (Insight) check tells them they have met him before and can't hold why. This is the printed "someone is editing you", made personal. The party still never meets Vell except at the Crossing (TP40, TP41).
  - **PB2 (during the ball):** (a) The instruction becomes "unlocked before the midnight bell, and not before the Dead Dance". The character slips out under the lowered lamps in Movement V, unlocks the gate, and can be back in the Court for the Unmasking. Vell's Movement V visit confirms it, as printed. This replaces the card's "at midnight. Not before." (b) No added pressure beats: the guilt is the player's to roleplay.
  - **PB3 (midnight):** (a) No new DM nudge. Locking the river gate behind the boat stays a row in Table V–4 (trick 4: no check for the character with Agenda 6, who now has the key). (b) Refusing, reporting or forgetting carries no penalty and no payoff, as printed: Vell opens the gate himself, and the character simply doesn't get the Inspiration, the XP or the boat's sentence.
  - **PB4 (the payoff and dawn):** (a) **The face stays, once.** When Vell looks back from the boat and speaks his one sentence, the pressure lifts. For that moment the Agenda 6 character sees him plainly and knows him as the stranger with the coin, and it is the one face from the night they remember all their life. This applies only when that character earned the sentence. (b) **Nobody connects it at dawn.** No one searches a guest; the key and the old coin are the character's private proof, a keepsake and a hook for a sequel.
  - **PB5 (prelude text):** the Agenda 6 prelude read-aloud is approved as written, including "broad as a doorway" and "still bright where the file bit" (INVENTIONS #138).

### Personal beats: Agenda 2, the Prelate's Question (2026-10-28)
  - **PA2-1 (the hiring):** Agenda 2 gets a short prelude scene, played one-on-one before the session, printed beside Agenda 2 (02; F/03). It is built from Kovaun's printed habits: she names the character by name and station first, asks the question, and repeats their acceptance back once. **Nothing changes hands**; the favor lives in her memory.
  - **PA2-2 (during the ball):** **Raunu always summons the Agenda 2 character**, with no angling check (04 and F/04 Movement III; the catch's "a summons you must earn" becomes "a summons"). No Movement IV check-in is added.
  - **PA2-3 (the deadline):** the judgment can be delivered **before midnight or at dawn**. A dawn judgment, informed by what the character saw at midnight, completes the agenda and pays the favor, but comes too late to cool the Church's line. (The owner's option said Kovaun "waits outside"; 06 seals the guests inside until midday, so the text says "among the survivors" and names no place.)
  - **PA2-4 (the payoff):** **she repeats it back** once, word for word, and names the debt. Nothing is written. The module still never answers the question.
  - **PA2-5 (prelude text):** approved with the second "Honest" sentence cut (INVENTIONS #139).
  - **PA2-6 (Facets typo):** F/07 Kovaun's secret "whether the man who returned is *the man who returned*" was a typo; it now reads "the man who left", matching the 5e edition and both cards.

### Personal beats: Agenda 4, the Cousin's Errand (2026-10-30)
  - **Context:** the owner's table uses player-built characters; the chapter XI pregens are examples only. A player carries Agenda 4 as Taven Olmarin (an Orthaen Lore bard on Raunu's own card, then hired by the Thenya). His sheet is `conversions/dnd5e/oraga_night/player_characters/taven_olmarin.md` and is **not written into the module**. The fit review found that Agenda 4 needs no change for a talker: the door scene has no check, and Performance is already a summons angle and a Radiant trick.
  - **PA4-1 (the hiring):** a one-on-one prelude with Maiven beside Agenda 4 (02; F/03), built from her printed manner. The ring is the object the character carries.
  - **PA4-2 (the message):** the words are printed for the first time, beside the prelude and on card 4 (both editions), approved as written (PA4-5).
  - **PA4-3 (midnight):** Veier comes to the Agenda 4 character's voice. In Table V–4, trick 5 (the service door) needs no check either way, and trick 8 (the wrong stair) needs no check: at their word she goes silent. The Facets edition says it in lore.
  - **PA4-4 (dawn):** Maiven's trust is believing them. If she lives and the Agenda 4 character tells her what Veier said and what they saw at the river, she takes Veier's words home to the Thenyan chief instead of searching the city (06, 05's Thenya paragraph and Table V–8 row; F/06). Otherwise the printed line stands.
  - **PA4-5 (text):** the prelude read-aloud (with "holding her temper down with both hands") and the message are approved as written (INVENTIONS #140). Taven's sheet is committed beside the module, unlinked.

### The 2014 conversion and the four-player baseline (2026-11-01)
  - **Context:** the owner's table plays 2014 rules with four players. The 5e edition was written against SRD 5.2.1 for three players. BRIEF, DESIGN, TASKS and LOG are in `docs/*_oraga_5e_2014.md`.
  - **Scope (owner):** a full 2014 conversion of the 5e edition: stat blocks, pregens, rules terms, licence (SRD 5.2.1 becomes SRD 5.1) and encounter math. The Facets edition is untouched.
  - **Baseline (owner):** four 4th-level characters. Every card carries One, Three, Five, 4@3rd, 4@5th and Nastier lines, each with a total.
  - **Yardstick (owner):** the 2014 DMG adjusted-XP method, checked in design against Xanathar's multiple-monster ratios. The book prints only results: each card's "*N XP; adjusted M for four: Band*", and the party thresholds in Table IX–1. It never reprints the DMG multiplier table or Xanathar's tables.
  - **R1 styling:** keep the Title Case rules terms (Advantage, Hit Points, Short Rest, the Prone condition). Only the rules change.
  - **R2 targets:** SRD 5.2.1 "under Low"/"Low" fights become 2014 Easy–Medium; "Low–Moderate"/"Moderate" become Medium–Hard; the Attendant becomes about 1–1.25 × Deadly. Where a single foe had no other lever, its block moves: **the Attendant is CR 6, 144 HP** (2,300 XP, 1.15 × Deadly for four).
  - **R3 2024 support:** short "At a 2024 table" notes. There is one box in chapter X, with lines in chapters I, III and XI.
  - **R4 the gift:** a bonus feat at 1st level. A table using the PHB variant human gives the gift on top of the variant's feat. Ungifted characters take no feat.
  - **Defaults taken:** branch `feat/oraga-5e-2014`; local tag `oraga-5e-2024` pins the 2024 edition (never pushed); tools converted in place.
  - **Notes for a later pass:**
    - (a) The S14 play-note odds come from the research simulator run with the 2024 pregens at the new HP. Re-run once the harness models the 2014 pregens.
    - (b) Table I–1's minutes are still the three-player budget, and chapter I says so. Replace them with a real four-player table's times.

### Map building, `mapgen` (2026-11-13)
  - **Context:** `docs/BRIEF_mapgen.md`, `DESIGN_mapgen.md`, `TASKS_mapgen.md`. The owner wants to describe a map and have Claude build it as a GIMP-like pipeline, for battle maps first and region/city maps later.
  - **M1 architecture:** a declarative recipe (YAML, coordinates in feet) runs on a deterministic numpy/Pillow/scipy/shapely engine, and Claude authors the recipes through a `/build-map` skill with a render → look → revise loop. Rejected: image generation (no scale, no walls), adopting a random generator such as dungeongen or watabou (no authored layouts), raw SVG (no noise or fields), and headless GIMP (fragile; not installed).
  - **M2 output:** PNG plus Universal VTT (`.dd2vtt`) plus `meta.json`. Walls and portals come from the same geometry that paints them, so they can't disagree.
  - **M3 first pass:** battle maps (owner: "pick whichever is easier to scope"). Region and city maps reuse the engine in Phase 2.
  - **M4 canon proof:** the Crystal Court, not B7, because B7 has no canon dimensions. Recipes for canon places may only draw what the text or `facts.yaml` states.
  - **M5 quality bar:** seven comparator maps from the owner's own WotC packs (Redbrand Hideout, Cragmaw Hideout, Thundertree, Carnath Roadhouse, Dragon Hatchery; Phandalin and North Sword Coast for Phase 2). They're used only as yardsticks: numeric metric bands plus a side-by-side rubric. Never copied, traced or committed; only paths, scales and numbers go in the repo, and tests skip when the packs are absent.
  - **M6 dependencies:** planned `opensimplex` was dropped (pure Python without numba: ~30 s per octave at 2000²); noise is a vectorised numpy Perlin in `mapgen/noise.py`. Declared in `software/requirements.txt`: numpy, scipy, shapely, Pillow, contourpy (all permissive).

## DM suite (2026-12-15)

The owner chose remote-only play, an own tabletop, self-hosting at home, and the Val'loh campaign first.
The suite is a new application, `software/dmsuite/`, beside the Facets app rather than a retrofit of it. It
keeps authored content as Markdown in a private campaign folder, live state in SQLite with an event log, and
enforces visibility on the server. Reasons, rejected options and the phases are in `docs/BRIEF_dm_suite.md`
and `docs/DESIGN_dm_suite.md`.

## DM suite Phase 2 (2026-12-16)

- **P2-D1. The map is drawn in SVG, not PixiJS.** D-S5 chose PixiJS for smooth large maps. Phase 2's map
  has one image, a grid, about 30 tokens, a few drawings and fog rectangles, which SVG handles easily.
  SVG elements can also be clicked, styled and found by Playwright, while a WebGL canvas would force the
  tests to work in raw coordinates. Revisit if the Phase 3 performance check (140x100 ft, 30 tokens,
  six players) fails.
- **P2-D2. Table state is fetched, events are notices.** A client gets its scene, tokens, fog and
  tracker from `GET /table`, already projected for that viewer, and applies table events as they come.
  On reconnect it fetches again, since that's simpler and safer than replaying table events from the
  log. Table events still go in the log, for the session record.
- **P2-D3. A new audience, "players".** Some events need one version for GMs and a cut-down one for
  everyone else. They're sent as two events, to "gm" and to "players" (every non-GM member). For anything
  tied to a scene (tokens, drawings), the players' copy is a bare `table.changed` notice with no content,
  and each player fetches their own projected table. That way nothing from a scene a player isn't shown
  reaches them (amended 2026-12-16 after review K1, which found token names and positions from other
  scenes in players' events). Initiative isn't tied to a scene, so its players' copy carries the
  projected tracker.
- **P2-D4. Map art under manual fog is sent whole.** Fog hides it on screen only, as in most VTTs.
  Tokens, drawings and handouts under fog are filtered on the server. Masking the image per player can
  come with Phase 3's vision if the owner wants it.
- **P2-D5. Assets live in the data folder by hash.** Imported maps and token art are copied out of the
  campaign folder into `<data>/assets/<sha256>`, so a scene keeps working if its source file moves, and
  the browser caches each image for good.
- **P2-D6. A per-user audience, "u:<id>".** It reaches one user and no one else, GMs included. The
  initiative tracker covers the whole campaign, but each player may be shown a different scene, so each
  player whose view changed gets their own copy, cut to the combatants on their scene. Phase 3's
  per-player vision will use the same audience.
- **P2-D7. What players see of initiative.** Players see every visible combatant's place in the order,
  their party's initiative numbers, and whether a monster has rolled, but not a monster's number (review
  N4). A GM's roll for anyone but a PC is secret. When a combatant a player can't see holds the turn,
  the player sees that combat is running but no current turn (review N5). That tells them something is
  acting, which most tables say out loud anyway. Name-only entries (a lair action) are visible to everyone.
  A hidden ambusher needs a hidden token.

## DM suite Phase 3 (2026-12-16)

- **P3-D1. Each player sees what their own tokens see.** A player's view is the union of the vision of
  the tokens they control (their PC and any token naming them as a controller), so a split party sees
  different things. Any area the GM reveals by hand is added to it, which covers scrying, a map the
  party was given, or a room lit from outside. A player with no token on the scene sees only what the GM
  revealed. Dynamic vision is a per-scene switch, so outdoor and social scenes can stay on manual fog.
  GMs can view the table as any player. Rejected: shared party vision, which most groups using a VTT
  find spoils splitting up and scouting.
- **P3-D2. Light decides what can be seen, not Perception.** A scene's ambient light is bright, dim or
  dark, and each light has a bright and a dim radius that walls block. A creature sees anything in its
  line of sight that is in bright or dim light, and darkness within its darkvision. A blinded creature
  sees nothing. The difference between bright and dim is drawn on the map, but disadvantage on
  Perception in dim light stays with the DM. Mapgen `.dd2vtt` lights give one range, read as the dim
  radius, with bright light to half of it.
- **P3-D3. Explored areas are stored per player and scene.** They're updated when something changes
  vision (a token moves, a door opens or closes, a light changes, a wall is edited), on the same write
  that changes it, so `GET /table` only reads. They're simplified to a small tolerance so they stay
  under the manual fog's point limit, and a GM can clear them.
- **P3-D4. Walls stop players' tokens.** A player's move is checked for a grid path that crosses no
  wall, window or closed door, within the straight distance plus half again, so a move round a corner
  in one drag still works. GMs move freely. Without this a player could drag a token through a wall
  and see the other side.
- **P3-D5. Map art is still sent whole** (P2-D4 stands). Walls, lights and the geometry behind fog
  stay on the server, and players get only their vision and explored polygons and the doors inside
  them. Cutting the image per player is left for Phase 5 if the owner wants it.
- **P3-D6. The server judges attacks.** An attack card names a target token the roller can see, and
  the server marks it hit or miss against the target's AC. Everyone sees the result, and GMs also see
  the AC. Advantage, cover and other modifiers stay in the roller's hands, through the dice notation and
  the modifier box.
- **P3-D7. Who applies damage.** GMs apply damage to any token. A player applies damage only to their
  own PC, which covers a trap or a fall the DM narrates. Resistances, immunities and vulnerabilities
  come from the stat block for monsters and from new sheet fields for PCs, and the DM can override the
  multiplier per application.
- **P3-D8. Which tokens an area hits.** A token is in an area if the template covers the centre of any
  square the token occupies and a straight line from the template's origin to that point crosses no
  wall. This matches the fog rule from Phase 2 and the DMG's grid guidance closely enough for play.
- **P3-D9. Saves are rolled where the numbers live.** Monsters' saves roll on the server from the stat
  block, with the bonus and roll shown to GMs. Players roll their own PCs' saves from a prompt, and the
  GM can roll for a player who isn't there. Players see each visible token's success or failure.
- **P3-D10. Condition timers live in the initiative tracker** (T3.14). The condition itself stays where it
  was, on the token or the sheet, and a timer only says when to take it off: after a number of a named
  combatant's turn starts or ends, or on a save at the end of the affected combatant's turns. "N rounds"
  counts the ends of the current combatant's turns. A combatant's turn starts and ends at most once a
  round, so a delay (which doesn't end a turn) never counts twice, and stepping back with Previous
  undoes nothing. A timer tied to a combatant who leaves the tracker is dropped, and so is every timer
  when combat ends. The condition stays in both cases and the GM is told. A condition taken off by hand
  drops its timer.
- **P3-D11. Save-ends conditions and concentration checks are group saves with one token** (T3.14,
  T3.16), so players roll them from the same prompt as any other save and monsters roll on the server.
  The save carries a link: a success ends the condition, and a failed concentration save ends the
  concentration.
- **P3-D12. Death saves follow the 2014 rules**, which the owner's table plays. A PC dropped to 0 HP
  gains Unconscious. Players roll their PC's death save on its turn, once a round, while combat runs;
  GMs roll any time, without the once-a-round limit, to cover a missed or out-of-combat save. The sheet keeps the successes, failures, and whether the PC is stable or dead.
  Regaining HP from 0 clears the count and Unconscious. Only GMs can heal a dead PC (a raise-dead spell
  is theirs to rule on).
- **P3-D13. Concentration is stored where the token's numbers are:** on the sheet for PCs and on the
  token for everything else (migration 0008). Damage asks for a CON save at DC 10 or half the damage,
  whichever is higher. Dropping to 0 HP or gaining an incapacitating condition ends it without a save.
  Players see what a PC concentrates on, but nothing of another token's concentration.
- **P3-D14. Players get a simplified copy of their vision; the server decides on the exact one.** The
  vision, explored and revealed shapes in `GET /table` are simplified to 0.02 squares and rounded to
  0.001 before they're sent (`view.to_wire`). Which tokens and doors a player gets is still decided on
  the exact polygon, so the simplification can't leak a token, and the explored memory was already
  stored at that tolerance. Sent whole, a mapgen cave's view was about 170 KB a player a refetch, made
  mostly of corner pairs a millionth of a square apart. The explored memory also skips an update when
  the new sight lies within 0.05 squares of what's already known, which is less than its own
  simplification moves the edge. P2-D1 (SVG drawing) stands: with shapes under 1 KB, drawing isn't the
  bottleneck.

## DM suite Phase 4 (2026-12-18)

- **P4-D1. A session is a row, and events say which session they belong to.** Today the event log is one
  stream per campaign. A session gives it start and end marks, a number and a plan, so the record (T4.11)
  can cut the log by session without guessing from timestamps. One session runs at a time per campaign.
  Events written while none runs (prep, a player editing a sheet between games) have no session and
  still go to the live feed. Rejected: sessions inferred from gaps in activity, which breaks when a DM
  preps on game night.
- **P4-D2. Session plans are files in the pack folder; ticks are live state.** A plan is authored
  content, so it follows D-S2 and D-S12: Markdown with front matter beside the encounters, editable in
  any editor and kept in the owner's private git. It refers to the book by link and never copies book
  text, and the NPC quick reference is read from the linked entry when the page loads. Scenes are
  referred to by name, since they're database rows, and a name that no longer matches is reported.
  Checklist ticks change during play, so they're kept in SQLite keyed by the item's text.
- **P4-D3. Roll tables come from the pack, the book and the SRD, and nothing is copied.** The DMG's
  random tables (treasure, weather, names) aren't in SRD 5.1, so the suite ships none of them. The
  campaign brings its own as YAML in the pack, or as ordinary Markdown tables in the setting book, read
  in place like every other book entry (D-S12). The SRD's own tables, such as the madness effects, come
  from the rule sections already bundled. Rolls are made on the server so a secret roll never reaches a
  player's browser, and a roll is secret to the GM by default. Showing a roll to the table counts as the GM revealing
  that result, even when the table sits in a `:::secret` block of the book, so such tables are marked secret
  on the DM screen. Players get only the table's name, the die, the number and the result (review R1, R9).
- **P4-D4. In-world time counts minutes, and weather is the DM's call.** Rests, travel and torches run in
  hours, so the calendar's day count gains minutes. The suite doesn't simulate weather. The DM sets it
  by hand or rolls the table the campaign names, and everyone sees the result with the date.
- **P4-D5. Rests follow the 2014 rules and are called by the DM.** A long rest restores what the PHB
  says it does (all HP, half the hit dice, slots, resources, one level of exhaustion), and a creature at
  0 HP can't benefit from one. In a short rest each player decides how many hit dice to spend, one at a
  time, as at the table. Players can't call a rest themselves, since the DM decides whether there's time
  and safety for one, and the rest advances the clock by 1 or 8 hours.
- **P4-D6. Loot is a parcel the DM awards.** The suite doesn't generate treasure hoards (that's DMG
  material). It helps the DM split coins and move items onto sheets, which is the bookkeeping players
  skip. A remainder that doesn't split evenly is the DM's to place, as most tables do it.
- **P4-D7. XP or milestones, per campaign.** The owner's table levels by milestones (owner, 2026-12-18),
  so `advancement: milestone` is the default. XP stays supported, since many tables switch, and
  `campaign.yaml` chooses. XP thresholds are the 2014 Character
  Advancement table from SRD 5.1. Encounter XP splits evenly among the PCs the DM picks.
- **P4-D8. A player's record holds only what they saw.** The timeline and journal are built from events with the
  same audience check as the live feed, so a whisper, a secret roll or a GM-only event never appears in
  a player's record, even after the session, while the GM's timeline holds every event.
- **P4-D9. Players' journal notes are private to the player.** The GM can't read them. That makes the
  notes a place to plan a scheme or record a guess without the DM seeing it, as a paper notebook
  would. The DM's recap is theirs to publish when they choose.
- **P4-D10. Levelling stays open; the suite says when a level is due (2026-12-18, T4.10).** A granted
  milestone level, or XP past the 2014 threshold, shows on the sheet, in the Level up preview and on the
  GM's party list, and taking a level uses up one granted level. Players aren't locked out of Level up
  when none is due. Many tables level between sessions or by a word from the DM, and the six existing
  level-up flows assume a player can level their own PC. Only the GM sets `xp` and `levels_granted`.
- **P4-D11. A short rest's benefits arrive when the DM calls it (T4.8).** Pact slots and short-rest
  resources come back at once, the clock moves an hour, and a short-rest window opens in which players
  spend hit dice one at a time until the DM ends it or calls another rest. Waiting an hour of real time
  isn't useful, and the window keeps hit dice from being spent outside a rest. Encounter files gain a
  `loot:` list of lines (coins like `12 sp and 30 cp`, or items with an optional count), which the loot
  builder reads alongside typed lines and roll-table results.
- **P4-D12. The record keeps what was shown when it was shown (T4.11–T4.12).** An entry the DM reveals
  and later hides stays in that session's timeline and journal, the way a player remembers what they
  saw. The live codex still hides it. A planned session has no timeline or journal for players, since
  its events can't exist yet and its title stays private until it starts. The GM's journal works like a
  player's, covering their own notes and any PCs they own, and no one reads another member's notes.

## DM suite Phase 5 (2026-12-18)

The owner asked for every Phase 5 item, in the order the DESIGN lists them (2026-12-18).

- **P5-D1. Maps render in a worker process, one at a time, from recipes in the pack.** A recipe is a
  `*.map.yaml` file anywhere under the campaign folder's `maps/` (the demo keeps its recipes at the top
  of `maps/`), and mapgen writes its PNG, `.dd2vtt` and
  `meta.json` into the `mapgen/` folder beside it, as it does from the command line, so the map library
  (which walks `maps/`) finds the result with no extra step. A full render takes about a minute and holds
  a core, so the server runs one render at a time in a child process with a time limit, and queues the
  rest. The queue lives in memory: a restart drops it, and the DM presses Render again, since a recipe
  always renders to the same map. Render progress is a GM-only event. Rejected: rendering inside the
  server process, where a slow render would stall every request, and a job table in SQLite for work
  that's cheap to repeat.
- **P5-D2. Export writes the scene as it stands, in Universal VTT.** A `.dd2vtt` holds the map image,
  walls, doors with their current state and placed lights, so that's what export writes, from the
  normalized walls (P3) and the scene's lights. Tokens, fog and drawings have no place in the format and
  stay behind. The Foundry check is the importer conformance test mapgen already has (the fields
  `moo-man/FVTT-DD-Import` reads), run against exported scenes too, and an export must import back into
  the suite to the same walls, doors and lights.
- **P5-D3. Audio comes from the pack, and players learn only what's playing.** Tracks are files under
  the campaign's `audio/` folder (MP3, Ogg, WAV, M4A/AAC, FLAC, up to 50 MB each). A scene has a playlist
  the DM builds from them. Playback is live state the server keeps (track, start time, paused, loop,
  shuffle) and every browser plays from that, so a player who joins late hears the same moment. A
  player's browser gets an opaque content hash for the current track and no file names, because a name
  like `the_betrayal.ogg` gives away a plot, and it can fetch only a track that's playing. Volume and
  mute are each player's own. Browsers won't play sound before a click, so players get a one-time
  Enable sound button.
- **P5-D4. Backups are one archive, and restore is a command, never a button.** `python -m dmsuite
  backup` copies the database with SQLite's online backup (safe while the server runs), the asset
  store and, unless told not to, each campaign folder, into one timestamped `.tar.gz` with a manifest
  of SHA-256 hashes. The server can take one a day and keep the last N. The backup folder may not be
  inside the repo checkout, for the same reason campaign folders can't (D-S7). `python -m dmsuite
  restore` checks every hash first, refuses to run while the server holds the database, and won't
  overwrite a data folder that isn't empty without `--force`, which first moves the old one aside.
  Restoring from a web page would let a stolen GM login wipe the campaign.
- **P5-D5. The performance target stays 250 ms; the pass profiles before it changes anything.** T3.17
  measured a median of 265 to 360 ms for a move to settle for six players. The pass keeps that check as
  the judge and doesn't loosen it. If three rounds of changes don't reach the target, the result and
  the remaining options go to the owner.
  *Owner ruling, 2026-12-18:* accepted as it stands after T5.9 (#70). A move settles in a 243–271 ms
  median and 306–333 ms p95 one refetch after another, and 227–262 ms p95 with refetches side by side,
  as browsers make them. The other options (the GM's browser applying token changes in place, more
  server work on sight) aren't scheduled. The 250 ms check stays in `python -m dmsuite perf` as the
  measure for later changes.
- **P5-D6. On a phone, a player can run their character.** At 375 px wide the sheet, dice, chat,
  journal, rules and the codex fit with no sideways scrolling, and buttons are at least 40 px tall.
  The map stays desktop-first: a phone can look at it but the suite doesn't build touch controls for
  tokens or walls. The DM's tools aren't laid out for a phone.
- **P5-D7. Print goes through the browser, from the app's own renderer.** The codex is Markdown rendered
  by the browser's markdown-it, so a print page in the app renders chosen entries with that renderer
  and print CSS, as Oraga Night's print build does with standalone HTML. `python -m dmsuite print`
  saves the same page as a PDF through headless Chromium (Playwright) when it's installed. There are
  two versions. The GM's has secret blocks marked as secret, and a handout prints exactly what one chosen
  player can see, built from the same per-viewer projection as the live codex, so a handout can't leak
  a block the player hasn't been shown.
  *Amended in T5.10:* codex reveals are campaign-wide (every player sees the same entries), so the
  handout is the players' view, not one chosen player's; it's built from the same projection.

## DM suite Phase 6 (2026-12-18)

- **P6-D1. Phase 6 comes from an audit, and the sheet is live.** After Phase 5 the owner asked for a full
  feature audit against the 2014 core books, Xanathar's and Tasha's (personal use, so not only the SRD) and
  a UX audit. The reports cite the owner's books, so they stay in a private folder outside the repo. The
  owner ruled that the suite's character sheet is the table's real sheet, which makes spells, resources,
  features and feats core work. Order: 6.1, 6.2, 6.5 with 6.6, 6.3, 6.4, 6.7. The look comes before the new
  sheet UI so that UI is built once.
- **P6-D2. Book content enters through private packs only.** Importers may read the owner's PDFs. Their
  code is public and carries no book text; their output and any parsed tables go to a private campaign
  folder, and the privacy guard and pre-push scan apply as before.
- **P6-D3. Advantage is a roll mode, applied on the server.** A roll command may carry `mode` (`adv` or
  `dis`). The server applies it to the roll's single d20, and advantage meeting disadvantage cancels, as the
  rules say. A roll with no single d20 refuses a mode. The browser has a sticky Normal, Advantage,
  Disadvantage switch that goes back to Normal after one d20 roll.
- **P6-D4. A critical hit doubles the damage dice, on the server.** A damage card may carry `crit: true`;
  the server rolls twice the dice of every dice term and leaves modifiers alone. An attack card may carry
  its damage (`damage`: expression, type, magical), and the log offers that damage under the attack, rolled
  as a crit when the attack was a natural 20 and aimed at the attack's target.
- **P6-D5. Saving an encounter keeps fields the editor doesn't send.** A PUT without `loot` keeps the
  file's loot. The editor also shows and edits loot lines.
- **P6-D6. Initiative can be typed in.** The GM can set any entry's number. A player can type the number
  for a token they control, once and only while it's blank, for groups that roll physical dice; changing it
  afterwards goes through the GM, as a rolled number does (review N3).
- **P6-D7. One visual system, "lantern and ink".** The suite stays dark, so the map is the brightest thing
  on screen. It gets a warm palette whose text and control contrast meets WCAG AA (4.5:1 text, 3:1 control
  borders and focus), checked by a test that reads `app.css`. Parchment with a serif is for things in the
  world: stat blocks, spells, handouts, codex entries as players see them, print and the roll toast. Forms,
  the log, numbers and rules text stay plain sans on dark, because they're read at speed mid-fight. No web
  fonts are fetched: the serif is a system stack (Georgia, Palatino and their kin), so the app works offline
  and the repo carries no font files. Each area has at most one gold primary button; tabs and tool toggles
  have their own styles. On the Table tab the page uses the full width, with initiative and the log in a
  right rail and the reference tools in a Screen drawer.

- **P6-D8. The sheet derives from choices.** A live sheet has to be right without the player doing the
  arithmetic. The server stores what the player decided and derives the rest from bundled SRD data and the
  campaign's packs, which are read the same way. The decisions it stores are class levels, subclass, feats and
  increases, spells known or prepared, resource spends, attunement, inspiration and level-up choices. Numbers
  a player could get wrong are never typed in, and that includes resource maxima, prepared limits, slot
  counts and racial bonuses. Book content enters only through private packs (P6-D2), so the public repo holds
  the schema and SRD numbers, and its tests use invented fixtures. The alternative was to keep the sheet a set
  of hand-edited fields with a few helpers. That was rejected because the audit found that this is what makes
  the sheet a numbers card no one plays from.

- **P6-D9. Whispers and one-player secrets go through the GMs.** A whisper, a codex entry or secret
  revealed to one player, and a handout shown to one player all carry the audience `gm+<id>`, so the GMs
  see every one of them and the rest of the table sees none. A player's whisper also keeps a `u:<id>` copy
  for the sender. A whisper to a GM is the old "to GM" chat. A spectator speaks to everyone or the GMs, as
  before, and can't whisper to a player (review G14). The alternative was true private messages
  between players, which a GM couldn't moderate and which would need a second audience model.
- **P6-D10. Password resets are the DM's link, not email.** The suite has no mail server and shouldn't
  need one. A DM makes a link for a member (one use, 48 hours, a newer link cancels the older ones), and
  the DM never sees the new password. A link can't reset an admin, or a member who also plays in a
  campaign someone else runs, since that would let one DM take over an account another DM depends on. The
  same rules are checked again when the link is used, and a member's open links are deleted when their role
  or memberships change or they're removed (review G2). The DM who makes a link could open it first and set
  a password of their choosing, so a link is the DM's power over a member's account; the refusal for
  someone who plays elsewhere is what keeps that power inside the DM's own tables. A
  reset or a password change ends every session the user has, open sockets included.
- **P6-D11. The map's grid is a frame on the picture.** A scene stores its square size in pixels (a
  float) and the picture's offset. Changing them moves walls, lights, drawings, fog and explored areas so
  they stay on the picture, while tokens and templates keep their squares. A token the new frame would
  leave off the map moves onto the nearest square inside it, and the GMs are told which (review G4).
  Export to `.dd2vtt` rounds the
  grid and moves the walls to match. The alternative, cropping or rescaling the picture on the server, was
  rejected because it loses pixels and makes the preview a round trip.
- **P6-D12. Timers count minutes played, and the clock keeps its date.** The clock is stored as a date
  (year, month number, day) and a time, and the calendar in `campaign.yaml` only names it and sets how long
  the months are. Timers end on a separate count of in-game minutes, which only moving the clock changes
  (by hand or by a rest). Editing the months or weekdays mid-campaign therefore leaves every timer's time
  left as it was, and the clock shows the same date under its new names. A date the edited calendar no
  longer has reads as the nearest one it has (the month's last day, or the year's last day when the month
  is gone), and the GM's calendar view says so until the clock moves on, which stores the new date. A
  campaign from before 6.9 has no count yet, so it starts from the old calendar's minute count, the unit
  its timers were stored in (6.7 review G11). The first time anything reads the clock (the calendar view,
  the timers, a rest, an advance) the count is stored, inside a write, so an edit made after that can't
  move a timer (review J1). An edit made while the server is down, before 6.9 has ever started on that
  campaign, is read as the calendar the timers were stored in, since the old one isn't kept anywhere. The
  weekday follows the date's place in the edited year, so it can change when month lengths do. A stored
  date with a day of 0 or past its month, which the old parser threw away for the calendar's start, now
  reads as the nearest day (review J10). Two alternatives were rejected.
  Re-basing timers on the edited calendar needs the old calendar kept somewhere, and resetting them on an
  edit throws away running timers. Keeping the clock as a count of days would move the date the GM and
  the players see whenever a month's length changed.

## DM suite Phase 7 (2026-12-22)

- **P7-D1. The last phase goes back to the audit.** The owner asked for the plan to be reviewed, improved and
  finished. Slices 6.8 to 6.11 each took the leftovers of the review before, which kept finding ever smaller
  things in combat and spells while whole P2 rows of the audit had no task. Phase 7 is those rows, and it's the
  last one planned from a desk. No one has yet played on Phase 6, so a real session will say more than another
  audit would.
- **P7-D2. The 2014 encounter table is the owner's file.** The DMG's thresholds and multipliers aren't openly
  licensed, so the code reads them from `encounter_rules.yaml` in the private campaign folder and ships none.
  Tests use invented numbers.
- **P7-D3. Effects are one vocabulary.** Items, feats and features that change a number use the same `effects`
  keys, read in one place, so a new source doesn't need new code. A bonus that depends on play the server can't
  see (a creature within 10 feet, a ring's command word) stays text on the card.
