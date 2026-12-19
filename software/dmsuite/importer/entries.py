"""Items, feats, subclasses, races and backgrounds (TASKS T6.35).

Each reader finds its entries by their layout: a heading, then the line or labels that mark the kind (an
item's "Wondrous item, rare" line, a background's "Skill Proficiencies:", a race's "<NAME> TRAITS"). The
numbers the engine reads come out as pack keys (DESIGN "Pack mechanics"); everything else stays as text in
`desc`. What a reader saw but couldn't read goes in the report as a warning, and the text stays.
"""
import difflib
import json
import re
from functools import lru_cache

from dmsuite.compendium.fetch_srd import DATA_DIR
from dmsuite.importer.monsters import is_heading
from dmsuite.importer.spells import heading_name
from dmsuite.importer.text import Line, Result, clean, failed, join, slug, squash, title
from dmsuite.rules5e.core import SKILLS

ABILITIES = {"strength": "str", "dexterity": "dex", "constitution": "con", "intelligence": "int",
             "wisdom": "wis", "charisma": "cha"}
ALL = ["str", "dex", "con", "int", "wis", "cha"]
ABILITY = r"(Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma)"
ENTRY = re.compile(r"^([A-Z][\w'’\-]*(?:\s+[\w'’\-]+){0,5})\s*\.\s+(.*)$")
LEVEL = re.compile(r"\b(\d{1,2})\s*(?:st|nd|rd|th)[\s-]+level\b", re.I)


@lru_cache(maxsize=None)
def _srd(name: str) -> list:
    return json.loads((DATA_DIR / f"5e-SRD-{name}.json").read_text())


def _sections(lines: list[Line]) -> list[tuple[str, int, list[str]]]:
    """The text as (heading, page, body lines), a heading being a short line in capitals."""
    out: list[tuple[str, int, list[str]]] = []
    for ln in lines:
        t = ln.text.strip()
        if t and is_heading(t) and not re.match(r"^[\d\s,.:;()+/\-–—]+$", t):
            out.append((t, ln.page, []))
        elif out:
            out[-1][2].append(ln.text)
    return out


def paragraphs(body: list[str]) -> list[str]:
    """Body lines as paragraphs: a new one at a blank line after a full stop, a bullet, or a line that starts
    a "Name. Text" entry after a full stop."""
    paras: list[list[str]] = []
    for ln in body:
        t = ln.strip()
        if not t:
            if paras and paras[-1]:
                paras.append([])
            continue
        starts = t.startswith(("•", "- ", "* ")) or (
            ENTRY.match(t) and paras and paras[-1] and re.search(r"[.:!?]['’\"]?$", paras[-1][-1]))
        if not paras or (starts and paras[-1]):
            paras.append([t])
        else:
            paras[-1].append(t)
    return [j for p in paras if (j := join(p))]


def _norm(d: str) -> str:
    """Scan slips that hide a rule's numbers: "25 feel", "by I", "Oexterity", "Ability Scare"."""
    d = re.sub(r"(\d)\s*fee[l!t1I]\b", r"\1 feet", d)
    d = re.sub(r"\bby\s+[Il|]\b", "by 1", d)
    d = re.sub(r"\b[O0]ex", "Dex", d)
    return re.sub(r"\bScare\b", "Score", d)


def _abilities(text: str) -> list[str]:
    return [ABILITIES[a.lower()] for a in re.findall(ABILITY, text, re.I)]


# --- items -------------------------------------------------------------------------------------------------

ITEM_TYPES = {"armor": "armor", "weapon": "weapon", "wondrous item": "wondrous-items", "potion": "potion",
              "ring": "ring", "rod": "rod", "scroll": "scroll", "staff": "staff", "wand": "wand",
              "ammunition": "ammunition"}
RARITIES = ("very rare", "uncommon", "common", "rare", "legendary", "artifact", "rarity varies", "varies")
TYPE_LINE = re.compile(r"^(Armor|Weapon|Wondrous\s+item|Potion|Ring|Rod|Scroll|Staff|Wand|Ammunition)\b"
                       r"\s*(\([^)]*\))?\s*,\s*(" + "|".join(r.replace(" ", r"\s+") for r in RARITIES) + r")\b"
                       r"(.*)$", re.I)


