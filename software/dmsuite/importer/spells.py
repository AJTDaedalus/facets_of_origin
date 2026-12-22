"""2014-style spell entries into the SRD spell shape (TASKS T6.34).

An entry is a name, a level-and-school line ("2nd-level evocation", "Evocation cantrip", with "(ritual)" when
it is one), then Casting Time, Range, Components and Duration, then the text with any "At Higher Levels."
paragraph. From the text come the damage dice and type, the saving throw and whether a success halves it,
and a melee or ranged spell attack, where the text says them plainly. Class lists ("WIZARD SPELLS", then
names under level headings) anywhere in the same text give each spell its classes.
"""
import difflib
import json
import re
from functools import lru_cache

from dmsuite.compendium.fetch_srd import DATA_DIR
from dmsuite.importer.mend import known, mend
from dmsuite.importer.monsters import damage_type, is_heading
from dmsuite.importer.text import Line, Result, clean, failed, join, loose, slug, squash, title

SCHOOLS = ("abjuration", "conjuration", "divination", "enchantment", "evocation", "illusion", "necromancy",
           "transmutation")
LEVEL_LINE = re.compile(r"^\s*(\d)\s*(?:st|nd|rd|th)\s*[-—–.]?\s*level\s+([A-Za-z]+)\s*(\(\s*ritual\s*\))?\s*$", re.I)
CANTRIP_LINE = re.compile(r"^\s*([A-Za-z]+)\s+cantrip\s*$", re.I)
FIELDS = (("casting_time", "Casting Time"), ("range", "Range"), ("components", "Components"),
          ("duration", "Duration"))
ABILITIES = {"strength": "str", "dexterity": "dex", "constitution": "con", "intelligence": "int",
             "wisdom": "wis", "charisma": "cha"}


@lru_cache(maxsize=None)
def _classes() -> dict:
    return {c["index"]: c["name"] for c in json.loads((DATA_DIR / "5e-SRD-Classes.json").read_text(encoding="utf-8"))}


def _school(word: str) -> str | None:
    w = squash(word)
    for s in SCHOOLS:
        if w == s or (len(w) >= 6 and (s.startswith(w[:6]) or w.startswith(s[:6]))):
            return s
    return None


def _fuzzy_school(letters: str) -> str | None:
    if not letters:
        return None
    got = difflib.get_close_matches(letters, SCHOOLS, n=1, cutoff=0.6)
    return got[0] if got else None


ORDINALS = {"st": 1, "nd": 2, "rd": 3}


def level_line(text: str) -> tuple[int | None, str, bool] | None:
    """The level-and-school line, read loosely because scans garble it ("2nd-leveI abjuration",
    "lst.level enchantment", "Neeromaneyeantrip")."""
    m = LEVEL_LINE.match(text)
    if m and _school(m.group(2)):
        return int(m.group(1)), _school(m.group(2)), bool(m.group(3))
    m = CANTRIP_LINE.match(text)
    if m and _school(m.group(1)):
        return 0, _school(m.group(1)), False
    t = text.strip()
    if not t or len(t) > 45:
        return None
    low = t.lower()
    ritual = bool(re.search(r"\(\s*r[il1]tua", low))
    core = re.sub(r"\(.*$", "", low)
    letters = re.sub(r"[^a-z]", "", core)
    for sc in SCHOOLS:
        if difflib.SequenceMatcher(None, letters[:len(sc)], sc).ratio() >= 0.8:
            rest = letters[len(sc):]
            if 5 <= len(rest) <= 9 and difflib.SequenceMatcher(None, rest, "cantrip").ratio() >= 0.65:
                return 0, sc, ritual
    lv = re.search(r"[/|il1\[f]\s*e\s*v\s*e\s*[il1j|\]\}f]|level", core)
    if not lv or lv.start() > 9:
        return None
    school = _fuzzy_school(re.sub(r"[^a-z]", "", core[lv.end():]))
    pre = re.sub(r"[\s.\-~,—–]", "", core[:lv.start()])
    digit = re.search(r"[2-9]", pre)
    suffix = re.search(r"(st|nd|rd|th|s)$", re.sub(r"[^a-z]", "", pre))
    if digit:
        level = int(digit.group(0))
    elif re.match(r"[1l/|i]", pre) or (suffix and suffix.group(1) in ("st", "s")):
        level = 1
    elif suffix and suffix.group(1) in ORDINALS:
        level = ORDINALS[suffix.group(1)]
    else:
        level = None          # the level is there but unreadable; a class list may give it
    return (level, school, ritual) if school else None


