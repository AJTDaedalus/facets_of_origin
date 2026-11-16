"""Prop library, place and scatter (T21, T22). Props are built from shapely parts
in prop-local feet, then rotated, placed, shadowed, filled and inked."""
from __future__ import annotations

from typing import Any, Literal

import numpy as np
import shapely
from pydantic import Field as PField
from scipy import ndimage
from shapely import affinity
from shapely.geometry import LineString, Point as SPoint, Polygon, box

from ..color import composite_patch, resolve_color
from ..layers import Image, Mask, Geometry
from ..recipe import RecipeError
from ..registry import ParamModel, op
from .common import Point, PosFt, Ref, Unit
from .masks import Patch, rasterize_patch
from .paint import stroke_geometry_alpha

COLORS = {"wood": "#8a6440", "wood_light": "#a77f55", "wood_dark": "#5e412a", "cloth": "#9c3b32",
          "linen": "#e8e0cc", "metal": "#77736c", "stone_light": "#c2bbad", "stone": "#9d968a",
          "stone_dark": "#6f695f", "foliage": "#4c5a44", "foliage_light": "#66755c",
          "foliage_dark": "#2f4722", "foliage_top": "#8a977a", "fire": "#f0a040", "rug": "#7b3f3a", "rug_trim": "#c9a45c",
          "felt": "#2f6b4a", "chip": "#c9a45c", "bottle": "#3d5a3a", "spill": "#4a1e22", "sack": "#9a8560",
          "palm": "#3b4a33", "palm_dark": "#1f281b",
          "blackwood": "#1a1a19", "blackwood_light": "#2e2e2b", "tent": "#2c2e2e",
          "dark_flame": "#1b0f26", "dark_flame_rim": "#4c3d5e",
          "upland_light": "#e3d3a6", "upland_dark": "#a9925f", "ink_fill": "#1c1814",
          "mtn_light": "#cfc2ae", "mtn_dark": "#7d6a58"}

INK_FINE, INK_MED = 0.1, 0.16
DETAIL = 0.075            # detail lines (staves, boards, folds, cracks): at least a pixel at VTT scale
NO_AUTO_SHADE = {"tree", "rug", "banner", "pebbles", "rubble", "mountain", "hill", "clutter", "palm", "tent", "dark_fire"}   # flat, or shades itself


def _blob(r, lobes, rng, rough=0.18, n=64):
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    ph = rng.uniform(0, 2 * np.pi)
    rr = r * (1 + rough * np.sin(lobes * a + ph) * 0.6 + rough * 0.4 * np.sin((lobes + 3) * a + 2 * ph))
    rr *= 1 + rng.uniform(-0.05, 0.05, n) * rough * 2
    return Polygon(np.c_[rr * np.cos(a), rr * np.sin(a)])


def _scallop(r, lobes, rng):
    parts = [SPoint(0, 0).buffer(r * 0.72)]
    for i in range(lobes):
        a = 2 * np.pi * i / lobes + rng.uniform(-0.25, 0.25)
        d = r * rng.uniform(0.55, 0.68)
        parts.append(SPoint(d * np.cos(a), d * np.sin(a)).buffer(r * rng.uniform(0.32, 0.42)))
    return shapely.unary_union(parts)


# ---- wood detail helpers (owner feedback 2026-11-14: crates, bridges look less detailed) ----
# Published props carry depth in bevelled frames (light NW face, dark SE face), grain lines
# and knots on every plank, nail heads, and uneven planks. These build that in prop-local feet.
FACET_SHADE = (0.22, 0.38)   # bevel faces: max lighten toward white (NW), darken toward black (SE)


def _grain(x0, y0, x1, y1, rng, n=None, knots=True):
    """Wavy grain lines running along x inside the rectangle, plus the odd knot."""
    L, H = x1 - x0, y1 - y0
    n = n or max(1, int(round(H / 0.22)))
    out = []
    for k in range(n):
        y = y0 + H * (k + rng.uniform(0.35, 0.65)) / n
        a = rng.uniform(x0, x0 + L * 0.25)
        b = rng.uniform(x1 - L * 0.25, x1)
        xs = np.linspace(a, b, 9)
        amp = H * rng.uniform(0.02, 0.06)
        ph, fr = rng.uniform(0, 2 * np.pi), rng.uniform(1.0, 2.5) * 2 * np.pi / max(L, 1e-6)
        ys = np.clip(y + amp * np.sin(fr * xs + ph), y0 + H * 0.05, y1 - H * 0.05)
        out.append((LineString(np.c_[xs, ys]), None, DETAIL))
    if knots and L * H > 0.6 and rng.random() < 0.6:
        cx, cy = rng.uniform(x0 + L * 0.2, x1 - L * 0.2), rng.uniform(y0 + H * 0.3, y1 - H * 0.3)
        r = min(H * 0.18, 0.18)
        k = affinity.scale(SPoint(cx, cy).buffer(r), 1.8, 1.0)
        out.append((k.exterior, None, DETAIL))
    return out


def _nails(pts, s):
    r = max(s * 0.02, 0.05)
    return [(SPoint(x, y).buffer(r), "ink_fill", 0) for x, y in pts]


def _bevel_box(x0, y0, x1, y1, inset, base):
    """A bevelled frame: four trapezoid faces toned by which way they face (see draw_prop),
    the inner panel, and the corner mitre lines."""
    o = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    i = [(x0 + inset, y0 + inset), (x1 - inset, y0 + inset), (x1 - inset, y1 - inset), (x0 + inset, y1 - inset)]
    faces = [(Polygon([o[k], o[(k + 1) % 4], i[(k + 1) % 4], i[k]]), "facet:" + base, 0) for k in range(4)]
    mitres = [(LineString([o[k], i[k]]), None, INK_FINE * 0.6) for k in range(4)]
    return faces, Polygon(i), mitres


def _plank(x0, y0, x1, y1, rng, rag=0.0):
    """One plank as a polygon whose short ends are slightly ragged/uneven."""
    def end(x, lo, hi):
        return [(x + rng.uniform(-rag, rag), lo), (x + rng.uniform(-rag, rag), (lo + hi) / 2), (x + rng.uniform(-rag, rag), hi)]
    a, b = end(x0, y0, y1), end(x1, y0, y1)
    return Polygon([a[0], b[0], b[1], b[2], a[2], a[1]])


# Each builder: (size_ft, rng) -> list of (geometry, colour key or None, ink width or 0)
def p_table(s, rng):
    h = s * 0.28
    t = box(-s / 2, -h, s / 2, h)
    seams = [LineString([(-s / 2, y), (s / 2, y)]) for y in (-h / 3, h / 3)]
    grain = []
    for y0 in (-h, -h / 3, h / 3):
        grain += _grain(-s / 2, y0, s / 2, y0 + 2 * h / 3, rng, n=2)
    return [(t, "wood", INK_MED)] + [(l, None, INK_FINE * 0.7) for l in seams] + grain


def p_round_table(s, rng):
    return [(SPoint(0, 0).buffer(s / 2), "wood", INK_MED), (SPoint(0, 0).buffer(s * 0.36).exterior, None, INK_FINE * 0.7)]


def p_chair(s, rng):
    return [(box(-s / 2, -s / 2, s / 2, s / 2), "wood_light", INK_FINE),
            (box(-s / 2, -s / 2, s / 2, -s * 0.3), "wood_dark", INK_FINE)]


def p_bed(s, rng):
    w = s * 0.5
    frame = box(-s / 2, -w / 2, s / 2, w / 2)
    blanket = box(-s / 2 + s * 0.3, -w / 2 + 0.04 * s, s / 2 - 0.03 * s, w / 2 - 0.04 * s)
    pillow = box(-s / 2 + s * 0.05, -w / 2 + w * 0.15, -s / 2 + s * 0.24, w / 2 - w * 0.15)
    folds = [(LineString([(x, -w / 2 + 0.06 * s), (x + s * 0.03, w / 2 - 0.06 * s)]), None, DETAIL)
             for x in np.linspace(-s / 2 + s * 0.42, s / 2 - s * 0.1, 3)]
    return [(frame, "wood", INK_MED), (blanket, "cloth", INK_FINE), (pillow, "linen", INK_FINE)] + folds


