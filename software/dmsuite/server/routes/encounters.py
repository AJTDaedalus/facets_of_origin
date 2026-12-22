"""Encounter routes (TASKS T1.13). Encounters are DM prep: suite data kept as YAML files in the campaign
folder's `encounters/` (DESIGN D-S12), GM-only, with difficulty worked out against the party."""
import math
import os
import re
import tempfile
import threading
from pathlib import Path

import yaml
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from dmsuite import osdep
from dmsuite.rules5e import encounters as E
from dmsuite.rules5e.sheet import Sheet
from dmsuite.server.auth import current_user
from dmsuite.server.config import REPO_ROOT, is_inside
from dmsuite.server.routes.campaigns import require_role
from dmsuite.storage.models import Campaign, Character, User
from dmsuite.table import fights as F

GM = ("dm", "codm")


def _xp_by_cr(compendium) -> dict[float, int]:
    """CR -> XP, read from every SRD monster."""
    import json
    from fractions import Fraction
    out = {}
    with compendium.lock:
        rows = compendium.db.execute("SELECT data FROM entry WHERE kind = 'monster' AND campaign_id IS NULL").fetchall()
    for (raw,) in rows:
        d = json.loads(raw)
        try:
            out[float(Fraction(str(d["challenge_rating"])))] = int(d["xp"])
        except (KeyError, TypeError, ValueError):
            continue
    return out


def monster_xp(data: dict, table: dict) -> tuple[int, bool]:
    """(XP, unknown). A readable non-negative `xp` wins; otherwise the XP for its CR; otherwise unknown."""
    from fractions import Fraction
    raw = data.get("xp")
    try:
        xp = int(str(raw).replace(",", "").strip()) if raw is not None and not isinstance(raw, (list, dict)) else None
    except ValueError:
        xp = None
    if xp is not None and xp >= 0:
        return xp, False
    try:
        cr = float(Fraction(str(data["challenge_rating"])))
    except (KeyError, ValueError, ZeroDivisionError, TypeError):
        return 0, True
    return (table[cr], False) if cr in table else (0, True)
SLUG = re.compile(r"[a-z0-9][a-z0-9\-]{0,63}")


class Pick(BaseModel):
    slug: str = Field(max_length=64)
    count: int = Field(ge=1, le=100)


def saved_loot(p) -> list[str]:
    """The loot already in an encounter's file, if it's valid loot; read inside the write lock (review F10)."""
    try:
        old = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else None
        return Encounter(name="x", loot=old.get("loot") or []).loot if isinstance(old, dict) else []
    except (OSError, yaml.YAMLError, ValueError):
        return []


class ReadBody(BaseModel):
    text: str = Field(max_length=5000)


