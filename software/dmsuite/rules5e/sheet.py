"""The 2014 character sheet (TASKS T1.6): what the player decides (`Sheet`) and what the server derives
from it (`derive`). Derived numbers are never taken from the client (DESIGN D-S7).

Classes, races, armour and weapons are checked against the SRD and the campaign's private packs. A pack
class gives its `hit_die` and, if it casts, `spellcasting_type` (full, half, third or pact) and
`spellcasting_ability`.
"""
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_serializer, model_validator

from dmsuite.rules5e import core as R
from dmsuite.rules5e.damage import TYPES as DAMAGE_TYPES

ProfLevel = Literal["none", "half", "proficient", "expertise"]


DamageType = Literal[DAMAGE_TYPES]


class ClassLevel(BaseModel):
    cls: str = Field(min_length=1, max_length=64)
    level: int = Field(ge=1, le=20)
    subclass: str | None = Field(None, max_length=64)


class Weapon(BaseModel):
    slug: str = Field(max_length=64)
    proficient: bool = True
    magic: int = Field(0, ge=-3, le=5)


class HP(BaseModel):
    current: int | None = None
    temp: int = Field(0, ge=0, le=999)


class DeathSaves(BaseModel):
    success: int = Field(0, ge=0, le=3)
    failure: int = Field(0, ge=0, le=3)
    stable: bool = False                         # T3.15
    dead: bool = False


class Resource(BaseModel):
    name: str = Field(max_length=60)
    max: int = Field(ge=0, le=99)
    used: int = Field(0, ge=0, le=99)
    reset: Literal["short", "long", "none"] = "long"


class Item(BaseModel):
    name: str = Field(max_length=100)
    qty: int = Field(1, ge=0, le=9999)
    weight: float = Field(0, ge=0, le=10000)
    notes: str = Field("", max_length=500)
    attuned: bool = False                        # T6.20: at most three, checked on write

    @model_serializer(mode="wrap")
    def _dump(self, handler):
        """An item that isn't attuned is stored and sent as it was before T6.20, without the key."""
        out = handler(self)
        if not self.attuned:
            out.pop("attuned", None)
        return out


class Spell(BaseModel):
    slug: str = Field(max_length=64)
    prepared: bool = False
    cls: str | None = Field(None, max_length=64)  # T6.16: the class it's cast with; None: the first that has it
    # review S1: only class spells count against the limits; subclass spells are always prepared; race, item
    # and other spells use their own ability (Cha unless given) and may be cast without a slot
    source: Literal["class", "subclass", "race", "item", "other"] = "class"
    ability: Literal["str", "dex", "con", "int", "wis", "cha"] | None = None

    @model_serializer(mode="wrap")
    def _dump(self, handler):
        """A class spell is stored as it was before the review, without the new keys."""
        out = handler(self)
        if self.source == "class":
            out.pop("source", None)
        if self.ability is None:
            out.pop("ability", None)
        return out


