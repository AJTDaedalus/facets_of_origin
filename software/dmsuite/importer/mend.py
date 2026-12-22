"""Mending scan slips in book text (TASKS T6.32), with a vocabulary drawn from the bundled SRD 5.1 data.

Scanned books come back from text recognition with words broken by spaces ("Perce ption", "non magical"),
letters taken for others ("lnt" for Int, "lhe" for the, "Creatsword"), and numbers split ("5 ,900 XP",
"Sd8" for 5d8). `mend` fixes a line where the fix is plain: pieces are joined when together they make a word
the SRD uses and apart they don't, and a word the SRD doesn't use becomes one it does when a single common
slip (or the same slip throughout the word) explains the difference. Anything else is left as it was.
"""
import json
import re
from collections import Counter
from functools import lru_cache

from dmsuite.compendium.fetch_srd import DATA_DIR

_NUMERIC = str.maketrans({"S": "5", "O": "0", "l": "1", "I": "1"})
WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")
# one slip at a time: what recognition reads, and what was printed
SLIPS = (("l", "i"), ("l", "t"), ("I", "l"), ("I", "i"), ("i", "l"), ("1", "l"), ("1", "i"), ("t", "l"),
         ("f", "t"), ("t", "f"), ("C", "G"), ("c", "e"), ("e", "c"), ("rn", "m"), ("m", "rn"), ("0", "o"),
         ("O", "o"), ("ii", "u"), ("u", "ii"), ("h", "b"), ("b", "h"), ("j", "f"), ("S", "s"), ("5", "s"),
         ("V", "Y"), ("a", "o"), ("o", "a"), ("o", "n"), ("e", "c"), ("ll", "f"), ("J", "l"), ("1", "I"))


def _strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, list):
        for x in v:
            yield from _strings(x)
    elif isinstance(v, dict):
        for k, x in v.items():
            if k not in ("url", "index", "image"):
                yield from _strings(x)


@lru_cache(maxsize=None)
def _counts() -> tuple[Counter, Counter]:
    words: Counter = Counter()
    capital: Counter = Counter()
    for f in sorted(DATA_DIR.glob("5e-SRD-*.json"), key=lambda p: p.name):
        for s in _strings(json.loads(f.read_text(encoding="utf-8"))):
            for w in WORD.findall(s):
                lw = w.lower().replace("’", "'")
                words[lw] += 1
                if w[0].isupper():
                    capital[lw] += 1
    return words, capital


def vocabulary() -> Counter:
    return _counts()[0]


def known(word: str) -> bool:
    return word.lower().replace("’", "'") in vocabulary()


def _fix_word(core: str) -> str:
    """A word the SRD doesn't use, as one it does if one slip (or one slip everywhere) explains it."""
    if len(core) < 3 or known(core) or not re.search(r"[A-Za-z]", core):
        return core
    best, best_n = None, 0
    for bad, good in SLIPS:
        if bad not in core:
            continue
        cands = {core.replace(bad, good)}
        start = 0
        while (i := core.find(bad, start)) >= 0:
            cands.add(core[:i] + good + core[i + len(bad):])
            start = i + 1
        for c in cands:
            n = vocabulary().get(c.lower(), 0)
            if n > best_n and re.fullmatch(r"[A-Za-z]+(?:['’][A-Za-z]+)?", c):
                best, best_n = c, n
    if best and best[0].islower() and _counts()[1][best.lower()] > 0.8 * best_n:
        best = best[0].upper() + best[1:]          # a name the SRD always capitalises ("lgnan" is Ignan)
    return best or core


def _split_punct(tok: str) -> tuple[str, str, str]:
    m = re.fullmatch(r"([^A-Za-z0-9]*)(.*?)([^A-Za-z0-9]*)", tok)
    return m.group(1), m.group(2), m.group(3)


def _merge(tokens: list[str]) -> list[str]:
    """Join runs of two to four tokens that make an SRD word together and not apart."""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        done = False
        for k in (4, 3, 2):
            run = tokens[i:i + k]
            if len(run) < k:
                continue
            lead, _, _ = _split_punct(run[0])
            _, _, trail = _split_punct(run[-1])
            body = "".join(run)[len(lead):len("".join(run)) - len(trail) if trail else None]
            if not re.fullmatch(r"[A-Za-z]+(?:['’][A-Za-z]+)?", body) or not known(body):
                continue
            cores = [_split_punct(t)[1] for t in run]
            if any(not re.fullmatch(r"[A-Za-z'’]+", c) for c in cores):
                continue
            # two real words stay apart ("to day"); a fragment ("Perce ption") joins
            if all(known(c) and len(c) > 2 for c in cores):
                continue
            if all(known(c) for c in cores) and len(body) < 6:
                continue
            out.append(lead + body + trail)
            i += k
            done = True
            break
        if not done:
            out.append(tokens[i])
            i += 1
    return out


