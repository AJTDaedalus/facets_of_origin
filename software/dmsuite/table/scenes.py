"""Map files and images for the table (TASKS T2.1, T2.2).

Images are decoded and re-encoded with Pillow before they're stored, so what's served is always a plain
PNG or JPEG of a bounded size, whatever was uploaded. They're stored by the SHA-256 of the re-encoded bytes
under `<data>/assets/` (DECISIONS P2-D5).
"""
import base64
import binascii
import hashlib
import io
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, UnidentifiedImageError

MAX_SIDE = 8192
MAX_PIXELS = 36_000_000            # about 6000 x 6000; a 140 x 100 ft map at 140 px a square is 11 Mpx
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_UVTT_BYTES = 60 * 1024 * 1024
MAX_WALL_ITEMS = 20000
HASH = re.compile(r"^[0-9a-f]{64}$")
MAP_SUFFIXES = (".dd2vtt", ".uvtt", ".png", ".jpg", ".jpeg", ".webp")


class SceneFileError(ValueError):
    pass


@dataclass
class StoredImage:
    data: bytes
    mime: str
    width: int
    height: int

    @property
    def hash(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


def clean_image(data: bytes) -> StoredImage:
    """Decode an image and re-encode it: JPEG stays JPEG, everything else becomes PNG."""
    if len(data) > MAX_IMAGE_BYTES:
        raise SceneFileError(f"images are limited to {MAX_IMAGE_BYTES // (1024 * 1024)} MB")
    try:
        im = Image.open(io.BytesIO(data))
        if im.format not in ("PNG", "JPEG", "WEBP"):
            raise SceneFileError("images must be PNG, JPEG or WebP")
        w, h = im.size
        if w < 1 or h < 1 or max(w, h) > MAX_SIDE:
            raise SceneFileError(f"images are limited to {MAX_SIDE} px a side")
        if w * h > MAX_PIXELS:
            raise SceneFileError(f"images are limited to {MAX_PIXELS // 1_000_000} million pixels")
        fmt = im.format
        im.seek(0)
        im.load()
    except SceneFileError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as e:
        raise SceneFileError(f"not a readable image ({type(e).__name__})") from None
    out = io.BytesIO()
    if fmt == "JPEG":
        im.convert("RGB").save(out, "JPEG", quality=90)
        mime = "image/jpeg"
    else:
        if im.mode.startswith("I") or im.mode == "F":       # 16- and 32-bit greys: scale, don't clip (review S3)
            import numpy as np
            arr = np.asarray(im, dtype=np.float64)
            top = 65535.0 if im.mode.startswith("I;16") or arr.max() > 255 else 255.0
            im = Image.fromarray(np.clip(arr / top * 255.0 + 0.5, 0, 255).astype("uint8"), "L")
        im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info else "RGB")
        im.save(out, "PNG", compress_level=3)
        mime = "image/png"
    return StoredImage(out.getvalue(), mime, w, h)


@dataclass
class SceneFile:
    image: StoredImage
    grid: int
    cols: float
    rows: float
    walls: dict = field(default_factory=dict)

    @property
    def width(self) -> int:
        return self.image.width

    @property
    def height(self) -> int:
        return self.image.height


def _number(v, lo, hi, what) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise SceneFileError(f"{what} must be a number from {lo} to {hi}")
    return v


def check_grid(grid) -> int:
    if isinstance(grid, bool) or not isinstance(grid, int) or not 8 <= grid <= 1024:
        raise SceneFileError("the grid must be a whole number of pixels from 8 to 1024")
    return grid


