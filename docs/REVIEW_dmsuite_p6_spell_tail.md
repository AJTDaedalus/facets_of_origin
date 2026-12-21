# Review: DM suite slice 6.11, spell and sheet tail (T6.70–T6.76)

Reviewed `origin/feat/lean-facets...12ab2dc`. "Reproduced" means a throwaway test against the real app, kept
outside the worktree. The rest come from reading the code. The browser flow and the full gate weren't run by
this review.

I found no leak of a target's AC, a monster's save roll or a hidden token over the socket, `/events` or the
backlog, and a refused target leaves the slot unspent. The upcast amounts in `DELAYED` and the counts that are
in `TARGETS` match the bundled text, and `r2` behaves on normal and critical damage.

## Important

**R1. Fighting styles now stack across classes (reproduced).** `rules5e/classes.py:725`. The old
`style_bonuses` collected style names in a set; the new one adds every choice. A fighter/paladin who records
Defense twice gets AC +2, Dueling twice gives +4 damage, and a fighter/ranger with Archery twice gets +4 to
hit. `check_choices` accepts all three, and the SRD says a style can't be taken twice. Defense and Archery are
a regression. Protection also lists twice. Fix: count each SRD style name once (and each pack option slug
once), and refuse the second pick in `check_choice`.

**R2. A successful save cancels Heat Metal's automatic damage (reproduced).** `rules5e/spell_rules.py:47`,
`rules5e/play.py:523`. The SRD deals the damage on cast, and the CON save only decides whether the creature
drops the object. The data says `dc_success: "other"`, so the group save has `half: false`, and Apply deals 0
to a creature that saved (rolled 14, applied 0). Fix: give Heat Metal an override that rolls a damage card per
target with no damage-bearing save, and drop `save` and `half` from its `later` block.

**R3. Spells that don't deal damage at cast are missing from `DELAYED` (reproduced, except the hound).**
`rules5e/spell_rules.py:33`.
- Delayed Blast Fireball asks a DEX save for 12d6 at cast; it should explode when the spell ends.
- Flame Blade puts a 3d6 damage card on the target with no attack roll.
- Fire Shield puts 2d8 on the target; it only burns a creature that later hits the caster.
- Divine Favor rolls 1d4 radiant at cast.
- Faithful Hound has `attack_type`, so it attacks at cast, before the hound has bitten anything.
- Sleep with targets gives each one a 5d8 "damage" card, though 5d8 is a hit point pool. Apply would hurt them.

Most of these already rolled a stray card without targets, but targets now attach it to a creature with an
Apply button. Fix: add the first five to the table, and give Sleep a non-damage card.

**R4. Call Lightning asks no save (reproduced).** `rules5e/spell_rules.py:48`. The bundled entry has no `dc`,
so each picked goblin gets its own full 3d10 damage card, rolled separately, with no DEX save and no half. The
`later` block has no save either. Flaming Sphere has a table override for this same gap. Fix: add
`"save": "dex", "half": True`, and have the cast branch use the table's save when the data has none.

**R5. `TARGETS` leaves out spells that name several creatures (reproduced for Prayer of Healing).**
`rules5e/spell_rules.py:15`. Prayer of Healing (up to six) refuses a second target with "takes 1 target at
level 2". The same default of one hits Mass Suggestion (twelve), Compulsion, Enthrall, Divine Word, Beacon of
Hope, Seeming (any number), Water Walk, Wind Walk and Telepathic Bond, so their group saves can't be asked
of more than one creature. Slow is the opposite case: its area lets it take 50 where the text says six. Fix:
add them to the table, and check the table before the area rule for Slow. A test that walks the SRD text for
"up to N creatures" and "any number" would keep it complete.

**R6. An armed maneuver can spend the wrong dice.** `web/src/components/CharacterSheet.svelte:106` and `:26`.
`armed` is cleared only after the spend returns and the roll buttons stay enabled, so a double tap spends two
dice and rolls twice with the bonus. Switching characters doesn't clear `armed`, so if the next character has
the same maneuver slug, their next damage roll silently spends a die. A maneuver armed for damage is also
ignored by the log card's Damage button, which is the usual way to roll damage after an attack on a token.
Fix: take and clear `armed` before the await (restore it on failure), reset it in the `id` effect, and say on
the sheet that it rides only on sheet buttons. Not reproduced in a browser.

## Nit

**R7. The GM's cast dialog lists the wrong scene's tokens (server half reproduced).**
`CharacterSheet.svelte:198`, `server/routes/characters.py:466`. `loadAim` reads the viewer's own table view, so
a GM casting for a PC on another scene (split party) is offered the GM's scene. The server accepts it, and one
Fireball can ask a save of goblins on two different scenes. Fix: require all targets on the scene of the
caster's token when it has one, and filter the list to it.

**R8. Player cantrips can push out a GM's unapplied save (reproduced).** `server/routes/table.py:3367`. Players
can now make saves, and `store_save` keeps 20, dropping the oldest unlinked one whether or not it was applied.
Twenty Sacred Flames removed the GM's pending trap save. Fix: drop fully applied or damage-free saves first.

**R9. Wall of Thorns' later damage has the wrong type.** `spell_rules.py:51`. Appearing does piercing and
entering does slashing, but the later button rolls piercing. Add `"type": "slashing"`.

**R10. Phantasmal Killer's timing disagrees with the bundled text**, which says the start of the target's turn;
the table says the end. Check which the SRD 5.1 has and make the two agree.

**R11. The caster often can't press "Roll damage" after a GM cast for them.** `CampaignPage.svelte:430` tests
who sent the event, not who owns the character. T6.72 says the caster or a GM uses it.

