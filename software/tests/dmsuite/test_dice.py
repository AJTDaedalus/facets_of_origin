"""T0.8: dice notation."""
import random

import pytest
from hypothesis import given, settings, strategies as st

from dmsuite.rules5e.dice import DiceError, bounds, roll


def r(expr, seed=1):
    return roll(expr, random.Random(seed))


def test_plain_and_arithmetic():
    out = r("2d6+3")
    assert 5 <= out.total <= 15 and out.expr == "2d6+3"
    assert r("10").total == 10 and r("3*4-2").total == 10 and r("7/2").total == 3


def test_keep_and_drop():
    out = r("4d6kh3", seed=7)
    kept = [d["v"] for d in out.parts[0]["dice"] if d["kept"]]
    assert len(kept) == 3 and out.total == sum(kept)
    assert sorted(d["v"] for d in out.parts[0]["dice"])[1:] == sorted(kept)
    low = r("4d6dh1", seed=7)
    assert sum(1 for d in low.parts[0]["dice"] if d["kept"]) == 3


def test_advantage_and_disadvantage():
    for seed in range(30):
        a, d = r("d20 adv+5", seed), r("1d20dis", seed)
        dice_a = [x["v"] for x in a.parts[0]["dice"]]
        dice_d = [x["v"] for x in d.parts[0]["dice"]]
        assert len(dice_a) == 2 and a.total == max(dice_a) + 5
        assert d.total == min(dice_d)


def test_advantage_only_on_one_d20():
    with pytest.raises(DiceError, match="adv"):
        r("2d6adv")


def test_reroll_once():
    for seed in range(50):
        out = r("10d6r2", seed)
        for d in out.parts[0]["dice"]:
            if d.get("rerolled_from") is not None:
                assert d["rerolled_from"] <= 2
        out2 = r("10d6r<3", seed)
        assert all(d.get("rerolled_from") is None or d["rerolled_from"] < 3 for d in out2.parts[0]["dice"])


def test_explode():
    out = r("20d6!", seed=3)
    assert len(out.parts[0]["dice"]) > 20               # with 20 dice some sixes explode
    assert out.total == sum(d["v"] for d in out.parts[0]["dice"])


def test_percentile_and_case_and_spaces():
    assert 1 <= r("D%").total <= 100
    assert r(" 2 D 6 + 1 ").total >= 3


def test_seeded_rolls_repeat():
    assert r("8d10kh4+2", 99).total == r("8d10kh4+2", 99).total


@pytest.mark.parametrize("bad", ["", "d", "2d", "d0", "1001d6", "1d1001", "2d6+", "kh3", "4d6kh5", "(1d6",
                                  "1d6 ** 2", "1d6*1d6", "1d6/0", "x" * 300, "1d6r6", "1d6!" + "+1d6!" * 25])
def test_errors_are_clear(bad):
    with pytest.raises(DiceError):
        r(bad)


def test_text_breakdown():
    out = r("4d6kh3+1", seed=7)
    assert out.text.startswith("4d6kh3 [") and out.text.endswith(f"= {out.total}")


# --- property test: every roll lands inside the expression's bounds -------------------------------
die = st.builds(lambda n, s, mod: f"{n}d{s}{mod}",
                st.integers(1, 8), st.sampled_from([4, 6, 8, 10, 12, 20, 100]),
                st.sampled_from(["", "kh1", "kl1", "dl1", "dh1", "r1"]))
term = st.one_of(die, st.integers(0, 30).map(str), st.just("d20adv"), st.just("d20dis"))
expr = st.lists(st.tuples(st.sampled_from(["+", "-"]), term), min_size=1, max_size=5).map(
    lambda ts: ts[0][1] + "".join(op + t for op, t in ts[1:]))


@settings(max_examples=300, deadline=None)
@given(expr, st.integers(0, 10_000))
def test_rolls_stay_in_bounds(e, seed):
    try:
        lo, hi = bounds(e)
    except DiceError:
        return                                            # e.g. dropping every die of a 1dX
    total = roll(e, random.Random(seed)).total
    assert lo <= total <= hi, (e, total, lo, hi)
