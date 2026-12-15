"""Account routes: one-time bootstrap, invite registration, login, logout, me."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from dmsuite.server.auth import (RateLimiter, check_password, current_user, hash_password, make_token)
from dmsuite.storage.models import Campaign, Invite, Membership, User

USERNAME = r"^[A-Za-z0-9_\-]{3,32}$"


class Credentials(BaseModel):
    username: str = Field(pattern=USERNAME)
    password: str = Field(min_length=8, max_length=200)


class Login(BaseModel):
    username: str = Field(max_length=32)
    password: str = Field(max_length=200)


class Register(Credentials):
    invite: str = Field(max_length=64)


def as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def use_invite(s, code: str, user_id: int) -> Membership:
    """Inside a write: check the invite, mark it used, add or update the membership."""
    inv = s.get(Invite, code)
    if inv is None:
        raise HTTPException(400, "unknown invite")
    if inv.used_by is not None:
        raise HTTPException(400, "invite already used")
    if as_utc(inv.expires) < datetime.now(timezone.utc):
        raise HTTPException(400, "invite expired")
    inv.used_by = user_id
    m = s.scalar(select(Membership).where(Membership.user_id == user_id, Membership.campaign_id == inv.campaign_id))
    if m is None:
        m = Membership(user_id=user_id, campaign_id=inv.campaign_id, role=inv.role)
        s.add(m)
    else:
        m.role = inv.role
    return m


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api")
    limiter = RateLimiter(app.state.settings.login_rate_limit)
    db = app.state.db

    def token_for(user: User) -> dict:
        return {"token": make_token(app, user.id, user.token_epoch), "username": user.username}

    @r.get("/auth/status")
    def status():
        with db.session() as s:
            return {"needs_bootstrap": s.scalar(select(func.count(User.id))) == 0}

    @r.post("/auth/bootstrap")
    def bootstrap_admin(body: Credentials):
        def create(s):
            if s.scalar(select(func.count(User.id))):
                raise HTTPException(403, "already set up")
            u = User(username=body.username, password_hash=hash_password(body.password, app.state.settings.bcrypt_rounds), is_admin=True)
            s.add(u)
            s.flush()
            return u
        return token_for(db.write_sync(create))

    @r.post("/auth/register")
    def register(body: Register):
        def create(s):
            if s.scalar(select(User).where(func.lower(User.username) == body.username.lower())):
                raise HTTPException(409, "username taken")
            u = User(username=body.username, password_hash=hash_password(body.password, app.state.settings.bcrypt_rounds))
            s.add(u)
            s.flush()
            use_invite(s, body.invite, u.id)
            return u
        return token_for(db.write_sync(create))

    @r.post("/auth/login")
    def login(body: Login, request: Request):
        limiter.check(request.client.host if request.client else "?")
        with db.session() as s:
            u = s.scalar(select(User).where(func.lower(User.username) == body.username.lower()))
        if u is None or not check_password(body.password, u.password_hash):
            raise HTTPException(401, "wrong username or password")
        return token_for(u)

    @r.post("/auth/logout")
    def logout(user: User = Depends(current_user)):
        def bump(s):
            s.get(User, user.id).token_epoch += 1
        db.write_sync(bump)
        return {"ok": True}

    @r.get("/me")
    def me(user: User = Depends(current_user)):
        return {"id": user.id, "username": user.username, "is_admin": user.is_admin}

    @r.post("/invites/{code}/accept")
    def accept(code: str, user: User = Depends(current_user)):
        m = db.write_sync(lambda s: use_invite(s, code, user.id))
        return {"campaign_id": m.campaign_id, "role": m.role}

    return r