class Encounter(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    monsters: list[Pick] = Field([], max_length=50)
    party_levels: list[int] | None = Field(None, max_length=12)
    links: list[str] = Field([], max_length=30)
    notes: str = Field("", max_length=20000)
    loot: list[str] = Field([], max_length=100)              # lines of loot for the parcel builder (T4.9)

    @field_validator("loot")
    @classmethod
    def _loot(cls, v):
        if any(len(x) > 200 for x in v):
            raise ValueError("each loot line is at most 200 characters")
        return v


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/campaigns/{cid}/encounters")
    db = app.state.db
    write_lock = threading.Lock()
    xp_table: dict = {}

    def folder(cid: int) -> Path:
        with db.session() as s:
            c = s.get(Campaign, cid)
        if c is None:
            raise HTTPException(404, "no such campaign")
        return Path(c.folder)

    def monster(cid: int, slug: str) -> dict | None:
        app.state.packs.ensure(cid, folder(cid))
        e = app.state.packs.index.get("monster", slug, campaign_id=cid) or app.state.compendium.get("monster", slug)
        return e["data"] if e else None

    def party(cid: int) -> list[int]:
        """The levels of the campaign's characters; a sheet that doesn't validate is left out."""
        with db.session() as s:
            rows = s.scalars(select(Character).where(Character.campaign_id == cid)).all()
        out = []
        for ch in rows:
            try:
                out.append(sum(c.level for c in Sheet.model_validate(ch.sheet).classes))
            except Exception:
                continue
        return out

    def rules(cid: int) -> tuple[E.Rules | None, str | None]:
        """The campaign's own difficulty rules (T7.6), and what's wrong with its file if it can't be used."""
        root = folder(cid).resolve()
        p = root / "encounter_rules.yaml"
        if not p.is_file():
            return None, None
        try:
            if not is_inside(p.resolve(), root):
                raise ValueError("it's a link out of the campaign folder")
            if p.stat().st_size > 64 * 1024:
                raise ValueError("it's over 64 KB")
            return E.read_rules(yaml.safe_load(p.read_text(encoding="utf-8"))), None
        except (OSError, UnicodeDecodeError, ValueError, yaml.YAMLError, RecursionError) as e:
            return None, f"encounter_rules.yaml can't be used: {(str(e).splitlines() or [type(e).__name__])[0]}"

    def difficulty(cid: int, levels: list[int], count: int, total: int) -> dict:
        own, problem = rules(cid)
        if own is not None:
            try:
                b, m = own.budget(levels), own.multiplier(count, len(levels))
                return {"method": {"kind": "thresholds", "name": own.name, "problem": None}, "budget": b, "multiplier": m,
                        "adjusted_xp": math.floor(total * m), "rating": own.rating(total * m, b)}
            except ValueError as e:
                problem = f"encounter_rules.yaml can't be used: {e}"
        b = E.budget(levels)
        return {"method": {"kind": "budget", "name": "SRD 5.2.1", "problem": problem}, "budget": b, "multiplier": 1,
                "adjusted_xp": total, "rating": E.rating(total, b)}

    def evaluate(cid: int, enc: Encounter) -> dict:
        if not xp_table:
            xp_table.update(_xp_by_cr(app.state.compendium))
        monsters, total = [], 0
        for p in enc.monsters:
            d = monster(cid, p.slug) or {}
            xp, unknown = monster_xp(d, xp_table)
            total += xp * p.count
            monsters.append({"slug": p.slug, "count": p.count, "name": d.get("name", p.slug),
                             "cr": d.get("challenge_rating"), "xp": xp, "xp_unknown": unknown, "missing": not d})
        levels = enc.party_levels if enc.party_levels is not None else party(cid)
        try:
            d = difficulty(cid, levels, sum(p.count for p in enc.monsters), total)
        except ValueError as e:
            raise HTTPException(409, f"party levels: {e}")
        return {**enc.model_dump(), "party_override": enc.party_levels, "monsters": monsters, "total_xp": total,
                "party_levels": levels, **d, **({} if levels else {"rating": "no party"})}

    def path(cid: int, slug: str) -> Path:
        if not SLUG.fullmatch(slug):
            raise HTTPException(400, "encounter names in links are lowercase letters, digits and dashes")
        return folder(cid) / "encounters" / f"{slug}.yaml"

    def read(p: Path) -> Encounter:
        try:
            return Encounter.model_validate(yaml.safe_load(p.read_text(encoding="utf-8")) or {})
        except FileNotFoundError:
            raise HTTPException(404, "no such encounter")
        except Exception as e:                      # a hand-edited file that doesn't parse
            raise HTTPException(409, f"{p.name} can't be read: {str(e).splitlines()[0]}")

    def evaluated(cid: int, slug: str) -> dict | None:
        """One saved encounter with its XP and rating, or None if it isn't there (for session plans, T4.2)."""
        if not SLUG.fullmatch(slug):
            return None
        try:
            return {"slug": slug, **evaluate(cid, read(path(cid, slug)))}
        except HTTPException as e:
            return None if e.status_code == 404 else {"slug": slug, "error": e.detail}
    app.state.encounter = evaluated

    @r.get("")
    def listing(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        d = folder(cid) / "encounters"
        out = []
        for p in sorted(d.glob("*.yaml"), key=lambda p: p.name) if d.is_dir() else []:
            if not SLUG.fullmatch(p.stem):
                continue
            try:
                enc = read(p)
                ev = evaluate(cid, enc)
                out.append({"slug": p.stem, "name": enc.name, "total_xp": ev["total_xp"], "rating": ev["rating"]})
            except HTTPException as e:
                out.append({"slug": p.stem, "name": p.stem, "error": e.detail})
        return out

    @r.post("/read")
    def read_text(cid: int, body: ReadBody, user: User = Depends(current_user)):
        """The monsters a line of text names, with their counts, for the builder (T7.9)."""
        require_role(app, user, cid, GM)
        app.state.packs.ensure(cid, folder(cid))
        known: dict[str, str] = {}
        for comp, where, args in ((app.state.compendium, "campaign_id IS NULL", ()),
                                  (app.state.packs.index, "campaign_id = ?", (cid,))):
            with comp.lock:
                known.update(comp.db.execute(f"SELECT slug, name FROM entry WHERE kind = 'monster' AND {where}", args))
        got = F.read(body.text, F.names(known))
        got["monsters"] = [{**m, "name": known[m["slug"]]} for m in got["monsters"][:50]]
        return got

    @r.get("/{slug}")
    def get_one(cid: int, slug: str, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        return {"slug": slug, **evaluate(cid, read(path(cid, slug)))}

    @r.put("/{slug}")
    def put(cid: int, slug: str, enc: Encounter, create: bool = False, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        p = path(cid, slug)
        if create and p.exists():
            raise HTTPException(409, "an encounter with that name already exists; pick another name")
        if is_inside(p, REPO_ROOT):
            raise HTTPException(409, "this campaign's folder is inside the public repo and is read-only")
        for m in enc.monsters:
            if monster(cid, m.slug) is None:
                raise HTTPException(422, f"unknown monster {m.slug!r}")
        try:
            E.budget(enc.party_levels or [])
        except ValueError as e:
            raise HTTPException(422, str(e))
        out = enc.model_dump(exclude_none=True)
        p.parent.mkdir(exist_ok=True)
        with write_lock:
            if "loot" not in enc.model_fields_set:
                out["loot"] = saved_loot(p)        # an editor that doesn't send loot keeps what's saved (P6-D5)
            fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=f".{slug}.", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(yaml.safe_dump(out, sort_keys=False, allow_unicode=True))
            osdep.replace(tmp, p)
        return {"ok": True}

    @r.delete("/{slug}")
    def remove(cid: int, slug: str, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        p = path(cid, slug)
        if is_inside(p, REPO_ROOT):
            raise HTTPException(409, "this campaign's folder is inside the public repo and is read-only")
        if not p.is_file():
            raise HTTPException(404, "no such encounter")
        p.unlink()
        return {"ok": True}

    return r
