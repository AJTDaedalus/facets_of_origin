"""2014-style stat blocks into the SRD monster shape (TASKS T6.33).

A block starts at a size-and-type line ("Large dragon, chaotic evil") with Armor Class close below it; its name
is the heading just above. The header (AC, hit points, speed, the six scores, saves, skills, damage and
condition lists, senses, languages, challenge) runs to the Challenge line. Then come traits, and the actions,
reactions and legendary actions under their headings, each entry a "Name. Text" paragraph. The block ends at
the next block or at a heading that isn't one of those sections.

From each entry's text come attacks (bonus, reach or range, the hit's damage dice and types), saving throws
(ability, DC, half on a success), recharge, uses a day, a rest recharge and a legendary action's cost,
multiattack where the text names its attacks, and spellcasting lists. What the text doesn't say stays text.
"""
import difflib
import itertools
import json
import re
from collections import Counter
from fractions import Fraction
from functools import lru_cache

from dmsuite.compendium.fetch_srd import DATA_DIR
from dmsuite.importer.text import NUM, SPELL_LIST_LINE, Line, Result, clean, join, loose, num, slug, squash, title
from dmsuite.rules5e.core import CONDITIONS
from dmsuite.rules5e.damage import TYPES

DN = r"[0-9lI|O](?:[0-9lI|Oo]|\s(?=\d))*"         # a number right after a letter, as in a die's "d8"
SIZES = ("Tiny", "Small", "Medium", "Large", "Huge", "Gargantuan")
ABILITY_NAMES = {"strength": "str", "dexterity": "dex", "constitution": "con", "intelligence": "int",
                 "wisdom": "wis", "charisma": "cha"}
SCORE_KEYS = ("strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma")

SIZE_LINE = re.compile(rf"^\s*({'|'.join(SIZES)})\s+(?:or\s+\w+\s+)?([A-Za-z][^,]*?)\s*,\s*(.+?)\s*$")
LABELS = (("armor_class", "Armor Class"), ("hit_points", "Hit Points"), ("speed", "Speed"),
          ("saves", "Saving Throws"), ("skills", "Skills"), ("vuln", "Damage Vulnerabilities"),
          ("res", "Damage Resistances"), ("imm", "Damage Immunities"), ("cond", "Condition Immunities"),
          ("senses", "Senses"), ("languages", "Languages"), ("challenge", "Challenge"))
SECTION_TITLES = {"actions": "actions", "reactions": "reactions", "legendaryactions": "legendary_actions",
                  "bonusactions": "bonus_actions", "mythicactions": "mythic_actions"}
SMALL_WORDS = {"of", "the", "and", "or", "in", "on", "a", "an", "to", "from", "with", "for", "at", "by", "into"}
NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "twice": 2, "thrice": 3}


@lru_cache(maxsize=None)
def _srd(name: str) -> dict:
    return {x["index"]: x for x in json.loads((DATA_DIR / f"5e-SRD-{name}.json").read_text(encoding="utf-8"))}


def _skills() -> dict:
    return {squash(s["name"]): s for s in _srd("Skills").values()}


def _equipment() -> dict:
    return {squash(e["name"]): e for e in _srd("Equipment").values()}


def _spells_by_name() -> dict:
    return {squash(s["name"]): s for s in _srd("Spells").values()}


def _ref(index: str, name: str, kind: str) -> dict:
    return {"index": index, "name": name, "url": f"/api/2014/{kind}/{index}"}


def damage_type(text: str) -> str | None:
    """The damage type a scanned phrase names ("slash in g" is slashing)."""
    s = squash(text)
    for t in TYPES:
        if s.startswith(t):
            return t
    return None


def _dice(s: str) -> str | None:
    """"2d1 0 + 8" or "l d6 - 1" as "2d10+8" / "1d6-1"."""
    t = re.sub(r"\s+", "", s).translate(str.maketrans({"l": "1", "I": "1", "|": "1", "O": "0", "o": "0",
                                                       "−": "-", "–": "-", "—": "-"}))
    m = re.fullmatch(r"(\d+)d(\d+)(?:([+-])(\d+))?", t)
    if not m:
        return None
    out = f"{int(m.group(1))}d{int(m.group(2))}"
    if m.group(3) and int(m.group(4)):
        out += f"{m.group(3)}{int(m.group(4))}"
    return out


DAMAGE = re.compile(rf"({NUM})\s*\(\s*([0-9lIO|][0-9lIO|\s]*d\s*[0-9lIO|][0-9lIO|\s]*(?:[+\-−–—]\s*[0-9lIO|\s]+)?)\)"
                    r"\s*([a-z][a-z ]{2,20}?)\s*d\s*a\s*m\s*a\s*g\s*e", re.I)
FLAT_DAMAGE = re.compile(rf"Hit\s*:\s*({NUM})\s+([a-z][a-z ]{{2,20}}?)\s*d\s*a\s*m\s*a\s*g\s*e", re.I)
ATTACK = re.compile(r"(Melee\s*or\s*Ranged|Melee|Ranged)\s*(Weapon|Spell|\S{4,8})\s*Attack\s*:", re.I)
TO_HIT = re.compile(rf"\+\s*({NUM})\s*to\s*h\s*i\s*t", re.I)
SAVE = re.compile(rf"DC\s*({NUM})\s*({'|'.join(loose(a.title()) for a in ABILITY_NAMES)})\s*s\s*a\s*v\s*i\s*n\s*g",
                  re.I)
RECHARGE = re.compile(rf"\(\s*Recharge\s*({NUM})\s*(?:[-–—]\s*6)?\s*\)", re.I)
REST = re.compile(r"\(\s*Recharges?\s*after\s*a\s*(Short\s*or\s*Long|Long|Short)\s*Rest\s*\)", re.I)
PER_DAY = re.compile(rf"\(\s*({NUM})\s*[^\w\s(]?[a-zA-Z]?\s*Day(?:\s*each)?\s*\)", re.I)


def _damages(text: str) -> list[dict]:
    out = []
    for m in DAMAGE.finditer(text):
        dice, t = _dice(m.group(2)), damage_type(m.group(3))
        if dice and t:
            out.append({"damage_type": _ref(t, t.title(), "damage-types"), "damage_dice": dice})
    return out


