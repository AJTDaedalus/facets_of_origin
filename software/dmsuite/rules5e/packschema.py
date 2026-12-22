"""The schema for pack mechanics (TASKS T6.21, DECISIONS P6-D8, P6-D2), checked when a pack loads.

A pack's class, subclass, feat, race, subrace and background entries may carry the keys below, and the
engine reads them through `rules5e.classes` exactly as it reads the bundled SRD data. Every key is optional,
so an entry copied in the SRD's own shape still loads. `problems(kind, data)` returns readable problems, one
per bad key, for the pack status page; an entry with any problem isn't loaded. docs/DESIGN_dm_suite.md
("Pack mechanics") has an invented example of each kind.
"""
import difflib
import json
from functools import lru_cache

from dmsuite.rules5e.core import ABILITIES, SKILLS, feet
from dmsuite.rules5e.damage import TYPES as DAMAGE_TYPES

CASTER_TYPES = ("full", "half", "half_round_up", "third", "pact")
REFILLS = ("short", "long", "long_part_short")
SIZES = ("Tiny", "Small", "Medium", "Large", "Huge", "Gargantuan")
HIT_DICE = (4, 6, 8, 10, 12)
PASSIVES = ("perception", "investigation", "insight")
# true/false keys a class or subclass feature, or a feat, may carry for the table (T6.61): never surprised,
# advantage on initiative, and (Feral Instinct's shape) acts on a surprised first turn by raging first
FEAT_FLAGS = ("no_surprise", "initiative_advantage")
FEATURE_FLAGS = ("no_surprise", "initiative_advantage", "surprise_rage")
ABILITY_LIST = ", ".join(ABILITIES)


def _int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _level(v) -> bool:
    return _int(v) and 1 <= v <= 20


def _level_key(k) -> bool:
    return _level(k) or (isinstance(k, str) and k.isdecimal() and 1 <= int(k) <= 20)


def _ref(v) -> str | None:
    """'wis', or an SRD reference {"index": "wis"}; None for anything else."""
    if isinstance(v, str):
        return v
    if isinstance(v, dict) and isinstance(v.get("index"), str):
        return v["index"]
    return None


def by_level_table(v, ok) -> bool:
    """A mapping of levels (1-20) to values that pass `ok`."""
    return isinstance(v, dict) and bool(v) and all(_level_key(k) and ok(x) for k, x in v.items())


def _count(v) -> bool:
    return (_int(v) and 0 <= v <= 99) or by_level_table(v, lambda x: _int(x) and 0 <= x <= 99)


def ability_map(v, low=-10, high=10) -> bool:
    """{"str": 2} or the SRD's [{"ability_score": {"index": "str"}, "bonus": 2}]."""
    if isinstance(v, dict):
        return all(k in ABILITIES and _int(x) and low <= x <= high for k, x in v.items())
    if isinstance(v, list):
        return all(isinstance(x, dict) and _ref(x.get("ability_score")) in ABILITIES and _int(x.get("bonus"))
                   for x in v)
    return False


def _prereqs(v) -> bool:
    """{"str": 13} or the SRD's [{"ability_score": {"index": "str"}, "minimum_score": 13}]."""
    if isinstance(v, dict):
        return all(k in ABILITIES and _int(x) and 1 <= x <= 30 for k, x in v.items())
    if isinstance(v, list):
        return all(isinstance(x, dict) and (_ref(x.get("ability_score")) is None and "ability_score" not in x
                                            or _ref(x.get("ability_score")) in ABILITIES and _int(x.get("minimum_score")))
                   for x in v)
    return False


def _names(v) -> bool:
    """A list of names or SRD references."""
    return isinstance(v, list) and all(_ref(x) or (isinstance(x, dict) and isinstance(x.get("name"), str)) for x in v)


def _text(v) -> bool:
    return isinstance(v, str) or (isinstance(v, list) and all(isinstance(x, str) for x in v))


