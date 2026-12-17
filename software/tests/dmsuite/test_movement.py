"""T3.6: players' tokens don't pass through walls, windows or closed doors."""
from dmsuite.table import walls as W
from dmsuite.table.movement import can_move

# An L-shaped corridor: open floor, with a wall along x=5 from y=0 to y=6.
CORNER = [((5, 0), (5, 6))]


def test_an_open_floor_is_always_fine():
    assert can_move([], (0, 0), (9, 9), 1, 10, 10)


def test_straight_through_a_wall_is_refused_when_the_way_round_is_too_long():
    assert not can_move(CORNER, (3, 0), (6, 0), 1, 10, 10)       # round the end is 12+ squares


def test_round_a_corner_in_one_drag():
    assert can_move(CORNER, (4, 5), (6, 5), 1, 10, 10)            # the wall ends at y=6, one row below


def test_a_closed_door_blocks_and_an_open_one_does_not():
    w = {"segments": [W.segment(1, (5, 0), (5, 4)), W.segment(2, (5, 6), (5, 10)),
                      W.segment(3, (5, 4), (5, 6), kind="door")], "lights": [], "rev": "d1"}
    assert not can_move(W.blocking(w, "move"), (3, 4), (7, 4), 1, 10, 10)
    w2 = {**w, "segments": [*w["segments"][:2], {**w["segments"][2], "closed": False}], "rev": "d2"}
    assert can_move(W.blocking(w2, "move"), (3, 4), (7, 4), 1, 10, 10)


def test_a_window_blocks_movement():
    w = {"segments": [W.segment(1, (5, 0), (5, 10), kind="window")], "lights": [], "rev": "w"}
    assert W.blocking(w, "sight") == []
    assert not can_move(W.blocking(w, "move"), (3, 4), (7, 4), 1, 10, 10)


def test_a_sealed_room_cant_be_left():
    room = [((2, 2), (6, 2)), ((6, 2), (6, 6)), ((6, 6), (2, 6)), ((2, 6), (2, 2))]
    assert can_move(room, (3, 3), (4, 4), 1, 10, 10)
    assert not can_move(room, (3, 3), (8, 8), 1, 10, 10)


def test_paths_stay_on_the_map():
    # the only way round is off the map's edge
    assert not can_move([((5, 0), (5, 9.9))], (3, 5), (7, 5), 1, 10, 10)


def test_large_tokens_use_their_centre():
    assert can_move([], (0, 0), (6, 6), 2, 10, 10)
    assert not can_move([((5, 0), (5, 10))], (2, 2), (6, 2), 2, 10, 10)


def test_a_move_cant_end_on_a_wall():
    """Review V1: a centre 1e-10 short of a wall used to pass, and then saw through it."""
    assert not can_move(CORNER, (3, 2), (4.4999999999, 2), 1, 10, 10)
    assert not can_move(CORNER, (3, 2), (4.5, 2), 1, 10, 10)
    assert can_move(CORNER, (3, 2), (4.4, 2), 1, 10, 10)


def test_a_token_on_a_wall_can_step_off_either_side():
    """Review V8: every line from a centre on a wall touches it, so the token was stuck."""
    assert can_move(CORNER, (4.5, 2), (3, 2), 1, 10, 10)
    assert can_move(CORNER, (4.5, 2), (6, 2), 1, 10, 10)
    assert not can_move(CORNER, (4.5, 2), (4.5, 3), 1, 10, 10)          # along the wall, ending on it