def _hit_damage(desc: str) -> list[dict]:
    """An attack's damage: a flat hit ("Hit: 1 piercing damage"), or every amount in its text that isn't an
    alternative to one before it ("or 5 (1d6 + 2) piercing damage at range"), the hit's first."""
    at = re.search(r"Hit\s*:", desc)
    if not at:
        # the scan lost "Hit:"; the damage follows the target
        tgt = re.search(r"(?:target|creature|targets)\s*\.", desc)
        return _all_damage(desc[tgt.end():]) if tgt else []
    flat = FLAT_DAMAGE.match(desc[at.start():])
    if flat:
        t, n = damage_type(flat.group(2)), num(flat.group(1))
        return [{"damage_type": _ref(t, t.title(), "damage-types"), "damage_dice": str(n)}] if t and n is not None else []
    return _all_damage(desc[at.end():])


def _all_damage(text: str) -> list[dict]:
    out, seen = [], set()
    for m in DAMAGE.finditer(text):
        before = text[max(0, m.start() - 12):m.start()]
        if re.search(r"\bor\s*$", before) and out:
            continue
        for d in _damages(m.group(0)):
            key = (d["damage_dice"], d["damage_type"]["index"])
            if key not in seen:
                seen.add(key)
                out.append(d)
    return out


def _usage(name: str) -> tuple[str, dict | None]:
    """An entry's name without its recharge or uses, and the SRD usage they make."""
    m = RECHARGE.search(name)
    if m and num(m.group(1)) and 1 <= num(m.group(1)) <= 6:
        return clean(name[:m.start()] + name[m.end():]), {"type": "recharge on roll", "dice": "1d6",
                                                         "min_value": num(m.group(1))}
    m = REST.search(name)
    if m:
        rests = ["short", "long"] if "short" in squash(m.group(1)) else ["long"]
        return clean(name[:m.start()] + name[m.end():]), {"type": "recharge after rest", "rest_types": rests}
    m = PER_DAY.search(name)
    if m and num(m.group(1)):
        return clean(name[:m.start()] + name[m.end():]), {"type": "per day", "times": num(m.group(1))}
    return name, None


def _ability(word: str) -> str | None:
    s = squash(word)
    for full, short in ABILITY_NAMES.items():
        if s.startswith(full[:3]):
            return short
    return None


def _dc(desc: str) -> dict | None:
    m = SAVE.search(desc)
    if not m:
        return None
    ab = _ability(m.group(2))
    value = num(m.group(1))
    if not ab or not value:
        return None
    half = bool(re.search(r"half\s*as\s*much", desc, re.I))
    return {"dc_type": _ref(ab, ab.upper(), "ability-scores"), "dc_value": value,
            "success_type": "half" if half else "none"}


def action(name: str, desc: str) -> dict:
    """One entry in the SRD shape, its numbers read from its text."""
    name, usage = _usage(clean(name))
    a: dict = {"name": name, "desc": desc}
    if usage:
        a["usage"] = usage
    atk = ATTACK.search(desc[:80])
    if atk:
        hit = TO_HIT.search(desc)
        if hit and num(hit.group(1)) is not None:
            a["attack_bonus"] = num(hit.group(1))
        dmg = _hit_damage(desc)
    else:
        dmg = _all_damage(desc)
    dc = _dc(desc)
    if dc and not (atk and "attack_bonus" in a and not re.search(r"saving\s*throw", desc[desc.find("Hit"):], re.I)):
        a["dc"] = dc
    if dmg:
        a["damage"] = dmg
    return a


# --- multiattack and spellcasting ---------------------------------------------------------------------------

def _count(word: str) -> int | None:
    w = word.lower()
    return NUMBER_WORDS.get(w) or (int(w) if w.isdigit() else None)


def _main_sentence(desc: str) -> str:
    """The multiattack's own statement: the sentences up to the one that makes the attacks, without what
    follows ("It can make one tail attack in place of...") or an alternative after "or"."""
    out = []
    for sent in re.split(r"(?<=\.)\s+", desc):
        out.append(sent)
        if re.search(r"\battacks?\b", sent, re.I):
            break
    text = " ".join(out)
    return re.split(r",?\s+or\s+(?:it\s+)?(?:makes|uses|can)\b|\)\s*or\b|;\s*or\b|"
                    r"\s+or\s+(?=(?:one|two|three|four|five|a|an|\d)\s)", text)[0]


def multiattack(desc: str, attacks: list[tuple[str, str]]) -> list[dict]:
    """The attacks a multiattack names, in order, with counts: "one with its bite and two with its claws",
    "two scimitar attacks", "makes two attacks with its longsword", "makes two melee attacks" (the first melee
    attack). `attacks` are the block's (name, melee or ranged). Alternatives after "or" and later sentences
    are left out, as the SRD records them."""
    text = _main_sentence(desc)
    found = []
    for name, _ in sorted(attacks, key=lambda a: len(a[0]), reverse=True):
        words = name.lower().split()
        stems = [name.lower()] + ([name.lower()[:-1]] if name.lower().endswith("s") else []) + \
            ([words[-1]] if len(words) > 1 else [])
        stems = [re.escape(x) for x in stems]
        for stem in stems:
            pats = (rf"\b(one|two|three|four|five|six|a|an|\d)\s+(?:attacks?\s+)?with\s+(?:its|his|her|their)\s+"
                    rf"{stem}(?:s|es)?\b",
                    rf"\b(one|two|three|four|five|six|a|an|\d)\s+{stem}(?:s|es)?\s+attacks?\b",
                    rf"\bmakes\s+(one|two|three|four|five|six|\d)\s+(?:melee\s+|ranged\s+|weapon\s+)*attacks?"
                    rf"[^.:]*?\bwith\s+(?:its|his|her|their)\s+{stem}(?:s|es)?\b",
                    rf"\b(one|two|three|four|a|an|\d)\s+to\s+{stem}\b",
                    rf"\bmakes\s+(as\s+many|\d+d\d+)\s+{stem}(?:s|es)?\s+attacks?\b")
            for p in pats:
                for m in re.finditer(p, text, re.I):
                    if any(s <= m.start() < e for s, e, _, _ in found):
                        continue
                    n = _count(m.group(1)) or (1 if re.match(r"as\s+many|\d+d\d+", m.group(1), re.I) else None)
                    if n:
                        found.append((m.start(), m.end(), name, n))
                if any(f[2] == name for f in found):
                    break
            if any(f[2] == name for f in found):
                break
    found.sort()
    if found:
        return [{"action_name": n, "count": str(c), "type": "melee"} for _, _, n, c in found]
    # "makes two melee attacks": the first attack of that kind
    m = re.search(r"makes\s+(one|two|three|four|five|six|\d)\s+(melee\s+|ranged\s+|weapon\s+)?attacks?\b", text, re.I)
    if not m or not attacks:
        return []
    kind = (m.group(2) or "").strip().lower()
    pick = [a for a, k in attacks if k == kind] if kind in ("melee", "ranged") else []
    pick = pick or [a for a, k in attacks if k == "melee"] or [a for a, _ in attacks]
    return [{"action_name": pick[0], "count": str(_count(m.group(1))), "type": kind or "melee"}]


