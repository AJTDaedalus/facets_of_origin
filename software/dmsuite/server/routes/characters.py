"""Character routes (TASKS T1.6): the owner and GMs read and edit full sheets; other members see a summary."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy import select

from dmsuite.rules5e.sheet import Lookup, Sheet, SheetError, check_references, derive, settle
from dmsuite.server.auth import current_user
from dmsuite.server.routes.campaigns import ANY, membership, require_role
from dmsuite.storage.models import Campaign, Character, User

GM = ("dm", "codm")


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/campaigns/{cid}/characters")
    db = app.state.db

    def lookup(cid: int) -> Lookup:
        from pathlib import Path
        with db.session() as s:
            c = s.get(Campaign, cid)
        app.state.packs.ensure(cid, Path(c.folder))
        return Lookup(app.state.compendium, app.state.packs, cid)

    def parse(raw: dict, look: Lookup) -> Sheet:
        try:
            sheet = Sheet.model_validate(raw)
            check_references(sheet, look)
        except ValidationError as e:
            raise HTTPException(422, "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()))
        except SheetError as e:
            raise HTTPException(422, str(e))
        return sheet

    def full(ch: Character, look: Lookup) -> dict:
        sheet = Sheet.model_validate(ch.sheet)
        return {"id": ch.id, "owner": ch.owner_id, "version": ch.version, "sheet": sheet.model_dump(),
                "derived": derive(sheet, look)}

    def load(cid: int, char_id: int, user: User) -> tuple[Character, str]:
        m = require_role(app, user, cid, ANY)
        with db.session() as s:
            ch = s.get(Character, char_id)
        if ch is None or ch.campaign_id != cid:
            raise HTTPException(404, "no such character")
        if ch.owner_id != user.id and m.role not in GM:
            raise HTTPException(403, "only the owner and the GMs can see this sheet")
        return ch, m.role

    @r.get("")
    def listing(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, ANY)
        look = lookup(cid)
        with db.session() as s:
            rows = s.scalars(select(Character).where(Character.campaign_id == cid).order_by(Character.name)).all()
        out = []
        for ch in rows:
            d = derive(Sheet.model_validate(ch.sheet), look)
            out.append({"id": ch.id, "name": ch.name, "owner": ch.owner_id, "classes": d["class_line"],
                        "level": d["level"]})
        return out

    @r.post("")
    async def create(cid: int, raw: dict, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        owner = raw.get("owner_id", user.id)
        if owner != user.id:
            if m.role not in GM:
                raise HTTPException(403, "players create only their own characters")
            with db.session() as s:
                if membership(s, int(owner), cid) is None:
                    raise HTTPException(422, "the owner must be a member of this campaign")
        look = lookup(cid)
        sheet = parse(raw, look)
        sheet = settle(sheet, derive(sheet, look), new=True)

        def add(s):
            ch = Character(campaign_id=cid, owner_id=int(owner), name=sheet.name, sheet=sheet.model_dump())
            s.add(ch)
            s.flush()
            return ch
        return full(await db.write(add), look)

    @r.get("/{char_id}")
    def read(cid: int, char_id: int, user: User = Depends(current_user)):
        ch, _ = load(cid, char_id, user)
        return full(ch, lookup(cid))

    class Edit(BaseModel):
        version: int
        sheet: dict

    @r.put("/{char_id}")
    async def edit(cid: int, char_id: int, body: Edit, user: User = Depends(current_user)):
        load(cid, char_id, user)
        look = lookup(cid)
        sheet = parse(body.sheet, look)
        sheet = settle(sheet, derive(sheet, look), new=False)

        def save(s):
            ch = s.get(Character, char_id)
            if ch.version != body.version:
                raise HTTPException(409, "someone else changed this sheet; reload it and try again")
            ch.sheet, ch.name, ch.version = sheet.model_dump(), sheet.name, ch.version + 1
            return ch
        return full(await db.write(save), look)

    @r.delete("/{char_id}")
    async def remove(cid: int, char_id: int, user: User = Depends(current_user)):
        load(cid, char_id, user)
        await db.write(lambda s: s.delete(s.get(Character, char_id)))
        return {"ok": True}

    return r