def _field(text: str) -> tuple[str, str] | None:
    for key, label in FIELDS:
        m = re.match(r"\s*" + loose(label) + r"\s*[:;]\s*", text, re.I)
        if m:
            return key, text[m.end():]
    return None


def _starts(lines: list[Line]) -> list[int]:
    out = []
    for i, ln in enumerate(lines):
        if not level_line(ln.text):
            continue
        ahead = [x.text for x in lines[i + 1:i + 5] if x.text.strip()][:2]
        if any((_field(a) or ("", ""))[0] == "casting_time" for a in ahead):
            out.append(i)
    return out


def heading_name(t: str) -> str:
    """A name set in capitals, with the scan's slips undone: a lone lowercase "or" among capitals is OF, and
    letters spaced apart ("B I N D", "WIN D") close up where they make a word."""
    t = re.sub(r"\s{2,}", " ", t.strip())
    if sum(c.isupper() for c in t) > 0.6 * sum(c.isalpha() for c in t):
        t = re.sub(r"(?<=[A-Z] )or(?= [A-Z])", "OF", t)
    toks = t.split()
    out: list[str] = []
    for tok in toks:
        if out and (len(tok) <= 2 or len(out[-1]) <= 1) and tok.isalpha() and out[-1].isalpha() and \
                (known(out[-1] + tok) or len(tok) == 1 and len(out[-1]) == 1):
            out[-1] += tok
        else:
            out.append(tok)
    return title(" ".join(out))


def _name_before(lines: list[Line], i: int) -> tuple[str | None, int]:
    for j in range(i - 1, max(-1, i - 5), -1):
        t = lines[j].text.strip()
        if not t:
            continue
        parts = [p for p in re.split(r"\s{6,}", t) if p]
        if len(parts) > 1 and is_heading(parts[0]) and len(re.sub(r"\s+", " ", t)) > 50:
            t = parts[0]                     # a stray from the other column set on the same line
        t = re.sub(r"\s{2,}", " ", t).rstrip(".") if is_heading(t.rstrip(".")) else t
        if len(t) < 50 and not t.endswith((".", ",")) and (is_heading(t) or t.istitle()):
            return heading_name(t), j
        break
    return None, i


FIELD_WORDS = ("action", "actions", "bonus", "reaction", "minute", "minutes", "hour", "hours", "round", "rounds",
               "day", "days", "up", "to", "until", "dispelled", "triggered", "or", "concentration", "instantaneous",
               "special", "self", "touch", "sight", "unlimited", "feet", "foot", "mile", "miles", "radius", "cone",
               "line", "sphere", "cube", "hemisphere", "which", "you", "take", "when", "a", "an", "of", "the")


def _snap(word: str) -> str:
    if not word.isalpha() or word.lower() in FIELD_WORDS or len(word) < 4:
        return {"lo": "to", "Lo": "To"}.get(word, word)
    got = difflib.get_close_matches(word.lower(), FIELD_WORDS, n=1, cutoff=0.6)
    if not got:
        return word
    return got[0].capitalize() if word[:1].isupper() else got[0]


