"""Private packs (TASKS T1.3; hardened after docs/REVIEW_dmsuite_p1_compendium.md).

`packs/*.yaml` in a campaign folder, in the same shape as SRD entries:

    pack: homebrew
    audience: gm             # gm (default): DM prep, only GMs can look it up; all: the whole table can
    imported: {book: b.pdf, kind: monster}   # only in a pack the importer wrote (T6.32); an edit removes it
    entries:
      - kind: monster
        slug: mist-wraith
        name: Mist Wraith
        data: {...}          # the SRD JSON shape for that kind

Character sheets resolve every pack on the server whatever its audience, so a player-facing subclass works
even in a GM-only pack; the audience only governs what members can search and read. Packs are indexed per
campaign in an overlay index and swapped in atomically when a file changes. A broken file or entry is
reported, never fatal. Writes are serialised and atomic (a unique temp file, then a rename).
"""
import json
import os
import re
import tempfile
import threading
from pathlib import Path

import yaml

from dmsuite.compendium.index import MAX_LIMIT, SRD_KINDS, Compendium, facets, norm
from dmsuite.rules5e import packschema

KINDS = set(SRD_KINDS.values())
SLUG = re.compile(r"[a-z0-9][a-z0-9\-]{0,63}")
PACK_NAME = re.compile(r"[a-z0-9][a-z0-9_\-]{0,47}")
AUDIENCES = ("gm", "all")
MAX_ENTRY_BYTES = 64 * 1024
IMPORT_MARK = "imported"         # top-level key the importer writes; the loader reads past it


class PackFileError(ValueError):
    pass


def validate(entry, where: str) -> tuple[dict | None, str | None]:
    if not isinstance(entry, dict):
        return None, f"{where}: an entry must be a mapping"
    kind, slug, name, data = entry.get("kind"), entry.get("slug"), entry.get("name"), entry.get("data")
    if kind not in KINDS:
        return None, f"{where}: unknown kind {kind!r}"
    if not isinstance(slug, str) or not SLUG.fullmatch(slug):
        return None, f"{where}: slug {slug!r} must be lowercase letters, digits and dashes"
    if not isinstance(name, str) or not name.strip():
        return None, f"{where}: an entry needs a name"
    if not isinstance(data, dict):
        return None, f"{where}: data must be a mapping"
    data = {**data, "name": name.strip(), "index": slug}
    try:
        size = len(json.dumps(data))
        facets(kind, data)
    except (TypeError, ValueError) as e:
        return None, f"{where}: {e}"
    if size > MAX_ENTRY_BYTES:
        return None, f"{where}: entries are limited to {MAX_ENTRY_BYTES // 1024} KB"
    bad = packschema.problems(kind, data)            # pack mechanics (T6.21): readable, one per bad key
    if bad:
        return None, f"{where} ({kind} {slug}): " + "; ".join(bad)
    return {"kind": kind, "slug": slug, "name": name.strip(), "data": data}, None


def read_pack(path: Path) -> tuple[str, str, list[dict], list[str]]:
    name = path.stem
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (yaml.YAMLError, UnicodeDecodeError, OSError) as e:
        return name, "gm", [], [f"{path.name}: can't read it ({str(e).splitlines()[0] if str(e) else type(e).__name__})"]
    if not isinstance(doc, dict) or not isinstance(doc.get("entries", []), list):
        return name, "gm", [], [f"{path.name}: expected a mapping with an `entries` list"]
    audience = doc.get("audience", "gm")
    errors = []
    if audience not in AUDIENCES:
        errors.append(f"{path.name}: audience must be gm or all; treating it as gm")
        audience = "gm"
    entries = []
    for i, raw in enumerate(doc.get("entries") or []):
        ok, err = validate(raw, f"{path.name} entry {i + 1}")
        if err:
            errors.append(err)
        else:
            entries.append(ok)
    return name, audience, entries, errors


class PackStore:
    def __init__(self):
        self.index = Compendium()
        self.lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.signatures: dict[int, tuple] = {}
        self.status: dict[int, list[dict]] = {}

    @staticmethod
    def files(folder: Path) -> list[tuple[Path, tuple]]:
        d = folder / "packs"
        out = []
        if d.is_dir():
            for p in sorted(d.glob("*.yaml")):
                if not PACK_NAME.fullmatch(p.stem):
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                out.append((p, (p.name, st.st_size, st.st_mtime_ns, p.is_file())))
        return out

    def ensure(self, campaign_id: int, folder: Path) -> None:
        files = self.files(folder)
        sig = tuple(s for _, s in files)
        with self.lock:
            if self.signatures.get(campaign_id) == sig:
                return
            rows, status = [], []
            for p, _ in files:
                name, audience, entries, errors = read_pack(p)
                for e in entries:
                    rows.append((f"pack:{name}", e["kind"], e["slug"], e["name"], e["data"], audience))
                status.append({"pack": name, "file": p.name, "audience": audience, "entries": len(entries),
                               "errors": errors})
            self.index.replace_campaign(campaign_id, rows)
            self.signatures[campaign_id] = sig
            self.status[campaign_id] = status


