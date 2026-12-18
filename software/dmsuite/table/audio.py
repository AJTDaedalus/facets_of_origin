"""Ambient audio (TASKS T5.5, DECISIONS P5-D3).

Tracks are files under the campaign's `audio/` folder. A scene has a playlist of them. Playback is one
state per campaign, kept by the server:

    {"scene", "playlist": [paths], "index", "order": [indices], "started", "paused", "loop", "shuffle"}

`started` is the server time at which the current track would have been at 0 s, and `paused` the position
in seconds while paused. Every browser plays from that, so a late joiner hears the same moment. Playing
copies the playlist into the state, so editing the playlist or deleting the scene leaves the music alone.
An empty dict means nothing is playing. Players get `public()`: an opaque hash for the track and no names.
"""
from __future__ import annotations

import hashlib
import os
import random
from pathlib import Path

SUFFIXES = {".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".oga": "audio/ogg", ".opus": "audio/ogg",
            ".wav": "audio/wav", ".m4a": "audio/mp4", ".aac": "audio/aac", ".flac": "audio/flac"}
MAX_TRACK = 50 * 1024 * 1024
MAX_PLAYLIST = 200

_hashes: dict[tuple, str] = {}


def mime(path: Path) -> str:
    return SUFFIXES.get(path.suffix.lower(), "application/octet-stream")


def resolve_track(folder: Path, rel) -> Path:
    """A track named relative to the campaign folder: under `audio/`, a known type, not hidden, not a link
    out, not too big."""
    root = Path(folder).resolve()
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel or "\0" in rel:
        raise FileNotFoundError(rel)
    parts = Path(rel).parts
    if not parts or parts[0] != "audio" or ".." in parts or any(p.startswith(".") for p in parts) \
            or Path(rel).suffix.lower() not in SUFFIXES:
        raise FileNotFoundError(rel)
    try:
        p = (root / rel).resolve()
        if not p.is_relative_to(root / "audio") or any(x.startswith(".") for x in p.relative_to(root).parts) \
                or not p.is_file() or p.stat().st_size > MAX_TRACK:
            raise FileNotFoundError(rel)
    except (OSError, ValueError):
        raise FileNotFoundError(rel) from None
    return p


def library(folder: Path, limit: int = 2000) -> list[str]:
    root = Path(folder).resolve()
    top = root / "audio"
    out: list[str] = []
    if not top.is_dir():
        return out
    for dirpath, dirs, files in os.walk(top):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            rel = (Path(dirpath) / name).relative_to(root).as_posix()
            try:
                resolve_track(root, rel)
            except FileNotFoundError:
                continue
            out.append(rel)
            if len(out) >= limit:
                return sorted(out)
    return sorted(out)


def track_hash(p: Path) -> str:
    """SHA-256 of the file, cached by path, size and modification time."""
    st = p.stat()
    key = (str(p), st.st_size, st.st_mtime_ns)
    h = _hashes.get(key)
    if h is None:
        d = hashlib.sha256()
        with p.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                d.update(chunk)
        h = d.hexdigest()
        if len(_hashes) > 5000:
            _hashes.clear()
        _hashes[key] = h
    return h


def hashes(folder: Path, paths) -> dict[str, str]:
    """{path: hash} for the paths that still resolve."""
    out = {}
    for rel in paths:
        try:
            out[rel] = track_hash(resolve_track(folder, rel))
        except (FileNotFoundError, OSError):
            continue
    return out


# --- playback --------------------------------------------------------------------------------------------
def play(state: dict, scene: int | None, playlist: list[str], index: int, now: float, loop: bool | None = None,
         shuffle: bool | None = None, rng=None) -> dict:
    if not playlist:
        raise ValueError("the playlist is empty")
    if not 0 <= index < len(playlist):
        raise ValueError(f"the playlist has {len(playlist)} tracks")
    loop = state.get("loop", False) if loop is None else bool(loop)
    shuffle = state.get("shuffle", False) if shuffle is None else bool(shuffle)
    order = list(range(len(playlist)))
    if shuffle:
        rest = [i for i in order if i != index]
        (rng or random).shuffle(rest)
        order = [index] + rest
    return {"scene": scene, "playlist": list(playlist), "index": index, "order": order, "started": float(now),
            "paused": None, "loop": loop, "shuffle": shuffle}


def pause(state: dict, now: float) -> dict:
    if not state or state.get("paused") is not None:
        return state
    return {**state, "paused": max(0.0, round(now - state["started"], 3))}


def resume(state: dict, now: float) -> dict:
    if not state or state.get("paused") is None:
        return state
    return {**state, "started": float(now) - state["paused"], "paused": None}


def _goto(state: dict, index: int, now: float) -> dict:
    """A paused player stays paused, at the start of the new track (review A6)."""
    paused = 0.0 if state.get("paused") is not None else None
    return {**state, "index": index, "started": float(now), "paused": paused}


def next_track(state: dict, now: float, rng=None) -> dict:
    if not state:
        return state
    order = state["order"]
    pos = order.index(state["index"]) + 1 if state["index"] in order else len(order)
    if pos < len(order):
        return _goto(state, order[pos], now)
    if not state.get("loop"):
        return {}
    if state.get("shuffle") and len(order) > 1:
        last, order = state["index"], list(order)
        (rng or random).shuffle(order)
        if order[0] == last:                      # never the track that just ended (review A7)
            order[0], order[-1] = order[-1], order[0]
        state = {**state, "order": order}
    return _goto(state, state["order"][0], now)


def previous_track(state: dict, now: float) -> dict:
    if not state:
        return state
    order = state["order"]
    pos = order.index(state["index"]) - 1 if state["index"] in order else 0
    return _goto(state, order[max(pos, 0)], now)


def settle(state: dict, length, now: float, rng=None, limit: int = 10000) -> dict:
    """Move the state on past every track that has ended by `now` (review A1), so the playlist advances
    with no browser watching. `length(path)` gives a track's seconds, None when no browser has reported it
    yet (then the state waits there), or 0 for a file that's gone (skipped). A list where every file is
    gone stops."""
    gone_in_a_row = 0
    for _ in range(limit):
        if not state or state.get("paused") is not None:
            return state
        d = length(state["playlist"][state["index"]])
        if d is None:
            return state
        end = state["started"] + d
        if d > 0 and now < end:
            return state
        gone_in_a_row = gone_in_a_row + 1 if d <= 0 else 0
        if gone_in_a_row > len(state["playlist"]):
            return {}
        state = next_track(state, end if d > 0 else now, rng)
    return state


def public(state: dict, hashes_by_path: dict[str, str]) -> dict:
    """What a player's browser needs: the track's hash, the start time, the pause position and loop."""
    if not state:
        return {"playing": False, "track": None, "started": None, "paused": None, "loop": False}
    path = state["playlist"][state["index"]]
    return {"playing": True, "track": hashes_by_path.get(path), "started": state["started"],
            "paused": state["paused"], "loop": bool(state.get("loop"))}
