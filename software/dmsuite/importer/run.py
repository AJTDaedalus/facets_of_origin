"""The import command (TASKS T6.32): a book in, a private pack out (DECISIONS P6-D2).

    python -m dmsuite import BOOK.pdf --kind monster --pack my-monsters --campaign ~/campaigns/books

The book is read with pdftotext (or given as a .txt), parsed by the kind's parser, and written to
`packs/<pack>.yaml` in the campaign folder through the pack writer, whole and in one rename, with
`audience: gm` unless told otherwise. A report (what was parsed, what was skipped and why, warnings) goes
beside it as `packs/<pack>.report.txt`. Every entry is checked with the pack loader's own validation before
it's written, so the pack loads clean. The command refuses any campaign folder inside a git repository, so
book text can't land in a repo by mistake. `--dry-run` reads and parses and writes nothing.
"""
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from dmsuite.compendium import packs as P
from dmsuite.compendium.fetch_srd import DATA_DIR
from dmsuite.compendium.index import SRD_KINDS
from dmsuite.importer import entries as E
from dmsuite.importer import monsters, spells
from dmsuite.importer.text import Result, SourceError, book_lines, read_source, slug

KINDS = {
    "monster": monsters.parse,
    "spell": spells.parse,
    "item": E.parse_items,
    "feat": E.parse_feats,
    "subclass": E.parse_subclasses,
    "race": E.parse_races,
    "background": E.parse_backgrounds,
}
# the compendium kind each parser's entries go in as, where the data doesn't say (a race parser makes subraces)
PACK_KIND = {"monster": "monster", "spell": "spell", "item": "magic-item", "feat": "feat",
             "subclass": "subclass", "race": "race", "background": "background"}


class ImportRefused(ValueError):
    """The import can't go ahead; the reason is in words."""


@dataclass
class Report:
    kind: str
    pack: str
    source: str
    parsed: int = 0
    skipped: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    pack_path: Path | None = None
    report_path: Path | None = None
    names: list = field(default_factory=list)
    audience: str = "gm"
    notes: list = field(default_factory=list)         # about the pack as a whole: its audience, a replacement

    def text(self, limit: int | None = None) -> str:
        lines = [f"import of {self.source} as {self.kind} into pack {self.pack}",
                 f"parsed {self.parsed}, skipped {len(self.skipped)}, warnings {len(self.warnings)}"]
        lines += self.notes
        if self.skipped:
            lines.append("")
            lines.append("skipped:")
            lines += [f"  {w}: {why}" for w, why in self.skipped[:limit]]
        if self.warnings:
            lines.append("")
            lines.append("warnings:")
            lines += [f"  {w}: {why}" for w, why in self.warnings[:limit]]
        return "\n".join(lines) + "\n"


git_root = P.git_root


@lru_cache(maxsize=None)
def srd_slugs(kind: str) -> frozenset:
    """The bundled SRD's slugs of one compendium kind."""
    for name, k in SRD_KINDS.items():
        if k == kind:
            f = DATA_DIR / f"5e-SRD-{name}.json"
            return frozenset(e["index"] for e in json.loads(f.read_text())) if f.is_file() else frozenset()
    return frozenset()


def other_packs(folder: Path, pack: str) -> dict[tuple[str, str], str]:
    """(kind, slug) -> pack name, for every other pack in the campaign folder."""
    out: dict[tuple[str, str], str] = {}
    for path, _ in P.PackStore.files(folder):
        if path.stem == pack:
            continue
        name, _, entries, _ = P.read_pack(path)
        for e in entries:
            out.setdefault((e["kind"], e["slug"]), name)
    return out


def parse_pages(spec: str | None) -> tuple[int, int] | None:
    if not spec:
        return None
    m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+))?\s*", spec)
    if not m:
        raise ImportRefused("pages must be a page or a range, such as 12 or 12-40")
    a = int(m.group(1))
    b = int(m.group(2) or a)
    if b < a:
        raise ImportRefused("pages must run forward, such as 12-40")
    return a, b


