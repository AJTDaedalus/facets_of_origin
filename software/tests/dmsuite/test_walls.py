"""T3.1: a scene's walls as typed segments, and what blocks sight and movement."""
import pytest

from dmsuite.table import walls as W

CELLAR = {  # the shape clean_walls() stores for a mapgen .dd2vtt
    "line_of_sight": [[{"x": 0, "y": 0}, {"x": 4, "y": 0}, {"x": 4, "y": 4}],
                      [{"x": 0, "y": 4}, {"x": 0, "y": 0}]],
    "objects_line_of_sight": [[{"x": 2, "y": 2}, {"x": 2.5, "y": 2}]],
    "portals": [{"position": {"x": 2, "y": 4}, "bounds": [{"x": 1.5, "y": 4}, {"x": 2.5, "y": 4}],
                 "rotation": 0, "closed": True, "freestanding": False}],
    "lights": [{"position": {"x": 1, "y": 1}, "range": 4, "intensity": 1, "color": "ffffc070", "shadows": True}],
}


def test_normalize_a_dd2vtt():
    w = W.normalize(CELLAR)
    kinds = sorted(s["kind"] for s in w["segments"])
    assert kinds == ["door", "wall", "wall", "wall", "wall"]
    door = next(s for s in w["segments"] if s["kind"] == "door")
    assert door["a"] == [1.5, 4] and door["b"] == [2.5, 4]
    assert door["closed"] is True and door["locked"] is False and door["secret"] is False
    assert [s["id"] for s in w["segments"]] == list(range(1, 6))
    assert w["lights"] == [{"id": 1, "x": 1, "y": 1, "dim": 20, "bright": 10, "color": "#ffc070"}]
    assert w["rev"]


def test_normalize_is_idempotent_and_keeps_the_rev():
    w = W.normalize(CELLAR)
    assert W.normalize(w) == w


def test_no_walls():
    for raw in ({}, None, {"line_of_sight": "junk"}):
        w = W.normalize(raw)
        assert w["segments"] == [] and w["lights"] == []
        assert W.blocking(w, "sight") == [] and W.blocking(w, "move") == []


def test_zero_length_segments_are_dropped():
    w = W.normalize({"line_of_sight": [[{"x": 1, "y": 1}, {"x": 1, "y": 1}, {"x": 2, "y": 1}]]})
    assert [(s["a"], s["b"]) for s in w["segments"]] == [([1, 1], [2, 1])]


def seg(kind, **kw):
    return {"id": 1, "a": [0, 0], "b": [1, 0], "kind": kind, "closed": True, "locked": False, "secret": False, **kw}


@pytest.mark.parametrize("s,sight,move", [
    (seg("wall"), True, True),
    (seg("window"), False, True),
    (seg("door"), True, True),
    (seg("door", closed=False), False, False),
    (seg("door", closed=False, secret=True), False, False),
])
def test_what_blocks(s, sight, move):
    w = {"segments": [s], "lights": [], "rev": "x"}
    assert bool(W.blocking(w, "sight")) is sight
    assert bool(W.blocking(w, "move")) is move


def test_blocking_returns_coordinate_pairs():
    w = W.normalize(CELLAR)
    assert ((1.5, 4.0), (2.5, 4.0)) in W.blocking(w, "sight")


def test_rev_changes_with_each_edit():
    w = W.normalize(CELLAR)
    w2 = W.bump(w)
    assert w2["rev"] != w["rev"] and w2["segments"] == w["segments"]


def test_for_players_hides_secret_doors_and_keeps_only_doors():
    w = W.normalize(CELLAR)
    w["segments"].append(seg("door", id=9, secret=True, a=[3, 1], b=[3, 2]))
    doors = W.player_doors(w)
    assert [d["id"] for d in doors] == [5]
    assert set(doors[0]) == {"id", "a", "b", "closed", "locked"}
