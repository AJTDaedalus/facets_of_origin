"""The 2014 character sheet (TASKS T1.6): what the player decides (`Sheet`) and what the server derives
from it (`derive`). Derived numbers are never taken from the client (DESIGN D-S7).

Classes, races, armour and weapons are checked against the SRD and the campaign's private packs. A pack
class gives its `hit_die` and, if it casts, `spellcasting_type` (full, half, third or pact) and
`spellcasting_ability`.
"""
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_serializer, model_validator

from dmsuite.rules5e import classes as C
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
    # tries at a Medicine check to stabilise, this time at 0 HP (review N6); left out of the record while none
    tries: int = Field(0, ge=0, le=999)

    @model_serializer(mode="wrap")
    def _drop_no_tries(self, handler):
        out = handler(self)
        if isinstance(out, dict) and not out.get("tries"):
            out.pop("tries", None)
        return out


class Macro(BaseModel):
    """A saved roll (T6.43), such as "Sneak Attack 1d8+3d6 piercing": rolled as a card of its kind."""
    model_config = {"extra": "forbid"}
    name: str = Field(min_length=1, max_length=60)
    expr: str = Field(min_length=1, max_length=100)
    kind: Literal["attack", "damage", "check", "save"] | None = None
    type: DamageType | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        v = " ".join(v.split())
        if not v:
            raise ValueError("a saved roll needs a name")
        return v

    @field_validator("expr")
    @classmethod
    def _dice(cls, v):
        from dmsuite.rules5e.dice import DiceError, parse
        v = v.replace(" ", "")
        try:
            parse(v)
        except DiceError as e:
            raise ValueError(f"the dice don't read: {e}") from None
        return v

    @model_validator(mode="after")
    def _attack_has_d20(self):
        # an attack card reads its natural roll off the d20 (review G15)
        if self.kind == "attack" and not re.search(r"(^|[+-])\d*d20(?![0-9])", self.expr.lower()):
            raise ValueError("an attack roll needs a d20, such as 1d20+5")
        return self

    @model_validator(mode="after")
    def _typed(self):
        if self.type is not None and self.kind != "damage":
            raise ValueError("only a damage roll has a damage type")
        return self

    @model_serializer(mode="wrap")
    def _dump(self, handler):
        return {k: v for k, v in handler(self).items() if v is not None}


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
    slug: str | None = Field(None, max_length=64)   # T7.1: the compendium entry it is, a magic item or equipment
    worn: bool = False                           # T7.2: worn or in hand; its effects count only then
    charges_used: int = Field(0, ge=0, le=999)   # T7.5

    @model_serializer(mode="wrap")
    def _dump(self, handler):
        """A plain item is stored and sent as it was before T6.20 and T7.1, without the keys it doesn't use."""
        return {k: v for k, v in handler(self).items() if v or k in ("name", "qty", "weight", "notes")}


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


Ability = Literal["str", "dex", "con", "int", "wis", "cha"]


class Advance(BaseModel):
    """An ability score improvement taken at a class level (T6.23): +2 to one score or +1 to two, or a feat
    (with the score it raises, when the feat lets the player pick)."""
    cls: str = Field(min_length=1, max_length=64)
    level: int = Field(ge=1, le=20)
    abilities: dict[Ability, int] = {}
    feat: str | None = Field(None, max_length=64)
    pending: bool = False                     # review K1: the level gave it, the player hasn't picked yet

    @field_validator("abilities")
    @classmethod
    def _small(cls, v):
        if any(not 1 <= n <= 3 for n in v.values()):
            raise ValueError("an increase is +2, or +1 and +1")
        return v

    @model_serializer(mode="wrap")
    def _dump(self, handler):
        out = handler(self)
        if not self.abilities:
            out.pop("abilities", None)
        if self.feat is None:
            out.pop("feat", None)
        if not self.pending:
            out.pop("pending", None)
        return out


