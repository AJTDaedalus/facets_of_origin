"""Character routes (TASKS T1.6): the owner and GMs read and edit full sheets; other members see a summary."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select

from dmsuite.rules5e import advancement as A
from dmsuite.rules5e import builder as BU
import hashlib
import random
from typing import Literal

from fastapi import Body

from dmsuite.rules5e import item_rules as IR
from dmsuite.rules5e.effects import item_data
from dmsuite.rules5e import play as P
from dmsuite.rules5e import spell_rules as SR
from dmsuite.rules5e.sheet import (Lookup, Sheet, SheetError, check_choices, check_references, derive, settle,
                                   subclass_belongs)
from dmsuite.server.auth import current_user, signing_secret
from dmsuite.server.routes.campaigns import ANY, membership, require_role
from dmsuite.storage.models import Campaign, Character, User

GM = ("dm", "codm")
EXPORT_VERSION = 1


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/campaigns/{cid}/characters")
    db = app.state.db

    def lookup(cid: int) -> Lookup:
        from pathlib import Path
        with db.session() as s:
            c = s.get(Campaign, cid)
        app.state.packs.ensure(cid, Path(c.folder))
        return Lookup(app.state.compendium, app.state.packs, cid)

    def parse(raw: dict, look: Lookup, old: Sheet | None = None) -> Sheet:
        try:
            sheet = Sheet.model_validate(raw)
            check_references(sheet, look, old)
            check_choices(sheet, look, old)
        except ValidationError as e:
            raise HTTPException(422, "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()))
        except SheetError as e:
            raise HTTPException(422, str(e))
        return sheet

    def derived(sheet: Sheet, look: Lookup) -> dict:
        """derive(), with pack data the schema let through but the engine can't read turned into a readable
        refusal instead of a 500 (review K2)."""
        try:
            return derive(sheet, look)
        except (TypeError, ValueError, KeyError, AttributeError, IndexError, ZeroDivisionError) as e:
            raise HTTPException(422, f"{sheet.name}'s sheet uses pack data the rules can't read "
                                     f"({type(e).__name__}: {e}); check the campaign's packs")

    def veil(sheet: Sheet, char_id: int) -> dict[str, str]:
        """{stand-in: slug} for a sheet's items. A slug can give away what an item is, so for one players can't read
        they're sent the stand-in and save it back (review R12 of phase 7)."""
        return {f"unread-{hashlib.sha256(f'{signing_secret(app)}:{char_id}:{it.slug}'.encode()).hexdigest()[:16]}": it.slug
                for it in sheet.inventory if it.slug}

    def full(ch: Character, look: Lookup, gm: bool) -> dict:
        sheet = Sheet.model_validate(ch.sheet)
        out = {"id": ch.id, "owner": ch.owner_id, "version": ch.version, "sheet": sheet.model_dump(),
               "derived": derived(sheet, look)}
        if not gm:
            names = {slug: k for k, slug in veil(sheet, ch.id).items() if item_data(slug, look) is None}
            for it in out["sheet"]["inventory"] + out["derived"]["items"]:       # a plain item has no slug at all
                if it.get("slug") in names:
                    it["slug"] = names[it["slug"]]
        return out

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
            sheet = Sheet.model_validate(ch.sheet)
            try:
                d = derived(sheet, look)
            except HTTPException:                     # one unreadable sheet doesn't hide the list (review K2)
                d = {"class_line": " / ".join(f"{c.cls} {c.level}" for c in sheet.classes),
                     "level": sum(c.level for c in sheet.classes)}
            out.append({"id": ch.id, "name": ch.name, "owner": ch.owner_id, "classes": d["class_line"],
                        "level": d["level"]})
        return out

    @r.post("/preview")
    def preview(cid: int, raw: dict, user: User = Depends(current_user)):
        """A sheet that isn't saved (T7.13): its AC, HP and attacks, the class's skill list, and what the rules
        would say about the picks. The numbers come from the same derive() the saved sheet will use."""
        require_role(app, user, cid, ("dm", "codm", "player"))
        look = lookup(cid)
        sheet = parse({**raw, "name": str(raw.get("name") or "").strip() or "New character"}, look)
        d = derived(sheet, look)
        cls = sheet.classes[0].cls
        spent = BU.points_spent(sheet.abilities)
        return {**{k: d[k] for k in ("ac", "max_hp", "initiative", "speed", "abilities", "attacks", "passive_perception")},
                "skill_choice": BU.skill_choice(cls, look), "race_skills": BU.race_skills(sheet.race, look), "granted_skills": BU.granted_skills(sheet, look),
                "proficient": BU.proficient_weapons(cls, sheet.race, look, [slug for slug, e in look.all("equipment")
                                                                            if "damage" in e]),
                "points": {"spent": spent, "total": BU.POINTS}, "notes": BU.notes(sheet, look)}

    @r.post("/import")
    async def bring_in(cid: int, raw: dict = Body(), user: User = Depends(current_user)):
        """A character from an exported file (T7.14). It's made like a new one, so everything a new sheet is
        checked for holds here too; XP and granted levels in a player's file are dropped, not refused."""
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        if raw.get("dmsuite") != "character" or not isinstance(raw.get("sheet"), dict):
            raise HTTPException(422, "that isn't a character file from this suite")
        if raw.get("version") != EXPORT_VERSION:
            raise HTTPException(422, f"this file is version {raw.get('version')!r}; this suite reads version {EXPORT_VERSION}")
        sheet = dict(raw["sheet"])
        sheet.pop("owner_id", None)
        dropped = []
        if m.role not in GM:
            dropped = [w for k, w in (("xp", "XP"), ("levels_granted", "granted levels"), ("inspiration", "inspiration"))
                       if sheet.pop(k, None)]
        # an item this campaign's compendium doesn't have, or keeps from players, comes in as a line of text
        look, unlinked, inventory = lookup(cid), [], sheet.get("inventory")
        if isinstance(inventory, list):
            sheet["inventory"] = inventory = [dict(it) if isinstance(it, dict) else it for it in inventory]
            for it in inventory:
                slug = it.get("slug") if isinstance(it, dict) else None
                if isinstance(slug, str) and slug and item_data(slug, look) is None:
                    it.update(slug=None, worn=False, attuned=False, charges_used=0)
                    unlinked.append(str(it.get("name", ""))[:80])
        return {**await make(cid, sheet, user, new=False), "dropped": dropped, "unlinked": unlinked}

    @r.get("/{char_id}/export")
    def export(cid: int, char_id: int, user: User = Depends(current_user)):
        """The sheet's choices as a file (T7.14); the derived numbers aren't in it."""
        ch, role = load(cid, char_id, user)
        return {"dmsuite": "character", "version": EXPORT_VERSION, "sheet": full(ch, lookup(cid), role in GM)["sheet"]}

    @r.post("")
    async def create(cid: int, raw: dict, user: User = Depends(current_user)):
        return await make(cid, raw, user, new=True)

    async def make(cid: int, raw: dict, user: User, new: bool) -> dict:
        """A new character. One from a file (`new` False) keeps the hit points and spent uses it had."""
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
        # spends and inspiration move only through their routes (T6.18, T6.20); a new sheet has none
        sheet = sheet.model_copy(update={"class_resources_used": {} if new else sheet.class_resources_used,
                                         "inspiration": sheet.inspiration and m.role in GM})
        sheet = settle(sheet, derived(sheet, look), new=new)

        def add(s):
            ch = Character(campaign_id=cid, owner_id=int(owner), name=sheet.name, sheet=sheet.model_dump())
            s.add(ch)
            s.flush()
            return ch
        return full(await db.write(add), look, m.role in GM)

    @r.get("/{char_id}")
    def read(cid: int, char_id: int, user: User = Depends(current_user)):
        ch, role = load(cid, char_id, user)
        return full(ch, lookup(cid), role in GM)

    class Edit(BaseModel):
        version: int
        sheet: dict

    @r.put("/{char_id}")
    async def edit(cid: int, char_id: int, body: Edit, user: User = Depends(current_user)):
        ch, role = load(cid, char_id, user, write=True)
        look = lookup(cid)
        old = Sheet.model_validate(ch.sheet)
        hidden = veil(old, char_id)                 # every item's, since a pack may have been shared since the page loaded
        if hidden and isinstance(body.sheet.get("inventory"), list):
            for it in body.sheet["inventory"]:
                if isinstance(it, dict) and isinstance(it.get("slug"), str):
                    it["slug"] = hidden.get(it["slug"], it["slug"])
        sheet = parse(body.sheet, look, old)
        if role not in GM and [c.model_dump() for c in sheet.classes] != [c.model_dump() for c in old.classes]:
            raise HTTPException(403, "players change classes and levels through Level up; GMs can edit them directly")
        if role not in GM and (sheet.advances, sheet.choices) != (old.advances, old.choices):
            raise HTTPException(403, "players take increases, feats and choices through Level up; GMs can correct them")
        if role not in GM:                        # racial bonuses can't be switched on twice (T6.24)
            sheet = sheet.model_copy(update={"base_abilities": old.base_abilities})
        elif sheet.base_abilities != old.base_abilities:
            # a GM switches the sheet to base scores (or back): convert so the numbers stay put (review K5)
            from dmsuite.rules5e import classes as C
            sheet = Sheet.model_validate({**sheet.model_dump(), **C.rebase(sheet, look, sheet.base_abilities)})
        if ch.version != body.version:                # stale first, so the player is told to reload (review P6)
            raise HTTPException(409, "someone else changed this sheet; reload it and try again")
        if role not in GM and (sheet.xp, sheet.levels_granted) != (old.xp, old.levels_granted):
            raise HTTPException(403, "XP and granted levels come from the GM")       # T4.10
        # spent class resources and inspiration move only through their routes (T6.18, T6.20)
        sheet = sheet.model_copy(update={"class_resources_used": old.class_resources_used,
                                         "inspiration": old.inspiration})
        sheet = settle(sheet, derived(sheet, look), new=False)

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
        return full(ch, look, role in GM)

    class AdvanceIn(BaseModel):
        abilities: dict[str, int] = {}
        feat: str | None = Field(None, max_length=64)

    class ChoiceIn(BaseModel):
        feature: str = Field(min_length=1, max_length=80)
        choice: str = Field(min_length=1, max_length=80)

    class FillAdvance(BaseModel):
        cls: str = Field(min_length=1, max_length=64)
        level: int = Field(ge=1, le=20)
        abilities: dict[str, int] = {}
        feat: str | None = Field(None, max_length=64)

    class LevelUp(BaseModel):
        cls: str
        version: int
        subclass: str | None = None
        advance: AdvanceIn | None = None                    # T6.23: an increase or a feat at an ASI level
        choices: list[ChoiceIn] = Field([], max_length=20)  # T6.25: the level's named choices
        spells: list[str] = Field([], max_length=10)        # T6.25: new spells learned with the level

    def plan_level(ch: Character, cls: str, look: Lookup, subclass: str | None = None,
                   body: "LevelUp | None" = None) -> dict:
        from dmsuite.rules5e import classes as C
        from dmsuite.rules5e import levelup as LU
        sheet = Sheet.model_validate(ch.sheet)
        if look.get("class", cls) is None:
            raise HTTPException(422, f"unknown class {cls!r}")
        before = derived(sheet, look)
        own = before["own_abilities"]                       # what an item lends doesn't count for good (T7.2)
        if before["level"] >= 20:
            raise HTTPException(422, "already level 20")
        current = [c.cls for c in sheet.classes]
        if cls not in current:
            problems = LU.multiclass_problems(own, current, cls, look)
            if problems:
                raise HTTPException(422, "can't multiclass: " + "; ".join(problems))
        classes = [c.model_copy() for c in sheet.classes]
        entry = next((c for c in classes if c.cls == cls), None)
        if entry is None:
            entry = type(classes[0])(cls=cls, level=1)
            classes.append(entry)
        else:
            entry.level += 1
        sub_at = LU.subclass_level(cls, look)
        needs_sub = sub_at is not None and entry.level == sub_at and not entry.subclass
        if needs_sub and subclass:
            if not subclass_belongs(look, cls, subclass):
                raise HTTPException(422, f"{subclass!r} isn't a {cls} subclass")
            entry.subclass = subclass
        asi = LU.asi_at(cls, entry.level, look)
        update: dict = {"classes": [c.model_dump() for c in classes]}
        if body is not None:
            picked = body.advance is not None and (body.advance.abilities or body.advance.feat)
            if picked and not asi:
                raise HTTPException(422, f"{cls} level {entry.level} has no ability score improvement")
            if asi:                 # a level with an improvement always records one, owed until picked (review K1)
                adv = {"cls": cls, "level": entry.level, "abilities": body.advance.abilities,
                       **({"feat": body.advance.feat} if body.advance.feat else {})} if picked else \
                    {"cls": cls, "level": entry.level, "pending": True}
                update["advances"] = [*[a.model_dump() for a in sheet.advances], adv]
            if body.choices:
                update["choices"] = [*[c.model_dump() for c in sheet.choices],
                                     *[{"cls": cls, "level": entry.level, **c.model_dump()} for c in body.choices]]
            if body.spells:
                update["spells"] = [*[sp.model_dump() for sp in sheet.spells],
                                    *[{"slug": slug, "cls": cls} for slug in body.spells]]
        try:                                  # re-validate the whole sheet: class count, total level, choices
            after_sheet = Sheet.model_validate({**sheet.model_dump(), **update})
            if body is not None:
                check_choices(after_sheet, look, sheet)
        except ValidationError as e:
            raise HTTPException(422, "; ".join(x["msg"] for x in e.errors()))
        except SheetError as e:
            raise HTTPException(422, str(e))
        after = derived(after_sheet, look)
        mode, _ = A.mode_of(app.state.campaign_meta(ch.campaign_id))
        limits_before, limits_after = before["spell_limits"].get(cls), after["spell_limits"].get(cls)
        spells = None
        if limits_after:
            was = limits_before or {"max": 0, "cantrips_max": 0}
            new_known = (limits_after["max"] or 0) - (was.get("max") or 0) if limits_after["kind"] == "known" else \
                (2 if cls == "wizard" else 0)                                  # a wizard copies two a level
            spells = {"cls": cls, "kind": limits_after["kind"], "new_spells": max(0, new_known),
                      "new_cantrips": max(0, limits_after["cantrips_max"] - (was.get("cantrips_max") or 0)),
                      "max_level": limits_after["max_level"]}
        feats = []
        if asi:
            for slug, d in look.all("feat"):
                short = C.prereq_problems(d, own)
                inc = d.get("ability_increase")
                feats.append({"slug": slug, "name": d.get("name", slug), "ok": not short,
                              "why": f"needs {' and '.join(short)}" if short else "", "increase": inc or None,
                              "desc": C._desc(d.get("desc"))[:3]})
        return {"sheet": after_sheet, "advancement": A.readiness(before["level"], sheet.xp, sheet.levels_granted, mode), "entry": entry, "new_level": after["level"], "class_level": entry.level,
                "hp_gain": after["max_hp"] - before["max_hp"], "pb_change": after["pb"] - before["pb"],
                "slots_before": before["slots"], "slots_after": after["slots"],
                "asi": asi, "feats": feats, "abilities": own,
                "features": LU.features_at(cls, entry.level, entry.subclass or subclass, look),
                "choices": C.open_choices(entry, entry.level, sheet.choices, look, after_sheet), "spells": spells,
                "needs_subclass": needs_sub, "subclass_options": LU.subclass_options(cls, look) if needs_sub else []}

    @r.get("/{char_id}/level-up")
    def preview(cid: int, char_id: int, cls: str, subclass: str | None = None, user: User = Depends(current_user)):
        ch, _ = load(cid, char_id, user)
        plan = plan_level(ch, cls, lookup(cid), subclass)
        return {k: v for k, v in plan.items() if k not in ("sheet", "entry")}

    @r.post("/{char_id}/level-up")
    async def apply_level(cid: int, char_id: int, body: LevelUp, user: User = Depends(current_user)):
        ch, role = load(cid, char_id, user, write=True)
        look = lookup(cid)
        plan = plan_level(ch, body.cls, look, body.subclass, body)
        if plan["needs_subclass"] and not body.subclass:
            options = ", ".join(sorted(o["slug"] for o in plan["subclass_options"]))
            raise HTTPException(422, f"pick a subclass for {body.cls}: {options}")
        sheet = plan["sheet"]
        hp = sheet.hp.model_copy(update={"current": (sheet.hp.current or 0) + plan["hp_gain"]})
        # a milestone level the GM granted is used up by taking it (T4.10); levelling isn't locked (P4-D10)
        sheet = sheet.model_copy(update={"hp": hp, "levels_granted": max(0, sheet.levels_granted - 1)})
        sheet = settle(sheet, derived(sheet, look), new=False)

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
        return full(row, look, role in GM)

    @r.post("/{char_id}/advances")
    async def fill_advance(cid: int, char_id: int, body: FillAdvance, user: User = Depends(current_user)):
        """Fill an improvement a level left owed (review K1), checked as at level-up. Only an owed one."""
        look = lookup(cid)

        def fn(sheet, d, role):
            i = next((i for i, a in enumerate(sheet.advances) if a.pending and a.cls == body.cls
                      and a.level == body.level), None)
            if i is None:
                raise HTTPException(409, f"{sheet.name} has no improvement owed at {body.cls} level {body.level}")
            if not (body.abilities or body.feat):
                raise HTTPException(422, "pick an increase or a feat")
            advances = [a.model_dump() for a in sheet.advances]
            advances[i] = {"cls": body.cls, "level": body.level, "abilities": body.abilities,
                           **({"feat": body.feat} if body.feat else {})}
            try:
                after = Sheet.model_validate({**sheet.model_dump(), "advances": advances})
                check_choices(after, look, sheet)
            except ValidationError as e:
                raise HTTPException(422, "; ".join(x["msg"] for x in e.errors()))
            except SheetError as e:
                raise HTTPException(422, str(e))
            what = (look.get("feat", body.feat) or {}).get("name", body.feat) if body.feat else \
                " and ".join(f"+{n} {a.upper()}" for a, n in body.abilities.items())
            return after, f"{sheet.name} takes {what} at {body.cls} level {body.level}"
        return await play(cid, char_id, user, fn)

    # --- the sheet in play (T6.17, T6.18, T6.20): server-side changes, each with a line in the log --------------
    def note(s, cid: int, actor: int, char_id: int, text: str, extra: dict | None = None) -> dict:
        from dmsuite.table.events import append, as_dict
        return as_dict(append(s, cid, actor, "note", {"text": text, "char": char_id, **(extra or {})}, "all"))

    async def play(cid: int, char_id: int, user: User, fn) -> dict:
        """Load the sheet in the write, let `fn(sheet, derived)` return (sheet after, log text), save it with
        a version bump and the token notices, and log the text for the table."""
        ch, role = load(cid, char_id, user, write=True)
        look = lookup(cid)

        def save(s):
            row = s.get(Character, char_id)
            try:
                sheet = Sheet.model_validate(row.sheet)
            except ValidationError:
                raise HTTPException(409, f"{row.name}'s sheet doesn't validate; fix it on the sheet first")
            got = fn(sheet, derived(sheet, look), role)
            after, text = got[0], got[1]
            more = got[2] if len(got) > 2 else None       # more of the same write (a cast's save, T6.70)
            after = settle(after, derived(after, look), new=False)

            def change():
                row.sheet, row.name, row.version = after.model_dump(), after.name, row.version + 1
            evs = app.state.character_changed(s, cid, user.id, char_id, change)
            if isinstance(text, dict):                    # a log line with more than words (T6.72)
                evs.append(note(s, cid, user.id, char_id, text["text"], text.get("extra")))
            elif text:
                evs.append(note(s, cid, user.id, char_id, text))
            if more is not None:
                evs += more(s)
            return row, evs
        row, evs = await db.write(save)
        for ev in evs:
            await app.state.hub.broadcast(cid, ev)
        return full(row, look, role in GM)

    class Spend(BaseModel):
        action: Literal["spend", "restore"]
        amount: int = Field(1, ge=1, le=200)

    @r.post("/{char_id}/resources/{rid}")
    async def resource(cid: int, char_id: int, rid: str, body: Spend, user: User = Depends(current_user)):
        """Spend or restore uses of a derived class resource (T6.18): never below zero or above the maximum."""
        def fn(sheet, d, role):
            row = next((x for x in d["class_resources"] if x["id"] == rid), None)
            if row is None:
                raise HTTPException(404, f"{sheet.name} has no {rid}")
            used = dict(sheet.class_resources_used)
            n = body.amount
            if row["max"] is None:                                   # unlimited: a use is only logged
                verb = "uses" if body.action == "spend" else "gets back"
                return sheet, f"{sheet.name} {verb} {row['name']}"
            if body.action == "spend":
                if row["left"] < n:
                    raise HTTPException(409, f"{sheet.name} has none of {row['name']} left" if not row["left"] else
                                        f"{sheet.name} has {row['left']} of {row['name']} left, not {n}")
                used[rid] = row["used"] + n
            else:
                if row["used"] < n:
                    raise HTTPException(409, f"{row['name']} is already full" if not row["used"] else
                                        f"only {row['used']} of {row['name']} is used")
                used[rid] = row["used"] - n
            left = row["max"] - used[rid]
            unit = f" {row['unit']}" if row.get("unit") and n > 1 else ""
            what = f"{n}{unit} of {row['name']}" if n > 1 or row.get("unit") else row["name"]
            verb = "uses" if body.action == "spend" else "gets back"
            return sheet.model_copy(update={"class_resources_used": used}), \
                f"{sheet.name} {verb} {what} ({left} of {row['max']} left)"
        return await play(cid, char_id, user, fn)

    class UseCharges(BaseModel):
        index: int = Field(ge=0, le=199)
        slug: str = Field(max_length=64)
        use: int = Field(ge=-999, le=999)                    # below zero gives charges back

    @r.post("/{char_id}/charges")
    async def charges(cid: int, char_id: int, body: UseCharges, user: User = Depends(current_user)):
        """Use an item's charges or give them back (T7.5): never past either end. `slug` makes sure the item is
        still the one at that place in the list."""
        if body.use == 0:
            raise HTTPException(422, "use at least one charge")

        def fn(sheet, d, role):
            it = sheet.inventory[body.index] if body.index < len(sheet.inventory) else None
            if it is None or it.slug != body.slug:
                raise HTTPException(409, "the inventory changed; reload the sheet and try again")
            ch = next((x["charges"] for x in d["items"] if x["index"] == body.index and x.get("charges")), None)
            if ch is None:
                raise HTTPException(409, f"{it.name} has no charges")
            n, used = abs(body.use), ch["used"] + body.use
            if used > ch["max"]:
                raise HTTPException(409, f"{it.name} has {ch['left'] or 'no'} charge{'' if ch['left'] == 1 else 's'} left")
            if used < 0:
                raise HTTPException(409, f"{it.name} is already full" if not ch["used"] else
                                    f"only {ch['used']} of {it.name}'s charges are used")
            inv = [x.model_copy(update={"charges_used": used}) if i == body.index else x
                   for i, x in enumerate(sheet.inventory)]
            what = f"{n} charge{'s' if n != 1 else ''} of {it.name} ({ch['max'] - used} of {ch['max']} left)"
            return sheet.model_copy(update={"inventory": inv}), f"{sheet.name} {'uses' if body.use > 0 else 'gets back'} {what}"
        return await play(cid, char_id, user, fn)

    def dawn(s, cid: int, actor: int, dawns: int) -> list:
        """Inside a write: spent charges come back, once for each dawn the clock passed (T7.5)."""
        look, evs = None, []
        rng = app.state.party_rng or random.SystemRandom()
        for row in s.scalars(select(Character).where(Character.campaign_id == cid)):
            if not any(x.get("charges_used") for x in row.sheet.get("inventory") or [] if isinstance(x, dict)):
                continue
            look = look or lookup(cid)
            try:
                sheet = Sheet.model_validate(row.sheet)
                d = derive(sheet, look)
            except Exception:                              # a sheet that can't be read doesn't stop the clock
                continue
            inv, back = list(sheet.inventory), []
            for x in d["items"]:
                ch = x.get("charges")
                if not ch or not ch["used"]:
                    continue
                left = IR.after_dawns(ch["used"], ch["recharge"], dawns, rng)
                if left != ch["used"]:
                    inv[x["index"]] = inv[x["index"]].model_copy(update={"charges_used": left})
                    n = ch["used"] - left
                    back.append(f"{inv[x['index']].name} regains {n} charge{'s' if n != 1 else ''}")
            if back:
                after = sheet.model_copy(update={"inventory": inv})

                def change():
                    row.sheet, row.version = after.model_dump(), row.version + 1
                evs += app.state.character_changed(s, cid, actor, row.id, change)
                evs.append(note(s, cid, actor, row.id, f"At dawn, {sheet.name}'s " + ", ".join(back)))
        return evs
    app.state.dawn = dawn

    class UseManeuver(BaseModel):
        key: str | None = Field(None, min_length=8, max_length=64)

    class SpentAlready(Exception):
        """A maneuver use the server has taken already, by its key."""

    # the uses each character has made lately, by the key the page gave the tap (review R6)
    maneuver_keys: dict[int, list[str]] = {}

    @r.post("/{char_id}/maneuvers/{slug}")
    async def maneuver(cid: int, char_id: int, slug: str, body: UseManeuver | None = Body(None),
                       user: User = Depends(current_user)):
        """Use a picked maneuver (T6.74): one die of the resource it spends, refused with none left. The sheet
        adds the die to the roll it goes on. The page sends one `key` for one use, and the same key again (a double
        tap, or a try after a lost answer) spends nothing more and answers with the sheet as it is (review R6)."""
        key = body.key if body else None
        took = []

        def fn(sheet, d, role):
            if key is not None and key in maneuver_keys.get(char_id, []):
                raise SpentAlready
            m = next((x for x in d["maneuvers"] if x["slug"] == slug), None)
            if m is None:
                raise HTTPException(404, f"{sheet.name} has no maneuver {slug!r}")
            row = next((x for x in d["class_resources"] if x["id"] == m["resource"]), None)
            if row is None or (row["max"] is not None and row["left"] < 1):
                raise HTTPException(409, f"{sheet.name} has no {m['resource_name']} left")
            used = dict(sheet.class_resources_used)
            if row["max"] is not None:
                used[row["id"]] = row["used"] + 1
            left = "" if row["max"] is None else f", {row['max'] - used[row['id']]} of {row['max']} left"
            die = f"a {m['die']} from {row['name']}" if m["die"] else row["name"]
            if key is not None:
                maneuver_keys[char_id] = [*maneuver_keys.get(char_id, []), key][-20:]
                took.append(key)
            return sheet.model_copy(update={"class_resources_used": used}), f"{sheet.name} uses {m['name']} ({die}{left})"
        try:
            return await play(cid, char_id, user, fn)
        except SpentAlready:
            ch, role = load(cid, char_id, user, write=True)
            return full(ch, lookup(cid), role in GM)
        except Exception:
            if took:                                    # the write failed after the key was noted: nothing was spent
                maneuver_keys[char_id] = [k for k in maneuver_keys[char_id] if k != key]
            raise

    @r.get("/{char_id}/targets")
    def cast_targets(cid: int, char_id: int, user: User = Depends(current_user)):
        """The tokens a spell from this sheet may be aimed at: those the caller sees on the caster's scene (R7)."""
        _, role = load(cid, char_id, user, write=True)
        with db.session() as s:
            return app.state.cast_tokens(s, cid, user.id, role in GM, char_id)

    class Inspire(BaseModel):
        action: Literal["grant", "spend"]

    @r.post("/{char_id}/inspiration")
    async def inspiration(cid: int, char_id: int, body: Inspire, user: User = Depends(current_user)):
        """The GM grants inspiration; the player (or a GM) spends it (T6.20)."""
        def fn(sheet, d, role):
            if body.action == "grant":
                if role not in GM:
                    raise HTTPException(403, "inspiration comes from the GM")
                if sheet.inspiration:
                    raise HTTPException(409, f"{sheet.name} already has inspiration")
                return sheet.model_copy(update={"inspiration": True}), f"{sheet.name} gains inspiration"
            if not sheet.inspiration:
                raise HTTPException(409, f"{sheet.name} has no inspiration to spend")
            return sheet.model_copy(update={"inspiration": False}), f"{sheet.name} spends inspiration"
        return await play(cid, char_id, user, fn)

    async def cast_spell(cid: int, user_id: int, msg: dict) -> list[dict]:
        """The table's cast command (T6.17): spend the slot, set concentration and save the sheet. Returns the
        rolls to make (one per beam, ray or target), or none when the log line says it all. Players cast
        for their own characters, GMs for any (the same rule as a sheet edit). `targets` (T6.70) are token ids
        the caster can see; a save spell asks their save in the same write, so a refused target spends no slot."""
        from types import SimpleNamespace
        char_id, slug = msg.get("char"), msg.get("spell")
        if type(char_id) is not int or not isinstance(slug, str) or len(slug) > 64:
            raise HTTPException(422, "a cast needs char (a character id) and spell (a slug)")
        level, pact, ritual = msg.get("level"), msg.get("pact") is True, msg.get("ritual") is True
        mode = msg.get("mode") or None
        if mode not in (None, "adv", "dis"):
            raise HTTPException(422, "a roll mode is adv or dis")
        targets = msg.get("targets")
        if targets is not None and not (isinstance(targets, list) and len(targets) <= SR.AREA_MAX and all(
                type(x) is int and 0 < x < 2**31 for x in targets)):
            raise HTTPException(422, f"targets are up to {SR.AREA_MAX} token ids")
        look = lookup(cid)
        out = {}

        def fn(sheet, d, role):
            try:
                after, rolls, text, stopped, aim = P.plan_cast(sheet, d, look, slug, level, pact, ritual, targets,
                                                              msg.get("grows"), msg.get("other") is not True)
            except P.CastError as e:
                raise HTTPException(409, str(e))
            if mode and not any(r["d20"] for r in rolls):
                raise HTTPException(422, "advantage and disadvantage go on a spell attack")
            for r in rolls:                      # the table reloads only this sheet (review S9)
                r["extra"]["spell"]["char"] = char_id
            out["rolls"] = rolls
            gm = role in GM

            def more(s):
                if not targets:
                    return []
                ids = list(dict.fromkeys(targets))
                mine = app.state.cast_from(s, cid, user_id, gm, char_id, ids)      # seen, or refused (T6.70)
                for r in rolls:
                    if mine is not None and r["card"]["kind"] == "attack":
                        r["card"]["from"] = mine
                sv = aim["save"]
                return app.state.spell_save(s, cid, user_id, ids, sv, gm) if sv else []
            # with rolls, their cards are the log line; a dropped concentration still gets a line of its own.
            # The note carries the spell, and any damage that comes later (T6.72), for its Roll damage button.
            spell = {**aim["spell"], "char": char_id}
            if not rolls:
                line = text + (f"; {sheet.name} stops concentrating on {stopped}" if stopped else "")
                return after, {"text": line, "extra": {"spell": spell}}, more
            return after, (f"{sheet.name} stops concentrating on {stopped}" if stopped else None), more
        try:
            await play(cid, char_id, SimpleNamespace(id=user_id), fn)
        except HTTPException as e:
            if e.status_code == 403 and "owner" in str(e.detail):
                raise HTTPException(403, "only the character's player or a GM casts its spells")
            raise
        return out.get("rolls", [])
    app.state.cast_spell = cast_spell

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
