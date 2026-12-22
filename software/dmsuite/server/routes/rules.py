"""The rules quick reference (T4.4): the SRD 5.1 rule sections and conditions already bundled, for anyone
logged in. Searching ranks a match in a section's name above one in its text. With a campaign, its packs' rules
and conditions sit beside the SRD's, or replace one of the same slug (T7.7); players get those in packs shared
with everyone."""
import json

from fastapi import APIRouter, Depends, HTTPException, Query

from dmsuite.compendium.fetch_srd import ATTRIBUTION, DATA_DIR
from dmsuite.server.auth import current_user
from dmsuite.server.routes.campaigns import ANY, require_role
from dmsuite.storage.models import Campaign, User
from pathlib import Path
from dmsuite.table import rolltables as RT


def _text(desc) -> str:
    return "\n\n".join(desc) if isinstance(desc, list) else str(desc or "")


def load() -> list[dict]:
    out = []
    for fname, kind in (("5e-SRD-Rules.json", "rule"), ("5e-SRD-Conditions.json", "condition")):
        for d in json.loads((DATA_DIR / fname).read_text(encoding="utf-8")):
            parent = d.get("parent")
            out.append({"kind": kind, "slug": d["index"], "name": d["name"], "text": _text(d.get("desc")),
                        "parent": parent.get("name") if isinstance(parent, dict) else None, "source": "srd"})
    return out


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/rules")
    sections = load()            # once, when the app starts (review R5: a lazy load raced)

    def all_sections(user: User, cid: int | None) -> list[dict]:
        if cid is None:
            return sections
        m = require_role(app, user, cid, ANY)
        with app.state.db.session() as s:
            c = s.get(Campaign, cid)
        packs = app.state.packs
        packs.ensure(cid, Path(c.folder))
        shared = "" if m.role in ("dm", "codm") else " AND audience = 'all'"
        with packs.index.lock:
            rows = packs.index.db.execute("SELECT kind, slug, name, data, source FROM entry WHERE campaign_id = ? AND "
                                          f"kind IN ('rule', 'condition'){shared} ORDER BY name", (cid,)).fetchall()
        mine = [{"kind": k, "slug": slug, "name": name, "text": _text(json.loads(raw).get("desc")), "parent": None,
                 "source": source.removeprefix("pack:")} for k, slug, name, raw, source in rows]
        taken = {(x["kind"], x["slug"]) for x in mine}
        return mine + [x for x in sections if (x["kind"], x["slug"]) not in taken]

    def brief(x: dict) -> dict:
        return {k: x[k] for k in ("kind", "slug", "name", "parent", "source")}

    @r.get("")
    def listing(q: str = Query("", max_length=200), campaign: int | None = None, user: User = Depends(current_user)):
        words = q.casefold().split()
        rows = all_sections(user, campaign)
        if words:
            scored = []
            for i, x in enumerate(rows):
                name, text = x["name"].casefold(), x["text"].casefold()
                if not all(w in name or w in text for w in words):
                    continue
                exact = name == q.casefold().strip()
                in_name = sum(w in name for w in words)
                scored.append((-exact, -in_name, i, x))
            rows = [x for *_, x in sorted(scored, key=lambda s: s[:3])]
        return {"sections": [brief(x) for x in rows], "attribution": ATTRIBUTION}

    @r.get("/{kind}/{slug}")
    def one(kind: str, slug: str, campaign: int | None = None, user: User = Depends(current_user)):
        x = next((x for x in all_sections(user, campaign) if x["kind"] == kind and x["slug"] == slug), None)
        if x is None:
            raise HTTPException(404, "no such rule")
        tables = RT.from_markdown(x["text"], f"srd/{slug}", x["name"], "srd") if kind == "rule" and x["source"] == "srd" else []
        return {**x, "tables": [{"id": t.id, "name": t.name} for t in tables if t.ok]}

    return r
