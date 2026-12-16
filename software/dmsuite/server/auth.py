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


def token_claims(app, token: str) -> dict | None:
    try:
        return jwt.decode(token, signing_secret(app), algorithms=[ALGO])
    except JWTError:
        return None


def user_from_token(app, token: str) -> User | None:
    claims = token_claims(app, token)
    try:
        uid, ep = int(claims["sub"]), int(claims["ep"])
    except (TypeError, KeyError, ValueError):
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


LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}

# A bcrypt hash of a random string, checked on unknown usernames so a miss takes as long as a hit.
DUMMY_HASH = bcrypt.hashpw(secrets.token_bytes(16), bcrypt.gensalt(4)).decode()


def client_key(request: Request) -> str:
    """The real client address. Behind a Cloudflare Tunnel every request arrives from cloudflared on this
    machine, and the visitor's address is in CF-Connecting-IP; it's trusted only from a loopback peer."""
    peer = request.client.host if request.client else "?"
    forwarded = request.headers.get("cf-connecting-ip", "").strip()
    if peer in LOOPBACK and forwarded:
        return forwarded[:64]
    return peer


class RateLimiter:
    """Sliding windows per key, e.g. "5/minute". `blocked` checks without counting; `hit` counts."""

    UNITS = {"second": 1, "minute": 60, "hour": 3600}

    def __init__(self, spec: str):
        n, unit = spec.split("/")
        self.limit, self.window = int(n), self.UNITS[unit.strip().rstrip("s")]
        self.hits: dict[str, deque] = defaultdict(deque)

    def _trim(self, key: str) -> deque:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if not q:
            del self.hits[key]
            q = self.hits[key]
        return q

    def blocked(self, *keys: str) -> bool:
        return any(len(self._trim(k)) >= self.limit for k in keys)

    def hit(self, *keys: str) -> None:
        for k in keys:
            self._trim(k).append(time.monotonic())

    def check(self, key: str) -> None:
        """Count an attempt and refuse when over the limit (used where every attempt counts)."""
        if self.blocked(key):
            raise HTTPException(429, "too many attempts; wait a minute")
        self.hit(key)
