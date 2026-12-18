"""Roll tables (TASKS T4.5, DECISIONS P4-D3).

Tables come from three places, and none of them is copied into the suite:

- the campaign pack's `tables/**/*.yaml`:

      name: Dwarf names          # optional; the file's name otherwise
      die: pick                  # `pick` for a weighted list, or dice such as d8, 2d6, d100
      entries:
        - Brottor                # a plain entry (weight 1 for `pick`)
        - {text: Dain, weight: 3}
        - {range: 1-3, text: Fog}     # dice tables give every entry a range

- Markdown tables in the setting book, read in place, whose first header cell is a die (`d8`, `d%`, `2d6`)
  and whose first column holds ranges (`1-3`, `01–20`, `7`, `91-00`);
- the same kind of table inside the SRD's rule sections (the madness tables, for one).

An entry may hold inline dice, `[[2d6]]`, and a reference to another table, `{{table:names/dwarf}}`, which is
looked up by id, then as a pack table's path, then by name. Nesting stops at depth five, and a loop stops
where it starts. Rolls happen on the server, so a secret roll never reaches a player.
"""
import random
import re
from dataclasses import dataclass, field

from dmsuite.rules5e.dice import DiceError, bounds
from dmsuite.rules5e.dice import roll as roll_dice

MAX_DEPTH = 5
MAX_ROWS = 1000
MAX_TEXT = 2000
DIE_HEAD = re.compile(r"^\s*(\d*)d(\d+|%)\s*$", re.I)
RANGE = re.compile(r"^(\d{1,4})(?:\s*-\s*(\d{1,4}))?$")
DASHES = re.compile(r"[‒–—―−]")
INLINE_DICE = re.compile(r"\[\[([^\[\]]{1,60})\]\]")
NESTED = re.compile(r"\{\{\s*table\s*:\s*([^{}]{1,200}?)\s*\}\}")
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")


class TableError(ValueError):
    pass


@dataclass
class Row:
    lo: int
    hi: int
    text: str
    weight: int = 1


@dataclass
class RollTable:
    id: str
    name: str
    source: str                  # pack, book or srd
    die: str                     # dice notation, or "pick"
    rows: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    broken: bool = False

    @property
    def ok(self) -> bool:
        return not self.broken and bool(self.rows)

    def summary(self) -> dict:
        return {"id": self.id, "name": self.name, "source": self.source, "die": self.die, "rows": len(self.rows),
                "ok": self.ok, "problems": self.problems}

    def as_json(self) -> dict:
        return {**self.summary(), "entries": [{"lo": r.lo, "hi": r.hi, "text": r.text, "weight": r.weight}
                                              for r in self.rows]}


def parse_range(cell: str, top: int) -> tuple[int, int] | None:
    """`6`, `1-3`, `01–20`, `91-00`. `00` is 100, and only on a die that reaches 100."""
    s = DASHES.sub("-", cell.replace("*", "").strip())
    m = RANGE.match(s)
    if not m:
        return None

    def num(x: str) -> int | None:
        if x == "00":
            return 100 if top == 100 else None
        return int(x)
    lo = num(m.group(1))
    hi = num(m.group(2)) if m.group(2) is not None else lo
    if lo is None or hi is None or hi < lo:
        return None
    return lo, hi


def _die(head: str) -> str | None:
    m = DIE_HEAD.match(head)
    if not m:
        return None
    n, sides = m.group(1) or "1", m.group(2)
    sides = "100" if sides == "%" else sides
    return f"d{sides}" if n == "1" else f"{n}d{sides}"


