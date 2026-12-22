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
    return json.loads((DATA_DIR / f"5e-SRD-{name}.json").read_text(encoding="utf-8"))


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


def _group_class(head: str, singular: bool = False) -> str | None:
    """The class whose subclass group this heading opens. The plural ("PRIMAL PATHS") heads the subclasses;
    the singular ("PRIMAL PATH") is usually the class feature that offers them, so it counts only with
    `singular`, for a book that sets the group heading in the singular and has no plural one (review J2)."""
    h = squash(head)
    for g, cls in _groups().items():
        if h in (g + "s", g + "es") or (singular and h == g):
            return cls
    return None


def _class_heading(head: str) -> bool:
    return squash(head) in {c["index"] for c in _srd("Classes")} or bool(re.match(r"CHAPTER\b", head.strip(), re.I))


SPELL_ROW = re.compile(r"^(\d{1,2})\s*(?:st|nd|rd|th)\s{2,}(.+)$")


@lru_cache(maxsize=None)
def _group_nouns() -> dict[str, str]:
    """Each SRD class's subclass group noun ("Path" from "Primal Path"), lowercase: a heading that starts or
    ends with it ("Path of the ...", "... Domain") has the group's style."""
    return {s["class"]["index"]: s["subclass_flavor"].split()[-1].lower()
            for s in _srd("Subclasses") if s.get("subclass_flavor")}


@lru_cache(maxsize=None)
def _subclass_levels() -> dict[str, frozenset]:
    """The levels each SRD class gains subclass features at (its SRD subclass's feature levels)."""
    out: dict[str, set] = {}
    for f in _srd("Features"):
        if f.get("subclass") and f.get("class"):
            out.setdefault(f["class"]["index"], set()).add(f["level"])
    return {c: frozenset(v) for c, v in out.items()}


def _entry_levels() -> dict[str, int]:
    """The level each SRD class gains its subclass at: its subclass features' lowest level."""
    return {c: min(v) for c, v in _subclass_levels().items()}


OWNER = re.compile(r"\b\d{1,2}\s*(?:st|nd|rd|th)[\s-]+level\s+([A-Za-z'’ \-]{2,40}?)\s+feature\b", re.I)


def _owner(text: str) -> str | None:
    """Whose feature a level line names: "7th-level Oath of the Fixture feature" gives "Oath of the Fixture"."""
    m = OWNER.search(text[:200])
    return clean(m.group(1)) if m else None


def _key(name: str) -> str:
    """A name for comparing: letters only, without a leading "the"."""
    return squash(re.sub(r"^the\s+", "", name.strip(), flags=re.I))


def _same(a: str, b: str) -> bool:
    """Whether two level lines name the same subclass, through a scan slip."""
    a, b = _key(a), _key(b)
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


def parse_subclasses(lines: list[Line], cls: str | None = None) -> Result:
    """Subclasses under a group heading the SRD names ("PRIMAL PATHS", "DIVINE DOMAINS"), or every one in
    the text for `cls` when the group heading isn't an SRD term. Within a group, a heading whose text names a
    level is a feature at that level; a heading with longer text and no level starts a block; a heading
    ending in SPELLS is the subclass's spell table. The blocks are then sorted into subclasses (T6.57): a
    sidebar or a short headed fragment folds into the subclass before it, or is dropped with a report line."""
    res = Result()
    current_cls = cls
    group = 0
    block: dict | None = None
    blocks: list[dict] = []
    secs = _sections(lines)
    counts: dict[str, int] = {}
    for head, _, _ in secs:
        counts[squash(head)] = counts.get(squash(head), 0) + 1
    # a class whose group heading the book sets only in the singular: that heading opens the group
    plural = {_group_class(h) for h, _, _ in secs} - {None}
    singular = {c for h, _, _ in secs if (c := _group_class(h, singular=True)) and c not in plural}

    for head, page, body in secs:
        try:
            filled = [b.strip() for b in body if b.strip()]
            text = " ".join(filled)
            lv = LEVEL.search(text[:300])
            # a running head repeats on many pages; a feature heading that repeats ("CHANNEL DIVINITY") names a
            # level in its text, so it stays
            if (counts[squash(head)] >= 4 and not lv) or re.match(r"PART\s*[\dIl1]\b", head.strip()):
                continue
            head = re.sub(r"\s+FEATURES$", "", re.sub(r"\s{2,}", " ", head.strip()))
            g = _group_class(head) or ((c := _group_class(head, singular=True)) in singular and c) or None
            if g and not cls:
                block, current_cls, group = None, g, group + 1
                continue
            if _class_heading(head) and not cls:
                block, current_cls = None, None
                continue
            if not current_cls:
                continue
            if re.search(r"\bSPELLS?\b", head) and block is not None:
                table = {}
                for row in filled:
                    m = SPELL_ROW.match(row)
                    if m:
                        names = [clean(x).lower() for x in re.split(r",|\band\b", m.group(2)) if clean(x)]
                        table[int(m.group(1))] = names
                if table:
                    block.setdefault("spells_by_level", table)
                    continue
            if lv and block is not None:
                block["features"].append({"level": int(lv.group(1)), "name": heading_name(head),
                                          "desc": paragraphs(body), "_owner": _owner(text), "_page": page})
                continue
            if not lv and len(text) >= 40 and not re.search(r"\bSPELLS?\b|\d", head):
                block = {"name": heading_name(head), "class": current_cls, "desc": paragraphs(body), "features": [],
                         "_kind": "subclass", "_page": page, "_group": group}
                blocks.append(block)
                continue
            if block is not None and block["features"]:
                # a feature with no level of its own comes with the one before it
                block["features"].append({"level": block["features"][-1]["level"], "name": heading_name(head),
                                          "desc": paragraphs(body), "_owner": None, "_page": page})
                res.warnings.append((f"page {page} ({title(head)})", "no level in the text; given the level before it"))
        except Exception as e:             # one unreadable entry can't end the run (review I3)
            res.skipped.append((f"page {page} ({head.strip()})", failed(e)))
    run: list[dict] = []
    for b in blocks + [None]:
        if run and (b is None or (b["class"], b["_group"]) != (run[0]["class"], run[0]["_group"])):
            try:
                res.entries += _sort_blocks(run, res)
            except Exception as e:         # review I3: lose this group, keep the run
                res.skipped.append((f"page {run[0]['_page']} ({run[0]['name']})", failed(e)))
            run = []
        if b is not None:
            run.append(b)
    return _dedupe(res)


