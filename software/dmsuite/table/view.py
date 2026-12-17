"""What one player can see of a scene (TASKS T3.4, DECISIONS P3-D1).

Under manual fog every player sees the area the GM revealed (or everything, with fog off). Under dynamic
vision a player sees what their own tokens see, plus anything the GM revealed by hand. Tokens are full
token dicts (as GMs get them), with `controllers`, `senses`, `light` and `conditions`.
"""
import hashlib
import math

from shapely import prepared
from shapely.geometry import LineString, Point, Polygon, mapping, shape  # noqa: F401
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from dmsuite.table import fog as F
from dmsuite.table import light as L
from dmsuite.table import vision as V
from dmsuite.table import walls as W

MODES = ("manual", "dynamic")
EXPLORED_POINTS = 20000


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
    revealed = F.geometry(fog)
    geom = seen if revealed is None else V.areal(unary_union([seen, revealed]))
    return View(geom, "dyn:" + (hashlib.sha1(geom.wkb).hexdigest() if not geom.is_empty else "")), seen


def to_json(g: BaseGeometry | None) -> dict | None:
    if g is None or g.is_empty:
        return None
    return mapping(g)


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
    if prev is not None and prev.buffer(1e-6).covers(seen):
        return old
    g = V.areal(seen if prev is None else unary_union([prev, seen]))
    for tol in (0.02, 0.05, 0.1, 0.25, 0.5):
        g = g.simplify(tol)
        if F._count(g) <= EXPLORED_POINTS:
            break
    return to_json(g)
