"""Light and what a token sees (TASKS T3.3, DECISIONS P3-D2). Positions in squares, radii in feet.

A scene's ambient light is `bright`, `dim` or `dark`. In bright or dim light a token sees its whole line
of sight. In the dark it sees the parts of its line of sight that a light reaches (each light blocked by
walls), plus darkness within its darkvision. Blindsight sees within its range whatever the light, even
when blinded. A blinded token without blindsight sees nothing.
"""
from collections import OrderedDict
import threading

from shapely import clip_by_rect, make_valid
from shapely.geometry import Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from dmsuite.rules5e.core import darkvision_of_race, feet  # noqa: F401  (re-exported)
from dmsuite.table import vision as V
from dmsuite.table import walls as W

AMBIENT = ("bright", "dim", "dark")
# SRD 5.1 light sources: (bright, dim) radii in feet, dim measured from the centre.
CARRIED = {"torch": (20, 40), "lantern": (30, 60), "light": (20, 40), "candle": (5, 10)}
FEET = W.FEET


def senses_of_monster(data: dict) -> dict:
    s = (data or {}).get("senses") or {}
    return {"darkvision": max(feet(s.get("darkvision")), feet(s.get("truesight"))),
            "blindsight": feet(s.get("blindsight"))}


def carried(light) -> tuple[float, float] | None:
    """A token's carried light, as a name from CARRIED or {"bright", "dim"} in feet."""
    if isinstance(light, str):
        return CARRIED.get(light)
    if isinstance(light, dict):
        dim = feet(light.get("dim"))
        bright = min(feet(light.get("bright")), dim)
        return (bright, dim) if dim > 0 else None
    return None


def light_area(x: float, y: float, dim_ft: float, walls: dict, bounds) -> BaseGeometry:
    if dim_ft <= 0:
        return Polygon()
    return V.visibility((x, y), W.blocking(walls, "sight"), bounds, radius=dim_ft / FEET, key=walls.get("rev"))


def lit(walls: dict, bounds, ambient: str, sources: list[tuple[float, float, float]]) -> BaseGeometry | None:
    """The lit part of the map, or None when the ambient light reaches everywhere. `sources` are
    (x, y, dim radius in feet) for lights carried by tokens; the scene's own lights come from `walls`."""
    if ambient in ("bright", "dim"):
        return None
    areas = [light_area(l["x"], l["y"], l["dim"], walls, bounds) for l in walls.get("lights", [])]
    areas += [light_area(x, y, d, walls, bounds) for x, y, d in sources]
    return V.areal(unary_union([a for a in areas if not a.is_empty])) if areas else Polygon()


class Lit(list):
    """The lit part of a dark map as its separate lights, `[(key, area)]` (T3.17). Kept apart, what a token
    sees of each light is cached on its own, so when one torch moves only that torch's share is redone."""

    def whole(self) -> BaseGeometry:
        """All the lights as one shape, made once."""
        if not hasattr(self, "_whole"):
            self._whole = V.areal(unary_union([a for _, a in self])) if self else Polygon()
        return self._whole


def lit_parts(walls: dict, bounds, sources: list[tuple[float, float, float]]) -> Lit:
    """`lit()` for a dark map, light by light. `sources` as for `lit()`."""
    rev, out = walls.get("rev"), Lit()
    for x, y, d in [(l["x"], l["y"], l["dim"]) for l in walls.get("lights", [])] + list(sources):
        area = light_area(x, y, d, walls, bounds)
        if not area.is_empty:
            out.append(((rev, tuple(bounds), round(x, 6), round(y, 6), d), area))
    return out


_PAIRS: OrderedDict = OrderedDict()
_UNIONS: OrderedDict = OrderedDict()
_LOCK = threading.Lock()


def _share(sight_key, light_key, sight: BaseGeometry, area: BaseGeometry) -> BaseGeometry:
    """What a token sees of one light, cached across requests by where the token and the light are."""
    k = (sight_key, light_key)
    with _LOCK:
        if k in _PAIRS:
            _PAIRS.move_to_end(k)
            return _PAIRS[k]
    a, b = sight.bounds, area.bounds
    if a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1]:
        out = Polygon()
    else:
        out = clipped(sight, area)
    with _LOCK:
        _PAIRS[k] = out
        while len(_PAIRS) > 8192:
            _PAIRS.popitem(last=False)
    return out


def clipped(big: BaseGeometry, area: BaseGeometry) -> BaseGeometry:
    """`big ∩ area`, piece by piece of `area`, each against `big` cut to that piece's box first. A sight
    polygon has thousands of corners and a torch's light a few dozen, so this is much quicker (T3.17)."""
    out = []
    for piece in getattr(area, "geoms", [area]):
        if piece.is_empty:
            continue
        near = clip_by_rect(big, *piece.bounds)
        if not near.is_valid:                 # a rectangle clip can leave a self-touching ring
            near = make_valid(near)
        if not near.is_empty:
            out.append(V.areal(near.intersection(piece)))
    out = [g for g in out if not g.is_empty]
    return V.areal(unary_union(out)) if out else Polygon()


def sees(centre, senses: dict, blinded: bool, walls: dict, bounds, lit_area: "BaseGeometry | Lit | None") -> BaseGeometry:
    """What a token at `centre` sees. `senses` has darkvision and blindsight in feet. `lit_area` is the lit
    part of a dark map, as one shape or as `Lit` pieces; None when the map is lit."""
    segs = W.blocking(walls, "sight")
    blind_ft = feet(senses.get("blindsight"))
    near = V.visibility(centre, segs, bounds, radius=blind_ft / FEET, key=walls.get("rev")) if blind_ft else Polygon()
    if blinded:
        return near
    sight = V.visibility(centre, segs, bounds, key=walls.get("rev"))
    if lit_area is None:
        return sight
    if isinstance(lit_area, Lit) and not lit_area:
        lit_area = Polygon()
    dark_ft = feet(senses.get("darkvision"))
    here = (walls.get("rev"), tuple(bounds), round(centre[0], 6), round(centre[1], 6))
    if isinstance(lit_area, Lit):
        with _LOCK:
            cold = sum((here, k) not in _PAIRS for k, _ in lit_area)
        if cold * 2 > len(lit_area):
            # most shares are new (the walls changed, or this token moved): one clip against all the lights
            # is cheaper than one per light (T3.17)
            lit_area = lit_area.whole()
    if isinstance(lit_area, Lit):
        shares = [(k, _share(here, k, sight, area)) for k, area in lit_area]
        # the union depends only on which shares aren't empty: a torch moving far off changes none of them
        key = (here, dark_ft, blind_ft, tuple(sorted(str(k) for k, g in shares if not g.is_empty)))
        with _LOCK:
            if key in _UNIONS:
                _UNIONS.move_to_end(key)
                return _UNIONS[key]
        parts = [g for _, g in shares]
    else:
        key = None
        parts = [clipped(sight, lit_area)] if not lit_area.is_empty else []
    if dark_ft:
        parts.append(clipped(sight, Point(centre).buffer(dark_ft / FEET, quad_segs=16)))
    if not near.is_empty:
        parts.append(near)
    parts = [p for p in parts if not p.is_empty]
    out = V.areal(unary_union(parts)) if parts else Polygon()
    if key is not None:
        with _LOCK:
            _UNIONS[key] = out
            while len(_UNIONS) > 4096:
                _UNIONS.popitem(last=False)
    return out
