"""Dice notation for the table (TASKS T0.8).

    expr    := term (('+' | '-') term)*
    term    := factor (('*' | '/') INT)*          multiply or floor-divide by a whole number only
    factor  := dice | INT | '(' expr ')'
    dice    := [N] 'd' (S | '%') modifier* ['adv' | 'dis']
    modifier:= ('kh' | 'kl' | 'k' | 'dh' | 'dl') N   keep or drop the highest/lowest N
             | 'r' N | 'r<' N                      reroll once any die <= N (or < N)
             | '!'                                 explode: roll again on the highest face

`adv` and `dis` apply to a single d20 and mean 2d20kh1 and 2d20kl1. Spaces and case don't matter.
"""
import random
import re
from dataclasses import dataclass, field

MAX_LEN, MAX_DICE, MAX_SIDES, MAX_TERMS, MAX_EXPLODE = 200, 100, 1000, 20, 50
MAX_TOTAL_DICE = 100            # across every term of one expression


class DiceError(ValueError):
    pass


@dataclass
class Roll:
    expr: str
    total: int
    parts: list = field(default_factory=list)
    text: str = ""


TOKEN = re.compile(r"\s*(adv|dis|kh|kl|dh|dl|k|r<|r|d%|d|!|\d+|[()+\-*/])", re.I)


def _tokens(s: str) -> list[str]:
    s = s.strip()
    if not s:
        raise DiceError("empty dice expression")
    if len(s) > MAX_LEN:
        raise DiceError(f"dice expression longer than {MAX_LEN} characters")
    out, pos = [], 0
    while pos < len(s):
        if s[pos].isspace():
            pos += 1
            continue
        m = TOKEN.match(s, pos)
        if not m:
            raise DiceError(f"can't read {s[pos:pos + 8]!r}")
        out.append(m.group(1).lower())
        pos = m.end()
    return out


@dataclass
class DiceTerm:
    count: int
    sides: int
    keep: tuple[str, int] | None = None          # ("kh"|"kl"|"dh"|"dl", n)
    reroll: tuple[str, int] | None = None        # ("<=" | "<", n)
    explode: bool = False

    def label(self) -> str:
        s = f"{self.count}d{self.sides}"
        if self.keep:
            s += f"{self.keep[0]}{self.keep[1]}"
        if self.reroll:
            s += ("r" if self.reroll[0] == "<=" else "r<") + str(self.reroll[1])
        if self.explode:
            s += "!"
        return s

    def kept_count(self) -> int:
        if not self.keep:
            return self.count
        kind, n = self.keep
        return n if kind in ("kh", "kl") else self.count - n


class _Parser:
    def __init__(self, toks):
        self.t, self.i, self.terms, self.dice = toks, 0, 0, 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self, want=None):
        tok = self.peek()
        if tok is None or (want and tok != want):
            raise DiceError(f"expected {want or 'more'} near the end" if tok is None else f"unexpected {tok!r}")
        self.i += 1
        return tok

    def int_(self):
        tok = self.take()
        if not tok.isdigit():
            raise DiceError(f"expected a number, got {tok!r}")
        return int(tok)

    def parse(self):
        node = self.expr()
        if self.peek() is not None:
            raise DiceError(f"unexpected {self.peek()!r}")
        return node

    def expr(self):
        node = self.term()
        while self.peek() in ("+", "-"):
            op = self.take()
            node = (op, node, self.term())
        return node

    def term(self):
        node = self.factor()
        while self.peek() in ("*", "/"):
            op = self.take()
            if self.peek() is None or not self.peek().isdigit():
                raise DiceError(f"{op} needs a whole number after it")
            n = self.int_()
            if op == "/" and n == 0:
                raise DiceError("can't divide by zero")
            node = (op, node, n)
        return node

    def factor(self):
        tok = self.peek()
        if tok == "(":
            self.take("(")
            node = self.expr()
            self.take(")")
            return node
        count = None
        if tok is not None and tok.isdigit():
            count = self.int_()
            if self.peek() not in ("d", "d%"):
                return ("int", count)
        if self.peek() not in ("d", "d%"):
            raise DiceError(f"expected a number or dice, got {self.peek()!r}")
        self.terms += 1
        if self.terms > MAX_TERMS:
            raise DiceError(f"more than {MAX_TERMS} dice terms")
        d = self.take()
        sides = 100 if d == "d%" else self.int_()
        count = 1 if count is None else count
        if not 1 <= count <= MAX_DICE:
            raise DiceError(f"roll between 1 and {MAX_DICE} dice")
        if not 1 <= sides <= MAX_SIDES:
            raise DiceError(f"dice need between 1 and {MAX_SIDES} sides")
        self.dice += count
        if self.dice > MAX_TOTAL_DICE:
            raise DiceError(f"at most {MAX_TOTAL_DICE} dice in one roll")
        term = DiceTerm(count, sides)
        while self.peek() in ("kh", "kl", "k", "dh", "dl", "r", "r<", "!", "adv", "dis"):
            m = self.take()
            if m in ("adv", "dis"):
                if (count, sides) != (1, 20) or term.keep:
                    raise DiceError("adv and dis apply to a single d20")
                term = DiceTerm(2, 20, ("kh" if m == "adv" else "kl", 1), term.reroll, term.explode)
            elif m in ("kh", "kl", "k", "dh", "dl"):
                n = self.int_()
                kind = "kh" if m == "k" else m
                if not 1 <= n <= count or (kind in ("dh", "dl") and n >= count):
                    raise DiceError(f"can't {kind}{n} from {count} dice")
                term.keep = (kind, n)
            elif m in ("r", "r<"):
                n = self.int_()
                if (m == "r" and n >= sides) or (m == "r<" and n > sides):
                    raise DiceError(f"reroll {m}{n} would reroll every face of a d{sides}")
                term.reroll = ("<=" if m == "r" else "<", n)
            else:
                if sides == 1:
                    raise DiceError("a d1 can't explode")
                term.explode = True
        return ("dice", term)


