"""Sessions (T4.1, DECISIONS P4-D1): numbered game nights, one running at a time per campaign. Events written
while one runs carry its number (`table.events.append`), so the session record can cut the log by session."""
import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

import yaml
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from dmsuite.codex.calendar import Calendar, today_of
from dmsuite.server.auth import current_user
from dmsuite.server.config import REPO_ROOT, is_inside
from dmsuite.server.routes.campaigns import ANY, require_role
from dmsuite.storage.models import Campaign, GameSession, KeyValue, Scene, User
from dmsuite.table.events import GM_ROLES, append, as_dict

MAX_NUMBER = 9999


class NewSession(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    number: int | None = Field(None, ge=1, le=MAX_NUMBER)


class PlanText(BaseModel):
    text: str = Field(max_length=200_000)


class Tick(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    done: bool


TASK = re.compile(r"^\s*[-*+]\s+\[([ xX])\]\s+(.+?)\s*$")
LINK = re.compile(r"^\[\[([^\]|]+)(?:\|[^\]]*)?\]\]$")
LISTS = ("scenes", "encounters", "links")


def parse_plan(text: str) -> tuple[dict, str, list[str]]:
    """Front matter, body and problems. A plan whose front matter is broken still gives its body and checklist,
    so a hand-edit mistake doesn't hide the night's notes."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    front, body, problems = {}, text, []
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end != -1:
            raw, body = text[4:end], text[end + 4:].lstrip("\n")
            try:
                front = yaml.safe_load(raw) or {}
            except yaml.YAMLError as e:
                problems.append(f"front matter isn't valid YAML: {str(e).splitlines()[0]}")
                front = {}
    if not isinstance(front, dict):
        problems.append("front matter must be a mapping")
        front = {}
    clean = {}
    if "title" in front:
        if isinstance(front["title"], (str, int, float)) and not isinstance(front["title"], bool):
            clean["title"] = str(front["title"])[:120]
        else:
            problems.append("title must be text")
    for key in LISTS:
        v = front.get(key, [])
        if v is None:
            v = []
        if not isinstance(v, list) or not all(isinstance(x, (str, int)) and not isinstance(x, bool) for x in v):
            problems.append(f"{key} must be a list of names")
            v = []
        clean[key] = [str(x).strip() for x in v if str(x).strip()][:50]
    return clean, body, problems


def checklist(body: str) -> list[tuple[str, bool]]:
    out = []
    for line in body.split("\n"):
        m = TASK.match(line)
        if m:
            out.append((m.group(2)[:500], m.group(1) != " "))
    return out


def first_paragraph(text: str) -> str:
    for para in re.split(r"\n\s*\n", text):
        lines = [l for l in para.strip().split("\n") if l.strip() and not l.lstrip().startswith("#")]
        if lines:
            return " ".join(l.strip() for l in lines)[:600]
    return ""


class Rename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


def as_json(g: GameSession, gm: bool) -> dict:
    # a planned session's title can give the night away, so players see it once the session starts (review S11)
    title = g.title if gm or g.status != "planned" else f"Session {g.number}"
    out = {"number": g.number, "title": title, "status": g.status,
           "started": g.started.isoformat() if g.started else None,
           "ended": g.ended.isoformat() if g.ended else None,
           "date_start": g.date_start, "date_end": g.date_end}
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
        gm = m.role in GM_ROLES
        with db.session() as s:
            rows = s.scalars(select(GameSession).where(GameSession.campaign_id == cid)
                             .order_by(GameSession.number)).all()
            out = [as_json(g, gm) for g in rows]
        if gm:
            for o in out:
                try:
                    o["plan"] = plan_file(cid, o["number"]).is_file()
                except HTTPException:
                    o["plan"] = False
        return out

    # --- plans (T4.2, P4-D2) ---------------------------------------------------------------------------------
    plan_lock = threading.Lock()

    def plan_file(cid: int, n: int) -> Path:
        """sessions/<n>.md in the campaign folder; refused if the sessions folder leads out of it."""
        with db.session() as s:
            c = s.get(Campaign, cid)
        if c is None:
            raise HTTPException(404, "no such campaign")
        root = Path(c.folder).resolve()
        p = (root / "sessions" / f"{n}.md")
        if not is_inside(p.resolve(), root):
            raise HTTPException(409, "the sessions folder leads outside the campaign folder")
        return p

    def session_or_404(cid: int, n: int) -> GameSession:
        with db.session() as s:
            return find(s, cid, n)

    def ticks_key(cid: int, n: int) -> str:
        return f"plan-ticks:{cid}:{n}"

    def ticks(cid: int, n: int) -> dict:
        with db.session() as s:
            kv = s.get(KeyValue, ticks_key(cid, n))
        try:
            v = json.loads(kv.value) if kv else {}
        except ValueError:
            v = {}
        return v if isinstance(v, dict) else {}

    def resolve_plan(cid: int, front: dict, problems: list[str]) -> dict:
        with db.session() as s:
            names = {}
            for sid, name in s.execute(select(Scene.id, Scene.name).where(Scene.campaign_id == cid)):
                names.setdefault(name.strip().casefold(), sid)
        scenes = []
        for name in front["scenes"]:
            sid = names.get(name.casefold())
            scenes.append({"name": name, "id": sid})
            if sid is None:
                problems.append(f"no scene named {name!r}")
        encounters = []
        for slug in front["encounters"]:
            e = app.state.encounter(cid, slug)
            if e is None:
                encounters.append({"slug": slug, "missing": True})
                problems.append(f"no saved encounter {slug!r}")
            elif "error" in e:
                encounters.append(e)
                problems.append(f"encounter {slug!r}: {e['error']}")
            else:
                encounters.append({k: e[k] for k in ("slug", "name", "monsters", "total_xp", "rating", "budget")})
        links = []
        try:
            b = app.state.codex_book(cid)
            snap = b.snap
        except HTTPException as e:
            b = snap = None
            if front["links"]:
                problems.append(f"the book can't be read: {e.detail}")
        for raw in front["links"]:
            m = LINK.match(raw)
            target = (m.group(1) if m else raw).strip()
            path = b.resolve(target, snap) if b else None
            e = snap.entries.get(path) if path else None
            if e is None:
                links.append({"target": target, "path": None})
                problems.append(f"no book entry {target!r}")
                continue
            links.append({"target": target, "path": path, "title": e.title, "kind": e.kind,
                          "summary": first_paragraph(e.render(set(), gm=False)), "front": e.front,
                          "secrets": [x.text for x in e.secrets]})
        return {"scenes": scenes, "encounters": encounters, "links": links}

    @r.get("/{n}/plan")
    def get_plan(cid: int, n: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)
        g = session_or_404(cid, n)
        p = plan_file(cid, n)
        try:
            text = p.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise HTTPException(404, "this session has no plan yet") from None
        except (OSError, UnicodeDecodeError) as e:
            raise HTTPException(409, f"the plan can't be read: {e}") from None
        front, body, problems = parse_plan(text)
        done = ticks(cid, n)
        items = [{"text": t, "done": bool(done.get(t, mark))} for t, mark in checklist(body)]
        seen = set()
        for t in [i["text"] for i in items]:
            if t in seen:
                problems.append(f"the checklist has {t!r} twice; both lines tick together")
            seen.add(t)
        items = [i for k, i in enumerate(items) if i["text"] not in {x["text"] for x in items[:k]}]
        return {"number": n, "title": front.get("title") or g.title, "text": text, "body": body,
                "checklist": items, **resolve_plan(cid, front, problems), "problems": problems}

    @r.put("/{n}/plan")
    def put_plan(cid: int, n: int, body: PlanText, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)
        session_or_404(cid, n)
        _, _, problems = parse_plan(body.text)
        if problems:
            raise HTTPException(422, "; ".join(problems))
        p = plan_file(cid, n)
        if is_inside(p.resolve(), REPO_ROOT):
            raise HTTPException(409, "this campaign's folder is inside the public repo and is read-only")
        with plan_lock:
            tmp = None
            try:
                p.parent.mkdir(exist_ok=True)
                try:                                     # keep the file's mode; mkstemp would make it 0600 (S4)
                    mode = p.stat().st_mode & 0o777
                except FileNotFoundError:
                    mode = 0o644                     # (reading the umask would race other threads)
                fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=f".{n}.", suffix=".tmp")
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                    f.write(body.text)
                os.chmod(tmp, mode)
                os.replace(tmp, p)
            except OSError as e:                         # a moved campaign folder, a full disk (review S3)
                raise HTTPException(409, f"the plan can't be written: {e.strerror or e}") from None
            finally:
                if tmp and os.path.exists(tmp):
                    os.unlink(tmp)
        return {"ok": True}

    @r.post("/{n}/plan/ticks")
    async def put_tick(cid: int, n: int, body: Tick, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)
        session_or_404(cid, n)
        try:
            text = plan_file(cid, n).read_text(encoding="utf-8")
        except FileNotFoundError:
            raise HTTPException(404, "this session has no plan yet") from None
        except (OSError, UnicodeDecodeError) as e:          # as get_plan does (review S2)
            raise HTTPException(409, f"the plan can't be read: {e}") from None
        if body.text not in {t for t, _ in checklist(parse_plan(text)[1])}:
            raise HTTPException(422, "that isn't an item on the plan's checklist")

        def save(s):
            key = ticks_key(cid, n)
            kv = s.get(KeyValue, key)
            try:
                cur = json.loads(kv.value) if kv else {}
            except ValueError:
                cur = {}
            cur = cur if isinstance(cur, dict) else {}
            cur[body.text] = body.done
            if kv is None:
                s.add(KeyValue(key=key, value=json.dumps(cur)))
            else:
                kv.value = json.dumps(cur)
            return as_dict(append(s, cid, user.id, "plan.ticked", {"session": n, "text": body.text,
                                                                   "done": body.done}, "gm"))
        ev = await db.write(save)
        await app.state.hub.broadcast(cid, ev)
        return {"ok": True}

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
            kv = s.get(KeyValue, ticks_key(cid, n))      # a new session given this number starts clean (review S1)
            if kv is not None:
                s.delete(kv)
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
