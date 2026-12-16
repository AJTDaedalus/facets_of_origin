"""Level-up help (TASKS T1.8): features, subclass timing, ability score improvements and multiclass
prerequisites from the SRD 5.1 class data. Hit points stay fixed (the average per level), so a level-up
raises current HP by the same amount as the maximum."""
from functools import lru_cache

from dmsuite.rules5e.core import _CLASSES, _srd

ABBR = {"str": "STR", "dex": "DEX", "con": "CON", "int": "INT", "wis": "WIS", "cha": "CHA"}


@lru_cache(maxsize=None)
def _levels() -> list[dict]:
    return _srd("Levels")


def _features_index() -> dict[str, dict]:
    return {f["index"]: f for f in _srd("Features")}


def features_at(cls: str, level: int, subclass: str | None = None) -> list[dict]:
    feats = _features_index()
    out = []
    for lv in _levels():
        if lv["level"] != level:
            continue
        own = lv["class"]["index"] == cls and "subclass" not in lv
        sub = subclass and lv.get("subclass", {}).get("index") == subclass
        if own or sub:
            for f in lv.get("features", []):
                desc = feats.get(f["index"], {}).get("desc", [])
                out.append({"slug": f["index"], "name": f["name"], "desc": desc})
    return out


def subclass_level(cls: str) -> int | None:
    subs = {s["index"] for s in _CLASSES.get(cls, {}).get("subclasses", [])}
    levels = [lv["level"] for lv in _levels() if lv.get("subclass", {}).get("index") in subs]
    return min(levels) if levels else None


def subclass_options(cls: str) -> list[dict]:
    return [{"slug": s["index"], "name": s["name"]} for s in _CLASSES.get(cls, {}).get("subclasses", [])]


def asi_at(cls: str, level: int) -> bool:
    by = {lv["level"]: lv.get("ability_score_bonuses", 0) for lv in _levels()
          if lv["class"]["index"] == cls and "subclass" not in lv}
    return by.get(level, 0) > by.get(level - 1, 0)


def _requirement(cls: str) -> tuple[str, list[tuple[str, int]], bool] | None:
    """(class name, [(ability, minimum)], any_of) or None when the class has no prerequisite."""
    c = _CLASSES.get(cls)
    if not c:
        return None
    mc = c.get("multi_classing", {})
    if mc.get("prerequisites"):
        return c["name"], [(p["ability_score"]["index"], p["minimum_score"]) for p in mc["prerequisites"]], False
    opts = (mc.get("prerequisite_options") or {}).get("from", {}).get("options", [])
    if opts:
        return c["name"], [(o["ability_score"]["index"], o["minimum_score"]) for o in opts], True
    return None


def multiclass_problems(abilities: dict, current: list[str], new: str) -> list[str]:
    """2014 rule: to take a new class you must meet its prerequisite and those of the classes you have."""
    problems = []
    for cls in [*current, new]:
        req = _requirement(cls)
        if not req:
            continue
        name, needs, any_of = req
        met = [abilities.get(a, 0) >= m for a, m in needs]
        if (any(met) if any_of else all(met)):
            continue
        joiner = " or " if any_of else " and "
        problems.append(f"{name} needs " + joiner.join(f"{ABBR[a]} {m}" for a, m in needs))
    return problems
