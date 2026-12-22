"""What a character's items, features and feats do to its numbers (TASKS T7.2-T7.4, DECISIONS P7-D3).

All of them say it in one vocabulary, `effects`, checked by rules5e.packschema:

  ac, saves, checks, initiative, speed, spell_attack, spell_dc, pb    a bonus
  speed_min                                                           a speed the character has at least
  ability_set, ability_add (with ability_max, 20 unless given)        ability scores; a set never lowers one
  unarmored_ac                                                        {base: 13, add: [dex]}, with no armour on
  resist                                                              damage types
  save_prof, half_prof_checks                                         proficiency in saves; half of it, rounded up,
                                                                      on checks of these abilities that have none
  hp_per_level                                                        a feature's, for each level in its class
  when                                                                what has to be true on the sheet

A bonus is a number, a table by level, or {ability: cha, min: 1}. `gather` finds what's in force, `scores` works out
the ability scores with it, and `sheet.derive` adds the rest up.
"""
from dataclasses import dataclass, field

from dmsuite.rules5e import classes as C
from dmsuite.rules5e import core as R
from dmsuite.rules5e import item_rules as I

MAGE_ARMOR = {"unarmored_ac": {"base": 13, "add": ["dex"]}}
BONUSES = ("ac", "saves", "checks", "initiative", "speed", "spell_attack", "spell_dc", "pb")
WORDS = {"ac": "AC", "saves": "to saves", "checks": "to ability checks", "initiative": "to initiative",
         "speed": "feet of speed", "spell_attack": "to spell attacks", "spell_dc": "to spell save DC",
         "pb": "proficiency bonus", "hp_per_level": "hit points per level"}


@dataclass
class Source:
    name: str
    effects: dict
    level: int                          # what a table by level is read at: the class's, or the character's


@dataclass
class Gathered:
    sources: list[Source] = field(default_factory=list)
    items: list[dict] = field(default_factory=list)


def _now(sheet, look) -> dict[str, bool]:
    """The conditions `when` can ask for, as the sheet stands."""
    armor = (look.get("equipment", sheet.armor) or {}) if sheet.armor and look is not None else {}
    down = "unconscious" in sheet.conditions or (sheet.hp.current is not None and sheet.hp.current <= 0)
    return {"armored": bool(sheet.armor), "unarmored": not sheet.armor, "shield": sheet.shield,
            "no_shield": not sheet.shield, "no_heavy": armor.get("armor_category") != "Heavy", "conscious": not down}


WHEN_WORDS = {"armored": "needs armour on", "unarmored": "only without armour", "shield": "needs a shield",
              "no_shield": "only without a shield", "no_heavy": "not in heavy armour", "conscious": "only while conscious"}


def whens(effects: dict) -> list[str]:
    w = effects.get("when") or []
    return [w] if isinstance(w, str) else list(w)


def item_data(slug: str, look) -> tuple[str, dict] | None:
    """(kind, data) of an inventory item's compendium entry, as the table sees it."""
    for kind in ("magic-item", "equipment"):
        d = look.get(kind, slug) if look is not None else None
        if d is not None:
            return kind, d
    return None


def _items(sheet, look, now: dict) -> tuple[list[dict], list[Source]]:
    level = sum(c.level for c in sheet.classes)
    rows, sources, seen, suits = [], [], set(), []
    for i, it in enumerate(sheet.inventory):
        if not it.slug:
            continue
        got = item_data(it.slug, look)
        if got is None:                                # a pack only the GM reads, or one that's gone
            rows.append({"index": i, "slug": it.slug, "known": False, "active": False, "effects": [],
                         "needs_attunement": False, "why": "its text isn't shared with players"})
            continue
        kind, data = got
        magic = kind == "magic-item"
        eff = I.effects_of(it.slug, data) if magic else {}
        needs = magic and I.needs_attunement(it.slug, data)
        off = [WHEN_WORDS[w] for w in whens(eff) if not now.get(w, True)]
        why = "" if not eff else "none left" if not it.qty else "not worn" if not it.worn else \
            "attune to it first" if needs and not it.attuned else ", ".join(off)
        active = bool(eff) and not why
        row = {"index": i, "slug": it.slug, "kind": kind, "known": True, "name": data.get("name", it.slug),
               "needs_attunement": needs, "active": active, "why": why, "effects": describe(eff, level)}
        ch = I.charges_of(it.slug, data) if magic else None
        if ch:
            used = min(it.charges_used, ch[0])
            row["charges"] = {"max": ch[0], "used": used, "left": ch[0] - used, "recharge": ch[1]}
        rows.append(row)
        if active and it.slug not in seen:             # a second copy adds nothing
            seen.add(it.slug)
            sources.append(Source(data.get("name", it.slug), eff, level))
            if "armored" in whens(eff) and eff.get("ac") and "armor" in str(data.get("equipment_category", "")).lower():
                suits.append((amount(eff["ac"], level, {}) if not isinstance(eff["ac"], dict) or "ability" not in eff["ac"]
                              else 0, row, sources[-1]))
    for _, row, src in sorted(suits, key=lambda x: -x[0])[1:]:          # one suit of armour is worn at a time
        row.update(active=False, why="another suit of magic armour is worn")
        sources.remove(src)
    return rows, sources


