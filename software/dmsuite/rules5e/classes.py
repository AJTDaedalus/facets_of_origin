"""Class, subclass, race, background and feat rules through one path (TASKS T6.21-T6.25, DECISIONS P6-D8).

`class_rules` and `subclass_rules` turn an entry into one shape: hit die, saves, caster type and ability,
subclass level, ASI levels, features by level (with any named choice), resources, multiclass prerequisite
and spell tables. For an SRD class the shape is worked out from the bundled SRD 5.1 data (Classes, Levels,
Features); a pack entry's own keys (rules5e/packschema.py) are laid over it, so a pack class is read exactly
as an SRD one, and a pack entry that replaces an SRD class keeps whatever it doesn't override. Book content
reaches this module only through a campaign's private packs (P6-D2).

The same module works out a character's ability scores (base, race when the sheet was built under these
rules, increases and feats, capped at 20), what race and background grant, feat mechanics, and the named
choices a level asks for.
"""
import re
from functools import lru_cache

from dmsuite.rules5e import core as R

NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four"}
ABBR = {"str": "STR", "dex": "DEX", "con": "CON", "int": "INT", "wis": "WIS", "cha": "CHA"}
WORD = {"str": "Str", "dex": "Dex", "con": "Con", "int": "Int", "wis": "Wis", "cha": "Cha"}


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:64] or "feature"


def ref(v) -> str:
    """An SRD reference ({"index": ...}) or a plain string."""
    if isinstance(v, dict):
        return str(v.get("index") or v.get("name") or "")
    return str(v or "")


def by_level(table, level: int, default=None):
    """A table by level ({1: 2, 5: 3}, keys numbers or digit strings once stored as JSON): the value at the
    highest key at or below `level`. A plain value is returned as it is."""
    if not isinstance(table, dict):
        return default if table is None else table
    best = None
    for k, v in table.items():
        if str(k).isdecimal() and int(k) <= level and (best is None or int(k) > best[0]):
            best = (int(k), v)
    return best[1] if best else default


def _first_level(table) -> int:
    if isinstance(table, dict):
        keys = [int(k) for k in table if str(k).isdecimal()]
        return min(keys) if keys else 1
    return 1


def _desc(v) -> list[str]:
    """Paragraphs from text or a list of text; anything else the schema missed reads as nothing (review K2)."""
    if isinstance(v, str):
        return [v]
    if isinstance(v, list):
        return [x for x in v if isinstance(x, str)]
    return []


# --- the SRD's classes in the shared shape -----------------------------------------------------------------
# Use-counted SRD features with no number in the SRD class data (review S6), as resource specs in the pack
# schema's shape, so they and a pack's resources go through one evaluator.
SRD_RESOURCES = {
    "cleric": [{"id": "divine-intervention", "name": "Divine Intervention", "max": {10: 1}, "refill": "long",
                "detail": "if the deity answers, not again for 7 days"}],
    "paladin": [{"id": "cleansing-touch", "name": "Cleansing Touch", "level": 14, "refill": "long",
                 "max": {"ability": "cha", "min": 1}}],
    "rogue": [{"id": "stroke-of-luck", "name": "Stroke of Luck", "max": {20: 1}, "refill": "short"}],
    "warlock": [{"id": f"mystic-arcanum-{n}", "name": f"Mystic Arcanum ({n}th level)", "max": {lvl: 1},
                 "refill": "long"} for n, lvl in ((6, 11), (7, 13), (8, 15), (9, 17))]
    + [{"id": "eldritch-master", "name": "Eldritch Master", "max": {20: 1}, "refill": "long",
        "detail": "regain all pact slots over 1 minute"}],
    "wizard": [{"id": "signature-spells", "name": "Signature Spells", "max": {20: 2}, "refill": "short",
                "detail": "each of the two spells once at 3rd level without a slot"}],
}
# Table flags on SRD features (T6.61), in the pack schema's keys (rules5e.packschema.FEATURE_FLAGS), so an SRD
# feature and a pack one are read the same way and nothing is matched on a feature's text. SRD 5.1 Feral
# Instinct: advantage on initiative, and a surprised barbarian may act on the first turn by raging first.
SRD_FEATURE_FLAGS = {"feral-instinct": {"initiative_advantage": True, "surprise_rage": True}}
# SRD features that change the sheet's numbers (T7.3), in the shared effects vocabulary (rules5e.effects)
_NO_ARMOR = ["unarmored", "no_shield"]
SRD_FEATURE_EFFECTS = {
    "fast-movement": {"speed": 10, "when": "no_heavy"},
    "unarmored-movement-1": {"speed": {2: 10, 6: 15, 10: 20, 14: 25, 18: 30}, "when": _NO_ARMOR},
    "draconic-resilience": {"hp_per_level": 1, "unarmored_ac": {"base": 13, "add": ["dex"]}},
    "aura-of-protection": {"saves": {"ability": "cha", "min": 1}, "when": "conscious"},
    "remarkable-athlete": {"half_prof_checks": ["str", "dex", "con"]},
    "diamond-soul": {"save_prof": list(R.ABILITIES)},
    "slippery-mind": {"save_prof": ["wis"]},
    "primal-champion": {"ability_add": {"str": 4, "con": 4}, "ability_max": 24},
}
# SRD features whose number of picks grows with the class's own table
COUNT_FROM_TABLE = {"eldritch-invocations": "invocations_known"}


