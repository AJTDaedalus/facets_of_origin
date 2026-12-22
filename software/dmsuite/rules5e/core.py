"""The 2014 rules core (TASKS T1.5): pure functions over the SRD 5.1 data (DESIGN D-S7).

Numbers a sheet and the table need: ability modifiers, proficiency, checks and saves, AC, weapon attacks,
spellcasting numbers, spell slots (single class, multiclass, and warlock pact magic), hit points, rests, and
the mechanical effects of conditions and exhaustion. Spell effects beyond attacks, saves and damage stay
with the DM.
"""
import json
import re
from functools import lru_cache

from dmsuite.compendium.fetch_srd import DATA_DIR

ABILITIES = ("str", "dex", "con", "int", "wis", "cha")


@lru_cache(maxsize=None)
def _srd(name: str) -> list:
    return json.loads((DATA_DIR / f"5e-SRD-{name}.json").read_text(encoding="utf-8"))


SKILLS = {s["index"]: s["ability_score"]["index"] for s in _srd("Skills")}
_CLASSES = {c["index"]: c for c in _srd("Classes")}
SPELL_ABILITY = {k: c["spellcasting"]["spellcasting_ability"]["index"] for k, c in _CLASSES.items()
                 if c.get("spellcasting")}
FULL_CASTERS = {"bard", "cleric", "druid", "sorcerer", "wizard"}
HALF_CASTERS = {"paladin", "ranger"}


def ability_mod(score: int) -> int:
    return (int(score) - 10) // 2


def proficiency_bonus(level: int) -> int:
    if not 1 <= level <= 20:
        raise ValueError("level must be 1 to 20")
    return 2 + (level - 1) // 4


PROFICIENCY = {"none": 0, "half": 0.5, "proficient": 1, "expertise": 2}


def check_bonus(score: int, prof: str, pb: int) -> int:
    """A skill check or saving throw: the ability modifier plus none, half (rounded down), one or two
    times the proficiency bonus."""
    return ability_mod(score) + int(PROFICIENCY[prof] * pb)


def passive(score: int, prof: str, pb: int, advantage: bool = False, disadvantage: bool = False) -> int:
    return 10 + check_bonus(score, prof, pb) + (5 if advantage and not disadvantage else 0) \
        - (5 if disadvantage and not advantage else 0)


def _equipment(slug: str) -> dict:
    for e in _srd("Equipment"):
        if e["index"] == slug:
            return e
    raise ValueError(f"no such equipment: {slug}")


def armor_class(scores: dict, armor: str | None = None, shield: bool = False, unarmored=None,
                bonus: int = 0, armor_data: dict | None = None, bases: list[int] | tuple = ()) -> int:
    """Worn armour sets the base; without it, the best of 10 + Dex and each class's unarmoured defence.
    `unarmored` is a class name or a list of them; `armor_data` supplies a pack armour's data, and `bases`
    other unarmoured bases with their modifiers in (Draconic Resilience, Mage Armor: T7.3)."""
    dex = ability_mod(scores["dex"])
    kinds = [unarmored] if isinstance(unarmored, str) else list(unarmored or [])
    if armor:
        a = armor_data or _equipment(armor)
        ac = a.get("armor_class")
        if not ac or a.get("armor_category") == "Shield":
            raise ValueError(f"{armor} isn't body armour")
        base = ac["base"] + (min(dex, ac["max_bonus"]) if ac.get("dex_bonus") and ac.get("max_bonus") else
                             dex if ac.get("dex_bonus") else 0)
    else:
        options = [10 + dex, *bases]
        if "barbarian" in kinds:
            options.append(10 + dex + ability_mod(scores["con"]))
        if "monk" in kinds and not shield:
            options.append(10 + dex + ability_mod(scores["wis"]))
        base = max(options)
    return base + (2 if shield else 0) + bonus


