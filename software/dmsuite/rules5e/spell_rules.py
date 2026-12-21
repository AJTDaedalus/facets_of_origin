"""What the SRD's spells do when they're cast, as one table keyed by SRD slug (TASKS T6.70, T6.72; review R2-R5).
Nothing here reads a spell's prose: the table was written once from the SRD 5.1 text (CC BY 4.0). Every bundled
spell is in SPELLS or PLAIN, and a test pins both.

`rules` gives a spell's row. A spell that isn't the SRD's (a pack's) gets one worked out from its own fields.
`target_count` says how many tokens a cast may aim at, and `later` what damage comes after the cast, at the
cast's slot level.
"""
import re

AREA_MAX = 50                       # a spell with an area catches anyone in it: as many as a group save takes
ANY = AREA_MAX

# What a spell does when it's cast:
#   attack   a spell attack, with the spell's damage (if any) on a hit
#   half     damage, and a save halves it          negates  damage, and a save avoids it
#   save     a save, and no damage yet             apart    damage no save changes, and a save against something else
#   damage   damage with no attack or save         heal     hit points back
#   temp     temporary hit points                  pool     dice that are hit points to share out or to affect
#   none     nothing is rolled
NOW = ("attack", "half", "negates", "save", "apart", "damage", "heal", "temp", "pool", "none")


def _row(now: str, targets=1, later=None, **kw) -> dict:
    """A spell's row. `targets`: a number, (creatures, slot level, more for each level above it), or a table by
    slot level. `later`: the damage that comes after the cast, or a list where there are several. `save`, `dice` (with
    `per_slot` more for each level above the spell's own, and `plus` after them) and `dc` stand in where the SRD data
    has none, lacks the higher slots or says something else. `parts` are (dice, type) for a spell of several types
    of damage, where `grows` names the types a caster may pick `per_slot` for."""
    return {"now": now, "targets": targets, "later": [later] if isinstance(later, dict) else list(later or []), **kw}


def _then(when: str, save: str | None = None, half: bool = False, **kw) -> dict:
    """Damage after the cast: `when` it comes, for the log, the save it asks (none unless named) and whether a
    success halves it. `dice`, `per_slot` and `type` are used where the later damage isn't the data's own, and
    `attack` marks damage that needs a spell attack to hit."""
    return {"when": when, "save": save, "half": half, **kw}


ENTERS = "a creature enters the {} for the first time on a turn or starts its turn there"
ENDS = "a creature enters the {} for the first time on a turn or ends its turn there"

