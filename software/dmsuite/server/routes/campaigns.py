"""Campaign routes: register a campaign folder, invite by role, manage members, read events."""
import json
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import yaml
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select

from dmsuite.server.auth import admin_user, current_user
from dmsuite.server.config import REPO_ROOT, is_inside
from dmsuite.server.routes.auth import drop_resets, reset_hash, reset_problem
from dmsuite.rules5e.sheet import Macro
from dmsuite.storage.models import (CAMPAIGN_KEYS, Campaign, Explored, Invite, KeyValue, Membership, PasswordReset,
                                     PlayerReveal, Scene, User)
from dmsuite.table.events import PAGE, Viewer, clamp_seq, last_seq, visible_since

INVITE_DAYS = 7
RESET_HOURS = 48


def read_campaign_yaml(folder: Path) -> dict:
    f = folder / "campaign.yaml"
    if not f.is_file():
        raise HTTPException(400, f"no campaign.yaml in {folder}")
    try:
        data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise HTTPException(400, f"campaign.yaml is not valid YAML: {e}") from None
    if not isinstance(data, dict) or not data.get("title") or not data.get("slug"):
        raise HTTPException(400, "campaign.yaml needs a title and a slug")
    return data


def check_folder(app, folder: str) -> tuple[Path, dict]:
    try:
        path = Path(folder).expanduser().resolve()
    except (ValueError, OSError):
        raise HTTPException(400, "that isn't a usable folder path") from None
    roots = app.state.settings.campaign_roots
    if not any(is_inside(path, r) for r in roots):
        raise HTTPException(400, f"{path} is not under a configured campaign root")
    data = read_campaign_yaml(path)
    if is_inside(path, REPO_ROOT) and data.get("private", True) is not False:
        raise HTTPException(400, "a private campaign can't be loaded from inside the public repo")
    return path, data


# Server-wide key: the highest campaign id ever deleted. SQLite hands a deleted top id to the next row, and a
# render, a cache or a queued write may still know the old campaign by it (review Q1-Q3 of 6.10).
RETIRED_ID = "campaign-id-retired"


def next_campaign_id(s) -> int:
    """An id no campaign has had."""
    kv = s.get(KeyValue, RETIRED_ID)
    return max(int(kv.value) if kv else 0, s.scalar(select(func.max(Campaign.id))) or 0) + 1


def retire_campaign_id(s, cid: int) -> None:
    kv = s.get(KeyValue, RETIRED_ID)
    if kv is None:
        s.add(KeyValue(key=RETIRED_ID, value=str(cid)))
    else:
        kv.value = str(max(int(kv.value), cid))


def same_title(typed: str, title: str) -> bool:
    """Whether the typed title is this one; runs of white space count as one, as the page shows them."""
    return " ".join(typed.split()) == " ".join(title.split())


def membership(s, user_id: int, campaign_id: int) -> Membership | None:
    return s.scalar(select(Membership).where(Membership.user_id == user_id, Membership.campaign_id == campaign_id))


def require_role(app, user: User, campaign_id: int, roles: tuple[str, ...]) -> Membership:
    with app.state.db.session() as s:
        m = membership(s, user.id, campaign_id)
    if m is None or m.role not in roles:
        raise HTTPException(403, "not allowed in this campaign")
    return m


ANY = ("dm", "codm", "player", "spectator")


class NewCampaign(BaseModel):
    folder: str


class NewInvite(BaseModel):
    role: Literal["codm", "player", "spectator"]


class DeleteCampaign(BaseModel):
    confirm: str = Field(max_length=10_000)       # the campaign's title, typed (T6.64); titles have no set limit


