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

    class LevelUp(BaseModel):
        cls: str
        version: int
        subclass: str | None = None

    def plan_level(ch: Character, cls: str, look: Lookup) -> dict:
        from dmsuite.rules5e import levelup as LU
        sheet = Sheet.model_validate(ch.sheet)
        if look.get("class", cls) is None:
            raise HTTPException(422, f"unknown class {cls!r}")
        before = derive(sheet, look)
        if before["level"] >= 20:
            raise HTTPException(422, "already level 20")
        current = [c.cls for c in sheet.classes]
        if cls not in current:
            problems = LU.multiclass_problems(sheet.abilities, current, cls)
            if problems:
                raise HTTPException(422, "can't multiclass: " + "; ".join(problems))
        classes = [c.model_copy() for c in sheet.classes]
        entry = next((c for c in classes if c.cls == cls), None)
        if entry is None:
            entry = type(classes[0])(cls=cls, level=1)
            classes.append(entry)
        else:
            entry.level += 1
        after_sheet = sheet.model_copy(update={"classes": classes})
        after = derive(after_sheet, look)
        sub_at = LU.subclass_level(cls)
        needs_sub = sub_at is not None and entry.level == sub_at and not entry.subclass
        return {"sheet": after_sheet, "entry": entry, "new_level": after["level"], "class_level": entry.level,
                "hp_gain": after["max_hp"] - before["max_hp"], "pb_change": after["pb"] - before["pb"],
                "slots_before": before["slots"], "slots_after": after["slots"],
                "asi": LU.asi_at(cls, entry.level),
                "features": LU.features_at(cls, entry.level, entry.subclass),
                "needs_subclass": needs_sub, "subclass_options": LU.subclass_options(cls) if needs_sub else []}

    @r.get("/{char_id}/level-up")
    def preview(cid: int, char_id: int, cls: str, user: User = Depends(current_user)):
        ch, _ = load(cid, char_id, user)
        plan = plan_level(ch, cls, lookup(cid))
        return {k: v for k, v in plan.items() if k not in ("sheet", "entry")}

    @r.post("/{char_id}/level-up")
    async def apply_level(cid: int, char_id: int, body: LevelUp, user: User = Depends(current_user)):
        from dmsuite.rules5e import levelup as LU
        ch, _ = load(cid, char_id, user)
        look = lookup(cid)
        plan = plan_level(ch, body.cls, look)
        if plan["needs_subclass"]:
            options = {o["slug"] for o in plan["subclass_options"]}
            pack_sub = look.get("subclass", body.subclass) if body.subclass else None
            if body.subclass not in options and not pack_sub:
                raise HTTPException(422, f"pick a subclass for {body.cls}: {', '.join(sorted(options))}")
            plan["entry"].subclass = body.subclass
        sheet = plan["sheet"]
        hp = sheet.hp.model_copy(update={"current": (sheet.hp.current or 0) + plan["hp_gain"]})
        sheet = sheet.model_copy(update={"hp": hp})
        sheet = settle(sheet, derive(sheet, look), new=False)

        def save(s):
            row = s.get(Character, char_id)
            if row.version != body.version:
                raise HTTPException(409, "someone else changed this sheet; reload it and try again")
            row.sheet, row.version = sheet.model_dump(), row.version + 1
            return row
        return full(await db.write(save), look)

    @r.delete("/{char_id}")
    async def remove(cid: int, char_id: int, user: User = Depends(current_user)):
        load(cid, char_id, user)
        await db.write(lambda s: s.delete(s.get(Character, char_id)))
        return {"ok": True}

    return r
