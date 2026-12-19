"""The import command (TASKS T6.32): a book in, a private pack out (DECISIONS P6-D2).

    python -m dmsuite import BOOK.pdf --kind monster --pack my-monsters --campaign ~/campaigns/books

The book is read with pdftotext (or given as a .txt), parsed by the kind's parser, and written to
`packs/<pack>.yaml` in the campaign folder through the pack writer, whole and in one rename, with
`audience: gm` unless told otherwise. A report (what was parsed, what was skipped and why, warnings) goes
beside it as `packs/<pack>.report.txt`. Every entry is checked with the pack loader's own validation before
it's written, so the pack loads clean. The command refuses any campaign folder inside a git repository, so
book text can't land in a repo by mistake. `--dry-run` reads and parses and writes nothing.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from dmsuite.compendium import packs as P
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

    def text(self, limit: int | None = None) -> str:
        lines = [f"import of {self.source} as {self.kind} into pack {self.pack}",
                 f"parsed {self.parsed}, skipped {len(self.skipped)}, warnings {len(self.warnings)}"]
        if self.skipped:
            lines.append("")
            lines.append("skipped:")
            lines += [f"  {w}: {why}" for w, why in self.skipped[:limit]]
        if self.warnings:
            lines.append("")
            lines.append("warnings:")
            lines += [f"  {w}: {why}" for w, why in self.warnings[:limit]]
        return "\n".join(lines) + "\n"


def git_root(path: Path) -> Path | None:
    """The nearest folder at or above `path` holding a .git (a folder, or a worktree's file)."""
    p = Path(path).expanduser().resolve()
    for d in (p, *p.parents):
        if (d / ".git").exists():
            return d
    return None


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
    lines = book_lines(text, pages)
    if kind == "subclass":
        return E.parse_subclasses(lines, cls=cls)
    return KINDS[kind](lines)


def run(source, kind: str, pack: str, campaign, dry_run: bool = False, audience: str = "gm",
        pages: str | None = None, cls: str | None = None) -> Report:
    """Import one book as one kind into one pack. Raises ImportRefused before writing anything if it can't."""
    if kind not in KINDS:
        raise ImportRefused(f"kind must be one of {', '.join(KINDS)}")
    if not P.PACK_NAME.fullmatch(pack or ""):
        raise ImportRefused(f"pack name {pack!r} must be lowercase letters, digits, dashes and underscores")
    if audience not in P.AUDIENCES:
        raise ImportRefused("audience must be gm or all")
    folder = Path(campaign).expanduser().resolve()
    root = git_root(folder)
    if root is not None:
        raise ImportRefused(f"{folder} is inside a git repository ({root}); book content goes only to a "
                            "private folder outside any repository")
    span = parse_pages(pages)
    res = parse_book(Path(source), kind, span, cls)
    rep = Report(kind=kind, pack=pack, source=Path(source).name, skipped=list(res.skipped),
                 warnings=list(res.warnings))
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
    if dry_run:
        return rep
    if not entries:
        reasons = "; ".join(f"{w}: {r}" for w, r in rep.skipped[:3])
        raise ImportRefused(f"nothing of the kind {kind!r} was read from {rep.source}, so no pack was written"
                            + (f" ({reasons})" if reasons else ""))
    _ensure_campaign(folder)
    rep.pack_path = P.write_pack(folder, pack, entries, audience)
    rep.report_path = folder / "packs" / f"{pack}.report.txt"
    P._atomic_write(rep.report_path, rep.text())
    return rep


def main(args) -> int:
    import sys
    try:
        rep = run(args.book, args.kind, args.pack, args.campaign, dry_run=args.dry_run, audience=args.audience,
                  pages=args.pages, cls=getattr(args, "cls", None))
    except (ImportRefused, P.PackFileError) as e:
        print(f"dmsuite: {e}", file=sys.stderr)
        return 1
    print(rep.text(limit=10 if args.dry_run else 0).rstrip())
    if not args.dry_run:
        print(f"wrote {rep.pack_path} and {rep.report_path}")
    return 0