def p_bunk(s, rng):
    parts = p_bed(s, rng)
    w = s * 0.5
    parts.append((box(-s / 2 + 0.08 * s, -w / 2 + 0.06 * s, s / 2 - 0.08 * s, w / 2 - 0.06 * s).exterior, None, INK_FINE))
    return parts


def p_crate(s, rng):
    """A bevelled crate: lit and shadowed frame faces, a grained lid, a cross-brace of real
    boards (double-lined), and nail heads at the corners."""
    h = s / 2
    inset = s * 0.13
    faces, lid, mitres = _bevel_box(-h, -h, h, h, inset, "wood")
    li = h - inset
    parts = [(box(-h, -h, h, h), "wood", 0)] + faces + [(lid, "wood_light", INK_FINE)]
    style = rng.integers(3)                 # 0: X brace, 1: one diagonal, 2: plain lid boards
    if style == 2:
        for k in range(3):
            y0 = -li + 2 * li * k / 3
            parts += _grain(-li, y0, li, y0 + 2 * li / 3, rng, n=2, knots=False)
            if k:
                parts.append((LineString([(-li, y0), (li, y0)]), None, INK_FINE * 0.6))
    else:
        parts += _grain(-li, -li, li, li, rng, n=4, knots=False)
        diags = [((-li, -li), (li, li))] + ([((-li, li), (li, -li))] if style == 0 else [])
        bw = s * 0.07
        braces = [LineString(d).buffer(bw, cap_style=2).intersection(lid) for d in diags]
        for b in braces:
            parts.append((b, "wood", INK_FINE * 0.7))
    parts += mitres
    parts += [(box(-h, -h, h, h).exterior, None, INK_MED)]
    c = h - inset / 2
    parts += _nails([(-c, -c), (c, -c), (c, c), (-c, c)], s)
    return parts


def p_barrel(s, rng):
    """A barrel from above: thick rim, staves, a dark iron hoop, a grained lid with a bung."""
    r = s / 2
    staves = [(LineString([(np.cos(a) * r * 0.74, np.sin(a) * r * 0.74), (np.cos(a) * r, np.sin(a) * r)]),
               None, DETAIL) for a in np.linspace(0, 2 * np.pi, 14, endpoint=False) + rng.uniform(0, 0.4)]
    lid = SPoint(0, 0).buffer(r * 0.66)
    grain = []
    for k in range(-2, 3):
        y = k * r * 0.22 + rng.uniform(-0.03, 0.03) * s
        xs = np.linspace(-r, r, 11)
        ys = y + r * 0.02 * np.sin(xs * 2.5 / r + rng.uniform(0, 6))
        g = LineString(np.c_[xs, ys]).intersection(lid.buffer(-r * 0.06))
        if g.geom_type in ("LineString", "MultiLineString"):
            grain.append((g, None, DETAIL))
    seams = [(LineString([(-r * 0.66, y), (r * 0.66, y)]).intersection(lid), None, INK_FINE * 0.5)
             for y in (-r * 0.33, r * 0.33)]
    bx, by = rng.uniform(-0.2, 0.2) * r, rng.uniform(0.2, 0.4) * r
    return [(SPoint(0, 0).buffer(r), "wood", INK_MED),
            (SPoint(0, 0).buffer(r * 0.86).exterior, None, INK_FINE * 1.4)] + staves + [
            (lid, "wood_light", INK_FINE)] + grain + [s_ for s_ in seams if not s_[0].is_empty] + [
            (SPoint(bx, by).buffer(r * 0.08), "wood_dark", INK_FINE * 0.6)]


def p_chest(s, rng):
    """A chest from above: bevelled lid, grained boards, iron bands with rivets, a lock plate."""
    w = s * 0.6
    h, hw = s / 2, w / 2
    faces, lid, mitres = _bevel_box(-h, -hw, h, hw, w * 0.12, "wood")
    li_x, li_y = h - w * 0.12, hw - w * 0.12
    parts = [(box(-h, -hw, h, hw), "wood", 0)] + faces + [(lid, "wood_light", INK_FINE)]
    for k in range(3):
        y0 = -li_y + 2 * li_y * k / 3
        parts += _grain(-li_x, y0, li_x, y0 + 2 * li_y / 3, rng, n=1, knots=False)
        if k:
            parts.append((LineString([(-li_x, y0), (li_x, y0)]), None, DETAIL))
    parts += mitres + [(box(-h, -hw, h, hw).exterior, None, INK_MED)]
    for x in (-h * 0.62, h * 0.62):
        parts.append((box(x - s * 0.045, -hw, x + s * 0.045, hw), "metal", INK_FINE))
        parts += _nails([(x, -hw * 0.7), (x, 0), (x, hw * 0.7)], s * 0.7)
    parts += [(box(-s * 0.08, -w * 0.18, s * 0.08, w * 0.18), "metal", INK_FINE),
              (SPoint(0, 0).buffer(s * 0.025), "ink_fill", 0)]
    return parts


def p_rubble(s, rng):
    parts = []
    for _ in range(int(rng.integers(5, 9))):
        r = s * rng.uniform(0.08, 0.2)
        c = rng.uniform(-s * 0.32, s * 0.32, 2)
        g = affinity.translate(_blob(r, int(rng.integers(3, 6)), rng, 0.35, 12), *c)
        parts.append((g, rng.choice(["stone_light", "stone", "stone_dark"]), INK_FINE))
    return parts


def p_pebbles(s, rng):
    parts = []
    for _ in range(int(rng.integers(2, 5))):
        r = s * rng.uniform(0.07, 0.16)
        c = rng.uniform(-s * 0.35, s * 0.35, 2)
        g = affinity.translate(_blob(r, int(rng.integers(3, 5)), rng, 0.3, 10), *c)
        parts.append((g, rng.choice(["stone_light", "stone"]), INK_FINE * 0.8))
    return parts


def p_stalagmite(s, rng):
    base = _blob(s / 2, 7, rng, 0.1, 48)
    mid = affinity.translate(_blob(s * 0.34, 6, rng, 0.12, 36), -s * 0.04, -s * 0.05)
    tip = affinity.translate(_blob(s * 0.13, 5, rng, 0.1, 24), -s * 0.07, -s * 0.08)
    cracks = []
    for i in range(int(rng.integers(4, 7))):
        a = rng.uniform(0, 2 * np.pi)
        r0, r1 = s * 0.18, s * rng.uniform(0.36, 0.46)
        cracks.append((LineString([(r0 * np.cos(a), r0 * np.sin(a)), (r1 * np.cos(a + 0.15), r1 * np.sin(a + 0.15))]),
                       None, INK_FINE * 0.6))
    return [(base, "stone_dark", INK_MED), (mid, "stone", INK_FINE * 0.7), (tip, "stone_light", 0)] + cracks


def p_boulder(s, rng):
    b = _blob(s / 2, 4, rng, 0.35, 20)
    hl = affinity.translate(affinity.scale(b, 0.55, 0.5), -s * 0.1, -s * 0.12)
    cracks = []
    for _ in range(int(rng.integers(2, 4))):
        a0 = rng.uniform(0, 2 * np.pi)
        p0 = (np.cos(a0) * s * 0.45, np.sin(a0) * s * 0.45)
        p1 = (p0[0] * 0.3 + rng.uniform(-0.1, 0.1) * s, p0[1] * 0.3 + rng.uniform(-0.1, 0.1) * s)
        cracks.append((LineString([p0, p1]).intersection(b), None, DETAIL))
    return [(b, "stone", INK_MED), (hl, "stone_light", 0)] + [c for c in cracks if not c[0].is_empty]


def _canopy(r, lobes, rng):
    parts = [SPoint(0, 0).buffer(r * 0.7)]
    for i in range(lobes):
        a = 2 * np.pi * i / lobes + rng.uniform(-0.15, 0.15)
        d = r * rng.uniform(0.66, 0.76)
        parts.append(SPoint(d * np.cos(a), d * np.sin(a)).buffer(r * rng.uniform(0.2, 0.28)))
    return shapely.unary_union(parts)


