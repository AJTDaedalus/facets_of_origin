"""What one player can see of a scene (TASKS T3.4, DECISIONS P3-D1).

Under manual fog every player sees the area the GM revealed (or everything, with fog off). Under dynamic
vision a player sees what their own tokens see, plus anything the GM revealed by hand. Tokens are full
token dicts (as GMs get them), with `controllers`, `senses`, `light` and `conditions`.
"""
import hashlib
import json
import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict

from shapely import clip_by_rect, make_valid, prepared, set_precision
from shapely import prepare as shapely_prepare
from shapely.geometry import LineString, Point, Polygon, mapping, shape  # noqa: F401
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from dmsuite.table import fog as F
from dmsuite.table import light as L
from dmsuite.table import vision as V
from dmsuite.table import walls as W

MODES = ("manual", "dynamic")
EXPLORED_POINTS = 20000
COVER_SLACK = 0.05               # squares; the explored area is simplified at 0.02 to 0.1 anyway


class View:
    """`geom` None means everything is visible."""

    def __init__(self, geom: BaseGeometry | None, sig: str = ""):
        self.geom = geom
        self.sig = sig
        self._prep = prepared.prep(geom) if geom is not None and not geom.is_empty else None

    @property
    def everything(self) -> bool:
        return self.geom is None

    def point(self, x: float, y: float) -> bool:
        if self.geom is None:
            return True
        return self._prep is not None and self._prep.covers(Point(x, y))

    def token(self, tok: dict) -> bool:
        """A token shows when the centre of any square it covers is visible (review F4)."""
        x, y, size = tok["x"], tok["y"], tok.get("size") or 1
        if size < 1:
            return self.point(x + size / 2, y + size / 2)
        n = max(1, math.ceil(size))
        return any(self.point(x + i + 0.5, y + j + 0.5) for i in range(n) for j in range(n))


def centre(tok: dict) -> tuple[float, float]:
    s = tok.get("size") or 1
    return (tok["x"] + s / 2, tok["y"] + s / 2)


def on_table(tok: dict) -> bool:
    return not tok.get("hidden") and tok.get("layer") == "token"


def eyes(tokens: list[dict], uid: int) -> list[dict]:
    """The tokens a player sees through."""
    return [t for t in tokens if uid in (t.get("controllers") or []) and on_table(t)]


def scene_lit(walls: dict, bounds, ambient: str, tokens: list[dict]) -> BaseGeometry | None:
    sources = []
    for t in tokens:
        c = L.carried(t.get("light"))
        if c and on_table(t):
            sources.append((*centre(t), c[1]))
    return L.lit(walls, bounds, ambient, sources)


def sight(scene: dict, tokens: list[dict], uid: int, lit: BaseGeometry | None = None) -> BaseGeometry:
    """What a player's tokens see under dynamic vision (without the GM's revealed area)."""
    walls = W.normalize(scene.get("walls"))
    bounds = (scene["cols"], scene["rows"])
    mine = eyes(tokens, uid)
    if not mine:
        return Polygon()
    if lit is None and scene.get("light") == "dark":
        lit = scene_lit(walls, bounds, "dark", tokens)
    parts = [L.sees(centre(t), t.get("senses") or {}, "blinded" in (t.get("conditions") or []), walls, bounds,
                    lit if scene.get("light") == "dark" else None) for t in mine]
    parts = [p for p in parts if not p.is_empty]
    return V.areal(unary_union(parts)) if parts else Polygon()


def player_view(scene: dict, tokens: list[dict], uid: int, lit: BaseGeometry | None = None) -> tuple[View, BaseGeometry]:
    """The player's View, and their tokens' own sight (for the explored memory; empty under manual fog).
    `scene` has walls, fog, light, vision, cols and rows."""
    fog = scene.get("fog") or {}
    if scene.get("vision") != "dynamic":
        if not fog.get("enabled"):
            return View(None, "all"), Polygon()
        g = F.geometry(fog)
        return View(g if g is not None else Polygon(), f"fog:{fog.get('rev')}"), Polygon()
    seen = sight(scene, tokens, uid, lit)
    revealed = F.geometry(fog) if fog.get("enabled") else None     # fog switched off adds nothing (V9)
    geom = seen if revealed is None else V.areal(unary_union([seen, revealed]))
    return View(geom, "dyn:" + signature(geom)), seen


def signature(g: BaseGeometry | None) -> str:
    """The same shape always gives the same string, whatever order its vertices came in. A plain WKB hash
    changed when an unseen light moved, which told players something was moving (review V2)."""
    if g is None or g.is_empty:
        return ""
    raw = hashlib.sha1(g.wkb).hexdigest()           # the same shape object again: no need to redo it (T3.17)
    found, sig = _recall(_SIGS, raw)
    if found:
        return sig
    sig = _signature(g)
    _remember(_SIGS, raw, sig)
    return sig