class RoleChange(BaseModel):
    role: Literal["codm", "player", "spectator"]


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api")
    db = app.state.db

    @r.get("/campaigns")
    def mine(user: User = Depends(current_user)):
        with db.session() as s:
            rows = s.execute(select(Campaign, Membership.role).join(Membership, Membership.campaign_id == Campaign.id)
                             .where(Membership.user_id == user.id).order_by(Campaign.title)).all()
            # campaign cards (T6.15): who plays, and for GMs the folder the campaign lives in
            players: dict[int, list[str]] = {}
            for cid, name in s.execute(select(Membership.campaign_id, User.username)
                                       .join(User, User.id == Membership.user_id)
                                       .where(Membership.campaign_id.in_([c.id for c, _ in rows]),
                                              Membership.role == "player").order_by(User.username)):
                players.setdefault(cid, []).append(name)
        return [{"id": c.id, "slug": c.slug, "title": c.title, "role": role, "players": players.get(c.id, []),
                 **({"folder": c.folder} if role in ("dm", "codm") else {})} for c, role in rows]

    @r.get("/campaigns/available")
    def available(user: User = Depends(admin_user)):
        with db.session() as s:
            taken = {row for row in s.scalars(select(Campaign.folder))}
        out = []
        for root in app.state.settings.campaign_roots:
            if not root.is_dir():
                continue
            for f in sorted(root.iterdir(), key=lambda p: p.name):
                if not is_inside(f, root):                  # a symlink leading out of the root
                    continue
                if (f / "campaign.yaml").is_file() and str(f.resolve()) not in taken:
                    try:
                        data = read_campaign_yaml(f)
                    except HTTPException:
                        continue
                    out.append({"folder": str(f.resolve()), "slug": data["slug"], "title": data["title"]})
        return out

    @r.post("/campaigns")
    def create(body: NewCampaign, user: User = Depends(admin_user)):
        path, data = check_folder(app, body.folder)

        def add(s):
            if s.scalar(select(Campaign).where((Campaign.folder == str(path)) | (Campaign.slug == data["slug"]))):
                raise HTTPException(409, "that campaign is already registered")
            c = Campaign(id=next_campaign_id(s), slug=str(data["slug"]), title=str(data["title"]), folder=str(path))
            s.add(c)
            s.flush()
            s.add(Membership(user_id=user.id, campaign_id=c.id, role="dm"))
            return c
        c = db.write_sync(add)
        return {"id": c.id, "slug": c.slug, "title": c.title}

    @r.get("/campaigns/{cid}")
    def detail(cid: int, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        with db.session() as s:
            c = s.get(Campaign, cid)
            rows = s.execute(select(User.id, User.username, Membership.role)
                             .join(Membership, Membership.user_id == User.id)
                             .where(Membership.campaign_id == cid).order_by(User.username)).all()
            seq = last_seq(s, cid)
        return {"id": c.id, "slug": c.slug, "title": c.title, "role": m.role, "last_seq": seq,
                "members": [{"user_id": uid, "username": name, "role": role} for uid, name, role in rows]}

    @r.get("/campaigns/{cid}/events")
    def events(cid: int, response: Response, since: int = 0, limit: int = PAGE, user: User = Depends(current_user)):
        """One page of events after `since`; the X-Has-More header says whether to ask again."""
        m = require_role(app, user, cid, ANY)
        limit = max(1, min(limit, PAGE))
        with db.session() as s:
            rows = visible_since(s, cid, clamp_seq(since), Viewer(user.id, m.role), limit + 1)
        response.headers["X-Has-More"] = "true" if len(rows) > limit else "false"
        return rows[:limit]

    @r.post("/campaigns/{cid}/invites")
    def invite(cid: int, body: NewInvite, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm"))
        if m.role == "codm" and body.role == "codm":
            raise HTTPException(403, "only the DM can invite a co-DM")
        code = secrets.token_urlsafe(24)
        expires = datetime.now(timezone.utc) + timedelta(days=INVITE_DAYS)
        db.write_sync(lambda s: s.add(Invite(code=code, campaign_id=cid, role=body.role, created_by=user.id,
                                             expires=expires)))
        base = app.state.settings.external_url.rstrip("/")
        return {"code": code, "role": body.role, "expires": expires.isoformat(), "url": f"{base}/#/invite/{code}"}

    @r.patch("/campaigns/{cid}/members/{uid}")
    async def change_role(cid: int, uid: int, body: RoleChange, user: User = Depends(current_user)):
        require_role(app, user, cid, ("dm",))
        if uid == user.id:
            raise HTTPException(400, "the DM can't change their own role")

        def change(s):
            m = membership(s, uid, cid)
            if m is None:
                raise HTTPException(404, "not a member")
            m.role = body.role
            drop_resets(s, uid)
            return s.get(User, uid).username
        name = await db.write(change)
        app.state.hub.refresh_member(cid, uid)
        # the other GMs' member lists hear of it (review P10); a GM made a player no longer does
        app.state.hub.tell_gms(cid, {"type": "member", "user_id": uid, "username": name, "role": body.role})
        return {"ok": True}

    @r.post("/campaigns/{cid}/members/{uid}/reset-link")
    async def reset_link(cid: int, uid: int, user: User = Depends(current_user)):
        """A one-time password reset link for a member (T6.40). The DM passes it on and never sees the password.
        It's refused for an admin, and for someone who is also in a campaign another DM runs, since the link
        would open that campaign too. A newer link replaces an older one."""
        require_role(app, user, cid, ("dm",))
        if uid == user.id:
            raise HTTPException(400, "change your own password from the account menu")
        code = secrets.token_urlsafe(32)
        expires = datetime.now(timezone.utc) + timedelta(hours=RESET_HOURS)

        def make(s):
            problem = reset_problem(s, user.id, uid, cid)
            if problem:
                raise HTTPException(*problem)
            target = s.get(User, uid)
            drop_resets(s, uid)
            s.add(PasswordReset(token_hash=reset_hash(code), user_id=uid, campaign_id=cid, created_by=user.id,
                                expires=expires))
            return target.username
        name = await db.write(make)
        base = app.state.settings.external_url.rstrip("/")
        return {"url": f"{base}/#/reset/{code}", "expires": expires.isoformat(), "username": name,
                "hours": RESET_HOURS}

    # --- saved rolls (T6.43): each member's own, beside the dice box ------------------------------------
    @r.get("/campaigns/{cid}/macros")
    def my_macros(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, ANY)
        with db.session() as s:
            kv = s.get(KeyValue, f"macros:{cid}:{user.id}")
        try:
            got = json.loads(kv.value) if kv else []
        except ValueError:
            got = []
        return got if isinstance(got, list) else []

    @r.put("/campaigns/{cid}/macros")
    async def save_macros(cid: int, body: list[Macro], user: User = Depends(current_user)):
        require_role(app, user, cid, ANY)
        if len(body) > 30:
            raise HTTPException(422, "at most 30 saved rolls")
        out = [m.model_dump() for m in body]

        def save(s):
            key = f"macros:{cid}:{user.id}"
            kv = s.get(KeyValue, key)
            value = json.dumps(out)
            if kv is None:
                s.add(KeyValue(key=key, value=value))
            else:
                kv.value = value
        await db.write(save)
        return out

    @r.delete("/campaigns/{cid}")
    async def delete_campaign(cid: int, body: DeleteCampaign, user: User = Depends(current_user)):
        """Delete a campaign and every row keyed to it (T6.64): its DM, or an admin, with the title typed to
        confirm. The tables with a campaign_id go by their foreign keys, the rows keyed through its scenes
        with them, and its KeyValue rows by their prefixes. Its folder and asset files stay on disk, so it can
        be registered again, empty."""
        with db.session() as s:
            m = membership(s, user.id, cid)
            c = s.get(Campaign, cid)
        if not user.is_admin and (m is None or m.role != "dm"):
            raise HTTPException(403, "only the campaign's DM can delete it")
        if c is None:
            raise HTTPException(404, "no such campaign")
        wrong = HTTPException(422, "type the campaign's title, exactly as it's shown, to delete it")
        if not same_title(body.confirm, c.title):
            raise wrong

        def drop(s):
            gone = s.get(Campaign, cid)          # looked at again here: it may have changed since (review Q3)
            if gone is None:
                raise HTTPException(404, "no such campaign")
            if not same_title(body.confirm, gone.title):
                raise wrong
            retire_campaign_id(s, cid)
            scenes = list(s.scalars(select(Scene.id).where(Scene.campaign_id == cid)))
            if scenes:
                s.execute(delete(Explored).where(Explored.scene_id.in_(scenes)))
            s.execute(delete(KeyValue).where(or_(*[KeyValue.key == f"{p}:{cid}" for p in CAMPAIGN_KEYS],
                                                 *[KeyValue.key.startswith(f"{p}:{cid}:", autoescape=True)
                                                   for p in CAMPAIGN_KEYS])))
            s.delete(gone)                    # every table with a campaign_id goes with it (ON DELETE CASCADE)
        await db.write(drop)
        for conn in list(app.state.hub.rooms.get(cid, ())):
            app.state.hub.close_with(conn, "this campaign has been deleted")
        app.state.packs.forget(cid)
        for forget in app.state.forget_campaign:
            forget(cid)
        return {"ok": True}

    @r.delete("/campaigns/{cid}/members/{uid}")
    async def remove(cid: int, uid: int, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        if uid == user.id and m.role == "dm":
            raise HTTPException(400, "the DM can't leave their own campaign")
        if uid != user.id and m.role != "dm":
            raise HTTPException(403, "only the DM can remove members")

        def drop(s):
            target = membership(s, uid, cid)
            if target is None:
                raise HTTPException(404, "not a member")
            s.delete(target)
            drop_resets(s, uid)
            # what was theirs in this campaign goes too, so being added back starts clean (review G10)
            s.execute(delete(PlayerReveal).where(PlayerReveal.campaign_id == cid, PlayerReveal.user_id == uid))
            kv = s.get(KeyValue, f"macros:{cid}:{uid}")
            if kv is not None:
                s.delete(kv)
        await db.write(drop)
        app.state.hub.refresh_member(cid, uid)
        app.state.hub.tell_gms(cid, {"type": "member.gone", "user_id": uid})        # review P10
        return {"ok": True}

    return r