**R12. Targeted spell attacks don't always count the caster's conditions.** `server/routes/table.py:1296`. The
cast card has no `from`, so a GM casting for a poisoned or prone PC gets no attacker conditions, and a player
with a second controlled token on the scene gets none either. Set `from` to the caster's token.

**R13. The stat block's Cast has gaps.** `StatBlock.svelte:120`. Scorching Ray says it has no attack (the sheet
fix via `ATTACK_TYPE` didn't reach the browser), so does Magic Missile, and a counted spell attack calls
`live.act("use")` without waiting, so the roll goes ahead if the use is refused.

**R14. The cast dialog offers targets that do nothing.** For Moonbeam and the other later spells it says each
pick makes the save, but the server validates the picks and ignores them. Set `aims` false when the spell
neither rolls nor saves at cast.

**R15. Area healing and no-save damage are rolled once per target.** `rules5e/play.py:543`. Mass Cure Wounds on
six creatures makes six different rolls; the SRD rolls one amount for simultaneous effects.

**R16. The pack error message names a book resource.** `rules5e/packschema.py:142` uses `superiority-dice`,
which comes from a maneuver system outside SRD 5.1, in a public repo whose fixtures are otherwise invented.
Use `tactic-dice`.

**R17. Tests miss the cases above.** No test records one style in two classes. The `DELAYED` test only checks
that slugs exist, so a wrong type, save or omission passes. Target counts are spot checks, and the double-tap
and character-switch paths for maneuvers aren't driven.

## Pre-existing

**R18. Only the first damage entry of a multi-type spell is used.** `rules5e/play.py:484`. Ice Storm loses its
4d6 cold and Flame Strike its second half. The new targeted group save now applies that short total to every
target.

## Outcomes

Fixed on `feat/dmsuite-p6-spell-tail`. The regression tests are in `tests/dmsuite/test_p6_spell_tail_review.py`,
and 31 of its 32 failed on 12ab2dc. The one that passed is a guard that two different styles still add up. The
browser flow's new steps for the double tap and for a cast the DM makes also failed on the old page.

- **R1, fixed.** Two picks are the same style when the style's name is the same, whichever class or pack they
  come from, and each counts once for AC, to hit, damage and the reaction list. Recording one a second time is
  refused, and level-up no longer offers it. A sheet that has the pair already can still be saved.
- **R2, fixed.** Heat Metal rolls a damage card for its target, and the CON save asked beside it carries no
  damage. Its later damage has no save. Feeblemind had the same fault and is fixed the same way.
- **R3, fixed for every SRD spell.** `spell_rules.py` now has one row per spell in place of the two short
  tables, and each of the 319 bundled spells is either there (187) or in a list of spells that roll nothing at
  the cast and take one target or none (132). A row says what the cast does now, which save it asks, how many
  targets it takes at each slot level, and what damage comes later. The whole classification is pinned in the
  tests, a missing or unknown slug fails, and a second test checks the rows against the SRD's text. 82 spells
  changed: 51 in what they roll or ask, now or later, and 31 only in how many targets they take. The five
  spells listed above roll nothing when they're cast. Sleep, Color Spray and Mass Heal roll one pool of hit points
  and no damage. Flame Blade, Spiritual Weapon and the others that attack on later turns offer "Roll attack".
- **R4, fixed.** Call Lightning asks a DEX save for half, at the cast and for each later bolt. Reading every
  spell also showed that Wall of Fire's later damage has no save in the SRD, so it no longer asks one.
- **R5, fixed.** The counts come from the same rows: Prayer of Healing takes six, Mass Suggestion twelve, Slow
  six, and "any number" spells as many as a group save does. A spell that isn't the SRD's has no count to go
  by, so it takes several.
- **R6, fixed.** The page marks a maneuver as being spent before it sends anything, so a second tap does
  nothing. Each use has a key, and the server takes a key once: a repeat spends nothing more and gets the sheet
  back. The keys are held in memory, so a restart forgets them. Switching characters clears the armed maneuver,
  and the sheet says that it doesn't ride on the log's Damage button.
- **R7, fixed.** The sheet asks the server for its targets, which are the tokens the caller can see on the
  caster's scene, and a cast at any other scene is refused before the slot is spent.
- **R8, fixed.** When the list is full, saves that are done with go first, then players' spell saves, then
  the GM's own, and unrolled concentration checks last.
- **R9, fixed** (slashing). **R10, fixed:** the bundled text says the start of the turn, and so does the row.
- **R11, fixed.** The later-damage button shows to the character's player whoever cast it.
- **R12, fixed.** The cast's attack card names the caster's token, so its conditions count once for a GM too.
- **R13, fixed.** The stat block asks the server what the spell does, from the same table. Scorching Ray rolls
  its rays, Magic Missile its damage, and a refused use rolls nothing. All of Magic Missile's darts go to the
  one target the panel has, and a later spell shows its damage as a note without a button.
- **R14, fixed.** The dialog offers targets only for a spell that rolls at them or asks their save at the cast.
- **R15, fixed.** Healing and no-save damage are rolled once, and each target's card has the same amount.
- **R16, fixed.** The example is `tactic-dice`.
- **R17, fixed** by the tests above and the flow's double tap and character switch.
- **R18, fixed** in a follow-up, `tests/dmsuite/test_p6_multi_damage.py`. Three SRD spells deal two types at once,
  by the data and by the text: Flame Strike, Ice Storm and Meteor Swarm. `spell_rules.parts` gives every type with its
  own dice. A cast at tokens puts them all on one group save, a cast at no one makes a card for each, and attack
  cards, later damage and the stat block's Cast carry them all. Ice Storm's higher slots raise only the bludgeoning
  damage. Flame Strike's raise the fire or the radiant damage, and the sheet's cast dialog asks which.
