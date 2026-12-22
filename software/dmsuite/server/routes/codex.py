"""Codex routes (TASKS T1.9, T1.10). The book is read in place; reveals are live state. Players get only
revealed entries, with unrevealed secret blocks cut out on the server (DESIGN D-S4, D-S12)."""
import json
import re
import threading
from pathlib import Path
from typing import Literal

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from fastapi.responses import FileResponse

from dmsuite.rules5e import travel as TR
from dmsuite.rules5e.item_rules import DAY, dawns_between
from dmsuite.codex.book import Book
from dmsuite.codex.calendar import Calendar, clock_moved, now_of, pin_clock, set_clock_minutes
from starlette.concurrency import run_in_threadpool
from dmsuite.storage.models import KeyValue
from dmsuite.server.auth import current_user
from dmsuite.server.config import REPO_ROOT, is_inside
from dmsuite.server.routes.campaigns import ANY, require_role
from dmsuite.storage.models import Campaign, Membership, PlayerReveal, Reveal, User
from dmsuite.table.events import append, as_dict

GM = ("dm", "codm")


class QuestBody(BaseModel):
    path: str = Field(min_length=1, max_length=400)
    status: Literal["open", "done", "failed"] | None          # None goes back to the book's


class TravelBody(BaseModel):
    pace: Literal["fast", "normal", "slow"]
    hours: float | None = Field(None, gt=0, le=24)
    miles: float | None = Field(None, gt=0, le=200)
    difficult: bool = False
    table: str | None = Field(None, min_length=1, max_length=400)
    every: float | None = Field(None, ge=0.25, le=24)       # hours between rolls on the table
    dry: bool = False                                       # work it out and change nothing


class RevealBody(BaseModel):
    secret: str | None = Field(None, max_length=60)
    to: int | None = None                        # one player only (T6.42)


