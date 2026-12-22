"""The sheet in play (TASKS T6.16-T6.20, DECISIONS P6-D8): what the server derives from a player's choices.

Class resources and their refills, spells known and prepared against the class rule, what casting a spell
spends and rolls, roll modes from conditions, features up to the character's level and the weight carried.
Numbers come from the bundled SRD 5.1 data where it has them (Levels, Features, Spells, Equipment) and from
the SRD's class text where it doesn't (second wind, wild shape, lay on hands, divine sense). Book content
reaches these functions only through a campaign's private packs (P6-D2).
"""
import re
from functools import lru_cache

from dmsuite.rules5e import core as R
from dmsuite.rules5e import spell_rules as SR

ABBR = {"str": "STR", "dex": "DEX", "con": "CON", "int": "INT", "wis": "WIS", "cha": "CHA"}

# --- class resources (T6.18) ------------------------------------------------------------------------------
REFILLS = ("short", "long", "long_part_short")
UNLIMITED = 9999                     # the SRD's rage count at barbarian 20


@lru_cache(maxsize=None)
def _levels() -> dict[tuple[str, int], dict]:
    return {(lv["class"]["index"], lv["level"]): lv for lv in R._srd("Levels") if "subclass" not in lv}


def _spec(cls: str, level: int, key: str, default=0):
    row = _levels().get((cls, level))
    return ((row or {}).get("class_specific") or {}).get(key, default)


def _row(rid, name, mx, refill, **extra) -> dict:
    return {"id": rid, "name": name, "max": None if mx is not None and mx >= UNLIMITED else mx, "refill": refill,
            **extra}


def class_resources(classes: dict[str, int], abilities: dict) -> list[dict]:
    """Each SRD class resource the character has: id, name, max (None for unlimited), refill, and a die,
    a unit or a detail where the resource has one. Cleric and paladin Channel Divinity is one pool."""
    mods = {a: R.ability_mod(abilities[a]) for a in R.ABILITIES}
    out: dict[str, dict] = {}
    lv = classes.get
    if lv("barbarian"):
        out["rage"] = _row("rage", "Rage", _spec("barbarian", lv("barbarian"), "rage_count"), "long")
    if lv("bard"):
        b = lv("bard")
        out["bardic-inspiration"] = _row("bardic-inspiration", "Bardic Inspiration", max(1, mods["cha"]),
                                         "short" if b >= 5 else "long",
                                         die=f"d{_spec('bard', b, 'bardic_inspiration_die', 6)}")
    cd = max(_spec("cleric", lv("cleric"), "channel_divinity_charges") if lv("cleric") else 0,
             1 if (lv("paladin") or 0) >= 3 else 0)
    if cd:
        out["channel-divinity"] = _row("channel-divinity", "Channel Divinity", cd, "short")
    if (lv("druid") or 0) >= 2:
        out["wild-shape"] = _row("wild-shape", "Wild Shape", UNLIMITED if lv("druid") >= 20 else 2, "short")
    if lv("fighter"):
        f = lv("fighter")
        out["second-wind"] = _row("second-wind", "Second Wind", 1, "short", detail=f"1d10+{f} hit points")
        if _spec("fighter", f, "action_surges"):
            out["action-surge"] = _row("action-surge", "Action Surge", _spec("fighter", f, "action_surges"), "short")
        if _spec("fighter", f, "indomitable_uses"):
            out["indomitable"] = _row("indomitable", "Indomitable", _spec("fighter", f, "indomitable_uses"), "long")
    if lv("monk") and _spec("monk", lv("monk"), "ki_points"):
        out["ki"] = _row("ki", "Ki", _spec("monk", lv("monk"), "ki_points"), "short", unit="points")
    if lv("paladin"):
        p = lv("paladin")
        out["divine-sense"] = _row("divine-sense", "Divine Sense", 1 + max(0, mods["cha"]), "long")
        out["lay-on-hands"] = _row("lay-on-hands", "Lay on Hands", 5 * p, "long", unit="hit points")
    if lv("sorcerer") and _spec("sorcerer", lv("sorcerer"), "sorcery_points"):
        s = lv("sorcerer")
        extra = {"short_regain": 4} if s >= 20 else {}                         # Sorcerous Restoration
        out["sorcery-points"] = _row("sorcery-points", "Sorcery Points", _spec("sorcerer", s, "sorcery_points"),
                                     "long_part_short" if s >= 20 else "long", unit="points", **extra)
    if lv("wizard"):
        n = _spec("wizard", lv("wizard"), "arcane_recovery_levels", 1)
        out["arcane-recovery"] = _row("arcane-recovery", "Arcane Recovery", 1, "long",
                                      detail=f"on a short rest, recover up to {n} slot level{'s' if n != 1 else ''}")
    order = ["rage", "bardic-inspiration", "channel-divinity", "wild-shape", "second-wind", "action-surge",
             "indomitable", "ki", "divine-sense", "lay-on-hands", "sorcery-points", "arcane-recovery"]
    return [out[k] for k in order if k in out]


