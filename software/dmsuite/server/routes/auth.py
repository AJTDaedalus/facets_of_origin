"""Account routes: one-time bootstrap, invite registration, login, logout, me, a password change, and the
one-time reset links a DM makes for a member (T6.40)."""
from datetime import datetime, timezone

import asyncio
import hashlib

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from dmsuite.server.auth import (DUMMY_HASH, RateLimiter, check_password, client_key, current_user,
                                 hash_password, make_token)
from dmsuite.storage.models import Invite, Membership, PasswordReset, User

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


def fits_bcrypt(v: str) -> str:
    if len(v.encode("utf-8")) > 72:
        raise ValueError("passwords are limited to 72 bytes (about 72 plain letters)")
    return v


class NewPassword(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(min_length=8, max_length=200)
    _fits = field_validator("new")(classmethod(lambda cls, v: fits_bcrypt(v)))


class ResetLookup(BaseModel):
    code: str = Field(max_length=100)


class ResetBody(BaseModel):
    code: str = Field(max_length=100)
    password: str = Field(min_length=8, max_length=200)
    _fits = field_validator("password")(classmethod(lambda cls, v: fits_bcrypt(v)))


def reset_hash(code: str) -> str:
    """Reset links are stored only as this hash (T6.40)."""
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def reset_problem(s, creator_id: int | None, uid: int, cid: int) -> tuple[int, str] | None:
    """Whether `creator_id` may reset `uid`'s password through campaign `cid` (P6-D10), as (status, reason), or
    None if they may. The same rules run when a link is made and, inside the write, when it is used, since the
    facts can change in the link's 48 hours (review G2): the creator still runs `cid` as its DM, the target is
    still a member, isn't an admin, and plays nowhere the creator doesn't run."""
    runs = set(s.scalars(select(Membership.campaign_id).where(Membership.user_id == creator_id,
                                                             Membership.role == "dm"))) if creator_id else set()
    if cid not in runs:
        return 403, "only the DM can make a reset link"
    theirs = set(s.scalars(select(Membership.campaign_id).where(Membership.user_id == uid)))
    if cid not in theirs:
        return 404, "not a member"
    target = s.get(User, uid)
    if target.is_admin or theirs - runs:
        # it doesn't say which: that the member plays at another table is that table's business (review G7)
        return 409, "only the server's admin can reset this account's password"
    return None


def drop_resets(s, uid: int) -> None:
    """Delete a user's unused reset links: their role or memberships changed, so a link made before that might
    no longer be one the DM could make now (review G2)."""
    for row in s.scalars(select(PasswordReset).where(PasswordReset.user_id == uid, PasswordReset.used.is_(None))):
        s.delete(row)


def live_reset(s, code: str) -> PasswordReset:
    """A reset link that can still be used, or a readable refusal."""
    row = s.scalar(select(PasswordReset).where(PasswordReset.token_hash == reset_hash(code[:100])))
    if row is None:
        raise HTTPException(400, "this reset link isn't valid; ask your DM for a new one")
    if row.used is not None:
        raise HTTPException(400, "this reset link was already used; ask your DM for a new one")
    if as_utc(row.expires) < datetime.now(timezone.utc):
        raise HTTPException(400, "this reset link has expired; ask your DM for a new one")
    if row.created_by == row.user_id or reset_problem(s, row.created_by, row.user_id, row.campaign_id):
        raise HTTPException(400, "this reset link isn't valid any more; ask your DM for a new one")
    return row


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
    their role; an invite never changes it. Returns the membership and, for a new one, a `member` notice for
    the GMs' sockets so the DM's page can show who has arrived (T6.15). The notice isn't stored: joining
    isn't something that happened at the table."""
    inv = check_invite(s, code)
    m = s.scalar(select(Membership).where(Membership.user_id == user_id, Membership.campaign_id == inv.campaign_id))
    if m is not None:
        raise HTTPException(400, f"you're already in this campaign as {m.role}")
    inv.used_by = user_id
    drop_resets(s, user_id)
    m = Membership(user_id=user_id, campaign_id=inv.campaign_id, role=inv.role)
    s.add(m)
    name = s.get(User, user_id).username
    return m, {"type": "member", "user_id": user_id, "username": name, "role": inv.role}


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api")
    settings = app.state.settings
    failures = RateLimiter(settings.login_rate_limit)        # failed logins, per address and per username
    signups = RateLimiter("10/minute")                        # bootstrap and register attempts, per address
    resets = RateLimiter("20/minute")                         # reset-link lookups and uses, per address (G9)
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
        app.state.hub.tell_gms(cid, ev)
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

    @r.post("/auth/password")
    async def change_password(body: NewPassword, user: User = Depends(current_user)):
        """Change your own password (T6.40). Every other session ends; the reply carries a fresh login."""
        keys = (f"user:{user.username.lower()}",)
        if failures.blocked(*keys):
            raise HTTPException(429, "too many failed attempts; wait a minute")
        ok = await asyncio.to_thread(check_password, body.current, user.password_hash)
        if not ok:
            failures.hit(*keys)
            raise HTTPException(403, "that isn't your current password")
        hashed = await asyncio.to_thread(hash_password, body.new, settings.bcrypt_rounds)

        def save(s):
            u = s.get(User, user.id)
            u.password_hash, u.token_epoch = hashed, u.token_epoch + 1
            return u
        u = await db.write(save)
        app.state.hub.drop_user(user.id, "your password was changed; sign in again on this device")
        return token_for(u)

    @r.post("/auth/reset/lookup")
    def reset_info(body: ResetLookup, request: Request):
        """Whose link this is. The code goes in the body, so access logs never hold it (review G9)."""
        resets.check(client_key(request))
        with db.session() as s:
            row = live_reset(s, body.code)
            return {"username": s.get(User, row.user_id).username, "expires": as_utc(row.expires).isoformat()}

    @r.post("/auth/reset")
    async def reset(body: ResetBody, request: Request):
        """Set a new password through a DM's one-time link (T6.40): it works once, and ends every session."""
        resets.check(client_key(request))
        with db.session() as s:
            live_reset(s, body.code)
        hashed = await asyncio.to_thread(hash_password, body.password, settings.bcrypt_rounds)

        def save(s):
            row = live_reset(s, body.code)               # again inside the write, so a link works only once
            row.used = datetime.now(timezone.utc)
            u = s.get(User, row.user_id)
            u.password_hash, u.token_epoch = hashed, u.token_epoch + 1
            return u
        u = await db.write(save)
        app.state.hub.drop_user(u.id, "your password was reset; sign in again")
        return token_for(u)

    @r.get("/me")
    def me(user: User = Depends(current_user)):
        return {"id": user.id, "username": user.username, "is_admin": user.is_admin}

    @r.post("/invites/{code}/accept")
    async def accept(code: str, user: User = Depends(current_user)):
        m, ev = await db.write(lambda s: use_invite(s, code, user.id))
        app.state.hub.tell_gms(m.campaign_id, ev)
        return {"campaign_id": m.campaign_id, "role": m.role}

    return r
