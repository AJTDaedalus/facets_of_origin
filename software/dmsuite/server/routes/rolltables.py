"""Roll tables (T4.5, DECISIONS P4-D3): list, read and roll the campaign's tables, GM only.

Pack tables are read from `tables/**/*.yaml` in the campaign folder, book tables from the setting book in
place, and SRD tables from the bundled rule sections. A roll is a `table.rolled` event, secret to the GMs
unless the GM shows it; a secret roll can be shown to the table afterwards.
"""
import json
import threading

from starlette.concurrency import run_in_threadpool
from pathlib import Path

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from dmsuite.compendium.index import DATA_DIR
from dmsuite.server.auth import current_user
from dmsuite.server.config import is_inside
from dmsuite.server.routes.campaigns import require_role
from dmsuite.storage.models import Campaign, Event, User
from dmsuite.table import rolltables as RT
from dmsuite.table.events import GM_ROLES, append, as_dict

MAX_PACK_TABLES = 500
MAX_FILE = 512 * 1024


def srd_tables() -> list[RT.RollTable]:
    rules = json.loads((DATA_DIR / "5e-SRD-Rules.json").read_text(encoding="utf-8"))
    out = []
    for r in rules:
        desc = r.get("desc") or ""
        if "|" in desc:
            out += RT.from_markdown(desc, f"srd/{r['index']}", r["name"], "srd")
    return out


def public(res: dict) -> dict:
    """What players see of a roll."""
    return {k: res.get(k) for k in ("table", "die", "roll", "text")}


class RollBody(BaseModel):
    id: str = Field(min_length=1, max_length=400)
    show: bool = False


class ShowBody(BaseModel):
    seq: int = Field(ge=1)


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/campaigns/{cid}/rolltables")
    db = app.state.db
    lock = threading.Lock()
    srd: list = []
    pack_cache: dict = {}            # cid -> (signature, tables)
    book_cache: dict = {}            # cid -> (snapshot, tables)

    def forget(cid: int) -> None:
        with lock:
            pack_cache.pop(cid, None)
            book_cache.pop(cid, None)
    app.state.forget_campaign.append(forget)

    def folder(cid: int) -> Path:
        with db.session() as s:
            c = s.get(Campaign, cid)
        if c is None:
            raise HTTPException(404, "no such campaign")
        return Path(c.folder).resolve()

    def pack_tables(cid: int) -> list:
        root = folder(cid)
        base = root / "tables"
        files = []
        if base.is_dir() and is_inside(base.resolve(), root):
            for p in sorted(base.rglob("*.yaml"))[:MAX_PACK_TABLES]:
                # a link that leads out of the campaign folder is skipped, file or folder
                if p.is_file() and is_inside(p.resolve(), root) and not p.name.startswith("."):
                    files.append(p)
        sig = tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in files)
        with lock:
            hit = pack_cache.get(cid)
            if hit and hit[0] == sig:
                return hit[1]
        out = []
        for p in files:
            tid = "pack/" + p.relative_to(base).with_suffix("").as_posix()
            try:
                if p.stat().st_size > MAX_FILE:
                    raise ValueError("the file is over 512 KB")
                data = yaml.safe_load(p.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, ValueError, yaml.YAMLError, RecursionError, MemoryError) as e:
                # a deeply nested file raises RecursionError in the YAML parser (review R4)
                t = RT.RollTable(id=tid, name=p.stem, source="pack", die="pick", broken=True)
                t.problems.append(f"{p.name} can't be read: {(str(e).splitlines() or [type(e).__name__])[0]}")
                out.append(t)
                continue
            out.append(RT.from_yaml(data, tid))
        with lock:
            pack_cache[cid] = (sig, out)
        return out

    def book_tables(cid: int) -> list:
        try:
            b = app.state.codex_book(cid)
        except HTTPException:
            return []
        snap = b.snap
        with lock:
            hit = book_cache.get(cid)
            if hit and hit[0] is snap:
                return hit[1]
        out = []
        for path, e in snap.entries.items():
            if "|" not in e.body:
                continue
            st: dict = {}
            for seg in e.segments:            # a table inside a :::secret block is marked secret (review R9)
                text = seg[1] if seg[0] == "text" else seg[2]
                out += RT.from_markdown(text, f"book/{path}", e.title, "book", state=st, secret=seg[0] == "secret")
        with lock:
            book_cache[cid] = (snap, out)
        return out

    def library(cid: int) -> RT.Library:
        if not srd:
            with lock:
                if not srd:
                    srd.extend(srd_tables())
        return RT.Library(pack_tables(cid) + book_tables(cid) + srd)
    app.state.rolltables = library

    @r.get("")
    def listing(cid: int, q: str = Query("", max_length=200), user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)
        words = q.casefold().split()
        rows = [t.summary() for t in library(cid).tables.values()]
        return [x for x in rows if all(w in x["name"].casefold() or w in x["id"].casefold() for w in words)]

    def roll_now(cid: int, tid: str) -> dict:
        try:
            return library(cid).roll(tid)
        except KeyError:
            raise HTTPException(404, "no such table") from None
        except RT.TableError as e:
            raise HTTPException(409, str(e)) from None
    # reading files and rolling run off the event loop, so a heavy table can't stall the sockets (review R2)
    app.state.roll_table = lambda cid, tid: run_in_threadpool(roll_now, cid, tid)

    @r.post("/roll")
    async def roll(cid: int, body: RollBody, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)
        res = await app.state.roll_table(cid, body.id)
        full = {k: res[k] for k in ("id", "table", "source", "die", "roll", "text", "nested", "problems")}
        # players get the result only: the problems and nested rolls can name GM-only tables (review R1)
        payload = {**full, "shown": False} if not body.show else {**public(full), "shown": True}
        ev = await db.write(lambda s: as_dict(append(s, cid, user.id, "rolltable.rolled", payload,
                                                     "all" if body.show else "gm")))
        await app.state.hub.broadcast(cid, ev)
        return {**full, "shown": body.show, "seq": ev["seq"]}

    @r.post("/show")
    async def show(cid: int, body: ShowBody, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)

        def save(s):
            e = s.scalar(select(Event).where(Event.campaign_id == cid, Event.seq == body.seq))
            if e is None or e.type != "rolltable.rolled":
                raise HTTPException(404, "no such table roll")
            if e.audience != "gm" or (e.payload or {}).get("shown_as"):
                raise HTTPException(409, "that roll is already shown")
            p = dict(e.payload)
            e.payload = {**p, "shown_as": True}
            return as_dict(append(s, cid, user.id, "rolltable.rolled",
                                  {**public(p), "shown": True, "of": body.seq}, "all"))
        ev = await db.write(save)
        await app.state.hub.broadcast(cid, ev)
        return {"seq": ev["seq"]}

    @r.get("/{tid:path}")
    def one(cid: int, tid: str, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)
        t = library(cid).tables.get(tid)
        if t is None:
            raise HTTPException(404, "no such table")
        return t.as_json()

    return r