ORDINAL = re.compile(r"(\d)\s*(?:st|nd|rd|th)\s*level\s*\(\s*(\d+|at will)\s*slots?\s*\)\s*:", re.I)


def _spell_names(text: str) -> list[str]:
    text = re.sub(r"\([^)]*\)", "", text)
    out = []
    for part in re.split(r",", text):
        s = clean(part).strip(" *.;:")
        if s and len(s) < 60:
            out.append(s)
    return out


def _spell_ref(name: str, level: int | None = None) -> dict:
    known = _spells_by_name().get(squash(name))
    if known:
        return {"name": known["name"], "level": known["level"], "url": f"/api/2014/spells/{known['index']}"}
    ref = {"name": title(name)}
    if level is not None:
        ref["level"] = level
    return ref


def spellcasting(desc: str, usage: dict | None = None) -> dict | None:
    """A spellcasting trait's numbers and lists: level, ability, DC, attack modifier, slots and spells with
    their uses a day."""
    sc: dict = {}
    m = re.search(r"(\d+)\s*(?:st|nd|rd|th)\s*-?\s*level\s*spellcaster", desc, re.I)
    if m:
        sc["level"] = int(m.group(1))
    m = re.search(r"spellcasting\s*ability\s*is\s*([A-Za-z ]{3,14})", desc, re.I)
    ab = _ability(m.group(1)) if m else None
    if ab:
        sc["ability"] = _ref(ab, ab.upper(), "ability-scores")
    m = re.search(rf"save\s*DC\s*({NUM})", desc, re.I)
    if m and num(m.group(1)):
        sc["dc"] = num(m.group(1))
    m = re.search(rf"\+\s*({NUM})\s*to\s*hit\s*with\s*spell", desc, re.I)
    if m and num(m.group(1)) is not None:
        sc["modifier"] = num(m.group(1))
    m = re.search(r"following\s+(\w+)\s+spells", desc, re.I)
    if m and m.group(1).lower() not in ("spells",):
        sc["school"] = m.group(1).lower()
    innate = bool(re.search(r"innate", desc[:200], re.I))
    no_material = bool(re.search(r"no\s*material\s*components", desc, re.I))
    sc["components_required"] = ["V", "S"] if no_material else ["V", "S", "M"]
    slots, spells = {}, []
    # lists run into the prose on some pages: put each on its own line
    listed = re.sub(rf"\s+((?:At\s*will|{NUM}\s*[/fl]\s*day(?:\s*each)?|Cantrips?\s*\(at will\)|"
                    r"\d\s*(?:st|nd|rd|th)\s*level\s*\(\d+\s*slots?\))\s*:)", r"\n\1", desc, flags=re.I)
    for line in listed.split("\n")[1:]:
        line = line.strip().lstrip("-• ")
        head, _, rest = line.partition(":")
        if not rest:
            continue
        h = head.lower()
        if re.match(r"cantrips?", h):
            spells += [_spell_ref(n, 0) | {} for n in _spell_names(rest)]
            continue
        lm = re.match(r"(\d)\s*(?:st|nd|rd|th)\s*level\s*(?:\(\s*(\d+)\s*slots?\s*\))?", h)
        if lm:
            lv = int(lm.group(1))
            if lm.group(2):
                slots[str(lv)] = int(lm.group(2))
            spells += [_spell_ref(n, lv) for n in _spell_names(rest)]
            continue
        if re.match(r"at\s*will", h):
            spells += [_spell_ref(n) | {"usage": {"type": "at will"}} for n in _spell_names(rest)]
            continue
        dm = re.match(rf"({NUM})\s*[/fl]\s*day", h)
        if dm and num(dm.group(1)):
            spells += [_spell_ref(n) | {"usage": {"type": "per day", "times": num(dm.group(1))}}
                       for n in _spell_names(rest)]
    prose = listed.split("\n")[0]
    m = re.search(r"can\s+cast\s+(.+?)\s+at\s+will", prose, re.I)
    if m:
        spells = [_spell_ref(n) | {"usage": {"type": "at will"}} for n in re.split(r",\s*(?:and\s+)?|\s+and\s+",
                                                                                 m.group(1)) if n.strip()] + spells
    m = re.search(r"innately\s+cast\s+(.+?)\s*,?\s+(?:requiring|using|without|at\s+will|\()", prose, re.I)
    if m and not spells:
        spells = [_spell_ref(n) | ({"usage": usage} if usage else {})
                  for n in re.split(r",\s*(?:and\s+)?|\s+and\s+", m.group(1)) if n.strip()]
    if not spells and not sc.get("dc"):
        return None
    if slots:
        sc["slots"] = slots
    sc["spells"] = spells
    del innate
    return sc


# --- the header ---------------------------------------------------------------------------------------------