def _resource(i: int, r) -> list[str]:
    at = f"resources[{i}]"
    if not isinstance(r, dict):
        return [f"{at} must be a mapping with id, name, max and refill"]
    out = []
    rid = r.get("id")
    if not (isinstance(rid, str) and rid and len(rid) <= 40 and all(c.isalnum() or c == "-" for c in rid)
            and rid == rid.lower()):
        out.append(f"{at}.id must be lowercase letters, digits and dashes (up to 40)")
    if not isinstance(r.get("name"), str) or not r["name"].strip():
        out.append(f"{at} needs a name")
    mx = r.get("max")
    by_ability = isinstance(mx, dict) and "ability" in mx
    if by_ability:
        if mx.get("ability") not in ABILITIES or not all(_int(mx.get(k, 0)) for k in ("min", "plus")) \
                or set(mx) - {"ability", "min", "plus"}:
            out.append(f"{at}.max with an ability takes ability ({ABILITY_LIST}), and whole numbers min and plus")
    elif not _count(mx):
        out.append(f"{at}.max must be a number, a table by level ({{1: 2, 5: 3}}) or {{ability: cha, min: 1}}")
    if r.get("refill") not in REFILLS:
        out.append(f"{at}.refill must be short, long or long_part_short")
    if "level" in r and not _level(r["level"]):
        out.append(f"{at}.level must be a level from 1 to 20")
    if "die" in r and not (isinstance(r["die"], str) or by_level_table(r["die"], lambda x: isinstance(x, str))):
        out.append(f"{at}.die must be a die such as d8, or a table of dice by level")
    if "short_regain" in r and not (_int(r["short_regain"]) and r["short_regain"] >= 0):
        out.append(f"{at}.short_regain must be a whole number")
    for k in ("unit", "detail"):
        if k in r and not isinstance(r[k], str):
            out.append(f"{at}.{k} must be text")
    return out


def _requires(r) -> bool:
    """An option's prerequisite: {level: 5, feature: pact-of-the-blade, spell: eldritch-blast}, each optional."""
    return isinstance(r, dict) and set(r) <= {"level", "feature", "spell"} and ("level" not in r or _level(r["level"])) \
        and all(isinstance(r[k], str) for k in ("feature", "spell") if k in r)


def _option(o) -> bool:
    return isinstance(o, str) or (isinstance(o, dict) and isinstance(o.get("name"), str)
                                  and ("slug" not in o or isinstance(o["slug"], str))
                                  and ("requires" not in o or _requires(o["requires"]))
                                  and ("desc" not in o or _text(o["desc"])))


# An option's `effect` (T6.73, T6.74): what a picked fighting style or maneuver does, as fields the sheet reads.
# armored_ac and ranged_to_hit are bonuses (Defense, Archery), one_hand_damage a bonus to one-handed melee
# damage (Dueling), offhand_mod adds the ability modifier to off-hand damage (Two-Weapon Fighting),
# reroll_below rerolls two-handed damage dice under it once (Great Weapon Fighting), reaction makes the option
# a reaction reminder (with needs_shield for Protection), and spends names the resource a maneuver uses, with
# adds saying where its die goes.
EFFECT_ADDS = ("attack", "damage", "roll")
EFFECT_KEYS = frozenset({"armored_ac", "ranged_to_hit", "one_hand_damage", "offhand_mod", "reroll_below", "reaction",
                         "needs_shield", "spends", "adds"})


def _effect(at: str, e) -> list[str]:
    if not isinstance(e, dict):
        return [f"{at}.effect must be a mapping, such as {{spends: tactic-dice, adds: damage}}"]
    out = []
    for k in ("armored_ac", "ranged_to_hit", "one_hand_damage"):
        if k in e and not (_int(e[k]) and 0 <= e[k] <= 10):
            out.append(f"{at}.effect.{k} must be a whole number from 0 to 10")
    if "reroll_below" in e and not (_int(e["reroll_below"]) and 2 <= e["reroll_below"] <= 6):
        out.append(f"{at}.effect.reroll_below must be a whole number from 2 to 6")
    for k in ("offhand_mod", "reaction", "needs_shield"):
        if k in e and not isinstance(e[k], bool):
            out.append(f"{at}.effect.{k} must be true or false")
    if "spends" in e:
        rid = e["spends"]
        if not (isinstance(rid, str) and rid and len(rid) <= 40 and all(c.isalnum() or c == "-" for c in rid)
                and rid == rid.lower()):
            out.append(f"{at}.effect.spends must be a resource id (lowercase letters, digits and dashes)")
        if e.get("adds", "roll") not in EFFECT_ADDS:
            out.append(f"{at}.effect.adds must be one of {', '.join(EFFECT_ADDS)}")
    elif "adds" in e:
        out.append(f"{at}.effect.adds goes with spends")
    return out