def _flat(options: list) -> list:
    """Every plain option inside nested choices and "multiple" groups."""
    out = []
    for x in options:
        if isinstance(x, dict) and isinstance(x.get("choice"), dict):
            out += _flat((x["choice"].get("from") or {}).get("options", []))
        elif isinstance(x, dict) and isinstance(x.get("items"), list):
            out += _flat(x["items"])
        else:
            out.append(x)
    return out


def _options(fs: dict) -> tuple[int, list[dict], str] | None:
    """(count, options, type) from an SRD feature's `feature_specific`, or None when it has no choice."""
    for key in ("subfeature_options", "expertise_options", "enemy_type_options", "terrain_type_options"):
        o = fs.get(key)
        if not o:
            continue
        opts, count = [], int(o.get("choose", 1))
        raw = list((o.get("from") or {}).get("options", []))
        nested = [x["choice"] for x in raw if isinstance(x, dict) and isinstance(x.get("choice"), dict)]
        if nested:              # "two skills, or one skill and thieves' tools": the larger pick, every option
            count = max(int(n.get("choose", 1)) for n in nested)
            raw = _flat(raw)
        for x in raw:
            if isinstance(x, str):
                opts.append({"slug": x, "name": x.capitalize()})
            elif isinstance(x, dict) and isinstance(x.get("item"), dict):
                opts.append({"slug": x["item"]["index"], "name": x["item"]["name"]})
            elif isinstance(x, dict) and isinstance(x.get("string"), str):
                opts.append({"slug": x["string"], "name": x["string"].capitalize()})
        seen = set()
        opts = [x for x in opts if not (x["slug"] in seen or seen.add(x["slug"]))]
        return count, opts, ("expertise" if key == "expertise_options" else o.get("type", ""))
    if fs.get("invocations"):
        return 0, [{"slug": x["index"], "name": x["name"]} for x in fs["invocations"]], "feature"
    return None


@lru_cache(maxsize=None)
def _srd_features() -> dict:
    return {f["index"]: f for f in R._srd("Features")}


def _srd_requires(slug: str) -> dict:
    """An SRD option's prerequisites (invocations: a warlock level, a pact boon, a spell) in the pack shape."""
    out: dict = {}
    for p in _srd_features().get(slug, {}).get("prerequisites") or []:
        if p.get("type") == "level":
            out["level"] = int(p["level"])
        elif p.get("type") in ("feature", "spell"):
            out[p["type"]] = str(p[p["type"]]).rstrip("/").rsplit("/", 1)[-1]
    return out


def _srd_level_features(cls: str, subclass: str | None) -> list[dict]:
    feats = _srd_features()
    out = []
    for lv in R._srd("Levels"):
        if lv["class"]["index"] != cls or (lv.get("subclass") or {}).get("index") != subclass:
            continue
        for f in lv.get("features", []):
            full = feats.get(f["index"], {})
            row = {"level": lv["level"], "slug": f["index"], "name": f["name"], "desc": full.get("desc", []),
                   **SRD_FEATURE_FLAGS.get(f["index"], {})}
            if f["index"] in SRD_FEATURE_EFFECTS:
                row["effects"] = SRD_FEATURE_EFFECTS[f["index"]]
            got = _options(full.get("feature_specific") or {})
            if got:
                count, opts, kind = got
                if f["index"] in COUNT_FROM_TABLE:
                    key = COUNT_FROM_TABLE[f["index"]]
                    count = {l2["level"]: l2["class_specific"][key] for l2 in R._srd("Levels")
                             if l2["class"]["index"] == cls and "subclass" not in l2
                             and (l2.get("class_specific") or {}).get(key)}
                opts = [{**o, "requires": r} if (r := _srd_requires(o["slug"])) else o for o in opts]
                row["choose"] = {"count": count, "options": opts, "type": kind}
            out.append(row)
    return out


@lru_cache(maxsize=None)
def _srd_class(cls: str) -> dict:
    c = R._CLASSES.get(cls)
    if not c:
        return {}
    rows = sorted((lv for lv in R._srd("Levels") if lv["class"]["index"] == cls and "subclass" not in lv),
                  key=lambda lv: lv["level"])
    asi, prev = [], 0
    for lv in rows:
        n = lv.get("ability_score_bonuses", 0)
        if n > prev:
            asi.append(lv["level"])
        prev = n
    subs = {s["index"] for s in c.get("subclasses", [])}
    sub_levels = [lv["level"] for lv in R._srd("Levels") if (lv.get("subclass") or {}).get("index") in subs]
    mc = c.get("multi_classing", {})
    if mc.get("prerequisites"):
        multi = {"any": False, "needs": [(p["ability_score"]["index"], p["minimum_score"]) for p in mc["prerequisites"]]}
    elif (mc.get("prerequisite_options") or {}).get("from", {}).get("options"):
        multi = {"any": True, "needs": [(o["ability_score"]["index"], o["minimum_score"])
                                        for o in mc["prerequisite_options"]["from"]["options"]]}
    else:
        multi = None
    caster = "full" if cls in R.FULL_CASTERS else "half" if cls in R.HALF_CASTERS else "pact" if cls == "warlock" else None
    return {"name": c["name"], "hit_die": int(c["hit_die"]), "saves": [s["index"] for s in c.get("saving_throws", [])],
            "caster": caster, "ability": R.SPELL_ABILITY.get(cls), "asi_levels": asi,
            "subclass_level": min(sub_levels) if sub_levels else None,
            "features": _srd_level_features(cls, None), "resources": SRD_RESOURCES.get(cls, []),
            "multiclass": multi, "subclasses": [{"slug": s["index"], "name": s["name"]} for s in c.get("subclasses", [])],
            "cantrips_known": None, "spells_known": None, "prepares": None}