class Choice(BaseModel):
    """A named choice a level asked for (T6.25): a fighting style, expertise, an invocation, a pack option."""
    cls: str = Field(min_length=1, max_length=64)
    level: int = Field(ge=1, le=20)
    feature: str = Field(min_length=1, max_length=80)
    choice: str = Field(min_length=1, max_length=80)


# T6.23-T6.25 fields; a sheet stored before them is stored and sent as it was, without these keys
NEW_KEYS = {"base_abilities": False, "bonus_choices": {}, "advances": [], "choices": [], "languages": [], "tools": [],
            "mage_armor": False}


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
    # T6.24: True when `abilities` are base scores, so the race's bonuses (and the background's and race's
    # skills) apply on top. Sheets stored before this change don't have it and keep their typed scores.
    base_abilities: bool = False
    bonus_choices: dict[Ability, int] = {}                     # a race's ability choice (a +1 to two, say)
    advances: list[Advance] = Field([], max_length=20)         # T6.23: increases and feats, from level-up
    choices: list[Choice] = Field([], max_length=60)           # T6.25: named choices, from level-up
    languages: list[str] = Field([], max_length=30)            # T6.24: picked beyond what race and background give
    macros: list[Macro] = Field([], max_length=30)             # T6.43: saved rolls
    tools: list[str] = Field([], max_length=30)
    mage_armor: bool = False                                   # T7.4: until a long rest, or armour goes on

    @field_validator("languages", "tools")
    @classmethod
    def _names(cls, v):
        v = [" ".join(str(x).split()) for x in v]
        if any(not x or len(x) > 60 for x in v):
            raise ValueError("each entry is 1 to 60 characters")
        return list(dict.fromkeys(v))

    @field_validator("bonus_choices")
    @classmethod
    def _bonus(cls, v):
        if any(not 1 <= n <= 2 for n in v.values()):
            raise ValueError("a chosen racial bonus is +1 or +2")
        return v

    @model_serializer(mode="wrap")
    def _dump(self, handler):
        out = handler(self)
        for k, empty in NEW_KEYS.items():
            if out.get(k) == empty:
                out.pop(k, None)
        return out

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
        if self.armor:                                       # the spell ends when armour goes on (T7.4)
            self.mage_armor = False
        if set(self.conditions) & R.INCAPACITATING:          # an incapacitated caster loses it (T3.16)
            self.concentration = None
        return self


class Lookup:
    """Finds classes, races, subclasses and equipment in the campaign's packs first, then the SRD. Sheets
    only see what the whole table can: the SRD and packs marked `audience: all` (review H1)."""

    def __init__(self, srd, packs=None, campaign_id: int | None = None):
        self.srd, self.packs, self.cid = srd, packs, campaign_id
        self.cache: dict = {}                    # class rules read during this request (rules5e.classes)

    def get(self, kind: str, slug: str) -> dict | None:
        if self.packs is not None:
            e = self.packs.index.get(kind, slug, campaign_id=self.cid, gm=False)
            if e:
                return e["data"]
        e = self.srd.get(kind, slug)
        return e["data"] if e else None

    def all(self, kind: str) -> list[tuple[str, dict]]:
        """Every entry of a kind a sheet can see, a pack entry replacing the SRD one of the same slug, by name."""
        slugs = self.srd.slugs(kind)              # every one, not a search's first 200 (review K11)
        if self.packs is not None:
            slugs |= self.packs.index.slugs(kind, campaign_id=self.cid, gm=False)
        rows = [(slug, self.get(kind, slug) or {}) for slug in slugs]
        return sorted(rows, key=lambda r: str(r[1].get("name", r[0])).lower())


class SheetError(ValueError):
    pass


def _ctypes(sheet: "Sheet", look: "Lookup") -> dict[str, str | None]:
    """Each class's caster type: the class's own, or its subclass's once chosen (T6.22)."""
    return {c.cls: C.caster_type(c.cls, c.subclass, look) for c in sheet.classes}


