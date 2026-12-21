"""Map recipes and renders (T5.1, DECISIONS P5-D1), GM only.

`GET /map-recipes` lists the campaign's recipes with what each last rendered to; `POST /map-recipes/render`
queues a render; `GET /map-renders` lists this campaign's jobs. Every state change is a `map.render` event
for the GMs.
"""
import asyncio
import base64
import hashlib
import io
import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel

from dmsuite.server.auth import current_user
from dmsuite.server.routes.campaigns import require_role
from dmsuite.storage.models import Campaign, User
from dmsuite.table import renders as R
from dmsuite.table.events import GM_ROLES, append, as_dict
from dmsuite.table.scenes import MAP_SUFFIXES, MAX_PIXELS, MAX_UVTT_BYTES, resolve_source

THUMB = 256
THUMBS_AT_ONCE = asyncio.Semaphore(2)        # a full-size decode at a time per core or so (review M3)
UVTT = (".dd2vtt", ".uvtt")
STALE_SLACK = 0.5                             # seconds a recipe may seem newer than its render and not be stale


class RenderBody(BaseModel):
    path: str
    draft: bool = False


def recipe_entry(folder: Path, rel: str) -> dict:
    outs = R.outputs_for(rel)
    made = [folder / p for p in outs.values()]
    if not all(p.is_file() for p in made):
        return {"path": rel, "outputs": None, "stale": False}
    try:
        # with a little slack: multigrain timestamps don't order mtimes across files to the millisecond
        stale = (folder / rel).stat().st_mtime > min(p.stat().st_mtime for p in made) + STALE_SLACK
    except OSError:
        stale = False
    return {"path": rel, "outputs": outs, "stale": stale}


def make_thumb(p: Path) -> bytes:
    """A PNG at most THUMB px a side of a map file: an image, or a Universal VTT file's embedded image.
    Raises ValueError for a file it can't read."""
    if p.suffix.lower() in UVTT:
        if p.stat().st_size > MAX_UVTT_BYTES:
            raise ValueError("the file is too large")
        try:
            d = json.loads(p.read_bytes())
            data = base64.b64decode(d["image"], validate=True)
        except (ValueError, KeyError, TypeError, UnicodeDecodeError, RecursionError):
            raise ValueError("not a readable Universal VTT file") from None
    else:
        data = p.read_bytes()
    try:
        im = Image.open(io.BytesIO(data))
        if im.width * im.height > MAX_PIXELS:
            raise ValueError("the image is too large")
        im.draft("RGB", (THUMB, THUMB))                # JPEG decodes at a fraction of full size
        im.thumbnail((THUMB, THUMB))                    # shrink first, then convert (review M3)
        im = im.convert("RGB")
    except (OSError, Image.DecompressionBombError, SyntaxError) as e:
        raise ValueError(f"not a readable image ({type(e).__name__})") from None
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/campaigns/{cid}")
    db = app.state.db
    settings = app.state.settings

    async def changed(cid: int, job: dict) -> None:
        """Only a finished render is an event (review M13): queued and running are shown by the response to
        the request and by `GET /map-renders`, and needn't sit in the log for good."""
        if job["state"] not in ("done", "failed"):
            return
        try:
            ev = await db.write(lambda s: as_dict(append(s, cid, None, "map.render", job, "gm")))
            await app.state.hub.broadcast(cid, ev)
        except Exception:                                   # shutting down; the job list still has it
            import logging
            logging.getLogger("dmsuite").warning("couldn't record a map.render event", exc_info=True)

    app.state.renders = R.Renders(timeout=settings.render_timeout, memory_mb=settings.render_memory_mb,
                                  on_change=changed)
    app.state.forget_campaign.append(app.state.renders.forget)

    def folder(cid: int) -> Path:
        with db.session() as s:
            c = s.get(Campaign, cid)
        if c is None:
            raise HTTPException(404, "no such campaign")
        return Path(c.folder).resolve()

    thumbs = settings.data_dir / "thumbs"

    @r.get("/map-library/thumb")
    async def thumb(cid: int, path: str = Query(...), user: User = Depends(current_user)):
        """A small PNG of a map file, cached on disk by the file's path, size and time (T5.2)."""
        require_role(app, user, cid, GM_ROLES)
        try:
            p = resolve_source(folder(cid), path)
        except FileNotFoundError:
            raise HTTPException(404, "no such map file under maps/")
        if not p.name.lower().endswith(MAP_SUFFIXES):
            raise HTTPException(404, "no such map file under maps/")
        st = p.stat()
        key = hashlib.sha256(f"{cid}\0{p}\0{st.st_size}\0{st.st_mtime_ns}".encode()).hexdigest()
        cached = thumbs / f"{key}.png"
        if cached.is_file():
            data = cached.read_bytes()
        else:
            try:
                async with THUMBS_AT_ONCE:
                    data = await asyncio.to_thread(make_thumb, p)
            except (ValueError, OSError) as e:
                raise HTTPException(422, str(e))
            thumbs.mkdir(parents=True, exist_ok=True)
            tmp = cached.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(cached)
        return Response(data, media_type="image/png", headers={"Cache-Control": "private, max-age=60"})

    @r.get("/map-recipes")
    def list_recipes(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)
        f = folder(cid)
        return [recipe_entry(f, rel) for rel in R.recipes(f)]

    @r.post("/map-recipes/render", status_code=202)
    async def render(cid: int, body: RenderBody, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)
        try:
            return app.state.renders.submit(cid, folder(cid), body.path, body.draft)
        except FileNotFoundError:
            raise HTTPException(404, "no such recipe under maps/ (recipes end in .map.yaml)")
        except R.Busy:
            raise HTTPException(409, "that recipe is already queued or rendering")

    @r.get("/map-renders")
    def jobs(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM_ROLES)
        return app.state.renders.jobs(cid)

    return r