def mend(line: str) -> str:
    """A line with the scan's slips fixed. Runs of three or more spaces (narrow columns, tables) are kept, and
    the text between them mended on its own."""
    if not line.strip():
        return line
    parts = re.split(r"(\s{3,})", line)
    if len(parts) > 1:
        return "".join(p if not p.strip() else _mend(p) for p in parts)
    return _mend(line)


def _mend(line: str) -> str:
    if not line.strip():
        return line
    indent = line[:len(line) - len(line.lstrip())]
    s = line.strip()
    s = re.sub(r"(\d)\s*,\s*(\d{3})\b", r"\1,\2", s)              # "5 ,900" is 5,900
    s = re.sub(r"(?<![A-Za-z])[lI](?=\s?d\d)", "1", s)            # "l d6" is 1d6
    # digits read as letters inside numbers and dice: "1S", "4SO", "lld8", "Sd6"
    s = re.sub(r"(?<![A-Za-z])([0-9SOlI]*\d[0-9SOlI]*|[SOlI]{1,3}(?=d\d))(?:(d)([0-9SOlI]+))?(?![A-Za-z])",
               lambda m: m.group(0).translate(_NUMERIC), s)
    s = re.sub(r"(?<![A-Za-z])([0-9SOlI]+)(d)([0-9SOlI]+)(?![A-Za-z])", lambda m: m.group(0).translate(_NUMERIC), s)
    # and a number that is all slips where only a number can stand: "fly SO ft.", "(SO XP)", "(- S)"
    s = re.sub(r"(?<![A-Za-z])([SOlI]{1,3})(?=\s?(?:ft\b|XP\b))", lambda m: m.group(1).translate(_NUMERIC), s)
    s = re.sub(r"(?<![A-Za-z'’])([0-9SOlIi|]{1,3})(?=\s(?:bonus\s)?(?:actions?|reactions?|minutes?|hours?|rounds?|days?|"
               r"feet|foot|miles?|turns?|years?|weeks?)\b)",
               lambda m: m.group(1).translate(_NUMERIC).replace("i", "1").replace("|", "1")
               if any(c.isdigit() for c in m.group(1)) or len(m.group(1)) == 1 and m.group(1) in "lIi|"
               or re.fullmatch(r"[0-9SOlI]{2,3}", m.group(1)) and m.group(1)[0] in "lIS0123456789" else m.group(1), s)
    s = re.sub(r"\bup\s+[l1I]o\b", "up to", s)
    s = re.sub(r"(\([+\-−–]\s?)([SOlI]{1,2})(?=\))", lambda m: m.group(1) + m.group(2).translate(_NUMERIC), s)
    s = re.sub(r"\((\d+)\s*[^\w\s(]?[jJfIl|!1]?\s*(Day|Turn|day|turn)\b", r"(\1/\2", s)   # "(3jDay)" is (3/Day)
    s = re.sub(r"\b(\d+d)\s(\d+)\b", r"\1\2", s)                  # "3d 10" is 3d10
    tokens = _merge(s.split())
    fixed = []
    for t in tokens:
        lead, core, trail = _split_punct(t)
        if lead and lead[-1] in "/]![|" and re.fullmatch(r"[a-z]{2,}", core) and not known(core):
            # a letter read as a mark: "/ire" is fire, "]f" is If
            for c in "flIi":
                if known(c + core):
                    lead, core = lead[:-1], (c.upper() if c == "i" and not lead[:-1] else c) + core
                    break
        if re.fullmatch(r"[A-Za-z0-9]+", core) and re.search(r"[A-Za-z]", core) and not re.fullmatch(
                r"\d+d\d+|\d+(?:st|nd|rd|th)|\d+ft", core):
            core = _fix_word(core)
        fixed.append(lead + core + trail)
    return indent + " ".join(fixed)