SPELLS = {
    # --- a spell attack ---
    **{k: _row("attack") for k in (
        "chill-touch", "contagion", "eldritch-blast", "fire-bolt", "guiding-bolt", "inflict-wounds", "plane-shift",
        "ray-of-enfeeblement", "ray-of-frost", "scorching-ray", "shocking-grasp")},
    "acid-arrow": _row("attack", later=_then("the target's next turn ends, if the arrow hit", dice="2d4", per_slot="1d4")),
    "arcane-sword": _row("attack", later=_then("the caster uses a bonus action to attack with the sword again", attack=True)),
    "produce-flame": _row("attack", later=_then("the caster hurls the flame on a later turn instead", attack=True)),
    "spiritual-weapon": _row("attack", later=_then("the caster uses a bonus action to attack with the weapon again",
                                                   attack=True)),
    "vampiric-touch": _row("attack", later=_then("the caster uses an action to attack again", attack=True)),

    # --- damage at once, halved by a save ---
    **{k: _row("half") for k in ("blight", "finger-of-death", "harm", "hellish-rebuke")},
    **{k: _row("half", ANY) for k in (
        "burning-hands", "circle-of-death", "cone-of-cold", "fire-storm", "fireball", "ice-storm", "lightning-bolt", "meteor-swarm", "shatter", "sunburst", "thunderwave", "wind-wall")},
    "chain-lightning": _row("half", (4, 6)),
    # a higher slot raises the fire or the radiant damage, the caster's choice, which the data has as "4d6 OR 5d6"
    "flame-strike": _row("half", ANY, parts=(("4d6", "fire"), ("4d6", "radiant")), per_slot="1d6", grows=("fire", "radiant")),
    # the data has no higher slots for these
    "freezing-sphere": _row("half", ANY, dice="10d6", per_slot="1d6"),
    "call-lightning": _row("half", ANY, _then("the caster uses an action on a later turn to call another bolt", "dex", True),
                           save="dex"),
    "sunbeam": _row("half", ANY, _then("the caster uses an action on a later turn to make another line", "con", True)),
    "wall-of-fire": _row("half", ANY, _then("a creature enters the wall for the first time on a turn, or ends its turn "
                                            "in it or within 10 feet of its hot side", dice="5d8", per_slot="1d8"),
                         dice="5d8", per_slot="1d8"),
    "wall-of-ice": _row("half", ANY, _then("a creature moves through the frigid air where a section was destroyed, for "
                                           "the first time on a turn", "con", True, dice="5d6", per_slot="1d6")),
    "wall-of-thorns": _row("half", ANY, _then(ENDS.format("wall"), "dex", True, type="slashing")),
    "insect-plague": _row("half", ANY, _then(ENDS.format("swarm"), "con", True)),
    "incendiary-cloud": _row("half", ANY, _then(ENDS.format("cloud"), "dex", True)),

    # --- damage at once, avoided by a save ---
    **{k: _row("negates") for k in ("poison-spray", "sacred-flame", "vicious-mockery")},
    "acid-splash": _row("negates", 2),
    "disintegrate": _row("negates", dice="10d6", per_slot="3d6", plus="+40"),
    "storm-of-vengeance": _row("negates", ANY, [
        _then("it's round 2, on each creature under the cloud", dice="1d6", type="acid"),
        _then("it's round 3, on up to six creatures the caster picks", "dex", True, dice="10d6", type="lightning"),
        _then("it's round 4, on each creature under the cloud", dice="2d6", type="bludgeoning"),
        _then("it's rounds 5 to 10, on each creature there", dice="1d6", type="cold")]),

    # --- damage at once that a save doesn't change ---
    "feeblemind": _row("apart"),
    "heat-metal": _row("apart", later=_then("the caster uses a bonus action on a later turn")),
    "magic-missile": _row("damage"),                  # its darts are DARTS

    # --- a save, and no damage when it's cast ---
    **{k: _row("save") for k in (
        "animal-friendship", "dominate-beast", "dominate-monster", "dominate-person", "eyebite", "flesh-to-stone",
        "hideous-laughter", "imprisonment", "light", "modify-memory", "planar-binding", "polymorph",
        "resilient-sphere", "scrying", "suggestion")},
    "levitate": _row("save", save="con"), "true-polymorph": _row("save", save="wis"),
    **{k: _row("save", ANY) for k in (
        "calm-emotions", "compulsion", "confusion", "divine-word", "entangle", "enthrall", "faerie-fire", "fear",
        "grease", "hypnotic-pattern", "reverse-gravity")},
    "seeming": _row("save", ANY, save="cha"), "wall-of-stone": _row("save", ANY, save="dex"),
    "bane": _row("save", (3, 1)), "banishment": _row("save", (1, 4)), "blindness-deafness": _row("save", (1, 2)),
    "charm-person": _row("save", (1, 1)), "command": _row("save", (1, 1)), "hold-monster": _row("save", (1, 5)),
    "hold-person": _row("save", (1, 2)), "mass-suggestion": _row("save", 12), "slow": _row("save", 6),
    "bestow-curse": _row("save", later=_then("the caster's attack or spell damages the target, if that's the curse chosen",
                                             dice="1d8", type="necrotic")),
    "dream": _row("save", later=_then("the target wakes after failing the save against a nightmare")),
    "earthquake": _row("save", ANY, _then("a structure collapses near a creature", "dex", True, dice="5d6",
                                          type="bludgeoning"), save="dex"),
    "enlarge-reduce": _row("save", later=_then("the enlarged target hits with a weapon (a reduced one deals 1d4 less)",
                                               dice="1d4")),
    "geas": _row("save", later=_then("the charmed creature acts against its instructions, once a day at most",
                                     dice="5d10", type="psychic")),
    "phantasmal-killer": _row("save", later=_then("the frightened target starts each of its turns", "wis", dice="4d10",
                                                     per_slot="1d10")),
    "weird": _row("save", ANY, _then("a frightened creature starts each of its turns", "wis", dice="4d10", type="psychic")),
    # the ray a creature takes comes from its own d8, so the damage can't go on the group save
    "prismatic-spray": _row("save", ANY, _then("a creature's d8 is 1 to 5: fire, acid, lightning, poison or cold, and "
                                               "half if it saved")),

    # --- hit points ---
    **{k: _row("heal") for k in ("cure-wounds", "heal", "healing-word", "regenerate")},
    "aid": _row("heal", 3),
    **{k: _row("heal", 6) for k in ("mass-cure-wounds", "mass-healing-word", "prayer-of-healing")},
    "false-life": _row("temp"),
    "mass-heal": _row("pool", ANY), "sleep": _row("pool", ANY, dice="5d8", per_slot="2d8"),
    "color-spray": _row("pool", ANY, dice="6d10", per_slot="2d10"),

    # --- nothing when it's cast, and damage later ---
    "arcane-hand": _row("none", later=[
        _then("the fist strikes, when it's cast or as a bonus action later", attack=True, dice="4d8", per_slot="2d8",
              type="force"),
        _then("the hand crushes a creature it's grappling", dice="2d6", per_slot="2d6", plus="+MOD", type="bludgeoning")]),
    "black-tentacles": _row("none", ANY, _then(ENTERS.format("area") + " (no save if it's already restrained)", "dex")),
    "blade-barrier": _row("none", ANY, _then(ENTERS.format("wall"), "dex", True)),
    "branding-smite": _row("none", later=_then("the caster next hits with a weapon attack")),
    "cloudkill": _row("none", ANY, _then(ENTERS.format("cloud"), "con", True)),
    "contact-other-plane": _row("none", later=_then("the caster fails the spell's own save", "int", dice="6d6",
                                                    type="psychic"), dc=15),
    "control-water": _row("none", ANY, _then(ENTERS.format("whirlpool's vortex"), "str", True)),
    "delayed-blast-fireball": _row("none", ANY, _then("the spell ends and the bead explodes (1d6 more for each of the "
                                                      "caster's turns it waited)", "dex", True)),
    "dimension-door": _row("none", later=_then("the caster arrives in an occupied space, to each traveller")),
    "divine-favor": _row("none", later=_then("the caster hits with a weapon attack")),
    "faithful-hound": _row("none", later=_then("the caster's turn starts with an enemy within 5 feet of the hound",
                                               attack=True)),
    "fire-shield": _row("none", later=_then("a creature within 5 feet hits the caster with a melee attack (cold instead "
                                            "of fire for a chill shield)")),
    "flame-blade": _row("none", later=_then("the caster uses an action to attack with the blade", attack=True)),
    "flaming-sphere": _row("none", ANY, _then("a creature ends its turn within 5 feet of the sphere, or the sphere rams it",
                                              "dex", True)),
    "forbiddance": _row("none", ANY, _then(ENTERS.format("area") + ", if it's a kind the caster chose (radiant or necrotic)",
                                           dice="5d10")),
    "glyph-of-warding": _row("none", ANY, _then("explosive runes are triggered (the type chosen when inscribed)", "dex",
                                                True, dice="5d8", per_slot="1d8")),
    "guardian-of-faith": _row("none", ANY, _then("an enemy moves within 10 feet of the guardian for the first time on a "
                                                 "turn", "dex", True)),
    "hunters-mark": _row("none", later=_then("the caster hits the marked target with a weapon attack", dice="1d6")),
    "meld-into-stone": _row("none", later=_then("the stone is broken or reshaped and expels the caster", dice="6d6",
                                                type="bludgeoning")),
    "moonbeam": _row("none", ANY, _then(ENTERS.format("beam"), "con", True)),
    "prismatic-wall": _row("none", ANY, _then("a creature passes through one of the first five layers: fire, acid, "
                                              "lightning, poison, cold", "dex", True, dice="10d6")),
    "spike-growth": _row("none", ANY, _then("a creature moves 5 feet in the area", dice="2d4", type="piercing")),
    "spirit-guardians": _row("none", ANY, _then("an affected " + ENTERS.format("area")[2:] + " (necrotic if the caster "
                                                "is evil)", "wis", True, dice="3d8", per_slot="1d8", type="radiant")),
    "symbol": _row("none", ANY, _then("a glyph of Death is triggered, and as creatures enter its light or end a turn there",
                                      "con", True, dice="10d10", type="necrotic")),
    "teleport": _row("none", 8, _then("the teleport is a mishap, to each traveller", dice="3d10", type="force")),
    "web": _row("none", ANY, _then("a creature starts its turn in burning webs", dice="2d4", type="fire")),

    # --- nothing rolled, for several creatures ---
    "animal-shapes": _row("none", ANY), "animate-objects": _row("none", (10, 5, 2)), "astral-projection": _row("none", 8),
    "beacon-of-hope": _row("none", ANY), "bless": _row("none", (3, 1)), "enhance-ability": _row("none", (1, 2)),
    "etherealness": _row("none", {7: 1, 8: 3, 9: 6}), "feather-fall": _row("none", 5), "fly": _row("none", (1, 3)),
    "giant-insect": _row("none", 10), "heroes-feast": _row("none", 12), "invisibility": _row("none", (1, 2)),
    "longstrider": _row("none", (1, 1)), "telepathic-bond": _row("none", 8), "water-breathing": _row("none", 10),
    "water-walk": _row("none", 10), "wind-walk": _row("none", 10), "wish": _row("none", 20),
    "word-of-recall": _row("none", 5),
    # an area, or a circle of companions; a save here comes after the cast, without damage
    **{k: _row("none", ANY) for k in (
        "alarm", "antilife-shell", "antimagic-field", "antipathy-sympathy", "darkness", "daylight",
        "detect-evil-and-good", "detect-magic", "detect-poison-and-disease", "fog-cloud", "forcecage",
        "globe-of-invulnerability", "guards-and-wards", "gust-of-wind", "hallow", "hallucinatory-terrain",
        "holy-aura", "magic-circle", "magnificent-mansion", "mirage-arcane", "move-earth", "pass-without-trace",
        "private-sanctum", "programmed-illusion", "silence", "silent-image", "sleet-storm", "speak-with-plants",
        "stinking-cloud", "teleportation-circle", "tiny-hut", "zone-of-truth")},
}