def _ac(text: str) -> list[dict]:
    m = re.match(rf"\s*({NUM})\s*(?:\((.*)\))?", text)
    if not m or num(m.group(1)) is None:
        raise ValueError("no armor class")
    value, note = num(m.group(1)), clean(m.group(2) or "")
    out = []
    parts = [p.strip() for p in re.split(r";", note) if p.strip()] if note else []
    first_kind: dict = {"type": "dex", "value": value}
    extra = []
    for p in parts:
        alt = re.match(rf"({NUM})\s*(?:with|while|in)\s+(.*)", p, re.I)
        if alt and num(alt.group(1)):
            extra.append((num(alt.group(1)), alt.group(2)))
            continue
        # "natural armor, 11 while prone" style: split off any trailing alternative
        bits = [b.strip() for b in p.split(",")]
        keep = []
        for b in bits:
            alt = re.match(rf"({NUM})\s*(?:with|while|in)\s+(.*)", b, re.I)
            if alt and num(alt.group(1)):
                extra.append((num(alt.group(1)), alt.group(2)))
            elif b:
                keep.append(b)
        if not keep:
            continue
        if any("natural" in squash(b) for b in keep):
            first_kind = {"type": "natural", "value": value}
        else:
            first_kind = {"type": "armor", "value": value,
                          "armor": [{"index": slug(b), "name": title(b)} for b in keep]}
    out.append(first_kind)
    for v, what in extra:
        w = clean(what)
        if squash(w) in CONDITIONS:
            out.append({"type": "condition", "value": v, "condition": {"index": squash(w), "name": w.title()}})
        elif _spells_by_name().get(squash(w)) and squash(w) not in _equipment():
            out.append({"type": "spell", "value": v, "spell": {"index": slug(w), "name": title(w)}})
        elif "natural" in squash(w):
            out.append({"type": "natural", "value": v})
        else:
            out.append({"type": "armor", "value": v, "armor": [{"index": slug(b), "name": title(b)}
                                                               for b in w.split(",") if b.strip()]})
    return out


def _hp(text: str) -> tuple[int, str, str]:
    m = re.match(rf"\s*({NUM})\s*\(\s*({DN})\s*d\s*({DN})\s*(?:([+\-−–—])\s*({DN}))?\s*\)", text)
    if not m or num(m.group(1)) is None or not num(m.group(2)) or not num(m.group(3)):
        raise ValueError("no hit points and hit dice")
    hd = f"{num(m.group(2))}d{num(m.group(3))}"
    roll = hd
    if m.group(5) and num(m.group(5)):
        roll += ("+" if m.group(4) == "+" else "-") + str(num(m.group(5)))
    return num(m.group(1)), hd, roll


def _feet(text: str) -> str | None:
    m = re.match(rf"\s*({NUM})\s*f\s*t", text)
    return f"{num(m.group(1))} ft." if m and num(m.group(1)) is not None else None


def _speed(text: str) -> dict:
    out: dict = {}
    for i, part in enumerate(p.strip() for p in text.split(",")):
        if not part:
            continue
        m = re.match(r"([a-z]+)\s+(.*)", part, re.I)
        if i == 0 and not m:
            ft = _feet(part)
            if ft:
                out["walk"] = ft
            continue
        if m:
            mode, ft = squash(m.group(1)), _feet(m.group(2))
            if ft:
                out[mode] = ft
                if "hover" in squash(m.group(2)):
                    out["hover"] = True
    if not out:
        raise ValueError("no speed")
    return out


def _profs(saves: str, skills: str) -> list[dict]:
    out = []
    for part in saves.split(","):
        m = re.match(rf"\s*([A-Za-z ]+?)\s*([+\-])\s*({NUM})", part)
        ab = _ability(m.group(1)) if m else None
        if ab and num(m.group(3)) is not None:
            v = num(m.group(3)) * (-1 if m.group(2) == "-" else 1)
            out.append({"value": v, "proficiency": {"index": f"saving-throw-{ab}", "name": f"Saving Throw: {ab.upper()}",
                                                    "url": f"/api/2014/proficiencies/saving-throw-{ab}"}})
    known = _skills()
    for part in skills.split(","):
        m = re.match(rf"\s*([A-Za-z ]+?)\s*([+\-])\s*({NUM})", part)
        sk = known.get(squash(m.group(1))) if m else None
        if sk and num(m.group(3)) is not None:
            v = num(m.group(3)) * (-1 if m.group(2) == "-" else 1)
            out.append({"value": v, "proficiency": {"index": f"skill-{sk['index']}", "name": f"Skill: {sk['name']}",
                                                    "url": f"/api/2014/proficiencies/skill-{sk['index']}"}})
    return out


def _damage_list(text: str) -> list[str]:
    out = []
    for part in text.split(";"):
        p = clean(part)
        if not p:
            continue
        if re.search(r"\bfrom\b|\bthat\b|\bwhile\b|\bexcept\b", p):
            out.append(p)
        else:
            out += [clean(x) for x in re.split(r",|\band\b", p) if clean(x)]
    return out


def _conditions(text: str) -> list[dict]:
    out = []
    for part in re.split(r"[,;]|\band\b", text):
        s = squash(part)
        if s in CONDITIONS:
            out.append({"index": s, "name": s.title(), "url": f"/api/2014/conditions/{s}"})
    return out


def _senses(text: str) -> dict:
    out: dict = {}
    for part in re.split(r",(?![^(]*\))", text):
        p = clean(part)
        m = re.match(rf"passive\s*Perception\s*({NUM})", p, re.I)
        if m and num(m.group(1)) is not None:
            out["passive_perception"] = num(m.group(1))
            continue
        m = re.match(rf"([A-Za-z ]+?)\s*({NUM})\s*f\s*t\s*\.?\s*(.*)", p)
        if m and num(m.group(2)) is not None:
            v = f"{num(m.group(2))} ft."
            if m.group(3).strip():
                v += " " + clean(m.group(3))
            out[squash(m.group(1))] = v
    return out


def _challenge(text: str) -> tuple[float, int]:
    m = re.match(rf"\s*({NUM}\s*/\s*{NUM}|{NUM})\s*\(\s*({NUM})\s*XP\s*\)", text, re.I)
    if not m:
        raise ValueError("no challenge rating")
    raw = m.group(1)
    if "/" in raw:
        a, b = (num(x) for x in raw.split("/"))
        if a is None or not b:                 # "1/O" reads as 1/0: no rating, not a crash (review I3)
            raise ValueError("no challenge rating")
        cr: float = float(Fraction(a, b))
    else:
        cr = num(raw)
    if cr is None or not 0 <= cr <= 30:
        raise ValueError("no challenge rating")
    return (int(cr) if float(cr).is_integer() else cr), num(m.group(2))


