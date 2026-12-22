"""Rests under the 2014 rules (TASKS T4.8, P4-D5). Each function takes a sheet and its derived numbers and
returns the sheet after, with a note of what happened for the GM and the event."""
import random

from dmsuite.rules5e import core as R
from dmsuite.rules5e import play as P
from dmsuite.rules5e.sheet import DeathSaves, HP, Sheet

DIES = ("d4", "d6", "d8", "d10", "d12")


class RestError(ValueError):
    pass


def _rebuild(sheet: Sheet, **update) -> Sheet:
    """Validate again, so the sheet's own rules run (HP above 0 clears death saves)."""
    return Sheet.model_validate({**sheet.model_dump(), **update})


def _refused(sheet: Sheet) -> str | None:
    if sheet.death_saves.dead:
        return f"{sheet.name} is dead"
    return None


def long_rest(sheet: Sheet, derived: dict) -> tuple[Sheet, dict]:
    """All HP, temporary HP gone, half the total hit dice back (at least one, largest first), every spell
    slot and pact slot, short and long resources (class resources too), death saves cleared, one level of exhaustion off. A
    character has to have at least 1 hit point at the start of the rest to gain its benefits."""
    why = _refused(sheet)
    if why is None and sheet.hp.current is not None and sheet.hp.current <= 0:
        why = f"{sheet.name} is at 0 hit points and can't benefit from a long rest"
    if why:
        return sheet, {"benefit": False, "reason": why}
    hd_max = derived["hit_dice_max"]
    have = {d: n - sheet.hit_dice_used.get(d, 0) for d, n in hd_max.items()}
    after = R.long_rest(sheet.hp.current or 0, derived["max_hp"], have, hd_max, sheet.exhaustion)
    used = {d: hd_max[d] - after["hit_dice"][d] for d in hd_max}
    resources = [r.model_copy(update={"used": 0}) if r.reset in ("short", "long") else r for r in sheet.resources]
    out = _rebuild(sheet, hp=HP(current=derived["max_hp"], temp=0).model_dump(), hit_dice_used=used,
                   slots_used=[], pact_used=0, mage_armor=False, resources=[r.model_dump() for r in resources],
                   class_resources_used=P.refill(derived.get("class_resources", []), sheet.class_resources_used, "long"),
                   death_saves=DeathSaves().model_dump(), exhaustion=after["exhaustion"])
    return out, {"benefit": True, "hp_regained": derived["max_hp"] - (sheet.hp.current or 0),
                 "hit_dice_regained": sum(sheet.hit_dice_used.get(d, 0) - used[d] for d in hd_max),
                 "exhaustion": out.exhaustion}


def short_rest(sheet: Sheet, derived: dict) -> tuple[Sheet, dict]:
    """Pact slots and short-rest resources come back, class resources by their refill (T6.18). Hit dice are spent one at a time (spend_hit_die)."""
    why = _refused(sheet)
    if why:
        return sheet, {"benefit": False, "reason": why}
    resources = [r.model_copy(update={"used": 0}) if r.reset == "short" else r for r in sheet.resources]
    out = _rebuild(sheet, pact_used=0, resources=[r.model_dump() for r in resources],
                   class_resources_used=P.refill(derived.get("class_resources", []), sheet.class_resources_used, "short"))
    return out, {"benefit": True, "hit_dice_left": hit_dice_left(sheet, derived)}


def hit_dice_left(sheet: Sheet, derived: dict) -> dict[str, int]:
    return {d: n - sheet.hit_dice_used.get(d, 0) for d, n in derived["hit_dice_max"].items()}


def spend_hit_die(sheet: Sheet, derived: dict, die: str, rng: random.Random | None = None) -> tuple[Sheet, dict]:
    """Roll one hit die and add the CON modifier: at least 0 HP regained, at most up to the maximum."""
    why = _refused(sheet)
    if why:
        raise RestError(why)
    left = hit_dice_left(sheet, derived)
    if die not in DIES or left.get(die, 0) <= 0:
        raise RestError(f"{sheet.name} has no {die} hit dice left")
    rng = rng or random.SystemRandom()
    roll = rng.randint(1, int(die[1:]))
    con = derived["mods"]["con"]
    hp0 = sheet.hp.current or 0
    hp = min(derived["max_hp"], hp0 + max(0, roll + con))
    used = {**sheet.hit_dice_used, die: sheet.hit_dice_used.get(die, 0) + 1}
    out = _rebuild(sheet, hp={**sheet.hp.model_dump(), "current": hp}, hit_dice_used=used)
    return out, {"die": die, "roll": roll, "con": con, "healed": hp - hp0, "hp": hp, "left": left[die] - 1}
