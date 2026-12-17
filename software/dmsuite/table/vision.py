"""Line of sight (TASKS T3.2), in squares.

`visibility()` is an angular sweep: a ray from the origin towards every segment end (and just either side
of it) stops at the nearest segment, and the hit points in angle order make the polygon. numpy finds the
hits for all rays at once. A differential test checks it against a brute-force ray cast.
"""
from collections import OrderedDict
import math

import numpy as np

from shapely import STRtree
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

EPS = 1e-9
_CACHE: OrderedDict = OrderedDict()
CACHE_SIZE = 2048


DELTA = 1e-6                     # rays just either side of each corner, to see past it


def _sweep(o, segs: np.ndarray, rays: np.ndarray) -> np.ndarray:
    """For each ray angle, the nearest point where a ray from o meets a segment."""
    d = np.stack([np.cos(rays), np.sin(rays)], axis=1)                      # (k, 2)
    a, s = segs[:, 0, :], segs[:, 1, :] - segs[:, 0, :]                     # (n, 2)
    ao = a - o                                                               # (n, 2)
    out = np.empty((len(rays), 2))
    for i in range(0, len(rays), 1024):
        dd = d[i:i + 1024]
        denom = dd[:, None, 0] * s[None, :, 1] - dd[:, None, 1] * s[None, :, 0]          # (k, n)
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (ao[None, :, 0] * s[None, :, 1] - ao[None, :, 1] * s[None, :, 0]) / denom
            u = (ao[None, :, 0] * dd[:, None, 1] - ao[None, :, 1] * dd[:, None, 0]) / denom
        ok = (np.abs(denom) > EPS) & (t > 1e-9) & (u >= -1e-12) & (u <= 1 + 1e-12)
        t = np.where(ok, t, np.inf).min(axis=1)
        out[i:i + 1024] = o + dd * t[:, None]
    return out


ON_WALL = 1e-3                   # an origin this close to a wall is treated as standing on it (review V1)
NUDGE = 2.5e-3


def _near_wall(o, segments) -> bool:
    p = Point(o)
    return any(p.distance(LineString(s)) < ON_WALL for s in segments)


def _compute(origin, segments, bounds, radius) -> BaseGeometry:
    """A token standing on a wall sees only what it would see from every side of it: the views from points
    just around it, intersected. Otherwise the sweep below would look straight through that wall."""
    w, h = bounds
    o = (min(max(origin[0], 0.0), w), min(max(origin[1], 0.0), h))
    segs = list(segments)
    if segs and _near_wall(o, segs):
        views = []
        for k in range(8):
            a = k * math.pi / 4
            q = (o[0] + NUDGE * math.cos(a), o[1] + NUDGE * math.sin(a))
            if 0 <= q[0] <= w and 0 <= q[1] <= h and not _near_wall(q, segs):
                views.append(_sweep_view(q, segs, bounds, radius))
        if not views:
            return Polygon()
        g = views[0]
        for v in views[1:]:
            g = g.intersection(v)
        return areal(g)
    return _sweep_view(o, segs, bounds, radius)


def _sweep_view(origin, segments, bounds, radius) -> BaseGeometry:
    w, h = bounds
    area = box(0, 0, w, h)
    o = np.array([min(max(origin[0], 0.0), w), min(max(origin[1], 0.0), h)], dtype=float)
    if radius is not None:
        area = area.intersection(Point(o).buffer(radius, quad_segs=16))
    if area.is_empty:
        return area
    segs = list(segments)
    if segs and radius is not None:
        tree = STRtree([LineString(s) for s in segs])
        segs = [segs[i] for i in tree.query(area)]
    if not segs:
        return area
    edges = [((0, 0), (w, 0)), ((w, 0), (w, h)), ((w, h), (0, h)), ((0, h), (0, 0))]
    # Node the lines so that where two walls cross (or a wall leaves the map) is a corner rays aim at.
    noded = unary_union([LineString(x) for x in segs + edges])
    lines = getattr(noded, "geoms", [noded])
    arr = np.array([(c[i], c[i + 1]) for g in lines for c in [list(g.coords)] for i in range(len(c) - 1)],
                   dtype=float)                                              # (n, 2, 2)
    pts = np.unique(arr.reshape(-1, 2), axis=0)
    ang = np.arctan2(pts[:, 1] - o[1], pts[:, 0] - o[0])
    rays = np.sort(np.concatenate([ang - DELTA, ang, ang + DELTA]))
    hits = _sweep(o, arr, rays)
    poly = Polygon(hits)
    if not poly.is_valid:
        poly = poly.buffer(0)
    seen = poly.intersection(area)
    if seen.geom_type != "Polygon" and not seen.is_empty:
        parts = [g for g in getattr(seen, "geoms", []) if g.geom_type == "Polygon"]
        if parts:
            here = Point(o)
            seen = min(parts, key=lambda g: g.distance(here))
    return seen


def areal(g: BaseGeometry | None) -> BaseGeometry:
    """Only the parts of `g` with area: an intersection along a wall leaves lines and points behind."""
    if g is None or g.is_empty:
        return Polygon()
    if g.geom_type in ("Polygon", "MultiPolygon"):
        return g
    parts = [p for p in getattr(g, "geoms", []) if p.geom_type in ("Polygon", "MultiPolygon") and not p.is_empty]
    return unary_union(parts) if parts else Polygon()


def visibility(origin, segments, bounds, radius: float | None = None, key: str | None = None) -> BaseGeometry:
    """What can be seen from `origin` among blocking `segments`, inside the map `bounds` (cols, rows), out
    to `radius` squares if given. With a `key` (the walls' rev), results are cached."""
    if key is None:
        return _compute(origin, segments, bounds, radius)
    k = (key, round(origin[0], 6), round(origin[1], 6), tuple(bounds), radius)
    hit = _CACHE.get(k)
    if hit is None:
        hit = _compute(origin, segments, bounds, radius)
        _CACHE[k] = hit
        if len(_CACHE) > CACHE_SIZE:
            _CACHE.popitem(last=False)
    else:
        _CACHE.move_to_end(k)
    return hit