class Sheet(BaseModel):
    model_config = {"extra": "ignore"}           # a client can't smuggle in "derived" or anything else

    schema_version: Literal[1] = 1
    name: str = Field(min_length=1, max_length=80)
    race: str = Field(max_length=64)
    background: str = Field("", max_length=80)
    alignment: str = Field("", max_length=40)
    classes: list[ClassLevel] = Field(min_length=1, max_length=6)
    abilities: dict[str, int]
    saves: list[Literal["str", "dex", "con", "int", "wis", "cha"]] = []
    skills: dict[str, ProfLevel] = {}
    armor: str | None = None
    shield: bool = False
    ac_bonus: int = Field(0, ge=-5, le=10)
    hp_max_bonus: int = Field(0, ge=-50, le=200)
    weapons: list[Weapon] = Field([], max_length=20)
    hp: HP = HP()
    hit_dice_used: dict[Literal["d4", "d6", "d8", "d10", "d12"], int] = {}
    death_saves: DeathSaves = DeathSaves()
    conditions: list[str] = []
    concentration: str | None = Field(None, max_length=80)        # the spell (T3.16)
    # damage defences (T3.11), by type
    resistances: list[DamageType] = Field([], max_length=13)
    immunities: list[DamageType] = Field([], max_length=13)
    vulnerabilities: list[DamageType] = Field([], max_length=13)
    exhaustion: int = Field(0, ge=0, le=6)
    slots_used: list[int] = Field([], max_length=9)
    pact_used: int = Field(0, ge=0, le=4)
    resources: list[Resource] = Field([], max_length=30)
    inventory: list[Item] = Field([], max_length=200)
    currency: dict[Literal["cp", "sp", "ep", "gp", "pp"], int] = {}
    xp: int = Field(0, ge=0, le=10**7)                         # T4.10: kept when the campaign levels by XP
    levels_granted: int = Field(0, ge=0, le=20)                # T4.10: milestone levels not yet taken

    @field_validator("hit_dice_used", "currency")
    @classmethod
    def _bounded(cls, v):
        if any(not 0 <= n <= 10**9 for n in v.values()):
            raise ValueError("values must be between 0 and 1,000,000,000")
        return v
    spells: list[Spell] = Field([], max_length=300)
    notes: str = Field("", max_length=20000)
    # T6.18: uses spent of the derived class resources, by resource id; the maxima are derived (P6-D8)
    class_resources_used: dict[str, int] = Field({}, max_length=40)
    inspiration: bool = False                                  # T6.20: the GM grants it, the player spends it

    @field_validator("class_resources_used")
    @classmethod
    def _spent(cls, v):
        if any(not 0 <= n <= 999 or len(k) > 40 for k, n in v.items()):
            raise ValueError("spent uses must be between 0 and 999")
        return {k: n for k, n in v.items() if n}

    @field_validator("abilities")
    @classmethod
    def _abilities(cls, v):
        if set(v) != set(R.ABILITIES) or not all(1 <= x <= 30 for x in v.values()):
            raise ValueError("abilities need str, dex, con, int, wis and cha, each 1 to 30")
        return v

    @field_validator("skills")
    @classmethod
    def _skills(cls, v):
        unknown = set(v) - set(R.SKILLS)
        if unknown:
            raise ValueError(f"unknown skills: {', '.join(sorted(unknown))}")
        return v

    @field_validator("conditions")
    @classmethod
    def _conditions(cls, v):
        unknown = set(v) - set(R.CONDITIONS)
        if unknown:
            raise ValueError(f"unknown conditions: {', '.join(sorted(unknown))}")
        return sorted(set(v))

    @model_validator(mode="after")
    def _total_level(self):
        if sum(c.level for c in self.classes) > 20:
            raise ValueError("total character level can't pass 20")
        if len({c.cls for c in self.classes}) != len(self.classes):
            raise ValueError("list each class once")
        if self.concentration is not None:
            self.concentration = self.concentration.strip() or None
        if self.hp.current is not None and self.hp.current > 0 and self.death_saves != DeathSaves():
            self.death_saves = DeathSaves()                  # up from 0 by any route (review D9)
        if set(self.conditions) & R.INCAPACITATING:          # an incapacitated caster loses it (T3.16)
            self.concentration = None
        return self


class Lookup:
    """Finds classes, races, subclasses and equipment in the campaign's packs first, then the SRD. Sheets
    only see what the whole table can: the SRD and packs marked `audience: all` (review H1)."""

    def __init__(self, srd, packs=None, campaign_id: int | None = None):
        self.srd, self.packs, self.cid = srd, packs, campaign_id

    def get(self, kind: str, slug: str) -> dict | None:
        if self.packs is not None:
            e = self.packs.index.get(kind, slug, campaign_id=self.cid, gm=False)
            if e:
                return e["data"]
        e = self.srd.get(kind, slug)
        return e["data"] if e else None


class SheetError(ValueError):
    pass


def _caster_type(cls: str, data: dict) -> str | None:
    if cls in R.FULL_CASTERS:
        return "full"
    if cls in R.HALF_CASTERS:
        return "half"
    if cls == "warlock":
        return "pact"
    return data.get("spellcasting_type")


def subclass_belongs(look: Lookup, cls: str, subclass: str) -> bool:
    data = look.get("subclass", subclass)
    if not data:
        return False
    owner = data.get("class")
    return (owner.get("index") if isinstance(owner, dict) else owner) == cls


