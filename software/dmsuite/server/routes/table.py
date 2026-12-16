"""The table (TASKS T2.1-T2.7): assets, scenes, the scene each viewer is shown, tokens and drawings.

Players only ever receive the scene they're shown, projected for them (DESIGN D-S4), and only the images
that scene uses. GMs can look at any scene of their campaign.
"""
import asyncio
import math
import secrets
from pathlib import Path
from typing import Literal

import yaml

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from dmsuite.server.auth import current_user
from dmsuite.server.routes.campaigns import ANY, membership, require_role
from dmsuite.rules5e.core import CONDITIONS
from dmsuite.rules5e.sheet import HP, Lookup, Sheet, derive
from dmsuite.storage.models import Asset, Campaign, Character, Membership, Scene, TableState, Token, User
from dmsuite.table.tokens import COLOR, KINDS, armor_class, hit_points, project_token, size_of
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


class NewToken(BaseModel):
    scene: int
    kind: str
    name: str | None = Field(default=None, max_length=80)
    character: int | None = None
    monster: str | None = Field(default=None, max_length=80)
    x: float = 0
    y: float = 0
    size: float | None = None
    layer: Literal["token", "gm"] = "token"
    hidden: bool = False
    hp_max: int | None = Field(default=None, ge=1, le=10000)
    ac: int | None = Field(default=None, ge=0, le=50)
    controllers: list[int] = Field(default=[], max_length=10)
    art: str | None = None
    color: str | None = None


class TokenEdit(BaseModel):
    model_config = {"extra": "forbid"}
    x: float | None = None
    y: float | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)
    size: float | None = None
    layer: Literal["token", "gm"] | None = None
    hidden: bool | None = None
    hp: int | None = Field(default=None, ge=0, le=10000)
    hp_max: int | None = Field(default=None, ge=1, le=10000)
    temp_hp: int | None = Field(default=None, ge=0, le=999)
    ac: int | None = Field(default=None, ge=0, le=50)
    conditions: list[str] | None = Field(default=None, max_length=20)
    controllers: list[int] | None = Field(default=None, max_length=10)
    art: str | None = None
    color: str | None = None


class Damage(BaseModel):
    amount: int = Field(ge=-10000, le=10000)


class NewDrawing(BaseModel):
    points: list[tuple[float, float]] = Field(min_length=2, max_length=2000)
    color: str = "#d03030"
    width: float = Field(default=0.08, ge=0.02, le=2)
    layer: Literal["token", "gm"] = "token"