def refill(defs: list[dict], used: dict[str, int], kind: str) -> dict[str, int]:
    """Spent uses after a rest: a long rest refills every resource, a short rest those that refill on one,
    and a "long, and part on short" resource gets its `short_regain` back on a short rest."""
    out = {}
    by_id = {d["id"]: d for d in defs}
    for rid, n in used.items():
        d = by_id.get(rid)
        if d is None or kind == "long" or d["refill"] == "short":
            continue
        if d["refill"] == "long_part_short":
            n = max(0, n - int(d.get("short_regain", 0)))
        if n:
            out[rid] = n
    return out


def resource_rows(defs: list[dict], used: dict[str, int]) -> list[dict]:
    rows = []
    for d in defs:
        u = 0 if d["max"] is None else max(0, min(used.get(d["id"], 0), d["max"]))
        rows.append({**d, "used": u, "left": None if d["max"] is None else d["max"] - u})
    return rows


# --- spells known and prepared (T6.16) ---------------------------------------------------------------------
PREPARED = {"cleric": ("wis", 1), "druid": ("wis", 1), "wizard": ("int", 1), "paladin": ("cha", 2)}
RITUAL_CASTERS = {"bard", "cleric", "druid", "wizard"}         # the SRD classes with Ritual Casting


def _known_table(cls: str, level: int) -> tuple[int | None, int | None]:
    sc = (_levels().get((cls, level)) or {}).get("spellcasting") or {}
    return sc.get("cantrips_known"), sc.get("spells_known")


def max_spell_level(cls: str, level: int, ctype: str | None) -> int:
    """The highest spell level a class learns at its own level, as if single-classed."""
    if ctype == "pact" or cls == "warlock":
        return R.pact_slots(level)[1]             # a pack's pact class follows the warlock table (review S14)
    kw = {"full_casters": {cls}} if ctype == "full" else {"half_casters": {cls}} if ctype == "half" else \
        {"third_casters": {cls}} if ctype == "third" else {"round_up_casters": {cls}} if ctype == "half_round_up" else {}
    return len(R.spell_slots({cls: level}, **kw)) if (kw or cls in R.FULL_CASTERS | R.HALF_CASTERS) else 0


def spell_limits(classes: dict[str, int], abilities: dict, ctypes: dict[str, str | None] | None = None,
                 rules: dict[str, dict] | None = None) -> dict:
    """Per casting class: whether it prepares or knows its spells, the limit and how it's worked out, the
    cantrips allowed, and the highest spell level it learns. A pack class gives its tables through `rules`
    (rules5e.classes): `cantrips_known` and `spells_known` by level, or `prepares` (T6.22)."""
    from dmsuite.rules5e.classes import by_level
    ctypes = ctypes or {}
    rules = rules or {}
    out = {}
    for cls, level in classes.items():
        ability = R.SPELL_ABILITY.get(cls)
        ctype = ctypes.get(cls)
        if not ability and not ctype:
            continue
        cantrips, known = _known_table(cls, level)
        own = rules.get(cls) or {}
        if cantrips is None and own.get("cantrips_known"):
            cantrips = by_level(own["cantrips_known"], level, 0)
        if known is None and own.get("spells_known"):
            known = by_level(own["spells_known"], level, 0)
        prep = PREPARED.get(cls) or ((own["prepares"]["ability"], int(own["prepares"].get("divisor", 1)))
                                     if own.get("prepares") and cls not in R.SPELL_ABILITY else None)
        top = max_spell_level(cls, level, ctype or ("pact" if cls == "warlock" else None))
        row = {"cantrips_max": cantrips or 0, "max_level": top}
        # whose list the class learns from (review K4): its own, a subclass's `spell_list`, or any with a note
        if cls in R.SPELL_ABILITY:
            row["list"] = cls
        elif own.get("spell_list"):
            row["list"] = str(own["spell_list"])
        else:
            row.update(list=cls, any_list=True,
                       note="the pack names no spell list for this class, so any class's list is allowed")
        if prep:
            ab, div = prep
            m = R.ability_mod(abilities[ab])
            base = level // div
            row.update(kind="prepared", max=0 if top == 0 else max(1, base + m),
                       why=(f"{cls} level {level}{' halved' if div == 2 else ' divided by 3' if div == 3 else ''} {'+' if m >= 0 else '−'} "
                            f"{ABBR[ab]} {abs(m)}") if top else f"{cls}s prepare spells from level 2")
        elif known is not None:
            row.update(kind="known", max=known, why=f"the {cls} table at level {level}")
        else:
            row.update(kind="known", max=None, why="")                  # a pack class with no table
        out[cls] = row
    return out


def spell_class(slug_classes: list[str], casting: list[str]) -> str | None:
    """Which of the character's casting classes a spell belongs to, when the entry doesn't say."""
    for c in casting:
        if not slug_classes or c in slug_classes:
            return c
    return None


def _classes_of(data: dict) -> list[str]:
    return [(c.get("index") if isinstance(c, dict) else str(c)) for c in data.get("classes") or []]