def p_tree(s, rng):
    c = _canopy(s / 2, int(rng.integers(13, 18)), rng)
    mid = affinity.translate(_canopy(s * 0.36, int(rng.integers(9, 12)), rng), -s * 0.05, -s * 0.06)
    top = affinity.translate(_canopy(s * 0.2, int(rng.integers(6, 9)), rng), -s * 0.1, -s * 0.11)
    cx, cy = -s * 0.04, -s * 0.05
    branches = []
    n = int(rng.integers(7, 11))
    for i in range(n):
        a = 2 * np.pi * i / n + rng.uniform(-0.3, 0.3)
        L = s * rng.uniform(0.12, 0.24)
        branches.append((LineString([(cx, cy), (cx + L * np.cos(a), cy + L * np.sin(a))]), None, INK_FINE * 0.55))
    crescent = c.difference(affinity.translate(c, -s * 0.16, -s * 0.16))
    shading = []
    for k in np.linspace(-0.5, 0.5, 11):
        ln = LineString([(k * s - s * 0.3, s * 0.6), (k * s + s * 0.3, -s * 0.6)]).intersection(crescent)
        for piece in getattr(ln, "geoms", [ln]):
            if not piece.is_empty and piece.length > s * 0.03:
                shading.append((piece, None, INK_FINE * 0.55))
    return [(c, "foliage", INK_MED * 2.0), (mid, "foliage_light", INK_FINE * 0.9), (top, "foliage_top", INK_FINE * 0.6)] + branches + shading


def p_bush(s, rng):
    c = _scallop(s / 2, int(rng.integers(5, 8)), rng)
    inner = affinity.translate(_scallop(s * 0.28, 4, rng), -s * 0.06, -s * 0.06)
    return [(c, "foliage", INK_FINE), (inner, "foliage_light", 0)]


def p_bridge(s, rng):
    """A plank footbridge: planks of uneven width with ragged ends, gaps between them, grain on
    each, twisted rope rails, and lashed posts at the four corners."""
    w = s * 0.42
    hw = w / 2
    parts = [(box(-s / 2, -hw, s / 2, hw), "wood_dark", 0)]           # shows through the gaps
    x = -s / 2
    k = min(1.0, s / 6)                   # planks, gaps and posts shrink with a small bridge
    gap = max(s * 0.008, 0.05 * k)
    deck = box(-s / 2, -hw, s / 2, hw)
    while x < s / 2 - 1e-6:
        pw = rng.uniform(0.55, 0.95) * k
        if s / 2 - x - pw < 0.45 * k:         # the last plank runs to the end of the deck
            pw = s / 2 - x
        lo, hi = -hw * rng.uniform(0.9, 1.0), hw * rng.uniform(0.9, 1.0)
        pl = _plank(lo, x + gap / 2, hi, x + pw - gap / 2, rng, rag=0.04 * k)
        pl = affinity.affine_transform(pl, [0, 1, 1, 0, 0, 0]).intersection(deck)   # runs across the deck; ragged ends stay on it
        if pl.is_empty or pl.geom_type != "Polygon":
            x += pw
            continue
        parts.append((pl, "wood_light", INK_FINE * 0.8))
        g = _grain(lo, x + gap, hi, x + pw - gap, rng, n=2, knots=True)
        parts += [(affinity.affine_transform(gl, [0, 1, 1, 0, 0, 0]), c, iw) for gl, c, iw in g]
        if rng.random() < 0.7:
            parts += _nails([(x + pw / 2, lo * 0.85), (x + pw / 2, hi * 0.85)], s * 0.12)
        x += pw
    post_r = min(max(w * 0.07, 0.18), w * 0.2)
    for y in (-hw, hw):
        rope = LineString([(-s / 2, y), (s / 2, y)])
        parts.append((rope.buffer(post_r * 0.45, cap_style=2), "linen", INK_FINE * 0.7))
        n = int(s / (post_r * 0.9))
        for xx in np.linspace(-s / 2 + post_r, s / 2 - post_r, max(n, 2)):
            d = post_r * 0.4
            parts.append((LineString([(xx - d, y - d), (xx + d, y + d)]), None, DETAIL))
        for xx in (-s / 2, s / 2):
            parts.append((SPoint(xx, y).buffer(post_r), "wood", INK_FINE))
            parts.append((SPoint(xx, y).buffer(post_r * 0.5).exterior, None, DETAIL))
    return parts


def p_brazier(s, rng):
    return [(SPoint(0, 0).buffer(s / 2), "metal", INK_MED), (SPoint(0, 0).buffer(s * 0.3), "fire", 0),
            (SPoint(0, 0).buffer(s * 0.14), "linen", 0)]


def p_pillar(s, rng):
    flutes = [(LineString([(np.cos(a) * s * 0.36, np.sin(a) * s * 0.36), (np.cos(a) * s * 0.5, np.sin(a) * s * 0.5)]),
               None, DETAIL) for a in np.linspace(0, 2 * np.pi, 16, endpoint=False)]
    return [(SPoint(0, 0).buffer(s / 2), "stone_light", INK_MED), (SPoint(0, 0).buffer(s * 0.36).exterior, None, INK_FINE)] + flutes


def p_statue(s, rng):
    star = Polygon([(np.cos(a) * (s * 0.3 if i % 2 else s * 0.14), np.sin(a) * (s * 0.3 if i % 2 else s * 0.14))
                    for i, a in enumerate(np.linspace(-np.pi / 2, 1.5 * np.pi, 10, endpoint=False))])
    return [(box(-s / 2, -s / 2, s / 2, s / 2), "stone_light", INK_MED), (star, "stone_dark", INK_FINE)]


def p_rug(s, rng):
    w = s * 0.62
    o = box(-s / 2, -w / 2, s / 2, w / 2)
    i = box(-s * 0.42, -w * 0.38, s * 0.42, w * 0.38)
    d = Polygon([(0, -w * 0.3), (s * 0.3, 0), (0, w * 0.3), (-s * 0.3, 0)])
    return [(o, "rug", INK_FINE), (i.exterior, "rug_trim", INK_FINE * 0.7), (d, "rug_trim", 0)]


def p_banner(s, rng):
    return [(box(-s / 2, -s * 0.12, s / 2, s * 0.12), "cloth", INK_FINE),
            (LineString([(-s / 2, s * 0.06), (s / 2, s * 0.06)]), None, INK_FINE * 0.6)]


def p_mountain(s, rng):
    ax = rng.uniform(-0.12, 0.12) * s
    A = (ax, -0.42 * s)
    L, R = (-s / 2, 0.28 * s), (s / 2, 0.28 * s)
    F = (ax + rng.uniform(0.02, 0.14) * s, 0.28 * s)
    left = Polygon([A, L, F])
    right = Polygon([A, F, R])
    hatch = []
    for t in np.linspace(0.08, 0.92, int(rng.integers(7, 11))):
        px, py = A[0] + (R[0] - A[0]) * t, A[1] + (R[1] - A[1]) * t
        ln = LineString([(px, py), (px - 0.08 * s, py + 0.35 * s)]).intersection(right)
        if not ln.is_empty and ln.length > 0:
            hatch.append((ln, None, INK_FINE * 0.7))
    return [(left, "mtn_light", 0), (right, "mtn_dark", 0), (Polygon([A, L, R]).exterior, None, INK_MED),
            (LineString([A, F]), None, INK_FINE)] + hatch