def parse_items(lines: list[Line]) -> Result:
    res = Result()
    for head, page, body in _sections(lines):
        try:
            filled = [b.strip() for b in body if b.strip()]
            if not filled:
                continue
            # the type line can wrap ("Wondrous item, rare (requires" / "attunement)")
            first = filled[0] if "(" not in filled[0] or ")" in filled[0].split("(")[-1] else \
                filled[0] + " " + filled[1] if len(filled) > 1 else filled[0]
            m = TYPE_LINE.match(first)
            if not m:
                continue
            name = title(head)
            kind = re.sub(r"\s+", " ", m.group(1).lower())
            rarity = re.sub(r"\s+", " ", m.group(3).lower())
            rest = m.group(4)
            typeline = clean(first)
            typeline = typeline[:1].upper() + typeline[1:]
            n_type = 2 if first != filled[0] else 1
            text_lines = body[[i for i, b in enumerate(body) if b.strip()][n_type - 1] + 1:]
            desc = paragraphs(text_lines)
            cat = ITEM_TYPES[kind]
            data: dict = {
                "name": name,
                "equipment_category": {"index": cat, "name": title(cat.replace("-", " ")),
                                       "url": f"/api/2014/equipment-categories/{cat}"},
                "rarity": {"name": "Varies" if "varies" in rarity else title(rarity)},
                "desc": [typeline] + desc, "_kind": "magic-item",
            }
            att = re.search(r"requires\s+attunement(\s+by\s+[^)]*)?", rest, re.I)
            if att:
                data["attunement"] = clean(att.group(1)) if att.group(1) else True
            full = " ".join(desc)
            ch = re.search(r"\bhas\s+(\d+)\s+charges?\b", full)
            if ch:
                data["charges"] = int(ch.group(1))
                rg = re.search(r"regains\s+(.{1,30}?)\s+expended\s+charges?\s+(daily\s+at\s+\w+|each\s+\w+)", full)
                if rg:
                    data["recharge"] = f"{clean(rg.group(1))} {rg.group(2)}"
                else:
                    res.warnings.append((f"page {page} ({name})", "has charges but how they come back wasn't read"))
            data["index"] = slug(name)
            res.entries.append(data)
        except Exception as e:             # one unreadable entry can't end the run (review I3)
            res.skipped.append((f"page {page} ({head.strip()})", failed(e)))
    return _dedupe(res)


def _dedupe(res: Result) -> Result:
    seen: dict[str, int] = {}
    for e in res.entries:
        s = e["index"]
        seen[s] = seen.get(s, 0) + 1
        if seen[s] > 1:
            e["index"] = f"{s}-{seen[s]}"
            res.warnings.append((e["name"], f"a second entry with this name, kept as {e['index']}"))
    return res


# --- feats -------------------------------------------------------------------------------------------------

def _increase(text: str) -> dict | None:
    m = re.search(r"Increase\s+(?:your\s+)?(.{3,80}?)\s+(?:score\s+)?by\s+(\d)", text, re.I)
    if not m:
        return None
    amount = int(m.group(2))
    if re.search(r"one\s+ability|of\s+your\s+choice", m.group(1), re.I):
        return {"from": list(ALL), "amount": amount}
    abil = _abilities(m.group(1))
    if len(abil) == 1:
        return {abil[0]: amount}
    if abil:
        return {"from": abil, "amount": amount}
    return None


def _feat_region(secs: list[tuple[str, int, list[str]]]) -> set[int]:
    """The sections after a FEATS heading, up to the next chapter or twelve pages on."""
    out: set[int] = set()
    start_page = None
    for i, (head, page, _) in enumerate(secs):
        if re.fullmatch(r"(?:[A-Z]+\s+)?FEATS", head.strip()):
            start_page = page
            continue
        if start_page is None:
            continue
        if re.match(r"(CHAPTER\s*\d|APPENDIX\s+[A-Z]\b)", head.strip(), re.I) or page > start_page + 8:
            start_page = None
            continue
        out.add(i)
    return out


