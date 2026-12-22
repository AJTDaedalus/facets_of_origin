"""Travel by the SRD 5.1's Travel Pace table (T7.10): how far, how long, and what a march past 8 hours asks.

The table's Hour and Day columns don't agree (4 miles an hour is 32 in 8 hours, and the day is 30), so both are
kept: the Hour column holds for the first seven hours and the eighth brings the total to the Day column. Past
8 hours it's the Hour column again, as the Forced March text says. `before` is what's been travelled that day.
"""
import math

DAY_HOURS = 8
PACES = {
    "fast": {"mph": 4, "day": 30, "passive": -5, "stealth": False,
             "effect": "Fast: −5 to passive Perception, and no stealth"},
    "normal": {"mph": 3, "day": 24, "passive": 0, "stealth": False, "effect": "Normal: no stealth"},
    "slow": {"mph": 2, "day": 18, "passive": 0, "stealth": True, "effect": "Slow: the party can use stealth"},
}
EPS = 1e-6


def _miles(total: float, pace: str) -> float:
    """Miles by the end of `total` hours on the road in one day, in easy terrain."""
    p = PACES[pace]
    last = DAY_HOURS - 1
    if total <= last:
        return total * p["mph"]
    if total <= DAY_HOURS:
        return last * p["mph"] + (total - last) * (p["day"] - last * p["mph"])
    return p["day"] + (total - DAY_HOURS) * p["mph"]


def _hours(total: float, pace: str) -> float:
    p = PACES[pace]
    last = DAY_HOURS - 1
    if total <= last * p["mph"]:
        return total / p["mph"]
    if total <= p["day"]:
        return last + (total - last * p["mph"]) / (p["day"] - last * p["mph"])
    return DAY_HOURS + (total - p["day"]) / p["mph"]


def miles(hours: float, pace: str, difficult: bool = False, before: float = 0) -> float:
    d = _miles(before + hours, pace) - _miles(before, pace)
    return d / 2 if difficult else d


def hours(distance: float, pace: str, difficult: bool = False, before: float = 0) -> float:
    d = distance * 2 if difficult else distance
    return _hours(_miles(before, pace) + d, pace) - before


def forced_march(before: float, hours: float) -> list[int]:
    """The DC of each Constitution save this leg asks: one at the end of every hour past 8, at 10 + 1 for each."""
    first = max(0, math.floor(before - DAY_HOURS + EPS))
    last = max(0, math.floor(before + hours - DAY_HOURS + EPS))
    return [10 + n for n in range(first + 1, last + 1)]
