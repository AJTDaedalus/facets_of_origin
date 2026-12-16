"""The compendium: SRD 5.1 entries plus a campaign's private packs, searchable (TASKS T1.2, T1.3).

The index is an in-memory SQLite database with FTS5, built from the bundled JSON at startup (well under a
second). It isn't live state, so it stays out of the migrated database (DESIGN D-S2). Each entry has a
kind, a slug, a name, its full JSON, and a few filter fields pulled out per kind. Pack entries carry their
campaign id; a pack entry with the same kind and slug as an SRD entry replaces it for that campaign.
"""
import json
import re
import sqlite3
import threading
from fractions import Fraction
from pathlib import Path

from dmsuite.compendium.fetch_srd import ATTRIBUTION, DATA_DIR

SRD_KINDS = {
    "Monsters": "monster", "Spells": "spell", "Equipment": "equipment", "Magic-Items": "magic-item",
    "Conditions": "condition", "Classes": "class", "Subclasses": "subclass", "Races": "race",
    "Subraces": "subrace", "Backgrounds": "background", "Feats": "feat", "Features": "feature",
    "Traits": "trait", "Rules": "rule", "Skills": "skill", "Languages": "language",
    "Damage-Types": "damage-type", "Magic-Schools": "magic-school", "Weapon-Properties": "weapon-property",
    "Ability-Scores": "ability-score", "Alignments": "alignment", "Proficiencies": "proficiency",
}
MAX_LIMIT = 200
# When names tie, the kinds a DM looks up most come first.
KIND_ORDER = {k: i for i, k in enumerate(("monster", "spell", "magic-item", "equipment", "condition", "class",
                                          "subclass", "race", "subrace", "feature", "trait", "background", "feat",
                                          "rule", "skill", "language"))}
FIELDS = ("cr", "type", "size", "level", "school", "classes", "rarity", "category", "concentration", "ritual")


def _text(v) -> str:
    """Flatten descriptions and nested structures into searchable text."""
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        return " ".join(_text(x) for x in v)
    if isinstance(v, dict):
        return " ".join(_text(x) for k, x in v.items() if k not in ("url", "index", "image"))
    return ""


def facets(kind: str, d: dict) -> dict:
    f: dict = {}
    if kind == "monster":
        f["cr"] = float(Fraction(str(d.get("challenge_rating", 0))))
        f["type"] = str(d.get("type", "")).lower()
        f["size"] = str(d.get("size", "")).lower()
    elif kind == "spell":
        f["level"] = int(d.get("level", 0))
        f["school"] = (d.get("school") or {}).get("index", "")
        f["classes"] = [c.get("index") for c in d.get("classes", [])]
        f["concentration"] = bool(d.get("concentration"))
        f["ritual"] = bool(d.get("ritual"))
    elif kind in ("equipment", "magic-item"):
        f["category"] = (d.get("equipment_category") or {}).get("index", "")
        if kind == "magic-item":
            f["rarity"] = str((d.get("rarity") or {}).get("name", "")).lower()
    return f


def _fts_query(q: str) -> str | None:
    """Turn free text into a safe FTS5 query: each word quoted, the last one a prefix."""
    words = re.findall(r"[\w']+", q.lower())[:12]
    if not words:
        return None
    parts = ['"' + w.replace('"', "") + '"' for w in words]
    parts[-1] += "*"
    return " ".join(parts)


