"""Line of sight (TASKS T3.2), in squares.

`visibility()` is an angular sweep: a ray from the origin towards every segment end (and just either side
of it) stops at the nearest segment, and the hit points in angle order make the polygon. numpy finds the
hits for all rays at once. A differential test checks it against a brute-force ray cast.
"""
from collections import OrderedDict
import hashlib
import math
import threading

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
    """For each ray angle, the nearest point where a ray from o meets a segment.

    A ray can only meet a segment whose angular range, seen from o, holds the ray's angle. So the rays go in
    sorted chunks, and each chunk is tested only against the segments whose range overlaps the chunk's
    (T3.17: about ten times fewer tests on a mapgen cave). Segments through o or nearly so are always tested."""
    o = np.asarray(o, dtype=float)
    out = np.empty((len(rays), 2))
    if not len(segs):
        out[:] = np.inf
        return out
    pa, pb = segs[:, 0, :] - o, segs[:, 1, :] - o
    t1, t2 = np.arctan2(pa[:, 1], pa[:, 0]), np.arctan2(pb[:, 1], pb[:, 0])
    lo, hi = np.minimum(t1, t2), np.maximum(t1, t2)
    wrap = hi - lo > math.pi                                  # the short way round crosses the -pi/pi seam
    lo, hi = np.where(wrap, hi, lo), np.where(wrap, lo + 2 * math.pi, hi)
    near = (np.abs(hi - lo) > math.pi - 1e-6) | (np.hypot(*pa.T) < 1e-9) | (np.hypot(*pb.T) < 1e-9)
    lo, hi = lo - 1e-7, hi + 1e-7
    order = np.argsort(rays, kind="stable")
    for i in range(0, len(rays), 64):
        idx = order[i:i + 64]
        r = rays[idx]
        r0, r1 = r.min(), r.max()
        hit = near.copy()
        for k in (-2 * math.pi, 0.0, 2 * math.pi):
            hit |= (hi + k >= r0) & (lo + k <= r1)
        sub = segs[hit]
        dd = np.stack([np.cos(r), np.sin(r)], axis=1)                         # (k, 2)
        a, sv = sub[:, 0, :], sub[:, 1, :] - sub[:, 0, :]
        ao = a - o
        denom = dd[:, None, 0] * sv[None, :, 1] - dd[:, None, 1] * sv[None, :, 0]          # (k, n)
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (ao[None, :, 0] * sv[None, :, 1] - ao[None, :, 1] * sv[None, :, 0]) / denom
            u = (ao[None, :, 0] * dd[:, None, 1] - ao[None, :, 1] * dd[:, None, 0]) / denom
        ok = (np.abs(denom) > EPS) & (t > 1e-9) & (u >= -1e-12) & (u <= 1 + 1e-12)
        t = np.where(ok, t, np.inf).min(axis=1) if sub.shape[0] else np.full(len(r), np.inf)
        with np.errstate(invalid="ignore"):                   # a miss is inf * 0 along one axis
            out[idx] = o + dd * t[:, None]
    return out


ON_WALL = 1e-3                   # an origin this close to a wall is treated as standing on it (review V1)
NUDGE = 2.5e-3


def distances(o, segments) -> np.ndarray:
    """The distance from point o to each segment, for all of them at once (T3.17)."""
    if not len(segments):
        return np.empty(0)
    arr = np.asarray(segments, dtype=float).reshape(-1, 2, 2)
    a, b = arr[:, 0, :], arr[:, 1, :]
    ab, ap = b - a, np.asarray(o, dtype=float) - a
    den = (ab * ab).sum(axis=1)
    t = np.clip(np.where(den > 0, (ap * ab).sum(axis=1) / np.where(den > 0, den, 1), 0.0), 0.0, 1.0)
    d = ap - ab * t[:, None]
    return np.sqrt((d * d).sum(axis=1))


def _near_wall(o, segments) -> bool:
    return bool(len(segments)) and bool((distances(o, segments) < ON_WALL).any())


_CACHE_LOCK = threading.Lock()
_NODED: OrderedDict = OrderedDict()
_NODED_LOCK = threading.Lock()