def p_hill(s, rng):
    """A round dome seen from above, shaded and radially hatched on its south-east side."""
    dome = _blob(s / 2, 5, rng, 0.08, 40)
    shade = dome.intersection(affinity.translate(SPoint(0, 0).buffer(s / 2), s * 0.22, s * 0.22))
    top = affinity.translate(SPoint(0, 0).buffer(s * 0.16), -s * 0.08, -s * 0.08)
    hatch = []
    for i in range(int(rng.integers(8, 13))):
        a = rng.uniform(-0.35, 2.0)            # mostly the lower-right half
        r0, r1 = s * rng.uniform(0.18, 0.28), s * 0.48
        hatch.append((LineString([(r0 * np.cos(a), r0 * np.sin(a)), (r1 * np.cos(a), r1 * np.sin(a))]),
                      None, INK_FINE * 0.75))
    return [(dome, "upland_light", INK_FINE), (shade, "upland_dark", 0), (top, "linen", 0)] + hatch


def p_peak(s, rng):
    return [(Polygon([(0, -s / 2), (s / 2, s / 2), (-s / 2, s / 2)]), "linen", INK_MED)]


def p_city(s, rng):
    return [(SPoint(0, 0).buffer(s / 2), "linen", INK_MED), (SPoint(0, 0).buffer(s * 0.3), "ink_fill", 0)]


def p_town(s, rng):
    return [(SPoint(0, 0).buffer(s / 2), "linen", INK_MED * 1.2)]


def p_village(s, rng):
    return [(SPoint(0, 0).buffer(s / 2), "ink_fill", 0)]


def p_ruin_marker(s, rng):
    return [(box(-s / 2, -s / 2, s / 2, s / 2), "ink_fill", 0)]


def p_conifer(s, rng):
    pts = []
    for i in range(16):
        a = -np.pi / 2 + 2 * np.pi * i / 16
        r = s / 2 if i % 2 == 0 else s * 0.3
        pts.append((r * np.cos(a), r * np.sin(a)))
    return [(Polygon(pts), "foliage", INK_FINE)]


# ---- tavern, gaming and shop props (2026-11-15)
def p_card_table(s, rng):
    """Round card table: wood rim, felt top, a scatter of cards and a couple of chip stacks."""
    parts = [(SPoint(0, 0).buffer(s / 2), "wood", INK_MED), (SPoint(0, 0).buffer(s * 0.4), "felt", INK_FINE)]
    for _ in range(int(rng.integers(3, 6))):
        a, r = rng.uniform(0, 2 * np.pi), rng.uniform(0.05, 0.25) * s
        card = affinity.rotate(box(-s * 0.045, -s * 0.065, s * 0.045, s * 0.065), rng.uniform(0, 180))
        parts.append((affinity.translate(card, np.cos(a) * r, np.sin(a) * r), "linen", DETAIL))
    for _ in range(int(rng.integers(2, 4))):
        a, r = rng.uniform(0, 2 * np.pi), rng.uniform(0.15, 0.3) * s
        parts.append((SPoint(np.cos(a) * r, np.sin(a) * r).buffer(s * 0.035), "chip", DETAIL))
    return parts


def p_dice_table(s, rng):
    """Oblong dice table: a raised wood rail round a felt bed with a pass line and a pair of dice."""
    w, h = s / 2, s * 0.25
    rail = box(-w, -h, w, h)
    felt = box(-w + s * 0.06, -h + s * 0.06, w - s * 0.06, h - s * 0.06)
    line = box(-w + s * 0.14, -h + s * 0.13, w - s * 0.14, h - s * 0.13).exterior
    parts = [(rail, "wood", INK_MED), (felt, "felt", INK_FINE), (line, None, DETAIL)]
    for _ in range(2):
        x, y = rng.uniform(-0.25, 0.25) * s, rng.uniform(-0.06, 0.06) * s
        die = affinity.rotate(box(-s * 0.025, -s * 0.025, s * 0.025, s * 0.025), rng.uniform(0, 90))
        parts.append((affinity.translate(die, x, y), "linen", DETAIL))
    return parts


WHEEL_COLORS = ("cloth", "rug_trim", "felt", "linen")


def p_wheel(s, rng):
    """A wheel of chance seen from above: painted wedges in a dark rim, a metal hub and a pointer."""
    r = s * 0.45
    parts = [(SPoint(0, 0).buffer(s / 2), "wood_dark", INK_MED)]
    n = 12
    for i in range(n):
        a0, a1 = 2 * np.pi * i / n, 2 * np.pi * (i + 1) / n
        arc = [(np.cos(a) * r, np.sin(a) * r) for a in np.linspace(a0, a1, 6)]
        parts.append((Polygon([(0, 0)] + arc), WHEEL_COLORS[i % len(WHEEL_COLORS)], DETAIL))
    parts.append((SPoint(0, 0).buffer(s * 0.08), "metal", INK_FINE))
    parts.append((Polygon([(0, -s * 0.38), (-s * 0.05, -s * 0.52), (s * 0.05, -s * 0.52)]), "ink_fill", DETAIL))
    return parts


def p_counter(s, rng):
    """A long bar or shop counter `s` feet long, up to 2.5 ft deep, with grain, a front lip and a few mugs."""
    d = min(2.5, s * 0.25)
    top = box(-s / 2, -d / 2, s / 2, d / 2)
    parts = [(top, "wood_dark", INK_MED),
             (LineString([(-s / 2, d / 2 - d * 0.18), (s / 2, d / 2 - d * 0.18)]), None, INK_FINE * 0.7)]
    parts += _grain(-s / 2, -d / 2, s / 2, d / 2 - d * 0.18, rng, n=3)
    for x in np.sort(rng.uniform(-0.42, 0.42, size=int(rng.integers(2, 5)))) * s:
        parts.append((SPoint(x, -d * 0.1).buffer(d * 0.12), "metal", INK_FINE))
    return parts


def p_stool(s, rng):
    return [(SPoint(0, 0).buffer(s / 2), "wood_light", INK_FINE), (SPoint(0, 0).buffer(s * 0.3).exterior, None, DETAIL)]


GOODS_COLORS = ("cloth", "rug_trim", "felt", "linen", "chip", "metal")


def p_shelf(s, rng):
    """A shop shelf `s` feet long with a row of goods in mixed colours: boxes, bolts and jars."""
    d = s * 0.2
    parts = [(box(-s / 2, -d / 2, s / 2, d / 2), "wood", INK_MED)]
    k = int(np.clip(s / 0.9, 3, 14))
    order = list(rng.permutation(len(GOODS_COLORS)))
    slot = s / k
    for i in range(k):
        cx = -s / 2 + slot * (i + 0.5)
        key = GOODS_COLORS[order[i % len(order)]]
        if rng.random() < 0.4:
            g = SPoint(cx, 0).buffer(min(slot, d) * 0.32)
        else:
            g = box(cx - slot * 0.36, -d * 0.32, cx + slot * 0.36, d * 0.32)
        parts.append((g, key, DETAIL))
    return parts


def p_hearth(s, rng):
    """A stone hearth: a block of stone with a dark firebox and flames, joints drawn in."""
    w, h = s / 2, s * 0.3
    parts = [(box(-w, -h, w, h), "stone", INK_MED), (box(-w * 0.6, -h * 0.55, w * 0.6, h * 0.7), "ink_fill", INK_FINE)]
    parts.append((Polygon([(np.cos(a) * w * 0.45, h * 0.15 + np.sin(a) * h * 0.4)
                           for a in np.linspace(0, 2 * np.pi, 24, endpoint=False)]), "fire", 0))
    for x in np.linspace(-w, w, 5)[1:-1]:
        parts.append((LineString([(x, -h), (x, -h * 0.55)]), None, DETAIL))
    return parts