def parse_feats(lines: list[Line]) -> Result:
    """Feats: every heading in a FEATS section of the book, or, in a text with no such heading, a heading whose
    text starts with an ability or spellcasting prerequisite or offers "the following benefits"."""
    res = Result()
    secs = _sections(lines)
    region = _feat_region(secs)

    def marked(n: int) -> bool:
        if n < 0 or n >= len(secs):
            return False
        filled = " ".join(b.strip() for b in secs[n][2] if b.strip())
        return bool(re.match(r"Prerequisites?\s*[:;]", filled, re.I) or re.search(r"following\s+benefits?", filled, re.I))

    for n, (head, page, body) in enumerate(secs):
        try:
            filled = [b.strip() for b in body if b.strip()]
            if not filled or (region and n not in region):
                continue
            pre = None
            start = 0
            m = re.match(r"Prerequisites?\s*[:;]\s*(.*)", filled[0], re.I)
            if m:
                pre = clean(m.group(1))
                start = 1
                # a class option's prerequisite (a level, a pact, a cantrip) isn't a feat's
                if re.search(r"\b\d+\s*(?:st|nd|rd|th)[\s-]+level\b|\bpact\b|\bcantrip\b|\bfeature\b", pre, re.I):
                    continue
            text = _norm(" ".join(filled[start:]))
            if pre is None and not re.search(r"following\s+benefits?", text, re.I) and not (
                    region and marked(n - 1) and marked(n + 1)):
                # in a feats chapter, an unmarked feat sits between marked ones; anywhere else it needs the mark
                continue
            if len(text) < 40 or (pre is None and LEVEL.search(text[:200])) or TYPE_LINE.match(filled[0]):
                continue                     # a class feature offering benefits names its level; a feat doesn't
            name = title(head)
            desc_lines = body[[i for i, b in enumerate(body) if b.strip()][start]:] if start else body
            data: dict = {"name": name, "desc": paragraphs(desc_lines), "_kind": "feat"}
            if pre:
                data["prerequisite"] = pre
                sc = re.findall(ABILITY + r"(?:\s+or\s+" + ABILITY + r")?\s+(\d+)\s+or\s+higher", pre, re.I)
                if len(sc) == 1 and not sc[0][1]:
                    data["prerequisites"] = {ABILITIES[sc[0][0].lower()]: int(sc[0][2])}
            inc = _increase(text)
            if inc:
                data["ability_increase"] = inc
            elif re.search(r"increase\s+your", text, re.I):
                res.warnings.append((f"page {page} ({name})", "an ability increase wasn't read; kept as text"))
            data["index"] = slug(name)
            res.entries.append(data)
        except Exception as e:             # one unreadable entry can't end the run (review I3)
            res.skipped.append((f"page {page} ({head.strip()})", failed(e)))
    return _dedupe(res)


# --- subclasses --------------------------------------------------------------------------------------------

@lru_cache(maxsize=None)
def _groups() -> dict[str, str]:
    """The SRD's subclass group names ("Primal Path"), squashed, to their class."""
    return {squash(s["subclass_flavor"]): s["class"]["index"] for s in _srd("Subclasses") if s.get("subclass_flavor")}


def _group_class(head: str) -> str | None:
    h = squash(head)
    for g, cls in _groups().items():
        # the plural: "PRIMAL PATHS" heads the subclasses; "PRIMAL PATH" is the class feature that offers them
        if h in (g + "s", g + "es"):
            return cls
    return None


def _class_heading(head: str) -> bool:
    return squash(head) in {c["index"] for c in _srd("Classes")} or bool(re.match(r"CHAPTER\b", head.strip(), re.I))


SPELL_ROW = re.compile(r"^(\d{1,2})\s*(?:st|nd|rd|th)\s{2,}(.+)$")


