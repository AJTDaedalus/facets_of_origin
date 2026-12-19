"""The codex (TASKS T1.9, T1.10; hardened after docs/REVIEW_dmsuite_p1_codex.md): the setting book's Markdown,
read in place (DESIGN D-S12).

Each `.md` file under the book folder is an entry, identified by its path without the extension
(`people/mira`). Hidden files and folders (a name starting with ".") and symlinks leading out of the book are
skipped. Front matter (YAML between `---` lines) gives `kind`, `tags`, `aliases`, `title`, `status`, `date`.
The title is the front matter's `title`, else the first `# heading` outside any secret, else the file name.

    [[target]]  [[target|label]]  [[target#Heading]]     links, resolved by path, file name, title or alias
    :::secret id=name                                     a DM-only block; the id is optional
    ...
    :::

Secret blocks fail closed. Any line that looks like an opener starts one, whatever its indent, case, quote or
list marker or attributes, even inside a code fence; a block with no closer runs to the end of the file; a
`:::` inside a code fence that started within the block doesn't close it; a nested opener belongs to the
outer block. Odd openers and unclosed blocks are reported to the DM. Without an id, a block's id is a hash of
its text, so editing the text hides it again. Nothing here writes to the book.
"""
import hashlib
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

MAX_FILES = 5000
MAX_BYTES = 2 * 1024 * 1024
LINK = re.compile(r"\[\[([^\]|#\n]+)(?:#([^\]|\n]+))?(?:\|([^\]\n]+))?\]\]")
PREFIX = re.compile(r"^(?:\s*(?:>|[-*+]\s|\d+[.)]\s))*\s*")
OPENER = re.compile(r"^:{3,}\s*secret\b(.*)$", re.I)
CANONICAL_ID = re.compile(r"^\s+id=([A-Za-z0-9_\-]{1,48})\s*$")
FENCE = re.compile(r"^(```|~~~)")


@dataclass
class Secret:
    id: str
    text: str


@dataclass
class Link:
    target: str
    anchor: str | None
    label: str


def _core(line: str) -> str:
    """A line without indent and quote or list markers, for recognising block markers."""
    return PREFIX.sub("", line, count=1).rstrip()


def _secret_id(text: str) -> str:
    return "s" + hashlib.sha1(text.strip().encode()).hexdigest()[:8]


def _links(text: str) -> list[tuple[str, str | None, str]]:
    return [(m.group(1).strip(), (m.group(2) or "").strip() or None, (m.group(3) or m.group(1)).strip())
            for m in LINK.finditer(text)]


def split_secrets(body: str) -> tuple[list, list[str]]:
    """Body -> segments, each ("text", str) or ("secret", raw_id_or_None, inner_text), and problems."""
    lines = body.split("\n")
    segs, problems, buf = [], [], []
    i = 0
    while i < len(lines):
        core = _core(lines[i])
        m = OPENER.match(core)
        if not m:
            buf.append(lines[i])
            i += 1
            continue
        if buf:
            segs.append(("text", "\n".join(buf) + "\n"))
            buf = []
        attrs = m.group(1)
        idm = CANONICAL_ID.match(attrs) if attrs.strip() else None
        if attrs.strip() and not idm:
            problems.append(f"line {i + 1}: unusual secret opener {lines[i].strip()!r}; it was treated as a secret")
        elif core != lines[i].rstrip():
            problems.append(f"line {i + 1}: a secret opener inside a quote, list or indent; it was treated as a secret")
        depth, fence, inner, start = 1, False, [], i
        i += 1
        while i < len(lines):
            c = _core(lines[i])
            if FENCE.match(c):
                fence = not fence
            elif not fence and OPENER.match(c):
                depth += 1
                problems.append(f"line {i + 1}: a secret inside a secret; it reveals with the outer block")
                i += 1
                continue
            elif not fence and c == ":::":
                depth -= 1
                if depth == 0:
                    i += 1
                    break
                i += 1
                continue
            inner.append(lines[i])
            i += 1
        else:
            if depth > 0:
                problems.append(f"line {start + 1}: a secret block is never closed; it hides everything to the end")
        segs.append(("secret", idm.group(1) if idm else None, "\n".join(inner) + "\n"))
    if buf:
        segs.append(("text", "\n".join(buf)))
    return segs, problems


@dataclass
class Entry:
    path: str
    title: str
    kind: str = ""
    tags: list = field(default_factory=list)
    aliases: list = field(default_factory=list)
    front: dict = field(default_factory=dict)
    body: str = ""
    segments: list = field(default_factory=list)
    secrets: list = field(default_factory=list)
    links: list = field(default_factory=list)
    errors: list = field(default_factory=list)

    @property
    def full_text(self) -> str:
        return f"{self.title}\n{self.body}"

    @property
    def public_text(self) -> str:
        return f"{self.title}\n{self.render(set(), gm=False)}"

    def render(self, revealed: set[str], gm: bool) -> str:
        """The body for one viewer. Players get revealed secret blocks as plain text and nothing of the rest;
        GMs get every block, quoted and labelled."""
        out, k = [], 0
        for seg in self.segments:
            if seg[0] == "text":
                out.append(seg[1])
                continue
            sid, text = self.secrets[k].id, seg[2]
            k += 1
            if gm:
                # an author's id names the secret; a generated hash doesn't, so those go by number (T6.15)
                note = ", revealed" if sid in revealed else ""
                name = f"Secret {k}{note}" if re.fullmatch(r"s[0-9a-f]{8}(-\d+)?", sid) and \
                    sid.split("-")[0] == _secret_id(text) else f"Secret ({sid}{note})"
                label = f"> **{name}**\n>\n"
                out.append(label + "\n".join("> " + line for line in text.rstrip("\n").split("\n")) + "\n\n")
            elif sid in revealed:
                out.append(text)
        return "".join(out)

    def visible_links(self, revealed: set[str], gm: bool) -> list[Link]:
        return [Link(*x) for x in _links(self.render(revealed, gm))]


