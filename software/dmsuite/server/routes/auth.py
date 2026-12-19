"""Account routes: one-time bootstrap, invite registration, login, logout, me."""
from datetime import datetime, timezone

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from dmsuite.server.auth import (DUMMY_HASH, RateLimiter, check_password, client_key, current_user,
                                 hash_password, make_token)
from dmsuite.storage.models import Invite, Membership, User
from dmsuite.table.events import append, as_dict

USERNAME = r"^[A-Za-z0-9_\-]{3,32}$"


class Credentials(BaseModel):
    username: str = Field(pattern=USERNAME)
    password: str = Field(min_length=8, max_length=200)

    @field_validator("password")
    @classmethod
    def _fits_bcrypt(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("passwords are limited to 72 bytes (about 72 plain letters)")
        return v


class Login(BaseModel):
    username: str = Field(max_length=32)
    password: str = Field(max_length=200)


class Register(Credentials):
    invite: str = Field(max_length=64)


def as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def check_invite(s, code: str) -> Invite:
    """Read-only checks: the invite exists, is unused and unexpired, and its creator may still give it."""
    inv = s.get(Invite, code[:64])
    if inv is None:
        raise HTTPException(400, "unknown invite")
    if inv.used_by is not None:
        raise HTTPException(400, "invite already used")
    if as_utc(inv.expires) < datetime.now(timezone.utc):
        raise HTTPException(400, "invite expired")
    creator = s.scalar(select(Membership).where(Membership.user_id == inv.created_by,
                                                Membership.campaign_id == inv.campaign_id))
    if creator is None or creator.role not in ("dm", "codm") or (inv.role == "codm" and creator.role != "dm"):
        raise HTTPException(400, "this invite is no longer valid")
    return inv


def use_invite(s, code: str, user_id: int) -> tuple[Membership, dict]:
    """Inside a write: check the invite, mark it used, add the membership. An existing member keeps
    their role; an invite never changes it. Returns the membership and a `member.joined` event for the GMs,
    so the DM's page can show who has arrived (T6.15)."""
    inv = check_invite(s, code)
    m = s.scalar(select(Membership).where(Membership.user_id == user_id, Membership.campaign_id == inv.campaign_id))
    if m is not None:
        raise HTTPException(400, f"you're already in this campaign as {m.role}")
    inv.used_by = user_id
    m = Membership(user_id=user_id, campaign_id=inv.campaign_id, role=inv.role)
    s.add(m)
    s.flush()
    name = s.get(User, user_id).username
    ev = as_dict(append(s, inv.campaign_id, user_id, "member.joined",
                        {"user_id": user_id, "username": name, "role": inv.role}, "gm"))
    return m, ev


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api")
    settings = app.state.settings
    failures = RateLimiter(settings.login_rate_limit)        # failed logins, per address and per username
    signups = RateLimiter("10/minute")                        # bootstrap and register attempts, per address
    db = app.state.db

    def token_for(user: User) -> dict:
        return {"token": make_token(app, user.id, user.token_epoch), "username": user.username}

    @r.get("/auth/status")
    def status():
        with db.session() as s:
            return {"needs_bootstrap": s.scalar(select(func.count(User.id))) == 0}

    @r.post("/auth/bootstrap")
    def bootstrap_admin(body: Credentials, request: Request):
        signups.check(client_key(request))
        with db.session() as s:
            if s.scalar(select(func.count(User.id))):
                raise HTTPException(403, "already set up")
        hashed = hash_password(body.password, settings.bcrypt_rounds)      # off the writer thread

        def create(s):
            if s.scalar(select(func.count(User.id))):
                raise HTTPException(403, "already set up")
            u = User(username=body.username, password_hash=hashed, is_admin=True)
            s.add(u)
            s.flush()
            return u
        return token_for(db.write_sync(create))

    @r.post("/auth/register")
    async def register(body: Register, request: Request):
        signups.check(client_key(request))
        with db.session() as s:                                   # cheap checks first, without the writer
            check_invite(s, body.invite)
            if s.scalar(select(User).where(func.lower(User.username) == body.username.lower())):
                raise HTTPException(409, "username taken")
        hashed = await asyncio.to_thread(hash_password, body.password, settings.bcrypt_rounds)

        def create(s):
            if s.scalar(select(User).where(func.lower(User.username) == body.username.lower())):
                raise HTTPException(409, "username taken")
            u = User(username=body.username, password_hash=hashed)
            s.add(u)
            s.flush()
            m, ev = use_invite(s, body.invite, u.id)
            return u, m.campaign_id, ev
        u, cid, ev = await db.write(create)
        await app.state.hub.broadcast(cid, ev)
        return token_for(u)

    @r.post("/auth/login")
    def login(body: Login, request: Request):
        keys = (f"ip:{client_key(request)}", f"user:{body.username.lower()}")
        if failures.blocked(*keys):
            raise HTTPException(429, "too many failed attempts; wait a minute")
        with db.session() as s:
            u = s.scalar(select(User).where(func.lower(User.username) == body.username.lower()))
        ok = check_password(body.password, u.password_hash if u else DUMMY_HASH) and u is not None
        if not ok:
            failures.hit(*keys)
            raise HTTPException(401, "wrong username or password")
        return token_for(u)

    @r.post("/auth/logout")
    async def logout(user: User = Depends(current_user)):
        def bump(s):
            s.get(User, user.id).token_epoch += 1
        await db.write(bump)
        app.state.hub.drop_user(user.id, "you logged out")
        return {"ok": True}

    @r.get("/me")
    def me(user: User = Depends(current_user)):
        return {"id": user.id, "username": user.username, "is_admin": user.is_admin}

    @r.post("/invites/{code}/accept")
    async def accept(code: str, user: User = Depends(current_user)):
        m, ev = await db.write(lambda s: use_invite(s, code, user.id))
        await app.state.hub.broadcast(m.campaign_id, ev)
        return {"campaign_id": m.campaign_id, "role": m.role}

    return r