# Where a spell on the sheet comes from (review S1). Only class spells count against the class's limits.
# Subclass spells (domain, oath, circle) are always prepared and cast with the class. Race, item and other
# spells are cast with their own ability (Cha unless the sheet says) and, when they have a level, once
# without a slot as the trait or item allows; the GM keeps that count.
OWN_SOURCES = ("race", "item", "other")


def spell_entries(sheet, look, casting: list[str]) -> list[dict]:
    """Each spell on the sheet with its data (or None for one the compendium no longer has) and its class.
    A race, item or other spell has no class."""
    out = []
    for sp in sheet.spells:
        data = look.get("spell", sp.slug)
        cls = None if sp.source in OWN_SOURCES else (
            sp.cls or (spell_class(_classes_of(data), casting) if data else None) or (casting[0] if casting else None))
        out.append({"spell": sp, "data": data, "cls": cls})
    return out


def counts(entries: list[dict], limits: dict) -> dict[str, dict]:
    out = {c: {"cantrips": 0, "count": 0} for c in limits}
    for e in entries:
        c, data = e["cls"], e["data"]
        if c not in out or data is None or e["spell"].source != "class":
            continue
        if int(data.get("level", 0)) == 0:
            out[c]["cantrips"] += 1
        elif limits[c]["kind"] == "known" or e["spell"].prepared:
            out[c]["count"] += 1
    return out


def check_spells(sheet, look, casting: list[str], limits: dict, old=None) -> None:
    """Refuse an unknown spell, a spell off the class's list or above the level it learns, and a list over
    its limit. A count over the limit is refused only when it went up, so a lower limit (a level taken back,
    a lower score) doesn't trap a list that was right before."""
    from dmsuite.rules5e.sheet import SheetError
    entries = spell_entries(sheet, look, casting)
    old_entries = {(e["spell"].slug, e["cls"]) for e in spell_entries(old, look, casting)} if old else set()
    for e in entries:
        sp, data, cls = e["spell"], e["data"], e["cls"]
        if (sp.slug, cls) in old_entries:
            continue
        if data is None:
            raise SheetError(f"unknown spell {sp.slug!r}")
        name = data.get("name", sp.slug)
        if sp.source in OWN_SOURCES:
            continue
        if cls not in limits:
            raise SheetError(f"{name}: {sheet.name} has no {cls or 'spellcasting'} class to cast it with")
        listed = _classes_of(data)
        if sp.source == "subclass":                    # a domain or oath list may hold other classes' spells
            continue
        own_list = limits[cls].get("list", cls)
        if listed and not limits[cls].get("any_list") and own_list not in listed:
            raise SheetError(f"{name} isn't on the {own_list} spell list")
        lvl, top = int(data.get("level", 0)), limits[cls]["max_level"]
        if lvl > top:
            level = {c.cls: c.level for c in sheet.classes}[cls]
            raise SheetError(f"{name} is level {lvl}; a level {level} {cls} learns spells up to level {top}")
    now = counts(entries, limits)
    before = counts(spell_entries(old, look, casting), limits) if old else {c: {"cantrips": 0, "count": 0} for c in limits}
    for cls, lim in limits.items():
        n, was = now[cls], before.get(cls, {"cantrips": 0, "count": 0})
        if n["cantrips"] > lim["cantrips_max"] and n["cantrips"] > was["cantrips"]:
            raise SheetError(f"{sheet.name} knows {lim['cantrips_max']} {cls} cantrip"
                             f"{'s' if lim['cantrips_max'] != 1 else ''}; that list has {n['cantrips']}")
        if lim["max"] is not None and n["count"] > lim["max"] and n["count"] > was["count"]:
            verb = "can prepare" if lim["kind"] == "prepared" else "knows"
            why = f" ({lim['why']})" if lim["why"] else ""
            raise SheetError(f"{sheet.name} {verb} {lim['max']} {cls} spell{'s' if lim['max'] != 1 else ''}{why}; "
                             f"that list has {n['count']}")


def check_attunement(sheet, old=None) -> None:
    from dmsuite.rules5e.sheet import SheetError
    n = sum(1 for it in sheet.inventory if it.attuned)
    was = sum(1 for it in old.inventory if it.attuned) if old else 0
    if n > 3 and n > was:
        raise SheetError(f"{sheet.name} can be attuned to at most three items; end an attunement first")


# --- casting (T6.17) ----------------------------------------------------------------------------------------
class CastError(ValueError):
    pass


def _dice(expr: str, mod: int) -> str | None:
    """'3d4 + 3' -> '3d4+3'; '1d8 + MOD' -> '1d8+3'. None when the roller couldn't take it."""
    from dmsuite.rules5e.dice import DiceError, parse
    x = re.sub(r"\s+", "", str(expr or ""))
    x = re.sub(r"\+?MOD", (f"+{mod}" if mod > 0 else f"{mod}" if mod < 0 else ""), x, flags=re.I)
    if not x:
        return None
    try:
        parse(x)
    except (DiceError, ValueError):
        return None
    return x


def _at(table: dict, level: int) -> str | None:
    """The entry for `level` in an SRD by-level table: the highest key at or below it."""
    keys = sorted((int(k), v) for k, v in (table or {}).items() if str(k).isdecimal())
    got = None
    for k, v in keys:
        if k <= level:
            got = v
    return got