@lru_cache(maxsize=None)
def _srd_subclass(sub: str) -> dict:
    s = next((x for x in R._srd("Subclasses") if x["index"] == sub), None)
    if not s:
        return {}
    return {"name": s["name"], "class": s["class"]["index"], "features": _srd_level_features(s["class"]["index"], sub),
            "resources": [], "caster": None, "ability": None}


# --- pack keys over the SRD shape --------------------------------------------------------------------------
def _pack_features(raw) -> list[dict]:
    out = []
    for f in raw or []:
        row = {"level": int(f["level"]), "slug": f.get("slug") or slugify(f["name"]), "name": f["name"],
               "desc": _desc(f.get("desc")), **{k: True for k in FLAGS if f.get(k) is True}}
        if isinstance(f.get("effects"), dict):
            row["effects"] = f["effects"]
        ch = f.get("choose")
        if ch:
            row["choose"] = {"count": ch.get("count", 1), "type": ch.get("type", "feature"),
                             "options": [{"slug": o, "name": o} if isinstance(o, str) else
                                         {"slug": o.get("slug") or slugify(o["name"]), "name": o["name"],
                                          **({"requires": o["requires"]} if o.get("requires") else {}),
                                          **({"effect": o["effect"]} if isinstance(o.get("effect"), dict) else {}),
                                          **({"desc": _desc(o["desc"])} if o.get("desc") else {})}
                                         for o in ch.get("options", [])]}
        out.append(row)
    return out


def _multiclass(m) -> dict | None:
    if not isinstance(m, dict):
        return None
    if isinstance(m.get("any"), dict):
        return {"any": True, "needs": [(a, int(v)) for a, v in m["any"].items()]}
    if isinstance(m.get("any"), list):              # the SRD's own shape (review K8)
        return {"any": True, "needs": [(ref(x.get("ability_score")), int(x.get("minimum_score", 0)))
                                       for x in m["any"] if isinstance(x, dict) and x.get("ability_score")]}
    return {"any": False, "needs": [(a, int(v)) for a, v in m.items() if a in R.ABILITIES]}


def _caster_keys(data: dict) -> dict:
    out = {}
    if data.get("spellcasting_type"):
        out["caster"] = data["spellcasting_type"]
    if data.get("spellcasting_ability"):
        out["ability"] = ref(data["spellcasting_ability"])
    return out


def _cached(look, key, make):
    """Rules are read many times in one derive; a Lookup lives for one request, so it can hold them."""
    cache = getattr(look, "cache", None)
    if cache is None:
        return make()
    if key not in cache:
        cache[key] = make()
    return cache[key]


def class_rules(cls: str, look=None) -> dict:
    """The class's rules in the shared shape; {} for a class neither the SRD nor the packs have."""
    return _cached(look, ("class", cls), lambda: _class_rules(cls, look))


def subclass_rules(sub: str | None, look=None) -> dict:
    if not sub:
        return {}
    return _cached(look, ("subclass", sub), lambda: _subclass_rules(sub, look))


def subclass_options(cls: str, look=None) -> list[dict]:
    """The SRD's subclasses for the class, then the packs' (a pack subclass names its class)."""
    out = list(class_rules(cls, look).get("subclasses") or [])
    have = {s["slug"] for s in out}
    if look is not None and hasattr(look, "all"):
        out += [{"slug": slug, "name": d.get("name", slug)} for slug, d in look.all("subclass")
                if slug not in have and ref(d.get("class")) == cls]
    return out


def _class_rules(cls: str, look=None) -> dict:
    data = look.get("class", cls) if look is not None else R._CLASSES.get(cls)
    base = _srd_class(cls)
    if data is None:
        return base
    out = dict(base) if base else {"name": data.get("name") or cls.title(), "hit_die": 8, "saves": [], "caster": None,
                                   "ability": None, "asi_levels": [], "subclass_level": None, "features": [],
                                   "resources": [], "multiclass": None, "subclasses": [], "cantrips_known": None,
                                   "spells_known": None, "prepares": None}
    out["name"] = data.get("name") or out["name"]
    if data.get("hit_die"):
        out["hit_die"] = int(data["hit_die"])
    if "saves" in data:
        out["saves"] = list(data["saves"])
    elif not base and data.get("saving_throws"):
        out["saves"] = [ref(s) for s in data["saving_throws"]]
    out.update(_caster_keys(data))
    for k in ("subclass_level", "asi_levels", "cantrips_known", "spells_known", "prepares"):
        if k in data:
            out[k] = data[k]
    if "features" in data:
        out["features"] = _pack_features(data["features"])
    if "resources" in data:
        out["resources"] = data["resources"]
    if "multiclass" in data:
        out["multiclass"] = _multiclass(data["multiclass"])
    return out


