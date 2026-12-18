"""Ambient audio (T5.5, DECISIONS P5-D3).

GMs list the `audio/` folder, set each scene's playlist and drive playback. Everyone reads the playback
state; players get only the playing track's hash, and may fetch only that track. Every change is an
`audio.changed` event: the GMs' view for the GMs, the public one for everyone else.

The server moves the playlist on by itself (review A1): browsers report a track's length when they load
it, and every read settles the state past the tracks that have ended, so the music goes on with no GM
browser open. A GM's report of a length wins; anyone else's counts only while none is known, so a
player can't cut a track short once it's known. The KV value `audio:{cid}` holds
`{"play": state, "loop", "shuffle", "durations": {hash: seconds}}`; loop and shuffle outlive a stop.
"""
import asyncio
import json
import random
import time
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from dmsuite.server.auth import current_user
from dmsuite.server.routes.campaigns import ANY, require_role
from dmsuite.storage.models import Campaign, KeyValue, Scene, User
from dmsuite.table import audio as A
from dmsuite.table.events import GM_ROLES, append, as_dict


class PlaylistBody(BaseModel):
    tracks: list[str] = Field(max_length=A.MAX_PLAYLIST)


class StateBody(BaseModel):
    model_config = {"extra": "forbid"}
    action: Literal["play", "pause", "resume", "next", "previous", "stop", "loop", "shuffle"]
    scene: int | None = None
    index: int = 0
    path: str | None = None                  # play this track of the scene's list, rather than an index (A17)
    loop: bool | None = None
    shuffle: bool | None = None
    value: bool | None = None
    if_index: int | None = None


class DurationBody(BaseModel):
    track: str = Field(min_length=64, max_length=64)
    seconds: float = Field(gt=0, le=6 * 3600)