def parse_subclasses(lines: list[Line], cls: str | None = None) -> Result:
    """Subclasses under a group heading the SRD names ("PRIMAL PATHS", "DIVINE DOMAINS"), or every one in
    the text for `cls` when the group heading isn't an SRD term. Within a group, a heading whose text names a
    level is a feature at that level; a heading with longer text and no level starts the next subclass; a
    heading ending in SPELLS is the subclass's spell table."""
    res = Result()
    current_cls = cls
    sub: dict | None = None
    secs = _sections(lines)
    counts: dict[str, int] = {}
    for head, _, _ in secs:
        counts[squash(head)] = counts.get(squash(head), 0) + 1

    entry_level: dict[str, int] = {}
    sub_page = 0

    def close():
        try:
            _close()
        except Exception as e:             # review I3: lose this subclass, keep the run
            res.skipped.append((f"page {sub_page} ({sub['name']})", failed(e)))

    def _close():
        if sub is None:
            return
        if not sub["features"]:
            return                     # a heading with prose under it and no features: not a subclass
        first = sub["features"][0]["level"]
        prev = res.entries[-1] if res.entries and res.entries[-1]["class"] == sub["class"] else None
        if prev is not None and first > entry_level.get(sub["class"], 1):
            # a subclass's features start at the level its class offers them; a heading whose first feature
            # comes later is a sidebar or a sub-heading inside the subclass before it
            prev["features"].append({"level": prev["features"][-1]["level"], "name": sub["name"],
                                     "desc": sub["desc"]})
            prev["features"] += sub["features"]
            return
        entry_level.setdefault(sub["class"], first)
        sub["index"] = slug(sub["name"])
        res.entries.append(sub)

    for head, page, body in secs:
        try:
            if counts[squash(head)] >= 4 or re.match(r"PART\s*[\dIl1]\b", head.strip()):
                continue                                       # a running head
            head = re.sub(r"\s+FEATURES$", "", re.sub(r"\s{2,}", " ", head.strip()))
            g = _group_class(head)
            if g and not cls:
                close()
                sub, current_cls = None, g
                continue
            if _class_heading(head) and not cls:
                close()
                sub, current_cls = None, None
                continue
            if not current_cls:
                continue
            filled = [b.strip() for b in body if b.strip()]
            text = " ".join(filled)
            if re.search(r"\bSPELLS?\b", head) and sub is not None:
                table = {}
                for row in filled:
                    m = SPELL_ROW.match(row)
                    if m:
                        names = [clean(x).lower() for x in re.split(r",|\band\b", m.group(2)) if clean(x)]
                        table[int(m.group(1))] = names
                if table:
                    sub["spells_by_level"] = table
                    continue
            lv = LEVEL.search(text[:300])
            if lv and sub is not None:
                sub["features"].append({"level": int(lv.group(1)), "name": heading_name(head), "desc": paragraphs(body)})
                continue
            if not lv and len(text) >= 40 and not re.search(r"\bSPELLS?\b|\d", head):
                close()
                sub_page = page
                sub = {"name": heading_name(head), "class": current_cls, "desc": paragraphs(body), "features": [],
                       "_kind": "subclass"}
                continue
            if sub is not None and sub["features"]:
                # a feature with no level of its own comes with the one before it
                sub["features"].append({"level": sub["features"][-1]["level"], "name": heading_name(head),
                                        "desc": paragraphs(body)})
                res.warnings.append((f"page {page} ({title(head)})", "no level in the text; given the level before it"))
        except Exception as e:             # one unreadable entry can't end the run (review I3)
            res.skipped.append((f"page {page} ({head.strip()})", failed(e)))
    close()
    return _dedupe(res)


# --- races -------------------------------------------------------------------------------------------------

PLAIN_TRAITS = {"abilityscoreincrease", "age", "alignment", "size", "speed", "languages", "subrace", "subraces"}