def check_references(sheet: Sheet, look: Lookup) -> None:
    for c in sheet.classes:
        if look.get("class", c.cls) is None:
            raise SheetError(f"unknown class {c.cls!r}")
        if c.subclass and not subclass_belongs(look, c.cls, c.subclass):
            raise SheetError(f"{c.subclass!r} isn't a {c.cls} subclass")
    if look.get("race", sheet.race) is None and look.get("subrace", sheet.race) is None:
        raise SheetError(f"unknown race {sheet.race!r}")
    if sheet.armor:
        a = look.get("equipment", sheet.armor)
        if not a or not a.get("armor_class") or a.get("armor_category") == "Shield":
            raise SheetError(f"{sheet.armor!r} isn't body armour")
    for w in sheet.weapons:
        d = look.get("equipment", w.slug)
        if not d or "damage" not in d:
            raise SheetError(f"{w.slug!r} isn't a weapon")


def check_choices(sheet: Sheet, look: Lookup, old: Sheet | None = None) -> None:
    """The choices a write may make (T6.16, T6.20): spells from the class list within the limits, and at
    most three attuned items. Raises SheetError with the reason."""
    from dmsuite.rules5e import play as P
    classes = {c.cls: c.level for c in sheet.classes}
    info = {c: look.get("class", c) or {} for c in classes}
    ctypes = {c: _caster_type(c, info[c]) for c in classes}
    limits = P.spell_limits(classes, sheet.abilities, ctypes)
    casting = [c for c in classes if c in limits]
    P.check_spells(sheet, look, casting, limits, old)
    P.check_attunement(sheet, old)


