"""Outputs (T24): PNG, Universal VTT (.dd2vtt) and meta.json."""
from __future__ import annotations

import base64
import hashlib
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image as PImage

from .engine import Engine
from .recipe import RecipeError, load_recipe


def to_pil(canvas: np.ndarray, out_size) -> PImage.Image:
    if min(out_size) < 1:
        raise RecipeError(f"the map renders to {out_size[0]}×{out_size[1]} px: make it bigger or raise px_per_square")
    a = canvas[..., 3:4]
    rgb = np.divide(canvas[..., :3], a, out=np.ones_like(canvas[..., :3]), where=a > 1e-6)
    # flatten onto white where not opaque
    rgb = rgb * a + (1 - a)
    img = PImage.fromarray((np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8), "RGB")
    if img.size != tuple(out_size):
        img = img.resize(tuple(out_size), PImage.LANCZOS)
    return img


def image_hash(png_path) -> str:
    arr = np.asarray(PImage.open(png_path).convert("RGB"))
    return hashlib.sha256(arr.tobytes() + str(arr.shape).encode()).hexdigest()


def _pt(x, y, fps):
    return {"x": round(float(x) / fps, 4), "y": round(float(y) / fps, 4)}


def uvtt(frame, collector, png_bytes: bytes) -> dict:
    fps = frame.fps
    los = []
    for ln in collector.los:
        cs = list(ln.coords)
        if len(cs) >= 2:
            los.append([_pt(x, y, fps) for x, y in cs])
    portals = []
    for p in collector.portals:
        if p.get("secret"):
            continue                              # stays a wall in the VTT (see secret_door)
        portals.append({"position": _pt(*p["position"], fps),
                        "bounds": [_pt(*b, fps) for b in p["bounds"]],
                        "rotation": p["rotation"], "closed": p["closed"], "freestanding": p["freestanding"]})
    lights = []
    for l in collector.lights:
        lights.append({"position": _pt(*l["position"], fps), "range": round(l["range"] / fps, 4),
                       "intensity": l["intensity"], "color": "ff" + l["color"].lstrip("#"),
                       "shadows": l["shadows"]})
    return {
        "format": 0.3,
        "resolution": {"map_origin": {"x": 0, "y": 0},
                       "map_size": {"x": round(frame.width_ft / fps, 4), "y": round(frame.height_ft / fps, 4)},
                       "pixels_per_grid": frame.pps},
        "line_of_sight": los,
        "objects_line_of_sight": [],
        "portals": portals,
        "environment": {"baked_lighting": True, "ambient_light": "ffffffff"},
        "lights": lights,
        "image": base64.b64encode(png_bytes).decode("ascii"),
    }


def uvtt_problems(d) -> list[str]:
    """What the public Foundry 'Universal Battlemap Importer' (moo-man/FVTT-DD-Import, ddimport.js) needs,
    as checked 2026-11-13: the arrays present, no empty polylines, two-point portal bounds, ARGB light
    colours and a bare base64 PNG the size of the grid. An empty list means it should import."""
    import re
    out = []
    if not isinstance(d, dict):
        return ["not a JSON object"]
    res = d.get("resolution") if isinstance(d.get("resolution"), dict) else {}
    for k in ("map_origin", "map_size"):
        if not isinstance(res.get(k), dict) or not {"x", "y"} <= set(res[k]):
            out.append(f"resolution.{k} needs x and y")
    for k in ("line_of_sight", "portals", "lights"):
        if not isinstance(d.get(k), list):
            out.append(f"{k} must be a list")
    for i, line in enumerate(d.get("line_of_sight") or []):
        if not isinstance(line, list) or len(line) < 2:
            out.append(f"line_of_sight[{i}] has fewer than two points")
    for i, p in enumerate(d.get("portals") or []):
        if not isinstance(p, dict) or not isinstance(p.get("bounds"), list) or len(p["bounds"]) != 2 \
                or not isinstance(p.get("closed"), bool) or not isinstance(p.get("position"), dict):
            out.append(f"portals[{i}] needs a position, two bounds and closed")
    for i, l in enumerate(d.get("lights") or []):
        if not isinstance(l, dict) or not isinstance(l.get("color"), str) \
                or not re.fullmatch(r"ff[0-9a-f]{6}", l["color"]):
            out.append(f"lights[{i}].color must be ARGB hex starting ff")
    img = d.get("image")
    if not isinstance(img, str) or img.startswith("data:"):
        out.append("image must be bare base64")
        return out
    try:
        raw = base64.b64decode(img, validate=True)
        w, h = PImage.open(io.BytesIO(raw)).size
    except Exception:
        return out + ["image isn't a readable picture"]
    if raw[:4] != b"\x89PNG":
        out.append("image must be a PNG")
    ppg = res.get("pixels_per_grid")
    size = res.get("map_size") or {}
    try:
        if (w, h) != (round(size["x"] * ppg), round(size["y"] * ppg)):
            out.append(f"image is {w}x{h} px but the grid says {size['x'] * ppg:g}x{size['y'] * ppg:g}")
    except (KeyError, TypeError):
        out.append("resolution.pixels_per_grid must be a number")
    return out