# What an item, a feature or a feat does to the sheet's numbers (T7.2, P7-D3). rules5e.effects says what each key
# means. A bonus is a whole number, a table by level, or {ability: cha, min: 1}.
WHENS = ("armored", "unarmored", "shield", "no_shield", "no_heavy", "conscious")
BONUS_KEYS = {"ac": 10, "saves": 10, "checks": 10, "initiative": 20, "speed": 120, "spell_attack": 10, "spell_dc": 10,
              "pb": 5}
EFFECTS_KEYS = frozenset({*BONUS_KEYS, "speed_min", "ability_set", "ability_add", "ability_max", "unarmored_ac",
                          "resist", "save_prof", "half_prof_checks", "when"})
FEATURE_EFFECTS_KEYS = EFFECTS_KEYS | {"hp_per_level"}


def _bonus(v, most: int) -> bool:
    fits = lambda x: _int(x) and -most <= x <= most
    if isinstance(v, dict) and "ability" in v:
        return v["ability"] in ABILITIES and set(v) <= {"ability", "min"} and fits(v.get("min", 0))
    return fits(v) or by_level_table(v, fits)


def effects_problems(at: str, e, feature: bool = False) -> list[str]:
    """Readable problems with an `effects` mapping. `feature` allows hp_per_level, which counts class levels."""
    if not isinstance(e, dict):
        return [f"{at} must be a mapping, such as {{ac: 1, saves: 1}}"]
    out = [f"{at}.{k} must be a whole number up to {most}, a table by level, or {{ability: cha, min: 1}}"
           for k, most in BONUS_KEYS.items() if k in e and not _bonus(e[k], most)]
    if "hp_per_level" in e and not (feature and _int(e["hp_per_level"]) and 0 <= e["hp_per_level"] <= 10):
        out.append(f"{at}.hp_per_level is for class and subclass features, a whole number from 0 to 10")
    for k, lo, hi in (("ability_set", 1, 30), ("ability_add", 1, 10)):
        if k in e and not (isinstance(e[k], dict) and e[k] and ability_map(e[k], lo, hi)):
            out.append(f"{at}.{k} must map abilities to numbers from {lo} to {hi} ({ABILITY_LIST})")
    for k, lo, hi in (("ability_max", 1, 30), ("speed_min", 0, 300)):
        if k in e and not (_int(e[k]) and lo <= e[k] <= hi):
            out.append(f"{at}.{k} must be a whole number from {lo} to {hi}")
    u = e.get("unarmored_ac")
    if "unarmored_ac" in e and not (isinstance(u, dict) and _int(u.get("base")) and 1 <= u["base"] <= 30
                                    and set(u) <= {"base", "add"} and isinstance(u.get("add", []), list)
                                    and all(a in ABILITIES for a in u.get("add", []))):
        out.append(f"{at}.unarmored_ac must be {{base: 13, add: [dex]}}")
    if "resist" in e and not (isinstance(e["resist"], list) and all(t in DAMAGE_TYPES for t in e["resist"])):
        out.append(f"{at}.resist must be a list of damage types ({', '.join(DAMAGE_TYPES)})")
    for k in ("save_prof", "half_prof_checks"):
        if k in e and not (isinstance(e[k], list) and all(a in ABILITIES for a in e[k])):
            out.append(f"{at}.{k} must be a list of abilities ({ABILITY_LIST})")
    w = [e["when"]] if isinstance(e.get("when"), str) else e.get("when", [])
    if not (isinstance(w, list) and all(x in WHENS for x in w)):
        out.append(f"{at}.when must be one or more of {', '.join(WHENS)}")
    return out


