"""T3.12: area templates and which tokens they catch (P3-D8). Squares are (column, row); a square's centre
is (column + 0.5, row + 0.5). Expected sets are worked out by hand from the shapes' corners."""
import math

import pytest
from hypothesis import given, strategies as st

from dmsuite.table import templates as T


def tpl(shape, origin, size, angle=0, width=5):
    return T.clean({"shape": shape, "origin": origin, "size": size, "angle": angle, "width": width}, 20, 20)


def test_a_sphere_takes_squares_whose_centres_are_within_its_radius():
    # radius 2 squares about a grid corner: the 4x4 block around it without its 4 corners
    got = T.squares(tpl("sphere", [5, 5], 10), 20, 20)
    block = {(c, r) for c in range(3, 7) for r in range(3, 7)}
    assert got == block - {(3, 3), (6, 3), (3, 6), (6, 6)}


def test_a_cone_is_as_wide_as_it_is_far():
    # 15 ft east from the middle of a square's west edge: 1, then 1, then 3 squares
    got = T.squares(tpl("cone", [5, 5.5], 15), 20, 20)
    assert got == {(5, 5), (6, 5), (7, 4), (7, 5), (7, 6)}
    # pointing south (90 degrees) from a grid corner
    got = T.squares(tpl("cone", [5, 5], 15, angle=90), 20, 20)
    assert got == {(4, 6), (5, 6), (4, 7), (5, 7)}


def test_a_line_and_a_cube():
    # 30 ft east, 5 ft wide, from the middle of a square's west edge
    assert T.squares(tpl("line", [2, 5.5], 30), 20, 20) == {(c, 5) for c in range(2, 8)}
    # a 10 ft cube with the middle of its west face at (5, 5)
    assert T.squares(tpl("cube", [5, 5], 10), 20, 20) == {(5, 4), (6, 4), (5, 5), (6, 5)}
    # a line 10 ft wide, west
    assert T.squares(tpl("line", [10, 5], 15, angle=180, width=10), 20, 20) == \
        {(c, r) for c in (7, 8, 9) for r in (4, 5)}


def test_squares_stop_at_the_map_edge():
    assert T.squares(tpl("sphere", [0, 0], 10), 20, 20) == {(0, 0), (1, 0), (0, 1)}


def test_templates_are_checked():
    for bad in ({"shape": "star", "origin": [1, 1], "size": 10},
                {"shape": "sphere", "origin": [1, 1], "size": 0},
                {"shape": "sphere", "origin": [1, 1], "size": 5000},
                {"shape": "sphere", "origin": [50, 1], "size": 10},
                {"shape": "sphere", "origin": [float("nan"), 1], "size": 10},
                {"shape": "line", "origin": [1, 1], "size": 10, "width": 0},
                {"shape": "cone", "origin": [1, 1], "size": 10, "angle": float("inf")}):
        with pytest.raises(ValueError):
            T.clean(bad, 20, 20)
    t = T.clean({"shape": "cone", "origin": [1, 1], "size": 10, "angle": 450}, 20, 20)
    assert t["angle"] == 90 and t["width"] == 5


def tok(id, x, y, size=1):
    return {"id": id, "x": x, "y": y, "size": size}


def test_caught_tokens_and_a_sheltering_wall():
    sphere = tpl("sphere", [5, 5], 15)                            # radius 3 squares
    wall = [((6, 0), (6, 10))]
    toks = [tok(1, 4, 4), tok(2, 6, 4), tok(3, 12, 12), tok(4, 6, 6, size=2)]
    assert T.caught(sphere, toks, []) == [1, 2, 4]
    assert T.caught(sphere, toks, wall) == [1]                    # 2 and 4 are behind the wall


def test_a_large_token_is_caught_by_any_of_its_squares():
    sphere = tpl("sphere", [5, 5], 10)
    assert T.caught(sphere, [tok(1, 6, 6, size=2)], []) == []     # nearest centre (6.5, 6.5) is 2.12 off
    assert T.caught(sphere, [tok(1, 5, 6, size=2)], []) == [1]    # (5.5, 6.5) is 1.58 off


def test_a_template_placed_on_a_wall_still_reaches_its_own_side():
    sphere = tpl("sphere", [6, 5], 10)
    wall = [((6, 0), (6, 10))]
    assert T.caught(sphere, [tok(1, 4, 4), tok(2, 6, 4)], wall) == [1, 2]


@given(st.sampled_from(T.SHAPES), st.floats(0, 20), st.floats(0, 20), st.integers(1, 12).map(lambda n: n * 5),
       st.floats(0, 359), st.integers(1, 4).map(lambda n: n * 5))
def test_caught_tokens_are_the_ones_on_covered_squares(shape, x, y, size, angle, width):
    """Optimised against naive: without walls, a 1x1 token is caught exactly when its square is covered."""
    t = tpl(shape, [x, y], size, angle, width)
    sq = T.squares(t, 20, 20)
    toks = [tok(c * 20 + r, c, r) for c in range(20) for r in range(20)]
    assert set(T.caught(t, toks, [])) == {c * 20 + r for c, r in sq}


def test_the_outline_is_what_the_client_draws():
    o = T.outline(tpl("cube", [5, 5], 10))
    xs, ys = zip(*o)
    assert (min(xs), max(xs), min(ys), max(ys)) == (5, 7, 4, 6)
    assert math.isclose(T.area(tpl("sphere", [5, 5], 10)), math.pi * 4, rel_tol=0.01)
