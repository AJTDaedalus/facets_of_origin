# Review: dmsuite P1 characters (feat/dmsuite-p1-characters)

Scope: `git diff origin/feat/lean-facets..HEAD` under `software/dmsuite` and `software/tests/dmsuite`.
Every finding below was reproduced with a throwaway test using the `world`/`client` fixtures (probe files live
outside the repo in the scratchpad `probe/` directory). Nothing in the worktree was edited.
Checked and found correct: medium armour max Dex 2, heavy no Dex, light full Dex, shield +2, monk (no shield) and
barbarian unarmoured defence taken alone, finesse choice, ranged to Dex, thrown melee weapons to Str, proficiency
bonus, Jack of All Trades on skills (half, rounded down, only without proficiency), multiclass table
(paladin 1 / ranger 1 gives none, paladin 2 / ranger 1 gives [2]), warlock pact table, hit points (first class
full die, average after, Con each level), long rest hit dice, all condition and exhaustion rows against 5e-SRD-Conditions,
version check (done inside `db.write`, so no lost update on PUT or level-up), cross-campaign and cross-owner access.

## H1. Important. A player can read GM-only pack content through sheet derivation

`rules5e/sheet.py:80-86` (`Lookup.get`) calls `packs.index.get(kind, slug, campaign_id=cid)`; `index.get` defaults to
`gm=True` (`compendium/index.py:190`), so the audience filter is never applied. Packs are GM-only by default.