# The rest of the SRD's spells: they roll nothing, ask no save when they're cast, and take one target or none.
PLAIN = frozenset("""
alter-self animal-messenger animate-dead arcane-eye arcane-lock arcanists-magic-aura augury awaken barkskin blink blur
clairvoyance clone commune commune-with-nature comprehend-languages conjure-animals conjure-celestial conjure-elemental
conjure-fey conjure-minor-elementals conjure-woodland-beings contingency continual-flame control-weather counterspell
create-food-and-water create-or-destroy-water create-undead creation dancing-lights darkvision death-ward demiplane
detect-thoughts disguise-self dispel-evil-and-good dispel-magic divination druidcraft expeditious-retreat fabricate
find-familiar find-steed find-the-path find-traps floating-disk foresight freedom-of-movement gaseous-form gate
gentle-repose glibness goodberry greater-invisibility greater-restoration guidance haste heroism identify
illusory-script instant-summons irresistible-dance jump knock legend-lore lesser-restoration locate-animals-or-plants
locate-creature locate-object mage-armor mage-hand magic-jar magic-mouth magic-weapon major-image maze mending message
mind-blank minor-illusion mirror-image mislead misty-step nondetection passwall phantom-steed planar-ally plant-growth
power-word-kill power-word-stun prestidigitation project-image protection-from-energy protection-from-evil-and-good
protection-from-poison purify-food-and-drink raise-dead reincarnate remove-curse resistance resurrection revivify
rope-trick sanctuary secret-chest see-invisibility sending sequester shapechange shield shield-of-faith shillelagh
simulacrum spare-the-dying speak-with-animals speak-with-dead spider-climb stone-shape stoneskin telekinesis
thaumaturgy time-stop tongues transport-via-plants tree-stride true-resurrection true-seeing true-strike unseen-servant
wall-of-force warding-bond
""".split())