def read_dd2vtt(data: bytes) -> SceneFile:
    """A Universal VTT file (.dd2vtt or .uvtt), with its embedded image."""
    if len(data) > MAX_UVTT_BYTES:
        raise SceneFileError("the file is too large")
    try:
        d = json.loads(data)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise SceneFileError("not a Universal VTT file (it isn't readable JSON)") from None
    if not isinstance(d, dict) or not isinstance(d.get("resolution"), dict):
        raise SceneFileError("not a Universal VTT file (no resolution)")
    res = d["resolution"]
    size = res.get("map_size") if isinstance(res.get("map_size"), dict) else {}
    cols = _number(size.get("x"), 0.1, 1000, "map_size.x")
    rows = _number(size.get("y"), 0.1, 1000, "map_size.y")
    grid = check_grid(res.get("pixels_per_grid"))
    raw = d.get("image")
    if not isinstance(raw, str):
        raise SceneFileError("the file has no image")
    try:
        img = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise SceneFileError("the file's image isn't valid base64") from None
    image = clean_image(img)
    for got, want, axis in ((image.width, cols * grid, "width"), (image.height, rows * grid, "height")):
        if abs(got - want) > max(2, want * 0.01):
            raise SceneFileError(f"the image {axis} ({got} px) doesn't match the grid ({want:g} px)")
    return SceneFile(image, grid, cols, rows, clean_walls(d))


def _pt(v):
    if isinstance(v, dict):
        x, y = v.get("x"), v.get("y")
        if all(isinstance(n, (int, float)) and not isinstance(n, bool) and abs(n) < 1e6 for n in (x, y)):
            return {"x": x, "y": y}
    return None


def _line(v):
    if not isinstance(v, list) or len(v) > 10000:
        return None
    pts = [p for p in map(_pt, v) if p is not None]
    return pts if len(pts) >= 2 else None


def clean_walls(d: dict) -> dict:
    """Only the fields Phase 3 reads, as plain numbers, with a cap on the total (review S9)."""
    budget = [200_000]

    def take(n: int) -> bool:
        budget[0] -= n
        return budget[0] >= 0
    out = {"line_of_sight": [], "objects_line_of_sight": [], "portals": [], "lights": []}
    for key in ("line_of_sight", "objects_line_of_sight"):
        for v in (d.get(key) if isinstance(d.get(key), list) else [])[:MAX_WALL_ITEMS]:
            ln = _line(v)
            if ln and take(len(ln)):
                out[key].append(ln)
    for p in (d.get("portals") if isinstance(d.get("portals"), list) else [])[:MAX_WALL_ITEMS]:
        if not isinstance(p, dict) or _pt(p.get("position")) is None or _line(p.get("bounds")) is None:
            continue
        rot = p.get("rotation")
        if take(3):
            out["portals"].append({"position": _pt(p["position"]), "bounds": _line(p["bounds"]),
                                   "rotation": rot if isinstance(rot, (int, float)) and not isinstance(rot, bool) else 0,
                                   "closed": p.get("closed") is not False, "freestanding": p.get("freestanding") is True})
    for l in (d.get("lights") if isinstance(d.get("lights"), list) else [])[:MAX_WALL_ITEMS]:
        if not isinstance(l, dict) or _pt(l.get("position")) is None:
            continue
        num = lambda k, dflt: l.get(k) if isinstance(l.get(k), (int, float)) and not isinstance(l.get(k), bool) else dflt
        color = l.get("color") if isinstance(l.get("color"), str) and len(l.get("color")) <= 9 else "ffffffff"
        if take(1):
            out["lights"].append({"position": _pt(l["position"]), "range": num("range", 0),
                                  "intensity": num("intensity", 1), "color": color, "shadows": l.get("shadows") is True})
    return out


