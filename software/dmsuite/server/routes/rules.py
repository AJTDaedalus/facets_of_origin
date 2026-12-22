"""The rules quick reference (T4.4): the SRD 5.1 rule sections and conditions already bundled, for anyone
logged in. Searching ranks a match in a section's name above one in its text."""
import json

from fastapi import APIRouter, Depends, HTTPException, Query

from dmsuite.compendium.fetch_srd import ATTRIBUTION, DATA_DIR
from dmsuite.server.auth import current_user
from dmsuite.storage.models import User
from dmsuite.table import rolltables as RT


def _text(desc) -> str:
    return "\n\n".join(desc) if isinstance(desc, list) else str(desc or "")


def load() -> list[dict]:
    out = []
    for fname, kind in (("5e-SRD-Rules.json", "rule"), ("5e-SRD-Conditions.json", "condition")):
        for d in json.loads((DATA_DIR / fname).read_text(encoding="utf-8")):
            parent = d.get("parent")
            out.append({"kind": kind, "slug": d["index"], "name": d["name"], "text": _text(d.get("desc")),
                        "parent": parent.get("name") if isinstance(parent, dict) else None})
    return out


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/rules")
    sections = load()            # once, when the app starts (review R5: a lazy load raced)

    def all_sections() -> list[dict]:
        return sections

    def brief(x: dict) -> dict:
        return {k: x[k] for k in ("kind", "slug", "name", "parent")}

    @r.get("")
    def listing(q: str = Query("", max_length=200), user: User = Depends(current_user)):
        words = q.casefold().split()
        rows = all_sections()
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
    def one(kind: str, slug: str, user: User = Depends(current_user)):
        x = next((x for x in all_sections() if x["kind"] == kind and x["slug"] == slug), None)
        if x is None:
            raise HTTPException(404, "no such rule")
        tables = RT.from_markdown(x["text"], f"srd/{slug}", x["name"], "srd") if kind == "rule" else []
        return {**x, "tables": [{"id": t.id, "name": t.name} for t in tables if t.ok]}

    return r