def stats(entry: dict, derived: dict) -> dict:
    """Save DC, attack bonus, modifier and ability for a spell: its class's, or its own ability for a race,
    item or other spell (Cha unless the sheet names one)."""
    sp, cls = entry["spell"], entry["cls"]
    if sp.source not in OWN_SOURCES and cls in derived["spellcasting"] and not sp.ability:
        sc = derived["spellcasting"][cls]
        return {**sc, "mod": derived["mods"][sc["ability"]]}
    ability = sp.ability or (derived["spellcasting"].get(cls, {}).get("ability")) or "cha"
    m, pb = derived["mods"][ability], derived["pb"]
    return {"ability": ability, "save_dc": 8 + pb + m, "attack": pb + m, "mod": m}


def cant_act(sheet) -> str | None:
    """Why a character can't cast now (review S8): dead, at 0 hit points, or a condition that stops actions."""
    if sheet.death_saves.dead:
        return f"{sheet.name} is dead"
    stop = [c for c in sheet.conditions if c in R.INCAPACITATING]
    if stop:
        return f"{sheet.name} is {stop[0]} and can't cast"
    if sheet.hp.current is not None and sheet.hp.current <= 0:
        return f"{sheet.name} is at 0 hit points and can't cast"
    return None


def castable(entry: dict, sheet, derived: dict, limits: dict) -> tuple[bool, str]:
    """Whether a spell on the sheet can be cast now, and why not."""
    data, cls, sp = entry["data"], entry["cls"], entry["spell"]
    if data is None:
        return False, "the compendium doesn't have this spell"
    down = cant_act(sheet)
    if down:
        return False, down
    if sp.source in OWN_SOURCES:
        return True, ""
    if cls not in derived["spellcasting"]:
        return False, f"no {cls or 'spellcasting'} class"
    lvl = int(data.get("level", 0))
    if lvl == 0:
        return True, ""
    if limits.get(cls, {}).get("kind") == "prepared" and not sp.prepared and sp.source == "class":
        if data.get("ritual") and cls == "wizard":
            return True, "as a ritual only, until it's prepared"
        return False, "prepare it first"
    if free_slots(sheet, derived, lvl):
        return True, ""
    if data.get("ritual") and cls in RITUAL_CASTERS:
        return True, "as a ritual only: no free slot"
    return False, f"no free slot of level {lvl} or higher"


def free_slots(sheet, derived: dict, at_least: int) -> list[dict]:
    """Slots a spell of level `at_least` could use: [{level, free, pact}]."""
    out = []
    for i, mx in enumerate(derived["slots"]):
        used = sheet.slots_used[i] if i < len(sheet.slots_used) else 0
        if i + 1 >= at_least and mx - used > 0:
            out.append({"level": i + 1, "free": mx - used, "pact": False})
    p = derived["pact"]
    if p["slots"] and p["level"] >= at_least and p["slots"] - sheet.pact_used > 0:
        out.append({"level": p["level"], "free": p["slots"] - sheet.pact_used, "pact": True})
    return out


def spell_rows(sheet, look, derived: dict, limits: dict) -> list[dict]:
    casting = list(derived["spellcasting"])
    top = max(len(derived["slots"]), derived["pact"]["level"] if derived["pact"]["slots"] else 0)
    rows = []
    for e in spell_entries(sheet, look, casting):
        data = e["data"] or {}
        ok, why = castable(e, sheet, derived, limits)
        st = stats(e, derived) if e["data"] else {"save_dc": None, "attack": None}
        rule = SR.rules(e["spell"].slug, data)
        rows.append({"source": e["spell"].source, "dc_value": st["save_dc"], "attack_bonus": st["attack"],"slug": e["spell"].slug, "name": data.get("name", e["spell"].slug), "cls": e["cls"],
                     "level": int(data.get("level", 0)), "prepared": e["spell"].prepared,
                     "ritual": bool(data.get("ritual")), "concentration": bool(data.get("concentration")),
                     "attack": (data.get("attack_type") or ATTACK_TYPE.get(e["spell"].slug)) if rule["now"] == "attack" else None,
                     "dc": rule["save"] or ((data.get("dc") or {}).get("dc_type") or {}).get("index"),
                     "school": (data.get("school") or {}).get("name", ""), "castable": ok, "why": why,
                     "ritual_ok": bool(data.get("ritual")) and e["cls"] in RITUAL_CASTERS
                     and (e["cls"] == "wizard" or limits.get(e["cls"], {}).get("kind") == "known" or e["spell"].prepared
                          or e["spell"].source == "subclass"),
                     "targets": target_counts(e["spell"].slug, data, derived["level"], top) if e["data"] else {},
                     "repeat": SR.repeats(e["spell"].slug),
                     # targets only change a cast that rolls at them or asks their save now (review R14)
                     "aims": rule["now"] not in ("none", "pool", "temp"), "asks": bool(rule["save"]),
                     # the types a higher slot may raise, where the caster picks (review R18)
                     **({"grows": list(rule["grows"])} if rule.get("grows") else {})})
    rows.sort(key=lambda r: (r["level"], r["name"]))
    return rows


