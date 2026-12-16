"""The codex (TASKS T1.9, T1.10): the setting book's Markdown, read in place (DESIGN D-S12).

Each `.md` file under the book folder is an entry, identified by its path without the extension
(`people/mira`). Front matter (YAML between `---` lines) gives `kind`, `tags`, `aliases`, `title`,
`status`, `date`. The title is the front matter's `title`, else the first `# heading`, else the file name.

    [[target]]  [[target|label]]  [[target#Heading]]     links, resolved by path, file name, title or alias
    :::secret id=name                                     a DM-only block; the id is optional (without one,
    ...                                                   it's a hash of the text, so editing the text
    :::                                                   hides it again)

Nothing here writes to the book. Reveal state is live table state, kept in the database.
"""
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

MAX_FILES = 5000
MAX_BYTES = 2 * 1024 * 1024
LINK = re.compile(r"\[\[([^\]|#\n]+)(?:#([^\]|\n]+))?(?:\|([^\]\n]+))?\]\]")
SECRET = re.compile(r"^:::secret(?:[ \t]+id=([A-Za-z0-9_\-]{1,48}))?[ \t]*\n(.*?)^:::[ \t]*$\n?", re.M | re.S)


@dataclass
class Secret:
    id: str
    text: str


@dataclass
class Link:
    target: str
    anchor: str | None
    label: str


@dataclass
class Entry:
    path: str
    title: str
    kind: str = ""
    tags: list = field(default_factory=list)
    aliases: list = field(default_factory=list)
    front: dict = field(default_factory=dict)
    body: str = ""
    secrets: list = field(default_factory=list)
    links: list = field(default_factory=list)
    errors: list = field(default_factory=list)

    @property
    def full_text(self) -> str:
        return f"{self.title}\n{self.body}"

    @property
    def public_text(self) -> str:
        return f"{self.title}\n{SECRET.sub('', self.body)}"

    def render(self, revealed: set[str], gm: bool) -> str:
        """The body for one viewer: unrevealed secret blocks removed (for a GM, every block is shown, marked)."""
        def keep(m):
            sid = m.group(1) or _secret_id(m.group(2))
            if gm:
                return f"> **Secret ({sid}{', revealed' if sid in revealed else ''})**\n>\n" + \
                       "\n".join("> " + line for line in m.group(2).rstrip("\n").split("\n")) + "\n\n"
            return m.group(2) + "\n" if sid in revealed else ""
        return SECRET.sub(keep, self.body)

    def visible_links(self, revealed: set[str], gm: bool) -> list[Link]:
        return [Link(t, a, lab) for t, a, lab in _links(self.render(revealed, gm))]


def _secret_id(text: str) -> str:
    return "s" + hashlib.sha1(text.strip().encode()).hexdigest()[:8]


def _links(text: str) -> list[tuple[str, str | None, str]]:
    return [(m.group(1).strip(), (m.group(2) or "").strip() or None, (m.group(3) or m.group(1)).strip())
            for m in LINK.finditer(text)]


def _strings(v) -> list[str]:
    if isinstance(v, str):
        return [v]
    return [str(x) for x in v] if isinstance(v, list) else []


def parse_entry(path: str, text: str) -> Entry:
    front, body, errors = {}, text, []
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end != -1:
            raw, body = text[4:end], text[end + 4:].lstrip("\n")
            try:
                front = yaml.safe_load(raw) or {}
                if not isinstance(front, dict):
                    errors.append("front matter isn't a mapping")
                    front = {}
            except yaml.YAMLError as e:
                errors.append(f"front matter isn't valid YAML: {str(e).splitlines()[0]}")
                front = {}
    heading = re.search(r"^#\s+(.+)$", body, re.M)
    title = str(front.get("title") or (heading.group(1).strip() if heading else Path(path).name))
    secrets = [Secret(m.group(1) or _secret_id(m.group(2)), m.group(2)) for m in SECRET.finditer(body)]
    return Entry(path=path, title=title, kind=str(front.get("kind", "")), tags=_strings(front.get("tags")),
                 aliases=_strings(front.get("aliases")), front={k: v for k, v in front.items() if isinstance(k, str)},
                 body=body, secrets=secrets, links=[Link(*x) for x in _links(body)], errors=errors)


def _words(s: str) -> list[str]:
    return re.findall(r"[\w']+", s.lower())


class Book:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.entries: dict[str, Entry] = {}
        self.signature: tuple | None = None
        self.problems: list[str] = []
        self._names: dict[str, str] = {}

    def _scan(self) -> list[tuple[Path, str, tuple]]:
        out = []
        if not self.root.is_dir():
            return out
        for p in sorted(self.root.rglob("*.md")):
            if len(out) >= MAX_FILES:
                break
            try:
                st = p.stat()
            except OSError:
                continue
            if not p.is_file():
                continue
            key = p.relative_to(self.root).with_suffix("").as_posix()
            out.append((p, key, (key, st.st_size, st.st_mtime_ns)))
        return out

    def refresh(self) -> bool:
        """Re-read the book if any file changed. Returns whether anything did."""
        files = self._scan()
        sig = tuple(s for _, _, s in files)
        if sig == self.signature:
            return False
        entries, problems = {}, []
        for p, key, (_, size, _) in files:
            if size > MAX_BYTES:
                problems.append(f"{key}: larger than {MAX_BYTES // (1024 * 1024)} MB, skipped")
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as e:
                problems.append(f"{key}: can't read it ({type(e).__name__})")
                continue
            entries[key] = parse_entry(key, text)
        names = {}
        for key, e in entries.items():                     # later rules don't override earlier ones
            for name in (key, Path(key).name, e.title, *e.aliases):
                names.setdefault(name.lower(), key)
        self.entries, self._names, self.problems, self.signature = entries, names, problems, sig
        return True

    def resolve(self, target: str) -> str | None:
        return self._names.get(target.strip().lower())

    def backlinks(self, path: str) -> list[str]:
        return sorted(src for src, e in self.entries.items()
                      if src != path and any(self.resolve(l.target) == path for l in e.links))

    def broken_links(self) -> list[tuple[str, str]]:
        return sorted((src, l.target) for src, e in self.entries.items() for l in e.links if not self.resolve(l.target))

    def search(self, q: str, gm: bool, visible: dict[str, set] | None = None, limit: int = 50) -> list[dict]:
        """GMs search every entry's full text; others search revealed entries, minus unrevealed secrets."""
        words = _words(q)[:12]
        if not words:
            return []
        hits = []
        for path, e in self.entries.items():
            if gm:
                text = e.full_text
            elif visible is not None and path in visible:
                text = f"{e.title}\n{e.render(visible[path], gm=False)}"
            else:
                continue
            low, title = text.lower(), e.title.lower()
            if all(w in low for w in words):
                score = sum(3 if w in title else 1 for w in words)
                hits.append((-score, e.title.lower(), {"path": path, "title": e.title, "kind": e.kind}))
        return [h for *_, h in sorted(hits, key=lambda x: x[:2])][:limit]