def subclass_belongs(look: Lookup, cls: str, subclass: str) -> bool:
    data = look.get("subclass", subclass)
    if not data:
        return False
    owner = data.get("class")
    return (owner.get("index") if isinstance(owner, dict) else owner) == cls


def check_references(sheet: Sheet, look: Lookup, old: Sheet | None = None) -> None:
    from dmsuite.rules5e.effects import item_data
    had = {it.slug for it in old.inventory} if old else set()        # an item a pack lost doesn't lock the sheet
    for it in sheet.inventory:
        if it.slug and it.slug not in had and item_data(it.slug, look) is None:
            raise SheetError(f"unknown item {it.slug!r}")
    for c in sheet.classes:
        if look.get("class", c.cls) is None:
            raise SheetError(f"unknown class {c.cls!r}")
        if c.subclass and not subclass_belongs(look, c.cls, c.subclass):
            raise SheetError(f"{c.subclass!r} isn't a {c.cls} subclass")
    if look.get("race", sheet.race) is None and look.get("subrace", sheet.race) is None:
        raise SheetError(f"unknown race {sheet.race!r}")
    if sheet.bonus_choices:
        race = C.race_of(sheet.race, look)
        name = race.get("name") or sheet.race
        opts = C.bonus_options(race)
        if not opts:
            raise SheetError(f"{name} has no ability choices")
        count, allowed, amount = opts
        if len(sheet.bonus_choices) != count or any(n != amount for n in sheet.bonus_choices.values()):
            raise SheetError(f"{name} picks {C.NUMBER_WORDS.get(count, count)} ability increase"
                             f"{'s' if count != 1 else ''} of +{amount}")
        bad = [a for a in sheet.bonus_choices if a not in allowed]
        if bad:
            raise SheetError(f"{name} can't raise {', '.join(C.ABBR[a] for a in bad)} this way")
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
    from dmsuite.rules5e import effects as E
    from dmsuite.rules5e import play as P
    classes = {c.cls: c.level for c in sheet.classes}
    ab, _ = E.scores(sheet, look)
    limits = P.spell_limits(classes, ab, _ctypes(sheet, look), {c.cls: C.casting_rules(c, look) for c in sheet.classes})
    casting = [c for c in classes if c in limits]
    P.check_spells(sheet, look, casting, limits, old)
    P.check_attunement(sheet, old)
    check_advances(sheet, look, old)
    old_choices = {(c.cls, c.feature, c.choice) for c in old.choices} if old else set()
    for ch in sheet.choices:
        if (ch.cls, ch.feature, ch.choice) not in old_choices:
            why = C.check_choice(sheet, ch, look)
            if why:
                raise SheetError(why)