def _magic_item(data: dict) -> list[str]:
    return effects_problems("effects", data["effects"]) if "effects" in data else []


def _feature(i: int, f) -> list[str]:
    at = f"features[{i}]"
    if not isinstance(f, dict):
        return [f"{at} must be a mapping with level and name"]
    out = []
    if not _level(f.get("level")):
        out.append(f"{at}.level must be a level from 1 to 20")
    if not isinstance(f.get("name"), str) or not f["name"].strip():
        out.append(f"{at} needs a name")
    if "slug" in f and not (isinstance(f["slug"], str) and f["slug"]):
        out.append(f"{at}.slug must be text")
    if "desc" in f and not _text(f["desc"]):
        out.append(f"{at}.desc must be text or a list of paragraphs")
    for k in FEATURE_FLAGS:
        if k in f and not isinstance(f[k], bool):
            out.append(f"{at}.{k} must be true or false")
    if "effects" in f:
        out += effects_problems(f"{at}.effects", f["effects"], feature=True)
    if "choose" in f:
        ch = f["choose"]
        if not isinstance(ch, dict):
            out.append(f"{at}.choose must be a mapping with count and options")
        else:
            if not _count(ch.get("count", 1)):
                out.append(f"{at}.choose.count must be a number or a table by level")
            if not (isinstance(ch.get("options"), list) and ch["options"] and all(_option(o) for o in ch["options"])):
                out.append(f"{at}.choose.options must list the options (names, or slug and name)")
            else:
                for j, o in enumerate(ch["options"], 1):
                    if isinstance(o, dict) and "effect" in o:
                        out += _effect(f"{at}.choose.options[{j}]", o["effect"])
    return out


def _spell_tables(data: dict, out: list[str]) -> None:
    for k in ("cantrips_known", "spells_known"):
        if k in data and not by_level_table(data[k], lambda x: _int(x) and 0 <= x <= 99):
            out.append(f"{k} must be a table of numbers by level")
    if "prepares" in data:
        p = data["prepares"]
        if not isinstance(p, dict) or p.get("ability") not in ABILITIES or p.get("divisor", 1) not in (1, 2, 3):
            out.append(f"prepares takes ability ({ABILITY_LIST}) and divisor (1, 2 or 3)")


def _desc(data: dict, out: list[str]) -> None:
    if "desc" in data and not _text(data["desc"]):
        out.append("desc must be text or a list of paragraphs")


def _caster(data: dict, out: list[str]) -> None:
    if "spellcasting_type" in data and data["spellcasting_type"] not in CASTER_TYPES:
        out.append("spellcasting_type must be one of " + ", ".join(CASTER_TYPES))
    if "spellcasting_ability" in data and _ref(data["spellcasting_ability"]) not in ABILITIES:
        out.append(f"spellcasting_ability must be one of {ABILITY_LIST}")


def _features_and_resources(data: dict, out: list[str]) -> None:
    if "features" in data:
        if not isinstance(data["features"], list):
            out.append("features must be a list")
        else:
            for i, f in enumerate(data["features"], 1):
                out.extend(_feature(i, f))
    if "resources" in data:
        if not isinstance(data["resources"], list):
            out.append("resources must be a list")
        else:
            for i, r in enumerate(data["resources"], 1):
                out.extend(_resource(i, r))


def _class(data: dict) -> list[str]:
    out: list[str] = []
    _desc(data, out)
    if "hit_die" in data and data["hit_die"] not in HIT_DICE:
        out.append("hit_die must be 4, 6, 8, 10 or 12")
    if "saves" in data and not (isinstance(data["saves"], list) and all(s in ABILITIES for s in data["saves"])):
        out.append(f"saves must be a list of abilities ({ABILITY_LIST})")
    if "subclass_level" in data and not _level(data["subclass_level"]):
        out.append("subclass_level must be a level from 1 to 20")
    if "asi_levels" in data and not (isinstance(data["asi_levels"], list) and all(_level(x) for x in data["asi_levels"])):
        out.append("asi_levels must be a list of levels from 1 to 20")
    if "multiclass" in data:
        m = data["multiclass"]
        any_of = m.get("any") if isinstance(m, dict) else None
        if not isinstance(m, dict) or not (_prereqs({k: v for k, v in m.items() if k != "any"})
                                           and (any_of is None or _prereqs(any_of))):
            out.append("multiclass must map abilities to minimum scores ({wis: 13}), with `any:` for either-or")
    if "skill_choices" in data:
        sc = data["skill_choices"]
        if not (isinstance(sc, dict) and isinstance(sc.get("count"), int) and not isinstance(sc["count"], bool)
                and 0 <= sc["count"] <= len(SKILLS)
                and ("from" not in sc or isinstance(sc["from"], list) and all(x in SKILLS for x in sc["from"]))):
            out.append("skill_choices must be {count: 2, from: [athletics, stealth]}, without `from` for any skill")
    _spell_tables(data, out)
    _caster(data, out)
    _features_and_resources(data, out)
    return out


