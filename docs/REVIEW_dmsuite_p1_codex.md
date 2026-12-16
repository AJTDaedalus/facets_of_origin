# Review: dmsuite P1 codex (branch feat/dmsuite-p1-codex)

Scope: `dmsuite/codex/book.py`, `server/routes/codex.py`, `Reveal` + migration 0003, `Codex.svelte`, `markdown.ts`.
All findings below were reproduced against the worktree. Probe scripts were run from `software/` with `PYTHONPATH=.`
(parser/book probes) and as a temporary pytest file using the `codex` fixture (removed afterwards; the tree is unchanged).
Python 3.12 (CRLF isn't an issue: `read_text` translates newlines).

## Important

### X1. Secret parsing fails open: anything the regex doesn't match is shown to players
`book.py:24` (SECRET), used by `render` (:61) and `parse_entry` (:106). The block is recognised only if the opener is
exactly `:::secret` or `:::secret id=<[A-Za-z0-9_-]{1,48}>` at column 0 AND a bare `:::` line follows. Everything else
is plain public text. Each of these, in a revealed entry, sends `LEAK` to a player (`e.render(set(), gm=False)`):

| Input body | Player text |
|---|---|
| `# T\nopen\n:::secret\nSECRET1\n` (unclosed) | whole block, marker included |
| `:::secret id=a b\nLEAK\n:::` | all of it |
| `:::secret id=` / `:::Secret` / `::: secret` / `:::secret class=x` | all of it |
| `  :::secret` (indented), `> :::secret` (in a quote), `- :::secret` (in a list) | all of it |
| `:::secret id=a-é` or an id of 60 chars | all of it |
| closer `  :::` or `::::` or `:::end` | all of it (block never closes) |

Observed (unclosed): `'# T\nopen\n:::secret\nSECRET1\n'`. Expected: the secret text never reaches a player.
Fix: fail closed. Treat any line that starts a `:::secret` marker loosely (case-insensitive, optional indent, optional
space, any trailing attributes) as a secret opener; if there is no closer, the block runs to end of file; an opener that
doesn't parse its attributes still hides the block (give it a hash id). Add a `problems` entry in `/status` for each
non-canonical or unclosed opener so the DM sees it. Test: parametrised over the table above, asserting the player text
has no `LEAK`.

### X2. Nested blocks and a `:::` inside a secret's code fence end the secret early
`book.py:24` (lazy `.*?` up to the first bare `:::`).
Input: `# T\n:::secret id=a\nouter\n:::secret id=b\ninner\n:::\nOUTER2\n:::\nafter\n`
Observed player text: `'# T\nOUTER2\n:::\nafter\n'` (the second half of the outer secret and a stray `:::`).
Input: `:::secret\nex:\n```\n:::\n```\nLEAK\n:::\n`  Observed: `'# T\n```\nLEAK\n:::\n'`.
Also `secrets` lists only `b`'s fate wrongly: the GM sees one secret `a` and `b` is part of it.
Expected: nesting either works (a depth counter) or is refused loudly (X1 fail-closed: an opener inside an open block
makes the outer block run to the matching/last closer, and `/status` reports it). Fence-awareness: ignore `:::` lines
inside a fenced code block that started inside the secret.

### X3. A secret-only reveal on a hidden entry broadcasts the hidden entry's title and path to every player
`routes/codex.py:125-145`. `set_reveal` doesn't require the entry to be revealed before revealing one of its secrets,
and the event is audience `all` with `{"path", "title", "secret": true}`.
Repro (test fixture `codex`): DM `POST /codex/inn/reveal {"secret":"cellar"}` while `inn` is hidden -> 200. Player
`GET /events` returns `codex.revealed {'path': 'inn', 'title': 'The Inn', 'secret': True}`; the live WS push does the same.
Expected: 409/400 "reveal the entry first", or no event to players. Side effect confirmed: the row is stored, `reveals()`
ignores it while the entry is hidden, and the moment the entry is later revealed the secret is already open
(player text then contains "tunnel" with no reveal of the secret).
Fix: refuse a secret reveal when the entry has no entry-level row (the UI already disables the button). Also consider
not putting `path` in the payload; the title alone is enough for the log line.

### X4. A BOM before the front matter dumps the front matter into the player's text
`book.py:92` (`text.startswith("---\n")`) with `read_text(encoding="utf-8")` at :150, which keeps a U+FEFF BOM (Notepad and
some exporters add it).
Input file: `﻿---\nkind: npc\nstatus: plot twist DMONLY\n---\n# Bom\nhi\n`, revealed.
Observed player `text`: the whole file including `kind: npc`, `status: plot twist DMONLY`, `---`. `kind` and `tags` are
also empty in the listing. Expected: front matter parsed and kept GM-only.
Fix: read with `utf-8-sig`. Also be tolerant of leading blank lines / `---` followed by spaces, and report in `/status` an
entry whose first line looks like front matter but wasn't parsed.

### X5. Titles are taken from headings inside secret blocks
`book.py:104` searches the whole `body`, including secrets, for the first `# `.
Input: `:::secret\n# The Traitor Is Mira\nbody\n:::\nPublic.\n` (no public heading, no `title:` in front matter), revealed.
Observed: listing/read `title` = `The Traitor Is Mira`, and the `codex.revealed` event to all players carries the same
title. Same family: a line that is just `#` makes `\s+` span the newline and take the next line (`#\n:::secret\nZ\n:::`
-> title `:::secret`), and a `# comment` inside an early code fence becomes the title.
Fix: derive the title from `SECRET.sub("", body)` with fences skipped, use `[ \t]+` after `#`, and fall back to the file name.

### X6. Every request rescans the whole book: about 250 ms of pure stat time at 4000 files, and a cold parse of 1.8 s under the shared lock
`book.py:124-162`, `routes/codex.py:31-50`. 4000 files in 40 folders (about 1.3 KB each):
`Book.refresh()` with nothing changed took 0.25 s per call (`rglob` + sort + 4000 `stat`s); `backlinks()` 0.08 s per read
request (it re-resolves every link of every entry); first load 1.8 s while holding `lock`, which also serialises every
other campaign's codex request. The list, search, status and read routes each call `book(cid)`, and the Svelte `load()`
fires list + status (+ entry) on every `codex.*` event for every connected client, so one reveal at a table of six causes
roughly 12 rescans.
Fix: rate-limit the rescan (for example at most once per 1-2 s per campaign, or a `watchfiles`/inotify flag), take the
lock per campaign rather than globally, precompute a backlink map in `refresh()`, and parse outside the lock.

## Nit

### X7. Link resolution order is by file path, not by kind of match, and dot-folders are indexed
`book.py:158-161`, `:128`. `setdefault` runs entry by entry in path order over (path, stem, title, aliases), so another
entry's title or alias that sorts earlier beats a later entry's exact path.
Repro: `a_zzz.md` with `aliases: [people/mira]`, `people/mira.md`, `.trash/mira.md`, all titled Mira.
`resolve("people/mira")` -> `a_zzz`; `resolve("mira")` -> `.trash/mira` (Obsidian's trash folder sorts first and wins).
`rglob` includes dot-folders (`.trash`, `.obsidian`, `.git` working copies). Duplicates are never reported.
Fix: two passes (exact paths, then stems, then titles, then aliases), skip any path part starting with `.`, and list
collisions in `/status.problems`.

### X8. Entries named `status` or `search` can't be read
`routes/codex.py:79,84,101`. `book/status.md` is shadowed by the `/status` route (GET returned the status JSON, not the
entry; `search.md` likewise). Fix: serve entries under `/entry/{path:path}` or reject those names with a `problems` line.

### X9. Duplicate secret ids and duplicate secret text share one reveal
`book.py:106`. Two blocks `id=a` (or two blocks with identical text, hash id `s64b404a0` twice) are one secret:
revealing "a" showed both `ONE` and `TWO`. Fix: report duplicate ids in `/status` and make `id=` unique per entry
(suffix `-2`). Related: an explicit id stays revealed after the text under it is rewritten, so new content under an old id
is shown at once. That differs from the hash-id behaviour documented in the module docstring; say so in the docs or hash
id + text for the reveal row.

### X10. A reveal is keyed by path only; a replaced file inherits it
`models.py` Reveal, `codex.py:reveals`. Delete `inn.md` (status shows "orphaned reveal"), later create a different
`inn.md`: the entry is shown to players immediately. Secret blocks are content-bound by their hash id, entries aren't.
Fix: store a content-independent marker such as the file's first-seen inode/mtime, or at least clear the orphaned row
when `/status` first reports it, and require the DM to confirm.

### X11. Change detection by (size, mtime_ns) misses a same-size edit with preserved mtime
`book.py:138`. Edit `AAAA` -> `BBBB` inside a secret, restore mtime (`cp -p`, `rsync -t`, backup restore, FAT/exFAT or
network mounts with coarse stamps): `refresh()` returned False and the old body stayed live (`AAAA` count 1). Only
relevant to coarse-timestamp filesystems; a cheap fix is to include `st_ino` and `st_ctime_ns` in the signature.

### X12. `MAX_FILES` truncates silently; non-atomic swap of the index
`book.py:129,162-164`. The 5001st file (in path order) just vanishes with no `problems` line. And `refresh()` assigns
`entries`, `_names`, `problems`, `signature` one at a time while FastAPI sync routes run in a thread pool outside `lock`
(`codex.py:48-50` returns `b` and the route uses it after the lock is released), so a reader can pair a new `entries` with an
old `_names`; `_links_visibly` does `b.entries[src]` and can raise KeyError after a delete. Fix: build one immutable
snapshot object and swap a single reference; report the truncation.

### X13. `Codex.svelte` builds the reveal URL without encoding the path
`Codex.svelte:30`. `open()` encodes each segment but `toggle()` interpolates `entry.path`. An entry `Who is Mira?.md`
or `100%.md` or `a#b.md` posts to the wrong URL and the Reveal button fails (the 404 isn't shown either: `toggle` has no
try/catch). Fix: reuse the encoding helper from `open`.

### X14. Book path isn't confined
`routes/codex.py:39-43`. `campaign.yaml: book: /etc` or `../other_campaign/book` is accepted; only the public-repo check
applies, and it is skipped when the same file says `private: false` (matches `check_folder`, so consistent, but the
repo-path rule is then advisory). `rglob` follows symlinked `.md` files: `link.md -> /outside/x.txt` was indexed and its
text (`OUTSIDE`) is readable and revealable (directory symlinks aren't followed on 3.12). The yaml is written by whoever
owns the folder, so impact is low. Fix: resolve each file and require `is_inside(p, root)`, and require the book to sit
under a configured campaign root.

## XSS check (markdown.ts), nothing exploitable found
Run with node against the installed markdown-it and the same options. `[x](javascript:...)`, entity-encoded and mixed-case
variants, `vbscript:`, `<javascript:...>`, `data:` images (including svg), raw `<img onerror>`, reference definitions and
`<...>` destinations all render as inert text or are escaped; `jav&#x09;ascript:` yields `href="jav%09ascript:..."`, which
browsers don't treat as a script URL (the tab is stripped only inside the URL parser for the real scheme; the stored
href has `%09`). `![x](https://evil/t.png)` renders an `<img>`, but the CSP (`img-src 'self' data: blob:`) blocks it. The
`#codex:` rewriting only emits `encodeURIComponent`-encoded paths for targets the server marked resolved. Cosmetic issues:
`![[a|pic]]` becomes `<img src="#codex:a">`; a label ending in `\` breaks the generated link and shows
`[x](#codex:a)`; a label containing `<http://...>` yields nested anchors; `decodeURIComponent` in `follow()` can throw on
a hand-written `#codex:%` href (harmless).

## Checked and fine
Hidden entry and missing entry give identical 404 bodies; `..` and encoded `%2F..` paths are only dictionary lookups (404);
player `links.resolved`, `backlinks`, search and listing are gated by revealed state and by the revealed text of the source
entry; links inside unrevealed secrets don't show in `links` or backlinks; hiding an entry deletes its secret rows; the
`codex.hidden` event is audience `gm` (not in a player's `/events`); status is GM-only; changing a hash-id secret's text
hides it again; spectators are treated as players.

## Outcomes (2026-12-15)

All fourteen are addressed, with regression tests in `software/tests/dmsuite/test_review_p1_codex.py`.
- **X1, X2:** secret parsing is a line scanner that fails closed. Any line that looks like an opener starts
  a secret block, whatever its indent, case, quote or list marker or attributes, even inside a code
  fence. An unclosed block runs to the end of the file, and a `:::` inside a fence that started within
  the block doesn't close it. A nested opener belongs to the outer block. Odd openers and unclosed
  blocks are reported on the status page. Every case in the review's table is a test.
- **X3:** a secret can't be revealed before its entry (409), so a hidden entry's title never reaches the
  table.
- **X4:** a BOM and CRLF line endings are normalised before front matter is read.
- **X5:** titles come only from headings outside secret blocks.
- **X6:** the book is rescanned at most every 2 s (the status page can force a rescan). Each book has its
  own lock, and readers use one snapshot.
- **X7:** hidden files and folders are skipped, and shallower paths win name collisions.
- **X8:** search and status moved to `/codex-search` and `/codex-status`, so an entry named `search` or
  `status` is readable.
- **X9:** duplicate secret ids get `-2`, `-3` suffixes.
- **X10:** when an entry leaves the book, its reveals are cleared, so a different file later created at
  that path starts hidden. The status page lists what was cleared.
- **X11:** the change signature includes the inode and ctime.
- **X12:** truncation at 5000 files is reported, and the index swaps in one snapshot.
- **X13:** the reveal URL encodes each path segment.
- **X14:** symlinks that lead out of the book are skipped and reported.

Verified with `python -m dmsuite check`: the frontend checks and build, 299 pytest tests, and the browser
flow.