def check_advances(sheet: Sheet, look: Lookup, old: Sheet | None = None) -> None:
    """Increases and feats (T6.23): one per ASI level the class has reached, +2 or +1 and +1, no score
    past 20, a known feat whose prerequisite the scores before it meet. Only new records are checked, so a
    lower score later doesn't trap a sheet that was right."""
    levels = {c.cls: c.level for c in sheet.classes}
    seen = set()
    before = old.advances if old else []
    trial = sheet.model_copy(update={"advances": []})
    for adv in sheet.advances:
        key = (adv.cls, adv.level)
        if key in seen:
            raise SheetError(f"{adv.cls} level {adv.level} can't take an improvement twice")
        seen.add(key)
        if adv not in before:
            if adv.cls not in levels:
                raise SheetError(f"{sheet.name} has no {adv.cls} levels")
            if adv.level > levels[adv.cls]:
                raise SheetError(f"{adv.cls} level {adv.level} is above {sheet.name}'s {adv.cls} level {levels[adv.cls]}")
            if adv.level not in (C.class_rules(adv.cls, look).get("asi_levels") or []):
                raise SheetError(f"{adv.cls} level {adv.level} isn't an ability score improvement level")
            now, _ = C.scores(trial, look)
            if adv.pending:
                if adv.feat or adv.abilities:
                    raise SheetError("an owed improvement carries no pick; fill it to record one")
            elif adv.feat:
                feat = look.get("feat", adv.feat)
                if feat is None:
                    raise SheetError(f"unknown feat {adv.feat!r}")
                fname = feat.get("name", adv.feat)
                short = C.prereq_problems(feat, now)
                if short:
                    raise SheetError(f"{fname} needs {' and '.join(short)}")
                inc = feat.get("ability_increase")
                if isinstance(inc, dict) and "from" in inc:
                    amount = int(inc.get("amount", 1))
                    if len(adv.abilities) != 1 or any(a not in inc["from"] or n != amount
                                                       for a, n in adv.abilities.items()):
                        raise SheetError(f"{fname} raises " + " or ".join(C.WORD[a] for a in inc["from"])
                                         + f" by {amount}; pick one")
                    raised = adv.abilities
                elif adv.abilities:
                    raise SheetError(f"{fname} doesn't let you pick an ability")
                else:
                    raised = C.feat_increase(feat, {})
            else:
                why = C.increase_problem(adv.abilities)
                if why:
                    raise SheetError(why)
                raised = adv.abilities
            full = [a for a in raised if now[a] >= 20] if not adv.pending else []
            if full and not adv.feat:
                raise SheetError(f"{', '.join(C.ABBR[a] for a in full)} is already 20")
        trial = trial.model_copy(update={"advances": [*trial.advances, adv]})