def _subclass_rules(sub: str, look=None) -> dict:
    base = _srd_subclass(sub)
    data = look.get("subclass", sub) if look is not None else None
    if data is None:
        return base
    out = dict(base) if base else {"name": sub, "class": None, "features": [], "resources": [], "caster": None,
                                   "ability": None}
    out["name"] = data.get("name") or out["name"]
    if data.get("class"):
        out["class"] = ref(data["class"])
    out.update(_caster_keys(data))
    for k in ("spell_list", "cantrips_known", "spells_known", "prepares"):         # review K4
        if k in data:
            out[k] = data[k]
    if "features" in data:
        out["features"] = _pack_features(data["features"])
    if "resources" in data:
        out["resources"] = data["resources"]
    return out


def casting_rules(entry, look=None) -> dict:
    """The class's rules with its subclass's spell tables and list filled in where the class has none, for a
    subclass that makes its class a caster (review K4)."""
    out = dict(class_rules(entry.cls, look))
    sub = subclass_rules(entry.subclass, look)
    for k in ("spell_list", "cantrips_known", "spells_known", "prepares"):
        if not out.get(k) and sub.get(k):
            out[k] = sub[k]
    return out


def caster_type(cls: str, subclass: str | None, look=None) -> str | None:
    """The class's caster type, or its subclass's (a third-caster subclass) once the subclass is chosen."""
    return class_rules(cls, look).get("caster") or subclass_rules(subclass, look).get("caster")


def caster_ability(cls: str, subclass: str | None, look=None) -> str | None:
    return class_rules(cls, look).get("ability") or subclass_rules(subclass, look).get("ability")


# --- resources (T6.18 extended to packs, S6) ---------------------------------------------------------------
def resource_row(spec: dict, level: int, abilities: dict) -> dict | None:
    """One resource spec evaluated at the class level, or None before the resource starts."""
    from dmsuite.rules5e.play import _row
    mx = spec.get("max")
    start = spec.get("level") or _first_level(mx if not (isinstance(mx, dict) and "ability" in mx) else None)
    if level < start:
        return None
    if isinstance(mx, dict) and "ability" in mx:
        n = max(int(mx.get("min", 0)), R.ability_mod(abilities[mx["ability"]]) + int(mx.get("plus", 0)))
    else:
        n = by_level(mx, level)
    if not n:
        return None
    extra = {}
    die = by_level(spec.get("die"), level) if spec.get("die") else None
    if die:
        extra["die"] = die
    for k in ("unit", "detail"):
        if spec.get(k):
            extra[k] = spec[k]
    if spec.get("refill") == "long_part_short":
        extra["short_regain"] = int(spec.get("short_regain", 0))
    return _row(spec["id"], spec["name"], int(n), spec.get("refill", "long"), **extra)


def spec_resources(sheet_classes, look, abilities: dict) -> list[dict]:
    """Resources from class and subclass specs (packs, and the SRD's use-counted features), in class order."""
    out, seen = [], set()
    for c in sheet_classes:
        specs = list(class_rules(c.cls, look).get("resources") or []) + \
            list(subclass_rules(c.subclass, look).get("resources") or [])
        for spec in specs:
            row = resource_row(spec, c.level, abilities)
            if row and row["id"] not in seen:
                seen.add(row["id"])
                out.append(row)
    return out


# --- races and backgrounds (T6.24) -------------------------------------------------------------------------
def bonuses(v) -> dict[str, int]:
    """Ability bonuses in either shape: {"dex": 2} or the SRD's list of {ability_score, bonus}."""
    out: dict[str, int] = {}
    if isinstance(v, dict):
        for a, n in v.items():
            out[a] = out.get(a, 0) + int(n)
    elif isinstance(v, list):
        for x in v:
            a = ref(x.get("ability_score"))
            out[a] = out.get(a, 0) + int(x.get("bonus", 0))
    return out


def bonus_options(race: dict) -> tuple[int, list[str], int] | None:
    """(how many to pick, from which abilities, by how much) for a race with an ability choice."""
    o = race.get("ability_bonus_options")
    if not isinstance(o, dict):
        return None
    if isinstance(o.get("from"), list):
        return int(o.get("choose", 1)), list(o["from"]), int(o.get("amount", 1))
    opts = (o.get("from") or {}).get("options", [])
    return int(o.get("choose", 1)), [ref(x.get("ability_score")) for x in opts], \
        int(opts[0].get("bonus", 1)) if opts else 1


# SRD racial traits that move a number (applied only to sheets built under these rules, like the bonuses)
SRD_TRAIT_HP = {"dwarven-toughness": 1}                # Dwarven Toughness: +1 hit point per level


def _race_hp(slug: str, d: dict) -> int:
    """A race's hit points per level: its own `hp_per_level`, or an SRD trait it lists (review K9)."""
    if not d:
        return 0
    own = d.get("hp_per_level")
    traits = {slugify(ref(t)) for t in (d.get("traits") or []) + (d.get("racial_traits") or []) if ref(t)}
    return (own if isinstance(own, int) else 0) + sum(n for t, n in SRD_TRAIT_HP.items() if t in traits)