def _traits(body: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for p in paragraphs(body):
        m = ENTRY.match(p)
        if m and len(m.group(1)) <= 40:
            out.append((clean(m.group(1)), m.group(2)))
    return out


def _race_data(traits: list[tuple[str, str]], where: str, res: Result) -> dict:
    data: dict = {"traits": [], "desc": [f"{n}. {d}" for n, d in traits]}
    for n, d in traits:
        k = squash(_norm(n))
        d = _norm(d)
        if k == "abilityscoreincrease":
            if re.search(r"(two|2)\s+different\s+ability\s+scores?.*increase\s+by\s+1", d, re.I):
                data["ability_bonus_options"] = {"choose": 2, "from": list(ALL), "amount": 1}
            elif re.search(r"each\s+of\s+your\s+ability\s+scores\s+increases?\s+by\s+(\d)|ability\s+scores\s+each\s+"
                           r"increase\s+by\s+(\d)", d, re.I):
                v = int(re.search(r"increases?\s+by\s+(\d)", d).group(1))
                data["ability_bonuses"] = {a: v for a in ALL}
            else:
                got = {ABILITIES[a.lower()]: int(v) for a, v in
                       re.findall(ABILITY + r"\s+score\s+increases?\s+by\s+(\d)", d, re.I)}
                if got:
                    data["ability_bonuses"] = got
                else:
                    res.warnings.append((where, "the ability score increase wasn't read; kept as text"))
        elif k == "size":
            m = re.search(r"size\s+is\s+(Tiny|Small|Medium|Large)", d, re.I)
            if m:
                data["size"] = m.group(1).title()
        elif k == "speed":
            m = re.search(r"speed\s+is\s+(\d+)\s*feet", d, re.I)
            if m:
                data["speed"] = int(m.group(1))
        elif k == "languages":
            m = re.search(r"speak,\s+read,\s+and\s+write\s+(.*?)(?:\.|$)", d, re.I)
            if m:
                names = [clean(x) for x in re.split(r",\s*|\s+and\s+", m.group(1)) if clean(x)]
                data["languages"] = [x for x in names if x[:1].isupper() and "choice" not in x]
        elif k not in PLAIN_TRAITS:
            data["traits"].append(n)
            dv = re.search(r"dim\s+light\s+within\s+(\d+)\s+feet", d, re.I)
            if k.startswith("darkvision") or k.startswith("superiordarkvision"):
                if dv:
                    data["darkvision"] = int(dv.group(1))
            sk = re.findall(r"proficiency\s+in\s+the\s+([A-Z][\w ]+?)\s+skill", d)
            for s in sk:
                if slug(s) in SKILLS:
                    data.setdefault("skills", []).append(slug(s))
    if not data["traits"]:
        del data["traits"]
    return data


def parse_races(lines: list[Line]) -> Result:
    """Races from "<NAME> TRAITS" headings, and subraces from the headings after one whose text gives an
    ability score increase, until the next race."""
    res = Result()
    race = None
    for head, page, body in _sections(lines):
        try:
            where = f"page {page} ({title(head)})"
            m = re.match(r"(.+?)\s+TRAITS$", head.strip(), re.I)
            traits = _traits(body)
            if m:
                race = title(m.group(1)).replace("- ", "-")
                if not any(squash(_norm(n)) in PLAIN_TRAITS for n, _ in traits):
                    race = None
                    continue
                data = _race_data(traits, where, res)
                data.update(name=race, index=slug(race), _kind="race")
                res.entries.append(data)
                continue
            if race and any(squash(_norm(n)) == "abilityscoreincrease" for n, _ in traits):
                name = title(head).replace("- ", "-")
                data = _race_data(traits, where, res)
                data.update(name=name, index=slug(name), race=slug(race), _kind="subrace")
                res.entries.append(data)
        except Exception as e:             # one unreadable entry can't end the run (review I3)
            res.skipped.append((f"page {page} ({head.strip()})", failed(e)))
    return _dedupe(res)


# --- backgrounds -------------------------------------------------------------------------------------------

def _label(t: str) -> str:
    """A background's label with its scan slips undone ("Ski1l Proficiencies:")."""
    m = re.match(r"([A-Za-z0-9 ]{5,24}?)\s*:\s*(.*)$", t)
    if not m:
        return t
    for lab in ("Skill Proficiencies", "Tool Proficiencies", "Languages", "Equipment"):
        if difflib.SequenceMatcher(None, squash(m.group(1).replace("1", "l")), squash(lab)).ratio() >= 0.85:
            return f"{lab}: {m.group(2)}"
    return t


def _skill(name: str) -> str:
    s = slug(name.replace("l", "l"))
    if s in SKILLS:
        return s
    got = difflib.get_close_matches(s, list(SKILLS), n=1, cutoff=0.8)
    return got[0] if got else s


LABEL = re.compile(r"^(Skill\s+Proficiencies|Tool\s+Proficiencies|Languages|Equipment)\s*:\s*(.*)$", re.I)
NUMBERS = {"one": 1, "two": 2, "three": 3}


def parse_backgrounds(lines: list[Line]) -> Result:
    """A heading with "Skill Proficiencies:" within its first lines. The background runs on through the
    headings after it (its feature, its tables) until the next background."""
    res = Result()
    secs = _sections(lines)
    starts = [i for i, (_, _, body) in enumerate(secs)
              if any(squash(b).startswith("skillprof") and ":" in b for b in body[:60])]
    for n, i in enumerate(starts):
        head, page, body = secs[i]
        try:
            name = title(re.sub(r"\s{2,}", " ", head))
            if re.match(r"(FEATURE|VARIANT|SUGGESTED|PART\b|CUSTOMIZ|EQUIPMENT|SPECIALTY)", head.strip(), re.I) or \
                    re.search(r"BACKGROUND|CHARACTERISTICS", head, re.I):
                # the scan lost the background's own heading; the label sits under a sub-heading
                name = f"Untitled Background Page {page}"
                res.warnings.append((f"page {page}", f"the title is missing; named {name!r} for you to rename"))
            where = f"page {page} ({name})"
            stop = starts[n + 1] if n + 1 < len(starts) else min(len(secs), i + 6)
            labels: dict[str, str] = {}
            rest: list[str] = []
            last = None
            for b in body:
                m = LABEL.match(_label(b.strip()))
                if m:
                    last = squash(m.group(1))
                    labels[last] = m.group(2).strip()
                elif last and b.strip() and not labels[last].endswith(".") and len(labels) < 4 and \
                        not rest:
                    labels[last] += " " + b.strip()
                else:
                    last = None
                    rest.append(b)
            data: dict = {"name": name, "_kind": "background"}
            skills = [_skill(s) for s in re.split(r",\s*|\s+and\s+", labels.get("skillproficiencies", "")) if s.strip()]
            data["skills"] = [s for s in skills if s in SKILLS]
            if len(data["skills"]) != len(skills):
                res.warnings.append((where, "a skill wasn't recognised; it stays in the text"))
            tools = labels.get("toolproficiencies", "")
            if tools and not re.match(r"(none|one|two|any)\b", tools, re.I):
                data["tools"] = [clean(t) for t in re.split(r",\s*|\s+and\s+", tools) if clean(t)]
            langs = labels.get("languages", "")
            lc = re.match(r"(one|two|three)\b.*choice", langs, re.I)
            if lc:
                data["language_choices"] = NUMBERS[lc.group(1).lower()]
            elif langs and not re.match(r"none", langs, re.I):
                data["languages"] = [clean(x) for x in re.split(r",\s*|\s+and\s+", langs) if clean(x)]
            desc = paragraphs(rest)
            for lab in ("skillproficiencies", "toolproficiencies", "languages", "equipment"):
                if lab in labels:
                    desc.append(f"{dict(skillproficiencies='Skill Proficiencies', toolproficiencies='Tool Proficiencies', languages='Languages', equipment='Equipment')[lab]}: {clean(labels[lab])}")
            for h2, _, b2 in secs[i + 1:stop]:
                desc.append(title(re.sub(r"^FEATURE\s*:\s*", "Feature: ", h2.strip(), flags=re.I)))
                desc += paragraphs(b2)
            data["desc"] = desc
            data["index"] = slug(name)
            res.entries.append(data)
        except Exception as e:             # one unreadable entry can't end the run (review I3)
            res.skipped.append((f"page {page} ({head.strip()})", failed(e)))
    return _dedupe(res)