def proficiency_for(cr: float) -> int:
    return 2 + max(0, (int(cr) - 1) // 4) if cr >= 1 else 2


# a score and its modifier, "18 (+4)", read loosely: scans give "18 {+4)", "5, (~ 3)", "17 (.+3)", "s (- 3)"
SCORE = re.compile(rf"({NUM}|(?<![A-Za-z])[sS](?![A-Za-z]))\s*[,.]?\s*[({{\[]\s*([^\w\s)}}\]]{{0,2}}[tL]?\s*"
                   r"[+\-−–—~]?)\s*([0-9lIO|]{1,2})\s*[)}\]i]")

# XP by challenge rating, the SRD's table; CR 0 is 0 or 10 XP
XP_BY_CR = {0.125: 25, 0.25: 50, 0.5: 100, 1: 200, 2: 450, 3: 700, 4: 1100, 5: 1800, 6: 2300, 7: 2900, 8: 3900,
            9: 5000, 10: 5900, 11: 7200, 12: 8400, 13: 10000, 14: 11500, 15: 13000, 16: 15000, 17: 18000,
            18: 20000, 19: 22000, 20: 25000, 21: 33000, 22: 41000, 23: 50000, 24: 62000, 25: 75000, 26: 90000,
            27: 105000, 28: 120000, 29: 135000, 30: 155000}
AC_RANGE = (5, 25)                 # the published monsters' range
ATTACK_RANGE = (0, 20)


# --- reading blocks ---------------------------------------------------------------------------------------

def is_heading(s: str) -> bool:
    """A heading line: short, mostly capitals, not a sentence."""
    t = s.strip()
    letters = [c for c in t if c.isalpha()]
    if len(letters) < 3 or len(t) > 60 or t.endswith((".", ",", ";")):
        return False
    upper = sum(1 for c in letters if c.isupper())
    return upper / len(letters) >= 0.75


def _section(s: str) -> str | None:
    return SECTION_TITLES.get(squash(s)) if is_heading(s) else None


ENTRY = re.compile(r"^((?:[A-Z][\w'’\-]*|[a-z]+[A-Z][\w'’\-]*)(?:\s+(?:[A-Z(][\w'’\-/)]*|[a-z]+[A-Z][\w'’\-]*|"
                   + "|".join(sorted(SMALL_WORDS)) + r")){0,7}(?:\s*\([^)]{1,60}\))?)\s*\.(?:\s+(\S.*))?$")


def _entry_start(s: str) -> tuple[str, str] | None:
    t = s.strip()
    if t[:1].islower() and ATTACK_START.match(re.sub(r"^[\w'’ \-]+\.\s*", "", t)):
        t = t[0].upper() + t[1:]                    # "javelin. Melee or Ranged Weapon Attack"
    m = ENTRY.match(t)
    if not m:
        return None
    name = m.group(1)
    if squash(name) in ("hit", "melee", "ranged") or name.lower().startswith(("hit", "dc ")):
        return None
    if m.group(2) is None and "(" not in name:
        return None
    paren = re.search(r"\(([^)]*)\)", name)
    if paren and (re.search(r"\+|\bDC\b|\bto hit\b", paren.group(1)) or len(paren.group(1)) > 45):
        return None
    return name, m.group(2) or ""


def size_line(text: str) -> tuple[str, str, str] | None:
    """(size, type, alignment) from a size-and-type line, reading through a slip in the size word."""
    m = SIZE_LINE.match(text)
    if m:
        return m.group(1), m.group(2), m.group(3)
    m = re.match(r"\s*(\S+)\s+(?:or\s+\w+\s+)?([A-Za-z][^,]*?)\s*,\s*(.+?)\s*$", text)
    if not m or len(m.group(2)) > 50:
        return None
    close = difflib.get_close_matches(m.group(1).capitalize(), SIZES, n=1, cutoff=0.6)
    return (close[0], m.group(2), m.group(3)) if close else None


def _starts(lines: list[Line]) -> list[int]:
    """Where blocks open: an Armor Class line with Hit Points just below it. The block starts at the size and
    type line above it when there is one."""
    out = []
    for i, ln in enumerate(lines):
        if not squash(ln.text).startswith("armorclass"):
            continue
        ahead = [x.text for x in lines[i + 1:i + 6] if x.text.strip()][:2]
        if not any(squash(a).startswith(("hitpoints", "points")) for a in ahead):
            continue
        start = i
        seen = 0
        for j in range(i - 1, max(-1, i - 6), -1):
            t = lines[j].text.strip()
            if not t:
                continue
            seen += 1
            if size_line(t):
                start = j
                break
            if seen >= 2:
                break
        out.append(start)
    return out


def _plain_name(t: str) -> bool:
    return (is_heading(t) and _section(t) is None and ":" not in t and len(t.split()) <= 6
            and not SIZE_LINE.match(t)
            and not squash(t).startswith(("armorclass", "hitpoints", "challenge", "strdex", "legendary", "lair")))


def _name_before(lines: list[Line], i: int) -> tuple[str | None, int]:
    """The block's own title: the line just above its size line."""
    for j in range(i - 1, max(-1, i - 6), -1):
        t = lines[j].text.strip()
        if not t:
            continue
        if lines[j].page != lines[i].page and not is_heading(t):
            break
        if is_heading(t) or (len(t) < 40 and not t.endswith(".") and t[:1].isupper()):
            return title(t), j
        break
    return None, i


GENERIC = {"effects", "lair", "lairs", "variant", "actions", "categories", "tactics", "encounter", "encounters",
           "treasure", "names", "regional", "table", "statistics", "personality", "appendix", "contents",
           "introduction", "chapter", "index"}


def _headings(lines: list[Line]) -> list[tuple[int, str]]:
    """Headings that could name a block: short capitals lines that aren't stat block parts or generic."""
    out = []
    for j, ln in enumerate(lines):
        t = ln.text.strip()
        if _plain_name(t) and not (set(squash_words(t)) & GENERIC) and re.search(r"[A-Za-z]{3}", t):
            out.append((j, title(t)))
    return out


def squash_words(t: str) -> list[str]:
    return [squash(w) for w in t.split()]


def _noun(lines: list[Line], i: int) -> str | None:
    """What the block's own text calls the creature: the commonest word after "The" in its next lines."""
    words = Counter()
    for ln in lines[i:i + 80]:
        for m in re.finditer(r"\b[Tt]he\s+([a-z][a-z\-]+?)(?:'s)?\b", ln.text):
            if m.group(1) not in ("target", "creature", "same", "first", "next", "end", "start", "damage", "effect",
                                  "spell", "attack", "following", "saving", "save", "range", "area", "air",
                                  "water", "ground", "weapon", "other", "beginning", "duration", "only", "last"):
                words[m.group(1)] += 1
    return words.most_common(1)[0][0] if words else None


def _guess_names(lines: list[Line], starts: list[int], names: list[str | None]) -> list[str | None]:
    """Names for blocks whose titles the scan lost, from the headings above them (on the block's page or the
    page before) that no block has taken. A heading is taken when it's the only one, or the only one that
    names what the block's text calls the creature ("The planetar's weapon attacks...")."""
    heads = _headings(lines)
    taken = {n for n in names if n}
    out = list(names)
    for b, i in enumerate(starts):
        if out[b]:
            continue
        here = lines[i]
        noun = _noun(lines, i)
        cands = []
        for j, h in heads:
            ln = lines[j]
            if h in taken or h in cands or ln.page < here.page - 2 or ln.page > here.page:
                continue
            if noun and squash_words(h)[-1] == noun + "s":
                continue                    # "Bugbears" heads a group; the group's blocks have their own names
            if j < i or (ln.page == here.page and ln.row < here.row):
                cands.append((ln.page >= here.page - 1, h))
        near = [h for ok, h in cands if ok]
        fit = [h for _, h in cands if noun and noun in [_singular(w) for w in squash_words(h)]]
        pick = fit if len(fit) == 1 else near if len(near) == 1 and not fit else []
        if pick:
            out[b] = pick[0]
            taken.add(pick[0])
    return out


def _singular(w: str) -> str:
    return w[:-1] if w.endswith("s") and not w.endswith("ss") else w


def _label(s: str) -> tuple[str, str] | None:
    s = re.sub(r"^\s*[^A-Za-z\s]{1,3}\s*(?=[A-Z])", "", s)       # a speck before the label: "· Saving Throws"
    for key, label in LABELS:
        m = re.match(r"\s*" + loose(label) + r"\b\s*", s, re.I) or re.match(r"\s*" + loose(label) + r"\s*", s, re.I)
        if m and squash(s).startswith(squash(label)):
            return key, s[m.end():]
    # one or two letters misread in the label ("Spced 30 ft.", "Armor Ciass 12")
    for key, label in LABELS:
        want = squash(label)
        n, cut = 0, None
        for k, ch in enumerate(s):
            if ch.isalpha():
                n += 1
                if n == len(want):
                    cut = k + 1
                    break
            elif ch not in " '’.-":
                break
        if cut and difflib.SequenceMatcher(None, squash(s[:cut]).lower(), want).ratio() >= 0.85 and \
                (cut >= len(s) or not s[cut].isalpha()):
            return key, s[cut:].lstrip(" :")
    return None


def _header(rows: list[str]) -> tuple[dict, int]:
    """The header's fields by label, its six scores, and the row where traits start."""
    fields: dict[str, str] = {}
    scores: list[int] = []
    mods: list[tuple] = []                # (score, the sign as read, the modifier's digits) for each score
    last = None
    i = 0
    for i, s in enumerate(rows):
        if not s.strip():
            continue
        lab = _label(s)
        if lab:
            last = lab[0]
            fields[last] = lab[1]
            if last == "challenge":
                return fields | {"_scores": scores, "_mods": mods}, i + 1
            continue
        sq = squash(s)
        if len(sq) <= 24 and sum(a in sq for a in ("str", "dex", "con", "int", "wis", "cha")) >= 4:
            last = "_scores_head"
            continue
        if len(scores) < 6 and (last == "_scores_head" or (SCORE.search(s) and last in ("speed", "_scores_head"))):
            found = [(5 if x in ("s", "S") else num(x), sign, num(m)) for x, sign, m in SCORE.findall(s)]
            got = [g for g in found if g[0] is not None]
            if got:
                scores += [g[0] for g in got]
                mods += [g for g in got]
                last = "_scores_head"
                continue
        if last and last != "_scores_head":
            fields[last] += " " + s.strip()
    return fields | {"_scores": scores, "_mods": mods}, len(rows)


STRONG_BODY = re.compile(r"^(?:The|Each|If|When|While|Whenever|As\s+an?|It|Its|Any|Until)\s")
ATTACK_START = re.compile(r"^(?:Melee|Ranged)\s*(?:or\s*Ranged\s*)?(?:Weapon|Spell)\s*Attack", re.I)


def _entries(rows: list[str]) -> list[tuple[str, str]]:
    rows = [r.strip() for r in rows if r.strip()]
    # an entry's name that wraps inside its parentheses ("Relentless (Recharges after a Short or Long" / "Rest).")
    joined: list[str] = []
    for t in rows:
        if joined and joined[-1].count("(") > joined[-1].count(")") and re.match(r"^[A-Z][\w'’ \-]*\([^)]*$",
                                                                                joined[-1]) and ")" in t:
            joined[-1] += " " + t
        else:
            joined.append(t)
    out: list[tuple[str, list[str]]] = []
    prev_end = True
    for t in joined:
        start = _entry_start(t)
        if start and not (prev_end or not out or ATTACK_START.match(start[1])):
            start = None
        if start:
            out.append((start[0], [start[1]]))
        elif out:
            out[-1][1].append(t)
        else:
            out.append(("", [t]))
        # a spell list's lines end without a stop, so after one any entry-like line starts an entry
        prev_end = bool(re.search(r"[.):!?]['’\"]?$", t)) or any(SPELL_LIST_LINE.match(x) for x in out[-1][1][1:])
    return [(n, join(body)) for n, body in out]


def parse_block(name: str, rows: list[str]) -> dict:
    """One block's rows (the size line first) as SRD monster data. Raises ValueError with the reason."""
    head = size_line(rows[0])
    if head:
        size, kind, alignment = head[0], clean(head[1]), clean(head[2])
        rows = rows[1:]
    else:
        size, kind, alignment = "", "", ""
    sub = None
    sm = re.match(r"(.*?)\s*\((.*)\)\s*$", kind)
    if sm:
        kind, sub = sm.group(1).strip(), clean(sm.group(2))
    fields, at = _header(rows)
    for key, label in (("armor_class", "armor class"), ("hit_points", "hit points"), ("speed", "speed"),
                       ("challenge", "challenge")):
        if key not in fields:
            raise ValueError(f"no {label} line")
    scores = fields["_scores"]
    if len(scores) != 6 or not all(1 <= s <= 30 for s in scores):
        raise ValueError(f"the six ability scores aren't readable ({len(scores)} found)")
    try:
        hp, hd, roll = _hp(fields["hit_points"])
    except ValueError:
        raise ValueError("hit points aren't readable") from None
    cr, xp = _challenge(fields["challenge"])
    lang = clean(fields.get("languages", ""))
    data: dict = {
        "name": name, "size": size, "type": kind.lower() if kind.isupper() else kind[:1].lower() + kind[1:],
        **({"subtype": sub} if sub else {}), "alignment": alignment,
        "armor_class": _ac(fields["armor_class"]), "hit_points": hp, "hit_dice": hd, "hit_points_roll": roll,
        "speed": _speed(fields["speed"]),
        **dict(zip(SCORE_KEYS, scores)),
        "proficiencies": _profs(fields.get("saves", ""), fields.get("skills", "")),
        "damage_vulnerabilities": _damage_list(fields.get("vuln", "")),
        "damage_resistances": _damage_list(fields.get("res", "")),
        "damage_immunities": _damage_list(fields.get("imm", "")),
        "condition_immunities": _conditions(fields.get("cond", "")),
        "senses": _senses(fields.get("senses", "")),
        "languages": "" if lang.strip("—–- ") == "" else lang,
        "challenge_rating": cr, "proficiency_bonus": proficiency_for(cr), "xp": xp,
    }
    if "passive_perception" not in data["senses"]:
        raise ValueError("no passive Perception in the senses")
    body = rows[at:]
    sections: dict[str, list[str]] = {"special_abilities": []}
    current = "special_abilities"
    for s in body:
        sec = _section(s)
        if sec:
            current = sec
            sections.setdefault(current, [])
            continue
        sections[current].append(s)
    for key, rws in sections.items():
        items = []
        for ename, desc in _entries(rws):
            if not ename:
                if key == "legendary_actions":
                    lm = re.search(r"can\s*take\s*(\d)\s*legendary", desc, re.I)
                    if lm and int(lm.group(1)) != 3:
                        data["legendary_actions_per_round"] = int(lm.group(1))
                    continue
                if items:
                    items[-1]["desc"] += "\n" + desc
                    continue
                continue
            items.append(action(ename, desc))
        if items:
            data[key] = items
    # an attack under the traits is one whose ACTIONS heading the scan lost
    moved = [a for a in data.get("special_abilities", []) if "attack_bonus" in a]
    if moved:
        data["special_abilities"] = [a for a in data["special_abilities"] if "attack_bonus" not in a]
        data["actions"] = moved + data.get("actions", [])
        if not data["special_abilities"]:
            del data["special_abilities"]
    for a in data.get("special_abilities", []):
        if "spellcasting" in squash(a["name"]):
            sc = spellcasting(a["desc"], a.get("usage"))
            if sc:
                a["spellcasting"] = sc
                if (a.get("usage") or {}).get("type") == "per day":
                    del a["usage"]          # the SRD keeps "Innate Spellcasting (1/Day)" on the spell
    attacks = [(a["name"], "ranged" if re.match(r"\s*Ranged", a["desc"], re.I) else "melee")
               for a in data.get("actions", []) if "attack_bonus" in a]
    for a in data.get("actions", []):
        if squash(a["name"]) == "multiattack":
            acts = multiattack(a["desc"], attacks)
            if acts:
                a["multiattack_type"] = "actions"
                a["actions"] = acts
    data.setdefault("actions", [])
    data["_checks"] = checks(data, fields.get("_mods", []))
    return data


def checks(data: dict, mods: list[tuple]) -> list[str]:
    """Numbers the block itself contradicts (review I4): the value read is kept, and the report says why it
    looks wrong. Hit points against the dice's average, XP against the challenge rating, each modifier
    against its score, and AC and attack bonuses against the published range."""
    out = []
    m = re.fullmatch(r"(\d+)d(\d+)(?:([+-])(\d+))?", data["hit_points_roll"])
    if m:
        n, d = int(m.group(1)), int(m.group(2))
        bonus = int(m.group(4) or 0) * (-1 if m.group(3) == "-" else 1)
        avg = max(1, n * (d + 1) // 2 + bonus)
        if data["hit_points"] != avg:
            out.append(f"hit points {data['hit_points']} aren't the average of {data['hit_points_roll']} "
                       f"({avg}); check the scan")
    cr, xp = data["challenge_rating"], data["xp"]
    want = (0, 10) if cr == 0 else (XP_BY_CR.get(cr),)
    if xp not in want:
        out.append(f"{xp} XP doesn't match challenge {cr} ({want[-1]} XP); check the scan")
    for key, (score, sign, digits) in zip(SCORE_KEYS, mods):
        if digits is None:
            continue
        expect = (score - 10) // 2
        neg = any(c in sign for c in "-−–—~")
        pos = any(c in sign for c in "+tL")
        read = -digits if neg else digits
        if (read != expect) if (neg or pos) else (abs(expect) != digits):
            out.append(f"{key} {score} has the modifier {'-' if neg else '+' if pos else ''}{digits}, not "
                       f"{expect:+d}; check the scan")
    for ac in data["armor_class"]:
        if not AC_RANGE[0] <= ac.get("value", AC_RANGE[0]) <= AC_RANGE[1]:
            out.append(f"Armor Class {ac['value']} is outside {AC_RANGE[0]} to {AC_RANGE[1]}; check the scan")
    for a in data.get("actions", []) + data.get("legendary_actions", []) + data.get("reactions", []):
        b = a.get("attack_bonus")
        if b is not None and not ATTACK_RANGE[0] <= b <= ATTACK_RANGE[1]:
            out.append(f"{a['name']}: attack bonus +{b} is outside +{ATTACK_RANGE[0]} to +{ATTACK_RANGE[1]}; "
                       "check the scan")
    return out


def _ends_block(s: str) -> bool:
    return is_heading(s) and _section(s) is None and not SIZE_LINE.match(s)


def _bands(lines: list[Line]) -> list[Line]:
    """Pages laid out in bands: a stat block set across both columns at the top of the page and another
    across both below it. Read column by column, the top block's right half would land in the lower block;
    read band by band, each block is whole. A band boundary is a block start in the left column with a gap
    of blank rows at the same height in the right column, and stat block text above it on the left."""
    starts = set(_starts(lines))
    out: list[Line] = []
    by_page: dict[int, list[int]] = {}
    for k, ln in enumerate(lines):
        by_page.setdefault(ln.page, []).append(k)
    for idx in by_page.values():
        left = [lines[k] for k in idx if lines[k].col == 0]
        right = [lines[k] for k in idx if lines[k].col == 1]
        cut = None
        for k in idx:
            ln = lines[k]
            if k not in starts or ln.col != 0 or ln.row < 8:
                continue
            top = ln.row
            # the title above the size line belongs to the lower band too
            for x in reversed([x for x in left if x.row < ln.row]):
                if not x.text.strip():
                    continue
                if is_heading(x.text) and ln.row - x.row <= 3:
                    top = x.row
                break
            above = [x.text for x in left if top - 14 <= x.row < top and x.text.strip()]
            if not any(_entry_start(t) or _section(t) or re.match(r"\s*Hit\s*:", t) for t in above):
                continue
            rr = {x.row: x.text.strip() for x in right}
            gap = [r for r in range(top - 5, top + 3) if not rr.get(r)]
            run = max((len(list(g)) for _, g in itertools.groupby(enumerate(gap), lambda p: p[1] - p[0])), default=0)
            if run >= 3 and any(rr.get(r) for r in range(0, top - 4)) and any(rr.get(r) for r in range(top, top + 40)):
                cut = (top, max(gap))
                break
        if cut is None:
            out += [lines[k] for k in idx]
            continue
        top, rcut = cut
        out += [x for x in left if x.row < top] + [x for x in right if x.row <= rcut - 1] + \
            [x for x in left if x.row >= top] + [x for x in right if x.row > rcut - 1]
    return out


def _looks_cut(rows: list[str]) -> bool:
    """A block that stops short: its text breaks off mid-sentence, it has no actions, or its multiattack
    names an attack it doesn't have."""
    filled = [r.strip() for r in rows if r.strip()]
    if not filled:
        return False
    if not re.search(r"[.)]['’\"]?$", filled[-1]):
        return True
    ents = _entries([r for r in filled if not _section(r)])
    names = [e[0] for e in ents if e[0]]
    if not any(_section(r) == "actions" for r in filled) and not any(ATTACK.search(r) for r in filled):
        return True
    multi = " ".join(d for n, d in ents if squash(n) == "multiattack")
    have = {squash(n) for n in names}
    for m in re.finditer(r"with\s+its\s+([a-z]+)", multi):
        w = squash(m.group(1))
        if not any(h.startswith(w[:4]) for h in have):
            return True
    return False


def _continuation(lines: list[Line], end: int, stop: int) -> list[str]:
    """A cut block's rest, set further on (past lore or a heading, often in the other column): the first
    run of entries that open with an attack or a section heading before the next block."""
    first = next((k for k in range(end + 1, stop) if lines[k].text.strip()), None)
    for k in range(end, min(stop, end + 160)):
        t = lines[k].text.strip()
        st = _entry_start(t)
        if _section(t) or (st and (ATTACK_START.match(st[1]) or k == first)):
            out = []
            for ln in lines[k:stop]:
                if _ends_block(ln.text) or size_line(ln.text.strip() or "x"):
                    break
                out.append(ln.text)
            return out
    return []


def parse(lines: list[Line]) -> Result:
    """Every stat block in the lines."""
    res = Result()
    lines = _bands(lines)
    starts = _starts(lines)
    names = [_name_before(lines, i) for i in starts]
    seen: dict[str, int] = {}
    guessed = _guess_names(lines, starts, [nm for nm, _ in names])
    for n, i in enumerate(starts):
        try:
            _one(lines, starts, names, guessed, seen, n, i, res)
        except Exception as e:             # one unreadable block can't end the run (review I3)
            res.skipped.append((f"page {lines[i].page}", f"the block couldn't be read ({type(e).__name__}: {e})"))
    return res


def _one(lines, starts, names, guessed, seen, n, i, res) -> None:
    """The block starting at line i into res (an entry, a skip or a warning)."""
    name, _ = names[n]
    if not name and guessed[n]:
        name = guessed[n]
        res.warnings.append((f"page {lines[i].page} ({name})", "the title was missing; named from the "
                             "heading above it"))
    stop = names[n + 1][1] if n + 1 < len(starts) else len(lines)
    rows = [lines[i].text]
    in_body = False
    end = stop
    for k in range(i + 1, stop):
        ln = lines[k]
        if in_body and _ends_block(ln.text):
            end = k
            break
        if squash(ln.text).startswith("challenge"):
            in_body = True
        rows.append(ln.text)
    if end < stop and _looks_cut(rows):
        rows += _continuation(lines, end, stop)
    if not name:
        name = f"Untitled Block Page {lines[i].page}"
        res.warnings.append((f"page {lines[i].page}", "the title is missing and no heading above names it; "
                             f"named {name!r} for you to rename"))
    where = f"page {lines[i].page} ({name})"
    try:
        data = parse_block(name, rows)
    except ValueError as e:
        res.skipped.append((where, str(e)))
        return
    except Exception as e:                 # review I3: skip the block, keep the run
        res.skipped.append((where, f"the block couldn't be read ({type(e).__name__}: {e})"))
        return
    res.warnings += [(where, why) for why in data.pop("_checks", [])]
    if not data["size"]:
        res.warnings.append((where, "the size and type line isn't readable; size, type and alignment left "
                                    "blank"))
    s = slug(name)
    if s in seen:
        seen[s] += 1
        s = f"{s}-{seen[s]}"[:64]
    else:
        seen[s] = 1
    data["index"] = s
    res.entries.append(data)
