"""Compendium routes: SRD search and entries for any logged-in user (campaign packs come with T1.3)."""
from fastapi import APIRouter, Depends, HTTPException, Query

from dmsuite.compendium.index import LICENCE_TEXT
from dmsuite.rules5e import spell_rules as SR
from dmsuite.server.auth import current_user
from dmsuite.storage.models import User


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/compendium")

    def comp():
        return app.state.compendium

    @r.get("")
    def search(q: str = Query("", max_length=200), kind: str | None = None, limit: int = 50,
               cr_min: float | None = None, cr_max: float | None = None, type: str | None = None,
               level: int | None = None, school: str | None = None, cls: str | None = Query(None, alias="class"),
               rarity: str | None = None, category: str | None = None, user: User = Depends(current_user)):
        return comp().search(q, kind=kind, limit=limit, cr_min=cr_min, cr_max=cr_max, type=type, level=level,
                             school=school, cls=cls, rarity=rarity, category=category)

    @r.get("/licence")
    def licence(user: User = Depends(current_user)):
        return {"text": LICENCE_TEXT}

    @r.get("/{kind}/{slug}")
    def entry(kind: str, slug: str, user: User = Depends(current_user)):
        e = comp().get(kind, slug)
        if e is None:
            raise HTTPException(404, "no such entry")
        return e

    return r


def build_campaign(app) -> APIRouter:
    """Campaign-scoped compendium: the SRD plus that campaign's private packs (TASKS T1.3)."""
    from pathlib import Path

    from fastapi import Path as PathParam
    from pydantic import BaseModel

    from dmsuite.compendium.packs import (KINDS, PACK_NAME, SLUG, PackFileError, PackStore, entry_warnings,
                                          search_merged, validate, write_entry)
    from dmsuite.server.config import REPO_ROOT, is_inside
    from dmsuite.server.routes.campaigns import ANY, require_role
    from dmsuite.storage.models import Campaign

    r = APIRouter(prefix="/api/campaigns/{cid}")
    store = PackStore()
    app.state.packs = store

    def folder_of(cid: int) -> Path:
        with app.state.db.session() as s:
            c = s.get(Campaign, cid)
        if c is None:
            raise HTTPException(404, "no such campaign")
        return Path(c.folder)

    def ready(cid: int) -> Path:
        folder = folder_of(cid)
        store.ensure(cid, folder)
        return folder

    @r.get("/compendium")
    def search(cid: int, q: str = Query("", max_length=200), kind: str | None = None, limit: int = 50,
               cr_min: float | None = None, cr_max: float | None = None, type: str | None = None,
               level: int | None = None, school: str | None = None, cls: str | None = Query(None, alias="class"),
               rarity: str | None = None, category: str | None = None, level_max: int | None = None,
               shared: bool = False, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        ready(cid)
        # `shared` leaves out packs only GMs read, for a GM picking something for a sheet, which can't use them (T7.18)
        return search_merged(app.state.compendium, store, cid, q, limit=limit, gm=m.role in ("dm", "codm") and not shared,
                             kind=kind, cr_min=cr_min,
                             cr_max=cr_max, type=type, level=level, school=school, cls=cls, rarity=rarity,
                             category=category, level_max=level_max)

    @r.get("/compendium/{kind}/{slug}")
    def entry(cid: int, kind: str, slug: str, caster: int | None = Query(None, ge=0, le=30),
              slot: int | None = Query(None, ge=1, le=9),
              user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        ready(cid)
        e = store.index.get(kind, slug, campaign_id=cid, gm=m.role in ("dm", "codm")) or app.state.compendium.get(kind, slug)
        if e is None:
            raise HTTPException(404, "no such entry")
        if kind == "spell" and caster is not None and isinstance(e.get("data"), dict):
            e = {**e, "cast": SR.at_level(slug, e["data"], caster, slot)}    # for a stat block's Cast (review R13)
        return e

    @r.get("/packs")
    def packs(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, ("dm", "codm"))
        ready(cid)
        return store.status.get(cid, [])

    class EntryBody(BaseModel):
        name: str
        data: dict

    def editable(cid: int, user: User, pack: str, kind: str, slug: str) -> Path:
        require_role(app, user, cid, ("dm", "codm"))
        if not PACK_NAME.fullmatch(pack):
            raise HTTPException(400, "pack names are lowercase letters, digits, dashes and underscores")
        if kind not in KINDS:
            raise HTTPException(400, f"unknown kind {kind!r}")
        if not SLUG.fullmatch(slug):
            raise HTTPException(400, "slugs are lowercase letters, digits and dashes")
        folder = folder_of(cid)
        if is_inside(folder, REPO_ROOT):
            raise HTTPException(409, "this campaign's folder is inside the public repo and is read-only")
        return folder

    @r.put("/packs/{pack}/entries/{kind}/{slug}")
    def put_entry(cid: int, pack: str, kind: str, slug: str, body: EntryBody, user: User = Depends(current_user)):
        folder = editable(cid, user, pack, kind, slug)
        entry, err = validate({"kind": kind, "slug": slug, "name": body.name, "data": body.data}, "entry")
        if err:
            raise HTTPException(422, err)
        stored = {"kind": kind, "slug": slug, "name": entry["name"], "data": body.data}
        try:
            write_entry(store, folder, pack, stored, kind, slug)
        except PackFileError as e:
            raise HTTPException(409, str(e))
        store.ensure(cid, folder)
        return {"ok": True, "warnings": entry_warnings(stored, "entry")}

    @r.delete("/packs/{pack}/entries/{kind}/{slug}")
    def delete_entry(cid: int, pack: str, kind: str, slug: str, user: User = Depends(current_user)):
        folder = editable(cid, user, pack, kind, slug)
        try:
            write_entry(store, folder, pack, None, kind, slug)
        except PackFileError as e:
            raise HTTPException(409, str(e))
        store.ensure(cid, folder)
        return {"ok": True}

    return r