def _value(text: str) -> str:
    """A header field's value with the scan's slips in it fixed."""
    t = re.split(r"\s+PART\s+\d", mend(text))[0].replace("fee!", "feet")
    t = re.sub(r"(?<![A-Za-z0-9])[I1l]\s?[O0o](?=-foot|\s?feet)", "10", t)
    t = clean(t)
    if not re.search(r",\s*which", t):      # the trigger after a reaction's time is prose; leave it be
        t = clean(mend(re.sub(r"[A-Za-z]+", lambda m: _snap(m.group(0)), t)))
    t = re.sub(r"(\d)\s+feel\b", r"\1 feet", t)
    t = re.sub(r"(?<![A-Za-z])!(?=[a-z])", "I", t)
    if squash(t) == "self":
        t = "Self"
    t = re.sub(r"^\s*Se\s*[iI1l]\s*f\b", "Self", t)
    t = t.rstrip(".") if not t.endswith("..") else t
    return t[:1].upper() + t[1:] if t else t


def _components(text: str) -> tuple[list[str], str | None]:
    t = clean(text)
    material = None
    m = re.search(r"\((.*)\)\s*$", t)
    head = t[:m.start()] if m else t
    if m:
        material = clean(m.group(1))
        material = material[:1].upper() + material[1:]
        if not material.endswith("."):
            material += "."
    comps = []
    for part in re.findall(r"[A-Za-z0-9$]+", head):
        p = part.strip().upper()
        p = {"8": "S", "5": "S", "$": "S"}.get(p, p)
        if p in ("V", "S", "M") and p not in comps:
            comps.append(p)
    return comps, material


def _duration(text: str) -> tuple[str, bool]:
    t = clean(text)
    m = re.match(r"Concentration\s*[,.;]\s*(.*)", t, re.I)
    if m:
        d = m.group(1)
        return d[:1].upper() + d[1:], True
    return t, False


DICE = re.compile(r"\b(\d+d\d+(?:\s*[+−-]\s*\d+)?)\s+(?:points?\s+of\s+)?([a-z]+)\s+damage", re.I)
# "2d6 fire damage and 1d6 cold damage": dealt together, so both are kept (T7.16)
ALSO = re.compile(r"\s*,?\s*(?:and|plus)\s+(?:another\s+|an\s+(?:additional|extra)\s+)?"
                  r"(\d+d\d+(?:\s*[+−-]\s*\d+)?)\s+(?:points?\s+of\s+)?([a-z]+)\s+damage", re.I)
SAVE = re.compile(r"\b(Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma)\s+saving\s+throw"
                  r"|saving\s+throw\s+of\s+(Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma)", re.I)


def _mechanics(level: int, desc: str) -> dict:
    out: dict = {}
    m = DICE.search(desc)
    t = damage_type(m.group(2)) if m else None
    dice = re.sub(r"\s+", "", m.group(1)).replace("−", "-") if m and t else None
    if not t:
        # "takes 20 radiant damage", "takes fire damage equal to...", "2d8 cold or fire damage"
        for pat in (r"\b\d+\s+([a-z]+)\s+damage", r"\btakes?\s+([a-z]+)\s+damage",
                    r"\b\d+d\d+\s+([a-z]+)\s+or\s+[a-z]+\s+damage"):
            f = re.search(pat, desc, re.I)
            if f and damage_type(f.group(1)):
                t = damage_type(f.group(1))
                d = re.search(r"\b\d+d\d+\b", desc)
                dice = d.group(0) if d else None
                break
    if t:
        key = "damage_at_character_level" if level == 0 else "damage_at_slot_level"
        parts, end = [(t, dice)], m.end() if m and damage_type(m.group(2)) else None
        while end is not None and (more := ALSO.match(desc, end)):
            kind = damage_type(more.group(2))
            if kind is None or kind in [k for k, _ in parts]:
                break
            parts.append((kind, re.sub(r"\s+", "", more.group(1)).replace("−", "-")))
            end = more.end()
        out["damage"] = [{"damage_type": {"index": k, "name": k.title(), "url": f"/api/2014/damage-types/{k}"},
                          **({key: {"1" if level == 0 else str(level): n}} if n else {})} for k, n in parts]
    s = SAVE.search(desc)
    if s:
        ab = ABILITIES[(s.group(1) or s.group(2)).lower()]
        out["dc"] = {"dc_type": {"index": ab, "name": ab.upper(), "url": f"/api/2014/ability-scores/{ab}"},
                     "dc_success": "half" if re.search(r"half\s+as\s+much", desc, re.I) else "none"}
    a = re.search(r"\b(melee|ranged)\s+spell\s+attack", desc, re.I) or \
        re.search(r"\bmakes?\s+an?\s+(melee|ranged)\s+attack", desc, re.I)
    if a:
        out["attack_type"] = a.group(1).lower()
    return out