def _node(segs: list, bounds) -> np.ndarray:
    """The segments and the map's edges, split where they cross, as an (n, 2, 2) array."""
    w, h = bounds
    edges = [((0, 0), (w, 0)), ((w, 0), (w, h)), ((w, h), (0, h)), ((0, h), (0, 0))]
    # Node the lines so that where two walls cross (or a wall leaves the map) is a corner rays aim at.
    noded = unary_union([LineString(x) for x in list(segs) + edges])
    lines = getattr(noded, "geoms", [noded])
    return np.array([(c[i], c[i + 1]) for g in lines for c in [list(g.coords)] for i in range(len(c) - 1)],
                    dtype=float)


def _noded(segs: list, bounds, key) -> np.ndarray:
    """`_node`, once per walls revision: it doesn't depend on where the viewer stands (T3.17)."""
    if key is None:
        return _node(segs, bounds)
    arr = np.asarray(segs, dtype=float)
    k = (key, tuple(bounds), hashlib.sha1(arr.tobytes()).hexdigest())     # the very segments, not just the rev
    with _NODED_LOCK:                                   # used from the server's worker threads (review P3)
        hit = _NODED.get(k)
        if hit is not None:
            _NODED.move_to_end(k)
            return hit
    hit = _node(segs, bounds)
    with _NODED_LOCK:
        _NODED[k] = hit
        while len(_NODED) > 64:
            _NODED.popitem(last=False)
    return hit


INSET = 1e-4


def _inside(origin, bounds) -> tuple[float, float]:
    """The origin, kept a hair inside the map: from exactly on its edge the sweep's rays run along the edge
    and the view came out empty, so a light on the border lit nothing (review P1)."""
    w, h = bounds
    return (min(max(origin[0], INSET), w - INSET), min(max(origin[1], INSET), h - INSET))


def _compute(origin, segments, bounds, radius, key=None) -> BaseGeometry:
    """A token standing on a wall sees only what it would see from every side of it: the views from points
    just around it, intersected. Otherwise the sweep below would look straight through that wall."""
    w, h = bounds
    o = _inside(origin, bounds)
    segs = list(segments)
    if segs and _near_wall(o, segs):
        views = []
        for k in range(8):
            a = k * math.pi / 4
            q = (o[0] + NUDGE * math.cos(a), o[1] + NUDGE * math.sin(a))
            if 0 <= q[0] <= w and 0 <= q[1] <= h and not _near_wall(q, segs):
                views.append(_sweep_view(q, segs, bounds, radius, key))
        if not views:
            return Polygon()
        g = views[0]
        for v in views[1:]:
            g = g.intersection(v)
        return areal(g)
    return _sweep_view(o, segs, bounds, radius, key)


def _sweep_view(origin, segments, bounds, radius, key=None) -> BaseGeometry:
    w, h = bounds
    area = box(0, 0, w, h)
    o = np.array(_inside(origin, bounds), dtype=float)
    if radius is not None:
        area = area.intersection(Point(o).buffer(radius, quad_segs=16))
    if area.is_empty:
        return area
    segs = list(segments)
    if not segs:
        return area
    if key is not None:
        # every wall noded once per revision; with a radius, only the pieces near enough to matter
        arr = _noded(segs, bounds, key)
        if radius is not None:
            x0, y0, x1, y1 = area.bounds
            lo, hi = arr.min(axis=1), arr.max(axis=1)
            # the noded map edge always stays, so every ray ends somewhere; adding it again as whole sides
            # left duplicate segments that emptied the view from a point on the border (review P1)
            edge = (((lo[:, 0] == 0) & (hi[:, 0] == 0)) | ((lo[:, 0] == w) & (hi[:, 0] == w))
                    | ((lo[:, 1] == 0) & (hi[:, 1] == 0)) | ((lo[:, 1] == h) & (hi[:, 1] == h)))
            arr = arr[edge | ((hi[:, 0] >= x0) & (lo[:, 0] <= x1) & (hi[:, 1] >= y0) & (lo[:, 1] <= y1))]
    else:
        if radius is not None:
            tree = STRtree([LineString(s) for s in segs])
            segs = [segs[i] for i in tree.query(area)]
            if not segs:
                return area
        arr = _node(segs, bounds)                                            # (n, 2, 2)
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
    with _CACHE_LOCK:                  # players' views are worked out on several threads at once (T5.9)
        hit = _CACHE.get(k)
        if hit is not None:
            _CACHE.move_to_end(k)
            return hit
    hit = _compute(origin, segments, bounds, radius, key)
    with _CACHE_LOCK:
        _CACHE[k] = hit
        while len(_CACHE) > CACHE_SIZE:
            _CACHE.popitem(last=False)
    return hit
