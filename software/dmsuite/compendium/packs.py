"""Private packs (TASKS T1.3): `packs/*.yaml` in a campaign folder, in the same shape as SRD entries.

    pack: homebrew
    entries:
      - kind: monster
        slug: mist-wraith
        name: Mist Wraith
        data: {...}          # the SRD JSON shape for that kind

Packs are indexed per campaign in an overlay index, reloaded when a file changes (checked by name, size
and modification time). A broken file or entry is reported, never fatal.
"""
import re
import threading
from pathlib import Path

import yaml

from dmsuite.compendium.index import SRD_KINDS, Compendium

KINDS = set(SRD_KINDS.values())
SLUG = re.compile(r"^[a-z0-9][a-z0-9\-]{0,63}$")
PACK_NAME = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,47}$")


def validate(entry, where: str) -> tuple[dict | None, str | None]:
    if not isinstance(entry, dict):
        return None, f"{where}: an entry must be a mapping"
    kind, slug, name, data = entry.get("kind"), entry.get("slug"), entry.get("name"), entry.get("data")
    if kind not in KINDS:
        return None, f"{where}: unknown kind {kind!r}"
    if not isinstance(slug, str) or not SLUG.match(slug):
        return None, f"{where}: slug {slug!r} must be lowercase letters, digits and dashes"
    if not isinstance(name, str) or not name.strip():
        return None, f"{where}: an entry needs a name"
    if not isinstance(data, dict):
        return None, f"{where}: data must be a mapping"
    return {"kind": kind, "slug": slug, "name": name.strip(), "data": {**data, "name": name.strip(), "index": slug}}, None


def read_pack(path: Path) -> tuple[str, list[dict], list[str]]:
    name = path.stem
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (yaml.YAMLError, UnicodeDecodeError) as e:
        return name, [], [f"{path.name}: not valid YAML ({str(e).splitlines()[0]})"]
    if not isinstance(doc, dict) or not isinstance(doc.get("entries", []), list):
        return name, [], [f"{path.name}: expected a mapping with an `entries` list"]
    entries, errors = [], []
    for i, raw in enumerate(doc.get("entries") or []):
        ok, err = validate(raw, f"{path.name} entry {i + 1}")
        if err:
            errors.append(err)
        else:
            entries.append(ok)
    return name, entries, errors


class PackStore:
    def __init__(self):
        self.index = Compendium()
        self.lock = threading.Lock()
        self.signatures: dict[int, tuple] = {}
        self.status: dict[int, list[dict]] = {}

    @staticmethod
    def files(folder: Path) -> list[Path]:
        d = folder / "packs"
        return sorted(p for p in d.glob("*.yaml") if PACK_NAME.match(p.stem)) if d.is_dir() else []

    def ensure(self, campaign_id: int, folder: Path) -> None:
        files = self.files(folder)
        sig = tuple((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in files)
        with self.lock:
            if self.signatures.get(campaign_id) == sig:
                return
            self.index.drop_campaign(campaign_id)
            status = []
            for p in files:
                name, entries, errors = read_pack(p)
                for e in entries:
                    self.index.add(campaign_id, f"pack:{name}", e["kind"], e["slug"], e["name"], e["data"])
                status.append({"pack": name, "file": p.name, "entries": len(entries), "errors": errors})
            self.signatures[campaign_id] = sig
            self.status[campaign_id] = status


def search_merged(srd: Compendium, packs: PackStore, campaign_id: int, q: str, limit: int = 50, **filters):
    """Pack hits first, then SRD hits that no pack entry replaces."""
    mine = packs.index.search(q, campaign_id=campaign_id, limit=limit, **filters)
    with packs.index.lock:
        shadowed = set(packs.index.db.execute("SELECT kind, slug FROM entry WHERE campaign_id = ?",
                                              (campaign_id,)).fetchall())
    rest = [h for h in srd.search(q, limit=limit, **filters) if (h["kind"], h["slug"]) not in shadowed]
    return (mine + rest)[:limit]


def write_entry(folder: Path, pack: str, entry: dict | None, kind: str, slug: str) -> None:
    """Add, replace (entry given) or remove (entry None) one entry in packs/<pack>.yaml."""
    path = folder / "packs" / f"{pack}.yaml"
    doc = {"pack": pack, "entries": []}
    if path.is_file():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict) and isinstance(loaded.get("entries", []), list):
            doc = {**loaded, "entries": loaded.get("entries") or []}
    doc["entries"] = [e for e in doc["entries"] if not (isinstance(e, dict) and e.get("kind") == kind
                                                        and e.get("slug") == slug)]
    if entry is not None:
        doc["entries"].append(entry)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".yaml.tmp")
    tmp.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    tmp.replace(path)