# Spells that make several attacks, which the SRD data doesn't count (review S2), and the darts of Magic
# Missile, live with the other spell tables in spell_rules (T6.70). Scorching Ray has no attack type in the data.
MULTI_ATTACK = SR.BEAMS
MULTI_NOUN = {"eldritch-blast": "beam", "scorching-ray": "ray"}
ATTACK_TYPE = {"scorching-ray": "ranged"}
DARTS = SR.DARTS
DART_DAMAGE = {"magic-missile": (4, 1)}            # each dart: 1d4 + 1 force


def _spread(targets: list[int], n: int) -> list[tuple[int, int]]:
    """n darts over the targets in turn: [(target, darts)], in the order first picked."""
    share: dict[int, int] = {}
    for i in range(n):
        t = targets[i % len(targets)]
        share[t] = share.get(t, 0) + 1
    return list(share.items())


def check_targets(name: str, slug: str, data: dict, cast_level: int, char_level: int, targets: list[int]) -> None:
    """Too many targets for the cast, or one creature twice for a spell that can't, is refused (T6.70)."""
    n = SR.target_count(slug, data, cast_level, char_level)
    if len(targets) > n:
        at = "as a cantrip" if cast_level == 0 else f"at level {cast_level}"
        raise CastError(f"{name} takes {n} target{'s' if n != 1 else ''} {at}, not {len(targets)}")
    if len(set(targets)) < len(targets) and not SR.repeats(slug):
        raise CastError(f"{name} can pick each creature once")


