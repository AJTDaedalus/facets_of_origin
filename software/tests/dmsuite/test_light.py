"""T3.3: light, darkvision, blindsight and blindness."""
import pytest
from shapely.geometry import Point

from dmsuite.table import light as L
from dmsuite.table import walls as W

BOUNDS = (20.0, 10.0)


def room(lights=(), door_closed=True):
    """A corridor x 0-20, y 0-10, split by a wall at x=10 with a door at y 4-6."""
    w = {"segments": [W.segment(1, (10, 0), (10, 4)), W.segment(2, (10, 6), (10, 10)),
                      W.segment(3, (10, 4), (10, 6), kind="door", closed=door_closed)],
         "lights": list(lights), "rev": f"room-{door_closed}-{len(lights)}"}
    return w


def test_feet():
    assert L.feet("60 ft.") == 60 and L.feet(30) == 30 and L.feet(None) == 0 and L.feet("blind") == 0
    assert L.feet(True) == 0


def test_monster_senses():
    assert L.senses_of_monster({"senses": {"darkvision": "60 ft.", "passive_perception": 9}}) == \
        {"darkvision": 60, "blindsight": 0}
    assert L.senses_of_monster({"senses": {"truesight": "120 ft.", "blindsight": "10 ft."}}) == \
        {"darkvision": 120, "blindsight": 10}
    assert L.senses_of_monster({}) == {"darkvision": 0, "blindsight": 0}


def test_race_darkvision():
    assert L.darkvision_of_race({"traits": [{"index": "darkvision"}, {"index": "trance"}]}) == 60
    assert L.darkvision_of_race({"traits": []}) == 0
    assert L.darkvision_of_race({"darkvision": "120 ft."}) == 120
    assert L.darkvision_of_race(None) == 0


@pytest.mark.parametrize("light,want", [("torch", (20, 40)), ("lantern", (30, 60)), ("nonsense", None),
                                        ({"bright": 10, "dim": 20}, (10, 20)), ({"bright": 50, "dim": 20}, (20, 20)),
                                        ({"dim": 0}, None), (None, None)])
def test_carried(light, want):
    assert L.carried(light) == want


def test_bright_ambient_sees_all_of_its_line_of_sight():
    w = room()
    v = L.sees((5, 5), {}, False, w, BOUNDS, L.lit(w, BOUNDS, "bright", []))
    assert v.contains(Point(1, 1)) and not v.contains(Point(15, 5))     # the closed door blocks


def test_open_door_lets_sight_through():
    w = room(door_closed=False)
    v = L.sees((5, 5), {}, False, w, BOUNDS, L.lit(w, BOUNDS, "dim", []))
    assert v.contains(Point(15, 5)) and not v.contains(Point(15, 1))


def test_darkness_without_light_or_darkvision_sees_nothing():
    w = room()
    assert L.sees((5, 5), {}, False, w, BOUNDS, L.lit(w, BOUNDS, "dark", [])).is_empty


def test_darkvision_sees_within_its_range():
    w = room()
    v = L.sees((5, 5), {"darkvision": 15}, False, w, BOUNDS, L.lit(w, BOUNDS, "dark", []))
    assert v.contains(Point(7, 5)) and not v.contains(Point(9.5, 5))       # 3 squares


def test_a_carried_torch_lights_its_radius():
    w = room()
    v = L.sees((2, 5), {}, False, w, BOUNDS, L.lit(w, BOUNDS, "dark", [(2, 5, 40)]))
    assert v.contains(Point(9, 5)) and v.contains(Point(1, 1))
    assert not L.sees((2, 5), {}, False, w, BOUNDS, L.lit(w, BOUNDS, "dark", [(2, 5, 10)])).contains(Point(9, 5))


def test_a_lit_room_is_seen_from_the_dark():
    lamp = W.light(1, 15, 5, 20)
    w = room([lamp], door_closed=False)
    v = L.sees((2, 5), {}, False, w, BOUNDS, L.lit(w, BOUNDS, "dark", []))
    assert v.contains(Point(14, 5))                     # in the lamp's light, through the open door
    assert not v.contains(Point(3, 5))                  # standing in the dark itself


def test_walls_stop_light():
    lamp = W.light(1, 15, 5, 40)
    w = room([lamp])
    area = L.lit(w, BOUNDS, "dark", [])
    assert area.contains(Point(12, 5)) and not area.contains(Point(8, 5))


def test_blinded_sees_nothing_but_blindsight():
    w = room()
    assert L.sees((5, 5), {"darkvision": 60}, True, w, BOUNDS, None).is_empty
    v = L.sees((5, 5), {"blindsight": 10}, True, w, BOUNDS, None)
    assert v.contains(Point(6.5, 5)) and not v.contains(Point(8, 5))


def test_blindsight_works_in_the_dark():
    w = room()
    v = L.sees((5, 5), {"blindsight": 10}, False, w, BOUNDS, L.lit(w, BOUNDS, "dark", []))
    assert v.contains(Point(6.5, 5))


def test_v7_explored_memory_never_passes_its_cap():
    from shapely.geometry import Point as P
    from dmsuite.table import view as PV
    from dmsuite.table import fog as F
    old, cap = PV.EXPLORED_POINTS, 40
    PV.EXPLORED_POINTS = cap
    try:
        area = None
        for i in range(30):
            area = PV.remember(area, P(i * 3.0, (i % 5) * 3.0).buffer(1, quad_segs=8))
            g = PV.from_json(area)
            assert g is None or F._count(g) <= cap
    finally:
        PV.EXPLORED_POINTS = old