def first_words(text: str, n: int = 6) -> str:
    """A secret's first few words, so a button can name it without its id (T6.15)."""
    # [[target|label]] reads as its label, [[target]] as its target; emphasis and quote marks go (review P7)
    text = re.sub(r"\[\[([^\]|]*)\|([^\]]*)\]\]", r"\2", text)
    text = re.sub(r"\[\[([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"(?<!\w)[*_]+|[*_]+(?!\w)|^\s*>+\s*", "", text, flags=re.M)
    words = text.split()
    return " ".join(words[:n]) + ("…" if len(words) > n else "")


def titled(snap, link: dict) -> dict:
    """A link the viewer may follow also carries its entry's title, so it shows as that rather than a slug."""
    e = snap.entries.get(link["resolved"]) if link["resolved"] else None
    return {**link, "title": e.title} if e is not None else link


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/campaigns/{cid}")
    db = app.state.db
    books: dict[int, Book] = {}
    cleared: dict[int, list[str]] = {}
    lock = threading.Lock()

    def campaign_meta(cid: int) -> dict:
        with db.session() as s:
            c = s.get(Campaign, cid)
        if c is None:
            raise HTTPException(404, "no such campaign")
        try:
            meta = yaml.safe_load((Path(c.folder) / "campaign.yaml").read_text(encoding="utf-8")) or {}
        except (OSError, UnicodeDecodeError, RecursionError, yaml.YAMLError):    # review R4
            meta = {}
        return meta if isinstance(meta, dict) else {}

    def book(cid: int, force: bool = False) -> Book:
        with db.session() as s:
            c = s.get(Campaign, cid)
        if c is None:
            raise HTTPException(404, "no such campaign")
        folder = Path(c.folder)
        try:
            meta = yaml.safe_load((folder / "campaign.yaml").read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            meta = {}
        rel = meta.get("book")
        root = (folder / str(rel)).resolve() if rel else None
        if root is not None and is_inside(root, REPO_ROOT) and meta.get("private", True) is not False:
            raise HTTPException(409, "this campaign's book path points inside the public repo")
        with lock:
            b = books.get(cid)
            if b is None or b.root != (root or folder / "__no_book__"):
                b = books[cid] = Book(root if root else folder / "__no_book__")
        if b.refresh(force=force) and b.root.is_dir():       # a folder that's away for a moment hasn't lost its entries
            forget_vanished(cid, b)
        return b

    app.state.codex_book = book                  # the session plan reads NPC quick references through it (T4.2)

    def forget(cid: int) -> None:
        with lock:
            books.pop(cid, None)
            cleared.pop(cid, None)          # paths can be spoilers in themselves (review Q2 of 6.10)
    app.state.forget_campaign.append(forget)

    def get_json(s, key: str) -> dict:
        kv = s.get(KeyValue, key)
        try:
            got = json.loads(kv.value) if kv is not None and kv.value else {}
        except ValueError:
            got = {}
        return got if isinstance(got, dict) else {}

    def put_json(s, key: str, value: dict) -> None:
        kv, text = s.get(KeyValue, key), json.dumps(value)
        if kv is None:
            s.add(KeyValue(key=key, value=text))
        else:
            kv.value = text

    def quest_status(s, cid: int) -> dict[str, str]:
        return get_json(s, f"quests:{cid}")

    def forget_vanished(cid: int, b: Book) -> None:
        """A reveal whose entry has left the book is cleared, so a different file later created at that path
        doesn't inherit it (review X10). The DM sees the cleared paths on the status page."""
        present = set(b.entries)

        def clear(s):
            gone = sorted({p for p in s.scalars(select(Reveal.path).where(Reveal.campaign_id == cid))
                           if p not in present})
            if gone:
                s.execute(delete(Reveal).where(Reveal.campaign_id == cid, Reveal.path.in_(gone)))
            alone = sorted({p for p in s.scalars(select(PlayerReveal.path).where(PlayerReveal.campaign_id == cid))
                            if p not in present})
            if alone:                                   # listed with the table's on the status page (review G6)
                s.execute(delete(PlayerReveal).where(PlayerReveal.campaign_id == cid, PlayerReveal.path.in_(alone)))
            status = quest_status(s, cid)
            if status.keys() - present:                 # and a quest's status (T7.8)
                put_json(s, f"quests:{cid}", {p: v for p, v in status.items() if p in present})
            return sorted(set(gone) | set(alone))
        gone = db.write_sync(clear)
        if gone:
            cleared[cid] = sorted(set(cleared.get(cid, [])) | set(gone))

    def reveals(cid: int, uid: int | None = None) -> dict[str, set]:
        """path -> revealed secret ids, for every revealed entry: the table's, and with `uid` also what was
        revealed to that one player (T6.42)."""
        with db.session() as s:
            rows = list(s.execute(select(Reveal.path, Reveal.secret).where(Reveal.campaign_id == cid)).all())
            if uid is not None:
                rows += [(p, sec or None) for p, sec in s.execute(
                    select(PlayerReveal.path, PlayerReveal.secret).where(PlayerReveal.campaign_id == cid,
                                                                         PlayerReveal.user_id == uid))]
        out: dict[str, set] = {}
        entries = {p for p, sec in rows if sec is None}
        for p, sec in rows:
            if p in entries:
                out.setdefault(p, set())
                if sec is not None:
                    out[p].add(sec)
        return out

    def summary(e, revealed: bool | None = None) -> dict:
        d = {"path": e.path, "title": e.title, "kind": e.kind, "tags": e.tags}
        if revealed is not None:
            d["revealed"] = revealed
        return d

    @r.get("/codex")
    def listing(cid: int, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        snap, vis = book(cid).snap, reveals(cid, user.id)
        if m.role in GM:
            return [summary(e, e.path in vis) for e in sorted(snap.entries.values(), key=lambda e: e.path)]
        return [summary(snap.entries[p]) for p in sorted(vis) if p in snap.entries]

    @r.get("/codex-search")
    def search(cid: int, q: str = Query("", max_length=200), user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        b = book(cid)
        return b.search(q, gm=m.role in GM, visible=reveals(cid, user.id), snap=b.snap)

    @r.get("/codex-status")
    def status(cid: int, refresh: bool = False, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        b = book(cid, force=refresh)
        snap = b.snap
        return {"book": str(b.root), "entries": len(snap.entries),
                "broken_links": [list(x) for x in b.broken_links(snap)],
                "cleared_reveals": cleared.get(cid, []),
                "problems": snap.problems + [f"{p}: {err}" for p, e in snap.entries.items() for err in e.errors]}

    def entry_or_404(b: Book, path: str):
        e = b.snap.entries.get(path)
        if e is None:
            raise HTTPException(404, "no such entry")
        return e

    @r.get("/codex/{path:path}")
    def read(cid: int, path: str, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        gm = m.role in GM
        b, vis = book(cid), reveals(cid, None if gm else user.id)
        snap = b.snap
        e = snap.entries.get(path)
        if e is None:
            raise HTTPException(404, "no such entry")
        if not gm and path not in vis:
            raise HTTPException(404, "no such entry")
        mine = vis.get(path, set())

        def target(t: str):
            p = b.resolve(t, snap)
            return p if p and (gm or p in vis) else None

        back = [p for p in b.backlinks(path, snap) if gm or (p in vis and _links_visibly(b, snap, p, path, vis))]
        out = {**summary(e), "text": e.render(mine, gm=gm),
               "links": [titled(snap, {"target": l.target, "label": l.label, "resolved": target(l.target)})
                         for l in e.visible_links(mine, gm)],
               "backlinks": back,
               "backlink_titles": [{"path": p, "title": snap.entries[p].title} for p in back if p in snap.entries],
               "secrets": [{"id": s.id, "revealed": s.id in mine, "first": first_words(s.text)}
                           for s in e.secrets] if gm else []}
        out["image"] = image_path(b, e) is not None
        if gm:
            out["revealed"] = path in vis
            out["front"] = e.front
            # who has been shown it alone (T6.42), for the entry and each secret
            shown = private_reveals(cid, path)
            out["shown_to"] = shown.get("", [])
            for sec in out["secrets"]:          # a secret keeps its old shape unless someone has it alone
                if shown.get(sec["id"]):
                    sec["shown_to"] = shown[sec["id"]]
        return out

    def private_reveals(cid: int, path: str) -> dict[str, list[int]]:
        """secret id ("" for the entry) -> the players it was revealed to alone."""
        with db.session() as s:
            rows = s.execute(select(PlayerReveal.secret, PlayerReveal.user_id).where(
                PlayerReveal.campaign_id == cid, PlayerReveal.path == path).order_by(PlayerReveal.user_id)).all()
        out: dict[str, list[int]] = {}
        for sec, u in rows:
            out.setdefault(sec, []).append(u)
        return out

    def check_player(cid: int, uid: int) -> None:
        """Something for one player goes to a player or spectator of this campaign; GMs see it all anyway."""
        with db.session() as s:
            m = s.scalar(select(Membership).where(Membership.campaign_id == cid, Membership.user_id == uid))
        if m is None or m.role in GM:
            raise HTTPException(422, "choose a player or spectator in this campaign")

    # --- print (T5.10, DECISIONS P5-D7) --------------------------------------------------------------
    @r.get("/codex-print")
    def print_entries(cid: int, path: list[str] | None = Query(None), kind: str | None = Query(None, max_length=60),
                      version: str | None = Query(None), user: User = Depends(current_user)):
        """Entries for the print page: chosen by `path` (repeated, in that order; a path may hold commas,
        review P1) or by kind (in title order). The GM version marks every secret block; the players'
        version is what players see in the codex, so a handout can't hold a block they haven't been shown.
        Players get only their own version and aren't told how many entries were left out. At most 200
        entries, counted after duplicates and hidden entries are dropped (review P2, P3)."""
        m = require_role(app, user, cid, ANY)
        gm = m.role in GM
        if version not in (None, "gm", "players"):
            raise HTTPException(422, "version is gm or players")
        version = version or ("gm" if gm else "players")
        if version == "gm" and not gm:
            raise HTTPException(403, "only GMs print the GM version")
        if (path is None) == (kind is None):
            raise HTTPException(422, "choose entries by path or by kind")
        b, vis = book(cid), reveals(cid, None if gm else user.id)
        snap = b.snap
        if path is not None:
            wanted = list(dict.fromkeys(p for p in path if p))
            if len(wanted) > 200:
                raise HTTPException(422, "at most 200 entries at a time")
            found = [snap.entries[p] for p in wanted if p in snap.entries]
        else:
            found = sorted((e for e in snap.entries.values() if e.kind == kind), key=lambda e: e.title.lower())
        as_gm = version == "gm"
        shown = [e for e in found if as_gm or e.path in vis]
        more = max(0, len(shown) - 200)
        shown = shown[:200]

        def target(t: str):
            p = b.resolve(t, snap)
            return p if p and (as_gm or p in vis) else None
        out = []
        for e in shown:
            mine = vis.get(e.path, set())
            out.append({**summary(e), "text": e.render(mine, gm=as_gm), "image": image_path(b, e) is not None,
                        "links": [titled(snap, {"target": l.target, "label": l.label, "resolved": target(l.target)})
                                  for l in e.visible_links(mine, as_gm)]})
        res = {"title": campaign_meta(cid).get("title") or "Codex", "version": version, "entries": out,
               "more": more}
        if gm:
            res["left_out"] = len(found) - len(shown) - more
        return res

    # --- handouts shown to the table (T2.13) ---------------------------------------------------------
    class ShowBody(BaseModel):
        path: str = Field(max_length=300)
        to: int | None = None                    # one player only (T6.42)

    @r.post("/handouts/show")
    async def show_handout(cid: int, body: ShowBody, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        b = book(cid)
        e = entry_or_404(b, body.path)
        if body.to is not None:
            check_player(cid, body.to)
            if body.path not in reveals(cid, body.to):
                raise HTTPException(409, "reveal the entry to that player before showing it to them")
        elif body.path not in reveals(cid):
            raise HTTPException(409, "reveal the entry before showing it")
        if image_path(b, e) is None:
            raise HTTPException(422, "that entry has no image to show")
        payload = {"path": body.path, "title": e.title, **({"to": body.to} if body.to is not None else {})}

        def save(s):
            return as_dict(append(s, cid, user.id, "handout.shown", payload,
                                  "all" if body.to is None else f"gm+{body.to}"))
        ev = await db.write(save)
        await app.state.hub.broadcast(cid, ev)
        return {"ok": True}

    # --- quests and clues -------------------------------------------------------------------------------
    @r.get("/quests")
    def quests(cid: int, user: User = Depends(current_user)):
        """Entries of kind `quest` with their `status`, and the `clue` entries whose `quest` front matter
        names them. Players see only revealed quests and revealed clues."""
        m = require_role(app, user, cid, ANY)
        gm = m.role in GM
        b, vis = book(cid), reveals(cid, None if gm else user.id)
        snap = b.snap
        with db.session() as s:
            chosen = quest_status(s, cid)
        out = []
        for path, e in sorted(snap.entries.items()):
            if e.kind != "quest" or not (gm or path in vis):
                continue
            clues = []
            for cp, ce in sorted(snap.entries.items(), key=lambda kv: kv[1].title.lower()):
                q = ce.front.get("quest")
                if ce.kind == "clue" and isinstance(q, str) and b.resolve(q, snap) == path and (gm or cp in vis):
                    clues.append({"path": cp, "title": ce.title, **({"revealed": cp in vis} if gm else {})})
            status = chosen.get(path) or e.front.get("status", "open")
            row = {"path": path, "title": e.title, "status": status if isinstance(status, str) and status else "open"}
            if gm:
                row["revealed"] = path in vis
                if path in chosen:
                    row["set"] = True                       # set here, over the book's own status (T7.8)
            out.append({**row, "clues": clues})
        return out

    @r.put("/quests")
    async def set_quest(cid: int, body: QuestBody, user: User = Depends(current_user)):
        """A quest's status as game state (T7.8): the book's file is never written (D-S12). Those who can see the
        quest are told."""
        require_role(app, user, cid, GM)
        e = entry_or_404(book(cid), body.path)
        if e.kind != "quest":
            raise HTTPException(404, "that entry isn't a quest")

        def save(s):
            cur = quest_status(s, cid)
            if cur.get(body.path) == body.status:
                return []
            cur.pop(body.path, None)
            if body.status:
                cur[body.path] = body.status
            put_json(s, f"quests:{cid}", cur)
            book_says = e.front.get("status")
            payload = {"path": body.path, "title": e.title,
                       "status": body.status or (book_says if isinstance(book_says, str) and book_says else "open")}
            if s.scalar(select(Reveal).where(Reveal.campaign_id == cid, Reveal.path == body.path,
                                             Reveal.secret.is_(None))) is not None:
                return [as_dict(append(s, cid, user.id, "codex.quest", payload, "all"))]
            alone = s.scalars(select(PlayerReveal.user_id).where(PlayerReveal.campaign_id == cid, PlayerReveal.secret == "",
                                                                 PlayerReveal.path == body.path).distinct())
            return [as_dict(append(s, cid, user.id, "codex.quest", payload, "gm"))] + \
                   [as_dict(append(s, cid, user.id, "codex.quest", payload, f"u:{u}")) for u in sorted(alone)]
        for ev in await db.write(save):
            await app.state.hub.broadcast(cid, ev)
        return {"ok": True}

    # --- handout images -----------------------------------------------------------------------------------
    IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
                   ".gif": "image/gif"}

    def image_path(b: Book, e):
        rel = e.front.get("image")
        if not isinstance(rel, str) or not rel.strip():
            return None
        try:
            p = (b.root / rel).resolve()
            root = b.root.resolve()
            if not p.is_relative_to(root) or any(part.startswith(".") for part in p.relative_to(root).parts):
                return None
            if p.suffix.lower() not in IMAGE_TYPES or not p.is_file() or p.stat().st_size > 15 * 1024 * 1024:
                return None
        except (OSError, ValueError, RuntimeError):          # RuntimeError: a symlink loop
            return None
        return p

    @r.get("/codex-image/{path:path}")
    def image(cid: int, path: str, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        b = book(cid)
        e = b.snap.entries.get(path)
        if e is None or not (m.role in GM or path in reveals(cid, user.id)):
            raise HTTPException(404, "no such image")
        p = image_path(b, e)
        if p is None:
            raise HTTPException(404, "no such image")
        return FileResponse(p, media_type=IMAGE_TYPES[p.suffix.lower()], headers={"Cache-Control": "private, max-age=300"})

    # --- calendar and timeline ----------------------------------------------------------------------------
    def calendar_of(cid: int) -> Calendar:
        """The campaign's calendar. Every path that reads the clock comes through here, so a campaign from
        before 6.9 has its minute count stored here the first time, before an edit to campaign.yaml could
        move its timers (review J1)."""
        cal = Calendar.from_config(campaign_meta(cid).get("calendar"))
        pin_once(cid, cal)
        return cal

    def pin_once(cid: int, cal: Calendar) -> None:
        if db.in_writer():
            return            # inside a write: the writer pins it itself (an advance, a new timer)
        with db.session() as s:
            if s.get(KeyValue, f"clock-minutes:{cid}") is not None:
                return
        # pin_clock reads the count again inside the write, so two first reads at once store the same value
        db.write_sync(lambda s: pin_clock(s, cid, cal))

    def now(cid: int, cal: Calendar):
        with db.session() as s:
            return now_of(s, cid, cal)

    def weather_now(cid: int) -> str | None:
        with db.session() as s:
            kv = s.get(KeyValue, f"weather:{cid}")
        return kv.value if kv and kv.value else None

    @r.get("/calendar")
    def calendar(cid: int, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        meta = campaign_meta(cid)
        cal, problems = Calendar.from_config_checked(meta.get("calendar"))
        pin_once(cid, cal)
        out = {"months": [{"name": n, "days": d} for n, d in cal.months], "weekdays": list(cal.weekdays),
               "today": cal.describe(*now(cid, cal)), "weather": weather_now(cid)}
        if m.role in GM:
            with db.session() as s:
                moved = clock_moved(s, cid, cal)
            out["problems"] = problems + ([moved] if moved else [])
            out["weather_table"] = str(meta["weather_table"]) if meta.get("weather_table") else None
        return out

    MAX_MINUTES = 3650 * 24 * 60

    class Advance(BaseModel):
        days: int = Field(0, ge=-3650, le=3650)
        hours: int = Field(0, ge=-87600, le=87600)
        minutes: int = Field(0, ge=-MAX_MINUTES, le=MAX_MINUTES)

    @r.post("/calendar/advance")
    async def advance(cid: int, body: Advance, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        cal = calendar_of(cid)
        delta = body.days * 24 * 60 + body.hours * 60 + body.minutes
        if abs(delta) > MAX_MINUTES:
            raise HTTPException(422, "advance by ten years at most")
        if delta == 0:
            raise HTTPException(422, "advance by some time")

        evs, desc = await db.write(lambda s: advance_in(s, cid, user.id, cal, delta))
        for ev in evs:
            await app.state.hub.broadcast(cid, ev)
        return {"today": desc}

    def new_dawns(s, cid: int, start: int, end: int) -> int:
        """The dawns passed that weren't counted before. Putting the clock back a few hours and on again passes
        one twice, and it recharges items once. Going back more than a day is a new date, and counting starts there."""
        seen = get_json(s, f"dawn:{cid}").get("upto")
        if end < start:
            seen = max(seen, start) if isinstance(seen, int) else start
            put_json(s, f"dawn:{cid}", {"upto": end if seen - end > DAY else seen})
            return 0
        if isinstance(seen, int) and seen > start:
            start = min(seen, end)
        return dawns_between(start, end)

    def advance_in(s, cid: int, actor: int, cal: Calendar, delta: int, why: str | None = None) -> tuple[list, dict]:
        """Inside a write: move the clock by `delta` minutes and record `time.advanced`, then end the timers it
        passed (T6.41). Rests use it too (T4.8). Returns the events and the new moment."""
        # read the time inside the write, so concurrent advances add up (review Q1)
        key = f"calendar:{cid}"
        kv = s.get(KeyValue, key)
        date0, minute0 = now_of(s, cid, cal)
        count = pin_clock(s, cid, cal)              # the minute count timers run on (P6-D12)
        date, minute = cal.add_minutes(date0, minute0, delta)
        # what actually passed, after the clamp at year 0 (review R7)
        applied = (cal.ordinal(date) - cal.ordinal(date0)) * 24 * 60 + minute - minute0
        set_clock_minutes(s, cid, count + applied)
        desc = cal.describe(date, minute)
        value = cal.format_moment(date, minute)
        if kv is None:
            s.add(KeyValue(key=key, value=value))
        else:
            kv.value = value
        payload = {"minutes": applied, "label": desc["label"], "weekday": desc["weekday"], "time": desc["time"]}
        if why:
            payload["why"] = why
        ev = as_dict(append(s, cid, actor, "time.advanced", payload, "all"))
        s.flush()
        start = cal.ordinal(date0) * 24 * 60 + minute0
        dawns = new_dawns(s, cid, start, start + applied)                   # charges come back (T7.5)
        return [ev] + app.state.clock_tick(s, cid, actor) + (app.state.dawn(s, cid, actor, dawns) if dawns else []), desc

    # --- travel (T7.10) -----------------------------------------------------------------------------------------
    def travelled(s, cid: int, cal: Calendar) -> float:
        """Hours on the road today: a new date or a long rest starts the count again."""
        got = get_json(s, f"travel:{cid}")
        date, _ = now_of(s, cid, cal)
        h = got.get("hours")
        return float(h) if got.get("day") == cal.ordinal(date) and isinstance(h, (int, float)) else 0.0

    def rested(s, cid: int) -> None:
        if s.get(KeyValue, f"travel:{cid}") is not None:
            put_json(s, f"travel:{cid}", {})
    app.state.travel_rested = rested

    def neat(x: float) -> float | int:
        x = round(x, 2)
        return int(x) if x == int(x) else x

    @r.get("/travel")
    def travel_today(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        cal = calendar_of(cid)
        with db.session() as s:
            return {"today_hours": neat(travelled(s, cid, cal)), "paces": {k: p["effect"] for k, p in TR.PACES.items()}}

    @r.post("/travel")
    async def travel(cid: int, body: TravelBody, user: User = Depends(current_user)):
        """One leg of a day's travel: the clock moves, the table hears how far and which forced march saves are
        due, and the GMs alone get the rolls on an encounter table, one for each interval that ends in the leg."""
        require_role(app, user, cid, GM)
        if (body.hours is None) == (body.miles is None):
            raise HTTPException(422, "give the hours or the miles, one of them")
        if (body.table is None) != (body.every is None):
            raise HTTPException(422, "a table to roll needs how often to roll it")
        cal = calendar_of(cid)

        def plan(s) -> dict:
            before = travelled(s, cid, cal)
            h = body.hours if body.hours is not None else TR.hours(body.miles, body.pace, body.difficult, before)
            h = round(h * 60) / 60                                  # the clock keeps whole minutes
            if before + h > 24:
                raise HTTPException(422, f"that's {neat(before + h)} hours on the road in one day; travel a day at a time")
            if h <= 0:
                raise HTTPException(422, "that's less than a minute on the road")
            far = TR.miles(h, body.pace, body.difficult, before) if body.hours is not None else body.miles
            return {"pace": body.pace, "hours": neat(h), "miles": neat(far), "today_hours": neat(before + h),
                    "minutes": round(h * 60), "saves": TR.forced_march(before, h), "effect": TR.PACES[body.pace]["effect"],
                    "difficult": body.difficult, "dry": body.dry, "rolls": []}
        if body.dry:
            with db.session() as s:
                return plan(s)
        # rolled before the write, so a table that can't roll moves nothing
        with db.session() as s:
            first = plan(s)
            start = now_of(s, cid, cal)
        times = []
        if body.table:
            step = round(body.every * 60)
            times = list(range(step, first["minutes"] + 1, step))
            if len(times) > 24:
                raise HTTPException(422, "that's more than 24 rolls; roll less often")
            await run_in_threadpool(lambda: app.state.rolltables(cid))
            for m in times:
                res = await app.state.roll_table(cid, body.table)
                date, minute = cal.add_minutes(*start, m)
                first["rolls"].append({**{k: res[k] for k in ("table", "die", "roll", "text", "problems")},
                                       "id": res["id"], "source": res["source"], "nested": res["nested"],
                                       "at": cal.describe(date, minute)["time"]})

        def save(s):
            out = {**plan(s), "rolls": first["rolls"]}
            how = f"{out['miles']} miles at a {body.pace} pace" + (" over difficult terrain" if body.difficult else "")
            evs = [as_dict(append(s, cid, user.id, "note", {"text": f"The party travels {how}, {out['hours']} hours. {out['effect']}."}, "all"))]
            moved, _ = advance_in(s, cid, user.id, cal, out["minutes"], why="travel")
            evs += moved
            date, _ = now_of(s, cid, cal)
            # past midnight the count goes on with the march it belongs to, until the date turns again or they rest
            put_json(s, f"travel:{cid}", {"day": cal.ordinal(date), "hours": out["today_hours"]})
            if out["saves"]:
                dcs = ", ".join(f"DC {d}" for d in out["saves"])
                evs.append(as_dict(append(s, cid, user.id, "note", {
                    "text": f"Forced march: each character makes a Constitution save for each hour past 8 ({dcs}). "
                            "A failure is one level of exhaustion."}, "all")))
            for roll in out["rolls"]:
                payload = {k: v for k, v in roll.items() if k != "at"}
                evs.append(as_dict(append(s, cid, user.id, "rolltable.rolled",
                                          {**payload, "table": f"{roll['table']}, {roll['at']}", "shown": False}, "gm")))
            return out, evs
        out, evs = await db.write(save)
        for ev in evs:
            await app.state.hub.broadcast(cid, ev)
        return out

    app.state.calendar_of = calendar_of
    app.state.advance_in = advance_in
    app.state.campaign_meta = campaign_meta

    # --- weather (T4.7, P4-D4): set by hand or rolled from the table campaign.yaml names ------------------
    class WeatherBody(BaseModel):
        text: str | None = Field(None, min_length=1, max_length=200)
        roll: bool = False
        clear: bool = False

    @r.post("/weather")
    async def set_weather(cid: int, body: WeatherBody, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        if sum([body.text is not None, body.roll, body.clear]) != 1:
            raise HTTPException(422, "give the weather's text, or roll, or clear")
        text, rolled = body.text, None
        if body.roll:
            ref = campaign_meta(cid).get("weather_table")
            if not ref:
                raise HTTPException(409, "campaign.yaml names no weather_table to roll")
            t = (await run_in_threadpool(app.state.rolltables, cid)).find(str(ref))
            if t is None:
                raise HTTPException(409, f"there's no roll table called {str(ref)!r}")
            rolled = await app.state.roll_table(cid, t.id)
            # a gap, a broken reference or a loop isn't weather, and everyone would see it (review R6)
            if rolled["problems"]:
                raise HTTPException(409, "the weather roll didn't land cleanly: " + "; ".join(rolled["problems"]))
            text = rolled["text"][:200]

        def save(s):
            key = f"weather:{cid}"
            kv = s.get(KeyValue, key)
            if kv is None:
                s.add(KeyValue(key=key, value=text or ""))
            else:
                kv.value = text or ""
            return as_dict(append(s, cid, user.id, "weather.changed", {"text": text}, "all"))
        ev = await db.write(save)
        await app.state.hub.broadcast(cid, ev)
        return {"weather": text, **({"roll": rolled} if rolled else {})}

    @r.get("/timeline")
    def timeline(cid: int, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        gm = m.role in GM
        b, vis, cal = book(cid), reveals(cid, None if gm else user.id), calendar_of(cid)
        rows = []
        for path, e in b.snap.entries.items():
            d = cal.parse(str(e.front.get("date", ""))) if "date" in e.front else None
            if d and (gm or path in vis):
                rows.append((cal.ordinal(d), {"path": path, "title": e.title, "kind": e.kind, "label": cal.label(d)}))
        return [row for _, row in sorted(rows, key=lambda x: (x[0], x[1]["path"]))]

    async def set_reveal(cid: int, path: str, body: RevealBody, user: User, on: bool):
        require_role(app, user, cid, GM)
        e = entry_or_404(book(cid), path)
        if body.secret is not None and body.secret not in {s.id for s in e.secrets}:
            raise HTTPException(404, "no such secret in this entry")
        if body.to is not None:
            return await set_private_reveal(cid, path, e, body, user, on)
        if on and body.secret is not None and path not in reveals(cid):
            raise HTTPException(409, "reveal the entry before its secrets")       # review X3: no title leak

        def change(s):
            where = (Reveal.campaign_id == cid, Reveal.path == path,
                     Reveal.secret.is_(None) if body.secret is None else Reveal.secret == body.secret)
            exists = s.scalar(select(Reveal).where(*where))
            if on and exists is None:
                s.add(Reveal(campaign_id=cid, path=path, secret=body.secret, by=user.id))
            elif not on:
                s.execute(delete(Reveal).where(*where))
                if body.secret is None:                     # hiding an entry hides its revealed secrets too
                    s.execute(delete(Reveal).where(Reveal.campaign_id == cid, Reveal.path == path))
                # hiding from the table hides it from each player it was shown to alone, too (T6.42); each of
                # them is told, so their open codex drops it, and the GMs' line names them (review G6)
                mine = (PlayerReveal.campaign_id == cid, PlayerReveal.path == path)
                if body.secret is not None:
                    mine = (*mine, PlayerReveal.secret == body.secret)
                alone = sorted(set(s.scalars(select(PlayerReveal.user_id).where(*mine))))
                s.execute(delete(PlayerReveal).where(*mine))
            kind = "codex.revealed" if on else "codex.hidden"
            payload = {"path": path, "title": e.title, "secret": body.secret is not None}
            if on:
                return [as_dict(append(s, cid, user.id, kind, payload, "all"))]
            evs = [as_dict(append(s, cid, user.id, kind, {**payload, "players": alone}, "gm"))]
            return evs + [as_dict(append(s, cid, user.id, kind, payload, f"u:{u}")) for u in alone]
        for ev in await db.write(change):
            await app.state.hub.broadcast(cid, ev)
        return {"ok": True}

    async def set_private_reveal(cid: int, path: str, e, body: RevealBody, user: User, on: bool):
        """Reveal an entry or one of its secrets to one player, or hide it from them again (T6.42). The event
        goes to that player and the GMs only."""
        to = body.to
        check_player(cid, to)
        if on and body.secret is not None and path not in reveals(cid, to):
            raise HTTPException(409, "reveal the entry to that player before its secrets")
        sec = body.secret or ""

        def change(s):
            where = (PlayerReveal.campaign_id == cid, PlayerReveal.user_id == to, PlayerReveal.path == path)
            if on:
                if s.scalar(select(PlayerReveal).where(*where, PlayerReveal.secret == sec)) is None:
                    s.add(PlayerReveal(campaign_id=cid, user_id=to, path=path, secret=sec, by=user.id))
            else:
                s.execute(delete(PlayerReveal).where(*where) if body.secret is None else
                          delete(PlayerReveal).where(*where, PlayerReveal.secret == sec))
            payload = {"path": path, "title": e.title, "secret": body.secret is not None, "to": to}
            return as_dict(append(s, cid, user.id, "codex.revealed" if on else "codex.hidden", payload,
                                  f"gm+{to}" if on else "gm"))
        ev = await db.write(change)
        await app.state.hub.broadcast(cid, ev)
        return {"ok": True}

    @r.post("/codex/{path:path}/reveal")
    async def reveal(cid: int, path: str, body: RevealBody, user: User = Depends(current_user)):
        return await set_reveal(cid, path, body, user, True)

    @r.post("/codex/{path:path}/hide")
    async def hide(cid: int, path: str, body: RevealBody, user: User = Depends(current_user)):
        return await set_reveal(cid, path, body, user, False)

    return r


def _links_visibly(b: Book, snap, src: str, target: str, vis: dict) -> bool:
    """Whether the revealed text of `src` (minus its hidden secrets) links to `target`."""
    e = snap.entries.get(src)
    return e is not None and any(b.resolve(l.target, snap) == target
                                 for l in e.visible_links(vis.get(src, set()), gm=False))
