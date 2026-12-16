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
        fmt = im.format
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
    except (ValueError, UnicodeDecodeError):
        raise SceneFileError("not a Universal VTT file (it isn't JSON)") from None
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
    walls = {}
    for key in ("line_of_sight", "objects_line_of_sight", "portals", "lights"):
        v = d.get(key)
        walls[key] = v if isinstance(v, list) and len(v) <= MAX_WALL_ITEMS else []
    return SceneFile(image, grid, cols, rows, walls)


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
                if not p.resolve().is_relative_to(root):
                    continue
            except OSError:
                continue
            out.append(p.relative_to(root).as_posix())
            if len(out) >= limit:
                return sorted(out)
    return sorted(out)


def resolve_source(folder: Path, rel: str) -> Path:
    """A map file named relative to the campaign folder; it must sit under `maps/`, outside hidden folders."""
    root = Path(folder).resolve()
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel:
        raise FileNotFoundError(rel)
    parts = Path(rel).parts
    if not parts or parts[0] != "maps" or any(p.startswith(".") for p in parts):
        raise FileNotFoundError(rel)
    p = (root / rel).resolve()
    if not p.is_relative_to(root / "maps") or not p.is_file():
        raise FileNotFoundError(rel)
    return p


def scene_name(rel: str) -> str:
    name = Path(rel).name
    for suf in MAP_SUFFIXES:
        if name.lower().endswith(suf):
            return name[: -len(suf)][:80] or "map"
    return name[:80]