class Compendium:
    def __init__(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.lock = threading.Lock()
        self.db.executescript("""
            CREATE TABLE entry (id INTEGER PRIMARY KEY, campaign_id INTEGER, source TEXT, kind TEXT, slug TEXT,
                                name TEXT, data TEXT, facets TEXT);
            CREATE INDEX entry_kind_slug ON entry(kind, slug);
            CREATE VIRTUAL TABLE entry_fts USING fts5(name, body, tokenize='unicode61 remove_diacritics 2');
        """)

    @classmethod
    def from_srd(cls, data_dir: Path = DATA_DIR) -> "Compendium":
        c = cls()
        for name, kind in SRD_KINDS.items():
            for d in json.loads((data_dir / f"5e-SRD-{name}.json").read_text()):
                c.add(None, "srd5.1", kind, d["index"], d["name"], d)
        return c

    def add(self, campaign_id: int | None, source: str, kind: str, slug: str, name: str, data: dict) -> None:
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO entry (campaign_id, source, kind, slug, name, data, facets) VALUES (?,?,?,?,?,?,?)",
                (campaign_id, source, kind, slug, name, json.dumps(data), json.dumps(facets(kind, data))))
            self.db.execute("INSERT INTO entry_fts (rowid, name, body) VALUES (?,?,?)",
                            (cur.lastrowid, name, _text({k: v for k, v in data.items() if k != "name"})))

    def drop_campaign(self, campaign_id: int) -> None:
        with self.lock:
            ids = [r[0] for r in self.db.execute("SELECT id FROM entry WHERE campaign_id = ?", (campaign_id,))]
            self.db.executemany("DELETE FROM entry_fts WHERE rowid = ?", [(i,) for i in ids])
            self.db.execute("DELETE FROM entry WHERE campaign_id = ?", (campaign_id,))

    def kinds(self, campaign_id: int | None = None) -> dict[str, int]:
        with self.lock:
            rows = self.db.execute("SELECT kind, COUNT(*) FROM entry WHERE campaign_id IS NULL OR campaign_id = ? "
                                   "GROUP BY kind", (campaign_id,)).fetchall()
        return dict(rows)

    def _summary(self, row) -> dict:
        _id, cid, source, kind, slug, name, data, fac = row
        return {"kind": kind, "slug": slug, "name": name, "source": source, **json.loads(fac)}

    def search(self, q: str = "", kind: str | None = None, campaign_id: int | None = None, limit: int = 50,
               cr_min: float | None = None, cr_max: float | None = None, type: str | None = None,
               level: int | None = None, school: str | None = None, cls: str | None = None,
               rarity: str | None = None, category: str | None = None) -> list[dict]:
        limit = max(1, min(int(limit), MAX_LIMIT))
        where, args = ["(e.campaign_id IS NULL OR e.campaign_id = ?)"], [campaign_id]
        if kind:
            where.append("e.kind = ?")
            args.append(kind)
        fts = _fts_query(q or "")
        with self.lock:
            if fts:
                sql = (f"SELECT e.* FROM entry_fts f JOIN entry e ON e.id = f.rowid WHERE entry_fts MATCH ? AND "
                       f"{' AND '.join(where)} ORDER BY bm25(entry_fts, 10.0, 1.0)")
                rows = self.db.execute(sql, [fts] + args).fetchall()
                wanted = " ".join(re.findall(r"[\w']+", q.lower()))
                rank = {row[0]: i for i, row in enumerate(rows)}
                rows.sort(key=lambda row: (row[5].lower() != wanted, KIND_ORDER.get(row[3], 99), rank[row[0]]))
            else:
                rows = self.db.execute(f"SELECT e.* FROM entry e WHERE {' AND '.join(where)} ORDER BY e.name",
                                       args).fetchall()
        out, seen = [], {}
        for row in rows:
            s = self._summary(row)
            if cr_min is not None and s.get("cr", -1) < cr_min or cr_max is not None and s.get("cr", 1e9) > cr_max:
                continue
            if type and s.get("type") != type.lower() or level is not None and s.get("level") != level:
                continue
            if school and s.get("school") != school or cls and cls not in s.get("classes", []):
                continue
            if rarity and s.get("rarity") != rarity.lower() or category and s.get("category") != category:
                continue
            key = (s["kind"], s["slug"])
            if key in seen:                          # a pack entry replaces the SRD one of the same slug
                if s["source"] != "srd5.1":
                    out[seen[key]] = s
                continue
            seen[key] = len(out)
            out.append(s)
            if len(out) >= limit and not campaign_id:
                break
        return out[:limit]

    def get(self, kind: str, slug: str, campaign_id: int | None = None) -> dict | None:
        with self.lock:
            rows = self.db.execute("SELECT * FROM entry WHERE kind = ? AND slug = ? AND "
                                   "(campaign_id IS NULL OR campaign_id = ?) ORDER BY campaign_id IS NULL",
                                   (kind, slug, campaign_id)).fetchall()
        if not rows:
            return None
        row = rows[0]
        return {**self._summary(row), "data": json.loads(row[6])}


LICENCE_TEXT = ATTRIBUTION
