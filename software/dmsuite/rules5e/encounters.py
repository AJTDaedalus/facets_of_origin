"""Encounter difficulty (TASKS T1.13).

The SRD 5.1 has no encounter-building table, and the 2014 DMG's thresholds aren't openly licensed, so this
uses the XP Budget per Character table of the 2024 rules (SRD 5.2.1, CC BY 4.0). Values were checked against
the free 2024 basic rules on roll20.net (Rules: Combat Encounters) on 2026-12-15; that check read a summary
of the page, not its verbatim text. The method: add up the monsters' XP, and compare it with the sum of each
character's budget. There are no group multipliers in this method.

A campaign can use the 2014 method instead (T7.6, P7-D2), with the numbers in its own private folder's
`encounter_rules.yaml`:

    name: what to call these rules on the page
    thresholds: {1: [easy, medium, hard, deadly], 2: [...], ...}     # XP for one character of that level
    multipliers: {1: 1, 2: ..., ...}      # this many monsters or more: the monsters' XP times this
    small_party: ...                      # fewer characters than this take the next multiplier up
    large_party: ...                      # this many or more take the next one down
    below: ...                            # the multiplier under the first, for one monster and a large party
    above: ...                            # and over the last

The multiplied XP is only for the rating. What's awarded is the monsters' own XP.
"""
from dataclasses import dataclass

XP_BUDGET = {
    1: (50, 75, 100), 2: (100, 150, 200), 3: (150, 225, 400), 4: (250, 375, 500), 5: (500, 750, 1100),
    6: (600, 1000, 1400), 7: (750, 1300, 1700), 8: (1000, 1700, 2100), 9: (1300, 2000, 2600),
    10: (1600, 2300, 3100), 11: (1900, 2900, 4100), 12: (2200, 3700, 4700), 13: (2600, 4200, 5400),
    14: (2900, 4900, 6200), 15: (3300, 5400, 7800), 16: (3800, 6100, 9800), 17: (4500, 7200, 11700),
    18: (5000, 8700, 14200), 19: (5500, 10700, 17200), 20: (6400, 13200, 22000),
}


def budget(levels: list[int]) -> dict[str, int]:
    out = [0, 0, 0]
    for lvl in levels:
        if lvl not in XP_BUDGET:
            raise ValueError("character levels are 1 to 20")
        out = [a + b for a, b in zip(out, XP_BUDGET[lvl])]
    return {"low": out[0], "moderate": out[1], "high": out[2]}


def rating(total_xp: int, b: dict[str, int]) -> str:
    if total_xp < b["low"]:
        return "trivial"
    if total_xp < b["moderate"]:
        return "low"
    if total_xp < b["high"]:
        return "moderate"
    if total_xp == b["high"]:
        return "high"
    return "beyond high"


LABELS = ("easy", "medium", "hard", "deadly")


@dataclass
class Rules:
    name: str
    thresholds: dict[int, list[int]]
    steps: list[tuple[int, float]]                 # (at least this many monsters, multiplier), in order
    below: float | None = None
    above: float | None = None
    small: int = 0
    large: int = 10 ** 6

    def budget(self, levels: list[int]) -> dict[str, int]:
        for lvl in levels:
            if lvl not in self.thresholds:
                raise ValueError(f"no thresholds for level {lvl}")
        return {k: sum(self.thresholds[lvl][i] for lvl in levels) for i, k in enumerate(LABELS)}

    def multiplier(self, monsters: int, party: int) -> float:
        if monsters < 1:
            return 1
        i = max(k for k, (n, _) in enumerate(self.steps) if monsters >= n)
        i += (party < self.small) - (party >= self.large)
        if i < 0:
            return self.below if self.below is not None else self.steps[0][1]
        if i >= len(self.steps):
            return self.above if self.above is not None else self.steps[-1][1]
        return self.steps[i][1]

    @staticmethod
    def rating(xp: float, b: dict[str, int]) -> str:
        return next((k for k in reversed(LABELS) if xp >= b[k]), "trivial")


def _number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x <= 10 ** 7       # not infinite or NaN


def read_rules(data) -> Rules:
    """The rules in a campaign's file; ValueError says what's wrong with it."""
    if not isinstance(data, dict):
        raise ValueError("it must be a mapping with thresholds and multipliers")
    th = data.get("thresholds")
    if not isinstance(th, dict) or not th:
        raise ValueError("thresholds must give each character level its four XP numbers")
    for lvl, row in th.items():
        if type(lvl) is not int or not 1 <= lvl <= 20:
            raise ValueError("thresholds are for character levels 1 to 20")
        if not isinstance(row, list) or len(row) != 4 or not all(_number(x) for x in row):
            raise ValueError(f"level {lvl} needs four XP numbers: easy, medium, hard, deadly")
        if row != sorted(row):
            raise ValueError(f"level {lvl}'s XP numbers must rise from easy to deadly")
    mult = data.get("multipliers", {1: 1})
    if not isinstance(mult, dict) or not all(type(k) is int and k >= 1 for k in mult) or 1 not in mult:
        raise ValueError("multipliers must start at 1 monster, and each key is a number of monsters")
    values = [mult[k] for k in sorted(mult)] + [data[k] for k in ("below", "above") if data.get(k) is not None]
    if not all(_number(x) for x in values):
        raise ValueError("each multiplier must be a number")
    for k in ("small_party", "large_party"):
        if data.get(k) is not None and type(data[k]) is not int:
            raise ValueError(f"{k} must be a number of characters")
    return Rules(name=str(data.get("name") or "This campaign's rules")[:80], thresholds=th,
                 steps=[(k, mult[k]) for k in sorted(mult)], below=data.get("below"), above=data.get("above"),
                 small=data.get("small_party") or 0, large=data.get("large_party") or 10 ** 6)