def race_of(slug: str, look) -> dict:
    """A race, or a subrace merged over its race: bonuses, traits and languages from both, the subrace's
    speed and size where it gives them, the larger darkvision."""
    race = look.get("race", slug)
    if race:
        return {**race, "_bonuses": bonuses(race.get("ability_bonuses")), "_darkvision": R.darkvision_of_race(race),
                "_traits": _list_names(race.get("traits"), look, "trait"),
                "_languages": list(race.get("languages") or []), "_skills": _skill_grants(race),
                "_tools": _tool_grants(race), "_hp_per_level": _race_hp(slug, race)}
    sub = look.get("subrace", slug) or {}
    parent = look.get("race", ref(sub.get("race"))) or {} if sub.get("race") else {}
    merged = {**parent, **{k: v for k, v in sub.items() if k not in ("ability_bonuses", "traits", "languages")}}
    b = bonuses(parent.get("ability_bonuses"))
    for a, n in bonuses(sub.get("ability_bonuses")).items():
        b[a] = b.get(a, 0) + n
    merged.update({"_bonuses": b, "_darkvision": max(R.darkvision_of_race(parent), R.darkvision_of_race(sub)),
                   "_traits": _list_names(parent.get("traits"), look, "trait")
                   + _list_names((sub.get("traits") or []) + (sub.get("racial_traits") or []), look, "trait"),
                   "_languages": list(parent.get("languages") or []) + list(sub.get("languages") or []),
                   "_skills": _skill_grants(parent) + _skill_grants(sub),
                   "_tools": _tool_grants(parent) + _tool_grants(sub),
                   "_hp_per_level": _race_hp(ref(sub.get("race")), parent) + _race_hp(slug, sub)})
    if "ability_bonus_options" not in sub and parent.get("ability_bonus_options"):
        merged["ability_bonus_options"] = parent["ability_bonus_options"]
    return merged


def _name_of(v, look, kind: str) -> str:
    if isinstance(v, dict):
        return str(v.get("name") or v.get("index") or "")
    d = look.get(kind, str(v)) if look is not None else None
    return (d or {}).get("name") or str(v)


def _list_names(items, look, kind: str) -> list[str]:
    return [n for n in (_name_of(x, look, kind) for x in items or []) if n]


def _skill_grants(d: dict) -> list[str]:
    out = [s for s in d.get("skills") or [] if s in R.SKILLS]
    for p in d.get("starting_proficiencies") or []:
        r = ref(p)
        if r.startswith("skill-") and r[6:] in R.SKILLS:
            out.append(r[6:])
    return out


def _tool_grants(d: dict) -> list[str]:
    out = [str(t) if not isinstance(t, dict) else t.get("name", ref(t)) for t in d.get("tools") or []]
    for p in d.get("starting_proficiencies") or []:
        r = ref(p)
        if not r.startswith("skill-") and not r.startswith("saving-throw-"):
            out.append(p.get("name", r) if isinstance(p, dict) else r)
    return out


def background_of(name: str, look) -> dict:
    """A background's grants, when the sheet's background is a compendium slug."""
    d = look.get("background", name) if name and look is not None else None
    if not d:
        return {"skills": [], "tools": [], "languages": []}
    return {"skills": _skill_grants(d), "tools": _tool_grants(d), "languages": list(d.get("languages") or [])}


# --- ability scores, feats and increases (T6.23, T6.24) ----------------------------------------------------
def feat_increase(feat: dict, chosen: dict) -> dict[str, int]:
    """The ability increase a feat gives: its fixed one, or the player's pick from its list."""
    a = feat.get("ability_increase")
    if isinstance(a, dict) and "from" in a:
        return {k: v for k, v in (chosen or {}).items() if k in a["from"]}
    return bonuses(a) if a else {}


def scores(sheet, look) -> tuple[dict[str, int], list[dict]]:
    """The ability scores the sheet plays with, and where each change came from. Racial bonuses apply only to
    sheets built under these rules (`base_abilities`); a sheet stored before keeps its typed scores. Increases
    and feats only ever come from level-up records, so they apply to every sheet, each capped at 20."""
    start = dict(sheet.abilities)
    sources: list[dict] = []
    if getattr(sheet, "base_abilities", False):
        race = race_of(sheet.race, look)
        name = race.get("name") or sheet.race
        racial = [(a, n, name) for a, n in race["_bonuses"].items() if a in start and n] + \
            [(a, n, f"{name} (chosen)") for a, n in (sheet.bonus_choices or {}).items()]
        for a, n, why in racial:                    # capped at 20 like the rest (review K6)
            before = start[a]
            start[a] = max(before, min(20, before + n)) if n > 0 else before + n
            if start[a] != before:
                sources.append({"ability": a, "amount": start[a] - before, "from": why})
    out = dict(start)
    for adv in sheet.advances:
        if adv.pending:
            continue
        inc = dict(adv.abilities) if not adv.feat else \
            feat_increase(look.get("feat", adv.feat) or {} if look is not None else {}, adv.abilities)
        for a, n in inc.items():
            before = out[a]
            out[a] = max(before, min(20, before + n))
            if out[a] != before:
                sources.append({"ability": a, "amount": out[a] - before,
                                "from": f"{adv.cls} {adv.level}" + (f" ({_feat_name(adv.feat, look)})" if adv.feat else "")})
    return out, sources


def _feat_name(slug: str, look) -> str:
    return ((look.get("feat", slug) if look is not None else None) or {}).get("name") or slug