def _check(t: RollTable) -> RollTable:
    """Rows must sit inside the die's range and not overlap; a gap is allowed and reported."""
    if t.die == "pick":
        if not t.rows:
            t.problems.append("the table has no entries")
            t.broken = True
        return t
    try:
        lo, hi = bounds(t.die)
    except DiceError as e:
        t.problems.append(f"the die {t.die!r} can't be used: {e}")
        t.broken = True
        return t
    if not t.rows:
        t.problems.append("the table has no rows")
        t.broken = True
        return t
    rows = sorted(t.rows, key=lambda r: r.lo)
    for r in rows:
        if r.lo < lo or r.hi > hi:
            t.problems.append(f"row {r.lo}-{r.hi} is outside {t.die} ({lo}-{hi})")
            t.broken = True
    for a, b in zip(rows, rows[1:]):
        if b.lo <= a.hi:
            t.problems.append(f"rows {a.lo}-{a.hi} and {b.lo}-{b.hi} overlap")
            t.broken = True
    if not t.broken and hi - lo <= 10000:
        covered = set()
        for r in rows:
            covered.update(range(r.lo, r.hi + 1))
        missing = [n for n in range(lo, hi + 1) if n not in covered]
        if missing:
            shown = ", ".join(map(str, missing[:10])) + (" …" if len(missing) > 10 else "")
            t.problems.append(f"no row for {shown}")
    return t


# --- Markdown ------------------------------------------------------------------------------------------------

