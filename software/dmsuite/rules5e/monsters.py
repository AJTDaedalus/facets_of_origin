"""Monsters in combat (TASKS T6.26-T6.28): what a stat block offers at the table, read from its data.

The data is the SRD shape (P6-D2): `special_abilities`, `actions`, `reactions` and `legendary_actions` are lists
of {name, desc, ...}. From them come recharge ranges, per-day uses, legendary action costs and the round's pool,
Legendary Resistance, the save an action calls for (ability, DC, damage, half on a success, a condition named
in its text), multiattack as a list of attacks, and spellcasting lists. Private packs may add what the SRD
lacks: `lair_actions`, `legendary_actions_per_round`, `magical_attacks`, or a legendary action's `cost`.

A token's state is a small dict: {"spent": [recharge actions used], "used": {name: uses today},
"slots": {level: spell slots used} (T6.63),
"legendary": legendary actions used this round, "lair": {"n": the lair action used, "round": when},
"lair_was": the lair pick before it, for an undo}. `use`, `undo` and `turn_start` return a new one.
"""
import re

from dmsuite.rules5e.core import CONDITIONS, condition_effects
from dmsuite.rules5e.damage import TYPES

SECTIONS = (("special_abilities", "trait"), ("actions", "action"), ("reactions", "reaction"),
            ("legendary_actions", "legendary"))
ABILITIES = ("str", "dex", "con", "int", "wis", "cha")
_RECHARGE = re.compile(r"\(recharge (\d)(?:\s*[-–]\s*6)?\)", re.I)
_PER_DAY = re.compile(r"\((\d+)/day(?: each)?\)", re.I)
_COST = re.compile(r"\(costs? (\d) actions?\)", re.I)
_REST = re.compile(r"\(recharges? after a (short or long|long) rest\)", re.I)
_AUTO_FAIL = ("paralyzed", "petrified", "stunned", "unconscious")
# conditions a save's text can name; exhaustion is a level, not something a failed save hands out here
_SAVE_CONDITIONS = tuple(c for c in CONDITIONS if c != "exhaustion")


class Refused(ValueError):
    """A use the stat block or the token's state doesn't allow, with the reason in words."""


class Unknown(Refused):
    """An action the stat block doesn't have."""