def prereq_problems(feat: dict, abilities: dict) -> list[str]:
    p = feat.get("prerequisites")
    needs = []
    if isinstance(p, dict):
        needs = [(a, int(m)) for a, m in p.items()]
    elif isinstance(p, list):
        needs = [(ref(x.get("ability_score")), int(x.get("minimum_score", 0))) for x in p if x.get("ability_score")]
    return [f"{ABBR.get(a, a)} {m}" for a, m in needs if abilities.get(a, 0) < m]


def feat_rows(sheet, look) -> list[dict]:
    out = []
    for adv in sheet.advances:
        if adv.feat:
            d = (look.get("feat", adv.feat) if look is not None else None) or {}
            out.append({"slug": adv.feat, "name": d.get("name", adv.feat), "desc": _desc(d.get("desc")),
                        "cls": adv.cls, "level": adv.level})
    return out


def feat_bonus(sheet, look, key: str) -> int | dict:
    """The sum of one feat mechanic across the sheet's feats: hp_per_level, initiative or passive."""
    total: int | dict = {} if key == "passive" else 0
    for adv in sheet.advances:
        d = (look.get("feat", adv.feat) if adv.feat and look is not None else None) or {}
        v = d.get(key)
        if key == "passive" and isinstance(v, dict):
            for k, n in v.items():
                total[k] = total.get(k, 0) + int(n)
        elif key != "passive" and isinstance(v, int):
            total += v
    return total


FLAGS = ("no_surprise", "initiative_advantage", "surprise_rage")       # packschema.FEATURE_FLAGS


def table_flags(sheet, look) -> dict[str, list[str]]:
    """The features and feats that set each table flag (T6.61), by name: class and subclass features up to each
    class's level, and feats. A feat carries only no_surprise and initiative_advantage."""
    out: dict[str, list[str]] = {k: [] for k in FLAGS}
    for c in sheet.classes:
        sub = subclass_rules(c.subclass, look) if c.subclass else {}
        for f in class_rules(c.cls, look).get("features", []) + sub.get("features", []):
            if f["level"] <= c.level:
                for k in FLAGS:
                    if f.get(k) is True and f["name"] not in out[k]:
                        out[k].append(f["name"])
    for adv in sheet.advances:
        d = (look.get("feat", adv.feat) if adv.feat and look is not None else None) or {}
        for k in FLAGS[:2]:
            name = d.get("name", adv.feat)
            if d.get(k) is True and name not in out[k]:
                out[k].append(name)
    return out


def increase_problem(abilities: dict) -> str | None:
    vals = sorted(abilities.values())
    if vals in ([2], [1, 1]) and all(a in R.ABILITIES for a in abilities):
        return None
    return "an increase is +2, or +1 and +1"


# --- named choices (T6.25) ---------------------------------------------------------------------------------
def _choice_features(entry, look) -> list[dict]:
    feats = [f for f in class_rules(entry.cls, look).get("features", []) if f.get("choose")]
    return feats + [f for f in subclass_rules(entry.subclass, look).get("features", []) if f.get("choose")]


def _field(x, k):
    return x.get(k) if isinstance(x, dict) else getattr(x, k)


def proficient_skills(sheet, look) -> set[str]:
    """Skills the sheet is proficient in: marked, or granted by race and background on a base-score sheet."""
    out = {k for k, v in sheet.skills.items() if v != "none"}
    if getattr(sheet, "base_abilities", False):
        out |= set(race_of(sheet.race, look)["_skills"]) | set(background_of(sheet.background, look)["skills"])
    return out


def _unmet(option: dict, cls: str, level: int, recorded, sheet, look) -> str | None:
    """What an option still needs (review K3): a class level, a feature or choice, a spell on the sheet."""
    req = option.get("requires") or {}
    need = []
    if req.get("level") and level < req["level"]:
        need.append(f"{cls} level {req['level']}")
    if req.get("feature"):
        have = {_field(r, "choice") for r in recorded} | {_field(r, "feature") for r in recorded}
        if sheet is not None:
            have |= {f["slug"] for c in sheet.classes for f in class_rules(c.cls, look).get("features", [])
                     if f["level"] <= c.level}
        if req["feature"] not in have:
            need.append(_srd_features().get(req["feature"], {}).get("name") or req["feature"].replace("-", " "))
    if req.get("spell"):
        spells = {sp.slug for sp in sheet.spells} if sheet is not None else set()
        if req["spell"] not in spells:
            d = look.get("spell", req["spell"]) if look is not None else None
            need.append((d or {}).get("name") or req["spell"].replace("-", " "))
    return " and ".join(need) or None


def _expertise_ok(option: dict, sheet, look, taken: set) -> str | None:
    slug = option["slug"]
    if not slug.startswith("skill-") or sheet is None:
        return None
    if slug[6:] not in proficient_skills(sheet, look):
        return f"Expertise needs a skill {sheet.name} is proficient in, and {slug[6:].replace('-', ' ')} isn't one"
    if slug in taken:
        return f"{slug[6:].replace('-', ' ')} already has expertise"
    return None


def _expert_taken(recorded, look, sheet, but: str | None = None) -> set:
    """Skills already given expertise by any Expertise feature (a second feature can't repeat them)."""
    if sheet is None:
        return set()
    feats = {f["slug"]: f for c in sheet.classes for f in _choice_features(c, look)}
    return {_field(r, "choice") for r in recorded if _field(r, "feature") != but
            and feats.get(_field(r, "feature"), {}).get("choose", {}).get("type") == "expertise"}