def _subclass(data: dict) -> list[str]:
    out: list[str] = []
    if not _ref(data.get("class")):
        out.append("class must name the class this subclass belongs to")
    if "spell_list" in data and not (isinstance(data["spell_list"], str) and data["spell_list"]):
        out.append("spell_list must name the class whose spell list the subclass uses (such as wizard)")
    _spell_tables(data, out)
    _desc(data, out)
    _caster(data, out)
    _features_and_resources(data, out)
    return out


def _feat(data: dict) -> list[str]:
    out: list[str] = []
    _desc(data, out)
    for k, lo, hi in (("hp_per_level", 0, 10), ("initiative", -10, 20), ("speed", -30, 60)):
        if k in data and not (_int(data[k]) and lo <= data[k] <= hi):
            out.append(f"{k} must be a whole number from {lo} to {hi}")
    if "passive" in data and not (isinstance(data["passive"], dict) and all(
            k in PASSIVES and _int(v) and -10 <= v <= 20 for k, v in data["passive"].items())):
        out.append("passive must map perception, investigation or insight to a bonus")
    if "ability_increase" in data:
        a = data["ability_increase"]
        chooser = isinstance(a, dict) and "from" in a
        ok = (chooser and isinstance(a["from"], list) and a["from"] and all(x in ABILITIES for x in a["from"])
              and _int(a.get("amount", 1)) and 1 <= a.get("amount", 1) <= 2 and set(a) <= {"from", "amount"}) \
            or (not chooser and ability_map(a, 1, 2) and isinstance(a, dict))
        if not ok:
            out.append(f"ability_increase must be {{str: 1}} or {{from: [str, dex], amount: 1}} ({ABILITY_LIST})")
    if "prerequisites" in data and not _prereqs(data["prerequisites"]):
        out.append("prerequisites must map abilities to minimum scores ({str: 13})")
    if "effects" in data:
        out += effects_problems("effects", data["effects"])
    for k in FEAT_FLAGS:
        if k in data and not isinstance(data[k], bool):
            out.append(f"{k} must be true or false")
    return out


def _race(data: dict) -> list[str]:
    out: list[str] = []
    _desc(data, out)
    if "ability_bonuses" in data and not ability_map(data["ability_bonuses"], -4, 4):
        out.append(f"ability_bonuses must map abilities to bonuses ({{dex: 2}}) ({ABILITY_LIST})")
    if "ability_bonus_options" in data:
        o = data["ability_bonus_options"]
        simple = isinstance(o, dict) and isinstance(o.get("from"), list)
        ok = isinstance(o, dict) and _int(o.get("choose")) and (
            (simple and all(x in ABILITIES for x in o["from"]) and _int(o.get("amount", 1)))
            or (isinstance(o.get("from"), dict) and isinstance(o["from"].get("options"), list)))
        if not ok:
            out.append("ability_bonus_options must be {choose: 2, from: [str, dex], amount: 1}")
    if "hp_per_level" in data and not (_int(data["hp_per_level"]) and 0 <= data["hp_per_level"] <= 5):
        out.append("hp_per_level must be a whole number from 0 to 5")
    if "size" in data and data["size"] not in SIZES:
        out.append("size must be one of " + ", ".join(SIZES))
    for k in ("speed", "darkvision"):
        v = data.get(k)
        if k in data and not ((_int(v) and 0 <= v <= 300)
                              or (isinstance(v, str) and (feet(v) > 0 or v.strip().startswith("0")))):
            out.append(f"{k} must be a number of feet (30, or \"30 ft.\")")
    for k in ("languages", "traits", "racial_traits", "tools", "starting_proficiencies"):
        if k in data and not _names(data[k]):
            out.append(f"{k} must be a list of names")
    out.extend(_skills(data))
    return out