# Spells of several attacks or darts (review S2): the count at a slot level (or, for a cantrip, the
# caster's level). Their targets may repeat, so two beams can strike one creature.
BEAMS = {"eldritch-blast": lambda slot, lvl: 1 + (lvl >= 5) + (lvl >= 11) + (lvl >= 17),
         "scorching-ray": lambda slot, lvl: 3 + max(0, slot - 2)}
DARTS = {"magic-missile": lambda slot: 3 + max(0, slot - 1)}


def rules(slug: str, data: dict | None = None) -> dict:
    """A spell's row: the SRD's, or for any other spell one from its fields. Such a spell's target count isn't
    known, so it takes several. `save` is the ability of the save asked at the cast, None when none is."""
    data = data or {}
    if slug in SPELLS:
        row = SPELLS[slug]
    elif slug in PLAIN:
        row = _row("none")
    else:
        damage, success = bool(data.get("damage")), (data.get("dc") or {}).get("dc_success")
        if data.get("attack_type"):
            now = "attack"
        elif data.get("dc"):
            now = "save" if not damage else {"half": "half", "other": "apart"}.get(success, "negates")
        else:
            now = "damage" if damage else "heal" if data.get("heal_at_slot_level") else "none"
        row = _row(now, ANY)
    save = None
    if row["now"] in ("half", "negates", "save", "apart"):
        save = row.get("save") or ((data.get("dc") or {}).get("dc_type") or {}).get("index")
    return {**row, "save": save}


