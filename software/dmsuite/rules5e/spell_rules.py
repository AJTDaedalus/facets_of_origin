"""Spell rules the SRD's spell data doesn't carry as fields (TASKS T6.70, T6.72), as small tables keyed by SRD
slug. Nothing here reads a spell's prose: the tables were written once from the SRD 5.1 text (CC BY 4.0), and a
test checks every slug is an SRD spell.

`target_count` says how many tokens a cast may aim at. `later` says what damage a spell deals after it's cast
(at the start or end of a turn, when a creature enters its area, on the caster's next hit), worked out at the
cast's slot level, and `damage_now` whether it deals any when it's cast.
"""
import re

AREA_MAX = 50                       # a spell with an area catches anyone in it: as many as a group save takes

# "one additional creature for each slot level above Nth": (creatures at the spell's own level, that level).
# A spell whose count doesn't grow names a level it can't be cast above.
TARGETS = {
    "bane": (3, 1), "bless": (3, 1), "charm-person": (1, 1), "command": (1, 1), "longstrider": (1, 1),
    "blindness-deafness": (1, 2), "enhance-ability": (1, 2), "hold-person": (1, 2), "invisibility": (1, 2),
    "fly": (1, 3), "banishment": (1, 4), "hold-monster": (1, 5), "chain-lightning": (4, 6),
    "aid": (3, 10), "mass-cure-wounds": (6, 10), "mass-healing-word": (6, 10),
}

# Spells of several attacks or darts (review S2): the count at a slot level (or, for a cantrip, the
# caster's level). Their targets may repeat, so two beams can strike one creature.
BEAMS = {"eldritch-blast": lambda slot, lvl: 1 + (lvl >= 5) + (lvl >= 11) + (lvl >= 17),
         "scorching-ray": lambda slot, lvl: 3 + max(0, slot - 2)}
DARTS = {"magic-missile": lambda slot: 3 + max(0, slot - 1)}

# Damage that comes after the cast. `when` says when, for the log. `now`: the spell also deals damage as it's
# cast (Wall of Fire's first save, Acid Arrow's hit); without it, the cast rolls no damage and asks no save.
# `save_now`: the cast still asks its save, without damage (Phantasmal Killer's fear). `dice`/`per_slot`/`type`
# stand in where the SRD data has no damage table (Spirit Guardians) or the later damage differs (Acid Arrow),
# and `save`/`half` where the data has no save (Flaming Sphere).
DELAYED = {
    "moonbeam": {"when": "a creature enters the beam or starts its turn there"},
    "cloudkill": {"when": "a creature enters the cloud or starts its turn there"},
    "black-tentacles": {"when": "a creature enters the area or starts its turn there"},
    "blade-barrier": {"when": "a creature enters the wall or starts its turn there"},
    "spirit-guardians": {"when": "an enemy enters the area or starts its turn there", "dice": "3d8", "per_slot": "1d8",
                         "type": "radiant", "save": "wis", "half": True},
    "flaming-sphere": {"when": "a creature ends its turn within 5 feet of the sphere, or the sphere rams it",
                       "save": "dex", "half": True},
    "guardian-of-faith": {"when": "an enemy moves within 10 feet of the guardian for the first time on a turn"},
    "branding-smite": {"when": "the next time the caster hits with a weapon attack"},
    "phantasmal-killer": {"when": "the frightened target ends each of its turns", "save_now": True},
    "acid-arrow": {"when": "at the end of the target's next turn, if the arrow hit", "now": True, "dice": "2d4",
                   "per_slot": "1d4"},
    "heat-metal": {"when": "the caster uses a bonus action on a later turn", "now": True},
    "call-lightning": {"when": "the caster uses an action on a later turn to call another bolt", "now": True},
    "sunbeam": {"when": "the caster uses an action on a later turn to make another line", "now": True},
    "wall-of-fire": {"when": "a creature ends its turn within 10 feet of the hot side, or inside the wall", "now": True},
    "wall-of-thorns": {"when": "a creature enters the wall or starts its turn there", "now": True},
    "insect-plague": {"when": "a creature enters the swarm or ends its turn there", "now": True},
    "incendiary-cloud": {"when": "a creature enters the cloud or ends its turn there", "now": True},
}


def repeats(slug: str) -> bool:
    """Whether one creature may be picked more than once (beams, rays and darts)."""
    return slug in BEAMS or slug in DARTS


def target_count(slug: str, data: dict, cast_level: int, char_level: int) -> int:
    """How many targets a cast at `cast_level` (0 for a cantrip) may pick: beams, rays and darts by their count,
    the table's creatures, anyone in an area, or one."""
    if slug in BEAMS:
        return BEAMS[slug](cast_level, char_level)
    if slug in DARTS:
        return DARTS[slug](cast_level)
    if slug in TARGETS:
        base, at = TARGETS[slug]
        return base + max(0, cast_level - at)
    if (data or {}).get("area_of_effect"):
        return AREA_MAX
    return 1


def damage_now(slug: str) -> bool:
    """Whether casting the spell deals its damage now (every spell not in DELAYED, and those marked `now`)."""
    d = DELAYED.get(slug)
    return d is None or bool(d.get("now"))


def save_now(slug: str) -> bool:
    """Whether the cast asks the spell's save: every spell except those whose save waits for the damage."""
    d = DELAYED.get(slug)
    return d is None or bool(d.get("now") or d.get("save_now"))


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


def later(slug: str, data: dict, cast_level: int, char_level: int) -> dict | None:
    """The damage a spell deals later, at this cast's slot level: {expr, type, when, save?, half?}, the
    expression still holding any `MOD` the caller fills in. None for a spell whose damage comes at once."""
    spec = DELAYED.get(slug)
    if spec is None:
        return None
    data = data or {}
    dmg = data.get("damage")
    dmg = (dmg[0] if dmg else None) if isinstance(dmg, list) else dmg
    dmg = dmg if isinstance(dmg, dict) else {}
    lvl = int(data.get("level", 0))
    if spec.get("dice"):
        expr = _grow(spec["dice"], spec.get("per_slot", ""), cast_level - lvl)
    else:
        table = dmg.get("damage_at_slot_level")
        expr = _at(table, cast_level) if table else _at(dmg.get("damage_at_character_level") or {}, char_level)
    if not expr:
        return None
    dc = data.get("dc") or {}
    save = spec.get("save") or (dc.get("dc_type") or {}).get("index")
    out = {"expr": str(expr), "type": spec.get("type") or (dmg.get("damage_type") or {}).get("index"),
           "when": spec["when"]}
    if save:
        out["save"] = save
        out["half"] = spec["half"] if "half" in spec else dc.get("dc_success") == "half"
    return out