def derive(sheet: Sheet, look: Lookup) -> dict:
    from dmsuite.rules5e import play as P
    ab = sheet.abilities
    classes = {c.cls: c.level for c in sheet.classes}
    level = sum(classes.values())
    pb = R.proficiency_bonus(level)
    info = {c: look.get("class", c) or {} for c in classes}
    bard_jack = classes.get("bard", 0) >= 2
    plain = "half" if bard_jack else "none"            # Jack of All Trades: checks without proficiency
    saves = {a: R.check_bonus(ab[a], "proficient" if a in sheet.saves else "none", pb) for a in R.ABILITIES}
    checks = {a: R.check_bonus(ab[a], plain, pb) for a in R.ABILITIES}
    skills = {}
    for skill, abil in R.SKILLS.items():
        prof = sheet.skills.get(skill, "none")
        if prof == "none" and bard_jack:
            prof = "half"
        skills[skill] = R.check_bonus(ab[abil], prof, pb)
    unarmored = [c for c in ("barbarian", "monk") if c in classes]
    ac = R.armor_class(ab, armor=sheet.armor, shield=sheet.shield, unarmored=unarmored, bonus=sheet.ac_bonus,
                       armor_data=look.get("equipment", sheet.armor) if sheet.armor else None)
    attacks = []
    for w in sheet.weapons:
        a = R.weapon_attack(ab, w.slug, pb, w.proficient, w.magic, data=look.get("equipment", w.slug))
        a = P.martial_attack(a, ab, pb, w.proficient, w.magic, look.get("equipment", w.slug) or {}, classes.get("monk", 0))
        attacks.append({"name": (look.get("equipment", w.slug) or {}).get("name", w.slug), **a, "slug": w.slug,
                        "magical": w.magic > 0})
    versatile = {w.slug: v for w in sheet.weapons
                 if (v := P.versatile(ab, look.get("equipment", w.slug) or {}, w.magic, classes.get("monk", 0)))}
    attacks.append(P.unarmed(ab, pb, classes.get("monk", 0)))                  # everyone can punch (T6.19: no empty Attacks)
    casting, kinds = {}, {"full": set(), "half": set(), "third": set(), "pact": set()}
    for c in classes:
        ctype = _caster_type(c, info[c])
        if ctype in kinds:
            kinds[ctype].add(c)
        ability = R.SPELL_ABILITY.get(c) or (info[c].get("spellcasting_ability") if ctype else None)
        if ability in R.ABILITIES:
            casting[c] = {"ability": ability, **R.spell_stats(ab[ability], pb)}
    slots = R.spell_slots({c: l for c, l in classes.items() if c not in kinds["pact"]},
                          third_casters=kinds["third"], full_casters=kinds["full"], half_casters=kinds["half"])
    pact_class = next(iter(kinds["pact"]), None)
    pact = R.pact_slots(min(classes[pact_class], 20)) if pact_class else (0, 0)
    first = sheet.classes[0].cls
    hit_dice, hp_total, cm = {}, 0, R.ability_mod(ab["con"])
    for c, lvl in classes.items():
        die = int(info[c].get("hit_die") or 8)
        hit_dice[f"d{die}"] = hit_dice.get(f"d{die}", 0) + lvl
        for i in range(lvl):
            hp_total += max(1, (die if (c == first and i == 0) else die // 2 + 1) + cm)
    effects = R.condition_effects(sheet.conditions, sheet.exhaustion)
    max_hp = max(1, hp_total + sheet.hp_max_bonus)
    if effects["hp_max_halved"]:
        max_hp = max(1, max_hp // 2)
    race = look.get("race", sheet.race) or {}
    if not race:                                       # a subrace takes its speed from its race
        sub = look.get("subrace", sheet.race) or {}
        parent = sub.get("race")
        race = {**(look.get("race", parent.get("index") if isinstance(parent, dict) else parent) or {}), **sub} \
            if parent else sub
    speed = int(race.get("speed", 30) or 30)
    speed = 0 if effects["speed_zero"] else speed // 2 if effects["speed_half"] else speed
    ctypes = {c: _caster_type(c, info[c]) for c in classes}
    limits = P.spell_limits(classes, ab, ctypes)
    out = {
        "level": level, "pb": pb, "mods": {a: R.ability_mod(ab[a]) for a in R.ABILITIES}, "saves": saves,
        "skills": skills, "checks": checks,
        "passive_perception": 10 + skills["perception"] - (5 if effects["check_disadvantage"] else 0),
        "initiative": checks["dex"],
        "ac": ac, "attacks": attacks, "spellcasting": casting, "slots": slots,
        "pact": {"slots": pact[0], "level": pact[1]}, "max_hp": max_hp, "hit_dice_max": hit_dice,
        "speed": speed, "effects": effects, "darkvision": R.darkvision_of_race(race),
        "class_line": " / ".join(f"{(info[c].get('name') or c.title())} {l}" for c, l in classes.items()),
        "versatile": versatile, "spell_limits": limits,
        "class_resources": P.resource_rows(P.class_resources(classes, ab), sheet.class_resources_used),
        "roll_modes": P.roll_modes(sheet.conditions, sheet.exhaustion),
        "features": P.features(sheet.classes, info), "carried": P.carried(sheet, look),
        "attuned": sum(1 for it in sheet.inventory if it.attuned),
    }
    out["spells"] = P.spell_rows(sheet, look, out, limits)
    n = P.counts(P.spell_entries(sheet, look, [c for c in classes if c in limits]), limits)
    for c, lim in limits.items():
        lim.update(n.get(c, {"cantrips": 0, "count": 0}))
    return out


def settle(sheet: Sheet, derived: dict, new: bool) -> Sheet:
    """Keep the stored numbers inside what the derived values allow."""
    hp = sheet.hp.current
    hp = derived["max_hp"] if (new or hp is None) else max(0, min(hp, derived["max_hp"]))
    used = {d: max(0, min(n, derived["hit_dice_max"].get(d, 0))) for d, n in sheet.hit_dice_used.items()}
    slots = [max(0, min(u, m)) for u, m in zip(sheet.slots_used, derived["slots"])]
    spent = {r["id"]: r["used"] for r in derived["class_resources"] if r["used"]}     # derived ids, within maxima
    return sheet.model_copy(update={"hp": HP(current=hp, temp=sheet.hp.temp), "hit_dice_used": used,
                                    "slots_used": slots, "pact_used": min(sheet.pact_used, derived["pact"]["slots"]),
                                    "class_resources_used": spent})