LONG_LINE = 400                    # no narrow column of names runs this wide


def _subcolumns(texts: list[str]) -> list[str]:
    """A column holding narrower columns of names (a spell list set four across a page), read one narrow
    column at a time. A narrow column starts where many lines have text start after a run of spaces."""
    filled = [t for t in texts if t.strip()]
    if len(filled) < 6:
        return texts
    starts: dict[int, int] = {}
    for t in filled:
        if len(t) > LONG_LINE:
            continue
        for m in re.finditer(r"(?:^|\s{3,})(\S)", t):
            starts[m.start(1)] = starts.get(m.start(1), 0) + 1
    xs: list[int] = []
    for x in sorted(starts, key=lambda x: -starts[x]):
        if starts[x] < max(3, 0.2 * len(filled)):
            break
        if all(abs(x - y) > 6 for y in xs):
            xs.append(x)
    xs = sorted(x for x in xs if x > 0)
    if not xs:
        return texts
    cols: list[list[str]] = [[] for _ in range(len(xs) + 1)]
    for t in texts:
        if len(t) > LONG_LINE:            # a damaged page's run-on line stays whole (review N8)
            cols[0].append(t.strip())
            continue
        cuts = [0]
        for x in xs:
            # cut at the run of spaces nearest the narrow column's start
            best = None
            for m in re.finditer(r"\s{2,}", t):
                if abs(m.end() - x) <= 4 and (best is None or abs(m.end() - x) < abs(best - x)):
                    best = m.end()
            cuts.append(best if best is not None and best > cuts[-1] else max(cuts[-1], min(x, len(t))))
        cuts.append(len(t))
        for k in range(len(cols)):
            cols[k].append(t[cuts[k]:cuts[k + 1]].strip())
    return [c for col in cols for c in col]


def _whole_page(lines: list[Line]) -> list[str]:
    left = {ln.row: ln.text for ln in lines if ln.col == 0}
    right = {ln.row: ln.text for ln in lines if ln.col == 1}
    if not right:
        return [ln.text for ln in lines]
    width = max((len(t) for t in left.values()), default=0) + 6
    return [left.get(r, "").ljust(width) + right.get(r, "") for r in sorted(set(left) | set(right))]


def _class_lists(lines: list[Line]) -> dict[str, list[tuple[str, int | None]]]:
    """Each class's spell list as squashed names, from "<CLASS> SPELLS" headings to the next heading of the
    kind or the first spell entry. Spell lists are often set in narrow columns, read one at a time."""
    classes = _classes()
    out: dict[str, list[str]] = {}
    current = None
    list_level: int | None = None
    stream: list[str] = []
    group: list[str] = []
    key = None
    # each page put back together side by side, so a list set three or four across reads column by column
    for ln in lines + [Line(-1, "", 0, 0)]:
        if ln.page != key:
            stream += _subcolumns(_whole_page(group))
            group, key = [], ln.page
        group.append(ln)
    for t in stream:
        t = t.strip()
        m = re.fullmatch(r"(?:Additional\s+)?([A-Za-z]+)\s+Spells?(?:\s+List)?", t, re.I)
        if m and is_heading(t) and slug(m.group(1)) in classes:
            current = slug(m.group(1))
            list_level = None
            out.setdefault(current, [])
            continue
        if current is None:
            continue
        lh = re.fullmatch(r"'?(\S{1,4})\s*LEVEL", t, re.I)
        if re.match(r"cantrips?\b", t, re.I):
            list_level = 0
            continue
        if lh:
            d = re.search(r"[1-9]", lh.group(1).replace("I", "1").replace("l", "1"))
            list_level = int(d.group(0)) if d else None
            continue
        if _field(t) or len(t) > 45 or re.search(r"[a-z]\.$", t) or (
                is_heading(t) and not re.search(r"level|cantrip", t, re.I) and len(t.split()) > 4):
            current = None
            continue
        out[current].append((re.sub(r"\s*\(.*$", "", t), list_level))
    return {k: [(squash(x), lv) for x, lv in v if squash(x)] for k, v in out.items()}


