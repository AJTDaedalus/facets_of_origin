"""Whether a player's token can get from one place to another without crossing a wall (TASKS T3.6,
DECISIONS P3-D4). Positions are a token's top-left corner in squares; paths run between square centres.

A move is fine if the straight line is clear. Otherwise a breadth-first search over the squares (eight
directions, each step a clear centre-to-centre line) looks for a path no longer than the straight distance
plus half again, so a drag round a corner still works and a drag through a wall doesn't.
"""
from collections import OrderedDict, deque
import math

from shapely import STRtree

from dmsuite.table import vision as V
from shapely.geometry import LineString, Point

SLACK = 1.5
CLEARANCE = 0.05                  # a token's centre can't end closer than this to a wall (review V1)
MAX_NODES = 20000
_TREES: OrderedDict = OrderedDict()


def _tree(segments: list, key: str | None):
    if key is not None and key in _TREES:
        _TREES.move_to_end(key)
        return _TREES[key]
    t = STRtree([LineString(s) for s in segments]) if segments else None
    if key is not None:
        _TREES[key] = t
        if len(_TREES) > 64:
            _TREES.popitem(last=False)
    return t


def clear(tree, a, b) -> bool:
    if tree is None:
        return True
    return len(tree.query(LineString([a, b]), predicate="intersects")) == 0


def can_move(segments: list, start, end, size: float, cols: float, rows: float, key: str | None = None) -> bool:
    """`segments` block movement; `start` and `end` are top-left corners. A token whose centre stands on a
    wall (a GM put it there) may step off it to either side (review V8)."""
    h = (size or 1) / 2
    a = (start[0] + h, start[1] + h)
    b = (end[0] + h, end[1] + h)
    if segments and (V.distances(b, segments) < CLEARANCE).any():          # vectorised (T3.17)
        return False
    on = V.distances(a, segments) < 1e-6 if segments else []
    if any(on):
        segments = [sg for sg, u in zip(segments, on) if not u]
        key = None if key is None else f"{key}|{a[0]},{a[1]}"
    tree = _tree(segments, key)
    if clear(tree, a, b):
        return True
    dx, dy = end[0] - start[0], end[1] - start[1]
    budget = math.ceil(max(abs(dx), abs(dy)) * SLACK) + 1
    hi_x, hi_y = max(0.0, cols - (size or 1)), max(0.0, rows - (size or 1))
    seen = {(0, 0)}
    q = deque([(0, 0, 0)])
    while q and len(seen) < MAX_NODES:
        i, j, n = q.popleft()
        here = (a[0] + i, a[1] + j)
        if abs(start[0] + i - end[0]) <= 1 and abs(start[1] + j - end[1]) <= 1 and clear(tree, here, b):
            return True
        if n >= budget:
            continue
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                k = (i + di, j + dj)
                if k in seen or (di == 0 and dj == 0):
                    continue
                x, y = start[0] + k[0], start[1] + k[1]
                if x < -1e-6 or y < -1e-6 or x > hi_x + 1e-6 or y > hi_y + 1e-6:
                    continue
                there = (a[0] + k[0], a[1] + k[1])
                if clear(tree, here, there):
                    seen.add(k)
                    q.append((k[0], k[1], n + 1))
    return False
