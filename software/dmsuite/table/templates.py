"""Area templates (TASKS T3.12, DECISIONS P3-D8). Everything is in squares; sizes are in feet.

A template is {"shape", "origin": [x, y], "size", "angle", "width"}:
  sphere  every point within `size` feet of the origin
  cone    from the origin along `angle`, `size` feet long and as wide at each point as it is far
  cube    a `size`-foot square with the middle of one face on the origin, reaching out along `angle`
  line    from the origin along `angle`, `size` feet long and `width` feet wide
Angles are degrees clockwise from east (y runs south). A token is caught when the shape covers the
centre of a square it occupies and the line from the origin to that centre crosses no wall.
"""
import math

from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.prepared import prep

FEET = 5
SHAPES = ("sphere", "cone", "cube", "line")
MAX_FEET = 1000
EPS = 1e-9


def clean(t: dict, cols: int, rows: int) -> dict:
    """A template checked against the map, or ValueError."""
    if not isinstance(t, dict) or t.get("shape") not in SHAPES:
        raise ValueError(f"a template's shape is one of {', '.join(SHAPES)}")
    try:
        x, y = (float(v) for v in t["origin"])
        size, angle, width = float(t["size"]), float(t.get("angle", 0)), float(t.get("width", FEET))
    except (KeyError, TypeError, ValueError):
        raise ValueError("a template needs an origin [x, y] and a size") from None
    if not all(math.isfinite(v) for v in (x, y, size, angle, width)):
        raise ValueError("a template's numbers must be finite")
    if not (0 <= x <= cols and 0 <= y <= rows):
        raise ValueError("a template's origin must be on the map")
    if not 0 < size <= MAX_FEET or not 0 < width <= MAX_FEET:
        raise ValueError(f"a template's size and width are 1 to {MAX_FEET} ft")
    return {"shape": t["shape"], "origin": [round(x, 3), round(y, 3)], "size": size, "angle": angle % 360,
            "width": width}


def polygon(t: dict) -> Polygon:
    ox, oy = t["origin"]
    n = t["size"] / FEET
    a = math.radians(t["angle"])
    dx, dy = math.cos(a), math.sin(a)          # along
    px, py = -dy, dx                           # across
    if t["shape"] == "sphere":
        return Point(ox, oy).buffer(n, quad_segs=32)
    if t["shape"] == "cone":
        ex, ey = ox + dx * n, oy + dy * n
        return Polygon([(ox, oy), (ex + px * n / 2, ey + py * n / 2), (ex - px * n / 2, ey - py * n / 2)])
    half = n / 2 if t["shape"] == "cube" else t["width"] / FEET / 2
    return Polygon([(ox + px * half, oy + py * half), (ox + dx * n + px * half, oy + dy * n + py * half),
                    (ox + dx * n - px * half, oy + dy * n - py * half), (ox - px * half, oy - py * half)])


def outline(t: dict) -> list[list[float]]:
    """The shape's corners, for drawing (a sphere as a 128-gon)."""
    return [[round(x, 4), round(y, 4)] for x, y in polygon(t).exterior.coords[:-1]]


def area(t: dict) -> float:
    return polygon(t).area


def _cover(t: dict):
    # a hair of slack, so a centre exactly on the edge counts
    return prep(polygon(t).buffer(EPS))


def squares(t: dict, cols: int, rows: int) -> set[tuple[int, int]]:
    """The squares on the map whose centres the template covers."""
    p = polygon(t)
    cov = _cover(t)
    x0, y0, x1, y1 = p.bounds
    return {(c, r) for c in range(max(0, math.floor(x0)), min(cols, math.ceil(x1)))
            for r in range(max(0, math.floor(y0)), min(rows, math.ceil(y1)))
            if cov.contains(Point(c + 0.5, r + 0.5))}


def caught(t: dict, tokens: list[dict], walls: list) -> list[int]:
    """Ids of the tokens caught, in the order given. `walls` are blocking segments ((x, y), (x, y))."""
    poly = polygon(t)
    cov = _cover(t)
    o = Point(*t["origin"])
    near_o = o.buffer(1e-6)
    # every shape is convex and holds its origin, so a line from the origin to a covered centre stays inside
    # it: only walls crossing the shape's box can block (review C5)
    x0, y0, x1, y1 = poly.bounds
    near = [w for w in walls if not (max(w[0][0], w[1][0]) < x0 or min(w[0][0], w[1][0]) > x1 or
                                     max(w[0][1], w[1][1]) < y0 or min(w[0][1], w[1][1]) > y1)]
    block = MultiLineString([list(w) for w in near]) if near else None

    def clear(pt: Point) -> bool:
        if block is None:
            return True
        hit = LineString([o, pt]).intersection(block)
        return hit.is_empty or hit.within(near_o)        # a template placed on a wall reaches both sides of it

    out = []
    for tk in tokens:
        n = max(1, math.ceil(float(tk.get("size", 1)) - 1e-9))
        if tk["x"] > x1 or tk["y"] > y1 or tk["x"] + n < x0 or tk["y"] + n < y0:
            continue
        cells = [Point(tk["x"] + i + 0.5, tk["y"] + j + 0.5) for i in range(n) for j in range(n)]
        if any(cov.contains(c) and clear(c) for c in cells):
            out.append(tk["id"])
    return out