def _resolve(entries: list[tuple[str, int | None]], keys: set[str]) -> dict[str, int | None]:
    """A class list's entries as the spells they name, with the level heading each sits under: exact, else
    the one close spelling (a scan slip), else two entries run together (a name wrapped onto a second line)."""
    out: dict[str, int | None] = {}
    by_len: dict[int, list[str]] = {}
    for k in keys:
        by_len.setdefault(len(k), []).append(k)

    def close(e: str) -> str | None:
        if e in keys:
            return e
        near = [k for n in range(len(e) - 2, len(e) + 3) for k in by_len.get(n, [])]
        got = difflib.get_close_matches(e, near, n=1, cutoff=0.8)
        return got[0] if got else None

    i = 0
    while i < len(entries):
        (e, lv) = entries[i]
        hit = close(e)
        if i + 1 < len(entries):
            two = close(e + entries[i + 1][0])
            if two and (not hit or len(two) > len(hit) + 2):
                out[two] = lv
                i += 2
                continue
        if hit:
            out[hit] = lv
        i += 1
    return out


RAW_HEAD = re.compile(r"^(?:ADDITIONAL\s+)?([A-Z]+)\s+SPELLS?\b")
RAW_LEVEL = re.compile(r"^(?:CANTRIPS?\b.*|\S{1,4}\s+L\S{3,4}(?:\s+\S{1,4}\s+L\S{3,4})*)$")


@lru_cache(maxsize=None)
def _srd_spell_keys() -> frozenset:
    """The SRD's spell names, squashed: a name on a raw list that isn't in the book (another book's spell)
    still counts as a whole name, so its parts can't match a shorter spell."""
    return frozenset(squash(e["name"]) for e in json.loads((DATA_DIR / "5e-SRD-Spells.json").read_text(encoding="utf-8")))


def raw_class_lists(raw: str, keys: set[str]) -> dict[str, set[str]]:
    """The class lists in `pdftotext -raw` text (T6.59), for the spells whose squashed names are `keys`.

    Raw text keeps lists the layout text loses, but in stored order: a list's heading, a short preamble, then
    level headings ("1ST LEVEL", or two side by side) and names, sometimes two to a line or one wrapped onto
    the next. So a list runs from its class heading's first level heading to the next line in capitals or
    the next long line. A spell is on it only when its whole name is read there, after case, spacing and a
    hyphen at a line's end are set aside (review J3): a line that is the name, a name wrapped onto one or two
    more lines, or a line holding two whole names (the second may wrap). A name inside a longer one ("True
    ..."), or the end of one line and the start of the next, is never a match."""
    classes = _classes()
    vocab = set(keys) | _srd_spell_keys()
    out: dict[str, set[str]] = {}
    current, started = None, False
    items: list[list[str]] = []
    for ln in raw.split("\n"):
        t = ln.replace("\f", "").strip()
        m = RAW_HEAD.match(t)
        if m and slug(m.group(1)) in classes:
            current, started = slug(m.group(1)), False
            items.append([current])
            continue
        if current is None or not t:
            continue
        if t.upper() == t and RAW_LEVEL.match(t):
            started = True
            items[-1].append("")                 # a level heading: no name runs across it
            continue
        if not started:
            continue
        letters = [c for c in t if c.isalpha()]
        if len(t) > 45 or (len(letters) > 3 and all(c.isupper() for c in letters)):
            current = None
            continue
        items[-1].append(re.sub(r"\s*\(.*$", "", t))
    for run in items:
        cls, lines = run[0], run[1:]
        found: set[str] = set()
        i = 0
        while i < len(lines):
            used = _whole_names(lines, i, vocab)
            if used is None:
                i += 1
                continue
            n, names = used
            found |= {k for k in names if k in keys}
            i += n
        for k in found:
            out.setdefault(k, set()).add(cls)
    return out