MAX_DURATIONS = 2000


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/campaigns/{cid}")
    db = app.state.db

    def folder(cid: int) -> Path:
        with db.session() as s:
            c = s.get(Campaign, cid)
        if c is None:
            raise HTTPException(404, "no such campaign")
        return Path(c.folder).resolve()

    def key(cid: int) -> str:
        return f"audio:{cid}"

    def read_all(s, cid: int) -> dict:
        kv = s.get(KeyValue, key(cid))
        try:
            v = json.loads(kv.value) if kv and kv.value else {}
        except ValueError:
            v = {}
        v = v if isinstance(v, dict) else {}
        st = v.get("play")
        ok = isinstance(st, dict) and isinstance(st.get("playlist"), list) and isinstance(st.get("index"), int) \
            and 0 <= st["index"] < len(st["playlist"]) and isinstance(st.get("order"), list) \
            and isinstance(st.get("started"), (int, float))
        d = v.get("durations") if isinstance(v.get("durations"), dict) else {}
        return {"play": st if ok else {}, "loop": v.get("loop") is True, "shuffle": v.get("shuffle") is True,
                "durations": {k: x for k, x in d.items() if isinstance(x, (int, float)) and x > 0}}

    def write_all(s, cid: int, v: dict) -> None:
        kv = s.get(KeyValue, key(cid))
        if len(v["durations"]) > MAX_DURATIONS:
            v = {**v, "durations": dict(list(v["durations"].items())[-MAX_DURATIONS:])}
        text = json.dumps(v)
        if kv is None:
            s.add(KeyValue(key=key(cid), value=text))
        else:
            kv.value = text

    def current_path(st: dict) -> str | None:
        return st["playlist"][st["index"]] if st else None

    def gm_view(v: dict, st: dict, hs: dict) -> dict:
        """What GMs see: no playlist copy or order in the events (review A10)."""
        if not st:
            return {"loop": v["loop"], "shuffle": v["shuffle"]}
        path = current_path(st)
        return {"scene": st.get("scene"), "index": st["index"], "count": len(st["playlist"]), "path": path,
                "track": hs.get(path), "started": st["started"], "paused": st["paused"], "loop": st["loop"],
                "shuffle": st["shuffle"]}

    def player_view(st: dict, hs: dict) -> dict:
        return A.public(st, hs)

    def length_of(v: dict, hs: dict):
        return lambda path: (v["durations"].get(hs[path]) if hs.get(path) else 0)

    def hash_paths(f: Path, *lists) -> dict:
        """{path: hash or None}, read off the writer thread (review A4)."""
        paths = {p for lst in lists for p in (lst or [])}
        found = A.hashes(f, paths)
        return {p: found.get(p) for p in paths}

    def events(s, cid: int, actor, v: dict, st: dict, hs: dict) -> list:
        return [as_dict(append(s, cid, actor, "audio.changed", gm_view(v, st, hs), "gm")),
                as_dict(append(s, cid, actor, "audio.changed", player_view(st, hs), "players"))]

    async def emit(cid: int, evs) -> None:
        for ev in evs or []:
            await app.state.hub.broadcast(cid, ev)

    async def settled(cid: int, f: Path) -> tuple[dict, dict]:
        """The state with ended tracks stepped past, written back (with events) when it moved."""
        with db.session() as s:
            v = read_all(s, cid)
        hs = await asyncio.to_thread(hash_paths, f, v["play"].get("playlist") if v["play"] else [])
        rng = getattr(app.state, "audio_rng", None)
        if v["play"] == A.settle(v["play"], length_of(v, hs), time.time(), rng):
            return v, hs

        def step(s):
            w = read_all(s, cid)
            new = A.settle(w["play"], length_of(w, hs), time.time(), rng)
            if new == w["play"]:
                return w, None
            w = {**w, "play": new}
            write_all(s, cid, w)
            return w, events(s, cid, None, w, new, hs)
        v, evs = await db.write(step)
        await emit(cid, evs)
        return v, hs

    @r.get("/audio")
    async def library(cid: int, user: User = Depends(current_user)):
        """Paths and sizes; hashes are worked out when a track is played (review A4)."""
        require_role(app, user, cid, GM_ROLES)
        f = folder(cid)

        def scan():
            out = []
            for p in A.library(f):
                try:
                    out.append({"path": p, "size": (f / p).stat().st_size})
                except OSError:
                    continue
            return out
        return await asyncio.to_thread(scan)

    @r.get("/scenes/{sid}/playlist")
    def get_playlist(cid: int, sid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)
        with db.session() as s:
            sc = s.get(Scene, sid)
            if sc is None or sc.campaign_id != cid:
                raise HTTPException(404, "no such scene")
            return {"tracks": list(sc.playlist or [])}

    @r.put("/scenes/{sid}/playlist")
    async def set_playlist(cid: int, sid: int, body: PlaylistBody, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)
        f = folder(cid)
        for t in body.tracks:
            try:
                A.resolve_track(f, t)
            except FileNotFoundError:
                raise HTTPException(422, f"{t} isn't an audio file under audio/ (links out of the folder don't count)")

        def save(s):
            sc = s.get(Scene, sid)
            if sc is None or sc.campaign_id != cid:
                raise HTTPException(404, "no such scene")
            sc.playlist = list(body.tracks)
            return {"tracks": list(sc.playlist)}
        return await db.write(save)

    @r.get("/audio/state")
    async def get_state(cid: int, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        f = folder(cid)
        v, hs = await settled(cid, f)
        view = gm_view(v, v["play"], hs) if m.role in GM_ROLES else player_view(v["play"], hs)
        return {**view, "now": time.time()}

    @r.post("/audio/duration")
    async def duration(cid: int, body: DurationBody, user: User = Depends(current_user)):
        """A browser reports the playing track's length. A GM's report wins; anyone else's only while none
        is known."""
        m = require_role(app, user, cid, ANY)
        gm = m.role in GM_ROLES
        f = folder(cid)
        v, hs = await settled(cid, f)
        if not v["play"] or hs.get(current_path(v["play"])) != body.track:
            raise HTTPException(404, "that track isn't playing")

        def save(s):
            w = read_all(s, cid)
            if not gm and body.track in w["durations"]:
                return False
            w["durations"][body.track] = round(body.seconds, 3)
            write_all(s, cid, w)
            return True
        took = await db.write(save)
        await settled(cid, f)
        return {"recorded": took}

    @r.put("/audio/state")
    async def set_state(cid: int, body: StateBody, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)
        f = folder(cid)
        if body.action in ("loop", "shuffle") and body.value is None:
            raise HTTPException(422, f"say whether {body.action} is on or off (value)")        # review A9
        v, _ = await settled(cid, f)
        wanted = None
        if body.action == "play" and body.scene is not None:
            with db.session() as s:
                sc = s.get(Scene, body.scene)
                wanted = list(sc.playlist or []) if sc is not None and sc.campaign_id == cid else None
        hs = await asyncio.to_thread(hash_paths, f, v["play"].get("playlist") if v["play"] else [], wanted)
        rng = getattr(app.state, "audio_rng", None)

        def change(s):
            w = read_all(s, cid)
            st = A.settle(w["play"], length_of(w, hs), time.time(), rng)
            now = time.time()
            a = body.action
            if a == "play":
                if body.scene is None:
                    raise HTTPException(422, "say which scene's playlist to play")
                sc = s.get(Scene, body.scene)
                if sc is None or sc.campaign_id != cid:
                    raise HTTPException(404, "no such scene")
                pl = list(sc.playlist or [])
                index = body.index
                if body.path is not None:
                    if body.path not in pl:
                        raise HTTPException(422, "that track isn't in the scene's playlist")
                    index = pl.index(body.path)
                loop = w["loop"] if body.loop is None else body.loop
                shuffle = w["shuffle"] if body.shuffle is None else body.shuffle
                try:
                    new = A.play(st, sc.id, pl, index, now, loop, shuffle, rng)
                except ValueError as e:
                    raise HTTPException(422, str(e))
                w = {**w, "loop": loop, "shuffle": shuffle}
            elif a == "stop":
                new = {}
            elif a in ("loop", "shuffle"):
                w = {**w, a: bool(body.value)}
                if not st:
                    new = st
                elif a == "loop":
                    new = {**st, "loop": bool(body.value)}
                else:
                    order = list(range(len(st["playlist"])))
                    if body.value:
                        rest = [i for i in order if i != st["index"]]
                        (rng or random).shuffle(rest)
                        order = [st["index"]] + rest
                    new = {**st, "shuffle": bool(body.value), "order": order}
            else:
                if not st:
                    raise HTTPException(409, "nothing is playing")
                if body.if_index is not None and body.if_index != st["index"]:
                    new = st                              # someone already moved on
                elif a == "pause":
                    new = A.pause(st, now)
                elif a == "resume":
                    new = A.resume(st, now)
                elif a == "next":
                    new = A.next_track(st, now, rng)
                else:
                    new = A.previous_track(st, now)
            before = read_all(s, cid)
            w = {**w, "play": new}
            if w == before:                               # nothing changed: no events (review A10)
                return w, None
            write_all(s, cid, w)
            return w, events(s, cid, user.id, w, new, hs)
        w, evs = await db.write(change)
        await emit(cid, evs)
        return gm_view(w, w["play"], hs)

    @r.get("/audio/track/{h}")
    async def track(cid: int, h: str, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        f = folder(cid)
        v, hs = await settled(cid, f)
        rel = next((p for p, x in hs.items() if x == h and p == current_path(v["play"])), None)
        if rel is None and m.role in GM_ROLES:          # a GM may preview any track in the library
            found = await asyncio.to_thread(lambda: {x: p for p, x in A.hashes(f, A.library(f)).items()})
            rel = found.get(h)
        if rel is None:
            raise HTTPException(404, "no such track")
        p = A.resolve_track(f, rel)
        return FileResponse(p, media_type=A.mime(p), headers={"Cache-Control": "private, max-age=3600"})

    return r
