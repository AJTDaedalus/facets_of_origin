"""Level-up help (TASKS T1.8, T6.21): features, subclass timing, ability score improvements and multiclass
prerequisites. SRD 5.1 classes and pack classes are read through the same rules (rules5e.classes); pass the
sheet's `look` to see the campaign's packs. Hit points stay fixed (the average per level), so a level-up
raises current HP by the same amount as the maximum."""
from dmsuite.rules5e import classes as C

ABBR = C.ABBR


def features_at(cls: str, level: int, subclass: str | None = None, look=None) -> list[dict]:
    rows = [f for f in C.class_rules(cls, look).get("features", []) if f["level"] == level]
    rows += [f for f in C.subclass_rules(subclass, look).get("features", []) if f["level"] == level]
    return [{"slug": f["slug"], "name": f["name"], "desc": f["desc"]} for f in rows]


def subclass_level(cls: str, look=None) -> int | None:
    return C.class_rules(cls, look).get("subclass_level")


def subclass_options(cls: str, look=None) -> list[dict]:
    return C.subclass_options(cls, look)


def asi_at(cls: str, level: int, look=None) -> bool:
    return level in (C.class_rules(cls, look).get("asi_levels") or [])


def multiclass_problems(abilities: dict, current: list[str], new: str, look=None) -> list[str]:
    """2014 rule: to take a new class you must meet its prerequisite and those of the classes you have."""
    problems = []
    for cls in [*current, new]:
        rules = C.class_rules(cls, look)
        req = rules.get("multiclass")
        if not req or not req["needs"]:
            continue
        met = [abilities.get(a, 0) >= m for a, m in req["needs"]]
        if (any(met) if req["any"] else all(met)):
            continue
        joiner = " or " if req["any"] else " and "
        problems.append(f"{rules['name']} needs " + joiner.join(f"{ABBR[a]} {m}" for a, m in req["needs"]))
    return problems
