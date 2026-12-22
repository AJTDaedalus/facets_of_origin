"""Generate the PHB/MM Manual term index from the Glossary.

Facets of Origin is digital-first (Brain ruling B2, docs/DECISIONS.md) — a
page-number index is meaningless, so the right artifact is a term -> section
map with links, generated from the books rather than hand-maintained. A
hand-written index in a moving ruleset goes stale, and a stale index
misdirects with confidence.

The Glossary is the term list: every entry's base term (the bold word or
phrase before any parenthetical variants, e.g. "Condition" out of
"Condition (Tier 1/2/3)") is looked up across every file in `player_handbook/`
and `mm_manual/`, and every heading under which it appears — in the heading
itself or the body text below it — becomes one linked entry.

Usage:
    cd software
    python -m tools.build_index            # regenerate player_handbook/Index.md
    python -m tools.build_index --check     # exit 1 if regeneration would change the file

See docs/DESIGN_production_apparatus.md §4.9 and TASKS PA-10.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PLAYER_HANDBOOK = REPO_ROOT / "player_handbook"
MM_MANUAL = REPO_ROOT / "mm_manual"
GLOSSARY = PLAYER_HANDBOOK / "Glossary.md"
INDEX_FILE = PLAYER_HANDBOOK / "Index.md"

# Apparatus, not content — excluded from the indexed corpus.
#
# Index.md is this generator's own output; feeding it back in would let each run
# index the last one. The Glossary bolds every term by definition, so indexing it
# gives all 54 terms an identical, useless "Glossary — Glossary" self-reference —
# and the *Defined in* pointer already sends the reader there. The ToC and Front
# Matter are navigation furniture that mention terms without ever ruling on them.
NOT_INDEXED = {
    "Index.md",
    "Glossary.md",
    "Table_of_Contents.md",
    "Front_Matter.md",
}

# "**Term** — definition..." at the start of a line. Only the bold term is
# captured; the definition and chapter pointer aren't needed here.
_GLOSSARY_TERM = re.compile(r"^\*\*(.+?)\*\* — ", re.M)

_HEADING = re.compile(r"^(#{1,6})[ \t]+(\S.*?)\s*$", re.M)

# A chapter token that is a bare or dotted roman numeral ("I", "II.4b") — the
# PHB's own chapter-numbering convention (see test_docs_consistency.py).
_ROMAN_CHAPTER = re.compile(r"^[IVX]+(\.\d+[a-c]?)?$")
_MM_CHAPTER = re.compile(r"^MM\d$")


def parse_glossary_terms(glossary_path: Path = GLOSSARY) -> list[str]:
    """Every glossary entry's base term, in file order.

    "Posture (Aggressive/Measured/Defensive/Withdrawn)" yields "Posture" —
    the parenthetical variants aren't separately indexed, matching
    test_docs_consistency.py's INV-3 base-term convention.
    """
    return [
        raw.split("(")[0].strip()
        for raw in _GLOSSARY_TERM.findall(glossary_path.read_text(encoding="utf-8"))
    ]


# The same entry shape as _GLOSSARY_TERM, but also capturing the trailing
# chapter pointer: `**Resolve** — ... *(MM1)*`. The books write bare `MM1`, not
# "Chapter MM1", so the "Chapter " prefix is optional.
_GLOSSARY_POINTER = re.compile(
    r"^\*\*(.+?)\*\* — .+? \*\((?:Chapter )?([A-Za-z0-9.]+)\)\*\s*$", re.M
)


def parse_glossary_pointers(glossary_path: Path = GLOSSARY) -> dict[str, str]:
    """{base term: chapter token} — where the Glossary says each term is defined.

    This is the anchor an index most owes its reader: the one place the term is
    actually *defined*. Terms like "Resolve" are named in no heading anywhere,
    so without this they would surface only as a scatter of bolded rule
    statements with no canonical home.
    """
    return {
        raw.split("(")[0].strip(): chapter
        for raw, chapter in _GLOSSARY_POINTER.findall(glossary_path.read_text(encoding="utf-8"))
    }


def _chapter_files() -> dict[str, Path]:
    """{chapter token: file}, keyed on the filename prefix ("II.4b", "MM1")."""
    return {path.name.split("_", 1)[0]: path for path in _book_files()}


def _chapter_label(path: Path) -> str:
    """A human-readable chapter label for a book file, from its filename."""
    token = path.stem.split("_", 1)[0]
    if _ROMAN_CHAPTER.match(token) or _MM_CHAPTER.match(token):
        return token
    return path.stem.replace("_", " ")


def _slugify(heading: str) -> str:
    """A GitHub-flavored-markdown-style anchor for a heading.

    GitHub emits one hyphen per whitespace character, not one per run of
    whitespace — "Zahna — The Scholar" (em-dash stripped, leaving two spaces)
    anchors to "zahna--the-scholar", not "zahna-the-scholar". Collapsing the
    run with `\\s+` produces an anchor GitHub never generates.
    """
    slug = heading.strip().lower()
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"\s", "-", slug)
    return slug


def find_term_sections(term: str, path: Path) -> list[tuple[str, str]]:
    """[(heading text, anchor), ...] of the sections in `path` that are *about*
    `term` — not every section that happens to say the word.

    Indexing every mention produces an index that points nowhere: under the
    old any-mention rule "Tier" resolved to 72 sections and "Difficulty" to 70,
    which is a concordance, not an index. Occurrences are ranked, and the best
    rank present in a file wins outright:

      1. the term is in the section's **heading** — the section is about it;
      2. failing that, the term appears in **bold** in the body — the books bold
         a term at the point where they state its rule.

    A bare prose mention is not an index entry. Returns [] if the term appears
    only in passing, or not at all.
    """
    text = path.read_text(encoding="utf-8")
    word = re.compile(rf"\b{re.escape(term)}\b", re.IGNORECASE)
    bold = re.compile(rf"\*\*[^*]*\b{re.escape(term)}\b[^*]*\*\*", re.IGNORECASE)
    headings = list(_HEADING.finditer(text))

    in_heading: list[tuple[str, str]] = []
    in_bold: list[tuple[str, str]] = []
    for i, match in enumerate(headings):
        end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
        section_text = text[match.start():end]
        heading_text = match.group(2)
        entry = (heading_text, _slugify(heading_text))
        if word.search(heading_text):
            in_heading.append(entry)
        elif bold.search(section_text):
            in_bold.append(entry)

    return in_heading or in_bold


def _book_files() -> list[Path]:
    """Every markdown file in both books except the generated index itself."""
    files = sorted(PLAYER_HANDBOOK.glob("*.md"), key=lambda p: p.name) + sorted(MM_MANUAL.glob("*.md"), key=lambda p: p.name)
    return [f for f in files if f.name not in NOT_INDEXED]


def _file_link(path: Path) -> str:
    """A markdown link to a book file, relative to player_handbook/ (where
    Index.md lives)."""
    if path.parent == MM_MANUAL:
        return f"../mm_manual/{path.name}"
    return path.name


def _link(path: Path, anchor: str) -> str:
    """A markdown link to a heading within a book file."""
    return f"{_file_link(path)}#{anchor}"


def build_index(
    terms: list[str] | None = None, files: list[Path] | None = None
) -> dict[str, list[tuple[Path, str, str]]]:
    """{term: [(file, heading, anchor), ...]}, in book-walk order per term."""
    terms = parse_glossary_terms() if terms is None else terms
    files = _book_files() if files is None else files

    index: dict[str, list[tuple[Path, str, str]]] = {}
    for term in terms:
        occurrences = []
        for path in files:
            for heading, anchor in find_term_sections(term, path):
                occurrences.append((path, heading, anchor))
        index[term] = occurrences
    return index


def render_index(
    index: dict[str, list[tuple[Path, str, str]]],
    pointers: dict[str, str] | None = None,
) -> str:
    pointers = pointers or {}
    chapters = _chapter_files() if pointers else {}
    lines = [
        "# Index",
        "",
        "*Generated by `software/tools/build_index.py` from the "
        "[Glossary](Glossary.md) term list — do not edit by hand. "
        "Regenerating this file should produce no diff (INV-4); if it "
        "doesn't, the index was stale.*",
        "",
        "*Each term lists the sections that **define or rule on** it — the "
        "sections it is about — not every passing mention.*",
        "",
        "---",
        "",
    ]
    for term in sorted(index, key=str.lower):
        lines.append(f"## {term}")
        lines.append("")

        source = chapters.get(pointers.get(term, ""))
        if source is not None:
            lines.append(
                f"*Defined in [{_chapter_label(source)}]({_file_link(source)}).*"
            )
            lines.append("")

        occurrences = index[term]
        if not occurrences:
            lines.append("_No sections found._")
        else:
            for path, heading, anchor in occurrences:
                label = _chapter_label(path)
                lines.append(f"- [{label} — {heading}]({_link(path, anchor)})")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def generate_index_text() -> str:
    return render_index(build_index(), parse_glossary_pointers())


def main() -> int:
    check = "--check" in sys.argv
    text = generate_index_text()
    if check:
        current = INDEX_FILE.read_text(encoding="utf-8") if INDEX_FILE.exists() else None
        if current != text:
            print("Index.md is stale — run `python -m tools.build_index` to regenerate.")
            return 1
        print("Index.md is up to date.")
        return 0
    INDEX_FILE.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {INDEX_FILE.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
