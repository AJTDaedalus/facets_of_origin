"""Light and what a token sees (TASKS T3.3, DECISIONS P3-D2). Positions in squares, radii in feet.

A scene's ambient light is `bright`, `dim` or `dark`. In bright or dim light a token sees its whole line
of sight. In the dark it sees the parts of its line of sight that a light reaches (each light blocked by
walls), plus darkness within its darkvision. Blindsight sees within its range whatever the light, even
when blinded. A blinded token without blindsight sees nothing.
"""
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


def sees(centre, senses: dict, blinded: bool, walls: dict, bounds, lit_area: BaseGeometry | None) -> BaseGeometry:
    """What a token at `centre` sees. `senses` has darkvision and blindsight in feet."""
    segs = W.blocking(walls, "sight")
    blind_ft = feet(senses.get("blindsight"))
    near = V.visibility(centre, segs, bounds, radius=blind_ft / FEET, key=walls.get("rev")) if blind_ft else Polygon()
    if blinded:
        return near
    sight = V.visibility(centre, segs, bounds, key=walls.get("rev"))
    if lit_area is None:
        return sight
    dark_ft = feet(senses.get("darkvision"))
    parts = [clipped(sight, lit_area)] if not lit_area.is_empty else []
    if dark_ft:
        parts.append(clipped(sight, Point(centre).buffer(dark_ft / FEET, quad_segs=16)))
    if not near.is_empty:
        parts.append(near)
    parts = [p for p in parts if not p.is_empty]
    return V.areal(unary_union(parts)) if parts else Polygon()