def export_uvtt(image: bytes, grid: int, walls: dict) -> dict:
    """A scene as Universal VTT (T5.3, DECISIONS P5-D2): its image as PNG, walls, doors as they stand, and
    lights. The format has no windows, secret doors or locks, so windows and secret doors are written as
    walls (as mapgen does) and a lock isn't kept. A light has one range in UVTT, so it's written from the dim
    radius and reads back with bright at half of it, as every imported light has (review M6). The map size
    comes from the image and the grid, so the two always agree (review M7)."""
    import math
    from dmsuite.table import walls as W
    im = Image.open(io.BytesIO(image))
    if im.format != "PNG":
        buf = io.BytesIO()
        alpha = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info       # review M8
        im.convert("RGBA" if alpha else "RGB").save(buf, "PNG", compress_level=3)
        image = buf.getvalue()
    w, h = im.size
    pt = lambda p: {"x": round(float(p[0]), 4), "y": round(float(p[1]), 4)}
    w_ = W.normalize(walls or {})
    los, portals, lights = [], [], []
    for sg in w_["segments"]:
        if sg["kind"] == "door" and not sg.get("secret"):
            a, b = sg["a"], sg["b"]
            portals.append({"position": pt(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)), "bounds": [pt(a), pt(b)],
                            "rotation": round(math.atan2(b[1] - a[1], b[0] - a[0]), 6),
                            "closed": bool(sg["closed"]), "freestanding": False})
        else:
            los.append([pt(sg["a"]), pt(sg["b"])])
    for l in w_["lights"]:
        lights.append({"position": pt((l["x"], l["y"])), "range": round(l["dim"] / W.FEET, 4), "intensity": 1,
                       "color": "ff" + W._color(l.get("color")).lstrip("#"), "shadows": True})
    return {"format": 0.3,
            "resolution": {"map_origin": {"x": 0, "y": 0}, "map_size": {"x": round(w / grid, 4), "y": round(h / grid, 4)},
                           "pixels_per_grid": grid},
            "line_of_sight": los, "objects_line_of_sight": [], "portals": portals,
            "environment": {"baked_lighting": True, "ambient_light": "ffffffff"},
            "lights": lights, "image": base64.b64encode(image).decode("ascii")}


def read_image_scene(data: bytes, grid) -> SceneFile:
    grid = check_grid(grid)
    image = clean_image(data)
    return SceneFile(image, grid, round(image.width / grid, 4), round(image.height / grid, 4))


class AssetStore:
    def __init__(self, root: Path):
        self.root = Path(root)

    def path(self, h: str) -> Path | None:
        if not HASH.match(h or ""):
            return None
        p = self.root / h
        return p if p.is_file() else None

    def put(self, image: StoredImage) -> str:
        h = image.hash
        p = self.root / h
        if not p.exists():
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = self.root / f".{h}.{os.getpid()}.tmp"
            tmp.write_bytes(image.data)
            os.replace(tmp, p)
        return h


def map_library(folder: Path, limit: int = 2000) -> list[str]:
    """Importable map files under the campaign's `maps/` folder, as paths relative to the campaign folder.
    Hidden files and folders, and links out of the folder, are skipped."""
    root = Path(folder).resolve()
    maps = root / "maps"
    out = []
    if not maps.is_dir():
        return out
    for dirpath, dirs, files in os.walk(maps):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            if name.startswith(".") or not name.lower().endswith(MAP_SUFFIXES):
                continue
            p = Path(dirpath) / name
            try:
                real = p.resolve()
                if not real.is_relative_to(maps.resolve()) or \
                        any(x.startswith(".") for x in real.relative_to(root).parts):
                    continue
            except (OSError, ValueError):
                continue
            out.append(p.relative_to(root).as_posix())
            if len(out) >= limit:
                return sorted(out)
    return sorted(out)


def resolve_source(folder: Path, rel: str) -> Path:
    """A map file named relative to the campaign folder; it must sit under `maps/`, outside hidden folders."""
    root = Path(folder).resolve()
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel or "\0" in rel:
        raise FileNotFoundError(rel)
    parts = Path(rel).parts
    if not parts or parts[0] != "maps" or any(p.startswith(".") for p in parts):
        raise FileNotFoundError(rel)
    try:
        p = (root / rel).resolve()
        inside = p.relative_to(root)
        if not p.is_relative_to(root / "maps") or any(x.startswith(".") for x in inside.parts) or not p.is_file():
            raise FileNotFoundError(rel)
    except (OSError, ValueError):
        raise FileNotFoundError(rel) from None
    return p


def scene_name(rel: str) -> str:
    name = Path(rel).name
    for suf in MAP_SUFFIXES:
        if name.lower().endswith(suf):
            return name[: -len(suf)][:80] or "map"
    return name[:80]
