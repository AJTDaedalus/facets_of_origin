# Review: DM suite P5, backup and restore (T5.7)

Scope: the uncommitted `software/dmsuite/backup.py`, the shared flock in `storage/db.py`, the `backup_dir` / `backup_keep` settings and daily task in `server/{config,main}.py`, the CLI in `__main__.py`, and `tests/dmsuite/test_backup.py`. CSS and the phone browser flow were skipped. The 14 backup tests pass (confirmed by running `python -m pytest tests/dmsuite/test_backup.py -q`). Throwaway scripts are in `/tmp/claude-0/s/545933634910/scratchpad/review/` (`t1.py`, `t2.py`). Tags: Important, Nit, Pre-existing.

## Findings

### B1. Important: the archive is world-readable and holds the JWT secret and password hashes
`backup.py:~118-135` (archive written with `tarfile.open(part, "w:gz")`, then `os.replace`), `_check_out` at `backup.py:~52` (`mkdir(parents=True)`). The database copy contains the `jwt_secret` row in `kv` and the bcrypt hashes. Confirmed by running a backup: the archive came out `0o100644` in a `0o40755` folder. Any local user can read it and forge tokens for any account. The same holds for the extracted `dmsuite.db` after restore (0644 in a 0755 data folder), though that matches how the server already creates the live database.
Fix: create the archive with `os.open(..., 0o600)` (or `os.chmod(part, 0o600)` before the replace), create the backup folder 0700, and chmod an existing folder that is looser (or at least warn). Add a test that checks the mode.

### B2. Important: the manifest is trusted for filesystem paths, so a crafted or corrupted archive writes anywhere
`backup.py:~215-235` (`orig = Path(info["folder"])`, `src = tmp / "packs" / cid`). The hash check covers `files` only, and the manifest itself is unauthenticated, so the "check every hash first" guarantee says nothing about `campaigns`. Confirmed by running `t2.py`: a manifest naming `"folder": "<new path anywhere>"` makes restore create that directory and fill it with the archive's files (the only guards are the repo check and `exists()`). With `--force` it first renames any existing directory at that path. The manifest key `cid` is used raw in a path: `"../.."` resolves to the restore temp folder's parent, which ended in a `shutil.Error` here, but other keys can still pick other directories. `int(cid)` at the DB-update step also raises a bare `ValueError` for a non-numeric key, after the data folder was already replaced (see B4).
Scenario: someone hands you a "backup" to restore. Without `--packs-to`, it plants a directory in a path of their choosing.
Fix: validate `cid` as `str.isdigit()` and as a key in the restored `campaign` table, take the folder from the restored database (not from the manifest), and require `target` to be absolute and not inside the data folder or the temp folder. Print the planned targets and ask for confirmation, or require `--packs-to` for any folder that doesn't already match the DB row.