def _signature(g: BaseGeometry) -> str:
    # simplify drops the collinear vertices a union leaves where another area's edge met this one's
    return hashlib.sha1(set_precision(g.simplify(1e-6), 1e-6).simplify(0).normalize().wkb).hexdigest()


def door_seen(geom: BaseGeometry | None, door: dict, grown: BaseGeometry | None = None) -> bool:
    """A door counts as seen when a real stretch of it lies in the area, not just an end touching its
    corner (review V3). None means everything is visible. `grown` is `door_area(geom)`, made once for a
    list of doors (T3.17)."""
    if geom is None:
        return True
    if geom.is_empty:
        return False
    line = LineString([door["a"], door["b"]])
    if grown is None:
        # only the area near the door matters: cut it to a box 0.1 around the door, then grow it by 0.05
        # (the cut edges stay 0.05 clear of the door), rather than growing the whole view (T3.17)
        x0, y0, x1, y1 = line.bounds
        local = clip_by_rect(geom, x0 - 0.1, y0 - 0.1, x1 + 0.1, y1 + 0.1)
        grown = (local if local.is_valid else make_valid(local)).buffer(0.05)
    return grown.intersection(line).length >= min(0.2, 0.5 * line.length)


# --- views kept between requests (T3.17) ----------------------------------------------------------------
# A player's view depends only on the scene's walls (by rev), light, vision mode, size and fog (by rev), and
# on where the tokens are and what they carry and see with. Keyed on all of that, a view worked out after one
# move serves the next move's "before" and every refetch in between. Geometry only is kept, and each request
# makes its own View (prepared geometry isn't shared between threads).
_VIEWS: "OrderedDict[str, tuple]" = OrderedDict()
_LITS: "OrderedDict[str, BaseGeometry | None]" = OrderedDict()
_SIGS: "OrderedDict[str, str]" = OrderedDict()
_LOCK = threading.Lock()
CACHE_SIZE = 512


def _token_key(t: dict) -> list:
    return [t.get("id"), t.get("x"), t.get("y"), t.get("size"), t.get("layer"), t.get("hidden"), t.get("light"),
            t.get("senses"), "blinded" in (t.get("conditions") or []), sorted(t.get("controllers") or [])]


def _scene_key(scene: dict) -> list:
    fog = scene.get("fog") or {}
    walls = scene.get("walls")
    rev = walls.get("rev") if isinstance(walls, dict) and "rev" in walls else W.normalize(walls)["rev"]
    return [scene.get("id"), rev, scene.get("light"), scene.get("vision"), scene.get("cols"), scene.get("rows"),
            bool(fog.get("enabled")), fog.get("rev") if fog.get("rev") else fog.get("revealed")]


def _digest(parts) -> str:
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


def _remember(cache: OrderedDict, key: str, value, size: int | None = None) -> None:
    with _LOCK:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > (size or CACHE_SIZE):
            cache.popitem(last=False)


def _recall(cache: OrderedDict, key: str):
    with _LOCK:
        if key in cache:
            cache.move_to_end(key)
            return True, cache[key]
    return False, None


def _lit_for(scene: dict, tokens: list[dict], skey: list, tkeys: list):
    if not (scene.get("vision") == "dynamic" and scene.get("light") == "dark"):
        return None
    lkey = _digest([skey, [k for t, k in zip(tokens, tkeys) if t.get("light")]])
    have, lit = _recall(_LITS, lkey)
    if not have:
        lit = scene_lit(W.normalize(scene.get("walls")), (scene["cols"], scene["rows"]), "dark", tokens)
        _remember(_LITS, lkey, lit)
    return lit


def cached_view(scene: dict, tokens: list[dict], uid: int) -> tuple[View, BaseGeometry, str]:
    """`player_view`, remembered between requests. Same inputs, same answer. Also returns the key: the same
    key means the same view and the same own sight."""
    return cached_views(scene, tokens, [uid])[uid]


# Shapely and numpy let go of the GIL for their heavy work, so players' views are worked out side by side.
# After a torch moves every player's view changes, and six one after another were most of a move (T5.9).
_POOL = ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1), thread_name_prefix="views")


def _sweep_eyes(scene: dict, tokens: list[dict], uids: list[int]) -> None:
    """The line-of-sight sweeps the players' tokens need, worked out here first. The sweep is mostly Python
    and holds the GIL, so on threads it ran slower than one after another (a door, which changes every
    sweep, went from 280 to 600 ms). What's left for the threads is shapely's clipping and joining."""
    walls = W.normalize(scene.get("walls"))
    segs, bounds = W.blocking(walls, "sight"), (scene["cols"], scene["rows"])
    for t in {id(t): t for u in uids for t in eyes(tokens, u)}.values():
        senses = t.get("senses") or {}
        blind = L.feet(senses.get("blindsight"))
        if blind:
            V.visibility(centre(t), segs, bounds, radius=blind / L.FEET, key=walls.get("rev"))
        if "blinded" not in (t.get("conditions") or []):
            V.visibility(centre(t), segs, bounds, key=walls.get("rev"))