MAX_DRAWINGS = 500
MAX_DRAWINGS_EACH = 100
SIZES_OK = (0.5, 1, 2, 3, 4)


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

    def meta(cid: int) -> dict:
        try:
            m = yaml.safe_load((folder(cid) / "campaign.yaml").read_text()) or {}
        except (OSError, yaml.YAMLError):
            m = {}
        return m if isinstance(m, dict) else {}

    class Looks:
        """One rules lookup per request, made on first use (it may read the campaign's packs)."""
        def __init__(self, cid: int):
            self.cid, self.look = cid, None

        def get(self) -> Lookup:
            if self.look is None:
                app.state.packs.ensure(self.cid, folder(self.cid))
                self.look = Lookup(app.state.compendium, app.state.packs, self.cid)
            return self.look

    def full_token(s, tok: Token, looks: Looks) -> dict:
        out = {"id": tok.id, "scene": tok.scene_id, "kind": tok.kind, "name": tok.name, "x": tok.x, "y": tok.y,
               "size": tok.size, "layer": tok.layer, "hidden": tok.hidden, "hp": tok.hp, "hp_max": tok.hp_max,
               "temp_hp": tok.temp_hp, "ac": tok.ac, "conditions": list(tok.conditions or []),
               "controllers": sorted(set(tok.controllers or [])), "art": tok.art, "color": tok.color,
               "monster": tok.monster, "character": tok.character_id}
        if tok.kind == "pc" and tok.character_id is not None:
            ch = s.get(Character, tok.character_id)
            if ch is not None:
                try:
                    sheet = Sheet.model_validate(ch.sheet)
                    d = derive(sheet, looks.get())
                    out.update(name=sheet.name, hp=sheet.hp.current, hp_max=d["max_hp"], temp_hp=sheet.hp.temp,
                               ac=d["ac"], conditions=sorted(sheet.conditions))
                except Exception:
                    pass
                out["controllers"] = sorted(set(out["controllers"]) | {ch.owner_id})
        return out

    def token_events(s, cid: int, actor: int, tid: int, scene: int, before: dict | None, after: dict | None) -> list:
        """The GM copy, and for players a bare notice if what players could see changed. Players then fetch
        their own projected table, so nothing from a scene they aren't shown reaches them (review K1)."""
        evs = []
        if after is not None:
            evs.append(as_dict(append(s, cid, actor, "token.changed", {"token": after}, "gm")))
        else:
            evs.append(as_dict(append(s, cid, actor, "token.removed", {"id": tid, "scene": scene}, "gm")))
        b = project_token(before, gm=False) if before else None
        a = project_token(after, gm=False) if after else None
        if a != b:
            evs.append(table_notice(s, cid, actor))
        return evs

    def table_notice(s, cid: int, actor: int | None) -> dict:
        return as_dict(append(s, cid, actor, "table.changed", {}, "players"))

    def check_place(sc: Scene, x: float, y: float, size: float) -> None:
        for v, n, what in ((x, sc.cols, "x"), (y, sc.rows, "y")):
            hi = max(0.0, n - size)
            if not math.isfinite(v) or v < -1e-6 or v > hi + 1e-6:
                raise HTTPException(422, f"{what} must be from 0 to {hi:g} on this map")

    def check_art(s, cid: int, h: str | None) -> None:
        if h is not None and s.scalar(select(Asset).where(Asset.campaign_id == cid, Asset.hash == h)) is None:
            raise HTTPException(422, "no such image in this campaign")

    def check_controllers(s, cid: int, ids: list[int]) -> list[int]:
        for u in ids:
            if membership(s, u, cid) is None:
                raise HTTPException(422, f"user {u} isn't in this campaign")
        return sorted(set(ids))

    def check_conditions(conds: list[str]) -> list[str]:
        bad = sorted(set(conds) - set(CONDITIONS))
        if bad:
            raise HTTPException(422, f"unknown conditions: {', '.join(bad)}")
        return sorted(set(conds))

    def token_of(s, cid: int, tid: int) -> Token:
        tok = s.get(Token, tid)
        if tok is None or tok.campaign_id != cid:
            raise HTTPException(404, "no such token")
        return tok

    def visible_here(s, tok: Token, full: dict, uid: int) -> None:
        """For players: a token that's hidden, on the GM layer or on a scene they aren't shown answers like a
        missing one, so status codes don't tell them apart (review K2)."""
        if project_token(full, gm=False) is None or shown_scene_id(s, tok.campaign_id, uid) != tok.scene_id:
            raise HTTPException(404, "no such token")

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
                allowed = sc is not None and (sc.asset == h or s.scalar(
                    select(Token.id).where(Token.scene_id == sc.id, Token.art == h, Token.hidden.is_(False),
                                           Token.layer == "token").limit(1)) is not None)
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
        diagonals = "alternating" if meta(cid).get("diagonals") == "alternating" else "five"
        looks = Looks(cid)
        with db.session() as s:
            st = s.get(TableState, cid)
            if gm:
                sid = scene if scene is not None else (st.scene_id if st else None)
                sc = scene_of(s, cid, sid) if sid is not None else None
                out = {"scene": scene_for_gm(sc) if sc else None, "active": st.scene_id if st else None,
                       "overrides": dict(st.overrides or {}) if st else {}}
            else:
                sid = shown_scene_id(s, cid, user.id)
                sc = s.get(Scene, sid) if sid is not None else None
                sc = sc if sc is not None and sc.campaign_id == cid else None
                out = {"scene": scene_for_player(sc) if sc else None}
            tokens, drawings = [], []
            if sc is not None:
                for tok in s.scalars(select(Token).where(Token.scene_id == sc.id).order_by(Token.id)):
                    p = project_token(full_token(s, tok, looks), gm)
                    if p is not None:
                        tokens.append(p)
                drawings = [d for d in (sc.drawings or []) if gm or d.get("layer") == "token"]
            return {**out, "tokens": tokens, "drawings": drawings, "diagonals": diagonals}

    # --- tokens ---------------------------------------------------------------------------------------
    @r.post("/tokens")
    async def add_token(cid: int, body: NewToken, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        if body.kind not in KINDS:
            raise HTTPException(422, f"kind is one of {', '.join(KINDS)}")
        if body.color is not None and not COLOR.match(body.color):
            raise HTTPException(422, "colours are #rrggbb")
        if body.size is not None and body.size not in SIZES_OK:
            raise HTTPException(422, "size is 0.5, 1, 2, 3 or 4 squares")
        looks = Looks(cid)
        data = None
        if body.kind == "monster":
            if not body.monster:
                raise HTTPException(422, "name the monster")
            looks.get()
            e = app.state.packs.index.get("monster", body.monster, campaign_id=cid) or \
                app.state.compendium.get("monster", body.monster)
            if e is None:
                raise HTTPException(404, "no such monster")
            data = e["data"]
        elif body.kind == "pc" and body.character is None:
            raise HTTPException(422, "a PC token needs its character")
        elif body.kind in ("npc", "marker") and not (body.name or "").strip():
            raise HTTPException(422, "a token needs a name")

        def save(s):
            sc = scene_of(s, cid, body.scene)
            tok = Token(campaign_id=cid, scene_id=sc.id, kind=body.kind, layer=body.layer, hidden=body.hidden,
                        conditions=[], color=body.color or "#8a5a2b", temp_hp=0,
                        controllers=check_controllers(s, cid, body.controllers))
            check_art(s, cid, body.art)
            tok.art = body.art
            if body.kind == "pc":
                ch = s.get(Character, body.character)
                if ch is None or ch.campaign_id != cid:
                    raise HTTPException(404, "no such character")
                tok.character_id, tok.name, tok.size = ch.id, ch.name[:80], body.size or 1
                tok.color = body.color or "#2b6a8a"
            elif body.kind == "monster":
                base = (body.name or "").strip() or str(data.get("name") or body.monster)[:70]
                taken = set(s.scalars(select(Token.name).where(Token.scene_id == sc.id)))
                name, n = base, 1
                while name in taken:
                    n += 1
                    name = f"{base} {n}"
                hp = body.hp_max or hit_points(data)
                tok.monster, tok.name, tok.size = body.monster, name, body.size or size_of(data.get("size"))
                tok.hp, tok.hp_max, tok.ac = hp, hp, body.ac if body.ac is not None else armor_class(data)
                tok.color = body.color or "#8a2b2b"
            else:
                tok.name, tok.size = body.name.strip(), body.size or 1
                tok.hp, tok.hp_max, tok.ac = body.hp_max, body.hp_max, body.ac
            check_place(sc, body.x, body.y, tok.size)
            tok.x, tok.y = body.x, body.y
            s.add(tok)
            s.flush()
            after = full_token(s, tok, looks)
            return after, token_events(s, cid, user.id, tok.id, sc.id, None, after)
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    @r.patch("/tokens/{tid}")
    async def edit_token(cid: int, tid: int, body: TokenEdit, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        fields = body.model_dump(exclude_unset=True)
        if not fields:
            raise HTTPException(422, "nothing to change")
        if not gm and set(fields) - {"x", "y"}:
            raise HTTPException(403, "players can only move tokens")
        if "color" in fields and (fields["color"] is None or not COLOR.match(fields["color"])):
            raise HTTPException(422, "colours are #rrggbb")
        if "size" in fields and fields["size"] not in SIZES_OK:
            raise HTTPException(422, "size is 0.5, 1, 2, 3 or 4 squares")
        if any(fields.get(k) is None for k in ("x", "y", "name", "layer", "hidden", "temp_hp", "conditions",
                                               "controllers") if k in fields):
            raise HTTPException(422, "those fields can't be empty")
        looks = Looks(cid)

        def save(s):
            tok = token_of(s, cid, tid)
            before = full_token(s, tok, looks)
            if not gm:
                visible_here(s, tok, before, user.id)
                if user.id not in before["controllers"]:
                    raise HTTPException(403, "you don't control that token")
            if tok.kind == "pc" and set(fields) & {"hp", "hp_max", "temp_hp", "ac", "conditions", "name"}:
                raise HTTPException(422, "change a PC's numbers on their character sheet")
            sc = s.get(Scene, tok.scene_id)
            size = fields.get("size", tok.size)
            check_place(sc, fields.get("x", tok.x), fields.get("y", tok.y), size)
            if "conditions" in fields:
                fields["conditions"] = check_conditions(fields["conditions"])
            if "controllers" in fields:
                fields["controllers"] = check_controllers(s, cid, fields["controllers"])
            if "art" in fields:
                check_art(s, cid, fields["art"])
            if "name" in fields:
                fields["name"] = fields["name"].strip() or tok.name
            for k, v in fields.items():
                setattr(tok, k, v)
            if tok.hp is not None and tok.hp_max is not None and tok.hp > tok.hp_max:
                tok.hp = tok.hp_max
            s.flush()
            after = full_token(s, tok, looks)
            return project_token(after, gm), token_events(s, cid, user.id, tok.id, tok.scene_id, before, after)
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    @r.post("/tokens/{tid}/damage")
    async def damage(cid: int, tid: int, body: Damage, user: User = Depends(current_user)):
        """Positive amounts are damage (temporary HP first), negative ones healing (up to the maximum). On a PC
        token the change is made on the character's sheet."""
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        looks = Looks(cid)

        def apply(hp: int, temp: int, hp_max: int | None) -> tuple[int, int]:
            if body.amount >= 0:
                soak = min(temp, body.amount)
                return max(0, hp - (body.amount - soak)), temp - soak
            top = hp_max if hp_max is not None else hp - body.amount
            return min(top, hp - body.amount), temp

        def save(s):
            tok = token_of(s, cid, tid)
            before = full_token(s, tok, looks)
            if not gm:
                visible_here(s, tok, before, user.id)
                if tok.kind != "pc" or user.id not in before["controllers"]:
                    raise HTTPException(403, "players can only change their own character's HP")
            if before["hp"] is None:
                raise HTTPException(422, "this token has no hit points")
            hp, temp = apply(before["hp"], before["temp_hp"] or 0, before["hp_max"])
            if tok.kind == "pc" and tok.character_id is not None:
                ch = s.get(Character, tok.character_id)
                sheet = Sheet.model_validate(ch.sheet)
                ch.sheet = sheet.model_copy(update={"hp": HP(current=hp, temp=temp)}).model_dump()
                ch.version += 1
            else:
                tok.hp, tok.temp_hp = hp, temp
            s.flush()
            after = full_token(s, tok, looks)
            return project_token(after, gm), token_events(s, cid, user.id, tok.id, tok.scene_id, before, after)
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    @r.delete("/tokens/{tid}")
    async def remove_token(cid: int, tid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        looks = Looks(cid)

        def save(s):
            tok = token_of(s, cid, tid)
            before = full_token(s, tok, looks)
            evs = token_events(s, cid, user.id, tok.id, tok.scene_id, before, None)
            s.delete(tok)
            return evs
        await emit(cid, await db.write(save))
        return {"ok": True}

    # --- drawings -------------------------------------------------------------------------------------
    @r.post("/scenes/{sid}/drawings")
    async def draw(cid: int, sid: int, body: NewDrawing, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        if body.layer == "gm" and not gm:
            raise HTTPException(403, "only GMs draw on the GM layer")
        if not COLOR.match(body.color):
            raise HTTPException(422, "colours are #rrggbb")

        def save(s):
            sc = scene_of(s, cid, sid)
            if not gm and shown_scene_id(s, cid, user.id) != sid:
                raise HTTPException(404, "no such scene")
            for x, y in body.points:
                if not (math.isfinite(x) and math.isfinite(y)) or not (-1 <= x <= sc.cols + 1 and -1 <= y <= sc.rows + 1):
                    raise HTTPException(422, "points must be on the map")
            if len(sc.drawings or []) >= MAX_DRAWINGS:
                raise HTTPException(422, f"a scene holds at most {MAX_DRAWINGS} drawings; clear some first")
            if not gm and sum(1 for x in (sc.drawings or []) if x.get("by") == user.id) >= MAX_DRAWINGS_EACH:
                raise HTTPException(422, f"you have {MAX_DRAWINGS_EACH} drawings here; erase some first")   # K4
            d = {"id": secrets.token_hex(4), "by": user.id, "layer": body.layer, "color": body.color,
                 "width": body.width, "points": [[round(x, 3), round(y, 3)] for x, y in body.points]}
            sc.drawings = [*(sc.drawings or []), d]
            evs = [as_dict(append(s, cid, user.id, "drawing.added", {"scene": sid, "drawing": d}, "gm"))]
            if body.layer == "token":
                evs.append(table_notice(s, cid, user.id))
            return d, evs
        d, evs = await db.write(save)
        await emit(cid, evs)
        return d

    @r.delete("/scenes/{sid}/drawings/{did}")
    async def erase(cid: int, sid: int, did: str, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM

        def save(s):
            sc = scene_of(s, cid, sid)
            d = next((x for x in (sc.drawings or []) if x.get("id") == did), None)
            if d is None or (not gm and (d.get("layer") != "token" or shown_scene_id(s, cid, user.id) != sid)):
                raise HTTPException(404, "no such drawing")
            if not gm and d.get("by") != user.id:
                raise HTTPException(403, "you can erase only your own drawings")
            sc.drawings = [x for x in sc.drawings if x.get("id") != did]
            evs = [as_dict(append(s, cid, user.id, "drawing.removed", {"scene": sid, "id": did}, "gm"))]
            if d.get("layer") == "token":
                evs.append(table_notice(s, cid, user.id))
            return evs
        await emit(cid, await db.write(save))
        return {"ok": True}

    @r.delete("/scenes/{sid}/drawings")
    async def erase_all(cid: int, sid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)

        def save(s):
            sc = scene_of(s, cid, sid)
            sc.drawings = []
            return [as_dict(append(s, cid, user.id, "drawings.cleared", {"scene": sid}, "gm")),
                    table_notice(s, cid, user.id)]
        await emit(cid, await db.write(save))
        return {"ok": True}

    return r