def repeats(slug: str) -> bool:
    """Whether one creature may be picked more than once (beams, rays and darts)."""
    return slug in BEAMS or slug in DARTS


def target_count(slug: str, data: dict, cast_level: int, char_level: int) -> int:
    """How many targets a cast at `cast_level` (0 for a cantrip) may pick: beams, rays and darts by their count,
    the table's creatures, or several for a spell that isn't the SRD's."""
    if slug in BEAMS:
        return BEAMS[slug](cast_level, char_level)
    if slug in DARTS:
        return DARTS[slug](cast_level)
    n = rules(slug, data)["targets"]
    if isinstance(n, dict):
        return _at(n, cast_level) or 1
    if isinstance(n, tuple):
        base, at, more = (*n, 1)[:3]
        return base + more * max(0, cast_level - at)
    return n


def damage_now(slug: str, data: dict | None = None) -> bool:
    """Whether casting the spell deals its damage now."""
    return rules(slug, data)["now"] in ("attack", "half", "negates", "apart", "damage")


def _at(table: dict, level: int):
    got = None
    for k, v in sorted((int(k), v) for k, v in (table or {}).items() if str(k).isdigit()):
        if k <= level:
            got = v
    return got


def _grow(dice: str, per: str, times: int) -> str:
    """'2d4' grown by '1d4' three times: '5d4' (one die size, so the counts add)."""
    m, p = re.fullmatch(r"(\d+)d(\d+)", dice), re.fullmatch(r"(\d+)d(\d+)", per)
    if not (m and p and m.group(2) == p.group(2)) or times <= 0:
        return dice
    return f"{int(m.group(1)) + int(p.group(1)) * times}d{m.group(2)}"


