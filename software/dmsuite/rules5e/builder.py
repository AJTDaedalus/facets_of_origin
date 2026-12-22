"""Help while a character is being made (TASKS T7.13): the standard array, point buy, the class's own skill list
and what the character is proficient with. Everything here advises; a table may roll or bend a rule, so nothing
refuses a sheet.

The array and the point costs are in the SRD 5.2.1 (CC-BY-4.0), "Generate Your Scores", and are the 2014 numbers.
"""
from dmsuite.rules5e import classes as C
from dmsuite.rules5e import core as R

STANDARD_ARRAY = (15, 14, 13, 12, 10, 8)
POINTS = 27
COST = {8: 0, 9: 1, 10: 2, 11: 3, 12: 4, 13: 5, 14: 7, 15: 9}
_REFS = {p["index"]: C.ref(p.get("reference")) for p in R._srd("Proficiencies")}


def points_spent(abilities: dict[str, int]) -> int | None:
    """What these scores cost, or None when one can't be bought (below 8 or above 15)."""
    if any(v not in COST for v in abilities.values()):
        return None
    return sum(COST[v] for v in abilities.values())


def is_standard_array(abilities: dict[str, int]) -> bool:
    return sorted(abilities.values(), reverse=True) == list(STANDARD_ARRAY)


def skill_choice(cls: str, look) -> dict | None:
    """How many skills the class picks and from which: {"choose", "from"}. A pack class says so with
    `skill_choices: {count, from}` or the SRD's own `proficiency_choices`. None when the data doesn't say."""
    data = look.get("class", cls) or {}
    own = data.get("skill_choices")
    if isinstance(own, dict):
        return {"choose": int(own.get("count", 0)), "from": [s for s in own.get("from") or R.SKILLS if s in R.SKILLS]}
    return _skills_offered(data.get("proficiency_choices") or [])


def _skills_offered(choices: list) -> dict | None:
    """The first choice of skills in the SRD's shape."""
    for p in choices:
        opts = [C.ref(o.get("item")) for o in (p.get("from") or {}).get("options") or [] if isinstance(o, dict)]
        skills = [o[6:] for o in opts if o.startswith("skill-") and o[6:] in R.SKILLS]
        if skills:
            return {"choose": int(p.get("choose", 0)), "from": skills}
    return None


def _race_rows(race: str, look) -> list[dict]:
    sub = look.get("subrace", race) or {}
    rows = [look.get("race", race), sub, look.get("race", C.ref(sub.get("race"))) if sub.get("race") else None]
    return [r for r in rows if r]


def _traits(race: str, look) -> list[dict]:
    """The race's trait entries, found by name for an imported race."""
    return [look.get("trait", C.slugify(C.ref(t))) or {} for r in _race_rows(race, look)
            for t in [*(r.get("traits") or []), *(r.get("racial_traits") or [])]]


def race_skills(race: str, look) -> int:
    """How many skills of the player's choice the race gives: a half-elf's Skill Versatility, any two."""
    for t in _traits(race, look):
        got = _skills_offered([t["proficiency_choices"]]) if isinstance(t.get("proficiency_choices"), dict) else None
        if got:
            return got["choose"]
    return 0


def _proficiencies(cls: str, race: str, look) -> set[str] | None:
    """The equipment and equipment groups the class and race know, by slug; None when the class doesn't say."""
    data = look.get("class", cls) or {}
    if "proficiencies" not in data:
        return None
    rows = list(data["proficiencies"] or [])
    for r in _race_rows(race, look):
        rows += r.get("starting_proficiencies") or []
    for t in _traits(race, look):                              # Elf Weapon Training
        rows += t.get("proficiencies") or []
    return {_REFS.get(C.ref(p)) or C.ref(p) for p in rows}


def _wears(known: set[str], slug: str, a: dict) -> bool:
    group = f"{str(a.get('armor_category', '')).lower()}-armor"
    return bool(known & {slug, group, "armor"})


def proficient_weapons(cls: str, race: str, look, slugs) -> dict[str, bool]:
    """Each weapon and whether the character is proficient with it. A class whose data has no proficiencies (a
    pack's) counts as proficient, since the builder can't tell."""
    known = _proficiencies(cls, race, look)
    out = {}
    for slug in slugs:
        d = look.get("equipment", slug) or {}
        out[slug] = known is None or bool(known & {slug, f"{str(d.get('weapon_category', '')).lower()}-weapons"})
    return out


def granted_skills(sheet, look) -> list[str]:
    """The skills the race and background give, which don't count against the class's picks."""
    return sorted({*C.race_of(sheet.race, look)["_skills"], *C.background_of(sheet.background, look)["skills"]})


def notes(sheet, look) -> list[str]:
    """What a reader of the rules would point out before Create: too many or too few skills, one that isn't on the
    class's list, armour or a shield the class can't use."""
    cls = sheet.classes[0].cls
    name = C.class_rules(cls, look).get("name") or cls
    out = []
    granted = granted_skills(sheet, look)
    picked = [s for s, v in sheet.skills.items() if v != "none" and s not in granted]
    rule = skill_choice(cls, look)
    if rule:
        extra = race_skills(sheet.race, look)
        n, more = len(picked), rule["choose"] + extra
        if n != more:
            who = f"{'An' if race[:1] in 'AEIOU' else 'A'} {race} {name}" if extra and (race := C.race_of(sheet.race, look).get("name")) \
                else f"A {name}"
            out.append(f"{who} picks {more} skills; {n} {'is' if n == 1 else 'are'} picked.")
        off = [s.replace("-", " ") for s in picked if s not in rule["from"]]
        if len(off) > extra:
            out.append(f"Not on the {name}'s list: {', '.join(off)}.")
    known = _proficiencies(cls, sheet.race, look)
    if known is not None:
        if sheet.armor and not _wears(known, sheet.armor, look.get("equipment", sheet.armor) or {}):
            out.append(f"A {name} isn't proficient with {(look.get('equipment', sheet.armor) or {}).get('name', sheet.armor)}.")
        if sheet.shield and "shield" not in known:
            out.append(f"A {name} isn't proficient with shields.")
    return out
