"""Codex routes (TASKS T1.9, T1.10). The book is read in place; reveals are live state. Players get only
revealed entries, with unrevealed secret blocks cut out on the server (DESIGN D-S4, D-S12)."""
import threading
from pathlib import Path

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from dmsuite.codex.book import Book
from dmsuite.server.auth import current_user
from dmsuite.server.config import REPO_ROOT, is_inside
from dmsuite.server.routes.campaigns import ANY, require_role
from dmsuite.storage.models import Campaign, Reveal, User
from dmsuite.table.events import append, as_dict

GM = ("dm", "codm")


class RevealBody(BaseModel):
    secret: str | None = Field(None, max_length=60)


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/campaigns/{cid}")
    db = app.state.db
    books: dict[int, Book] = {}
    cleared: dict[int, list[str]] = {}
    lock = threading.Lock()

    def book(cid: int, force: bool = False) -> Book:
        with db.session() as s:
            c = s.get(Campaign, cid)
        if c is None:
            raise HTTPException(404, "no such campaign")
        folder = Path(c.folder)
        try:
            meta = yaml.safe_load((folder / "campaign.yaml").read_text()) or {}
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
        if b.refresh(force=force):
            forget_vanished(cid, b)
        return b

    def forget_vanished(cid: int, b: Book) -> None:
        """A reveal whose entry has left the book is cleared, so a different file later created at that path
        doesn't inherit it (review X10). The DM sees the cleared paths on the status page."""
        present = set(b.entries)

        def clear(s):
            gone = sorted({p for p in s.scalars(select(Reveal.path).where(Reveal.campaign_id == cid))
                           if p not in present})
            if gone:
                s.execute(delete(Reveal).where(Reveal.campaign_id == cid, Reveal.path.in_(gone)))
            return gone
        gone = db.write_sync(clear)
        if gone:
            cleared[cid] = sorted(set(cleared.get(cid, [])) | set(gone))

    def reveals(cid: int) -> dict[str, set]:
        """path -> revealed secret ids, for every revealed entry."""
        with db.session() as s:
            rows = s.execute(select(Reveal.path, Reveal.secret).where(Reveal.campaign_id == cid)).all()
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
        snap, vis = book(cid).snap, reveals(cid)
        if m.role in GM:
            return [summary(e, e.path in vis) for e in sorted(snap.entries.values(), key=lambda e: e.path)]
        return [summary(snap.entries[p]) for p in sorted(vis) if p in snap.entries]

    @r.get("/codex-search")
    def search(cid: int, q: str = Query("", max_length=200), user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        b = book(cid)
        return b.search(q, gm=m.role in GM, visible=reveals(cid), snap=b.snap)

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
        b, vis = book(cid), reveals(cid)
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

        out = {**summary(e), "text": e.render(mine, gm=gm),
               "links": [{"target": l.target, "label": l.label, "resolved": target(l.target)}
                         for l in e.visible_links(mine, gm)],
               "backlinks": [p for p in b.backlinks(path, snap)
                             if gm or (p in vis and _links_visibly(b, snap, p, path, vis))],
               "secrets": [{"id": s.id, "revealed": s.id in mine} for s in e.secrets] if gm else []}
        if gm:
            out["revealed"] = path in vis
            out["front"] = e.front
        return out

    async def set_reveal(cid: int, path: str, body: RevealBody, user: User, on: bool):
        require_role(app, user, cid, GM)
        e = entry_or_404(book(cid), path)
        if body.secret is not None and body.secret not in {s.id for s in e.secrets}:
            raise HTTPException(404, "no such secret in this entry")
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
            kind = "codex.revealed" if on else "codex.hidden"
            payload = {"path": path, "title": e.title, "secret": body.secret is not None}
            return as_dict(append(s, cid, user.id, kind, payload, "all" if on else "gm"))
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