def _features(sheet, look) -> list[Source]:
    out = []
    for c in sheet.classes:
        sub = C.subclass_rules(c.subclass, look) if c.subclass else {}
        for f in C.class_rules(c.cls, look).get("features", []) + sub.get("features", []):
            if f["level"] <= c.level and f.get("effects"):
                out.append(Source(f["name"], f["effects"], c.level))
    level = sum(c.level for c in sheet.classes)
    for adv in sheet.advances:
        d = (look.get("feat", adv.feat) if adv.feat and look is not None else None) or {}
        eff = {**({"speed": d["speed"]} if isinstance(d.get("speed"), int) else {}), **(d.get("effects") or {})}
        if eff:
            out.append(Source(d.get("name", adv.feat), eff, level))
    return out


def gather(sheet, look) -> Gathered:
    """The items on the sheet, and every effect in force: from items in use, features, feats and Mage Armor."""
    now = _now(sheet, look)
    rows, sources = _items(sheet, look, now)
    sources += [s for s in _features(sheet, look) if all(now.get(w, True) for w in whens(s.effects))]
    if sheet.mage_armor and not sheet.armor:
        sources.append(Source("Mage Armor", MAGE_ARMOR, 1))
    return Gathered(sources, rows)


def scores(sheet, look, got: Gathered | None = None) -> tuple[dict[str, int], list[dict]]:
    """The scores the sheet plays with: its own (classes.scores), then what's added, up to a maximum, then what's
    set. Each change is listed with its source."""
    got = got or gather(sheet, look)
    out, sources = C.scores(sheet, look)
    out, sources = dict(out), list(sources)

    def change(a, to, name):
        if to > out[a]:
            sources.append({"ability": a, "amount": to - out[a], "from": name})
            out[a] = to
    for s in got.sources:
        for a, n in (s.effects.get("ability_add") or {}).items():
            change(a, min(int(s.effects.get("ability_max", 20)), out[a] + int(n)), s.name)
    for s in sorted(got.sources, key=lambda s: -max((s.effects.get("ability_set") or {"": 0}).values())):
        for a, n in (s.effects.get("ability_set") or {}).items():      # the highest first, so one source is listed
            change(a, int(n), s.name)
    return out, sources


def amount(v, level: int, mods: dict) -> int:
    if isinstance(v, dict) and "ability" in v:
        n = mods[v["ability"]]
        return max(int(v["min"]), n) if "min" in v else n
    return int(C.by_level(v, level, 0) or 0)


def total(got: Gathered, key: str, mods: dict) -> int:
    return sum(amount(s.effects[key], s.level, mods) for s in got.sources if key in s.effects)


def listed(got: Gathered, key: str) -> set[str]:
    return {x for s in got.sources for x in s.effects.get(key) or []}


def speed_min(got: Gathered) -> int:
    return max((int(s.effects["speed_min"]) for s in got.sources if "speed_min" in s.effects), default=0)


def armor_bases(got: Gathered, mods: dict) -> list[tuple[int, str]]:
    """The unarmoured bases on offer, best first: (AC before a shield and bonuses, where it's from)."""
    out = [(int(u["base"]) + sum(mods[a] for a in u.get("add") or []), s.name)
           for s in got.sources if (u := s.effects.get("unarmored_ac"))]
    return sorted(out, key=lambda x: -x[0])


def _plus(n: int) -> str:
    return f"+{n}" if n >= 0 else f"−{-n}"


def _texts(eff: dict, level: int, mods: dict | None = None) -> list[tuple[str, str]]:
    out = []
    for k in (*BONUSES, "hp_per_level"):
        if k not in eff:
            continue
        v = eff[k]
        if mods is None and isinstance(v, dict) and "ability" in v:
            out.append((k, f"+{v['ability'].upper()} {WORDS[k]}"))
        elif n := amount(v, level, mods or {}):
            out.append((k, f"{_plus(n)} {WORDS[k]}"))
    if "speed_min" in eff:
        out.append(("speed", f"speed at least {eff['speed_min']}"))
    out += [("ability", f"{C.ABBR[a]} +{n} (up to {eff.get('ability_max', 20)})") for a, n in (eff.get("ability_add") or {}).items()]
    out += [("ability", f"{C.ABBR[a]} {n}") for a, n in (eff.get("ability_set") or {}).items()]
    if u := eff.get("unarmored_ac"):
        out.append(("unarmored_ac", " + ".join([f"unarmoured AC {u['base']}", *[C.ABBR[a] for a in u.get("add") or []]])))
    out += [("resistance", f"resistance to {t}") for t in eff.get("resist") or []]
    if eff.get("save_prof"):
        names = "all" if len(eff["save_prof"]) == 6 else " and ".join(C.ABBR[a] for a in eff["save_prof"])
        out.append(("saves", f"proficient in {names} saves"))
    if eff.get("half_prof_checks"):
        out.append(("checks", "half proficiency on other " + ", ".join(C.ABBR[a] for a in eff["half_prof_checks"]) + " checks"))
    return out


def describe(eff: dict, level: int) -> list[str]:
    """An effect in words, for an item's row."""
    return [t for _, t in _texts(eff, level)]


def changes(got: Gathered, mods: dict, base: str | None, ability_sources: list[dict]) -> list[dict]:
    """Every change in force with its source, for the sheet's list. An unarmoured base is listed only when it's the
    one in use (`base`), and an ability change only where it moved the score."""
    moved = {(x["ability"], x["from"]) for x in ability_sources}
    out = []
    for s in got.sources:
        for what, text in _texts(s.effects, s.level, mods):
            if what == "unarmored_ac" and s.name != base:
                continue
            if what == "ability" and (text.split()[0].lower(), s.name) not in moved:
                continue
            out.append({"what": what, "text": text, "from": s.name})
    return out