def p_clutter(s, rng):
    """A random handful of small things dropped within `s` feet: mugs, bottles, cards, coins, a spill."""
    r = s / 2
    parts = []
    def spot(margin):
        a, d = rng.uniform(0, 2 * np.pi), rng.uniform(0, 1) ** 0.5 * max(r - margin, 0)
        return np.cos(a) * d, np.sin(a) * d
    if rng.random() < 0.6:                                   # a spill under everything
        x, y = spot(r * 0.35)
        sp = affinity.rotate(affinity.scale(SPoint(x, y).buffer(r * 0.3), 1.4, 0.8), rng.uniform(0, 180))
        parts.append((sp.intersection(SPoint(0, 0).buffer(r)), "spill", 0))
    u = max(s, 0.3) / 4                                      # item scale
    for _ in range(int(rng.integers(4, 9))):
        kind = rng.choice(["mug", "bottle", "card", "coin"], p=[0.3, 0.25, 0.3, 0.15])
        if kind == "mug":
            x, y = spot(u * 0.2)
            parts += [(SPoint(x, y).buffer(u * 0.18), "metal", DETAIL), (SPoint(x, y).buffer(u * 0.09), "ink_fill", 0)]
        elif kind == "bottle":
            x, y = spot(u * 0.35)
            b = affinity.rotate(box(x - u * 0.3, y - u * 0.09, x + u * 0.3, y + u * 0.09), rng.uniform(0, 180), origin=(x, y))
            parts.append((b, "bottle", DETAIL))
        elif kind == "card":
            x, y = spot(u * 0.2)
            c = affinity.rotate(box(x - u * 0.12, y - u * 0.17, x + u * 0.12, y + u * 0.17), rng.uniform(0, 180), origin=(x, y))
            parts.append((c, "linen", DETAIL))
        else:
            x, y = spot(u * 0.1)
            parts.append((SPoint(x, y).buffer(u * 0.07), "chip", 0))
    return [(g, ck, iw) for g, ck, iw in parts if not g.is_empty and g.is_valid]


def p_sack(s, rng):
    """A lumpy sack, tied at the neck."""
    n = 18
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    rr = s / 2 * (0.82 + 0.18 * rng.uniform(-1, 1, n)) * (1 - 0.15 * np.cos(2 * a))
    body = Polygon(np.stack([np.cos(a) * rr * 0.75, np.sin(a) * rr], axis=1)).buffer(0)
    tie = LineString([(-s * 0.12, -s * 0.3), (s * 0.12, -s * 0.3)])
    fold = LineString([(-s * 0.1, -s * 0.1), (s * 0.05, s * 0.2)])
    return [(body, "sack", INK_FINE), (tie, None, DETAIL), (fold, None, DETAIL)]


def p_boards(s, rng):
    """A few loose planks, `s` feet long, laid side by side across a gap: near enough square, a little ragged at the ends."""
    n = int(rng.integers(3, 6))
    w = min(0.9, s * 0.12)
    parts = []
    y = -(n - 1) * w * 0.5
    keys = ["wood", "wood_light", "wood_dark"]
    for i in range(n):
        L = s * rng.uniform(0.93, 1.0)
        x0 = rng.uniform(-s / 2, s / 2 - L)
        bw = w * rng.uniform(0.88, 1.02)
        pl = box(x0, y - bw / 2, x0 + L, y + bw / 2)
        pl = affinity.rotate(pl, rng.uniform(-1.2, 1.2), origin=(x0 + L / 2, y))
        parts.append((pl, keys[int(rng.integers(0, 3))], INK_FINE))
        parts += _grain(x0 + L * 0.05, y - bw * 0.3, x0 + L * 0.95, y + bw * 0.3, rng, n=1, knots=False)
        for xn in (x0 + L * 0.06, x0 + L * 0.94):
            parts.append((SPoint(xn, y).buffer(w * 0.06), "ink_fill", 0))
        y += w * rng.uniform(0.97, 1.05)
    return parts


def p_palm(s, rng):
    """A palm seen from above: long thin fronds radiating from a dark crown, each with a midrib and a few
    leaflet strokes. Like a tree, its shading always sits south-east."""
    n = int(rng.integers(7, 11))
    parts = []
    base = rng.uniform(0, 2 * np.pi)
    for i in range(n):
        a = base + 2 * np.pi * i / n + rng.uniform(-0.25, 0.25)
        L = s / 2 * rng.uniform(0.75, 1.0)
        bend = rng.uniform(-0.25, 0.25)
        t = np.linspace(0, 1, 9)
        ang = a + bend * t ** 2
        cx, cy = np.cos(ang) * L * t, np.sin(ang) * L * t
        wdt = s * 0.07 * np.sin(np.pi * np.clip(t * 1.1, 0, 1)) + 1e-3
        nx, ny = -np.sin(ang), np.cos(ang)
        left = np.stack([cx + nx * wdt, cy + ny * wdt], 1)
        right = np.stack([cx - nx * wdt, cy - ny * wdt], 1)[::-1]
        frond = Polygon(np.vstack([left, right])).buffer(0)
        if frond.is_empty:
            continue
        parts.append((frond, "palm_dark" if i % 3 == 0 else "palm", INK_FINE * 0.7))
        parts.append((LineString(np.stack([cx, cy], 1)), None, DETAIL * 0.8))
        for k in (3, 5, 7):
            parts.append((LineString([(cx[k], cy[k]), (cx[k] + nx[k] * wdt[k] * 0.9 + np.cos(ang[k]) * wdt[k],
                                                        cy[k] + ny[k] * wdt[k] * 0.9 + np.sin(ang[k]) * wdt[k])]), None, DETAIL * 0.6))
    parts.append((SPoint(0, 0).buffer(s * 0.06), "palm_dark", INK_FINE))
    return parts


# ---- the mists region's military camp (2026-11-15): everything of the black wood
def p_tent(s, rng):
    """A conical tent from above: gores from the apex, toned by the light (dark south-east), seams, a pole
    cap and a door flap."""
    n = int(rng.integers(8, 11))
    r = s / 2
    a0 = rng.uniform(0, 2 * np.pi)
    parts = []
    for i in range(n):
        a1, a2 = a0 + 2 * np.pi * i / n, a0 + 2 * np.pi * (i + 1) / n
        arc = [(np.cos(a) * r, np.sin(a) * r) for a in np.linspace(a1, a2, 5)]
        parts.append((Polygon([(0, 0)] + arc), "facet:tent", 0))
    parts.append((SPoint(0, 0).buffer(r).exterior, None, INK_MED))
    for i in range(n):
        a = a0 + 2 * np.pi * i / n
        parts.append((LineString([(0, 0), (np.cos(a) * r, np.sin(a) * r)]), None, DETAIL))
    da = rng.uniform(0, 2 * np.pi)                                   # the door: a flap folded back
    flap = Polygon([(np.cos(da - 0.18) * r * 0.55, np.sin(da - 0.18) * r * 0.55), (np.cos(da) * r, np.sin(da) * r),
                    (np.cos(da + 0.25) * r * 0.85, np.sin(da + 0.25) * r * 0.85)])
    parts.append((flap, "blackwood_light", DETAIL))
    parts.append((SPoint(0, 0).buffer(s * 0.04), "blackwood", DETAIL))
    return parts


def p_stake(s, rng):
    """A sharpened black-wood stake seen from above, leaning: a narrow wedge pointing the way it leans."""
    lean = rng.uniform(0, 2 * np.pi)
    L = s / 2 * rng.uniform(0.75, 1.0)
    w = s * 0.12
    c, sn = np.cos(lean), np.sin(lean)
    base = (-c * L * 0.4, -sn * L * 0.4)
    tip = (c * L, sn * L)
    pts = [(base[0] - sn * w, base[1] + c * w), tip, (base[0] + sn * w, base[1] - c * w),
           (base[0] - c * w * 0.6, base[1] - sn * w * 0.6)]
    return [(Polygon(pts).buffer(0), "blackwood", DETAIL), (SPoint(*base).buffer(w * 0.9), "blackwood_light", DETAIL)]


def p_piling(s, rng):
    return [(SPoint(0, 0).buffer(s / 2), "blackwood", INK_FINE), (SPoint(0, 0).buffer(s * 0.3).exterior, None, DETAIL)]


