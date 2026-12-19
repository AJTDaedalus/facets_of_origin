"""Lining a scene's grid up with its picture after import (TASKS T6.38).

A scene's positions are in squares. Square (0, 0) starts at pixel (`offset_x`, `offset_y`) of the picture and a
square is `grid` pixels, so a point (x, y) sits at pixel (x * grid + offset_x, y * grid + offset_y). When the
GM changes the grid or the offset, walls, lights, drawings, revealed fog and explored areas are things drawn on
the picture, so they're moved to stay over the same pixels. Tokens and templates stand in squares, and keep them.
"""
from shapely import affinity
from shapely.geometry import mapping, shape

MIN_GRID, MAX_GRID = 8, 1024


class Frame(tuple):
    """(grid, offset_x, offset_y): pixels a square, and where square (0, 0) starts on the picture."""
    def __new__(cls, grid: float, ox: float = 0, oy: float = 0):
        return super().__new__(cls, (float(grid), float(ox), float(oy)))


def mapper(old: Frame, new: Frame):
    """A function taking a point in `old` squares to the point over the same pixel in `new` squares."""
    (g0, x0, y0), (g1, x1, y1) = old, new
    k = g0 / g1
    return lambda x, y: (x * k + (x0 - x1) / g1, y * k + (y0 - y1) / g1)


def size_in_squares(width: int, height: int, f: Frame) -> tuple[float, float]:
    g, ox, oy = f
    return round((width - ox) / g, 4), round((height - oy) / g, 4)


def walls(w: dict, old: Frame, new: Frame) -> dict:
    """A normalised walls value (table.walls) moved to the new frame. Radii are in feet, so they stay."""
    m = mapper(old, new)
    segs = [{**s, "a": list(m(*s["a"])), "b": list(m(*s["b"]))} for s in w.get("segments", [])]
    lights = [{**l, **dict(zip(("x", "y"), m(l["x"], l["y"])))} for l in w.get("lights", [])]
    return {**w, "segments": segs, "lights": lights}


def drawings(ds: list, old: Frame, new: Frame) -> list:
    """Drawings keep their line width in squares of the old grid, scaled so they look the same on the picture."""
    m = mapper(old, new)
    k = old[0] / new[0]
    return [{**d, "points": [list(m(*p)) for p in d.get("points", [])],
             **({"width": d["width"] * k} if isinstance(d.get("width"), (int, float)) else {})} for d in ds]


def geometry(raw: dict | None, old: Frame, new: Frame) -> dict | None:
    """A GeoJSON geometry in squares (revealed fog, an explored area) moved to the new frame."""
    if not raw:
        return raw
    (g0, x0, y0), (g1, x1, y1) = old, new
    k = g0 / g1
    moved = affinity.affine_transform(shape(raw), [k, 0, 0, k, (x0 - x1) / g1, (y0 - y1) / g1])
    return mapping(moved)


def check(grid: float, ox: float, oy: float) -> str | None:
    """Why a frame can't be used, or None."""
    if not MIN_GRID <= grid <= MAX_GRID:
        return f"the grid is {MIN_GRID} to {MAX_GRID} pixels a square"
    for v, what in ((ox, "across"), (oy, "down")):
        if not 0 <= v < grid:
            return f"the offset {what} is from 0 up to one square ({grid:g} px)"
    return None
