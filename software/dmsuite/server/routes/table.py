"""The table (TASKS T2.1-T2.3): assets, scenes and the scene each viewer is shown.

Players only ever receive the scene they're shown, projected for them (DESIGN D-S4), and only the images
that scene uses. GMs can look at any scene of their campaign.
"""
import asyncio
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from dmsuite.server.auth import current_user
from dmsuite.server.routes.campaigns import ANY, membership, require_role
from dmsuite.storage.models import Asset, Campaign, Membership, Scene, TableState, User
from dmsuite.table.events import append, as_dict
from dmsuite.table.scenes import (MAX_IMAGE_BYTES, MAX_UVTT_BYTES, AssetStore, SceneFileError, clean_image,
                                  map_library, read_dd2vtt, read_image_scene, resolve_source, scene_name)

GM = ("dm", "codm")
UVTT = (".dd2vtt", ".uvtt")
DECODE = asyncio.Semaphore(2)            # at most two images decoded at once (review S4)


class ImportBody(BaseModel):
    source: str = Field(max_length=300)
    name: str | None = Field(default=None, max_length=80)
    grid: int | None = None


class SceneEdit(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class Activate(BaseModel):
    scene: int | None
    user: int | None = None


def scene_for_gm(sc: Scene) -> dict:
    w = sc.walls or {}
    return {**scene_for_player(sc), "source": sc.source,
            "walls": {k: len(v) for k, v in w.items() if isinstance(v, list)}}


def scene_for_player(sc: Scene) -> dict:
    return {"id": sc.id, "name": sc.name, "asset": sc.asset, "width": sc.width, "height": sc.height,
            "grid": sc.grid, "cols": sc.cols, "rows": sc.rows}


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/campaigns/{cid}")
    db = app.state.db
    store = AssetStore(app.state.settings.data_dir / "assets")

    def folder(cid: int) -> Path:
        with db.session() as s:
            c = s.get(Campaign, cid)
        if c is None:
            raise HTTPException(404, "no such campaign")
        return Path(c.folder)

    def state(s, cid: int) -> TableState:
        st = s.get(TableState, cid)
        if st is None:
            st = TableState(campaign_id=cid, scene_id=None, overrides={}, initiative={})
            s.add(st)
            s.flush()
        return st

    def scene_of(s, cid: int, sid: int) -> Scene:
        sc = s.get(Scene, sid)
        if sc is None or sc.campaign_id != cid:
            raise HTTPException(404, "no such scene")
        return sc

    def shown_scene_id(s, cid: int, uid: int) -> int | None:
        st = s.get(TableState, cid)
        if st is None:
            return None
        return (st.overrides or {}).get(str(uid), st.scene_id)

    def remember_asset(s, cid: int, h: str, image) -> None:
        if s.scalar(select(Asset).where(Asset.campaign_id == cid, Asset.hash == h)) is None:
            s.add(Asset(campaign_id=cid, hash=h, mime=image.mime, width=image.width, height=image.height))

    async def emit(cid: int, events: list[tuple]) -> None:
        for ev in events:
            await app.state.hub.broadcast(cid, ev)

    # --- assets -----------------------------------------------------------------------------------------
    @r.get("/assets/{h}")
    def asset(cid: int, h: str, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        with db.session() as s:
            a = s.scalar(select(Asset).where(Asset.campaign_id == cid, Asset.hash == h))
            allowed = a is not None
            if allowed and m.role not in GM:
                sid = shown_scene_id(s, cid, user.id)
                sc = s.get(Scene, sid) if sid is not None else None
                allowed = sc is not None and sc.asset == h
        p = store.path(h) if allowed else None
        if p is None:
            raise HTTPException(404, "no such image")
        return FileResponse(p, media_type=a.mime, headers={"Cache-Control": "private, max-age=31536000, immutable"})

    @r.post("/assets")
    async def upload(cid: int, request: Request, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_IMAGE_BYTES:
                raise HTTPException(413, f"images are limited to {MAX_IMAGE_BYTES // (1024 * 1024)} MB")
        try:
            async with DECODE:
                image = await asyncio.to_thread(clean_image, bytes(body))
        except SceneFileError as e:
            raise HTTPException(422, str(e))
        h = await asyncio.to_thread(store.put, image)
        await db.write(lambda s: remember_asset(s, cid, h, image))
        return {"hash": h, "mime": image.mime, "width": image.width, "height": image.height}

    # --- scenes -------------------------------------------------------------------------------------
    @r.get("/map-library")
    def library(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        paths = map_library(folder(cid))
        with db.session() as s:
            imported = set(s.scalars(select(Scene.source).where(Scene.campaign_id == cid)))
        return [{"path": p, "imported": p in imported} for p in paths]

    @r.get("/scenes")
    def scenes(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        with db.session() as s:
            return [scene_for_gm(sc) for sc in s.scalars(select(Scene).where(Scene.campaign_id == cid).order_by(Scene.id))]

    @r.post("/scenes")
    async def import_scene(cid: int, body: ImportBody, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        try:
            p = resolve_source(folder(cid), body.source)
        except FileNotFoundError:
            raise HTTPException(404, "no such map file under maps/")
        suffix = p.suffix.lower()
        if suffix not in (".dd2vtt", ".uvtt", ".png", ".jpg", ".jpeg", ".webp"):
            raise HTTPException(422, "import a .dd2vtt, .uvtt, PNG, JPEG or WebP file")
        limit = MAX_UVTT_BYTES if suffix in UVTT else MAX_IMAGE_BYTES
        if p.stat().st_size > limit:
            raise HTTPException(422, "the file is too large")
        if suffix not in UVTT and body.grid is None:
            raise HTTPException(422, "an image needs its grid size in pixels")
        try:
            async with DECODE:
                data = await asyncio.to_thread(p.read_bytes)
                sf = await asyncio.to_thread(read_dd2vtt, data) if suffix in UVTT else \
                    await asyncio.to_thread(read_image_scene, data, body.grid)
        except SceneFileError as e:
            raise HTTPException(422, str(e))
        except OSError:
            raise HTTPException(404, "can't read that map file")
        h = await asyncio.to_thread(store.put, sf.image)
        name = (body.name or "").strip() or scene_name(body.source)

        def save(s):
            remember_asset(s, cid, h, sf.image)
            sc = Scene(campaign_id=cid, name=name, asset=h, width=sf.width, height=sf.height, grid=sf.grid,
                       cols=sf.cols, rows=sf.rows, source=body.source, walls=sf.walls, drawings=[], fog={})
            s.add(sc)
            s.flush()
            ev = as_dict(append(s, cid, user.id, "scene.imported", {"scene": sc.id, "name": name}, "gm"))
            return scene_for_gm(sc), ev
        out, ev = await db.write(save)
        await emit(cid, [ev])
        return out

    @r.patch("/scenes/{sid}")
    async def edit_scene(cid: int, sid: int, body: SceneEdit, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "a scene needs a name")

        def save(s):
            sc = scene_of(s, cid, sid)
            sc.name = name
            return scene_for_gm(sc)
        return await db.write(save)

    @r.delete("/scenes/{sid}")
    async def delete_scene(cid: int, sid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)

        def remove(s):
            sc = scene_of(s, cid, sid)
            st = state(s, cid)
            events = []
            if st.scene_id == sid:
                st.scene_id = None
                events.append(as_dict(append(s, cid, user.id, "scene.changed", {"scene": None}, "all")))
            moved = [u for u, v in (st.overrides or {}).items() if v == sid]
            if moved:
                st.overrides = {u: v for u, v in st.overrides.items() if v != sid}
                for u in moved:
                    events.append(as_dict(append(s, cid, user.id, "scene.changed",
                                                 {"scene": st.scene_id, "user": int(u)}, f"gm+{u}")))
            s.delete(sc)
            return events
        events = await db.write(remove)
        await emit(cid, events)
        return {"ok": True}

    # --- what each viewer is shown --------------------------------------------------------------------
    @r.post("/table/activate")
    async def activate(cid: int, body: Activate, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)

        def save(s):
            if body.scene is not None:
                scene_of(s, cid, body.scene)
            st = state(s, cid)
            if body.user is None:
                if body.scene is None and st.scene_id is None:
                    return None
                st.scene_id = body.scene
                # players with a scene of their own see no change; the log says so for them (review S12)
                kept = sorted(int(u) for u in (st.overrides or {}))
                return as_dict(append(s, cid, user.id, "scene.changed",
                                      {"scene": body.scene, "unchanged_for": kept}, "all"))
            m = membership(s, body.user, cid)
            if m is None:
                raise HTTPException(404, "no such member")
            ov = dict(st.overrides or {})
            if body.scene is None:
                ov.pop(str(body.user), None)
            else:
                ov[str(body.user)] = body.scene
            st.overrides = ov
            shown = ov.get(str(body.user), st.scene_id)
            return as_dict(append(s, cid, user.id, "scene.changed", {"scene": shown, "user": body.user},
                                  f"gm+{body.user}"))
        ev = await db.write(save)
        if ev:
            await emit(cid, [ev])
        return {"ok": True}

    @r.get("/table")
    def table(cid: int, scene: int | None = None, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        gm = m.role in GM
        with db.session() as s:
            st = s.get(TableState, cid)
            if gm:
                sid = scene if scene is not None else (st.scene_id if st else None)
                sc = scene_of(s, cid, sid) if sid is not None else None
                return {"scene": scene_for_gm(sc) if sc else None, "active": st.scene_id if st else None,
                        "overrides": dict(st.overrides or {}) if st else {}}
            sid = shown_scene_id(s, cid, user.id)
            sc = s.get(Scene, sid) if sid is not None else None
            return {"scene": scene_for_player(sc) if sc and sc.campaign_id == cid else None}

    return r