def _cells(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    parts = re.split(r"(?<!\\)\|", s)
    return [p.replace("\\|", "|").strip() for p in parts]


def _is_separator(line: str) -> bool:
    cells = _cells(line)
    return bool(cells) and all(re.fullmatch(r":?-+:?", c.replace(" ", "")) for c in cells)


def from_markdown(text: str, id_prefix: str, default_name: str, source: str) -> list[RollTable]:
    """Every rollable table in a Markdown text, named after the nearest heading above it."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    out, heading, used, k, i = [], None, {}, 0, 0
    while i < len(lines):
        line = lines[i]
        h = HEADING.match(line)
        if h:
            heading = h.group(2).strip()
            i += 1
            continue
        if line.lstrip().startswith("|") and i + 1 < len(lines) and _is_separator(lines[i + 1]):
            head = _cells(line)
            body = []
            j = i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                body.append(_cells(lines[j]))
                j += 1
            i = j
            die = _die(head[0]) if head else None
            if die is None:
                continue
            k += 1
            name = heading or default_name
            used[name] = used.get(name, 0) + 1
            if used[name] > 1:
                name = f"{name} ({used[name]})"
            t = RollTable(id=f"{id_prefix}/{k}", name=name[:120], source=source, die=die)
            try:
                top = bounds(die)[1]
            except DiceError:
                top = 0
            for cells in body[:MAX_ROWS]:
                rng = parse_range(cells[0], top) if cells else None
                if rng is None:
                    t.problems.append(f"can't read {cells[0] if cells else '(empty)'!r} as a range")
                    continue
                rest = "; ".join(c for c in cells[1:] if c)
                t.rows.append(Row(rng[0], rng[1], rest[:MAX_TEXT]))
            out.append(_check(t))
            continue
        i += 1
    return out


# --- YAML ----------------------------------------------------------------------------------------------------

def from_yaml(data, table_id: str) -> RollTable:
    """A pack table. Problems are collected, never raised, so one bad file can't hide the others."""
    stem = table_id.rsplit("/", 1)[-1]
    t = RollTable(id=table_id, name=stem, source="pack", die="pick")
    if not isinstance(data, dict):
        t.problems.append("the file must be a mapping with `die` and `entries`")
        t.broken = True
        return t
    if isinstance(data.get("name"), str) and data["name"].strip():
        t.name = data["name"].strip()[:120]
    die = str(data.get("die", "pick")).strip().lower()
    if die != "pick":
        d = _die(die)
        if d is None:
            try:
                bounds(die)
                d = die
            except DiceError:
                t.problems.append(f"die must be `pick` or dice such as d8 or 2d6, not {die!r}")
                t.broken = True
                return t
        die = d
    t.die = die
    entries = data.get("entries")
    if not isinstance(entries, list) or not entries:
        t.problems.append("entries must be a list")
        t.broken = True
        return t
    try:
        top = bounds(die)[1] if die != "pick" else 0
    except DiceError:
        top = 0
    for n, e in enumerate(entries[:MAX_ROWS], 1):
        if isinstance(e, (str, int, float)) and not isinstance(e, bool):
            e = {"text": str(e)}
        if not isinstance(e, dict) or not isinstance(e.get("text"), (str, int, float)) or isinstance(e.get("text"), bool):
            t.problems.append(f"entry {n} needs text")
            t.broken = True
            continue
        text = str(e["text"])[:MAX_TEXT]
        if die == "pick":
            w = e.get("weight", 1)
            if not isinstance(w, int) or isinstance(w, bool) or not 1 <= w <= 10000:
                t.problems.append(f"entry {n}: weight must be a whole number from 1 to 10000")
                t.broken = True
                continue
            t.rows.append(Row(n, n, text, w))
        else:
            rng = parse_range(str(e.get("range", "")), top)
            if rng is None:
                t.problems.append(f"entry {n} needs a range such as 1-3")
                t.broken = True
                continue
            t.rows.append(Row(rng[0], rng[1], text))
    return _check(t)


# --- rolling -------------------------------------------------------------------------------------------------

class Library:
    def __init__(self, tables: list[RollTable]):
        self.tables = {t.id: t for t in tables}
        self.by_name: dict[str, list[RollTable]] = {}
        order = {"pack": 0, "book": 1, "srd": 2}
        for t in sorted(tables, key=lambda t: order.get(t.source, 3)):
            self.by_name.setdefault(t.name.casefold(), []).append(t)

    def find(self, ref: str) -> RollTable | None:
        ref = ref.strip()
        if ref in self.tables:
            return self.tables[ref]
        if f"pack/{ref}" in self.tables:
            return self.tables[f"pack/{ref}"]
        hits = self.by_name.get(ref.casefold())
        return hits[0] if hits else None

    def roll(self, table_id: str, rng: random.Random | None = None) -> dict:
        t = self.tables.get(table_id)
        if t is None:
            raise KeyError(table_id)
        rng = rng or random.SystemRandom()
        problems: list[str] = []
        nested: list[dict] = []
        out = self._roll(t, rng, [t.id], problems, nested)
        return {**out, "problems": problems, "nested": nested}

    def _roll(self, t: RollTable, rng, stack: list[str], problems: list[str], nested: list[dict]) -> dict:
        if not t.ok:
            raise TableError(f"{t.name} can't be rolled: {'; '.join(t.problems) or 'it has no rows'}")
        if t.die == "pick":
            total = sum(r.weight for r in t.rows)
            x = rng.randrange(total)
            for r in t.rows:
                if x < r.weight:
                    row = r
                    break
                x -= r.weight
            value, text = None, row.text
        else:
            value = roll_dice(t.die, rng).total
            row = next((r for r in t.rows if r.lo <= value <= r.hi), None)
            text = row.text if row else f"(nothing on the table for {value})"
        text = self._expand(text, rng, stack, problems, nested)
        return {"id": t.id, "table": t.name, "source": t.source, "die": t.die, "roll": value, "text": text}

    def _expand(self, text: str, rng, stack, problems, nested) -> str:
        def dice(m):
            try:
                return str(roll_dice(m.group(1), rng).total)
            except DiceError as e:
                problems.append(f"[[{m.group(1)}]]: {e}")
                return m.group(0)
        text = INLINE_DICE.sub(dice, text)

        def table(m):
            ref = m.group(1)
            sub = self.find(ref)
            if sub is None:
                problems.append(f"no table {ref!r}")
                return f"({ref}?)"
            if sub.id in stack:
                problems.append(f"{sub.name} refers back to itself")
                return f"(table loop: {sub.name})"
            if len(stack) > MAX_DEPTH:
                problems.append(f"tables nest more than {MAX_DEPTH} deep")
                return f"(too deep: {sub.name})"
            try:
                r = self._roll(sub, rng, stack + [sub.id], problems, nested)
            except TableError as e:
                problems.append(str(e))
                return f"({sub.name}?)"
            nested.append({k: r[k] for k in ("table", "roll", "text")})
            return r["text"]
        return NESTED.sub(table, text)