def p_boat(s, rng):
    """A boat of the black wood, bow toward +x, with a lamp on the prow that burns the black wood."""
    L, B = s / 2, s * 0.17
    t = np.linspace(-1, 1, 21)
    half = B * np.sqrt(np.clip(1 - np.clip(t, 0, 1) ** 1.6, 0, 1)) * np.where(t < 0, 1 - 0.35 * t ** 4, 1)
    top = np.stack([t * L, half], 1)
    hull = Polygon(np.vstack([top, top[::-1] * [1, -1]])).buffer(0)
    inner = affinity.scale(hull, 0.86, 0.72, origin=(-L * 0.05, 0))
    parts = [(hull, "blackwood", INK_MED), (inner, "blackwood_light", INK_FINE * 0.7)]
    for x in np.linspace(-0.55, 0.35, 3) * L:
        parts.append((box(x - s * 0.02, -B * 0.7, x + s * 0.02, B * 0.7).intersection(inner), "blackwood", DETAIL))
    parts.append((LineString([(-L * 0.85, 0), (L * 0.7, 0)]), None, DETAIL))     # keel line seen through
    lx = L * 0.78                                                                 # the prow lamp
    parts.append((SPoint(lx, 0).buffer(B * 0.42), "metal", DETAIL))
    parts.append((SPoint(lx, 0).buffer(B * 0.28), "dark_flame", 0))
    return [(g, ck, iw) for g, ck, iw in parts if not g.is_empty]


def p_dark_fire(s, rng):
    """A fire of the black wood: a ring of stones, crossed logs, and a flame that burns dark."""
    r = s / 2
    parts = []
    k = int(rng.integers(7, 11))
    for i in range(k):
        a = 2 * np.pi * i / k + rng.uniform(-0.15, 0.15)
        parts.append((SPoint(np.cos(a) * r * 0.82, np.sin(a) * r * 0.82).buffer(r * rng.uniform(0.13, 0.18)), "stone", DETAIL))
    for _ in range(3):
        a = rng.uniform(0, np.pi)
        lg = affinity.rotate(box(-r * 0.6, -r * 0.08, r * 0.6, r * 0.08), np.degrees(a), origin=(0, 0))
        parts.append((lg, "blackwood", DETAIL))
    n = 14
    ang = np.linspace(0, 2 * np.pi, n, endpoint=False)
    rr = r * 0.45 * (1 + 0.35 * rng.uniform(-1, 1, n))
    flame = Polygon(np.stack([np.cos(ang) * rr, np.sin(ang) * rr], 1)).buffer(0)
    parts.append((flame.buffer(r * 0.08), "dark_flame_rim", 0))
    parts.append((flame, "dark_flame", 0))
    return parts


def p_logpile(s, rng):
    """A stack of black-wood logs, ends showing rings."""
    n = int(rng.integers(4, 7))
    d = s / n
    parts = []
    for i in range(n):
        y = -s / 2 + d * (i + 0.5)
        L = (s - d) * rng.uniform(0.8, 1.0)
        x0 = rng.uniform(-s / 2, s / 2 - d * 0.45 - L)
        parts.append((box(x0, y - d * 0.45, x0 + L, y + d * 0.45), "blackwood", DETAIL))
        parts.append((SPoint(x0 + L, y).buffer(d * 0.42), "blackwood_light", DETAIL))
        parts.append((SPoint(x0 + L, y).buffer(d * 0.2).exterior, None, DETAIL * 0.7))
    return parts


def p_torch(s, rng):
    """A torch on a black-wood post, burning the black wood: a dark flame with a cold rim."""
    n = 9
    ang = np.linspace(0, 2 * np.pi, n, endpoint=False)
    rr = s * 0.32 * (1 + 0.3 * rng.uniform(-1, 1, n))
    flame = Polygon(np.stack([np.cos(ang) * rr, np.sin(ang) * rr], 1)).buffer(0)
    return [(flame.buffer(s * 0.12), "dark_flame_rim", 0), (flame, "dark_flame", 0),
            (SPoint(0, 0).buffer(s * 0.14), "blackwood", DETAIL)]


def p_watchtower(s, rng):
    """A black-wood watchtower from above: a plank platform on four corner posts, a ladder hatch, and a
    brazier of the black wood burning dark in the middle."""
    h = s / 2
    deck = box(-h * 0.92, -h * 0.92, h * 0.92, h * 0.92)
    parts = [(deck, "blackwood_light", INK_MED)]
    for y in np.linspace(-h * 0.92, h * 0.92, 7)[1:-1]:
        parts.append((LineString([(-h * 0.92, y), (h * 0.92, y)]), None, DETAIL))
    for sx in (-1, 1):
        for sy in (-1, 1):
            parts.append((box(sx * h - s * 0.08, sy * h - s * 0.08, sx * h + s * 0.08, sy * h + s * 0.08)
                          .intersection(box(-h, -h, h, h)), "blackwood", INK_FINE))
    hatch = box(h * 0.35, h * 0.35, h * 0.8, h * 0.8)
    parts.append((hatch, "ink_fill", DETAIL))
    for x in np.linspace(h * 0.42, h * 0.73, 3):
        parts.append((LineString([(x, h * 0.38), (x, h * 0.77)]), None, DETAIL))
    parts.append((SPoint(0, 0).buffer(s * 0.13), "metal", DETAIL))
    parts.append((SPoint(0, 0).buffer(s * 0.08), "dark_flame", 0))
    return parts


MARKERS = {"peak", "city", "town", "village", "ruin_marker"}

PROPS = {"table": (p_table, 4.0), "round_table": (p_round_table, 4.0), "chair": (p_chair, 1.5),
         "bed": (p_bed, 6.0), "bunk": (p_bunk, 6.0), "crate": (p_crate, 2.5), "barrel": (p_barrel, 2.5),
         "chest": (p_chest, 3.0), "rubble": (p_rubble, 3.0), "pebbles": (p_pebbles, 1.2), "stalagmite": (p_stalagmite, 3.0),
         "boulder": (p_boulder, 4.0), "tree": (p_tree, 12.0), "bush": (p_bush, 4.0), "bridge": (p_bridge, 10.0),
         "brazier": (p_brazier, 2.0), "pillar": (p_pillar, 2.5), "statue": (p_statue, 5.0), "rug": (p_rug, 8.0),
         "banner": (p_banner, 4.0), "mountain": (p_mountain, 4.0), "hill": (p_hill, 3.0), "peak": (p_peak, 1.2),
         "city": (p_city, 1.6), "town": (p_town, 1.1), "village": (p_village, 0.7), "ruin_marker": (p_ruin_marker, 0.9),
         "conifer": (p_conifer, 1.5), "card_table": (p_card_table, 5.0), "dice_table": (p_dice_table, 6.0),
         "wheel": (p_wheel, 4.0), "counter": (p_counter, 10.0), "stool": (p_stool, 1.2), "shelf": (p_shelf, 6.0),
         "hearth": (p_hearth, 5.0), "clutter": (p_clutter, 3.0), "sack": (p_sack, 2.0), "boards": (p_boards, 8.0), "palm": (p_palm, 10.0),
         "tent": (p_tent, 10.0), "stake": (p_stake, 1.5), "piling": (p_piling, 1.0), "boat": (p_boat, 14.0),
         "dark_fire": (p_dark_fire, 4.0), "logpile": (p_logpile, 4.0),
         "torch": (p_torch, 1.2), "watchtower": (p_watchtower, 8.0)}

PropKind = Literal[tuple(PROPS)]  # type: ignore[valid-type]


def _color(ctx, key, colors=None):
    if colors and key in colors:                   # a step's own colours win over the palette
        val = colors[key]
        try:
            return resolve_color(ctx.style, val)
        except RecipeError:
            if isinstance(val, str) and val in COLORS:  # a prop part name (cloth, wood_dark...) works too
                return resolve_color(ctx.style, COLORS[val])
            raise
    try:
        return resolve_color(ctx.style, key)
    except RecipeError:
        return resolve_color(ctx.style, COLORS[key])


