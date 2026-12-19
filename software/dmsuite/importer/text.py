"""Book text for the importers (TASKS T6.32): pdftotext's layout output, split into columns and read in order.

A book page from `pdftotext -layout` is two columns side by side. `page_lines` finds the gutter (the run of
blank character positions nearly every line shares) and returns the left column, then the right; a page with
no clear gutter comes back whole. `book_lines` does that for every page (pages are separated by form feeds)
and drops the lines that are only a page number, so a block that runs from one column or page into the next
reads as one run of lines. Scanned books carry recognition slips (l for 1, a space inside a word); `num`,
`loose` and `squash` help the parsers read through them.
"""
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


class SourceError(ValueError):
    """The book can't be read."""


@dataclass(frozen=True)
class Line:
    page: int
    text: str
    col: int = 0          # 0 left (or a one-column page), 1 right
    row: int = 0          # the line's row on its page, so "above" can be asked across columns


PDFTOTEXT_TIMEOUT = 600            # seconds; a whole book takes a few


def read_source(path: Path, raw: bool = False) -> str:
    """The book's text: a .txt as it is, a PDF through `pdftotext -layout`, or with `raw` through
    `pdftotext -raw` (the text in the order it's stored, which keeps some lists the layout mode loses)."""
    path = Path(path)
    if not path.is_file():
        raise SourceError(f"{path} isn't a file")
    if path.suffix.lower() == ".pdf":
        exe = shutil.which("pdftotext")
        if not exe:
            raise SourceError("pdftotext isn't installed (poppler-utils); extract the text yourself and pass the .txt")
        try:     # an absolute path, so a file named like an option ("-upw.pdf") is read as a file (review N6)
            done = subprocess.run([exe, "-raw" if raw else "-layout", str(path.resolve()), "-"], capture_output=True,
                                  timeout=PDFTOTEXT_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise SourceError(f"pdftotext took over {PDFTOTEXT_TIMEOUT} s on {path.name}; extract the text "
                              "yourself and pass the .txt") from None
        if done.returncode != 0:
            raise SourceError(f"pdftotext couldn't read {path.name}: {done.stderr.decode(errors='replace')[:200]}")
        return done.stdout.decode("utf-8", errors="replace")
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        raise SourceError(f"can't read {path}: {e}") from None


def _gutter(lines: list[str]) -> int | None:
    """The column where the right half starts, or None for a one-column page: the column, in the middle part
    of the page, where the most lines start text after a run of spaces, with few lines running through it."""
    long = [ln for ln in lines if ln.strip()]
    if len(long) < 4:
        return None
    width = max(len(ln.rstrip()) for ln in long)
    if width < 70:
        return None
    best, best_x = None, None
    for x in range(max(2, width * 3 // 10), width * 7 // 10):
        starts = sum(1 for ln in long if len(ln) > x and ln[x] != " " and ln[x - 2:x] == "  ")
        if starts < 3:
            continue
        reach = [ln for ln in long if len(ln.rstrip()) > x]
        cross = sum(1 for ln in reach if ln[x - 1] != " ")
        if cross > 0.2 * len(reach):
            continue
        score = starts - 2 * cross
        if best is None or score > best:
            best, best_x = score, x
    return best_x


def _split(line: str, x: int) -> tuple[str, str]:
    if len(line) <= x:
        return line, ""
    if line[x - 1] == " ":
        return line[:x], line[x:]
    # a word sits on the gutter: find a run of two spaces nearby
    for d in range(1, 9):
        for c in (x - d, x + d):
            if 2 <= c < len(line) and line[c - 1] == " " and line[c - 2] == " ":
                return line[:c], line[c:]
    return line, ""


def _dedent(col: list[str]) -> list[str]:
    ind = [len(ln) - len(ln.lstrip()) for ln in col if ln.strip()]
    cut = min(ind) if ind else 0
    return [ln[cut:].rstrip() for ln in col]


PAGE_NUMBER = re.compile(r"^\s*\d{1,3}\s*$")


def page_rows(page: str) -> list[tuple[int, int, str]]:
    """One page's lines in reading order, left column then right, as (column, row, text)."""
    lines = [ln.replace("\t", "    ") for ln in page.split("\n")]
    x = _gutter(lines)
    if x is None:
        return [(0, r, ln.rstrip()) for r, ln in enumerate(lines)]
    left, right = [], []
    for ln in lines:
        a, b = _split(ln, x)
        left.append(a)
        right.append(b)
    return [(0, r, t) for r, t in enumerate(_dedent(left))] + [(1, len(lines), "")] + \
        [(1, r, t) for r, t in enumerate(_dedent(right))]


def page_lines(page: str) -> list[str]:
    """One page's lines in reading order: left column, then right."""
    return [t for _, _, t in page_rows(page)]


def _furniture(rows: list[tuple[int, int, str]]) -> set[tuple[int, int]]:
    """A page's running head or foot and scan specks: a short line of capitals at the very bottom of a column
    (the book's running foot), and lines that are mostly not letters."""
    out = set()
    for col in (0, 1):
        filled = [(r, t) for c, r, t in rows if c == col and t.strip()]
        others = [r for c, r, t in rows if c != col and t.strip() and not PAGE_NUMBER.match(t)]
        if filled:
            r, t = filled[-1]
            letters = [ch for ch in t if ch.isalpha()]
            if r > max(others, default=-1) and len(t.strip()) < 60 and letters and \
                    sum(ch.isupper() for ch in letters) / len(letters) > 0.7 and not t.strip().endswith("."):
                prev = [x for x in filled if x[0] < r]
                if not prev or prev[-1][0] < r - 2:
                    out.add((col, r))
    for c, r, t in rows:
        s = t.strip()
        if s and len(s) < 25 and sum(ch.isalnum() for ch in s) < 0.5 * len(s.replace(" ", "")):
            out.add((c, r))
    return out


def book_lines(text: str, pages: tuple[int, int] | None = None, mend_words: bool = True) -> list[Line]:
    """Every page's lines in reading order, page numbers dropped, scan slips mended (see `mend`). `pages`
    keeps a range (1-based, inclusive)."""
    from dmsuite.importer.mend import mend
    out: list[Line] = []
    for n, page in enumerate(text.split("\f"), 1):
        if pages and not pages[0] <= n <= pages[1]:
            continue
        rows = page_rows(page)
        skip = _furniture(rows)
        for col, row, ln in rows:
            if PAGE_NUMBER.match(ln) or (col, row) in skip:
                ln = ""
            out.append(Line(n, mend(ln) if mend_words else ln, col, row))
        out.append(Line(n, "", 1, 10 ** 6))
    return out


# --- reading through recognition slips -------------------------------------------------------------------

_DIGITS = str.maketrans({"l": "1", "I": "1", "|": "1", "O": "0", "o": "0"})
NUM = r"(?<![A-Za-z])[0-9lI|O](?:[0-9lI|Oo,]|\s(?=\d))*"


def num(s: str | None) -> int | None:
    """A number as a scan may give it: "l2" is 12, "1 20" is 120. None if it isn't one."""
    if s is None:
        return None
    t = re.sub(r"[\s,]", "", str(s)).translate(_DIGITS)
    return int(t) if t.isdigit() else None


def loose(phrase: str) -> str:
    """A regex for a phrase that tolerates spaces inside words and between them: "Hit Points" matches
    "Hit Po ints" and "HitPoints"."""
    parts = []
    for ch in phrase:
        if ch == " ":
            parts.append(r"\s*")
        else:
            parts.append(re.escape(ch) + r"\s?")
    return "".join(parts).rstrip("?").removesuffix(r"\s")


def squash(s: str) -> str:
    """Lowercase letters only, for matching words a scan broke up."""
    return re.sub(r"[^a-z]", "", s.lower())


def clean(s: str) -> str:
    """Spacing tidied: one space between words, none before punctuation."""
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\s+([,.;:)])", r"\1", s)
    s = re.sub(r"([(])\s+", r"\1", s)
    return s


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower().replace("'", "").replace("’", "")).strip("-")[:64].strip("-")


def title(s: str) -> str:
    """A heading as a name: "BUGBEAR CHIEF" or "BuGBEAR CHIEF" is "Bugbear Chief"."""
    small = {"of", "the", "and", "or", "in", "on", "a", "an", "to", "from", "with", "for", "at", "by"}
    words = clean(s).split(" ")
    out = []
    for i, w in enumerate(words):
        lw = w.lower()
        if i and lw in small:
            out.append(lw)
        else:
            out.append("-".join(p[:1].upper() + p[1:].lower() for p in lw.split("-")) if lw else lw)
    return " ".join(out)


def failed(e: Exception) -> str:
    """A skip's reason for an entry whose parse raised (review I3)."""
    return f"couldn't be read ({type(e).__name__}: {str(e)[:120]})"


@dataclass
class Result:
    """What a parser read: entries in the pack's shape ({kind, slug, name, data}), blocks it skipped with the
    reason, and warnings about entries it kept (a field it couldn't read, text left as text)."""
    entries: list = field(default_factory=list)
    skipped: list = field(default_factory=list)          # (where, reason)
    warnings: list = field(default_factory=list)         # (name, warning)


SPELL_LIST_LINE = re.compile(r"^\s*(?:[-•]\s*)?(?:Cantrips?\s*\(|\d\s*(?:st|nd|rd|th)\s*level\s*\(|At\s*will\s*:|"
                             r"\d\s*[/fl]\s*day)", re.I)


def join(lines: list[str]) -> str:
    """Wrapped lines as paragraphs: lines run together with spaces, a word broken by a hyphen at a line's end
    joined, and a spell-list line ("1st level (4 slots): ...") or a bullet kept on a line of its own."""
    out = ""
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        if not out:
            out = s
        elif SPELL_LIST_LINE.match(s) or s.startswith(("•", "- ", "*")):
            out += "\n" + s
        elif re.search(r"[a-z]-$", out) and s[:1].islower():
            # a word broken at the line's end; a hyphenated compound ("mud-filled") keeps its hyphen
            a = re.search(r"([A-Za-z]+)-$", out).group(1)
            b = re.match(r"[A-Za-z]+", s)
            b = b.group(0) if b else ""
            from dmsuite.importer.mend import known
            keep = known(a) and known(b) and not known(a + b)
            out = (out if keep else out[:-1]) + s
        else:
            out += " " + s
    return clean_spacing(out)


def clean_spacing(s: str) -> str:
    """Spaces tidied around punctuation, line breaks kept."""
    return "\n".join(clean(p) for p in s.split("\n"))
