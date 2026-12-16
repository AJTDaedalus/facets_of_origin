"""Manual fog (TASKS T2.12). A scene's fog is the area revealed to players, in squares:

    {"enabled": bool, "revealed": GeoJSON geometry or None}

GMs reveal and hide rectangles. While fog is on, players don't receive tokens (other than PCs) whose centre
lies outside the revealed area, or drawings with no point inside it. The map image itself is sent whole
(DECISIONS P2-D4).
"""
from functools import lru_cache
import json

from shapely.geometry import Point, box, mapping, shape
from shapely.geometry.base import BaseGeometry


def empty() -> dict:
    return {"enabled": False, "revealed": None}


@lru_cache(maxsize=256)
def _geom(raw: str) -> BaseGeometry | None:
    d = json.loads(raw)
    return shape(d) if d else None


def geometry(fog: dict | None) -> BaseGeometry | None:
    raw = (fog or {}).get("revealed")
    return _geom(json.dumps(raw, sort_keys=True)) if raw else None


def _store(fog: dict, g: BaseGeometry | None) -> dict:
    if g is None or g.is_empty:
        return {**fog, "revealed": None}
    g = g.simplify(0.001)
    return {**fog, "revealed": json.loads(json.dumps(mapping(g)))}


def _rect(r) -> BaseGeometry:
    x1, y1, x2, y2 = r
    return box(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))


def reveal(fog: dict, r) -> dict:
    g = geometry(fog)
    return _store(fog, _rect(r) if g is None else g.union(_rect(r)))


def hide(fog: dict, r) -> dict:
    g = geometry(fog)
    return _store(fog, None if g is None else g.difference(_rect(r)))


def reveal_all(fog: dict, cols: float, rows: float) -> dict:
    return _store(fog, box(0, 0, cols, rows))


def hide_all(fog: dict) -> dict:
    return _store(fog, None)


def visible(fog: dict | None, x: float, y: float) -> bool:
    """Whether a point in squares is visible to players."""
    if not (fog or {}).get("enabled"):
        return True
    g = geometry(fog)
    return g is not None and g.covers(Point(x, y))