def shade_crescent(g):
    """Diagonal hatch lines in the south-east crescent of a solid part (light from the north-west),
    computed in map coordinates so a rotated prop is still shaded south-east. The crescent's depth
    follows the part's thickness, not its area; thin parts (rails, slivers) get none."""
    if g.is_empty or g.area <= 0:
        return None
    rr = g.minimum_rotated_rectangle
    cs = list(rr.exterior.coords)[:4]
    e1 = float(np.hypot(cs[1][0] - cs[0][0], cs[1][1] - cs[0][1]))
    e2 = float(np.hypot(cs[2][0] - cs[1][0], cs[2][1] - cs[1][1]))
    short, long_ = min(e1, e2), max(e1, e2)
    if long_ <= 0 or short / long_ < 0.25:
        return None
    k = min(0.2 * np.sqrt(g.area), 0.3 * short)
    cres = g.difference(affinity.translate(g, -k, -k))
    if cres.is_empty or cres.area < g.area * 0.03:
        return None
    gap = max(np.sqrt(g.area) * 0.09, 0.12)
    # hatch across the part's long axis (so strokes never run along its side), in a frame
    # rotated so the strokes are vertical
    dx, dy = (cs[1][0] - cs[0][0], cs[1][1] - cs[0][1]) if e1 >= e2 else (cs[2][0] - cs[1][0], cs[2][1] - cs[1][1])
    axis = np.degrees(np.arctan2(dy, dx))
    if long_ / max(short, 1e-9) < 1.3:
        axis = -45.0                          # near-square parts: the classic diagonal hatch
    origin = (0.0, 0.0)
    rc = affinity.rotate(cres, -axis, origin=origin)
    minx, miny, maxx, maxy = rc.bounds
    xs = np.arange(minx + gap / 2, maxx, gap)
    cands = [LineString([(x, miny - 0.01), (x, maxy + 0.01)]) for x in xs]
    if not cands:
        return None
    hits = shapely.intersection(np.array(cands, dtype=object), rc)
    lines = []
    for hit in hits:
        for piece in getattr(hit, "geoms", [hit]):
            if piece.geom_type == "LineString" and piece.length > gap * 0.4:
                lines.append(affinity.rotate(piece, axis, origin=origin))
    return shapely.MultiLineString(lines) if lines else None


_SE = np.array([0.6, 0.8])


def _facet_tone(base_rgba, g, at):
    """A bevel face's colour from the way it faces in map coordinates (light from the north-west):
    blended continuously toward black as it turns south-east and toward white as it turns
    north-west, so no face jumps tone at a threshold and a side face keeps the base colour."""
    c = g.centroid
    v = np.array([c.x - at[0], c.y - at[1]])
    n = np.linalg.norm(v)
    rgb = np.asarray(base_rgba[:3], float)
    if n > 1e-9:
        d = float(np.dot(v / n, _SE))
        rgb = rgb * (1 - FACET_SHADE[1] * d) if d > 0 else rgb + (1 - rgb) * FACET_SHADE[0] * -d
    return tuple(rgb) + (float(base_rgba[3]),)


def _merge_line_runs(placed):
    """Join consecutive uncoloured line parts of the same ink width into one geometry, so a prop's
    grain and detail lines cost one stroke each run instead of one per line (paint order kept)."""
    out = []
    for g, ck, iw in placed:
        if (not ck and iw and g.geom_type in ("LineString", "MultiLineString", "LinearRing")
                and out and not out[-1][1] and out[-1][2] == iw
                and out[-1][0].geom_type in ("LineString", "MultiLineString", "LinearRing")):
            prev = out[-1][0]
            pl = list(getattr(prev, "geoms", [prev])) + list(getattr(g, "geoms", [g]))
            out[-1] = (shapely.MultiLineString([LineString(x.coords) for x in pl]), None, iw)
        else:
            out.append((g, ck, iw))
    return out


def draw_prop(ctx, img, kind, at, size=None, rotate=0.0, seed=0, shadow=0.35, ink="ink", record=True, colors=None):
    fn, default = PROPS[kind]
    s = size or default
    if kind in MARKERS:
        shadow = 0.0
    if kind in ("tree", "palm"):
        rotate = 0.0          # its shading crescent must stay south-east (light from the north-west)
    rng = np.random.default_rng(seed)
    parts = fn(s, rng)
    placed = []
    for g, ck, iw in parts:
        if rotate:
            g = affinity.rotate(g, rotate, origin=(0, 0))
        placed.append((affinity.translate(g, at[0], at[1]), ck, iw))
    solid = [g for g, ck, _ in placed if ck and g.geom_type in ("Polygon", "MultiPolygon")]
    foot = shapely.unary_union(solid) if solid else Polygon()
    if shadow > 0 and not foot.is_empty:
        off = s * (0.1 if kind in ("tree", "bush", "palm") else 0.06) + 0.15
        sh = affinity.translate(foot, off, off * 1.1)
        p = rasterize_patch(ctx.frame, sh.buffer(s * 0.03))
        if p is not None:
            blurred = ndimage.gaussian_filter(np.pad(p.alpha, 6), max(ctx.frame.px(s * 0.04), 0.8))
            pad = Patch(blurred, p.y0 - 6, p.x0 - 6)
            if pad.y0 >= 0 and pad.x0 >= 0:
                ys, xs = pad.slices
                H, W = img.shape[:2]
                hh, ww = min(ys.stop, H) - ys.start, min(xs.stop, W) - xs.start
                pad.alpha = pad.alpha[:hh, :ww]
                composite_patch(img, pad, (0, 0, 0), shadow)
            else:
                composite_patch(img, p, (0, 0, 0), shadow)
    inkc = resolve_color(ctx.style, ink)[:3]
    placed = _merge_line_runs(placed)
    for g, ck, iw in placed:
        if ck and g.geom_type in ("Polygon", "MultiPolygon"):
            c = _facet_tone(_color(ctx, ck[6:], colors), g, at) if ck.startswith("facet:") else _color(ctx, ck, colors)
            composite_patch(img, rasterize_patch(ctx.frame, g), c[:3], float(c[3]))
            if iw and kind not in NO_AUTO_SHADE and kind not in MARKERS:   # outlined parts only
                hatch = shade_crescent(g)
                if hatch is not None:
                    composite_patch(img, stroke_geometry_alpha(ctx, hatch, INK_FINE * 0.5, patch=True), inkc, 0.8)
        if iw:
            composite_patch(img, stroke_geometry_alpha(ctx, g, iw, patch=True), inkc)
    ctx.collector.legend.setdefault(kind, kind.replace("_", " "))
    if record and not foot.is_empty:                  # legend icons are not on the map
        ctx.collector.footprints.append(foot)
        step = getattr(ctx, "step", None)
        ctx.collector.footprint_tags.append((getattr(step, "id", None), kind))
    return foot


class PropP(ParamModel):
    into: Ref = "canvas"
    kind: PropKind
    at: Point
    size: PosFt | None = None
    rotate: float = 0.0
    shadow: Unit = 0.35
    ink: Any = "ink"
    colors: dict[str, Any] = {}


@op("prop", params=PropP, inputs={"into": Image}, group="6 props")
def prop(ctx, p, into):
    """Place one prop at `at` (feet), `size` feet across its long side, rotated `rotate` degrees, with a soft cast shadow. Trees ignore `rotate`: their shading always sits south-east. `colors` ({part: colour}) repaints named parts for this step only, e.g. `{felt: "#8a2030", rug: cloth}` (part names: wood, wood_light, wood_dark, cloth, linen, metal, rug, rug_trim, felt, chip, fire, stone...)."""
    draw_prop(ctx, into.data, p.kind, p.at, p.size, p.rotate, ctx.seed, p.shadow, p.ink, colors=p.colors)