def plan_cast(sheet, derived: dict, look, slug: str, level=None, pact: bool = False, ritual: bool = False,
              targets: list[int] | None = None, grows: str | None = None, on_self: bool = True):
    """What casting a spell does: the sheet after (slot spent, concentration set), the rolls to make (none,
    one, or one per beam, ray or target), the words for the log, the spell whose concentration it ends, if
    any, and the save to ask of the targets (T6.70), if any. `grows` is the type of damage a higher slot raises,
    for a spell that lets the caster pick (Flame Strike). Raises CastError with the reason when it can't
    be cast."""
    from dmsuite.rules5e.sheet import Sheet
    targets = list(targets or [])
    casting = list(derived["spellcasting"])
    limits = derived["spell_limits"]
    entry = next((e for e in spell_entries(sheet, look, casting) if e["spell"].slug == slug), None)
    if entry is None:
        raise CastError(f"{slug!r} isn't on {sheet.name}'s sheet")
    data, cls, sp = entry["data"], entry["cls"], entry["spell"]
    if data is None:
        raise CastError("the compendium doesn't have this spell")
    down = cant_act(sheet)
    if down:
        raise CastError(down)
    own = sp.source in OWN_SOURCES
    if not own and cls not in derived["spellcasting"]:
        raise CastError(f"{sheet.name} has no {cls or 'spellcasting'} class to cast it with")
    name, lvl = data.get("name", slug), int(data.get("level", 0))
    prepares = limits.get(cls, {}).get("kind") == "prepared" and sp.source == "class"
    if grows is not None and grows not in SR.rules(slug, data).get("grows", ()):
        raise CastError(f"{grows!r} isn't damage that grows with {name}'s slot by choice")
    update: dict = {}
    if ritual:
        if not data.get("ritual"):
            raise CastError(f"{name} isn't a ritual")
        if own or cls not in RITUAL_CASTERS:
            raise CastError(f"a {cls or sp.source} spell can't be cast as a ritual here")
        if prepares and cls != "wizard" and not sp.prepared:
            raise CastError(f"{name} has to be prepared to cast it as a ritual")
        slot_text, cast_level = "as a ritual", lvl
    elif lvl == 0:
        slot_text, cast_level = "cantrip", 0
    elif own and not pact and level is None:          # the trait's or item's own use, no slot
        slot_text, cast_level = sp.source, lvl
    else:
        if prepares and not sp.prepared:
            raise CastError(f"{name} isn't prepared")
        if pact:
            p = derived["pact"]
            if not p["slots"]:
                raise CastError(f"{sheet.name} has no pact slots")
            if p["level"] < lvl:
                raise CastError(f"{name} is level {lvl}; pact slots are level {p['level']}")
            if sheet.pact_used >= p["slots"]:
                raise CastError(f"{sheet.name} has no pact slot left")
            update["pact_used"] = sheet.pact_used + 1
            slot_text, cast_level = f"pact {p['level']}", p["level"]
        else:
            if type(level) is not int:
                raise CastError("pick a slot level")
            if level < lvl:
                raise CastError(f"{name} needs a slot of level {lvl} or higher")
            slots = derived["slots"]
            used = list(sheet.slots_used) + [0] * max(0, len(slots) - len(sheet.slots_used))
            if level > len(slots) or slots[level - 1] - used[level - 1] <= 0:
                raise CastError(f"{sheet.name} has no level {level} slot left")
            used[level - 1] += 1
            update["slots_used"] = used[:len(slots)]
            slot_text, cast_level = level, level
    if targets:
        check_targets(name, slug, data, cast_level, derived["level"], targets)
    stopped = None
    if data.get("concentration"):
        stopped = sheet.concentration if sheet.concentration and sheet.concentration != name else None
        update["concentration"] = name
    if slug == "mage-armor" and on_self and not targets and not sheet.armor:       # (T7.4)
        update["mage_armor"] = True
    after = Sheet.model_validate({**sheet.model_dump(), **update})

    sc = stats(entry, derived)
    mod = sc["mod"]
    rule = SR.rules(slug, data)                                # what the cast does now (review R2-R5)
    now = rule["now"]
    dc_type = rule["save"] or ((data.get("dc") or {}).get("dc_type") or {}).get("index")
    dc = rule.get("dc") or sc["save_dc"]
    # every type of damage it deals, each with its own dice (review R18); most spells have one
    parts = [(e, kind) for raw, kind in (SR.parts(slug, data, cast_level, derived["level"], grows=grows)
                                         if now not in ("none", "save") else []) if (e := _dice(raw, mod))]
    expr = parts[0][0] if parts else None
    where = "cantrip" if slot_text == "cantrip" else "as a ritual" if ritual else \
        f"pact slot, level {cast_level}" if pact else sp.source if slot_text == sp.source else f"level {cast_level} slot"
    label = f"{sheet.name} casts {name} ({where})"
    spell_info = {"slug": slug, "name": name, "slot": slot_text, "concentration": bool(data.get("concentration"))}
    lat = SR.later(slug, data, cast_level, derived["level"])
    if lat:
        for part in [lat, *lat.get("also", [])]:
            part["expr"] = _dice(part["expr"], mod) or part["expr"]
            if part.get("save"):
                part.setdefault("dc", sc["save_dc"])
            if part.pop("attack", None):
                part["to_hit"] = sc["attack"]
        spell_info["later"] = lat
    extra = {"spell": spell_info, **({"dc": dc, "dc_type": dc_type} if dc_type else {})}
    aimed = lambda card, t: {**card, "target": t} if t is not None else card
    # one amount for everyone it reaches at once (review R15): the table rolls the first and the rest share it, part
    # by part for damage of several types
    each = lambda cards: [{"expr": e, "label": f"{label}, {card['type']}" if len(cards) > 1 and card.get("type") else label,
                           "card": aimed(card, t), "extra": extra, "d20": False,
                           "share": f"part {i}" if len(targets) > 1 else None}
                          for t in (targets or [None]) for i, (e, card) in enumerate(cards)]
    typed = lambda kind: {**({"type": kind} if kind else {}), "magical": True}
    burns = [(e, {"kind": "damage", **typed(kind)}) for e, kind in parts]
    damage = burns[0][1] if burns else None
    save, rolls = None, []
    if now == "attack":
        # spells of several attacks (review S2): one card per beam or ray; the SRD data has no count for them
        many = MULTI_ATTACK.get(slug)
        hits = [{"expr": e, "type": kind, "magical": True} for e, kind in parts if kind]
        count = many(cast_level, derived["level"]) if many else len(targets) or 1
        for i in range(count):
            text = f"{label}, {MULTI_NOUN[slug]} {i + 1} of {count}" if many and count > 1 else label
            rolls.append({"expr": f"d20{'+' if sc['attack'] >= 0 else ''}{sc['attack']}", "label": text,
                          "card": aimed({"kind": "attack", **({"damage": hits} if hits else {})},
                                        targets[i % len(targets)] if targets else None),
                          "extra": extra, "d20": True})
    elif slug in DARTS:
        darts = DARTS[slug](cast_level)
        if targets:
            die, plus = DART_DAMAGE[slug]
            for t, n in _spread(targets, darts):
                rolls.append({"expr": f"{n}d{die}+{n * plus}", "label": f"{label}, {n} dart{'s' if n != 1 else ''}",
                              "card": aimed(damage, t), "extra": {**extra, "darts": n}, "d20": False})
        else:
            rolls.append({"expr": expr, "label": f"{label}, {darts} darts", "card": damage,
                          "extra": {**extra, "darts": darts}, "d20": False})
    elif expr and now in ("damage", "apart"):
        rolls = each(burns)                      # damage no save changes (Heat Metal): a card each, to apply
    elif expr and now == "heal":
        rolls = each([(expr, {"kind": "spell"})])
    elif expr and now in ("pool", "temp"):       # hit points to affect, share out or gain: a number, not damage
        what = "temporary hit points" if now == "temp" else "hit points in all"
        rolls.append({"expr": expr, "label": f"{label}, {what}", "card": {"kind": "spell"}, "extra": extra, "d20": False})
    elif expr and not targets:                   # a save spell at no one: its damage, for the table to use
        rolls = each(burns)
    if targets and rule["save"]:
        # a save spell at tokens (T6.70): a group save, with the damage it bears rolled once
        hurts = [{"dice": e, **typed(kind)} for e, kind in parts] if now in ("half", "negates") else []
        save = {"ability": rule["save"], "dc": sc["save_dc"], "label": f"{sheet.name}: {name}", "half": now == "half",
                "damage": hurts if len(hurts) > 1 else hurts[0] if hurts else None}
    words = [label]
    if dc_type:
        words.append(f"DC {dc} {ABBR.get(dc_type, dc_type.upper())} save")
    if data.get("concentration"):
        words.append("concentrating")
    if lat:
        words.append("damage later")             # the line's spell.later says what and when (T6.72)
    text = words[0] + (": " + ", ".join(words[1:]) if len(words) > 1 else "")
    return after, rolls, text, stopped, {"save": save, "spell": spell_info}


