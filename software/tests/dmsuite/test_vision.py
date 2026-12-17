"""T3.2: line of sight from a point, checked against a brute-force ray cast."""
import random

import pytest

from hypothesis import given, settings, strategies as st
from shapely.geometry import LineString, Point, box

from dmsuite.table import vision as V

BOUNDS = (20.0, 14.0)


def brute(origin, segments, p) -> bool:
    """p is visible if the straight line to it crosses no segment (touching an end counts as crossing)."""
    sight = LineString([origin, p])
    return not any(sight.intersects(LineString(s)) for s in segments)


def random_layout(rng: random.Random, n: int):
    segs = []
    for _ in range(n):
        x, y = rng.uniform(0, BOUNDS[0]), rng.uniform(0, BOUNDS[1])
        a = rng.uniform(0, 6.283)
        ln = rng.uniform(0.5, 6)
        import math
        segs.append(((x, y), (x + ln * math.cos(a), y + ln * math.sin(a))))
    return segs


def far_from_edges(poly, p, eps=1e-3) -> bool:
    return poly.exterior.distance(Point(p)) > eps if poly.geom_type == "Polygon" else poly.boundary.distance(Point(p)) > eps


def test_open_room_sees_everything():
    v = V.visibility((5, 5), [], BOUNDS)
    assert abs(v.area - BOUNDS[0] * BOUNDS[1]) < 1e-6


def test_a_wall_casts_a_shadow():
    wall = ((10, 0), (10, 10))
    v = V.visibility((5, 5), [wall], BOUNDS)
    assert v.contains(Point(9, 5)) and not v.contains(Point(11, 5))
    assert v.contains(Point(12, 13.5)) and not v.contains(Point(15, 12))   # round the end of the wall


def test_radius_limits_sight():
    v = V.visibility((5, 5), [], BOUNDS, radius=3)
    assert v.contains(Point(7, 5)) and not v.contains(Point(9, 5))
    assert abs(v.area - 3.14159 * 9) < 0.3


@pytest.mark.parametrize("x", [10, 10 - 1e-10, 10 + 1e-7, 10 - 5e-4])
def test_standing_on_a_wall_sees_through_neither_side(x):
    """Review V1: a hit closer than 1e-9 used to be ignored, so a token on a wall saw both rooms."""
    v = V.visibility((x, 5), [((10, 0), (10, 10))], BOUNDS)
    assert not v.contains(Point(5, 5)) and not v.contains(Point(15, 5))
    assert v.contains(Point(10, 12))                # past the end of the wall, both sides agree


def test_close_to_a_wall_but_off_it_sees_its_own_side():
    v = V.visibility((10 - 0.01, 5), [((10, 0), (10, 10))], BOUNDS)
    assert v.contains(Point(5, 5)) and not v.contains(Point(15, 5))


def test_origin_outside_bounds_is_clamped():
    v = V.visibility((-3, 5), [], BOUNDS)
    assert v.within(box(0, 0, *BOUNDS).buffer(1e-9))


def test_cache_returns_the_same_object():
    segs = [((10, 0), (10, 10))]
    a = V.visibility((5, 5), segs, BOUNDS, key="r1")
    b = V.visibility((5, 5), segs, BOUNDS, key="r1")
    assert a is b
    assert V.visibility((5, 5), [], BOUNDS, key="r2") is not a
    assert V.visibility((5, 5), segs, BOUNDS, key="r3") is not a          # a new rev is a new entry


@settings(max_examples=60, deadline=None)
@given(seed=st.integers(0, 10**6), n=st.integers(0, 25))
def test_matches_a_brute_force_ray_cast(seed, n):
    rng = random.Random(seed)
    segs = random_layout(rng, n)
    origin = (rng.uniform(0.5, BOUNDS[0] - 0.5), rng.uniform(0.5, BOUNDS[1] - 0.5))
    v = V.visibility(origin, segs, BOUNDS)
    assert v.buffer(1e-6).contains(Point(origin)) or any(Point(origin).distance(LineString(s)) < 1e-6 for s in segs)
    assert v.within(box(0, 0, *BOUNDS).buffer(1e-6))
    for _ in range(80):
        p = (rng.uniform(0, BOUNDS[0]), rng.uniform(0, BOUNDS[1]))
        if v.is_empty or not far_from_edges(v, p) or any(Point(p).distance(LineString(s)) < 1e-3 for s in segs):
            continue
        assert v.contains(Point(p)) == brute(origin, segs, p), (origin, p)


def test_sees_through_a_gap_between_walls():
    segs = [((10, 0), (10, 6)), ((10, 8), (10, 14))]
    v = V.visibility((5, 7), segs, BOUNDS)
    assert v.contains(Point(15, 7)) and not v.contains(Point(15, 1))