def _geom_info(g) -> dict:
    minx, miny, maxx, maxy = g.bounds if not g.is_empty else (0, 0, 0, 0)
    return {"type": g.geom_type, "bounds": [round(v, 4) for v in (minx, miny, maxx, maxy)],
            "w": round(maxx - minx, 4), "h": round(maxy - miny, 4), "area": round(g.area, 4),
            "length": round(g.length, 4)}


def meta(recipe, frame, collector) -> dict:
    geoms = {k: _geom_info(g) for k, g in collector.geometry.items()}
    measures = {}
    for name, declared in recipe.measure.items():
        if name not in collector.geometry:
            raise RecipeError(f"measure: no geometry named '{name}' (name the step's `out`)")
        info = geoms[name]
        measures[name] = {"declared": declared, "actual": {k: info[k] for k in ("w", "h", "area", "length")}}
    for a in recipe.fog_areas:
        if a not in collector.geometry:
            raise RecipeError(f"fog_areas: no geometry named '{a}'")
    return {
        "fog_areas": list(recipe.fog_areas),
        "title": recipe.map.title, "width_ft": recipe.map.width_ft, "height_ft": recipe.map.height_ft,
        "feet_per_square": recipe.map.feet_per_square, "px_per_square": frame.pps, "seed": recipe.map.seed,
        "draft": frame.draft, "measures": measures, "geometry": geoms,
        "walls": {k: {"floor": _geom_info(v["floor"]) if v.get("floor") is not None else None,
                      "line": _geom_info(v["line"]) if v.get("line") is not None else None,
                      "thickness": v["thickness"]} for k, v in collector.walls.items()},
        "portals": collector.portals, "lights": collector.lights, "legend": sorted(collector.legend),
        "los_segments": len(collector.los), "los_length_ft": round(sum(l.length for l in collector.los), 3),
    }


def stem_of(path: Path) -> str:
    name = path.name
    for suf in (".map.yaml", ".map.yml", ".yaml", ".yml"):
        if name.endswith(suf):
            return name[: -len(suf)]
    return path.stem


def render_recipe(path, out_dir=None, draft: bool = False, only_png: bool = False) -> dict:
    path = Path(path)
    recipe = load_recipe(path)
    eng = Engine(recipe, draft=draft)
    store = eng.run()
    if "canvas" not in store:
        raise RecipeError("the recipe never made a layer named 'canvas' (start with {op: canvas, out: canvas})")
    out = Path(out_dir) if out_dir else path.parent / "mapgen"
    out.mkdir(parents=True, exist_ok=True)
    stem = stem_of(path)
    img = to_pil(store.get("canvas").data, eng.frame.out_size)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False)
    png = out / f"{stem}.png"
    png.write_bytes(buf.getvalue())
    result = {"png": str(png)}
    if only_png:
        return result
    m = meta(recipe, eng.frame, eng.collector)
    (out / f"{stem}.meta.json").write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8", newline="\n")
    (out / f"{stem}.dd2vtt").write_text(json.dumps(uvtt(eng.frame, eng.collector, buf.getvalue())), encoding="utf-8", newline="\n")
    result["meta"] = str(out / f"{stem}.meta.json")
    result["dd2vtt"] = str(out / f"{stem}.dd2vtt")
    result["collector"] = eng.collector
    return result