def target_counts(slug: str, data: dict, char_level: int, top: int) -> dict[str, int]:
    """Targets by the slot level a spell can be cast at, up to `top` (T6.70): {"0": n} for a cantrip."""
    lvl = int((data or {}).get("level", 0))
    if lvl == 0:
        return {"0": SR.target_count(slug, data, 0, char_level)}
    return {str(k): SR.target_count(slug, data, k, char_level) for k in range(lvl, max(lvl, top) + 1)}


# --- conditions on rolls (T6.20) ----------------------------------------------------------------------------
def _mode(dis: list[str], adv: list[str]) -> dict:
    if dis and adv:
        return {"mode": None, "why": f"{' and '.join(adv + dis)} cancel"}
    if dis:
        return {"mode": "dis", "why": ", ".join(dis)}
    if adv:
        return {"mode": "adv", "why": ", ".join(adv)}
    return {"mode": None, "why": ""}


def roll_modes(conditions: list[str], exhaustion: int = 0, initiative_adv: list[str] = ()) -> dict:
    """The roll mode a character's own conditions put on its attacks, ability checks and each save, with
    the words for the button. Initiative is a Dexterity check, with advantage from the features named in
    `initiative_adv` (Feral Instinct, T6.61)."""
    c = set(conditions)
    ex = [f"exhaustion {exhaustion}"]
    attack_dis = [x for x in ("blinded", "frightened", "poisoned", "prone", "restrained") if x in c]
    attack_dis += ex if exhaustion >= 3 else []
    check_dis = [x for x in ("frightened", "poisoned") if x in c] + (ex if exhaustion >= 1 else [])
    fails = [x for x in ("paralyzed", "petrified", "stunned", "unconscious") if x in c]
    saves = {}
    for a in R.ABILITIES:
        if a in ("str", "dex") and fails:
            saves[a] = {"mode": None, "why": fails[0], "auto": "fail"}     # SRD conditions (review S5)
            continue
        dis = (["restrained"] if a == "dex" and "restrained" in c else []) + (ex if exhaustion >= 3 else [])
        saves[a] = _mode(dis, [])
    return {"attack": _mode(attack_dis, ["invisible"] if "invisible" in c else []), "check": _mode(check_dis, []),
            "initiative": _mode(check_dis, list(initiative_adv)), "saves": saves}


# --- features and equipment (T6.19) -------------------------------------------------------------------------
def features(sheet_classes, info: dict, look=None) -> list[dict]:
    """Class and subclass features up to each class's level, from the SRD or a pack through the same rules
    (rules5e.classes, T6.21), in level order. Ability score improvements are left out: they're choices, shown
    at level-up."""
    from dmsuite.rules5e import classes as C
    out = []
    for c in sheet_classes:
        cname = info.get(c.cls, {}).get("name") or c.cls.title()
        sub = C.subclass_rules(c.subclass, look) if c.subclass else {}
        keys = [(C.class_rules(c.cls, look).get("features", []), cname)] + \
            ([(sub.get("features", []), sub.get("name") or c.subclass)] if c.subclass else [])
        for rows, source in keys:
            for f in rows:
                if f["level"] <= c.level and "ability-score-improvement" not in f["slug"]:
                    out.append({"slug": f["slug"], "name": f["name"], "desc": f["desc"], "level": f["level"],
                                "cls": c.cls, "source": source})
    out.sort(key=lambda f: (f["level"], f["cls"]))
    return out


def _signed(dice: str, m: int) -> str:
    return dice + (f"+{m}" if m > 0 else f"{m}" if m < 0 else "")


def martial_arts_die(monk_level: int) -> str | None:
    """The Martial Arts die at a monk level, from the SRD class data (d4, d6 at 5, d8 at 11, d10 at 17)."""
    ma = _spec("monk", monk_level, "martial_arts", None) if monk_level else None
    return f"{ma['dice_count']}d{ma['dice_value']}" if ma else None


def unarmed(abilities: dict, pb: int, monk_level: int = 0) -> dict:
    """The unarmed strike everyone has: Str to hit with proficiency, 1 + Str bludgeoning (0 or less with a
    low Str, as written). A monk uses the higher of Str and Dex and the Martial Arts die (review S3)."""
    die = martial_arts_die(monk_level)
    ability = "dex" if die and R.ability_mod(abilities["dex"]) > R.ability_mod(abilities["str"]) else "str"
    m = R.ability_mod(abilities[ability])
    damage = _signed(die, m) if die else str(max(0, 1 + m))
    return {"name": "Unarmed strike", "to_hit": m + pb, "damage": damage, "damage_type": "bludgeoning",
            "ability": ability, "slug": "unarmed-strike", "magical": False}