def search_merged(srd: Compendium, packs: PackStore, campaign_id: int, q: str, limit: int = 50, gm: bool = True,
                  **filters):
    """Pack hits and SRD hits that no visible pack entry replaces, exact name matches first."""
    limit = max(1, min(int(limit), MAX_LIMIT))
    with packs.index.lock:
        mine = packs.index.search(q, campaign_id=campaign_id, limit=limit, gm=gm, **filters)
        visible = "" if gm else " AND audience = 'all'"
        shadowed = set(packs.index.db.execute(f"SELECT kind, slug FROM entry WHERE campaign_id = ?{visible}",
                                              (campaign_id,)).fetchall())
    rest = [h for h in srd.search(q, limit=min(MAX_LIMIT, limit + len(shadowed)), **filters)
            if (h["kind"], h["slug"]) not in shadowed]
    merged = mine + rest
    if q.strip():
        wanted = norm(q)
        merged.sort(key=lambda h: norm(h["name"]) != wanted)          # stable: keeps each list's order
    return merged[:limit]


def write_entry(store: PackStore, folder: Path, pack: str, entry: dict | None, kind: str, slug: str) -> None:
    """Add, replace (entry given) or remove (entry None) one entry in packs/<pack>.yaml. Refuses to touch a
    file it can't read as a pack, so a hand-edited file is never overwritten by mistake."""
    path = folder / "packs" / f"{pack}.yaml"
    with store.write_lock:
        doc = {"pack": pack, "audience": "gm", "entries": []}
        if path.exists():
            try:
                loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            except (yaml.YAMLError, UnicodeDecodeError, OSError) as e:
                raise PackFileError(f"{path.name} can't be read as YAML; fix it by hand first") from e
            if not isinstance(loaded, dict) or not isinstance(loaded.get("entries", []), list):
                raise PackFileError(f"{path.name} isn't a pack (a mapping with an entries list); fix it by hand first")
            doc = {**loaded, "entries": loaded.get("entries") or []}
        doc["entries"] = [e for e in doc["entries"] if not (isinstance(e, dict) and e.get("kind") == kind
                                                            and e.get("slug") == slug)]
        if entry is not None:
            doc["entries"].append(entry)
        doc.pop(IMPORT_MARK, None)        # edited by hand now, so a re-import mustn't replace it silently
        _atomic_write(path, yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))


def _atomic_write(path: Path, text: str) -> None:
    """A unique temp file beside `path`, flushed to disk, then a rename, so a reader never sees half a file."""
    path.parent.mkdir(exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def git_root(path: Path) -> Path | None:
    """The nearest folder at or above `path` (links followed) holding a .git (a folder, or a worktree's file)."""
    p = Path(path).expanduser().resolve()
    for d in (p, *p.parents):
        if (d / ".git").exists():
            return d
    return None


def repo_problem(*paths: Path) -> str | None:
    """Why one of `paths` can't take book content: it resolves, through any link, into a git repository."""
    for p in paths:
        root = git_root(p)
        if root is not None:
            return (f"{Path(p).expanduser().resolve()} is inside a git repository ({root}); book content goes only "
                    "to a private folder outside any repository")
    return None


def pack_paths(folder: Path, pack: str) -> tuple[Path, Path, Path]:
    """The packs folder, the pack file and its import report."""
    d = Path(folder) / "packs"
    return d, d / f"{pack}.yaml", d / f"{pack}.report.txt"


def existing_pack(path: Path) -> dict | None:
    """The pack document at `path` if there is one that reads as a mapping, else None."""
    if not path.exists():
        return None
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError, OSError):
        return {}
    return doc if isinstance(doc, dict) else {}


def was_imported(doc: dict | None) -> bool:
    """Whether the importer wrote this pack (it marks one with `imported: {book, kind}`)."""
    return isinstance(doc, dict) and isinstance(doc.get(IMPORT_MARK), dict)


def write_pack(folder: Path, pack: str, entries: list[dict], audience: str = "gm", imported: dict | None = None,
               replace: bool = False, report: str | None = None) -> Path:
    """Write packs/<pack>.yaml whole, replacing any file there in one rename (the importers, T6.32). Refuses a
    pack folder, pack file or report that resolves into a git repository, and an existing pack the importer
    didn't write unless `replace`. The report, when given, is written first, beside the pack."""
    if not PACK_NAME.fullmatch(pack):
        raise PackFileError(f"pack name {pack!r} must be lowercase letters, digits, dashes and underscores")
    if audience not in AUDIENCES:
        raise PackFileError("audience must be gm or all")
    d, path, report_path = pack_paths(folder, pack)
    why = repo_problem(d, path, report_path)
    if why:
        raise PackFileError(why)
    if path.exists() and not replace and not was_imported(existing_pack(path)):
        raise PackFileError(f"{path.name} wasn't written by the importer (a hand-made or edited pack); pass "
                            "--replace to overwrite it, or import into another pack name")
    doc = {"pack": pack, "audience": audience, **({IMPORT_MARK: imported} if imported else {}), "entries": entries}
    if report is not None:
        _atomic_write(report_path, report)
    _atomic_write(path, yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
    return path
