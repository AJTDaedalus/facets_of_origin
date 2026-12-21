"""Saving throws for group saves (TASKS T3.13, DECISIONS P3-D9)."""
ABILITIES = ("str", "dex", "con", "int", "wis", "cha")
SCORE = {"str": "strength", "dex": "dexterity", "con": "constitution", "int": "intelligence", "wis": "wisdom",
         "cha": "charisma"}
MODES = ("normal", "advantage", "disadvantage")


def monster_bonus(data: dict, ability: str) -> int:
    """A monster's save bonus: its listed proficiency if the stat block has one, else the ability modifier."""
    if ability not in ABILITIES:
        raise ValueError(f"an ability is one of {', '.join(ABILITIES)}")
    for p in (data or {}).get("proficiencies") or []:
        idx = ((p or {}).get("proficiency") or {}).get("index")
        if idx == f"saving-throw-{ability}" and isinstance(p.get("value"), int):
            return p["value"]
    listed = (data or {}).get(f"{SCORE[ability]}_save")         # the Open5e form (review C10)
    if isinstance(listed, int) and not isinstance(listed, bool):
        return listed
    score = (data or {}).get(SCORE[ability])
    return (score - 10) // 2 if isinstance(score, int) and not isinstance(score, bool) else 0


def expr(bonus: int, mode: str = "normal") -> str:
    """The dice for a save: d20, or two keeping the higher or lower."""
    if mode not in MODES:
        raise ValueError(f"a roll is one of {', '.join(MODES)}")
    d = {"normal": "d20", "advantage": "2d20kh1", "disadvantage": "2d20kl1"}[mode]
    return d + (f"+{bonus}" if bonus > 0 else f"{bonus}" if bonus < 0 else "")


def damage_taken(amount: int, success: bool, half: bool) -> int:
    """Full damage on a failed save; half (rounded down) or none on a success."""
    if not success:
        return amount
    return amount // 2 if half else 0


def parts_taken(amounts: list[int], success: bool, half: bool) -> list[int]:
    """`damage_taken` for damage of several types (review R18), split back into its parts: the whole is halved and
    rounded down once, so the parts add up to `damage_taken` of their sum."""
    out, so_far, given = [], 0, 0
    for n in amounts:
        so_far += n
        out.append(damage_taken(so_far, success, half) - given)
        given += out[-1]
    return out