def _int(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def recharge(a: dict) -> int | None:
    """The lowest d6 face that recharges an action (5 for "Recharge 5-6"), or None."""
    u = a.get("usage") or {}
    if isinstance(u, dict) and str(u.get("type", "")).startswith("recharge on roll"):
        v = _int(u.get("min_value"))
        return v if v is not None and 1 <= v <= 6 else None
    m = _RECHARGE.search(str(a.get("name", "")))
    return int(m.group(1)) if m and 1 <= int(m.group(1)) <= 6 else None


def per_day(a: dict) -> int | None:
    """Uses a day (or between rests, which counts as one), or None for an action without a count."""
    u = a.get("usage") or {}
    if isinstance(u, dict):
        if u.get("type") == "per day":
            v = _int(u.get("times"))
            return v if v and v > 0 else None
        if u.get("type") == "recharge after rest":
            return 1
    if _REST.search(str(a.get("name", ""))):
        return 1
    m = _PER_DAY.search(str(a.get("name", "")))
    return int(m.group(1)) if m and int(m.group(1)) > 0 else None


def rest_of(a: dict) -> str | None:
    """The rest that gives an action back (T6.62): "short" for "Recharges after a Short or Long Rest" (the
    SRD's `usage.rest_types`, or a pack's name), "long" for a long rest only, None for anything else."""
    u = a.get("usage") or {}
    if isinstance(u, dict) and u.get("type") == "recharge after rest":
        kinds = u.get("rest_types")
        return "short" if not isinstance(kinds, list) or "short" in kinds else "long"
    m = _REST.search(str(a.get("name", "")))
    if m:
        return "long" if m.group(1).lower() == "long" else "short"
    return None


def legendary_cost(a: dict) -> int:
    v = _int(a.get("cost"))
    if v and v > 0:
        return v
    m = _COST.search(str(a.get("name", "")))
    return int(m.group(1)) if m else 1


def legendary_pool(data: dict) -> int:
    """Legendary actions a round: the pack's number, or the usual three when the block has any."""
    if not (data or {}).get("legendary_actions"):
        return 0
    v = _int(data.get("legendary_actions_per_round"))
    return v if v and v > 0 else 3


def _resistance(data: dict) -> tuple[str, int] | None:
    for a in (data or {}).get("special_abilities") or []:
        if isinstance(a, dict) and str(a.get("name", "")).lower().startswith("legendary resistance"):
            n = per_day(a)
            if n:
                return a["name"], n
    return None


def legendary_resistance(data: dict) -> int:
    got = _resistance(data)
    return got[1] if got else 0


_NEGATION = re.compile(r"\b(?:isn't|is not|not|unless|can't|cannot|aren't|wasn't|never|immune to)\b")
_IMPOSE = re.compile(r"\b(?:be|become|becomes|becoming|is|are|knocked)\b")


def condition_in(desc: str) -> str | None:
    """The condition a failed save imposes, read from the action's text after its saving throw: a mention
    with "isn't", "not", "unless" or "can't" just before it ("unless the pit fiend is incapacitated") is
    skipped, one after "be", "become" or "is" ("or be knocked prone") wins over a bare mention, and a
    sentence about failing by 5 or more comes last. A prefill: the GM can change it."""
    text = str(desc or "").lower()
    at = text.find("saving throw")
    text = text[at:] if at >= 0 else text
    found = []
    for c in _SAVE_CONDITIONS:
        for m in re.finditer(rf"\b{c}\b", text):
            before = " ".join(text[:m.start()].split()[-5:])
            if _NEGATION.search(before):
                continue
            start = max(text.rfind(".", 0, m.start()), text.rfind("\n", 0, m.start())) + 1
            extra = bool(re.search(r"\bfails? by \d+ or more\b", text[start:m.start()]))
            imposed = bool(_IMPOSE.search(" ".join(text[:m.start()].split()[-3:])))
            found.append((extra, not imposed, m.start(), c))
    return min(found)[3] if found else None


def _damage(a: dict) -> list[dict]:
    out = []
    for d in a.get("damage") or []:
        if not isinstance(d, dict) or not isinstance(d.get("damage_dice"), str):
            continue
        t = (d.get("damage_type") or {}).get("index") if isinstance(d.get("damage_type"), dict) else d.get("damage_type")
        out.append({"expr": d["damage_dice"], **({"type": t} if t in TYPES else {})})
    return out


def save_of(a: dict) -> dict | None:
    """The group save an action calls for, filled from its data: ability, DC, damage dice and type, half on a
    success (from the data or its text, since the SRD's success_type isn't always right), and a condition."""
    dc = a.get("dc")
    if not isinstance(dc, dict):
        return None
    kind = dc.get("dc_type")
    ability = (kind.get("index") if isinstance(kind, dict) else kind) or dc.get("ability")
    value = _int(dc.get("dc_value")) or _int(dc.get("value"))
    if ability not in ABILITIES or not value or not 1 <= value <= 40:
        return None
    dmg = _damage(a)
    desc = str(a.get("desc", ""))
    half = dc.get("success_type") == "half" or bool(re.search(r"half as much damage", desc, re.I))
    # the other types a save's damage has (a solar's Searing Burst), unless an attack roll deals them (review R18)
    more = [{"dice": x["expr"], "type": x.get("type")} for x in dmg[1:4]] if _int(a.get("attack_bonus")) is None else []
    return {"ability": ability, "dc": value, "dice": dmg[0]["expr"] if dmg else None,
            "type": dmg[0].get("type") if dmg else None, "half": half, "condition": condition_in(desc),
            **({"more": more} if more else {})}


def multiattack(data: dict) -> list[str]:
    """A fixed multiattack as the attacks it makes, in order (abilities like a frightful presence are left to
    the GM). A count that isn't a number counts once."""
    acts = [a for a in (data or {}).get("actions") or [] if isinstance(a, dict)]
    attacks = {a.get("name") for a in acts if _int(a.get("attack_bonus")) is not None}
    for a in acts:
        if a.get("name") == "Multiattack" and isinstance(a.get("actions"), list):
            out = []
            for sub in a["actions"]:
                name = (sub or {}).get("action_name")
                if name in attacks:
                    n = str(sub.get("count", "1"))
                    out += [name] * (int(n) if n.isdecimal() and 0 < int(n) <= 10 else 1)
            return out
    return []


def magical(data: dict) -> bool:
    """Whether the monster's weapon attacks count as magical, for resistances when they hit."""
    if (data or {}).get("magical_attacks") is True:
        return True
    return any(isinstance(a, dict) and (a.get("name") == "Magic Weapons" or
                                        re.search(r"weapon attacks are magical", str(a.get("desc", "")), re.I))
               for a in (data or {}).get("special_abilities") or [])


def _slug(spell: dict) -> str:
    url = str(spell.get("url") or "")
    if url.strip("/"):
        return url.rstrip("/").rsplit("/", 1)[-1]
    return re.sub(r"[^a-z0-9]+", "-", str(spell.get("name", "")).lower()).strip("-")


def _lair(data: dict) -> list[dict]:
    raw = (data or {}).get("lair_actions")
    if isinstance(raw, str):
        raw = [raw]
    out = []
    for x in raw if isinstance(raw, list) else []:
        if isinstance(x, str) and x.strip():
            out.append({"name": "", "desc": x.strip()})
        elif isinstance(x, dict) and (x.get("desc") or x.get("name")):
            out.append({"name": str(x.get("name") or ""), "desc": str(x.get("desc") or "")})
    return out


def features(data: dict) -> dict:
    """What the table can do with a stat block, keyed by action name (legendary actions as
    "legendary:<name>", spells as "spell:<name>")."""
    data = data or {}
    actions: dict[str, dict] = {}
    for key, section in SECTIONS:
        for a in data.get(key) or []:
            # a legendary action has its own key, so one named like an action (a unicorn's Hooves) keeps its cost
            key = f"legendary:{a.get('name')}" if section == "legendary" else a.get("name")
            if not isinstance(a, dict) or not a.get("name") or key in actions:
                continue
            actions[key] = {
                "section": section, "recharge": recharge(a), "uses": per_day(a),
                "cost": legendary_cost(a) if section == "legendary" else None, "rest": rest_of(a),
                "save": save_of(a), "attack": _int(a.get("attack_bonus")), "damage": _damage(a)}
    spells, slots = {}, slots_of(data)
    for a in data.get("special_abilities") or []:
        sc = ((a or {}).get("spellcasting") or {}) if isinstance(a, dict) else {}
        slotted = bool(_slots(sc))
        for sp in sc.get("spells") or [] if isinstance(sc, dict) else []:
            if isinstance(sp, dict) and sp.get("name") and f"spell:{sp['name']}" not in spells:
                u = sp.get("usage") or {}
                times = _int(u.get("times")) if isinstance(u, dict) and u.get("type") == "per day" else None
                level = _int(sp.get("level"))
                # a spell from a trait with slots, of 1st level or higher, and no count of its own (T6.63)
                slot = slotted and not times and not (isinstance(u, dict) and u.get("type")) and bool(level)
                spells[f"spell:{sp['name']}"] = {"name": sp["name"], "slug": _slug(sp), "uses": times or None,
                                                 **({"level": level, "slot": slot} if slotted else {})}
    lr = _resistance(data)
    return {"actions": actions, "spells": spells, "slots": slots, "legendary": legendary_pool(data),
            "resistance": lr[1] if lr else 0, "resistance_key": lr[0] if lr else None,
            "multiattack": multiattack(data), "magical": magical(data), "lair": _lair(data)}


def _slots(sc) -> dict[str, int]:
    raw = sc.get("slots") if isinstance(sc, dict) else None
    out = {}
    for k, v in (raw or {}).items() if isinstance(raw, dict) else []:
        if str(k).isdecimal() and 1 <= int(k) <= 9 and _int(v) and 0 < v <= 9:
            out[str(int(k))] = v
    return out


def slots_of(data: dict) -> dict[str, int]:
    """Spell slots by level ("1": 4, ...) from the spellcasting traits that have them (the SRD shape, T6.63)."""
    out: dict[str, int] = {}
    for a in (data or {}).get("special_abilities") or []:
        if isinstance(a, dict):
            for k, v in _slots(a.get("spellcasting")).items():
                out[k] = out.get(k, 0) + v
    return dict(sorted(out.items(), key=lambda kv: int(kv[0])))


def ordinal(n: int) -> str:
    return f"{n}{'st' if n == 1 else 'nd' if n == 2 else 'rd' if n == 3 else 'th'}"


def immune_to(data: dict, condition: str) -> bool:
    raw = (data or {}).get("condition_immunities") or []
    if isinstance(raw, str):
        raw = re.split(r"[,;]", raw)
    names = {(x.get("index") or x.get("name") or "").lower() if isinstance(x, dict) else str(x).strip().lower()
             for x in raw}
    return condition in names


def save_mode(conditions: list[str], ability: str, advantage: bool = False,
              exhaustion: int = 0) -> tuple[str, str | None]:
    """A monster's roll mode for a save, from its conditions, its exhaustion level (3 or more gives
    disadvantage) and the GM's advantage tick, and the condition that makes it fail on its own (Str and Dex
    saves while paralyzed, petrified, stunned or unconscious)."""
    known = [c for c in conditions if c in CONDITIONS]
    eff = condition_effects(known, exhaustion)
    if ability in eff["auto_fail_saves"]:
        return "normal", next(c for c in known if c in _AUTO_FAIL)
    dis = "all" in eff["save_disadvantage"] or ability in eff["save_disadvantage"]
    if dis and advantage:
        return "normal", None
    return ("disadvantage" if dis else "advantage" if advantage else "normal"), None


# --- a token's state ---------------------------------------------------------------------------------------
def _copy(st: dict | None) -> dict:
    st = st or {}
    out = {}
    if st.get("spent"):
        out["spent"] = list(st["spent"])
    if st.get("used"):
        out["used"] = dict(st["used"])
    if st.get("legendary"):
        out["legendary"] = int(st["legendary"])
    slots = {k: int(v) for k, v in (st.get("slots") or {}).items() if int(v) > 0} if isinstance(st.get("slots"), dict) else {}
    if slots:
        out["slots"] = slots
    if st.get("exhaustion"):
        out["exhaustion"] = int(st["exhaustion"])
    if isinstance(st.get("lair"), dict):
        out["lair"] = dict(st["lair"])
    if isinstance(st.get("lair_was"), dict):
        out["lair_was"] = dict(st["lair_was"])
    return out


def _name(key: str) -> str:
    return key.removeprefix("spell:").removeprefix("legendary:")


def end_of_combat(st: dict | None) -> dict:
    """The fight is over: spent recharge actions are ready and the legendary pool is full. Uses today stay."""
    out = _copy(st)
    out.pop("spent", None)
    out.pop("legendary", None)
    return forget_lair(out)


def forget_lair(st: dict | None) -> dict:
    """A new fight (review H1): no lair action used yet."""
    out = _copy(st)
    out.pop("lair", None)
    out.pop("lair_was", None)
    return out


def short_rest(st: dict | None, f: dict) -> dict:
    """A short rest (T6.62, SRD 5.1 "Recharge X-Y" and "Recharge after a Short or Long Rest"): spent recharge
    actions are ready, uses that come back on a short rest are back, and the legendary pool is full. Uses a
    day, spell slots (2014 rules: a long rest) and exhaustion stay. So does this round's lair action: one
    creature can be rested while the others fight on, and a fight's end clears it anyway (review Q6)."""
    out = _copy(st)
    out.pop("spent", None)
    out.pop("legendary", None)
    used = {n: k for n, k in out.get("used", {}).items() if (f["actions"].get(n) or {}).get("rest") != "short"}
    out.pop("used", None)
    if any(used.values()):
        out["used"] = used
    return _copy(out)


def long_rest(st: dict | None) -> dict:
    """A long rest: everything back (uses a day, legendary resistance and spell slots too), and one level of
    exhaustion off."""
    level = max(0, int((st or {}).get("exhaustion") or 0) - 1)
    return {"exhaustion": level} if level else {}


def reset(st: dict | None) -> dict:
    """The GM's reset (a new day): every use back. Exhaustion stays; a long rest takes it off a level at a time."""
    level = int((st or {}).get("exhaustion") or 0)
    return {"exhaustion": level} if level else {}


def find(f: dict, key: str) -> dict:
    """An action, spell ("spell:<name>") or legendary action ("legendary:<name>") of a stat block's features."""
    got = f["spells"].get(key) if key.startswith("spell:") else f["actions"].get(key)
    if got is None:
        raise Unknown(f"there's no {_name(key)} on this stat block")
    return got


def _slot_level(f: dict, key: str, slot: int | None) -> tuple[int, str | None]:
    """The slot level a use spends: "slot:<n>" itself, or a slotted spell at its level or the `slot` picked to
    upcast it. Returns the level and the spell's name (None for a bare slot). Raises Refused or Unknown."""
    if key.startswith("slot:"):
        n = key.removeprefix("slot:")
        if not n.isdecimal() or n.lstrip("0") not in f.get("slots", {}):
            raise Unknown(f"there's no {ordinal(int(n)) if n.isdecimal() and int(n) else n}-level slot on this stat block")
        return int(n), None
    sp = find(f, key)
    name = _name(key)
    if not sp.get("level"):
        raise Refused(f"{name} is a cantrip; it needs no slot")
    level = sp["level"] if slot is None else slot
    if level < sp["level"]:
        raise Refused(f"{name} is a {ordinal(sp['level'])}-level spell; a {ordinal(level)}-level slot can't cast it")
    if str(level) not in f.get("slots", {}):
        raise Refused(f"this stat block has no {ordinal(level)}-level slots")
    return level, name


def slotted(f: dict, key: str) -> bool:
    """Whether a use goes through a spell slot: a bare "slot:<n>", or a spell cast from a slot."""
    if key.startswith("slot:"):
        return True
    return key.startswith("spell:") and bool((f["spells"].get(key) or {}).get("slot"))


def use(st: dict | None, f: dict, key: str, slot: int | None = None) -> dict:
    """Spend an action: a recharge action is marked spent, a counted one uses one, a legendary action spends
    its cost from the round's pool, a slotted spell (or "slot:<n>") spends a slot of its level or of `slot`.
    Raises Refused when it can't be used."""
    if key.startswith("spell:") and (f["spells"].get(key) or {}).get("level") == 0 and f.get("slots"):
        raise Refused(f"{_name(key)} is a cantrip; it needs no slot")
    if slotted(f, key):
        level, _ = _slot_level(f, key, slot)
        out = _copy(st)
        have, used = f["slots"][str(level)], out.get("slots", {}).get(str(level), 0)
        if used >= have:
            raise Refused(f"no {ordinal(level)}-level slots left ({used} of {have} used)")
        out["slots"] = {**out.get("slots", {}), str(level): used + 1}
        return out
    a, out = find(f, key), _copy(st)
    name = _name(key)
    if a.get("section") == "legendary":
        left = f["legendary"] - out.get("legendary", 0)
        if a["cost"] > left:
            raise Refused(f"{name} costs {a['cost']} legendary actions and {left} {'is' if left == 1 else 'are'} left this round")
        out["legendary"] = out.get("legendary", 0) + a["cost"]
    elif a.get("recharge"):
        if name in out.get("spent", []):
            raise Refused(f"{name} is spent; it recharges on a {a['recharge']}{'' if a['recharge'] == 6 else '–6'} "
                          "at the start of the monster's turn")
        out["spent"] = [*out.get("spent", []), name]
    elif a.get("uses"):
        used = out.get("used", {}).get(name, 0)
        if used >= a["uses"]:
            raise Refused(f"{name} has no uses left today")
        out["used"] = {**out.get("used", {}), name: used + 1}
    else:
        raise Refused(f"{name} has no uses to count")
    return out


def undo(st: dict | None, f: dict, key: str, slot: int | None = None) -> dict:
    """Give a use back: a spent action is ready again, a counted one has one more, a legendary action's cost
    returns to the pool, a slot comes back."""
    if slotted(f, key):
        level, _ = _slot_level(f, key, slot)
        out = _copy(st)
        out["slots"] = {**out.get("slots", {}), str(level): max(0, out.get("slots", {}).get(str(level), 0) - 1)}
        return _copy(out)
    a, out = find(f, key), _copy(st)
    name = _name(key)
    if a.get("section") == "legendary":
        out["legendary"] = max(0, out.get("legendary", 0) - a["cost"])
    elif a.get("recharge"):
        out["spent"] = [x for x in out.get("spent", []) if x != name]
    elif a.get("uses"):
        out["used"] = {**out.get("used", {}), name: max(0, out.get("used", {}).get(name, 0) - 1)}
    return _copy(out)


def turn_start(st: dict | None, f: dict, roll_d6) -> tuple[dict, list[str]]:
    """The start of the monster's turn: each spent recharge action rolls its d6, and the legendary pool
    refills. `roll_d6(expr)` returns the face. Returns the new state and lines for the GM's log."""
    out, lines = _copy(st), []
    for name in list(out.get("spent", [])):
        need = (f["actions"].get(name) or {}).get("recharge")
        if not need:
            continue
        v = roll_d6("1d6")
        if v >= need:
            out["spent"] = [x for x in out["spent"] if x != name]
            lines.append(f"{name}: recharge roll {v}, recharged")
        else:
            lines.append(f"{name}: recharge roll {v}, still spent (needs {need}{'' if need == 6 else '–6'})")
    if out.get("legendary"):
        out.pop("legendary")
        lines.append(f"legendary actions back to {f['legendary']}")
    return _copy(out), lines


def lair_name(f: dict, n: int) -> str:
    """A lair action's name for the log: its own, or "lair action n" for one without."""
    a = f["lair"][n - 1]
    return a["name"] or f"lair action {n}"


def use_lair(st: dict | None, f: dict, n: int, rnd: int) -> dict:
    """Use lair action `n` (counted from 1) in round `rnd` (T6.45): one a round, and not the one used last round
    when there's more than one to pick from (a single block of text can't be told apart, so it isn't refused)."""
    if not 1 <= n <= len(f["lair"]):
        raise Unknown(f"there's no lair action {n} on this stat block")
    out = _copy(st)
    last = out.get("lair") or {}
    if last.get("round") == rnd:
        raise Refused("a lair action has been used this round already")
    if len(f["lair"]) > 1 and last.get("n") == n and last.get("round") == rnd - 1:
        raise Refused(f"{lair_name(f, n)} was used last round; the same lair action can't be used two rounds running")
    out.pop("lair_was", None)
    if last:
        out["lair_was"] = dict(last)              # what an undo puts back (review H5)
    out["lair"] = {"n": n, "round": rnd}
    return out


def undo_lair(st: dict | None, rnd: int) -> dict:
    """Take back the lair action used in round `rnd` (review H5): the pick before it comes back, so last round's
    rule still holds. Only this round's can be taken back."""
    out = _copy(st)
    if (out.get("lair") or {}).get("round") != rnd:
        raise Refused("no lair action has been used this round")
    was = out.pop("lair_was", None)
    out.pop("lair")
    if was:
        out["lair"] = was
    return out


# --- sneaking (T6.47) --------------------------------------------------------------------------------------
def _skill(data: dict, skill: str) -> int | None:
    for p in (data or {}).get("proficiencies") or []:
        if isinstance(p, dict) and str((p.get("proficiency") or {}).get("name", "")).lower() == f"skill: {skill}":
            return _int(p.get("value"))
    return None


def _mod(data: dict, ability: str) -> int:
    v = _int((data or {}).get(ability))
    return (v - 10) // 2 if v is not None else 0


def stealth(data: dict) -> int:
    """A monster's Stealth bonus: its Stealth skill, or its Dexterity modifier."""
    got = _skill(data, "stealth")
    return got if got is not None else _mod(data, "dexterity")


def passive_perception(data: dict) -> int:
    """A monster's passive Perception: the stat block's, or 10 plus its Perception skill or Wisdom modifier."""
    v = _int(((data or {}).get("senses") or {}).get("passive_perception")) if isinstance((data or {}).get("senses"), dict) else None
    if v is not None:
        return v
    got = _skill(data, "perception")
    return 10 + (got if got is not None else _mod(data, "wisdom"))
