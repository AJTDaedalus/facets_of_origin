"""What a target's conditions and cover do to an attack against it (TASKS T6.29). SRD 5.1, Conditions and Cover.

`against(conditions, near)` lists the effects, each with the mode it puts on the roll and the words the card
shows. `near` is whether the attacker is within 5 feet of the target (True, False, or None when the app can't
tell). `net(modes)` folds modes together: advantage and disadvantage from any number of sources cancel.
"""

COVER = {"half": 2, "three-quarters": 5}
# total cover adds nothing to AC: a target behind it can't be targeted directly (SRD 5.1, Cover); the card says so
TOTAL = "total"
TOTAL_WHY = "total cover: the target can't be targeted directly"

# conditions that give attack rolls against a creature advantage at any distance
_ADVANTAGE = ("blinded", "paralyzed", "petrified", "restrained", "stunned", "unconscious")
# conditions that make a hit from within 5 feet a critical hit
_CRIT = ("paralyzed", "unconscious")


def against(conditions, near: bool | None) -> list[dict]:
    """The target's conditions as effects on an attack roll: [{"mode": "adv" | "dis" | None, "why": str}].
    A mode of None is a reminder the app can't settle (a prone target at an unknown distance)."""
    c = set(conditions or [])
    out = [{"mode": "adv", "why": f"target is {x}"} for x in _ADVANTAGE if x in c]
    if "prone" in c:
        if near is True:
            out.append({"mode": "adv", "why": "target is prone, within 5 ft"})
        elif near is False:
            out.append({"mode": "dis", "why": "target is prone, beyond 5 ft"})
        else:
            out.append({"mode": None, "why": "target is prone: advantage within 5 ft, disadvantage beyond"})
    return out


def by_attacker(conditions, exhaustion: int = 0) -> list[dict]:
    """The attacker's own conditions as effects on its attack roll (review N5), in the order the card lists them.
    Frightened gives disadvantage only while the source of fear is in sight, which the app can't tell, so it's
    a reminder with no mode."""
    c = set(conditions or [])
    out = [{"mode": "dis", "why": f"attacker is {x}"} for x in ("blinded", "poisoned", "prone", "restrained") if x in c]
    if exhaustion >= 3:
        out.append({"mode": "dis", "why": f"attacker has exhaustion {exhaustion}"})
    if "invisible" in c:
        out.append({"mode": "adv", "why": "attacker is invisible"})
    if "frightened" in c:
        out.append({"mode": None, "why": "attacker is frightened: disadvantage while it can see the source of its fear"})
    return out


def crit_against(conditions, near: bool | None) -> str | None:
    """Why a hit is a critical hit (a paralyzed or unconscious target, attacked from within 5 ft), or None."""
    if near is not True:
        return None
    hit = [x for x in _CRIT if x in set(conditions or [])]
    return f"target is {hit[0]}, within 5 ft" if hit else None


def net(modes) -> str | None:
    """Advantage, disadvantage or neither from several sources: one of each cancels, however many there are."""
    m = {x for x in modes if x in ("adv", "dis")}
    return None if len(m) != 1 else m.pop()


def cover_bonus(cover: str | None) -> int:
    if cover is None:
        return 0
    if cover not in COVER:
        raise ValueError(f"cover is {' or '.join(COVER)}")
    return COVER[cover]