def weapon_attack(scores: dict, weapon: str, pb: int, proficient: bool, magic: int = 0,
                  data: dict | None = None) -> dict:
    w = data or _equipment(weapon)
    if "damage" not in w:
        raise ValueError(f"{weapon} isn't a weapon")
    props = {(p.get("index") if isinstance(p, dict) else str(p)) for p in w.get("properties", [])}
    ranged = w.get("weapon_range") == "Ranged"
    if "finesse" in props:
        ability = "str" if ability_mod(scores["str"]) >= ability_mod(scores["dex"]) else "dex"
    else:
        ability = "dex" if ranged else "str"
    m = ability_mod(scores[ability])
    dmg = m + magic
    dice = w["damage"]["damage_dice"]
    return {"to_hit": m + (pb if proficient else 0) + magic,
            "damage": dice + (f"+{dmg}" if dmg > 0 else f"{dmg}" if dmg < 0 else ""),
            "damage_type": (w["damage"].get("damage_type") or {}).get("index", ""), "ability": ability}


def spell_stats(score: int, pb: int) -> dict:
    return {"save_dc": 8 + pb + ability_mod(score), "attack": pb + ability_mod(score)}


@lru_cache(maxsize=None)
def _slot_table(cls: str) -> dict[int, list[int]]:
    out = {}
    for lvl in _srd("Levels"):
        if lvl["class"]["index"] == cls and "subclass" not in lvl and lvl.get("spellcasting"):
            sc = lvl["spellcasting"]
            out[lvl["level"]] = [sc.get(f"spell_slots_level_{i}", 0) for i in range(1, 10)]
    return out


def _trim(slots: list[int]) -> list[int]:
    while slots and slots[-1] == 0:
        slots = slots[:-1]
    return slots