def _skills(data: dict) -> list[str]:
    if "skills" in data and not (isinstance(data["skills"], list)
                                 and all(isinstance(x, str) and x in SKILLS for x in data["skills"])):
        return ["skills must be a list of skill slugs (such as perception or animal-handling)"]
    return []


def _background(data: dict) -> list[str]:
    out = _skills(data)
    _desc(data, out)
    for k in ("languages", "tools", "starting_proficiencies"):
        if k in data and not _names(data[k]):
            out.append(f"{k} must be a list of names")
    return out


CHECKS = {"class": _class, "subclass": _subclass, "feat": _feat, "race": _race, "subrace": _race,
          "background": _background, "magic-item": _magic_item}


def problems(kind: str, data: dict) -> list[str]:
    check = CHECKS.get(kind)
    try:
        return check(data) if check else []
    except (TypeError, ValueError, AttributeError, KeyError) as e:      # a shape no check expected (review K2)
        return [f"can't read this {kind}'s data ({type(e).__name__}: {e})"]


# --- unknown keys (T6.56) ---------------------------------------------------------------------------------
# A key the loader doesn't know is ignored, so a misspelt `hit_dei` silently does nothing. `unknown_keys` says
# so, as warnings: an entry still loads, so a pack written for an older or newer suite keeps working. A kind's
# known keys are the SRD's own keys for it (an entry copied in the SRD's shape), the schema's keys above, and
# extension keys other parts of the suite write.
SCHEMA_KEYS = {
    "class": {"desc", "hit_die", "saves", "subclass_level", "asi_levels", "multiclass", "cantrips_known",
              "spells_known", "prepares", "spellcasting_type", "spellcasting_ability", "features", "resources",
              "skill_choices"},
    "subclass": {"class", "spell_list", "cantrips_known", "spells_known", "prepares", "desc", "spellcasting_type",
                 "spellcasting_ability", "features", "resources"},
    "feat": {"desc", "hp_per_level", "initiative", "speed", "passive", "ability_increase", "prerequisites",
             "effects", *FEAT_FLAGS},
    "race": {"desc", "ability_bonuses", "ability_bonus_options", "hp_per_level", "size", "speed", "darkvision",
             "languages", "traits", "racial_traits", "tools", "starting_proficiencies", "skills"},
    "background": {"desc", "skills", "languages", "tools", "starting_proficiencies"},
    "magic-item": {"effects"},
}
SCHEMA_KEYS["subrace"] = SCHEMA_KEYS["race"] | {"race"}
# written by the importer (dmsuite/importer) beside the SRD's shape, for the GM to read: a subclass's spell
# table as the book prints it, an item's attunement and charges, a feat's prerequisite as text, and a
# background's language choices
EXTENSION_KEYS = {"subclass": {"spells_by_level"}, "magic-item": {"attunement", "charges", "recharge"},
                  "feat": {"prerequisite"}, "background": {"language_choices"}}
FEATURE_KEYS = frozenset({"level", "name", "slug", "desc", "choose", "effects", *FEATURE_FLAGS})
CHOOSE_KEYS = frozenset({"count", "options", "type"})
OPTION_KEYS = frozenset({"name", "slug", "requires", "effect", "desc"})
RESOURCE_KEYS = frozenset({"id", "name", "max", "refill", "level", "die", "short_regain", "unit", "detail"})
PREPARES_KEYS = frozenset({"ability", "divisor"})
BONUS_OPTION_KEYS = frozenset({"choose", "from", "amount", "type"})       # `type` is in the SRD's own shape
FUZZY_MAX = 3            # more unknown keys than this in one object reads as a data dump: no suggestions (J4)
KEY_SHOWN = 40           # characters of an unknown key a warning shows


