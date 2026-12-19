"""Manual fog (TASKS T2.12). A scene's fog is the area revealed to players, in squares:

    {"enabled": bool, "revealed": GeoJSON geometry or None}

GMs reveal and hide rectangles. While fog is on, players don't receive tokens (other than PCs) whose centre
lies outside the revealed area, or drawings with no point inside it. The map image itself is sent whole
(DECISIONS P2-D4).
"""
from collections import OrderedDict
import json
import threading
import math
import uuid

from shapely import prepared
from shapely.geometry import Point, box, mapping, shape
from shapely.geometry.base import BaseGeometry

MAX_POINTS = 20000          # vertices in the revealed area; past this a GM resets it (review F7)


class FogTooDetailed(ValueError):
    pass


def empty() -> dict:
    return {"enabled": False, "revealed": None}


# Parsed geometry by revision: each edit stores a fresh "rev", so a lookup never re-reads the GeoJSON (F7).
_CACHE: OrderedDict = OrderedDict()
_LOCK = threading.Lock()               # players' views are worked out on several threads (T5.9, review T6)


def _parsed(fog: dict):
    raw = fog.get("revealed")
    if not raw:
        return None, None
    key = fog.get("rev") or json.dumps(raw, sort_keys=True)
    with _LOCK:
        hit = _CACHE.get(key)
    if hit is None:
        g = shape(raw)
        hit = (g, prepared.prep(g))    # prepared here, before any other thread can see it (review T1)
        with _LOCK:
            hit = _CACHE.setdefault(key, hit)
            while len(_CACHE) > 256:
                _CACHE.popitem(last=False)
    return hit


def geometry(fog: dict | None) -> BaseGeometry | None:
    return _parsed(fog or {})[0]


def _count(g: BaseGeometry) -> int:
    if hasattr(g, "geoms"):
        return sum(_count(x) for x in g.geoms)
    if g.geom_type == "Polygon":
        return len(g.exterior.coords) + sum(len(r.coords) for r in g.interiors)
    return 0


def _store(fog: dict, g: BaseGeometry | None) -> dict:
    if g is None or g.is_empty:
        return {**fog, "revealed": None, "rev": uuid.uuid4().hex}
    g = g.simplify(0.001)
    if _count(g) > MAX_POINTS:
        raise FogTooDetailed("the revealed area is too detailed; reveal or hide all and start again")
    return {**fog, "revealed": json.loads(json.dumps(mapping(g))), "rev": uuid.uuid4().hex}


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
    p = _parsed(fog)[1]
    return p is not None and p.covers(Point(x, y))


def token_visible(fog: dict | None, x: float, y: float, size: float) -> bool:
    """A token shows when the centre of any square it covers is lit (review F4); a small one by its centre."""
    if size < 1:
        return visible(fog, x + size / 2, y + size / 2)
    n = max(1, math.ceil(size))
    return any(visible(fog, x + i + 0.5, y + j + 0.5) for i in range(n) for j in range(n))


def lit_points(fog: dict | None, points: list) -> list:
    """The points of a drawing players may see (review F3)."""
    return [pt for pt in points if visible(fog, pt[0], pt[1])]
