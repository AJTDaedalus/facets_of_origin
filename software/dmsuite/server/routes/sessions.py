"""Sessions (T4.1, DECISIONS P4-D1): numbered game nights, one running at a time per campaign. Events written
while one runs carry its number (`table.events.append`), so the session record can cut the log by session."""
from datetime import datetime, timezone
from pathlib import Path

import yaml
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from dmsuite.codex.calendar import Calendar, today_of
from dmsuite.server.auth import current_user
from dmsuite.server.routes.campaigns import ANY, require_role
from dmsuite.storage.models import Campaign, GameSession, User
from dmsuite.table.events import GM_ROLES, append, as_dict

MAX_NUMBER = 9999


class NewSession(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    number: int | None = Field(None, ge=1, le=MAX_NUMBER)


class Rename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


def as_json(g: GameSession, gm: bool) -> dict:
    out = {"number": g.number, "title": g.title, "status": g.status,
           "started": g.started.isoformat() if g.started else None,
           "ended": g.ended.isoformat() if g.ended else None,
           "date_start": g.date_start, "date_end": g.date_end}
    if gm:
        out["plan"] = g.plan
    return out


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/campaigns/{cid}/sessions")
    db = app.state.db

    def calendar_of(s, cid: int) -> Calendar:
        c = s.get(Campaign, cid)
        try:
            meta = yaml.safe_load((Path(c.folder) / "campaign.yaml").read_text()) or {}
        except (OSError, yaml.YAMLError, AttributeError):
            meta = {}
        return Calendar.from_config(meta.get("calendar") if isinstance(meta, dict) else None)

    def date_now(s, cid: int) -> str:
        return "-".join(map(str, today_of(s, cid, calendar_of(s, cid))))

    def find(s, cid: int, n: int) -> GameSession:
        g = s.scalar(select(GameSession).where(GameSession.campaign_id == cid, GameSession.number == n))
        if g is None:
            raise HTTPException(404, "no such session")
        return g

    async def write(fn):
        try:
            return await db.write(fn)
        except IntegrityError:
            raise HTTPException(409, "another session is running, or that number is taken") from None

    @r.get("")
    def listing(cid: int, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        with db.session() as s:
            rows = s.scalars(select(GameSession).where(GameSession.campaign_id == cid)
                             .order_by(GameSession.number)).all()
            return [as_json(g, m.role in GM_ROLES) for g in rows]

    @r.post("")
    async def create(cid: int, body: NewSession, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)

        def save(s):
            n = body.number
            if n is None:
                n = (s.scalar(select(func.max(GameSession.number)).where(GameSession.campaign_id == cid)) or 0) + 1
                if n > MAX_NUMBER:
                    raise HTTPException(409, "no session numbers left")
            elif s.scalar(select(GameSession.id).where(GameSession.campaign_id == cid, GameSession.number == n)):
                raise HTTPException(409, f"session {n} already exists")
            g = GameSession(campaign_id=cid, number=n, title=body.title.strip())
            s.add(g)
            s.flush()
            return as_json(g, True)
        return await write(save)

    @r.patch("/{n}")
    async def rename(cid: int, n: int, body: Rename, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)

        def save(s):
            g = find(s, cid, n)
            g.title = body.title.strip()
            return as_json(g, True)
        return await write(save)

    @r.delete("/{n}")
    async def delete(cid: int, n: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)

        def save(s):
            g = find(s, cid, n)
            if g.status != "planned":
                raise HTTPException(409, "only a session that hasn't started can be deleted")
            s.delete(g)
            return {"deleted": n}
        return await write(save)

    @r.post("/{n}/start")
    async def start(cid: int, n: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)

        def save(s):
            g = find(s, cid, n)
            if g.status != "planned":
                raise HTTPException(409, f"session {n} is {g.status}")
            other = s.scalar(select(GameSession.number).where(GameSession.campaign_id == cid,
                                                              GameSession.status == "running"))
            if other is not None:
                raise HTTPException(409, f"session {other} is still running")
            g.status, g.started, g.date_start = "running", datetime.now(timezone.utc), date_now(s, cid)
            s.flush()                                    # so the event below belongs to this session
            ev = append(s, cid, user.id, "session.started", {"number": n, "title": g.title}, "all")
            return as_json(g, True), as_dict(ev)
        out, ev = await write(save)
        await app.state.hub.broadcast(cid, ev)
        return out

    @r.post("/{n}/end")
    async def end(cid: int, n: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)

        def save(s):
            g = find(s, cid, n)
            if g.status != "running":
                raise HTTPException(409, f"session {n} isn't running")
            ev = append(s, cid, user.id, "session.ended", {"number": n, "title": g.title}, "all")
            g.status, g.ended, g.date_end = "ended", datetime.now(timezone.utc), date_now(s, cid)
            return as_json(g, True), as_dict(ev)
        out, ev = await write(save)
        await app.state.hub.broadcast(cid, ev)
        return out

    return r