def _ensure_campaign(folder: Path) -> None:
    if (folder / "campaign.yaml").exists():
        return
    folder.mkdir(parents=True, exist_ok=True)
    doc = {"title": f"{folder.name} (imported books)", "slug": slug(folder.name) or "imported-books",
           "system": "dnd5e-2014", "private": True}
    (folder / "campaign.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))


def to_pack(kind: str, data: dict) -> dict:
    """A parsed entry as a pack entry."""
    pk = data.pop("_kind", None) or PACK_KIND[kind]
    d = {k: v for k, v in data.items() if k not in ("name", "index")}
    return {"kind": pk, "slug": data["index"], "name": data["name"], "data": d}


def parse_book(source: Path, kind: str, pages=None, cls: str | None = None) -> Result:
    if kind not in KINDS:
        raise ImportRefused(f"kind must be one of {', '.join(KINDS)}")
    try:
        text = read_source(source)
    except SourceError as e:
        raise ImportRefused(str(e)) from None
    if pages and "\f" not in text:
        raise ImportRefused("--pages counts pages by their page breaks (form feeds), and this text has none; "
                            "leave --pages off, or give the PDF so pdftotext marks the pages")
    lines = book_lines(text, pages)
    if kind == "subclass":
        return E.parse_subclasses(lines, cls=cls)
    return KINDS[kind](lines)


def run(source, kind: str, pack: str, campaign, dry_run: bool = False, audience: str | None = None,
        pages: str | None = None, cls: str | None = None, replace: bool = False) -> Report:
    """Import one book as one kind into one pack. Raises ImportRefused before writing anything if it can't.
    `audience` defaults to the existing pack's, else gm. An existing pack the importer didn't write is
    replaced only with `replace`."""
    if kind not in KINDS:
        raise ImportRefused(f"kind must be one of {', '.join(KINDS)}")
    if not P.PACK_NAME.fullmatch(pack or ""):
        raise ImportRefused(f"pack name {pack!r} must be lowercase letters, digits, dashes and underscores")
    if audience is not None and audience not in P.AUDIENCES:
        raise ImportRefused("audience must be gm or all")
    if cls is not None:
        if kind != "subclass":
            raise ImportRefused("--class is only for --kind subclass")
        cls = slug(cls)
        if not cls:
            raise ImportRefused("--class must name a class, such as wizard")
    folder = Path(campaign).expanduser().resolve()
    d, pack_path, report_path = P.pack_paths(folder, pack)
    why = P.repo_problem(folder, d, pack_path, report_path)
    if why:
        raise ImportRefused(why)
    old = P.existing_pack(pack_path)
    if old is not None and not P.was_imported(old) and not replace:
        raise ImportRefused(f"packs/{pack}.yaml wasn't written by the importer (a hand-made or edited pack); "
                            "pass --replace to overwrite it, or import into another pack name")
    old_audience = old.get("audience") if old and old.get("audience") in P.AUDIENCES else None
    final = audience or old_audience or "gm"
    span = parse_pages(pages)
    res = parse_book(Path(source), kind, span, cls)
    rep = Report(kind=kind, pack=pack, source=Path(source).name, skipped=list(res.skipped),
                 warnings=list(res.warnings), audience=final)
    if old is not None and not P.was_imported(old):
        rep.notes.append(f"replaced a pack the importer didn't write (--replace); its {len(old.get('entries') or [])} "
                         "entries are gone")
    if old_audience and old_audience != final:
        rep.notes.append(f"audience changed from {old_audience} to {final}")
    elif final == "all":
        rep.notes.append("audience all" + (" (kept from the existing pack)" if old_audience else "")
                         + ": every player in the campaign can read this pack")
    entries, seen = [], set()
    for data in res.entries:
        e = to_pack(kind, dict(data))
        key = (e["kind"], e["slug"])
        if key in seen:
            rep.skipped.append((e["name"], f"a second {e['kind']} with the slug {e['slug']}"))
            continue
        ok, err = P.validate(e, e["name"])
        if err:
            rep.skipped.append((e["name"], f"the pack loader refused it: {err}"))
            continue
        seen.add(key)
        entries.append(e)
        rep.names.append(e["name"])
    rep.parsed = len(entries)
    others = other_packs(folder, pack) if folder.is_dir() else {}
    for e in entries:
        where = f"{e['kind']} {e['slug']} ({e['name']})"
        if e["slug"] in srd_slugs(e["kind"]):
            rep.warnings.append((where, "replaces the SRD entry with this slug for this campaign"))
        if (e["kind"], e["slug"]) in others:
            rep.warnings.append((where, f"pack {others[(e['kind'], e['slug'])]} has this slug too; "
                                        "a lookup finds only one of them"))
    if dry_run:
        return rep
    if not entries:
        reasons = "; ".join(f"{w}: {r}" for w, r in rep.skipped[:3])
        raise ImportRefused(f"nothing of the kind {kind!r} was read from {rep.source}, so no pack was written"
                            + (f" ({reasons})" if reasons else ""))
    _ensure_campaign(folder)
    try:
        rep.pack_path = P.write_pack(folder, pack, entries, final, imported={"book": rep.source, "kind": kind},
                                     replace=replace, report=rep.text())
    except P.PackFileError as e:
        raise ImportRefused(str(e)) from None
    rep.report_path = report_path
    return rep


def main(args) -> int:
    import sys
    try:
        rep = run(args.book, args.kind, args.pack, args.campaign, dry_run=args.dry_run, audience=args.audience,
                  pages=args.pages, cls=getattr(args, "cls", None), replace=getattr(args, "replace", False))
    except (ImportRefused, P.PackFileError) as e:
        print(f"dmsuite: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"dmsuite: can't write the pack: {e}", file=sys.stderr)
        return 1
    if rep.audience == "all":
        print(f"dmsuite: note: pack {rep.pack} has audience all, so every player in the campaign can read it",
              file=sys.stderr)
    print(rep.text(limit=10 if args.dry_run else 0).rstrip())
    if not args.dry_run:
        print(f"wrote {rep.pack_path} and {rep.report_path}")
    return 0