### B3. Important: `--packs-to` with two campaigns that share a folder name corrupts or drops one
`backup.py:~222-240`. The target is `packs_to / orig.name`. Confirmed by running `t1.py` with campaigns `/camps/a` and `/other/a`: without `--force` the second one is reported "exists and was left as it was" even though the first run of this very restore created it, and its DB row keeps the original path, which doesn't exist on a new machine. With `--force`, the second campaign moves the first one's freshly restored folder aside and takes its place, and the DB then points campaign 1 and campaign 3 at the same folder (confirmed: both rows read `t3/a`, which holds campaign 3's files only). Campaign 1's content is in `a.before-restore-*` and the database doesn't know about it. This is the exact situation `--packs-to` is meant for (moving to a new machine).
Fix: pick the target as `packs_to / f"{cid}-{orig.name}"` or detect a collision within this run and suffix it. Track targets already used in this restore, and never apply the "exists" logic to them.

### B4. Important: restore isn't atomic, and a failure after the move-aside leaves a half-built data folder
`backup.py:~190-245`. Order: move the old data folder aside, `mkdir`, `os.replace` the DB, move assets, then move each pack, then update DB rows. If any step raises (disk full, `shutil.Error`, cross-device failure, the `int(cid)` above, a read-only target parent), the old data is in `*.before-restore-*`, the new data folder is partly filled, the `report` lines are lost with the traceback, and the CLI only catches `BackupError`, so the user sees a raw traceback. Packs already moved stay moved, and the DB update that repoints them may not have run. The restore temp folder is on the same filesystem as the data folder's parent, but the packs target can be elsewhere, so `shutil.move` becomes copy-then-delete, with partial copies on failure.
Fix: wrap the write phase so that on exception it removes the half-built folder and renames the aside folder back, then re-raises as `BackupError` with what happened. Do the DB update (repoint) on the temp copy before moving it in. Print the report incrementally. Check free space against the sum of manifest sizes up front.

### B5. Important: files that change between hashing and archiving make a backup that restore then rejects
`backup.py:~97-112`. `_sha(p)` runs for every entry first, then `tar.add(p)` reads each file again. Campaign folders are edited live (the MM saves a note, a git operation rewrites a file). If a file changes in between, the archive is written without error and restore later says "X has changed since the backup was taken", which makes the whole archive unusable although only one file is bad. A file deleted between the walk and the add raises `FileNotFoundError` (not a `BackupError`; in the daily loop it is logged and retried a day later, via the CLI it's a traceback). Assets are content-addressed so they're safe. The test `test_backup_during_writes...` only exercises the database.
Fix: copy each pack file once into the temp folder (or read it once, hashing as you stream into the tar via a wrapper), build the manifest from what was actually written, and treat a vanished file as "skip and note it in the manifest" or retry once.

### B6. Important: symlinks in campaign folders are silently dropped from the backup
`backup.py:~58-63` (`_walk`). Files that are symlinks are skipped, and symlinked directories are listed in `dirs` but never yielded, with no message. Confirmed by running `t1.py`: a `link.md` symlink in the campaign folder isn't in the archive. People do symlink shared maps or handouts into a campaign. The user gets a "complete" backup with holes, and the manifest doesn't say so. The campaign folder itself being a symlink works (os.walk follows the root).
Fix: either record skipped paths in the manifest and print a warning, or archive symlinks whose target resolves inside the same folder as symlink members (and have restore recreate them after validating the target stays inside). At minimum count and report skipped items.

### B7. Important: the lock's failure path and race window on restore
`storage/db.py:~29-34` and `backup.py:~190-208`.
- `Database.__init__` converts every `OSError` from `flock` into "a restore is running". On NFS or filesystems without lock support the error is `ENOLCK`/`ENOTSUP`, so the server refuses to start with a misleading message, a regression for anyone whose data folder is on such a mount (the `~/.local/share` default is fine). `restore` has the same catch-all and says "a server is running". Catch `BlockingIOError` for the contention message and let (or log) other errors differently, perhaps degrading to no lock with a warning.
- Restore releases the lock (`lk.close()` in `finally`) before it moves the old folder aside or writes anything into `data_dir`. Actually the rename happens inside the `try`, but the `mkdir`, DB replace and asset move happen after the lock is closed. A server started in that window opens `dmsuite.db` while it's being replaced, and the `.lock` file has been renamed away with the old folder, so the new server creates a fresh lock that restore no longer holds. If `data_dir` doesn't exist yet, no lock is taken at all. Hold the lock for the whole write phase (create the folder first, lock, then populate), and place the lock file outside the folder that gets renamed, or recreate it before releasing.
- Stale locks are fine (flock is released by the kernel on process death), and no code path in the repo opens a second `Database` while another holds EX, so tests and `perf` aren't broken (the suite uses file paths, not `:memory:`). The lock file `dmsuite.db.lock` counts as "empty" in the non-empty check, which is deliberate and works.
- The lock is taken in `create_app` (`Database(settings.db_path)` at app construction), not in `lifespan`, so importing/creating an app without serving it already blocks a restore until the object is closed. Minor in practice.

### B8. Important: the daily task rotates good backups out when the server restarts often
`backup.py:~140-155`, `server/main.py:~19-24`. The first backup runs 300 s after every start, and `rotate` counts files. A DM who starts the server for each session, or a crash loop, produces a backup per start; with `backup_keep=7`, seven restarts in a day delete the last good backup from days earlier. There's also no record of when the last backup was taken. Because rotation only looks at names, it treats a backup that was made seconds after a bad restore as "newest".
Fix: before the first backup, look at the newest archive in the folder and skip if it's younger than `every`; sleep until then. Optionally keep at least one per day.

### B9. Nit: shutdown doesn't stop a backup in progress
`server/main.py:~24-26`. `daily.cancel()` isn't awaited, and a backup already running in `asyncio.to_thread` keeps going while `db.close()` disposes the engine. The backup uses its own sqlite connection so it's safe, but the interpreter waits for the thread at exit (slow shutdown with a large campaign), and an exception from the cancelled task shows as "Task exception was never retrieved" in some orderings. Await the cancelled task with `contextlib.suppress(asyncio.CancelledError)`.

### B10. Nit: `backup_dir` isn't checked against campaign folders or the data folder
`server/config.py:~53-58`, `backup.py:~52`. Only the repo is checked. If `backup_dir` (or `--out`) is inside a campaign folder, `_walk` includes earlier archives and the in-progress `.backup-*` temp folder (including its `dmsuite.db` copy), so every backup contains the previous ones and grows without bound; the half-written temp files can also fail the hash check. Reject `out` inside any campaign folder (compare after `resolve`) and skip `PREFIX*` files and `.backup-*` in `_walk`. Also, with the CLI the default `--out` is `data_dir.parent / "dmsuite-backups"`, which is outside the repo only because the default data dir is in `$HOME`; if `DMSUITE_DATA_DIR` points inside the checkout, `_check_out` refuses, which is correct, but the error doesn't say how to fix it.

### B11. Nit: the read-only URI isn't quoted
`backup.py:~78`. `sqlite3.connect(f"file:{db}?mode=ro", uri=True)` breaks on a data path containing `?`, `#` or `%`, and mis-parses spaces on some builds. Use `db.resolve().as_uri() + "?mode=ro"`. The check `if not db.is_file()` also runs before the connection, so a missing database gives a clear message (good).

### B12. Nit: restore reads the entire archive to disk before checking anything, with no size limits
`backup.py:~163-170`. `tar.extractall` with `filter="data"` is a good choice: it blocks absolute paths, `..`, links and device nodes. `_safe_members` also rejects non-file/dir types up front (the test covers `../` and an extra member only, not a symlink member or a hard link; the code handles both by rejecting them, but nothing proves it). There's no cap on member sizes or total size, so a gzip bomb fills the disk holding the data folder's parent before the manifest is looked at. For a self-made backup that's a small risk. Fix: sum `m.size` and compare with free space and with a limit, and add a symlink-member test.

### B13. Nit: the archive records the owner's user name and uid
`tar.add` stores `uname`/`gname`/`uid` (confirmed: `root`, 0). Harmless on its own but it's metadata you may not want in something you copy to a cloud drive. Pass a `filter=` that blanks them.

### B14. Nit: name sort for rotation
`backup.py:~125-131`. `20261218-212615-1.tar.gz` sorts before `20261218-212615.tar.gz` (`-` < `.`), so within one second the collision-suffixed (newer) archive is the first one deleted. Use the mtime, or give the plain name a `-0` suffix.

### B15. Nit: tests don't prove several claims
- `test_backup_during_writes_restores_every_committed_row` shows rows committed before the backup are present and the file is intact, but not that it was taken while writes were happening (the writer runs 0.2 s before the backup starts and the backup is short) and doesn't check the copy is a single point in time (for example that the rows present form a prefix `k1..kn`). Add a check that `got` is contiguous.
- No test for the symlink case (B6), the permission mode (B1), a manifest naming a hostile folder or id (B2), `--packs-to` name collision (B3), failure halfway through restore (B4), a file that changes during backup (B5), `ENOLCK` (B7), or `restore` with a nonexistent `data_dir.parent`. In that last case the temp folder falls back to the system temp dir, so extracted private material sits there before a cross-device move.
- `test_restore_refuses_while_a_server_holds_the_database` relies on the `client` fixture holding the app open; that's the real path, which is good.

### B16. Pre-existing: data folder permissions
`Database.__init__` does `mkdir(parents=True)` with the default mode, so `~/.local/share/dmsuite` and the database are group/world-readable on a typical umask. Not new here, but it is the reason B1's restored database is also 0644.

## Probed and found fine
- Online backup: `src.backup(dst)` in one step on a read-only connection gives a consistent snapshot across WAL writers; writes through the server's writer thread aren't blocked beyond SQLite's normal reader behaviour.
- `filter="data"` plus the explicit member check rejects absolute paths, `..`, links and devices before extraction.
- A manifest naming files outside the archive, or absolute names, fails the extra/missing comparison before any hashing of outside paths.
- The `.lock` file left behind is harmless, and stale locks can't occur.
- Error messages name paths only on the user's own machine; the extra/missing lists are capped at 5.

## Outcomes

Fixed on the branch unless marked otherwise, with regression tests in `test_backup.py` named after the
finding.

- **B1 (fixed).** Archives are created 0600 and a new backup folder 0700.
- **B2 (fixed).** Campaign ids and folders come from the restored database. The manifest's own list is
  ignored for paths, and a folder that isn't absolute, or lands in the repo, the data folder or the
  temp folder, isn't restored.
- **B3 (fixed).** With `--packs-to`, a second folder of the same name goes to `<name>-<id>`.
- **B4 (fixed).** The new data folder is built beside the old one, with the database already pointed at
  the restored campaign folders, then swapped in. Every move is recorded and undone in reverse if a later
  step fails, and the failure is a `BackupError` saying it was undone. Free space is checked first.
- **B5 (fixed).** Pack files are copied once into the private staging folder and hashed as they're
  copied, so the manifest describes what the archive holds even if a file changes mid-backup. Assets are
  named by their hash and never rewritten, so they're read in place.
- **B6 (fixed).** Links are left out and listed in the manifest and the command's output.
- **B7 (fixed).** Only "someone else holds it" counts as a held lock; a filesystem without locks runs
  without the guard (the server) or with a note (restore). Restore holds the old folder's lock and the
  staged folder's lock until it's done, so a server starting mid-restore is told a restore is running.
- **B8 (fixed).** The daily task waits until the newest backup is a day old, so restarts don't add
  backups or push older ones out.
- **B9 (fixed).** Shutdown waits for the daily task to stop.
- **B10 (fixed).** A backup folder inside the data folder or a campaign folder is refused.
- **B11 (fixed).** The read-only database URI is built with `as_uri()`.
- **B12 (part fixed).** Restore refuses an archive that unpacks to more than 90% of the free space, and
  unpacks only beside the data folder, never in the system temp folder.
- **B13 (fixed).** No owner names or ids in the archive.
- **B14 (fixed).** Every archive name has a count, and rotation goes by time, then name.
- **B15 (fixed).** New tests cover the cases listed, and three backups taken during writes each restore
  to a prefix of the rows with no gaps.
- **B16 (fixed).** A new data folder is created 0700.