def _whole_names(lines: list[str], i: int, vocab: set[str]) -> tuple[int, list[str]] | None:
    """The whole names starting at line `i` and how many lines they take, or None: the line itself, the line
    wrapped onto one or two more, two names on the line, or two names with the second wrapped."""
    def sq(parts) -> str:
        return squash("".join(parts))
    if not lines[i]:
        return None
    if sq(lines[i:i + 1]) in vocab:
        return 1, [sq(lines[i:i + 1])]
    for n in (2, 3):
        part = lines[i:i + n]
        if len(part) == n and all(part) and sq(part) in vocab:
            return n, [sq(part)]
    words = lines[i].split()
    nxt = lines[i + 1] if i + 1 < len(lines) else ""
    for cut in range(1, len(words)):
        a, b = sq(words[:cut]), sq(words[cut:])
        if a in vocab and b in vocab:
            return 1, [a, b]
        if a in vocab and nxt and squash(" ".join(words[cut:]) + nxt) in vocab:
            return 2, [a, squash(" ".join(words[cut:]) + nxt)]
    return None


def parse(lines: list[Line], raw: str | None = None) -> Result:
    """The spells in the text. `raw` is the same book through `pdftotext -raw`, read for class lists when the
    layout text leaves a spell on none (T6.59); it never changes a class the layout text read."""
    res = Result()
    starts = _starts(lines)
    names = [_name_before(lines, i) for i in starts]
    lists = _class_lists(lines)
    seen: set[str] = set()
    for n, i in enumerate(starts):
        name, _ = names[n]
        where = f"page {lines[i].page}" + (f" ({name})" if name else "")
        try:
            if not name:
                res.skipped.append((where, "no name above the spell"))
                continue
            level, school, ritual = level_line(lines[i].text)
            stop = names[n + 1][1] if n + 1 < len(starts) else len(lines)
            fields: dict[str, str] = {}
            body: list[str] = []
            last = None
            for ln in lines[i + 1:stop]:
                t = ln.text
                f = _field(t) if len(fields) < 4 else None
                if f and f[0] not in fields:
                    last = f[0]
                    fields[last] = f[1]
                    continue
                if len(fields) < 4 and last and t.strip():
                    fields[last] = join([fields[last], t.strip()])
                    continue
                if len(fields) == 4 and is_heading(t.strip()) and body:
                    if re.fullmatch(r"[A-Za-z]+\s+Spells?", t.strip(), re.I) or \
                            re.match(r"(CHAPTER|APPENDIX)\b", t.strip(), re.I):
                        break
                if sum(1 for b in body if b.strip()) >= 120:
                    break                        # no spell runs this long; the rest is another part of the book
                body.append(t)
            missing = [label for key, label in FIELDS if key not in fields]
            if missing:
                res.skipped.append((where, f"no {missing[0]} line"))
                continue
            text = "\n".join(body)
            paras = _paragraphs(body)
            higher = [p for p in paras if re.match(r"At\s+H\S{3,6}\s+Leve\S{0,2}\s*\.", p, re.I)]
            desc = [p for p in paras if p not in higher]
            comps, material = _components(fields["components"])
            duration, conc = _duration(_value(fields["duration"]))
            data: dict = {
                "name": name, "level": level,
                "school": {"index": school, "name": school.title(), "url": f"/api/2014/magic-schools/{school}"},
                "casting_time": _value(fields["casting_time"]), "range": _value(fields["range"]),
                "components": comps, "duration": duration, "concentration": conc, "ritual": ritual,
                "desc": desc,
            }
            if material:
                data["material"] = material
            if higher:
                data["higher_level"] = [re.sub(r"^At\s+H\S{3,6}\s+Leve\S{0,2}\s*\.\s*", "", h, flags=re.I) for h in higher]
            data.update(_mechanics(level, " ".join(desc)))
            key = squash(name)
            data["_key"], data["_where"] = key, where
            s = slug(name)
            if s in seen:
                res.skipped.append((where, "a second spell with this name"))
                continue
            seen.add(s)
            data["index"] = s
            del text
            res.entries.append(data)
        except Exception as e:             # one unreadable entry can't end the run (review I3)
            res.skipped.append((where, failed(e)))
    keys = {e["_key"] for e in res.entries}
    members = {c: _resolve(v, keys) for c, v in lists.items()}
    for e in res.entries:
        e["classes"] = [{"index": c, "name": _classes()[c], "url": f"/api/2014/classes/{c}"}
                        for c in sorted(members) if e["_key"] in members[c]]
    from_raw = raw_class_lists(raw, keys) if raw else {}
    # a class whose list the layout text read (it names a spell of this book) keeps that reading; the raw
    # lists add a class only where the layout text had no list, or to a spell it left on no list at all
    read = {c for c, m in members.items() if m}
    for e in res.entries:
        key, where = e.pop("_key"), e.pop("_where")
        had = {c["index"] for c in e["classes"]}
        raw_cls = from_raw.get(key, set())
        add = raw_cls - had if not had else {c for c in raw_cls - had if c not in read}
        if add:
            e["classes"] = [{"index": c, "name": _classes()[c], "url": f"/api/2014/classes/{c}"}
                            for c in sorted(had | add)]
            res.warnings.append((where, ("classes read from the raw text's lists (pdftotext -raw): " if not had
                                         else "added ") + ", ".join(sorted(add))
                                 + ("" if not had else " from the raw text's lists (pdftotext -raw)")))
        for c in sorted(raw_cls - had - add):
            res.warnings.append((where, f"the raw text's {c} list names it but the layout text's doesn't; left "
                                        "as the layout text read it"))
        if not e["classes"] and (lists or from_raw):
            res.warnings.append((where, "not on any class list in this text"))
        if e["level"] is None:
            got = {members[c][key] for c in members if members[c].get(key) is not None}
            if len(got) == 1:
                e["level"] = got.pop()
                for d in e.get("damage", []):
                    if "None" in d.get("damage_at_slot_level", {}):
                        dice = d.pop("damage_at_slot_level")["None"]
                        d["damage_at_character_level" if e["level"] == 0 else "damage_at_slot_level"] = \
                            {"1" if e["level"] == 0 else str(e["level"]): dice}
                res.warnings.append((where, "the level was unreadable; taken from the class lists"))
    bad = [e for e in res.entries if e["level"] is None]
    res.skipped += [(f"{e['name']}", "the level is unreadable") for e in bad]
    res.entries = [e for e in res.entries if e["level"] is not None]
    return res


def _paragraphs(body: list[str]) -> list[str]:
    """The text as paragraphs: a new one where a line is indented past the one before it, after a blank line
    that follows a full stop, or at "At Higher Levels."."""
    paras: list[list[str]] = []
    prev, prev_ind = None, 0
    for ln in body:
        t = ln.rstrip()
        if not t.strip():
            prev = "" if prev is not None else None
            continue
        ind = len(t) - len(t.lstrip())
        new = (not paras or re.match(r"\s*At\s+H\S{3,6}\s+Leve\S{0,2}\s*\.", t, re.I)
               or (prev is not None and prev != "" and ind > prev_ind + 1)
               or (prev == "" and paras and re.search(r"[.:!?]['’\"]?$", paras[-1][-1])))
        if new:
            paras.append([t])
        else:
            paras[-1].append(t)
        prev, prev_ind = t, ind
    return [join(p) for p in paras if join(p)]
