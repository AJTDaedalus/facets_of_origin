"""Character routes (TASKS T1.6): the owner and GMs read and edit full sheets; other members see a summary."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy import select

from dmsuite.rules5e import advancement as A
from dmsuite.rules5e.sheet import Lookup, Sheet, SheetError, check_references, derive, settle, subclass_belongs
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

    def load(cid: int, char_id: int, user: User, write: bool = False) -> tuple[Character, str]:
        """Read access: the owner and GMs. Write access: GMs, and the owner while still a player."""
        m = require_role(app, user, cid, ("dm", "codm", "player") if write else ANY)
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
        if not isinstance(owner, int) or isinstance(owner, bool):
            raise HTTPException(422, "owner_id must be a user id")
        if owner != user.id:
            if m.role not in GM:
                raise HTTPException(403, "players create only their own characters")
            with db.session() as s:
                if membership(s, int(owner), cid) is None:
                    raise HTTPException(422, "the owner must be a member of this campaign")
        look = lookup(cid)
        sheet = parse(raw, look)
        if m.role not in GM and (sheet.xp or sheet.levels_granted):
            raise HTTPException(403, "XP and granted levels come from the GM")       # review P1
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
        ch, role = load(cid, char_id, user, write=True)
        look = lookup(cid)
        sheet = parse(body.sheet, look)
        old = Sheet.model_validate(ch.sheet)
        if role not in GM and [c.model_dump() for c in sheet.classes] != [c.model_dump() for c in old.classes]:
            raise HTTPException(403, "players change classes and levels through Level up; GMs can edit them directly")
        if ch.version != body.version:                # stale first, so the player is told to reload (review P6)
            raise HTTPException(409, "someone else changed this sheet; reload it and try again")
        if role not in GM and (sheet.xp, sheet.levels_granted) != (old.xp, old.levels_granted):
            raise HTTPException(403, "XP and granted levels come from the GM")       # T4.10
        sheet = settle(sheet, derive(sheet, look), new=False)

        def save(s):
            ch = s.get(Character, char_id)
            if ch.version != body.version:
                raise HTTPException(409, "someone else changed this sheet; reload it and try again")

            def change():
                ch.sheet, ch.name, ch.version = sheet.model_dump(), sheet.name, ch.version + 1
            evs = app.state.character_changed(s, cid, user.id, char_id, change)
            return ch, evs
        ch, evs = await db.write(save)
        for ev in evs:
            await app.state.hub.broadcast(cid, ev)
        return full(ch, look)

    class LevelUp(BaseModel):
        cls: str
        version: int
        subclass: str | None = None

    def plan_level(ch: Character, cls: str, look: Lookup, subclass: str | None = None) -> dict:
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
        sub_at = LU.subclass_level(cls)
        needs_sub = sub_at is not None and entry.level == sub_at and not entry.subclass
        if needs_sub and subclass:
            if not subclass_belongs(look, cls, subclass):
                raise HTTPException(422, f"{subclass!r} isn't a {cls} subclass")
            entry.subclass = subclass
        try:                                  # re-validate the whole sheet: class count, total level
            after_sheet = Sheet.model_validate({**sheet.model_dump(), "classes": [c.model_dump() for c in classes]})
        except ValidationError as e:
            raise HTTPException(422, "; ".join(x["msg"] for x in e.errors()))
        after = derive(after_sheet, look)
        mode, _ = A.mode_of(app.state.campaign_meta(ch.campaign_id))
        return {"sheet": after_sheet, "advancement": A.readiness(before["level"], sheet.xp, sheet.levels_granted, mode), "entry": entry, "new_level": after["level"], "class_level": entry.level,
                "hp_gain": after["max_hp"] - before["max_hp"], "pb_change": after["pb"] - before["pb"],
                "slots_before": before["slots"], "slots_after": after["slots"],
                "asi": LU.asi_at(cls, entry.level),
                "features": LU.features_at(cls, entry.level, entry.subclass or subclass),
                "needs_subclass": needs_sub, "subclass_options": LU.subclass_options(cls) if needs_sub else []}

    @r.get("/{char_id}/level-up")
    def preview(cid: int, char_id: int, cls: str, subclass: str | None = None, user: User = Depends(current_user)):
        ch, _ = load(cid, char_id, user)
        plan = plan_level(ch, cls, lookup(cid), subclass)
        return {k: v for k, v in plan.items() if k not in ("sheet", "entry")}

    @r.post("/{char_id}/level-up")
    async def apply_level(cid: int, char_id: int, body: LevelUp, user: User = Depends(current_user)):
        from dmsuite.rules5e import levelup as LU
        ch, _ = load(cid, char_id, user, write=True)
        look = lookup(cid)
        plan = plan_level(ch, body.cls, look, body.subclass)
        if plan["needs_subclass"] and not body.subclass:
            options = ", ".join(sorted(o["slug"] for o in plan["subclass_options"]))
            raise HTTPException(422, f"pick a subclass for {body.cls}: {options}")
        sheet = plan["sheet"]
        hp = sheet.hp.model_copy(update={"current": (sheet.hp.current or 0) + plan["hp_gain"]})
        # a milestone level the GM granted is used up by taking it (T4.10); levelling isn't locked (P4-D10)
        sheet = sheet.model_copy(update={"hp": hp, "levels_granted": max(0, sheet.levels_granted - 1)})
        sheet = settle(sheet, derive(sheet, look), new=False)

        def save(s):
            row = s.get(Character, char_id)
            if row.version != body.version:
                raise HTTPException(409, "someone else changed this sheet; reload it and try again")

            def change():
                row.sheet, row.version = sheet.model_dump(), row.version + 1
            return row, app.state.character_changed(s, cid, user.id, char_id, change)
        row, evs = await db.write(save)
        for ev in evs:
            await app.state.hub.broadcast(cid, ev)
        return full(row, look)

    @r.delete("/{char_id}")
    async def remove(cid: int, char_id: int, user: User = Depends(current_user)):
        load(cid, char_id, user, write=True)

        def remove_with_tokens(s):
            """Its tokens go with it (the database cascades); say so at the table (review K5)."""
            from dmsuite.storage.models import Token
            from dmsuite.table.events import append, as_dict
            evs = [as_dict(append(s, cid, user.id, "token.removed", {"id": t.id, "scene": t.scene_id}, "gm"))
                   for t in s.scalars(select(Token).where(Token.character_id == char_id))]
            if evs:
                evs.append(as_dict(append(s, cid, user.id, "table.changed", {}, "players")))
            s.delete(s.get(Character, char_id))
            return evs
        for ev in await db.write(remove_with_tokens):
            await app.state.hub.broadcast(cid, ev)
        return {"ok": True}

    return r