def parse(expr: str):
    return _Parser(_tokens(expr)).parse()


def _roll_term(t: DiceTerm, rng: random.Random, budget: list[int]) -> dict:
    dice = []
    for _ in range(t.count):
        queue = [rng.randint(1, t.sides)]
        while queue:
            v = queue.pop()
            entry = {"v": v, "kept": True}
            if t.reroll and (v <= t.reroll[1] if t.reroll[0] == "<=" else v < t.reroll[1]):
                entry = {"v": rng.randint(1, t.sides), "kept": True, "rerolled_from": v}
            dice.append(entry)
            if t.explode and entry["v"] == t.sides:
                budget[0] += 1
                if budget[0] > MAX_EXPLODE:
                    raise DiceError("too many explosions")
                queue.append(rng.randint(1, t.sides))
    if t.keep:
        kind, n = t.keep
        order = sorted(range(len(dice)), key=lambda i: dice[i]["v"], reverse=kind in ("kh", "dh"))
        drop = order[n:] if kind in ("kh", "kl") else order[:n]
        for i in drop:
            dice[i]["kept"] = False
    return {"expr": t.label(), "dice": dice, "subtotal": sum(d["v"] for d in dice if d["kept"])}


def _eval(node, rng, parts, budget):
    kind = node[0]
    if kind == "int":
        return node[1]
    if kind == "dice":
        part = _roll_term(node[1], rng, budget)
        parts.append(part)
        return part["subtotal"]
    op, a, b = node
    if op in ("+", "-"):
        x, y = _eval(a, rng, parts, budget), _eval(b, rng, parts, budget)
        return x + y if op == "+" else x - y
    x = _eval(a, rng, parts, budget)
    return x * b if op == "*" else x // b


def _text(node, parts_iter) -> str:
    kind = node[0]
    if kind == "int":
        return str(node[1])
    if kind == "dice":
        p = next(parts_iter)
        faces = ", ".join(str(d["v"]) if d["kept"] else f"~{d['v']}~" for d in p["dice"])
        return f"{p['expr']} [{faces}]"
    op, a, b = node
    right = str(b) if op in ("*", "/") else _text(b, parts_iter)
    return f"{_text(a, parts_iter)} {op} {right}"


# a dice term as the grammar reads it, spaces allowed (review F4): count, sides, an adv/dis suffix, then the
# keep, drop, reroll and explode modifiers
DICE_TERM = re.compile(r"(?<![\w])(\d*)\s*d\s*(\d+|%)(?!\d)((?:\s*(?:adv|dis))?)"
                       r"((?:\s*(?:kh|kl|dh|dl|k)\s*\d+|\s*r\s*<?\s*\d+|\s*!)*)", re.I)
KEEP = re.compile(r"(kh|kl|dh|dl|k)(\s*)(\d+)", re.I)


def with_mode(expr: str, mode: str | None) -> str:
    """A roll with advantage or disadvantage (P6-D3): the mode goes on the roll's one plain d20, and meeting the
    opposite mode already written there, the two cancel. A roll without exactly one plain d20 refuses a mode."""
    if not mode:
        return expr
    if mode not in ("adv", "dis"):
        raise DiceError("a roll mode is adv or dis")
    terms = list(DICE_TERM.finditer(expr))
    d20s = [m for m in terms if m.group(2) == "20"]
    if len(d20s) != 1 or d20s[0].group(1) not in ("", "1"):
        raise DiceError("advantage and disadvantage need a roll with a single d20")
    m = d20s[0]
    if m.group(4).strip():
        raise DiceError("advantage and disadvantage need a plain d20")
    have = m.group(3).strip().lower()
    new = mode if not have else ("" if have != mode else have)
    return expr[:m.start(3)] + new + expr[m.end(3):]


def crit(expr: str) -> str:
    """A critical hit's damage (P6-D4): every dice term rolls twice as many dice, and keeps or drops twice
    as many, so 4d6kh3 becomes 8d6kh6 (review F5); flat modifiers stay."""
    def term(m: re.Match) -> str:
        mods = KEEP.sub(lambda k: f"{k.group(1)}{k.group(2)}{2 * int(k.group(3))}", m.group(4))
        return f"{2 * int(m.group(1) or 1)}d{m.group(2)}{m.group(3)}{mods}"
    return DICE_TERM.sub(term, expr)


def roll(expr: str, rng: random.Random | None = None) -> Roll:
    rng = rng or random.SystemRandom()
    node = parse(expr)
    parts: list = []
    total = _eval(node, rng, parts, [0])
    canonical = re.sub(r"\s+", "", expr.strip().lower())
    return Roll(expr=canonical, total=total, parts=parts, text=f"{_text(node, iter(parts))} = {total}")


def bounds(expr: str) -> tuple[int, int]:
    """Smallest and largest possible totals. Exploding dice have no upper bound and are refused."""
    def go(node):
        kind = node[0]
        if kind == "int":
            return node[1], node[1]
        if kind == "dice":
            t = node[1]
            if t.explode:
                raise DiceError("exploding dice have no upper bound")
            k = t.kept_count()
            if k <= 0:
                raise DiceError("every die dropped")
            return k, k * t.sides
        op, a, b = node
        if op in ("+", "-"):
            (al, ah), (bl, bh) = go(a), go(b)
            return (al + bl, ah + bh) if op == "+" else (al - bh, ah - bl)
        al, ah = go(a)
        vals = [al * b, ah * b] if op == "*" else [al // b, ah // b]
        return min(vals), max(vals)
    return go(parse(expr))