def poisson_disk(bounds, r, rng, k=20):
    """Bridson's Poisson-disk sampling in a rectangle (minx, miny, maxx, maxy)."""
    minx, miny, maxx, maxy = bounds
    w, h = maxx - minx, maxy - miny
    if w <= 0 or h <= 0:
        return []
    cell = r / np.sqrt(2)
    gw, gh = int(np.ceil(w / cell)), int(np.ceil(h / cell))
    grid = -np.ones((gh, gw), int)
    pts = []
    first = np.array([rng.uniform(0, w), rng.uniform(0, h)])
    pts.append(first)
    grid[int(first[1] / cell), int(first[0] / cell)] = 0
    active = [0]
    while active:
        idx = active[int(rng.integers(len(active)))]
        base = pts[idx]
        found = False
        for _ in range(k):
            a = rng.uniform(0, 2 * np.pi)
            d = rng.uniform(r, 2 * r)
            c = base + d * np.array([np.cos(a), np.sin(a)])
            if not (0 <= c[0] < w and 0 <= c[1] < h):
                continue
            gx, gy = int(c[0] / cell), int(c[1] / cell)
            ok = True
            for yy in range(max(gy - 2, 0), min(gy + 3, gh)):
                for xx in range(max(gx - 2, 0), min(gx + 3, gw)):
                    j = grid[yy, xx]
                    if j >= 0 and np.sum((pts[j] - c) ** 2) < r * r:
                        ok = False
                        break
                if not ok:
                    break
            if ok:
                pts.append(c)
                grid[gy, gx] = len(pts) - 1
                active.append(len(pts) - 1)
                found = True
                break
        if not found:
            active.remove(idx)
    return [(float(x + minx), float(y + miny)) for x, y in pts]


class ScatterP(ParamModel):
    into: Ref = "canvas"
    kind: PropKind
    mask: Ref | None = None
    region: list[Point] | None = None
    avoid: list[Ref] = []
    density: float = PField(0.2, gt=0, le=4)
    spacing: PosFt = 2.0
    size: PosFt | None = None
    size_jitter: Unit = 0.25
    rotate_jitter: float = PField(180.0, ge=0, le=360)
    shadow: Unit = 0.35
    sort_y: bool = False
    colors: dict[str, Any] = {}


@op("scatter", params=ScatterP, inputs={"into": Image, "mask": Mask, "avoid": Mask}, group="6 props")
def scatter(ctx, p, into, mask=None, avoid=None):
    """Scatter props by Poisson disk inside a mask and/or a region polygon: `density` props per grid square, at least `spacing` feet apart, avoiding the `avoid` masks. `sort_y: true` draws north to south so glyphs (mountains, trees) overlap correctly. `colors` repaints named parts of every prop, as for `prop`."""
    fr = ctx.frame
    rng = ctx.rng
    allowed = np.ones(fr.shape, bool) if mask is None else mask.data >= 0.5
    if p.region:
        from .masks import rasterize_geom
        allowed &= rasterize_geom(fr, Polygon(p.region)) >= 0.5
    for a in avoid or []:
        allowed &= a.data < 0.5
    if not allowed.any():
        pts = []
    else:
        ys, xs = np.nonzero(allowed)
        b = (xs.min() / fr.scale, ys.min() / fr.scale, (xs.max() + 1) / fr.scale, (ys.max() + 1) / fr.scale)
        cand = poisson_disk(b, p.spacing, rng)
        pts = []
        for x, y in cand:
            ix, iy = int(x * fr.scale), int(y * fr.scale)
            if 0 <= iy < fr.shape[0] and 0 <= ix < fr.shape[1] and allowed[iy, ix]:
                pts.append((x, y))
        area_sq = allowed.sum() / (fr.scale ** 2) / (fr.fps ** 2)
        target = int(round(p.density * area_sq))
        if len(pts) > target:
            keep = np.sort(rng.choice(len(pts), target, replace=False))
            pts = [pts[i] for i in keep]
    base = p.size or PROPS[p.kind][1]
    if p.sort_y:
        pts = sorted(pts, key=lambda q: (q[1], q[0]))
    for i, (x, y) in enumerate(pts):
        s = base * (1 + rng.uniform(-p.size_jitter, p.size_jitter))
        rot = rng.uniform(-p.rotate_jitter / 2, p.rotate_jitter / 2)
        draw_prop(ctx, into.data, p.kind, (x, y), s, rot, ctx.seed + 31 * i + 1, p.shadow, colors=p.colors)
    key = ctx.step.id if ctx.step and ctx.step.id else f"#{ctx.index}"
    ctx.collector.scatter_points[key] = [(round(x, 4), round(y, 4)) for x, y in pts]


def _names(step_id: str, wanted: str) -> bool:
    """A step id answers to its own name, and a macro body step (`call/2`) also to its call's."""
    return step_id == wanted or step_id.startswith(wanted + "/")


class FootprintsP(ParamModel):
    of: list[str] = PField(default_factory=list)
    kinds: list[PropKind] = PField(default_factory=list)   # type: ignore[valid-type]
    grow: float = PField(0.0, ge=0, le=50)


@op("footprints", params=FootprintsP, output=Mask, group="6 props")
def footprints(ctx, p):
    """Mask of the props drawn so far: all of them, or only those from the steps whose `id` is in `of` and/or of the given `kinds`, grown by `grow` feet. Feed it to `scatter` `avoid` (scatters that keep clear of each other), or blur it to pool mist, grime or snow around props."""
    if p.of:
        earlier = [st.id for st in ctx.recipe.steps[:ctx.index] if st.id]
        missing = [i for i in p.of if not any(_names(e, i) for e in earlier)]
        if missing:
            raise RecipeError(f"footprints: no earlier step has id {', '.join(missing)}")
    picked = [g for g, (sid, kind) in zip(ctx.collector.footprints, ctx.collector.footprint_tags)
              if (not p.of or (sid and any(_names(sid, i) for i in p.of))) and (not p.kinds or kind in p.kinds)]
    if not picked:
        return Mask(np.zeros(ctx.frame.shape, np.float32))
    g = shapely.unary_union(picked)
    if p.grow:
        g = g.buffer(p.grow)
    from .masks import rasterize_geom
    return Mask(rasterize_geom(ctx.frame, g))


class AlongP(ParamModel):
    into: Ref = "canvas"
    kind: PropKind
    src: Ref
    spacing: PosFt = 2.0
    start: float = PField(0.0, ge=0)
    offset: float = 0.0
    jitter: Unit = 0.0
    side_jitter: float = PField(0.0, ge=0)
    gaps: Unit = 0.0
    size: PosFt | None = None
    size_jitter: Unit = 0.15
    follow: bool = True
    rotate: float = 0.0
    rotate_jitter: float = PField(0.0, ge=0, le=180)
    shadow: Unit = 0.35
    colors: dict[str, Any] = {}


@op("along", params=AlongP, inputs={"into": Image, "src": Geometry}, group="6 props")
def along(ctx, p, into, src):
    """Props in a row along a line or a shape's outline: one every `spacing` feet from `start`, `offset` feet to the left of the line (negative: right), each moved up to `jitter` × spacing along it and `side_jitter` feet across, with a `gaps` chance of leaving one out. With `follow` (default) each prop turns with the line, plus `rotate` and up to `rotate_jitter` degrees. Palisades, stake lines, fence posts, pier pilings, boats moored along a pier."""
    from .paint import lines_of
    rng = ctx.rng
    base = p.size or PROPS[p.kind][1]
    i = 0
    for ln in lines_of(src.geom):
        if p.offset:
            ln = ln.offset_curve(p.offset)
            if ln.is_empty:
                continue
            if ln.geom_type == "MultiLineString":
                ln = max(ln.geoms, key=lambda q: q.length)
        L = ln.length
        if L <= 0:
            continue
        d = p.start
        while d <= L + 1e-9:
            skip = rng.random() < p.gaps
            dd = float(np.clip(d + rng.uniform(-1, 1) * p.jitter * p.spacing, 0, L))
            side = rng.uniform(-1, 1) * p.side_jitter
            s = base * (1 + rng.uniform(-p.size_jitter, p.size_jitter))
            rj = rng.uniform(-p.rotate_jitter, p.rotate_jitter)
            d += p.spacing
            if skip:
                continue
            a, b = ln.interpolate(max(dd - 0.05, 0)), ln.interpolate(min(dd + 0.05, L))
            ang = np.arctan2(b.y - a.y, b.x - a.x)
            q = ln.interpolate(dd)
            x, y = q.x - np.sin(ang) * side, q.y + np.cos(ang) * side
            rot = (np.degrees(ang) if p.follow else 0.0) + p.rotate + rj
            draw_prop(ctx, into.data, p.kind, (x, y), s, rot, ctx.seed + 31 * i + 1, p.shadow, colors=p.colors)
            i += 1