def open_choices(entry, level: int, recorded, look, sheet=None) -> list[dict]:
    """The named choices a class (and its subclass) asks for by `level` that aren't all made yet: feature,
    name, how many are still to pick, and the options not yet taken whose prerequisites are met. With the
    sheet, expertise is offered only in proficient skills."""
    out = []
    styles = _styles_taken(recorded, look, sheet)
    for f in _choice_features(entry, look):
        if f["level"] > level:
            continue
        need = int(by_level(f["choose"]["count"], level, 0) or 0)
        taken = [_field(r, "choice") for r in recorded
                 if _field(r, "cls") == entry.cls and _field(r, "feature") == f["slug"]]
        if need - len(taken) <= 0:
            continue
        expert = f["choose"].get("type") == "expertise"
        other = _expert_taken(recorded, look, sheet, f["slug"]) if expert else set()
        opts = [o for o in f["choose"]["options"] if o["slug"] not in taken
                and style_key(o["slug"], o["name"], option_effect(o["slug"], o)) not in styles
                and not _unmet(o, entry.cls, level, recorded, sheet, look)
                and not (expert and _expertise_ok(o, sheet, look, other))]
        out.append({"feature": f["slug"], "name": f["name"], "count": need - len(taken), "cls": entry.cls,
                    "options": opts})
    return out


def choice_text(feature: dict, option: dict) -> str:
    name = option["name"]
    if name.startswith("Skill: "):
        name = name[7:]
    return name if name.startswith(feature["name"]) else f"{feature['name']}: {name}"


def choice_rows(sheet, look) -> list[dict]:
    out = []
    by_cls = {c.cls: c for c in sheet.classes}
    for ch in sheet.choices:
        entry = by_cls.get(ch.cls)
        f = next((x for x in _choice_features(entry, look) if x["slug"] == ch.feature), None) if entry else None
        opt = next((o for o in (f or {}).get("choose", {}).get("options", []) if o["slug"] == ch.choice), None)
        text = choice_text(f, opt) if f and opt else f"{ch.feature}: {ch.choice}"
        row = {"cls": ch.cls, "level": ch.level, "feature": ch.feature, "choice": ch.choice, "text": text,
               "expertise": bool(f and f["choose"].get("type") == "expertise")}
        eff = option_effect(ch.choice, opt)
        if eff:
            row["effect"] = eff
        if opt and opt.get("desc"):
            row["desc"] = opt["desc"]
        out.append(row)
    return out


def check_choice(sheet, ch, look) -> str | None:
    """Why one recorded choice isn't allowed, or None."""
    entry = next((c for c in sheet.classes if c.cls == ch.cls), None)
    if entry is None:
        return f"{sheet.name} has no {ch.cls} levels"
    f = next((x for x in _choice_features(entry, look) if x["slug"] == ch.feature), None)
    if f is None or f["level"] > entry.level:
        return f"{ch.feature} isn't a choice a level {entry.level} {ch.cls} makes"
    opts = {o["slug"]: o for o in f["choose"]["options"]}
    if ch.choice not in opts:
        return f"{ch.choice} isn't an option for {f['name']}"
    unmet = _unmet(opts[ch.choice], ch.cls, entry.level, sheet.choices, sheet, look)
    if unmet:
        name = opts[ch.choice]["name"].split(": ", 1)[-1]
        return f"{name} needs {unmet}"
    if f["choose"].get("type") == "expertise":
        why = _expertise_ok(opts[ch.choice], sheet, look, _expert_taken(sheet.choices, look, sheet, f["slug"]))
        if why:
            return why
    style = style_key(ch.choice, opts[ch.choice]["name"], option_effect(ch.choice, opts[ch.choice]))
    if style and style in _styles_taken(sheet.choices, look, sheet, ch):
        return f"{_option_name(opts[ch.choice]['name'])} is already chosen: a fighting style can't be taken twice"
    same = [c for c in sheet.choices if c.cls == ch.cls and c.feature == ch.feature]
    if sum(1 for c in same if c.choice == ch.choice) > 1:
        return f"{opts[ch.choice]['name']} is already chosen for {f['name']}"
    need = int(by_level(f["choose"]["count"], entry.level, 0) or 0)
    if len(same) > need:
        return f"{f['name']} takes {need} pick{'s' if need != 1 else ''} at {ch.cls} level {entry.level}"
    return None


# --- what a picked option does (T6.73, T6.74) ---------------------------------------------------------------
# The SRD's fighting styles in the pack schema's `effect` shape (packschema EFFECT_KEYS), keyed by the style's
# name at the end of its slug, so the fighter's, paladin's and ranger's copies read alike.
SRD_EFFECTS = {"defense": {"armored_ac": 1}, "archery": {"ranged_to_hit": 2}, "dueling": {"one_hand_damage": 2},
               "two-weapon-fighting": {"offhand_mod": True}, "great-weapon-fighting": {"reroll_below": 3},
               "protection": {"reaction": True, "needs_shield": True}}