def _publishable(g: BaseGeometry | None) -> None:
    """Prepare a shape before it goes into a cache other threads read. Preparing changes the shape in place,
    and two threads preparing one shared shape at once crashed the process (review T1); once it's prepared,
    `View` preparing it again only reads."""
    if g is not None and not g.is_empty:
        shapely_prepare(g)


def cached_views(scene: dict, tokens: list[dict], uids: list[int]) -> dict[int, tuple[View, BaseGeometry, str]]:
    """`cached_view` for several players at once: the lit area is worked out once, and the views not
    already remembered are worked out in parallel."""
    tkeys = [_token_key(t) for t in tokens]
    skey = _scene_key(scene)
    keys = {u: _digest([skey, u, tkeys]) for u in dict.fromkeys(uids)}
    hits, missing = {}, []
    for u, key in keys.items():
        found, hit = _recall(_VIEWS, key)
        if found:
            hits[u] = hit
        else:
            missing.append(u)
    if missing:
        lit = _lit_for(scene, tokens, skey, tkeys)
        if len(missing) > 1 and scene.get("vision") == "dynamic":
            _sweep_eyes(scene, tokens, missing)

        def work(u: int):
            view, seen = player_view(scene, tokens, u, lit)
            _publishable(view.geom)
            try:
                wire_of(view.geom)             # the refetch that follows sends it; made here, side by side
            except Exception:                  # the refetch makes it (or reports it) itself (review T3)
                pass
            return u, (view.geom, view.sig, seen)
        done = [work(missing[0])] if len(missing) == 1 else list(_POOL.map(work, missing))
        for u, hit in done:
            _remember(_VIEWS, keys[u], hit)
            hits[u] = hit
    return {u: (View(hits[u][0], hits[u][1]), hits[u][2], keys[u]) for u in keys}


def to_json(g: BaseGeometry | None) -> dict | None:
    if g is None or g.is_empty:
        return None
    return mapping(g)


WIRE_TOLERANCE = 0.02           # squares; what clients draw, as the explored memory is stored


_WIRES: "OrderedDict[str, dict | None]" = OrderedDict()
WIRE_CACHE_SIZE = 64                   # a wire shape can be tens of KB (review T4)


def wire_of(g: BaseGeometry | None) -> dict | None:
    """`to_wire`, remembered by the shape's bytes: a view's wire form is made once, on the thread that
    worked out the view, and the player's refetch reuses it (T5.9)."""
    if g is None or g.is_empty:
        return None
    k = hashlib.sha1(g.wkb).hexdigest()
    found, hit = _recall(_WIRES, k)
    if not found:
        hit = to_wire(g)
        _remember(_WIRES, k, hit, WIRE_CACHE_SIZE)
    return hit


def to_wire(g: BaseGeometry | None) -> dict | None:
    """A shape for a client to draw: simplified and rounded. A view straight from the sweep carries pairs of
    corners a millionth apart, and sent whole it was 170 KB a player a refetch on a mapgen cave (T3.17).
    It only draws the fog; which tokens and doors a player gets is still decided on the exact shape."""
    if g is None or g.is_empty:
        return None
    s = V.areal(set_precision(g.simplify(WIRE_TOLERANCE), 1e-3))
    return mapping(s) if not s.is_empty else mapping(g)


def from_json(d) -> BaseGeometry | None:
    if not d:
        return None
    try:
        return shape(d)
    except Exception:
        return None


def remember(old: dict | None, seen: BaseGeometry) -> dict | None:
    """The explored area after also seeing `seen`, simplified to stay small (DECISIONS P3-D3)."""
    prev = from_json(old)
    seen = V.areal(seen)
    if seen.is_empty:
        return old
    # Already known, give or take slivers narrower than the simplification below: the union and simplify
    # would change nothing worth storing (T3.17; they cost 8 ms a player a move on a mapgen cave).
    if prev is not None and prev.buffer(COVER_SLACK).covers(seen):
        return old
    g = V.areal(seen if prev is None else unary_union([prev, seen]))
    for tol in (0.02, 0.05, 0.1):
        g = g.simplify(tol)
        if F._count(g) <= EXPLORED_POINTS:
            return to_json(g)
    # Still too detailed: start again from what is seen now, rather than store something past the cap or
    # simplify so far that the edge moves through walls (review V7).
    g = V.areal(seen).simplify(0.02)
    return to_json(g) if F._count(g) <= EXPLORED_POINTS else None
