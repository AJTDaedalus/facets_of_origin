"""Accounts: bcrypt password hashes, HS256 JWTs signed with a secret kept in the database, and a
per-user epoch so logout ends every session (DESIGN D-S8)."""
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import Depends, HTTPException, Request
from jose import JWTError, jwt

from dmsuite.storage.models import KeyValue, User

ALGO = "HS256"


def hash_password(password: str, rounds: int = 12) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds)).decode()


def check_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def signing_secret(app) -> str:
    """Created once and stored, so tokens survive a restart."""
    cached = getattr(app.state, "jwt_secret", None)
    if cached:
        return cached
    db = app.state.db

    def get_or_make(s):
        kv = s.get(KeyValue, "jwt_secret")
        if kv is None:
            kv = KeyValue(key="jwt_secret", value=secrets.token_hex(32))
            s.add(kv)
        return kv.value
    app.state.jwt_secret = db.write_sync(get_or_make)
    return app.state.jwt_secret


def make_token(app, user_id: int, epoch: int, hours: float | None = None) -> str:
    hours = app.state.settings.token_hours if hours is None else hours
    exp = datetime.now(timezone.utc) + timedelta(hours=hours)
    return jwt.encode({"sub": str(user_id), "ep": epoch, "exp": exp}, signing_secret(app), algorithm=ALGO)


def user_from_token(app, token: str) -> User | None:
    try:
        claims = jwt.decode(token, signing_secret(app), algorithms=[ALGO])
        uid, ep = int(claims["sub"]), int(claims["ep"])
    except (JWTError, KeyError, ValueError):
        return None
    with app.state.db.session() as s:
        user = s.get(User, uid)
    if user is None or user.token_epoch != ep:
        return None
    return user


def current_user(request: Request) -> User:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(401, "not logged in")
    user = user_from_token(request.app, header[7:].strip())
    if user is None:
        raise HTTPException(401, "invalid or expired token")
    return user


def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "admin only")
    return user


class RateLimiter:
    """A sliding window per client address, e.g. "5/minute"."""

    UNITS = {"second": 1, "minute": 60, "hour": 3600}

    def __init__(self, spec: str):
        n, unit = spec.split("/")
        self.limit, self.window = int(n), self.UNITS[unit.strip().rstrip("s")]
        self.hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise HTTPException(429, "too many attempts; wait a minute")
        q.append(now)