def option_effect(slug: str, option: dict | None) -> dict | None:
    """An option's effect: its own (a pack's), or the SRD style's by slug. None when it does nothing the sheet
    reads."""
    if option and isinstance(option.get("effect"), dict):
        return option["effect"]
    if "fighting-style-" in slug:
        return SRD_EFFECTS.get(slug.rsplit("fighting-style-", 1)[-1])
    return None


def style_key(slug: str, name: str, effect: dict | None) -> str | None:
    """What makes two picks the same fighting style, whichever class or pack they come from (review R1): the
    style's name. None for an option that isn't a style, such as a maneuver."""
    if not effect or effect.get("spends"):
        return None
    name = slug.rsplit("fighting-style-", 1)[-1] if "fighting-style-" in slug else _option_name(name)
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _once(choices: list[dict]) -> list[dict]:
    """The choice rows that are styles, each style once (the SRD doesn't let a style be taken twice)."""
    out = {}
    for c in choices:
        key = style_key(c["choice"], c.get("text", ""), c.get("effect"))
        if key is not None:
            out.setdefault(key, c)
    return list(out.values())


def _styles_taken(recorded, look, sheet, but=None) -> set[str]:
    """The fighting styles among the recorded choices, `but` one record."""
    feats = {(c.cls, f["slug"]): f for c in (sheet.classes if sheet is not None else []) for f in _choice_features(c, look)}
    out = set()
    for r in recorded:
        if r is but:
            continue
        slug = _field(r, "choice")
        f = feats.get((_field(r, "cls"), _field(r, "feature")))
        opt = next((o for o in f["choose"]["options"] if o["slug"] == slug), None) if f else None
        out.add(style_key(slug, (opt or {}).get("name", slug), option_effect(slug, opt)))
    return out - {None}


def style_bonuses(choices: list[dict]) -> dict:
    """The picked options' effects, added up: numbers (Defense, Archery, Dueling) and flags (Two-Weapon
    Fighting, Great Weapon Fighting). A style recorded twice counts once (review R1)."""
    out = {"armored_ac": 0, "ranged_to_hit": 0, "one_hand_damage": 0, "offhand_mod": False, "reroll_below": 0}
    for c in _once(choices):
        e = c.get("effect") or {}
        for k in ("armored_ac", "ranged_to_hit", "one_hand_damage"):
            out[k] += int(e.get(k) or 0)
        out["offhand_mod"] = out["offhand_mod"] or bool(e.get("offhand_mod"))
        out["reroll_below"] = max(out["reroll_below"], int(e.get("reroll_below") or 0))
    return out


def _option_name(text: str) -> str:
    return text.split(": ", 1)[-1]


def reaction_rows(choices: list[dict], sheet, look) -> list[dict]:
    """Picked options that are reactions (Protection): a reminder with its text, ready when what it needs (a
    shield) is there."""
    out = []
    for c in _once(choices):
        e = c.get("effect") or {}
        if not e.get("reaction"):
            continue
        text = " ".join(c.get("desc") or _srd_features().get(c["choice"], {}).get("desc") or [])
        ready = not e.get("needs_shield") or bool(sheet.shield)
        out.append({"name": _option_name(c["text"]), "text": text, "ready": ready,
                    **({"needs": "a shield"} if e.get("needs_shield") else {})})
    return out


def maneuver_rows(choices: list[dict], resources: list[dict]) -> list[dict]:
    """Picked options that spend a resource (maneuvers, T6.74): the die, the uses left and where the die goes."""
    by_id = {r["id"]: r for r in resources}
    out = []
    for c in choices:
        e = c.get("effect") or {}
        if not e.get("spends") or any(m["slug"] == c["choice"] for m in out):     # one row per maneuver
            continue
        r = by_id.get(e["spends"])
        out.append({"feature": c["feature"], "slug": c["choice"], "cls": c["cls"], "name": _option_name(c["text"]),
                    "resource": e["spends"], "resource_name": r["name"] if r else e["spends"],
                    "die": (r or {}).get("die"), "left": (r or {}).get("left", 0) if r else 0,
                    "adds": e.get("adds", "roll"), "text": " ".join(c.get("desc") or [])})
    return out


def owed_rows(sheet) -> list[dict]:
    """Improvements a level gave that the player hasn't picked yet (review K1)."""
    return [{"cls": a.cls, "level": a.level, "text": "Ability increase or feat to choose"}
            for a in sheet.advances if a.pending]


def rebase(sheet, look, on: bool) -> dict:
    """The changes that switch a sheet to base scores (or back) without moving its numbers (review K5): the
    race's bonuses and chosen bonuses come off the stored scores, and its hit points per level off the HP
    bonus. A skill the race or background grants that the old sheet didn't mark becomes proficient, which is
    the one number that can move: the flag can't tell a forgotten mark from a deliberate one."""
    race = race_of(sheet.race, look)
    bonus = dict(race["_bonuses"])
    for a, n in (sheet.bonus_choices or {}).items():
        bonus[a] = bonus.get(a, 0) + n
    sign = -1 if on else 1
    abilities = {a: max(1, min(30, v + sign * bonus.get(a, 0))) for a, v in sheet.abilities.items()}
    level = sum(c.level for c in sheet.classes)
    update = {"abilities": abilities, "base_abilities": on,
              "hp_max_bonus": max(-50, min(200, sheet.hp_max_bonus + sign * race["_hp_per_level"] * level))}
    return update