@lru_cache(maxsize=None)
def srd_keys(kind: str) -> frozenset:
    """Every key the bundled SRD data uses for one compendium kind."""
    from dmsuite.compendium.fetch_srd import DATA_DIR
    from dmsuite.compendium.index import SRD_KINDS
    out: set[str] = set()
    for name, k in SRD_KINDS.items():
        f = DATA_DIR / f"5e-SRD-{name}.json"
        if k == kind and f.is_file():
            for e in json.loads(f.read_text(encoding="utf-8")):
                out |= set(e)
    return frozenset(out)


@lru_cache(maxsize=None)
def known_keys(kind: str) -> frozenset:
    return frozenset(srd_keys(kind) | SCHEMA_KEYS.get(kind, set()) | EXTENSION_KEYS.get(kind, set()))


@lru_cache(maxsize=None)
def _ordered(known: frozenset) -> tuple:
    return tuple(sorted(known))


@lru_cache(maxsize=4096)
def _near(key: str, known: frozenset) -> str | None:
    near = difflib.get_close_matches(key, _ordered(known), n=1, cutoff=0.75)
    return near[0] if near else None


def _shown(k) -> str:
    if isinstance(k, str) and len(k) > KEY_SHOWN:
        return repr(k[:KEY_SHOWN]) + "…"
    return repr(k)


def unknown(keys, known, at: str = "") -> list[str]:
    """One warning per key not in `known`, naming the close one when there is one. The close match is looked
    for only when few keys in the object are unknown, once per key, and a long key is cut (review J4)."""
    known = known if isinstance(known, frozenset) else frozenset(known)
    bad = [k for k in keys if k not in known]
    fuzzy = len(bad) <= FUZZY_MAX
    out = []
    for k in bad:
        near = _near(str(k), known) if fuzzy and len(str(k)) <= 2 * KEY_SHOWN else None
        out.append(f"{at}unknown key {_shown(k)} is ignored" + (f" (did you mean {near}?)" if near else ""))
    return out


def unknown_keys(kind: str, data: dict) -> list[str]:
    """Warnings for keys in an entry's data that nothing reads, at the top and in the nested shapes the schema
    knows. Shapes the schema refuses are left to `problems`."""
    if not isinstance(data, dict):
        return []
    out = unknown(data, known_keys(kind))
    if kind in ("magic-item", "feat") and isinstance(data.get("effects"), dict):
        out += unknown(data["effects"], EFFECTS_KEYS, "effects: ")
    if kind in ("class", "subclass"):
        for i, f in enumerate(data.get("features") or [] if isinstance(data.get("features"), list) else [], 1):
            if not isinstance(f, dict):
                continue
            out += unknown(f, FEATURE_KEYS, f"features[{i}]: ")
            if isinstance(f.get("effects"), dict):
                out += unknown(f["effects"], FEATURE_EFFECTS_KEYS, f"features[{i}].effects: ")
            ch = f.get("choose")
            if isinstance(ch, dict):
                out += unknown(ch, CHOOSE_KEYS, f"features[{i}].choose: ")
                for j, o in enumerate(ch.get("options") or [] if isinstance(ch.get("options"), list) else [], 1):
                    if isinstance(o, dict):
                        out += unknown(o, OPTION_KEYS, f"features[{i}].choose.options[{j}]: ")
                        if isinstance(o.get("effect"), dict):
                            out += unknown(o["effect"], EFFECT_KEYS, f"features[{i}].choose.options[{j}].effect: ")
        for i, r in enumerate(data.get("resources") or [] if isinstance(data.get("resources"), list) else [], 1):
            if isinstance(r, dict):
                out += unknown(r, RESOURCE_KEYS, f"resources[{i}]: ")
        if isinstance(data.get("prepares"), dict):
            out += unknown(data["prepares"], PREPARES_KEYS, "prepares: ")
    if kind in ("race", "subrace") and isinstance(data.get("ability_bonus_options"), dict):
        out += unknown(data["ability_bonus_options"], BONUS_OPTION_KEYS, "ability_bonus_options: ")
    return out