def _strings(v) -> list[str]:
    if isinstance(v, str):
        return [v]
    return [str(x) for x in v] if isinstance(v, list) else []


def parse_entry(path: str, text: str) -> Entry:
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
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
    segs, problems = split_secrets(body)
    errors += problems
    secrets, seen = [], {}
    for seg in segs:
        if seg[0] == "secret":
            sid = seg[1] or _secret_id(seg[2])
            seen[sid] = seen.get(sid, 0) + 1
            if seen[sid] > 1:
                sid = f"{sid}-{seen[sid]}"
            secrets.append(Secret(sid, seg[2]))
    public = "".join(s[1] for s in segs if s[0] == "text")
    heading = re.search(r"^#\s+(.+)$", public, re.M)
    title = str(front.get("title") or (heading.group(1).strip() if heading else Path(path).name))
    return Entry(path=path, title=title, kind=str(front.get("kind", "")), tags=_strings(front.get("tags")),
                 aliases=_strings(front.get("aliases")), front={k: v for k, v in front.items() if isinstance(k, str)},
                 body=body, segments=segs, secrets=secrets, links=[Link(*x) for x in _links(body)], errors=errors)


def _words(s: str) -> list[str]:
    return re.findall(r"[\w']+", s.lower())


@dataclass(frozen=True)
class Snapshot:
    """One consistent view of the book, swapped in as a single reference."""
    entries: dict
    names: dict
    problems: list
    signature: tuple | None


class Book:
    def __init__(self, root: Path, min_interval: float = 2.0):
        self.root = Path(root)
        self.min_interval = min_interval
        self.snap = Snapshot({}, {}, [], None)
        self.lock = threading.Lock()
        self._checked = 0.0

    @property
    def entries(self) -> dict:
        return self.snap.entries

    @property
    def problems(self) -> list:
        return self.snap.problems

    def _scan(self) -> tuple[list, list[str]]:
        out, problems = [], []
        if not self.root.is_dir():
            return out, problems
        real_root = self.root.resolve()
        for dirpath, dirs, files in os.walk(self.root):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(files):
                if name.startswith(".") or not name.endswith(".md"):
                    continue
                p = Path(dirpath) / name
                try:
                    if not p.resolve().is_relative_to(real_root):
                        problems.append(f"{p.relative_to(self.root).as_posix()}: a link out of the book, skipped")
                        continue
                    st = p.stat()
                except OSError:
                    continue
                key = p.relative_to(self.root).with_suffix("").as_posix()
                out.append((p, key, (key, st.st_size, st.st_mtime_ns, st.st_ino, st.st_ctime_ns)))
        out.sort(key=lambda x: x[1])
        if len(out) > MAX_FILES:
            problems.append(f"the book has {len(out)} files; only the first {MAX_FILES} are read")
            out = out[:MAX_FILES]
        return out, problems

    def refresh(self, force: bool = False) -> bool:
        """Re-read the book if any file changed, at most once per `min_interval` seconds unless forced.
        Returns whether anything changed."""
        with self.lock:
            now = time.monotonic()
            if not force and now - self._checked < self.min_interval and self.snap.signature is not None:
                return False
            self._checked = now
            files, problems = self._scan()
            sig = tuple(s for _, _, s in files)
            if sig == self.snap.signature:
                return False
            entries = {}
            for p, key, s in files:
                if s[1] > MAX_BYTES:
                    problems.append(f"{key}: larger than {MAX_BYTES // (1024 * 1024)} MB, skipped")
                    continue
                try:
                    text = p.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError) as e:
                    problems.append(f"{key}: can't read it ({type(e).__name__})")
                    continue
                entries[key] = parse_entry(key, text)
            names = {}
            for key in sorted(entries, key=lambda k: (k.count("/"), k)):       # shallower paths win collisions
                e = entries[key]
                names.setdefault(key.lower(), key)
            for key in sorted(entries, key=lambda k: (k.count("/"), k)):
                e = entries[key]
                for name in (Path(key).name, e.title, *e.aliases):
                    names.setdefault(name.lower(), key)
            self.snap = Snapshot(entries, names, problems, sig)
            return True

    def resolve(self, target: str, snap: Snapshot | None = None) -> str | None:
        return (snap or self.snap).names.get(target.strip().lower())

    def backlinks(self, path: str, snap: Snapshot | None = None) -> list[str]:
        snap = snap or self.snap
        return sorted(src for src, e in snap.entries.items()
                      if src != path and any(self.resolve(l.target, snap) == path for l in e.links))

    def broken_links(self, snap: Snapshot | None = None) -> list[tuple[str, str]]:
        snap = snap or self.snap
        return sorted((src, l.target) for src, e in snap.entries.items() for l in e.links
                      if not self.resolve(l.target, snap))

    def search(self, q: str, gm: bool, visible: dict[str, set] | None = None, limit: int = 50,
               snap: Snapshot | None = None) -> list[dict]:
        """GMs search every entry's full text; others search revealed entries, minus unrevealed secrets."""
        snap = snap or self.snap
        words = _words(q)[:12]
        if not words:
            return []
        hits = []
        for path, e in snap.entries.items():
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