MAX_PARTS = 4                       # as many types of damage as an attack card or a group save carries


def parts(slug: str, data: dict, cast_level: int, char_level: int, spec: dict | None = None,
          grows: str | None = None) -> list[tuple[str, str | None]]:
    """All the dice a spell rolls at this cast's level, each with its damage type (review R18): `spec`'s own (a row,
    or one of its `later` blocks), or the data's, one for each type it deals, or its healing. `grows` is the type a
    higher slot raises, where the caster picks. An expression may still hold a `MOD`."""
    spec, data = spec if spec is not None else rules(slug, data), data or {}
    over = cast_level - int(data.get("level", 0))
    if spec.get("parts"):
        pick = grows if grows in spec["grows"] else spec["grows"][0]
        return [(_grow(d, spec["per_slot"], over) if kind == pick else d, kind) for d, kind in spec["parts"]]
    dmg = data.get("damage")
    dmg = [d for d in (dmg if isinstance(dmg, list) else [dmg]) if isinstance(d, dict) and d]
    if spec.get("dice"):
        kind = spec.get("type") or ((dmg[0].get("damage_type") or {}).get("index") if dmg else None)
        return [(_grow(spec["dice"], spec.get("per_slot", ""), over) + spec.get("plus", ""), kind)]
    if dmg:
        got = [(_at(d["damage_at_slot_level"], cast_level) if d.get("damage_at_slot_level")
                else _at(d.get("damage_at_character_level") or {}, char_level),
                spec.get("type") or (d.get("damage_type") or {}).get("index")) for d in dmg]
    else:
        got = [(_at(data.get("heal_at_slot_level") or {}, cast_level), None)]
    return [(str(e), kind) for e, kind in got if e][:MAX_PARTS]


def dice(slug: str, data: dict, cast_level: int, char_level: int,
         spec: dict | None = None) -> tuple[str | None, str | None]:
    """The first of `parts`, or (None, None)."""
    return next(iter(parts(slug, data, cast_level, char_level, spec)), (None, None))


def later(slug: str, data: dict, cast_level: int, char_level: int) -> dict | None:
    """The damage a spell deals later, at this cast's slot level: {expr, type, when, save?, half?, dc?, attack?},
    with any further kinds under `also`. The expressions may still hold a `MOD` the caller fills in. None for a
    spell whose damage comes at once."""
    row, out = rules(slug, data), []
    for spec in row["later"]:
        for expr, kind in parts(slug, data, cast_level, char_level, spec):
            got = {"expr": expr, "type": kind, "when": spec["when"]}
            if spec["save"]:
                got.update(save=spec["save"], half=spec["half"])
                if row.get("dc"):
                    got["dc"] = row["dc"]
            if spec.get("attack"):
                got["attack"] = True
            out.append(got)
    if not out:
        return None
    return {**out[0], **({"also": out[1:]} if len(out) > 1 else {})}


def at_level(slug: str, data: dict, caster_level: int, slot: int | None = None) -> dict:
    """What a spell does cast by a caster of `caster_level` with a `slot` of that level (its own level when none is
    given, or for a lower one), for a monster's stat block: what the cast does now, its save, its dice by type
    (`parts`, with the first as `dice` and `type`), how many attacks or darts, and the later damage."""
    row, lvl = rules(slug, data), int((data or {}).get("level", 0))
    lvl = max(lvl, slot or 0) if lvl else 0
    all_ = parts(slug, data, lvl, caster_level) if row["now"] not in ("none", "save") else []
    expr, kind = all_[0] if all_ else (None, None)
    return {"now": row["now"], "save": row["save"], "half": row["now"] == "half", "dice": expr, "type": kind,
            "parts": [{"expr": e, "type": k} for e, k in all_],
            "count": target_count(slug, data, lvl, caster_level) if repeats(slug) else 1,
            "later": later(slug, data, lvl, caster_level)}