def _sort_blocks(blocks: list[dict], res: Result) -> list[dict]:
    """One group's blocks as subclasses. A block is a heading with text and no level, and the features that
    follow it. By structure only (the books' names aren't known here):

    - features whose level line names a class ("2nd-level paladin feature") are the class's: dropped;
    - a block whose features start below the class's subclass level is class features: dropped;
    - two headings set in the same style ("Path of ..." and "Path of ...") are peers and never fold, so a
      featureless one is dropped on its own (review J2), unless both blocks' level lines name one subclass;
    - a block whose level lines name the subclass before it, a block after a heading that has no features
      yet and shares a word of its name, and a block after a subclass cut short (features at only one level)
      fold into that subclass, unless the block's heading has the group's style and the one before doesn't;
    - a block whose features start above the subclass level folds into the subclass before it;
    - a subclass's features run upward in level, so the rest are dropped where the levels run back;
    - a heading with no features at the end is dropped.
    """
    cls = blocks[0]["class"]
    classes = {c["index"] for c in _srd("Classes")} | {cls}
    noun = _group_nouns().get(cls)
    entry = _entry_levels().get(cls)
    at_levels = _subclass_levels().get(cls)
    styles: set[str] = set()

    def where(b: dict) -> str:
        return f"page {b['_page']} ({b['name']})"

    def style(b: dict) -> str | None:
        words = b["name"].lower().split()
        return " ".join(words[:2]) if len(words) > 2 and words[1] == "of" else None

    def fits(b: dict, other: dict | None = None) -> bool:
        """The heading has the group's style: it starts or ends with the group's noun, or starts as another
        subclass of the group does ("Way of ...")."""
        words = b["name"].lower().split()
        if noun and words and (words[0] == noun or words[-1] == noun):
            return True
        return style(b) is not None and (style(b) in styles or (other is not None and style(b) == style(other)))

    def at_subclass_levels(b: dict) -> bool:
        """At least half its features' levels are levels the class gains subclass features at (unknown for
        a class the SRD lacks)."""
        got = {f["level"] for f in b["features"]}
        return not at_levels or not got or sum(lv in at_levels for lv in got) * 2 >= len(got)

    def words(b: dict) -> set[str]:
        stop = {"the", "and", "with", "from", "your", "spells", "spell", "features", "feature"} | {noun or ""}
        return {w for w in re.findall(r"[a-z]+", b["name"].lower()) if len(w) >= 4 and w not in stop}

    def shares(a: dict, b: dict) -> bool:
        """The two headings share a word ("Tenets of Devotion" and "Oath of Devotion"), allowing a plural, or
        their names begin with the same three letters. Only asked of headings that aren't peers."""
        x0, y0 = _key(a["name"]), _key(b["name"])
        return any(x == y or (min(len(x), len(y)) >= 5 and (x.startswith(y) or y.startswith(x)))
                   for x in words(a) for y in words(b)) or (len(x0) >= 3 and x0[:3] == y0[:3])

    def peers(a: dict, b: dict) -> bool:
        """Both headings are set in the same subclass style ("Path of the ..." twice, or both ending in the
        group's noun): two subclasses side by side, which never fold together (review J2). The same heading
        twice (a title page, then the subclass), through a scan slip, isn't two peers."""
        if _same(a["name"], b["name"]):
            return False
        if style(a) is not None and style(a) == style(b):
            return True
        x, y = a["name"].lower().split(), b["name"].lower().split()
        return bool(noun and x and y and ((x[0] == noun == y[0]) or (x[-1] == noun == y[-1])))

    def owner(b: dict) -> str | None:
        tags = [f["_owner"] for f in b["features"] if f.get("_owner")]
        return max(set(tags), key=tags.count) if tags else None

    def short(b: dict) -> bool:
        return len({f["level"] for f in b["features"]}) < 2

    def fold(cur: dict, b: dict, why: str) -> None:
        if b["desc"]:
            cur["desc"] = cur["desc"] + [f"{b['name']}. {b['desc'][0]}"] + b["desc"][1:]
        cur["features"] += b["features"]
        if b.get("spells_by_level") and not cur.get("spells_by_level"):
            cur["spells_by_level"] = b["spells_by_level"]
        res.warnings.append((where(b), f"folded into {cur['name']} ({why})"))

    out: list[dict] = []
    cur: dict | None = None

    def close() -> None:
        if cur is None:
            return
        if not cur["features"]:
            res.skipped.append((where(cur), "a heading with text and no features under it; not a subclass"))
            return
        got = sorted({f["level"] for f in cur["features"]})
        if not at_subclass_levels(cur):
            res.skipped.append((where(cur), "most of its features are at levels (" + ", ".join(map(str, got[:6]))
                                + f") where a {cls} gains no subclass feature: not a subclass"))
            return
        out.append(cur)
        if style(cur):
            styles.add(style(cur))

    for b in blocks:
        mine = []
        for f in b["features"]:
            if f.get("_owner") and squash(f["_owner"]) in classes:
                res.skipped.append((f"page {f['_page']} ({f['name']})",
                                    f"its level line names the {f['_owner']} class: a class feature, not a subclass's"))
            else:
                mine.append(f)
        if b["features"] and not mine:
            named = ", ".join(sorted({f["_owner"].lower() for f in b["features"]}))
            res.skipped.append((where(b), f"every feature under it names a class ({named}) in its level line: "
                                          "class features, not a subclass"))
            continue
        b["features"] = mine
        if mine and entry is not None and mine[0]["level"] < entry:
            res.skipped.append((where(b), f"its features start at level {mine[0]['level']}, below the class's "
                                          f"subclass level {entry}: class features, not a subclass"))
            continue
        if cur is None:
            cur = b
            continue
        tag, cur_tag = owner(b), owner(cur)
        if tag and cur_tag and _same(tag, cur_tag):
            # both blocks' level lines name one subclass: the same subclass, whatever the headings say
            together, why = True, "its level lines name the same subclass"
        elif peers(b, cur):
            together = False                # e.g. a featureless "Path of ..." before or after a real one
        elif tag and cur_tag:
            together, why = False, ""
        elif not cur["features"]:
            # a subclass's heading is often followed straight away by a sidebar ("Tenets of ..."), which shares
            # a word of its name; a heading with no features followed by an unrelated one wasn't a subclass
            together = shares(b, cur) or (fits(cur) and not fits(b, cur))
            why = "a sidebar after the subclass's heading"
            if not together:
                close()                     # the heading before it isn't a subclass: reported as such
                cur = b
                continue
        elif mine and entry is not None and mine[0]["level"] > entry and at_subclass_levels(b):
            together, why = True, f"its features start above the subclass level {entry}"
        else:
            together, why = short(cur) and not fits(b, cur), "the subclass before it has features at one level only"
        if together:
            fold(cur, b, why)
            continue
        close()
        cur = b
        if entry is None and mine:
            entry = mine[0]["level"]
    close()
    kept = []
    for e in out:
        tag = owner(e)
        if tag and squash(tag) not in classes and _key(tag) != _key(e["name"]):
            res.warnings.append((title(tag), f"named from its features' level lines; the heading read {e['name']}"))
            e["name"] = title(tag)
        back = next((i for i in range(1, len(e["features"]))
                     if e["features"][i]["level"] < e["features"][i - 1]["level"]), None)
        if back is not None and len({f["level"] for f in e["features"][:back]}) < 3:
            # levels that run back before three are reached: a list of options with level prerequisites
            res.skipped.append((where(e), "its features' levels run back and forth (" + ", ".join(
                str(f["level"]) for f in e["features"][:6]) + "): a list of options, not a subclass"))
            continue
        for i in range(1, len(e["features"])):
            if e["features"][i]["level"] < e["features"][i - 1]["level"]:
                cut = e["features"][i:]
                e["features"] = e["features"][:i]
                for f in cut:
                    res.skipped.append((f"page {f['_page']} ({f['name']})",
                                        f"after {e['name']}'s features its levels run back from "
                                        f"{e['features'][-1]['level']} to {cut[0]['level']}; a heading may be "
                                        "missing, so these are left out"))
                break
        for f in e["features"]:
            f.pop("_owner", None)
            f.pop("_page", None)
        try:
            e["index"] = slug(e["name"])
        except Exception as x:             # one unreadable entry can't end the run (review I3)
            res.skipped.append((where(e), failed(x)))
            continue
        e.pop("_page", None)
        e.pop("_group", None)
        kept.append(e)
    return kept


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
