"""Rests, loot and advancement (TASKS T4.8–T4.10; P4-D5, P4-D6, P4-D7, P4-D10).

The GM calls rests, awards loot and XP, and grants milestone levels for chosen PCs. Each change goes through
the sheet with a version bump and the token notices a sheet edit sends, and each award is an event for the
session record. During a short rest the players spend hit dice one at a time, rolled here.
"""
import json
import random
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select

from dmsuite.rules5e import advancement as A
from dmsuite.rules5e import rests as RS
from dmsuite.rules5e.sheet import Lookup, Sheet, derive, settle
from dmsuite.server.auth import current_user
from dmsuite.server.routes.campaigns import ANY, require_role
from dmsuite.storage.models import Campaign, Character, KeyValue, User
from dmsuite.table.events import append, as_dict

GM = ("dm", "codm")
REST_MINUTES = {"short": 60, "long": 8 * 60}
RARITIES = ("common", "uncommon", "rare", "very rare", "legendary", "artifact")
MAX_PCS = 12

CharIds = list[int]


class RestBody(BaseModel):
    kind: Literal["short", "long"]
    chars: CharIds = Field(min_length=1, max_length=MAX_PCS)


class HitDieBody(BaseModel):
    char: int
    die: Literal["d4", "d6", "d8", "d10", "d12"]


class ParseBody(BaseModel):
    lines: list[str] = Field([], max_length=200)
    encounter: str | None = Field(None, max_length=64)


class MagicBody(BaseModel):
    rarity: str = Field(max_length=20)


class AwardItem(BaseModel):
    name: str = Field(min_length=1, max_length=A.MAX_NAME)
    qty: int = Field(1, ge=1, le=A.MAX_QTY)
    notes: str = Field("", max_length=500)
    slug: str | None = Field(None, max_length=64)         # T7.1: the entry a found item is
    to: int


class AwardBody(BaseModel):
    coins: dict[Literal["cp", "sp", "ep", "gp", "pp"], int] = {}
    split: CharIds = Field([], max_length=MAX_PCS)
    items: list[AwardItem] = Field([], max_length=100)


class XPBody(BaseModel):
    chars: CharIds = Field(min_length=1, max_length=MAX_PCS)
    amount: int | None = Field(None, ge=1, le=10**6)
    encounter: str | None = Field(None, max_length=64)