Failing input: GM-only pack (audience `gm`) with class `secret-order` (name "Order of the Hidden Eye", hit_die 12,
spellcasting_ability wis) and race `umbral` (speed 50). The player first gets 404 on
`GET /compendium/class/secret-order`, then `POST /characters` with `race: "umbral"`, `classes: [{cls: "secret-order", level: 5}]`
returns 200 with `class_line: "Order of the Hidden Eye 5"`, `hit_dice_max {d12: 5}`, `speed: 50`, `spellcasting {wis ...}`.
A made-up slug returns 422 `unknown race 'nope'` (same for classes, equipment, subclass), so slugs can also be probed.
The level-up preview and the listing (`class_line` of other players' characters) expose the same data.

Fix: give `Lookup` a `gm` flag set from the caller's role (`m.role in GM`) and pass `gm=` through. Players referencing a
slug they can't see should get the same 422 as an unknown one. Add a test next to `test_visibility`.

## H2. Important. Pack weapons and armour pass validation, then crash derivation with a 500

`rules5e/core.py:55-58` (`_equipment`) reads only the SRD, while `sheet.check_references` (`sheet.py:112-121`) accepts
pack equipment through `Lookup`. Failing input: visible pack with `equipment/doom-blade` (has `damage`);
`POST /characters` with `weapons: [{slug: "doom-blade"}]` gives `ValueError: no such equipment: doom-blade` (500).
Same for a pack armour in `armor`. If a pack entry is deleted after a sheet is saved, `listing` (which derives every
sheet) 500s for the whole campaign.
Expected: 200 using the pack's data, or 422 for unsupported pack equipment.
Fix: pass the resolved equipment dict into `armor_class`/`weapon_attack` (or a lookup callable), and make `listing`/`full`
skip or flag a sheet whose references no longer resolve instead of raising.

## H3. Important. Level-up can store a 7th class; every later read of that character, and the campaign listing, then 500

`routes/characters.py:132-134,172` (`plan_level` builds `after_sheet` with `model_copy`, which skips validation; `Sheet.classes`
has `max_length=6`). Failing input: a level-1 fighter with all scores 14 levels up into wizard, cleric (subclass life),
rogue, bard, druid (land), sorcerer (draconic) through `POST /level-up`. The 7th class is accepted (200). The next
`POST /level-up` raises `ValidationError ... List should have at most 6 items` (500), and so do `GET /characters/{id}`
(`full`) and `GET /characters` (`listing`), which breaks the list for every member.
Expected: 422 "at most 6 classes" at the level-up. Fix: validate the new sheet (`Sheet.model_validate(after_sheet.model_dump())`)
inside `plan_level`, mapped to 422; also stop one bad stored row from taking down `listing`. Raising the cap to 12 (the SRD classes
each appear once) would also remove the arbitrary limit.

## H4. Important. Level-up accepts any subclass of any class

`routes/characters.py:158-163`: `pack_sub = look.get("subclass", body.subclass)` resolves SRD subclasses too, so any existing
subclass slug passes. Failing input: barbarian 2, `POST /level-up {cls: "barbarian", subclass: "champion"}` returns 200 and
stores `{cls: barbarian, level: 3, subclass: champion}`. Expected 422. Also `PUT` stores any string as `subclass`
(`ClassLevel.subclass` is only length-limited). The web client makes this reachable in normal use: `subclass` in
`CharacterSheet.svelte:35` is never reset after Apply or Cancel, so a stale "evocation" is sent on the next subclass prompt
for another class.
Fix: require `body.subclass` to belong to the class (`options` for SRD classes; for pack classes, a pack subclass whose data
names that class), validate `ClassLevel.subclass` the same way in `check_references`, and reset `subclass` in the client.

## H5. Important. Barbarian/monk multiclass gets the worse unarmoured AC

`rules5e/sheet.py:171` picks `"barbarian" if "barbarian" in classes else "monk"`. Rules text lets a Barbarian/Monk use
whichever Unarmored Defense applies (you can't stack them; you choose). Failing input: barbarian 1 / monk 1, Dex 14, Con 10,
Wis 20, no armour: derived AC 12; Monk's formula gives 10 + 2 + 5 = 17.
Fix: pass the set of classes and let `armor_class` take the best allowed option (monk only without shield).

## H6. Important. Pack casters get no spell slots; pact and half types are ignored

`sheet.py:174-179` only forwards `third` casters to `core.spell_slots`, and `core.spell_slots` only knows the SRD
`FULL_CASTERS`/`HALF_CASTERS`. The module docstring promises "full, half, third or pact" for pack classes. Failing input:
pack class `spellcasting_type: full`, level 5, `spellcasting_ability: wis`: `spellcasting` is filled (DC 12) but
`slots == []` (expected [4, 3, 2]). `half` and `pact` pack types are likewise ignored (no pact slots).
Fix: build `full`/`half`/`pact` sets from `_caster_type` and pass them in.

## H7. Important. Subrace speed is wrong (and dwarves are fast)

`sheet.py:195-196`: `look.get("race", slug) or look.get("subrace", slug)` finds SRD subraces (no `speed` field), then
`race.get("speed", 30)`. Failing input: `race: "hill-dwarf"` gives speed 30; the dwarf is 25 (and the same for rock-gnome etc.). The
new-character form only lists base races, but the API and any imported sheet can carry a subrace slug.
Fix: for a subrace, read the speed from its `race` link (`subrace["race"]["index"]`).

## H8. Important. Jack of All Trades is not applied to initiative

`sheet.py:200`: `"initiative": R.ability_mod(ab["dex"])`. Initiative is a Dex check, and Jack of All Trades adds half
proficiency (rounded down) to any ability check that doesn't already include proficiency (SRD 5.1, Bard level 2).
Failing input: bard 2, Dex 14: initiative 2, expected 3 (acrobatics shows 3, so the sheet disagrees with itself).
The sheet also exposes no raw ability-check figure with Jack of All Trades (the client rolls `mods[a]` for "STR check" etc.),
so those are short by the same amount for a bard 2+.
Fix: add the half-proficiency term to initiative and to `mods`-based check buttons (a separate `checks` map).

## H9. Important. Settled values are unbounded, so a sheet can bloat storage

`Sheet.hit_dice_used: dict[str,int]` and `currency` values have no key count or value cap, and `settle` keeps unknown dice keys
(clamped to 0). Failing input: PUT with 20 000 `hit_dice_used` keys is stored in full (210 KB response, every list/read
re-parses it); `currency: {gp: 10**30}` is stored (and exceeds JS safe integers, so the client displays a different number).
There is also no request body limit on `create`/`edit` (`raw: dict`).
Fix: `settle` should drop keys not in `hit_dice_max`; cap currency (for example 0 to 10^9) and `Resource.used <= max`;
validate dice keys with a pattern.

## H10. Important. Frontend: editing right after switching characters can write one character's sheet over another

`CharacterSheet.svelte:13-14` loads on `id` change but never clears `c`, and `save` PUTs to the new `id` using the old `c.version` and
`c.sheet`. Failing sequence: open A, click B, change an HP box before B's GET returns (or A's slower GET lands after B's):
`PUT /characters/B {version: A.version, sheet: A.sheet}`. If both versions are equal (both 1, for example) the server accepts it and B's
sheet is replaced by A's (name, classes, everything), because the server cannot tell. Fix: `{#key id}` around the sheet or
`c = null` at the start of `load`, and ignore a response whose id is no longer current; PUT using `c.id`.

## H11. Nit. Frontend: two quick edits lose the second one

`CharacterSheet.svelte:16-26`: `save` sends `c.version`, but the first PUT's response hasn't arrived when the second field's
`onchange` fires, so the second PUT carries the old version and gets 409 ("someone else changed this sheet"), then `load()` drops the edit.
Fix: serialise saves (queue), or apply the edit to the latest response.

## H12. Nit. `owner_id` that isn't an integer returns 500

`routes/characters.py:65-71`: `int(owner)` on `"abc"` (GM caller) raises `ValueError` (500). Expected 422. Use a typed field.

## H13. Nit. Passive Perception ignores disadvantage conditions

`sheet.py:200`: `10 + skills["perception"]` always. With `exhaustion: 1` (disadvantage on ability checks), poisoned or frightened,
passive Perception should be 5 lower (13 shown, 8 expected). `core.passive()` exists but is unused. Same for an "exhaustion"
entry in `conditions` while `exhaustion` is 0 (the validator allows it, `CONDITIONS` includes it, and it has no effect).

## H14. Nit. Single-class third caster uses the wrong table

`core.py:116-117` reads the wizard table at `level // 3`. For a lone third caster (pack class `spellcasting_type: third`):
level 4 gives [2] (Eldritch Knight table: [3]); level 7 gives [3] (expected [4, 2]). Only the multiclass rule uses
`level // 3` of the combined caster level; a single class should use its own table (for third casters, a fixed
table such as the SRD-style 3rd-level progression).

## H15. Nit. Rules not enforced where players can bypass the level-up endpoint

`PUT /characters/{id}` accepts any `classes` array totalling at most 20: a player can PUT wizard 19 / fighter 1 with INT 1, skipping
`multiclass_problems`, subclass choice and the level-up flow (verified: 200, level 20). If the GM is meant to gate levels this needs a rule
(GM-only for increases in total level, or validate prerequisites in `check_references`); if not, say so in the design notes.
Also a demoted spectator keeps edit and delete rights over a character they own, since `load` allows any role.

## H16. Nit. Level-up preview omits subclass features and the list goes stale

`plan_level` computes `features_at(..., entry.subclass)` before the chosen subclass is known, so the preview never shows the subclass
features gained at that level. `CharacterSheet` doesn't refresh `Characters.svelte`'s `rows`, so the left list keeps the old class line
until reload. Warlock pact slots (`derived.pact`) have no control in the sheet.

## Outcomes (2026-12-15)

All sixteen are addressed, with regression tests in `software/tests/dmsuite/test_review_p1_characters.py`.
- **H1:** sheets resolve only content the whole table can see: the SRD and `audience: all` packs. Player
  options such as homebrew classes, subclasses, races and gear go in an `audience: all` pack.
- **H2:** pack armour and weapons pass their data into the AC and attack maths.
- **H3:** a level-up re-validates the whole sheet, so a 7th class or level 21 is a 422.
- **H4:** a subclass must belong to its class, from the SRD's `class` field or a pack subclass's `class`.
  The client resets the choice when the class changes.
- **H5:** unarmoured defence takes the best of every class's option.
- **H6:** pack full, half, third and pact casters get slots: their own table if the SRD has one, else the
  wizard or paladin table, and pact magic for a pack pact caster.
- **H7:** a subrace takes its speed from its race.
- **H8:** Jack of All Trades adds half proficiency to initiative and to plain ability checks (`derived.checks`).
- **H9:** hit-dice keys are limited to d4–d12, and stored counts and currency are bounded.
- **H10, H11:** the sheet clears itself when you switch characters and ignores late answers. Edits queue
  one after another on the latest version.
- **H12:** a non-integer `owner_id` is a 422.
- **H13:** disadvantage on checks lowers passive Perception by 5.
- **H14:** a lone third caster uses the full table at ceil(level / 3), which reproduces the Eldritch
  Knight table.
- **H15:** players change classes only through Level up, which checks the rules; GMs can edit them
  directly. An owner demoted to spectator keeps read access but loses edit and delete.
- **H16:** the preview takes the chosen subclass and lists its features. The list refreshes after a
  level-up. Warlock pact slots get a control.

Verified with `python -m dmsuite check`: the frontend checks and build, 255 pytest tests, and the browser
flow.
