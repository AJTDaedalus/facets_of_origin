"""A rolled table result read as a fight (T7.9): "5 bandits and a wolf" becomes counts of known monsters.

Names are matched whole, longest first, in the singular or plural. Dice still in the text ("2d4 bandits") are
rolled. A counted thing that isn't a known monster is listed, so the GM sees what was left out; counts of time,
distance and money aren't."""
import re

from dmsuite.rules5e.dice import DiceError, roll as roll_dice

MAX_COUNT = 100
NUMBERS = {w: n for n, w in enumerate(
    "a one two three four five six seven eight nine ten eleven twelve".split())} | {"a": 1, "an": 1}
UNITS = set("""foot feet ft mile miles yard yards inch inches round rounds minute minutes min hour hours day days week
    weeks month months year years time times cp sp ep gp pp copper silver gold platinum pound pounds lb lbs dc hp
    ac percent more""".split())
STOP = {"and", "or", "with", "who", "that", "in", "on", "at", "are", "is", "from", "of", "to", "the", "plus", "led",
        "riding", "guarding", "for", "by"}
DICE = re.compile(r"(?<![\w.])(\d{0,2}d\d{1,3})(\s*[+\-−]\s*\d{1,3})?(?![\w])", re.I)
WORD = re.compile(r"\d+(?:,\d{3})+|[^\W_]+(?:['’\-][^\W_]+)*|[.;:!?,\n()]")
# a number straight before one of these measures something, so it isn't how many monsters. The metals are left out:
# "two gold-eyed wolves" is a count
MEASURES = UNITS - {"more", "copper", "silver", "gold", "platinum"}
LABELS = {"dc", "ac", "hp", "cr", "level"}                                       # and straight after one of these
STILL_COUNTS = {("or", x) for x in ("more", "so", "fewer", "less")} | {("of", x) for x in ("the", "these", "those", "them")}
RANGE = re.compile(r"(\d+)\s*[-–—]\s*(\d+)(?![\w])")
MAX_GAP = 2                        # words between a count and the name: "three very hungry wolves"


def _plurals(word: str) -> list[str]:
    out = [word + "s", word + "es"]
    if word.endswith("y"):
        out.append(word[:-1] + "ies")
    if word.endswith("f"):
        out.append(word[:-1] + "ves")
    if word.endswith("fe"):
        out.append(word[:-2] + "ves")
    if word.endswith("man"):
        out.append(word[:-3] + "men")
    if word.endswith("us"):
        out.append(word[:-2] + "i")
    if word.endswith("ouse"):
        out.append(word[:-4] + "ice")
    return out


def words(text: str) -> list[str]:
    return [w.replace("’", "'").casefold() for w in WORD.findall(text)]


def names(monsters: dict[str, str]) -> dict[tuple, str]:
    """{the words of a name, singular or plural: slug}. In "Swarm of Rats" the first word takes the plural."""
    out: dict[tuple, str] = {}
    exact: dict[tuple, str] = {}
    forms: dict[str, list[tuple[str, str]]] = {}

    def add(w: tuple, slug: str) -> None:
        k = w.index("of") - 1 if "of" in w[1:] else len(w) - 1
        for p in _plurals(w[k]):
            out.setdefault((*w[:k], p, *w[k + 1:]), slug)

    def key(name: str) -> tuple:
        return tuple(x for x in words(name) if x not in "().;:!?\n")
    for slug, name in monsters.items():
        w = key(name)
        if not w:
            continue
        exact[w] = slug
        add(w, slug)
        base, comma, form = name.partition(",")
        if comma:
            forms.setdefault(base.strip(), []).append((form.casefold(), slug))
    for base, got in forms.items():            # "3 werewolves" is the hybrid, "a vampire" the vampire form
        want = (base.casefold(), "hybrid")
        got.sort(key=lambda f: next((i for i, x in enumerate(want) if x in f[0]), len(want)))
        w = key(base)
        out.setdefault(w, got[0][1])
        add(w, got[0][1])
    return {**out, **exact}                    # a real name wins over another's plural


def _count(word: str) -> int | None:
    digits = word.replace(",", "")
    if digits.isdecimal():
        return int(digits) if len(digits) <= 6 else None
    m = RANGE.fullmatch(word)
    return int(m.group(1)) if m and len(m.group(1)) <= 6 else NUMBERS.get(word)


def read(text: str, index: dict[tuple, str], rng=None) -> dict:
    """{"monsters": [{"slug", "count"}], "unmatched": [text], "rolled": [{"dice", "total"}]}"""
    rolled = []

    def dice(m):
        expr = re.sub(r"\s", "", m.group(0)).replace("−", "-")
        try:
            total = max(0, roll_dice(expr, rng).total)
        except DiceError:
            return m.group(0)
        rolled.append({"dice": expr, "total": total})
        return str(total)
    toks = words(RANGE.sub(r"\1-\2", DICE.sub(dice, text)))
    # parentheses split nothing in a name: "Werewolf (Hybrid)" is indexed without them
    toks = [t for t in toks if t not in "()"]
    longest = max((len(k) for k in index), default=0)
    counts: dict[str, int] = {}
    unmatched: list[str] = []
    pending: tuple[int, int, str] | None = None            # (count, where, the number as written)
    i = 0

    def drop():
        """The last count found no monster: say so, unless it counts time, distance or money."""
        nonlocal pending
        if pending is None:
            return
        n, at, raw = pending
        pending = None
        if raw in ("a", "an"):
            return
        after = []
        for w in toks[at + 1: at + 4]:
            if w in STOP or w in ".,;:!?\n" or _count(w) is not None:
                break
            after.append(w)
        if after and not UNITS & set(after[:1]):
            unmatched.append(" ".join([raw, *after]))
    while i < len(toks):
        hit = next(((k, index[tuple(toks[i:i + k])]) for k in range(min(longest, len(toks) - i), 0, -1)
                    if tuple(toks[i:i + k]) in index), None)
        if hit:
            k, slug = hit
            n = pending[0] if pending and i - pending[1] <= MAX_GAP + 1 else 1
            if not (pending and i - pending[1] <= MAX_GAP + 1):
                drop()
            if pending and RANGE.fullmatch(pending[2]):          # the low end is used, and the GM is told
                unmatched.append(" ".join([pending[2], *toks[pending[1] + 1:i + k]]))
            pending = None
            if n > 0:
                counts[slug] = min(MAX_COUNT, counts.get(slug, 0) + n)
            i += k
            continue
        w = toks[i]
        n = _count(w)
        if w == "dozen":                                      # "a dozen", "two dozen", "half a dozen"
            by = pending[0] if pending and pending[1] == i - 1 else 1
            half = i > 1 and toks[i - 2] == "half" or i > 0 and toks[i - 1] == "half"
            pending = (6 if half else 12 * by, i, w)
        elif n is not None:
            drop()
            pending = (n, i, w) if not (i and toks[i - 1] in LABELS) else None
        elif pending and pending[1] == i - 1 and tuple(toks[i:i + 2]) in STILL_COUNTS:
            pending = (pending[0], i + 1, pending[2])
            i += 1
        elif w in ".,;:!?\n" or w in STOP or (w in MEASURES and pending and pending[1] == i - 1):
            drop()
        i += 1
    drop()
    return {"monsters": [{"slug": s, "count": n} for s, n in counts.items()], "unmatched": unmatched, "rolled": rolled}