class MilestoneBody(BaseModel):
    chars: CharIds = Field(min_length=1, max_length=MAX_PCS)


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/campaigns/{cid}")
    db = app.state.db
    app.state.party_rng = None                  # tests put a fixed generator here

    def rng() -> random.Random:
        return app.state.party_rng or random.SystemRandom()

    def lookup(cid: int) -> Lookup:
        with db.session() as s:
            c = s.get(Campaign, cid)
        app.state.packs.ensure(cid, Path(c.folder))
        return Lookup(app.state.compendium, app.state.packs, cid)

    def mode(cid: int) -> tuple[str, str | None]:
        return A.mode_of(app.state.campaign_meta(cid))

    def chars_of(s, cid: int, ids) -> list[Character]:
        ids = list(dict.fromkeys(ids))
        rows = {c.id: c for c in s.scalars(select(Character).where(Character.id.in_(ids)))}
        missing = [i for i in ids if i not in rows or rows[i].campaign_id != cid]
        if missing:
            raise HTTPException(404, f"no character {missing[0]} in this campaign")
        return [rows[i] for i in ids]

    def sheet_of(ch: Character) -> Sheet:
        try:
            return Sheet.model_validate(ch.sheet)
        except ValidationError:
            raise HTTPException(409, f"{ch.name}'s sheet doesn't validate; fix it on the sheet first")

    def store(s, cid: int, actor: int, ch: Character, sheet: Sheet, look: Lookup) -> list:
        """Save a sheet the server changed, with a version bump and the token notices (as an edit does)."""
        sheet = settle(sheet, derive(sheet, look), new=False)

        def change():
            ch.sheet, ch.name, ch.version = sheet.model_dump(), sheet.name, ch.version + 1
        return app.state.character_changed(s, cid, actor, ch.id, change)

    async def emit(cid: int, evs: list) -> None:
        for ev in evs:
            await app.state.hub.broadcast(cid, ev)

    # --- the open short rest (KV rest:{cid}) ---------------------------------------------------------------------
    def rest_key(cid: int) -> str:
        return f"rest:{cid}"

    def open_rest(s, cid: int) -> dict | None:
        kv = s.get(KeyValue, rest_key(cid))
        try:
            v = json.loads(kv.value) if kv and kv.value else None
        except ValueError:
            return None
        ok = isinstance(v, dict) and isinstance(v.get("chars"), list) and all(type(i) is int for i in v["chars"])
        return v if ok else None                                       # review P10

    def set_rest(s, cid: int, value: dict | None) -> None:
        kv = s.get(KeyValue, rest_key(cid))
        text = json.dumps(value) if value else ""
        if kv is None:
            s.add(KeyValue(key=rest_key(cid), value=text))
        else:
            kv.value = text

    # --- overview --------------------------------------------------------------------------------------------------
    @r.get("/party")
    def party(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        look = lookup(cid)
        m, problem = mode(cid)
        with db.session() as s:
            rows = s.scalars(select(Character).where(Character.campaign_id == cid).order_by(Character.name)).all()
            rest = open_rest(s, cid)
        pcs = []
        for ch in rows:
            try:
                sh = Sheet.model_validate(ch.sheet)
            except ValidationError:
                pcs.append({"id": ch.id, "name": ch.name, "broken": True})
                continue
            d = derive(sh, look)
            pcs.append({"id": ch.id, "name": ch.name, "owner": ch.owner_id, "level": d["level"],
                        "hp": sh.hp.current, "max_hp": d["max_hp"], "hit_dice_left": RS.hit_dice_left(sh, d),
                        "ac": d["ac"], "passives": d["passives"], "coins": sh.currency, **A.readiness(d["level"], sh.xp, sh.levels_granted, m)})
        return {"mode": m, "problem": problem, "pcs": pcs, "rest": rest}

    # --- T4.8 rests ------------------------------------------------------------------------------------------------
    @r.post("/rest")
    async def rest(cid: int, body: RestBody, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        look = lookup(cid)
        cal = app.state.calendar_of(cid)

        def save(s):
            evs, notes = [], []
            chars = chars_of(s, cid, body.chars)
            for ch in chars:
                sh = sheet_of(ch)
                d = derive(sh, look)
                after, note = (RS.long_rest if body.kind == "long" else RS.short_rest)(sh, d)
                if after != sh:
                    evs += store(s, cid, user.id, ch, after, look)
                notes.append({"id": ch.id, "name": ch.name, **note})
            evs += app.state.leave_combat(s, cid, user.id, {c.id for c in chars})
            if body.kind == "long":
                evs += app.state.monsters_long_rest(s, cid, user.id)
                app.state.travel_rested(s, cid)                       # a new day's march (T7.10)
            else:                        # recharge actions and "after a short or long rest" uses (T6.62)
                evs += app.state.monsters_short_rest(s, cid, user.id)
            # a new rest closes the last short rest; a short rest opens one for its PCs' hit dice
            set_rest(s, cid, {"kind": "short", "chars": [n["id"] for n in notes if n["benefit"]]}
                     if body.kind == "short" else None)
            tevs, today = app.state.advance_in(s, cid, user.id, cal, REST_MINUTES[body.kind], f"{body.kind} rest")
            ev = as_dict(append(s, cid, user.id, "rest.taken", {
                "kind": body.kind, "minutes": REST_MINUTES[body.kind],
                "chars": [{k: n[k] for k in ("id", "name", "benefit", "reason") if k in n} for n in notes]}, "all"))
            return evs + tevs + [ev], notes, today
        evs, notes, today = await db.write(save)
        await emit(cid, evs)
        return {"kind": body.kind, "chars": notes, "today": today}

    @r.get("/rest")
    def rest_state(cid: int, user: User = Depends(current_user)):
        """The open short rest, with hit dice left for the PCs this user may spend for."""
        m = require_role(app, user, cid, ANY)
        look = lookup(cid)
        with db.session() as s:
            cur = open_rest(s, cid)
            if not cur:
                return {"open": False, "chars": []}
            rows = [c for c in s.scalars(select(Character).where(Character.id.in_(cur["chars"])))
                    if c.campaign_id == cid]
        out = []
        for ch in rows:
            mine = m.role in GM or ch.owner_id == user.id
            row = {"id": ch.id, "name": ch.name, "mine": mine}
            if mine:
                try:
                    sh = Sheet.model_validate(ch.sheet)
                    d = derive(sh, look)
                    row.update(hp=sh.hp.current, max_hp=d["max_hp"], hit_dice_left=RS.hit_dice_left(sh, d))
                except ValidationError:
                    row["broken"] = True
            out.append(row)
        return {"open": True, "kind": cur.get("kind", "short"), "chars": out}

    @r.post("/rest/hit-die")
    async def hit_die(cid: int, body: HitDieBody, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        look = lookup(cid)

        def save(s):
            cur = open_rest(s, cid)
            if not cur or body.char not in cur.get("chars", []):
                raise HTTPException(409, "hit dice are spent during a short rest the GM has called")
            (ch,) = chars_of(s, cid, [body.char])
            if m.role not in GM and ch.owner_id != user.id:
                raise HTTPException(403, "only the character's player or a GM spends its hit dice")
            sh = sheet_of(ch)
            try:
                after, note = RS.spend_hit_die(sh, derive(sh, look), body.die, rng=rng())
            except RS.RestError as e:
                raise HTTPException(409, str(e))
            evs = store(s, cid, user.id, ch, after, look)
            ev = as_dict(append(s, cid, user.id, "rest.hit_die", {
                "char": ch.id, "name": ch.name, "die": note["die"], "roll": note["roll"], "con": note["con"],
                "healed": note["healed"]}, "all"))
            return evs + [ev], note
        evs, note = await db.write(save)
        await emit(cid, evs)
        return note

    @r.post("/rest/finish")
    async def finish(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)

        def save(s):
            if not open_rest(s, cid):
                raise HTTPException(409, "no short rest is open")
            set_rest(s, cid, None)
            return as_dict(append(s, cid, user.id, "rest.finished", {}, "all"))
        await emit(cid, [await db.write(save)])
        return {"ok": True}

    # --- T4.9 loot -------------------------------------------------------------------------------------------------
    @r.post("/loot/parse")
    def parse(cid: int, body: ParseBody, user: User = Depends(current_user)):
        """Turn lines of loot (typed, from a roll, or an encounter's `loot:` list) into a parcel."""
        require_role(app, user, cid, GM)
        lines = list(body.lines)
        if body.encounter:
            enc = app.state.encounter(cid, body.encounter)
            if enc is None:
                raise HTTPException(404, "no such encounter")
            if "error" in enc:
                raise HTTPException(409, enc["error"])
            lines += enc.get("loot", [])
        coins, items = {}, []
        lookup(cid)                                         # load the campaign's packs
        for line in lines:
            got = A.parse_loot_line(line)
            if got is None:
                continue
            if "coins" in got:
                coins = A.add_coins(coins, got["coins"])
            else:
                slug = magic_named(cid, got["item"]["name"])      # a found magic item knows what it is (T7.1)
                items.append({**got["item"], **({"slug": slug} if slug else {})})
        return {"coins": coins, "items": items}

    def magic_named(cid: int, name: str) -> str | None:
        """The slug of the magic item with this name (case ignored), a pack's before the SRD's."""
        for comp, where in ((app.state.packs.index, "campaign_id = ?"), (app.state.compendium, "campaign_id IS NULL")):
            with comp.lock:
                row = comp.db.execute("SELECT slug FROM entry WHERE kind = 'magic-item' AND lower(name) = ? AND " + where
                                      + " ORDER BY slug", (name.strip().lower(), *(() if where.endswith("NULL") else (cid,)))).fetchone()
            if row:
                return row[0]
        return None

    def magic_items(cid: int, rarity: str) -> list[dict]:
        found: dict[str, dict] = {}
        for comp, where in ((app.state.compendium, "campaign_id IS NULL"), (app.state.packs.index, "campaign_id = ?")):
            with comp.lock:
                rows = comp.db.execute(f"SELECT slug, name, data, source FROM entry WHERE kind = 'magic-item' AND {where}",
                                       () if where.endswith("NULL") else (cid,)).fetchall()
            for slug, name, raw, source in rows:
                try:
                    rar = json.loads(raw).get("rarity")
                except ValueError:
                    continue
                rar = rar.get("name") if isinstance(rar, dict) else rar
                if isinstance(rar, str) and rar.strip().lower() == rarity:
                    found[slug] = {"slug": slug, "name": name, "source": source, "rarity": rarity}
        return sorted(found.values(), key=lambda x: x["slug"])

    @r.post("/loot/magic-item")
    def magic_item(cid: int, body: MagicBody, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        rarity = body.rarity.strip().lower()
        if rarity not in RARITIES:
            raise HTTPException(422, "rarity is one of " + ", ".join(RARITIES))
        lookup(cid)                                         # load the campaign's packs
        pool = magic_items(cid, rarity)
        if not pool:
            raise HTTPException(404, f"no {rarity} magic items in the SRD or this campaign's packs")
        return {**pool[rng().randrange(len(pool))], "pool": len(pool)}

    @r.post("/loot/award")
    async def award(cid: int, body: AwardBody, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        if any(v < 0 or v > 10**9 for v in body.coins.values()):
            raise HTTPException(422, "coins are 0 to 1,000,000,000")
        coins = {k: v for k, v in body.coins.items() if v}
        if coins and not body.split:
            raise HTTPException(422, "choose who shares the coins")
        if not coins and not body.items:
            raise HTTPException(422, "the parcel is empty")
        look = lookup(cid)
        each, rest = A.split_coins(coins, len(set(body.split))) if coins else ({}, {})
        if not each and not body.items:                                 # review P4
            raise HTTPException(422, f"the coins don't divide among {len(set(body.split))}; place them by hand")

        for it in body.items:
            if it.slug and not any(app.state.packs.index.get(k, it.slug, campaign_id=cid) or app.state.compendium.get(k, it.slug)
                                   for k in ("magic-item", "equipment")):
                raise HTTPException(422, f"unknown item {it.slug!r}")

        def save(s):
            ids = list(dict.fromkeys([*body.split, *(i.to for i in body.items)]))
            chars = {c.id: c for c in chars_of(s, cid, ids)}
            sheets = {i: sheet_of(c) for i, c in chars.items()}
            got = {i: {"coins": {}, "items": []} for i in ids}
            for i in dict.fromkeys(body.split):
                got[i]["coins"] = each
            for it in body.items:
                got[it.to]["items"].append({"name": it.name.strip(), "qty": it.qty, "notes": it.notes, "slug": it.slug})
            evs, shares = [], []
            for i, g in got.items():
                sh = sheets[i]
                try:
                    after = Sheet.model_validate({**sh.model_dump(), "currency": A.add_coins(sh.currency, g["coins"]),
                                                  "inventory": A.add_items([x.model_dump() for x in sh.inventory],
                                                                           g["items"])})
                except ValidationError:
                    raise HTTPException(422, f"{chars[i].name}'s inventory is full")
                evs += store(s, cid, user.id, chars[i], after, look)
                if g["coins"] or g["items"]:
                    shares.append({"id": i, "name": chars[i].name, "coins": g["coins"],
                                   "items": [{"name": x["name"], "qty": x["qty"]} for x in g["items"]]})
            ev = as_dict(append(s, cid, user.id, "loot.awarded", {"shares": shares}, "all"))
            return evs + [ev], shares
        evs, shares = await db.write(save)
        await emit(cid, evs)
        return {"shares": shares, "remainder": rest}

    # --- T4.10 XP and milestones -------------------------------------------------------------------------------------
    @r.post("/xp")
    async def award_xp(cid: int, body: XPBody, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        m, _ = mode(cid)
        if m != "xp":
            raise HTTPException(409, "this campaign levels by milestones; set advancement: xp in campaign.yaml")
        if (body.amount is None) == (body.encounter is None):
            raise HTTPException(422, "give an amount or an encounter")
        total, source = body.amount, None
        if body.encounter:
            enc = app.state.encounter(cid, body.encounter)
            if enc is None:
                raise HTTPException(404, "no such encounter")
            if "error" in enc:
                raise HTTPException(409, enc["error"])
            total, source = enc["total_xp"], enc["name"]
        ids = list(dict.fromkeys(body.chars))
        each, rest = A.split(total, len(ids))
        look = lookup(cid)

        def save(s):
            evs, out = [], []
            for ch in chars_of(s, cid, ids):
                sh = sheet_of(ch)
                after = sh.model_copy(update={"xp": min(10**7, sh.xp + each)})
                evs += store(s, cid, user.id, ch, after, look)
                level = derive(after, look)["level"]
                out.append({"id": ch.id, "name": ch.name, "gained": each, "xp": after.xp,
                            "ready": A.level_ready(level, after.xp, "xp")})
            # the table hears who gained what; totals stay on the sheets, which only owners and GMs read (review P2)
            ev = as_dict(append(s, cid, user.id, "xp.awarded", {
                "each": each, "encounter": source,
                "chars": [{k: c[k] for k in ("id", "name", "gained", "ready")} for c in out]}, "all"))
            return evs + [ev], out
        evs, out = await db.write(save)
        await emit(cid, evs)
        return {"total": total, "each": each, "remainder": rest, "chars": out}

    @r.post("/milestone")
    async def milestone(cid: int, body: MilestoneBody, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        m, _ = mode(cid)
        if m != "milestone":
            raise HTTPException(409, "this campaign levels by XP; award XP instead")
        look = lookup(cid)

        def save(s):
            evs, out = [], []
            for ch in chars_of(s, cid, body.chars):
                sh = sheet_of(ch)
                if derive(sh, look)["level"] + sh.levels_granted >= 20:
                    raise HTTPException(409, f"{ch.name} can't go past level 20")
                after = sh.model_copy(update={"levels_granted": sh.levels_granted + 1})
                evs += store(s, cid, user.id, ch, after, look)
                out.append({"id": ch.id, "name": ch.name, "levels_granted": after.levels_granted})
            ev = as_dict(append(s, cid, user.id, "level.granted", {"chars": out}, "all"))
            return evs + [ev], out
        evs, out = await db.write(save)
        await emit(cid, evs)
        return {"chars": out}

    return r
