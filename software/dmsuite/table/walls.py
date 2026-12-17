"""A scene's walls, doors, windows and lights (TASKS T3.1), in squares.

`Scene.walls` first held what `clean_walls()` kept from a `.dd2vtt`. `normalize()` turns that into

    {"segments": [{"id", "a": [x, y], "b": [x, y], "kind": "wall" | "door" | "window",
                   "closed", "locked", "secret"}],
     "lights": [{"id", "x", "y", "bright", "dim", "color"}],      # radii in feet
     "rev": str}

and leaves an already normalised value alone. `rev` changes on every edit, door toggles included, so
anything computed from the walls can be cached by it. Walls and closed doors block sight and movement,
open doors block neither, windows block movement only.
"""
import hashlib
import json
import math
import uuid

KINDS = ("wall", "door", "window")
FEET = 5                                  # feet per square


def _xy(p) -> list | None:
    if isinstance(p, dict):
        p = (p.get("x"), p.get("y"))
    if isinstance(p, (list, tuple)) and len(p) == 2 and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in p):
        return [p[0], p[1]]
    return None


def _color(c) -> str:
    if isinstance(c, str):
        h = c.lstrip("#").lower()
        if len(h) == 8 and all(ch in "0123456789abcdef" for ch in h):
            return "#" + h[2:]                # UVTT colours are AARRGGBB
        if len(h) == 6 and all(ch in "0123456789abcdef" for ch in h):
            return "#" + h
    return "#ffffff"


def segment(sid: int, a, b, kind: str = "wall", closed: bool = True, locked: bool = False,
            secret: bool = False) -> dict:
    return {"id": sid, "a": list(a), "b": list(b), "kind": kind, "closed": bool(closed),
            "locked": bool(locked), "secret": bool(secret)}


def light(lid: int, x, y, dim, bright=None, color="#ffffff") -> dict:
    dim = max(0, dim)
    bright = dim / 2 if bright is None else min(max(0, bright), dim)
    return {"id": lid, "x": x, "y": y, "dim": dim, "bright": bright, "color": _color(color)}


def normalize(raw) -> dict:
    if isinstance(raw, dict) and "segments" in raw and "rev" in raw:
        return raw
    raw = raw if isinstance(raw, dict) else {}
    segs, lights = [], []

    def add(a, b, **kw):
        if a is not None and b is not None and a != b:
            segs.append(segment(len(segs) + 1, a, b, **kw))
    for key in ("line_of_sight", "objects_line_of_sight"):
        for line in raw.get(key) if isinstance(raw.get(key), list) else []:
            pts = [_xy(p) for p in line] if isinstance(line, list) else []
            for a, b in zip(pts, pts[1:]):
                add(a, b)
    for p in raw.get("portals") if isinstance(raw.get("portals"), list) else []:
        bounds = p.get("bounds") if isinstance(p, dict) else None
        if isinstance(bounds, list) and len(bounds) >= 2:
            add(_xy(bounds[0]), _xy(bounds[-1]), kind="door", closed=p.get("closed") is not False)
    for l in raw.get("lights") if isinstance(raw.get("lights"), list) else []:
        pos = _xy(l.get("position")) if isinstance(l, dict) else None
        rng = l.get("range") if isinstance(l, dict) else None
        if pos and isinstance(rng, (int, float)) and not isinstance(rng, bool) and math.isfinite(rng) and rng > 0:
            lights.append(light(len(lights) + 1, pos[0], pos[1], rng * FEET, color=l.get("color")))
    # The same stored file always gives the same rev, so caches keyed by it survive a re-read.
    rev = hashlib.sha1(json.dumps(raw, sort_keys=True, default=str).encode()).hexdigest()
    return {"segments": segs, "lights": lights, "rev": rev}


def bump(w: dict) -> dict:
    return {**w, "rev": uuid.uuid4().hex}


def blocks(s: dict, what: str) -> bool:
    if s["kind"] == "door":
        return bool(s["closed"])
    if s["kind"] == "window":
        return what == "move"
    return True


def blocking(w: dict, what: str) -> list[tuple]:
    """Segments that block "sight" or "move", as ((x1, y1), (x2, y2)) pairs."""
    return [((float(s["a"][0]), float(s["a"][1])), (float(s["b"][0]), float(s["b"][1])))
            for s in (w or {}).get("segments", []) if blocks(s, what)]


def player_doors(w: dict) -> list[dict]:
    """Doors as players may know them: no secret doors, no other walls."""
    return [{k: s[k] for k in ("id", "a", "b", "closed", "locked")}
            for s in (w or {}).get("segments", []) if s["kind"] == "door" and not s["secret"]]