def derive(sheet: Sheet, look: Lookup) -> dict:
    from dmsuite.rules5e import effects as E
    from dmsuite.rules5e import play as P
    got = E.gather(sheet, look)                         # items in use, features and feats that move numbers (T7.2)
    ab, ab_sources = E.scores(sheet, look, got)         # base, race, increases and feats, then those (T6.23, T6.24)
    mods = {a: R.ability_mod(ab[a]) for a in R.ABILITIES}
    classes = {c.cls: c.level for c in sheet.classes}
    level = sum(classes.values())
    pb = R.proficiency_bonus(level) + E.total(got, "pb", mods)
    info = {c: look.get("class", c) or {} for c in classes}
    race = C.race_of(sheet.race, look)
    background = C.background_of(sheet.background, look)
    choices = C.choice_rows(sheet, look)
    granted = set(race["_skills"]) | set(background["skills"]) if sheet.base_abilities else set()
    expert = {c["choice"][6:] for c in choices if c["expertise"] and c["choice"].startswith("skill-")}
    bard_jack = classes.get("bard", 0) >= 2
    # checks without proficiency: Jack of All Trades (half, rounded down), Remarkable Athlete (half, rounded up)
    athlete = E.listed(got, "half_prof_checks")
    spare = {a: (pb + 1) // 2 if a in athlete else pb // 2 if bard_jack else 0 for a in R.ABILITIES}
    save_plus, check_plus = E.total(got, "saves", mods), E.total(got, "checks", mods)
    save_prof = set(sheet.saves) | E.listed(got, "save_prof")
    saves = {a: R.check_bonus(ab[a], "proficient" if a in save_prof else "none", pb) + save_plus for a in R.ABILITIES}
    checks = {a: mods[a] + spare[a] + check_plus for a in R.ABILITIES}
    skills, skill_prof = {}, {}
    for skill, abil in R.SKILLS.items():
        prof = sheet.skills.get(skill, "none")
        if prof == "none" and skill in granted:
            prof = "proficient"
        if skill in expert and prof in ("proficient", "expertise"):
            prof = "expertise"                         # a level's expertise choice (T6.25)
        if prof != "none":
            skill_prof[skill] = prof
        skills[skill] = (checks[abil] if prof == "none" else R.check_bonus(ab[abil], prof, pb) + check_plus)
    unarmored = [c for c in ("barbarian", "monk") if c in classes]
    style = C.style_bonuses(choices)                  # Defense and Archery (T6.25), and the rest (T6.73)
    ac_of = lambda bases: R.armor_class(ab, armor=sheet.armor, shield=sheet.shield, unarmored=unarmored,
                                        bonus=sheet.ac_bonus, bases=bases,
                                        armor_data=look.get("equipment", sheet.armor) if sheet.armor else None)
    bases = E.armor_bases(got, mods)
    ac = ac_of([n for n, _ in bases])
    base_from = bases[0][1] if bases and ac > ac_of([]) else None           # the unarmoured base in use (T7.3)
    ac += (style["armored_ac"] if sheet.armor else 0) + E.total(got, "ac", mods)
    attacks = []
    for w in sheet.weapons:
        a = R.weapon_attack(ab, w.slug, pb, w.proficient, w.magic, data=look.get("equipment", w.slug))
        if style["ranged_to_hit"] and (look.get("equipment", w.slug) or {}).get("weapon_range") == "Ranged":
            a = {**a, "to_hit": a["to_hit"] + style["ranged_to_hit"]}
        a = P.martial_attack(a, ab, pb, w.proficient, w.magic, look.get("equipment", w.slug) or {}, classes.get("monk", 0))
        a = P.styled_attack(a, look.get("equipment", w.slug) or {}, style, ab, w.magic)
        attacks.append({"name": (look.get("equipment", w.slug) or {}).get("name", w.slug), **a, "slug": w.slug,
                        "magical": w.magic > 0})
    versatile = {w.slug: P.reroll(v, style["reroll_below"]) for w in sheet.weapons
                 if (v := P.versatile(ab, look.get("equipment", w.slug) or {}, w.magic, classes.get("monk", 0)))}
    attacks.append(P.unarmed(ab, pb, classes.get("monk", 0)))                  # everyone can punch (T6.19: no empty Attacks)
    ctypes = _ctypes(sheet, look)
    casting, kinds = {}, {"full": set(), "half": set(), "third": set(), "pact": set(), "half_round_up": set()}
    for c in sheet.classes:
        ctype = ctypes[c.cls]
        if ctype in kinds:
            kinds[ctype].add(c.cls)
        ability = R.SPELL_ABILITY.get(c.cls) or (C.caster_ability(c.cls, c.subclass, look) if ctype else None)
        if ability in R.ABILITIES:
            st = R.spell_stats(ab[ability], pb)
            casting[c.cls] = {"ability": ability, "save_dc": st["save_dc"] + E.total(got, "spell_dc", mods),
                              "attack": st["attack"] + E.total(got, "spell_attack", mods)}
    slots = R.spell_slots({c: l for c, l in classes.items() if c not in kinds["pact"]},
                          third_casters=kinds["third"], full_casters=kinds["full"], half_casters=kinds["half"],
                          round_up_casters=kinds["half_round_up"])
    pact_class = next(iter(kinds["pact"]), None)
    pact = R.pact_slots(min(classes[pact_class], 20)) if pact_class else (0, 0)
    first = sheet.classes[0].cls
    hit_dice, hp_total, cm = {}, 0, R.ability_mod(ab["con"])
    for c, lvl in classes.items():
        die = int(info[c].get("hit_die") or 8)
        hit_dice[f"d{die}"] = hit_dice.get(f"d{die}", 0) + lvl
        for i in range(lvl):
            hp_total += max(1, (die if (c == first and i == 0) else die // 2 + 1) + cm)
    hp_total += C.feat_bonus(sheet, look, "hp_per_level") * level         # a feat's HP per level (T6.23)
    hp_total += sum(int(x.effects.get("hp_per_level", 0)) * x.level for x in got.sources)    # a feature's, by its class (T7.3)
    if sheet.base_abilities:                                             # and a race's (T6.24)
        hp_total += race["_hp_per_level"] * level
    effects = R.condition_effects(sheet.conditions, sheet.exhaustion)
    max_hp = max(1, hp_total + sheet.hp_max_bonus)
    if effects["hp_max_halved"]:
        max_hp = max(1, max_hp // 2)
    speed = max(0, max(R.feet(race.get("speed", 30)) or 30, E.speed_min(got)) + E.total(got, "speed", mods))
    speed = 0 if effects["speed_zero"] else speed // 2 if effects["speed_half"] else speed
    limits = P.spell_limits(classes, ab, ctypes, {c.cls: C.casting_rules(c, look) for c in sheet.classes})
    passive_bonus = C.feat_bonus(sheet, look, "passive")
    dis = 5 if effects["check_disadvantage"] else 0
    passives = {k: 10 + skills[k] - dis + passive_bonus.get(k, 0) for k in ("perception", "investigation", "insight")}
    resources = P.class_resources(classes, ab)
    have = {r["id"] for r in resources}
    resources += [r for r in C.spec_resources(sheet.classes, look, ab) if r["id"] not in have]
    flags = C.table_flags(sheet, look)
    names = lambda items: sorted({C._name_of(x, look, "language") for x in items} - {""}, key=str.lower)
    out = {
        "level": level, "pb": pb, "abilities": ab, "ability_sources": ab_sources,
        "own_abilities": C.scores(sheet, look)[0], "mods": mods, "saves": saves, "save_prof": sorted(save_prof, key=R.ABILITIES.index),
        # a death save has no ability: what adds to every save, and proficiency with Diamond Soul
        "death_save": save_plus + (pb if len(E.listed(got, "save_prof")) == len(R.ABILITIES) else 0),
        "skills": skills, "skill_prof": skill_prof, "checks": checks, "race_name": race.get("name") or sheet.race,
        "passive_perception": passives["perception"], "passives": passives,
        "initiative": checks["dex"] + C.feat_bonus(sheet, look, "initiative") + E.total(got, "initiative", mods),
        "items": got.items, "changes": E.changes(got, mods, base_from, ab_sources),
        "resistances": sorted(set(sheet.resistances) | E.listed(got, "resist")),
        "ac": ac, "attacks": attacks, "spellcasting": casting, "slots": slots,
        "pact": {"slots": pact[0], "level": pact[1]}, "max_hp": max_hp, "hit_dice_max": hit_dice,
        "speed": speed, "effects": effects, "darkvision": race["_darkvision"],
        "class_line": " / ".join(f"{(info[c].get('name') or c.title())} {l}" for c, l in classes.items()),
        "versatile": versatile, "spell_limits": limits,
        "class_resources": P.resource_rows(resources, sheet.class_resources_used),
        "roll_modes": P.roll_modes(sheet.conditions, sheet.exhaustion, flags["initiative_advantage"]),
        # who can't be surprised, and who acts on a surprised first turn by raging first (T6.61)
        "surprise": {"immune": flags["no_surprise"], "rage": flags["surprise_rage"]},
        "features": P.features(sheet.classes, info, look), "carried": P.carried(sheet, look, ab["str"]),
        "attuned": sum(1 for it in sheet.inventory if it.attuned),
        "feats": C.feat_rows(sheet, look), "choices": choices, "reactions": C.reaction_rows(choices, sheet, look), "owed": C.owed_rows(sheet), "size": race.get("size") or "",
        "traits": race["_traits"], "languages": names(race["_languages"] + background["languages"] + sheet.languages),
        "tools": sorted(set(race["_tools"]) | set(background["tools"]) | set(sheet.tools), key=str.lower),
    }
    out["maneuvers"] = C.maneuver_rows(choices, out["class_resources"])         # T6.74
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
    most = {r["index"]: r["charges"]["max"] for r in derived["items"] if r.get("charges")}
    inventory = [it.model_copy(update={"charges_used": min(it.charges_used, most[i])}) if i in most else it
                 for i, it in enumerate(sheet.inventory)]
    return sheet.model_copy(update={"inventory": inventory, "hp": HP(current=hp, temp=sheet.hp.temp), "hit_dice_used": used,
                                    "slots_used": slots, "pact_used": min(sheet.pact_used, derived["pact"]["slots"]),
                                    "class_resources_used": spent})