def spell_slots(classes: dict[str, int], third_casters=frozenset(), full_casters=frozenset(),
                half_casters=frozenset(), round_up_casters=frozenset()) -> list[int]:
    """Slots per spell level. One spellcasting class uses its own table; several use the multiclass rule
    (full levels, half of paladin and ranger levels, a third of third-caster levels). Pack classes join
    through `full_casters`, `half_casters` and `third_casters`, and `round_up_casters` for a half caster
    that rounds up and has slots from level 1 (T6.22): the full table at half its level, rounded up, alone
    or in a multiclass. Warlocks use pact magic."""
    full = FULL_CASTERS | set(full_casters)
    half = HALF_CASTERS | set(half_casters)
    third = set(third_casters)
    up = set(round_up_casters)
    casters = {c: l for c, l in classes.items() if c in full | half | third | up}
    if not casters:
        return []
    if len(casters) == 1:
        (cls, level), = casters.items()
        if cls in third:                 # the third-caster table is the full table at ceil(level / 3)
            return _trim(_slot_table("wizard").get(-(-level // 3), [0])) if level >= 3 else []
        if cls in up:
            return _trim(_slot_table("wizard").get(-(-level // 2), [0]))
        own = _slot_table(cls)
        if own:
            return _trim(own.get(level, [0]))
        table = _slot_table("wizard" if cls in full else "paladin")
        return _trim(table.get(level, [0]))
    caster_level = sum(l for c, l in casters.items() if c in full) \
        + sum(l // 2 for c, l in casters.items() if c in half) \
        + sum(l // 3 for c, l in casters.items() if c in third) \
        + sum(-(-l // 2) for c, l in casters.items() if c in up)
    return _trim(_slot_table("wizard").get(caster_level, [0])) if caster_level else []


def pact_slots(warlock_level: int) -> tuple[int, int]:
    """(number of pact slots, their level)."""
    for lvl in _srd("Levels"):
        if lvl["class"]["index"] == "warlock" and "subclass" not in lvl and lvl["level"] == warlock_level:
            sc = lvl["spellcasting"]
            filled = [(i, sc.get(f"spell_slots_level_{i}", 0)) for i in range(1, 6)]
            level, count = max((i, n) for i, n in filled if n) if any(n for _, n in filled) else (0, 0)
            return count, level
    raise ValueError("warlock level must be 1 to 20")


def hit_die(cls: str) -> int:
    return int(_CLASSES[cls]["hit_die"])


def max_hp(classes: dict[str, int], con: int, first: str | None = None) -> int:
    """Fixed hit points: the first class's full die at level 1, the average (rounded up) after that,
    plus the Con modifier each level, never less than 1 per level."""
    first = first or next(iter(classes))
    total, cm = 0, ability_mod(con)
    for cls, levels in classes.items():
        die = hit_die(cls)
        for i in range(levels):
            roll = die if (cls == first and i == 0) else die // 2 + 1
            total += max(1, roll + cm)
    return total


def long_rest(hp: int, max_hp: int, hit_dice: dict[str, int], hit_dice_max: dict[str, int],
              exhaustion: int) -> dict:
    """All hit points, half the total hit dice back (at least one, spread over the largest dice first),
    and one level of exhaustion off."""
    total_max = sum(hit_dice_max.values())
    regain = max(1, total_max // 2)
    out = dict(hit_dice)
    for die in sorted(hit_dice_max, key=lambda d: -int(d[1:])):
        room = hit_dice_max[die] - out.get(die, 0)
        take = min(room, regain)
        out[die] = out.get(die, 0) + take
        regain -= take
    return {"hp": max_hp, "hit_dice": out, "exhaustion": max(0, exhaustion - 1)}


CONDITIONS = ("blinded", "charmed", "deafened", "frightened", "grappled", "incapacitated", "invisible",
              "paralyzed", "petrified", "poisoned", "prone", "restrained", "stunned", "unconscious", "exhaustion")
# conditions that leave a creature incapacitated, which ends its concentration (T3.16)
INCAPACITATING = frozenset({"incapacitated", "paralyzed", "petrified", "stunned", "unconscious"})


def condition_effects(conditions: list[str], exhaustion: int = 0) -> dict:
    unknown = [c for c in conditions if c not in CONDITIONS]
    if unknown:
        raise ValueError(f"unknown condition: {', '.join(unknown)}")
    c = set(conditions)
    incapacitated = bool(c & {"incapacitated", "paralyzed", "petrified", "stunned", "unconscious"})
    e = {
        "incapacitated": incapacitated,
        "attack_disadvantage": bool(c & {"blinded", "frightened", "poisoned", "prone", "restrained"}) or exhaustion >= 3,
        "attacked_with_advantage": bool(c & {"blinded", "paralyzed", "petrified", "restrained", "stunned",
                                             "unconscious"}),
        "check_disadvantage": bool(c & {"frightened", "poisoned"}) or exhaustion >= 1,
        "speed_zero": bool(c & {"grappled", "restrained", "paralyzed", "petrified", "stunned", "unconscious"})
        or exhaustion >= 5,
        "speed_half": exhaustion >= 2,
        "auto_fail_saves": ["str", "dex"] if c & {"paralyzed", "petrified", "stunned", "unconscious"} else [],
        "save_disadvantage": ["all"] if exhaustion >= 3 else (["dex"] if "restrained" in c else []),
        "melee_crit_against": bool(c & {"paralyzed", "unconscious"}),
        "hp_max_halved": exhaustion >= 4,
        "dead": exhaustion >= 6,
        "notes": [],
    }
    if "invisible" in c:
        e["notes"].append("attacks against it have disadvantage; its attacks have advantage")
    if "prone" in c:
        e["notes"].append("melee attacks within 5 ft have advantage against it; ranged attacks have disadvantage")
    if "charmed" in c:
        e["notes"].append("can't attack the charmer; the charmer has advantage on social checks against it")
    if "deafened" in c:
        e["notes"].append("fails any check that requires hearing")
    return e


_FT = re.compile(r"(\d+)\s*ft")


def feet(v) -> int:
    """'60 ft.' or 60 -> 60; anything else -> 0."""
    if isinstance(v, bool):
        return 0
    if isinstance(v, (int, float)):
        return max(0, int(v))
    m = _FT.search(str(v or ""))
    return int(m.group(1)) if m else 0


def darkvision_of_race(race: dict) -> int:
    """SRD races list a `darkvision` trait (60 ft); a pack race may give `darkvision: <feet>`."""
    if not race:
        return 0
    if "darkvision" in race:
        return feet(race["darkvision"])
    traits = race.get("traits") or []
    return 60 if any((t.get("index") if isinstance(t, dict) else t) == "darkvision" for t in traits) else 0
