"""Damage types and defences (TASKS T3.11, P3-D7).

Stat blocks list resistances, immunities and vulnerabilities as free text, such as "fire" or
"bludgeoning, piercing, and slashing from nonmagical weapons". `parse` turns each entry into a Rule
(a set of types, and whether it only covers nonmagical damage). Entries it can't read as plain types,
such as "damage from spells", come back as notes for the GM to rule on.

Order (PHB 2014, p. 197): immunity makes it 0; otherwise resistance halves (rounded down) and then
vulnerability doubles. Several resistances to one type count once.
"""
import re
from dataclasses import dataclass, field

TYPES = ("acid", "bludgeoning", "cold", "fire", "force", "lightning", "necrotic", "piercing", "poison",
         "psychic", "radiant", "slashing", "thunder")
MULTIPLIERS = (0, 0.5, 1, 2)
_WORD = re.compile(r"[a-z]+")
_FILLER = {"and", "from", "nonmagical", "weapons", "attacks", "that", "aren", "t", "adamantine", "silvered",
           "stoneskin", "the"}


@dataclass(frozen=True)
class Rule:
    types: frozenset
    nonmagical: bool = False

    def covers(self, kind: str, magical: bool) -> bool:
        return kind in self.types and not (self.nonmagical and magical)


@dataclass
class Defences:
    resist: list = field(default_factory=list)
    immune: list = field(default_factory=list)
    vulnerable: list = field(default_factory=list)


def parse(entries) -> tuple[list[Rule], list[str]]:
    """Rules from a stat block's list, and the entries left for the GM."""
    rules, notes = [], []
    if isinstance(entries, str):                      # a homebrew block may give one string (review C9)
        entries = [x for x in re.split(r"[;\n]", entries) if x.strip()]
    for e in entries or []:
        if isinstance(e, dict):
            e = e.get("index") or e.get("name")
        if not isinstance(e, str) or not e.strip():
            continue
        words = _WORD.findall(e.lower())
        types = frozenset(w for w in words if w in TYPES)
        if types and all(w in TYPES or w in _FILLER for w in words):
            rules.append(Rule(types, "nonmagical" in words))
            # silvered or adamantine weapons get through; the sheet doesn't say which a weapon is, so the
            # GM is told and can set the multiplier (review C6)
            if "silvered" in words or "adamantine" in words:
                notes.append(e.strip())
        else:
            notes.append(e.strip())
    return rules, notes


def of_types(resist=(), immune=(), vulnerable=()) -> Defences:
    """Defences from plain lists of types, as a character sheet stores them."""
    return Defences(*[[Rule(frozenset(t for t in group if t in TYPES))] if group else []
                      for group in (resist, immune, vulnerable)])


def of_monster(data: dict) -> tuple[Defences, list[str]]:
    """A monster's defences from its stat block, and notes on entries the GM must judge."""
    out, notes = [], []
    for key, word in (("damage_resistances", "resistant to"), ("damage_immunities", "immune to"),
                      ("damage_vulnerabilities", "vulnerable to")):
        rules, left = parse((data or {}).get(key))
        out.append(rules)
        notes += [f"{word} {n}" for n in left]
    return Defences(*out), notes


def adjust(amount: int, kind: str | None, d: Defences, magical: bool = False,
           override: float | None = None) -> tuple[int, float]:
    """The damage taken and the multiplier used. `override` (0, 0.5, 1 or 2) is the GM's call."""
    if kind is not None and kind not in TYPES:
        raise ValueError(f"unknown damage type {kind!r}")
    if override is not None:
        if override not in MULTIPLIERS:
            raise ValueError("the multiplier is 0, 0.5, 1 or 2")
        return (amount // 2 if override == 0.5 else int(amount * override)), override
    if kind is None:
        return amount, 1
    hit = lambda rules: any(r.covers(kind, magical) for r in rules)
    if hit(d.immune):
        return 0, 0
    res, vul = hit(d.resist), hit(d.vulnerable)
    out = amount // 2 if res else amount
    out = out * 2 if vul else out
    return out, (1 if res and vul else 0.5 if res else 2 if vul else 1)