def monk_weapon(data: dict) -> bool:
    """Shortswords and simple melee weapons without the two-handed or heavy property (SRD Monk)."""
    props = {(p.get("index") if isinstance(p, dict) else str(p)) for p in data.get("properties", [])}
    return data.get("index") == "shortsword" or (data.get("category_range") == "Simple Melee"
                                                 and not props & {"two-handed", "heavy"})


def martial_attack(attack: dict, abilities: dict, pb: int, proficient: bool, magic: int, data: dict,
                   monk_level: int) -> dict:
    """A monk weapon in a monk's hands: the higher of Str and Dex, and the Martial Arts die when it's bigger."""
    die = martial_arts_die(monk_level)
    if not die or not monk_weapon(data):
        return attack
    ability = "dex" if R.ability_mod(abilities["dex"]) > R.ability_mod(abilities["str"]) else "str"
    m = R.ability_mod(abilities[ability])
    own = data["damage"]["damage_dice"]
    size = lambda d: int(d.split("d")[1]) if "d" in d else 0
    dice = die if size(die) > size(own) else own
    return {**attack, "to_hit": m + (pb if proficient else 0) + magic, "damage": _signed(dice, m + magic),
            "ability": ability}


def _props(data: dict) -> set:
    return {(p.get("index") if isinstance(p, dict) else str(p)) for p in (data or {}).get("properties", [])}


def reroll(expr: str, below: int) -> str:
    """Damage dice that reroll once under `below` (Great Weapon Fighting's 1s and 2s: 'r2' on each die term)."""
    return re.sub(r"(\d*d\d+)(?!\d|r)", lambda m: f"{m.group(1)}r{below - 1}", expr) if below > 1 else expr


def _plus(expr: str, n: int) -> str:
    """'1d8+3' with 2 more: '1d8+5'."""
    m = re.fullmatch(r"(.*?d\d+(?:r\d+)?)([+-]\d+)?", expr)
    if not m:
        return expr
    return _signed(m.group(1), int(m.group(2) or 0) + n)


def styled_attack(attack: dict, data: dict, style: dict, abilities: dict, magic: int = 0) -> dict:
    """A weapon's attack row with the picked styles (T6.73): Dueling's bonus on a one-handed melee weapon, Great
    Weapon Fighting's rerolls on a two-handed one, and a light melee weapon's off-hand damage, which takes the
    ability modifier only with Two-Weapon Fighting (or when it's a penalty). Each says so in `notes`."""
    props, melee = _props(data), (data or {}).get("weapon_range") == "Melee"
    if not melee or not data.get("damage"):
        return attack
    out, notes = dict(attack), list(attack.get("notes") or [])
    if style.get("one_hand_damage") and "two-handed" not in props:
        out["damage"] = _plus(out["damage"], style["one_hand_damage"])
        notes.append(f"Dueling +{style['one_hand_damage']} with no other weapon in hand")
    if style.get("reroll_below") and "two-handed" in props:
        out["damage"] = reroll(out["damage"], style["reroll_below"])
        notes.append("Great Weapon Fighting: 1s and 2s rerolled once")
    if "light" in props:
        m = R.ability_mod(abilities[attack.get("ability") or "str"])
        out["offhand"] = _signed(data["damage"]["damage_dice"], (m if style.get("offhand_mod") or m < 0 else 0) + magic)
        if style.get("offhand_mod"):
            notes.append("Two-Weapon Fighting: off-hand damage adds the modifier")
    if notes:
        out["notes"] = notes
    return out


def versatile(abilities: dict, data: dict, magic: int = 0, monk_level: int = 0) -> str | None:
    two = (data or {}).get("two_handed_damage") or {}
    if not two.get("damage_dice"):
        return None
    props = {(p.get("index") if isinstance(p, dict) else str(p)) for p in data.get("properties", [])}
    either = "finesse" in props or (monk_level and monk_weapon(data))
    ability = "str" if not either or R.ability_mod(abilities["str"]) >= R.ability_mod(abilities["dex"]) else "dex"
    dmg = R.ability_mod(abilities[ability]) + magic
    return two["damage_dice"] + (f"+{dmg}" if dmg > 0 else f"{dmg}" if dmg < 0 else "")


def carried(sheet, look, strength: int | None = None) -> dict:
    """Pounds carried (the inventory, worn armour, a shield and the weapons) against Str × 15."""
    def weight(slug):
        return float((look.get("equipment", slug) or {}).get("weight") or 0)
    total = sum(it.qty * it.weight for it in sheet.inventory)
    total += weight(sheet.armor) if sheet.armor else 0
    total += weight("shield") if sheet.shield else 0
    total += sum(weight(w.slug) for w in sheet.weapons)
    total = round(total, 2)
    return {"weight": int(total) if total == int(total) else total, "capacity": (strength or sheet.abilities["str"]) * 15}
