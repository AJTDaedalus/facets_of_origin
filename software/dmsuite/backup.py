"""Backup and restore (TASKS T5.7, DECISIONS P5-D4).

    python -m dmsuite backup [--no-packs] [--out DIR]
    python -m dmsuite restore ARCHIVE [--force] [--packs-to DIR]

A backup is one `.tar.gz`, readable only by its owner (it holds password hashes and the token secret):

    manifest.json        {"format": 1, "created", "files": {path: sha256}, "campaigns": {id: {"folder"}},
                          "skipped": [paths left out, such as links]}
    dmsuite.db           SQLite's online backup, safe while the server runs
    assets/<hash>        the image store
    packs/<id>/...       each campaign folder, without .git and the render scratch folders

Pack files are copied once into a private staging folder and hashed as they're copied, so a file edited
during the backup can't make the archive disagree with its manifest. Campaign folders inside the repo (the
bundled demo) are left out, since git already holds them. Links are left out and listed.

Restore checks every file against the manifest before it writes anything. Campaign ids and folders come
from the restored database, never from the manifest alone. The new data folder is built beside the old one
and swapped in, holding the server lock throughout; any failure puts everything back. A data folder that
isn't empty needs `force`, which keeps the old one beside it. Campaign folders go back where they were, or
under `packs_to` with the database pointed at them; one that already exists is left as it was unless
`force` moves it aside.
"""
from __future__ import annotations

import asyncio
import errno
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import tarfile
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

from dmsuite import osdep
from dmsuite.server.config import REPO_ROOT, Settings, is_inside
from dmsuite.storage.db import lock_path

PREFIX = "dmsuite-backup-"
SUFFIX = ".tar.gz"
SKIP_DIRS = {".git", "__pycache__", "node_modules"}


class BackupError(Exception):
    pass


def _sha(p: Path) -> str:
    d = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            d.update(chunk)
    return d.hexdigest()


def _copy_hashed(src: Path, dst: Path) -> str:
    """Copy a file once, hashing what was written (review B5)."""
    d = hashlib.sha256()
    dst.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as f, dst.open("wb") as g:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            d.update(chunk)
            g.write(chunk)
    return d.hexdigest()


def _campaign_folders(db: Path) -> list[tuple[int, str]]:
    con = sqlite3.connect(db)
    try:
        return [(int(i), str(f)) for i, f in con.execute("select id, folder from campaign").fetchall()]
    finally:
        con.close()


def _check_out(out: Path, settings: Settings) -> Path:
    out = Path(out).resolve()
    if is_inside(out, REPO_ROOT):
        raise BackupError(f"the backup folder {out} is inside the public repo; keep backups outside it")
    if is_inside(out, settings.data_dir):
        raise BackupError(f"the backup folder {out} is inside the data folder")
    if settings.db_path.is_file():                                  # review B10
        for _, f in _campaign_folders(settings.db_path):
            if is_inside(out, Path(f)):
                raise BackupError(f"the backup folder {out} is inside the campaign folder {f}")
    out.mkdir(mode=0o700, parents=True, exist_ok=True)              # review B1
    return out


def _walk(root: Path, skipped: list[str], prefix: str):
    for dirpath, dirs, files in os.walk(root):
        here = Path(dirpath)
        keep = []
        for d in sorted(dirs):
            if d in SKIP_DIRS or d.startswith(".render-") or d.startswith(".backup-"):
                continue
            if (here / d).is_symlink() or (here / d).is_junction():      # a junction is Windows' folder link
                skipped.append(f"{prefix}{(here / d).relative_to(root).as_posix()}/ (a link)")
                continue
            keep.append(d)
        dirs[:] = keep
        for name in sorted(files):
            p = here / name
            if p.is_symlink():
                skipped.append(f"{prefix}{p.relative_to(root).as_posix()} (a link)")       # review B6
            elif p.is_file():
                yield p


def _plain(info: tarfile.TarInfo) -> tarfile.TarInfo:
    """No owner names or ids in the archive (review B13)."""
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    return info


def backup(settings: Settings, out: Path | None = None, packs: bool = True, notes: list | None = None) -> Path:
    """Take a backup; returns the archive. Anything left out (links, files that vanished) is listed in the
    manifest and appended to `notes`."""
    out = _check_out(out or settings.backup_dir or settings.data_dir.parent / "dmsuite-backups", settings)
    db = settings.db_path
    if not db.is_file():
        raise BackupError(f"no database at {db}")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    skipped: list[str] = []
    with tempfile.TemporaryDirectory(dir=out, prefix=".backup-") as tmp:
        tmp = Path(tmp)
        src = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)          # review B11
        dst = sqlite3.connect(tmp / "dmsuite.db")
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        files = {"dmsuite.db": _sha(tmp / "dmsuite.db")}
        entries: list[tuple[str, Path]] = [("dmsuite.db", tmp / "dmsuite.db")]
        assets = settings.data_dir / "assets"
        if assets.is_dir():                      # named by their hash and never rewritten, so read in place
            for p in sorted(assets.iterdir()):
                if p.is_file() and not p.is_symlink() and not p.name.startswith("."):
                    files[f"assets/{p.name}"] = _sha(p)
                    entries.append((f"assets/{p.name}", p))
        campaigns = {}
        for cid, folder in _campaign_folders(tmp / "dmsuite.db"):
            f = Path(folder)
            if is_inside(f, REPO_ROOT):
                continue
            campaigns[str(cid)] = {"folder": str(f)}
            if packs and f.is_dir():
                for p in _walk(f, skipped, f"packs/{cid}/"):
                    name = f"packs/{cid}/{p.relative_to(f).as_posix()}"
                    staged = tmp / "staged" / name
                    try:
                        files[name] = _copy_hashed(p, staged)
                    except OSError:
                        skipped.append(f"{name} (couldn't be read)")
                        continue
                    entries.append((name, staged))
        manifest = {"format": 1, "created": stamp, "packs": packs, "campaigns": campaigns, "files": files,
                    "skipped": skipped}
        n = 0
        while (out / f"{PREFIX}{stamp}-{n}{SUFFIX}").exists():
            n += 1
        name = f"{PREFIX}{stamp}-{n}{SUFFIX}"                            # review B14: every name has a count
        part = tmp / "archive.part"
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)   # review B1
        with os.fdopen(fd, "wb") as raw, tarfile.open(fileobj=raw, mode="w:gz") as tar:
            data = json.dumps(manifest, indent=1).encode()
            info = _plain(tarfile.TarInfo("manifest.json"))
            info.size, info.mtime, info.mode = len(data), int(time.time()), 0o600
            tar.addfile(info, io.BytesIO(data))
            for arc, p in entries:
                tar.add(p, arcname=arc, recursive=False, filter=_plain)
        os.replace(part, out / name)
    if notes is not None:
        notes.extend(f"left out: {s}" for s in skipped)
    return out / name


def _archives(folder: Path) -> list[Path]:
    arcs = [p for p in Path(folder).glob(f"{PREFIX}*{SUFFIX}") if p.is_file()]
    return sorted(arcs, key=lambda p: (p.stat().st_mtime, p.name))


def rotate(folder: Path, keep: int) -> list[Path]:
    """Delete all but the newest `keep` backups in the folder, by time; other files are left alone."""
    arcs = _archives(folder)
    gone = arcs[: max(0, len(arcs) - keep)]
    for p in gone:
        p.unlink()
    return gone


_one_at_a_time = threading.Lock()


def take(settings: Settings, state: dict, out: Path | None = None, keep: int | None = None) -> Path:
    """A backup into the server's folder and the old ones cleared: what the daily task and the admin's button do
    (T7.11). `state` keeps why the last try failed."""
    with _one_at_a_time:
        try:
            out, keep = out or settings.backup_dir, settings.backup_keep if keep is None else keep
            made = backup(settings, out)
            if keep > 0:
                rotate(out, keep)
        except Exception as e:
            state["problem"] = str(e) or type(e).__name__
            raise
        state["problem"] = None
        return made


def last(folder: Path | None) -> dict | None:
    """The newest backup's name, time and size."""
    try:
        arcs = _archives(folder) if folder is not None and Path(folder).is_dir() else []
        if not arcs:
            return None
        st = arcs[-1].stat()
        return {"name": arcs[-1].name, "at": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(), "size": st.st_size}
    except OSError:
        return None


async def daily(settings: Settings, out: Path, keep: int, every: float = 86400, first: float = 300,
                state: dict | None = None) -> None:
    """The server's own backups, every `every` seconds, keeping `keep`. A restart doesn't take an extra one
    while the newest is still younger than `every` (review B8)."""
    import logging
    log = logging.getLogger("dmsuite")
    wait = first
    try:
        newest = _archives(out)[-1] if Path(out).is_dir() and _archives(out) else None
        if newest is not None:
            wait = max(first, every - (time.time() - newest.stat().st_mtime))
    except OSError:
        pass
    await asyncio.sleep(wait)
    while True:
        try:
            await asyncio.to_thread(take, settings, state if state is not None else {}, out, keep)
        except Exception:
            log.warning("the daily backup failed", exc_info=True)
        await asyncio.sleep(every)


# --- restore -------------------------------------------------------------------------------------------
def _safe_members(tar: tarfile.TarFile) -> list[tarfile.TarInfo]:
    out = []
    for m in tar.getmembers():
        p, w = PurePosixPath(m.name), PureWindowsPath(m.name)      # an archive may come from either system
        if p.is_absolute() or w.drive or w.root or ".." in p.parts or ".." in w.parts or not (m.isfile() or m.isdir()):
            raise BackupError(f"the archive holds an unsafe entry: {m.name}")
        if osdep.WINDOWS and re.search(r'[<>:"|?*]', m.name):
            raise BackupError(f"Windows can't hold a file with this name; rename it and take the backup again: {m.name}")
        out.append(m)
    return out


def _lock(path: Path):
    """An exclusive hold on a data folder's server lock. A filesystem without locks (some network mounts)
    gives a note instead of a refusal (review B7)."""
    f = open(path, "a+", encoding="utf-8", newline="\n")
    try:
        osdep.lock(f, exclusive=True)
    except BlockingIOError:
        f.close()
        raise BackupError("a server is running on this data folder; stop it first") from None
    except OSError as e:
        if e.errno not in (errno.ENOLCK, errno.EOPNOTSUPP, errno.ENOTSUP, errno.EINVAL):
            f.close()
            raise
        return f, "this filesystem doesn't support locks, so make sure no server is running on it"
    return f, None


def restore(archive: Path, data_dir: Path, force: bool = False, packs_to: Path | None = None) -> list[str]:
    archive, data_dir = Path(archive), Path(data_dir).resolve()
    report: list[str] = []
    data_dir.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(archive, "r:gz") as tar:
            members = _safe_members(tar)
            need = sum(m.size for m in members if m.isfile())
    except (tarfile.TarError, OSError, EOFError) as e:
        raise BackupError(f"can't read the archive: {e}") from None
    if need > shutil.disk_usage(data_dir.parent).free * 0.9:                          # review B12
        raise BackupError(f"the archive unpacks to {need // 2**20} MB, more than the free space here")
    # private material is unpacked only beside the data folder, never in the system temp folder (B15)
    with tempfile.TemporaryDirectory(dir=data_dir.parent, prefix=f".{data_dir.name}.restore-") as tmp:
        tmp = Path(tmp)
        os.chmod(tmp, 0o700)
        stage = tmp / "data"
        try:
            with tarfile.open(archive, "r:gz") as tar:
                tar.extractall(stage, members=_safe_members(tar), filter="data")
        except (tarfile.TarError, OSError, EOFError) as e:
            raise BackupError(f"can't read the archive: {e}") from None
        try:
            manifest = json.loads((stage / "manifest.json").read_text(encoding="utf-8"))
            files = manifest["files"]
            assert isinstance(files, dict)
        except (OSError, ValueError, KeyError, TypeError, AssertionError):
            raise BackupError("the archive has no readable manifest") from None
        got = {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()} - {"manifest.json"}
        extra, missing = got - set(files), set(files) - got
        if extra or missing:
            raise BackupError(f"the archive doesn't match its manifest (extra: {sorted(extra)[:5]}, "
                              f"missing: {sorted(missing)[:5]})")
        for name, sha in files.items():
            if _sha(stage / name) != sha:
                raise BackupError(f"{name} has changed since the backup was taken")
        con = sqlite3.connect(stage / "dmsuite.db")
        try:
            if con.execute("pragma integrity_check").fetchone() != ("ok",):
                raise BackupError("the database in the archive is damaged")
        finally:
            con.close()
        (stage / "manifest.json").unlink()
        for s in manifest.get("skipped") or []:
            report.append(f"the backup had left out {s}")

        # where each campaign folder goes: ids and folders from the restored database (review B2)
        plan, used = [], set()
        packs_dir = stage / "packs"
        for cid, folder in _campaign_folders(stage / "dmsuite.db"):
            src = packs_dir / str(cid)
            if not src.is_dir():
                continue
            orig, name = Path(folder), Path(folder).name
            if not orig.is_absolute():
                # a backup from the other system (WSL to Windows, or back) names folders this one hasn't got
                other = next((p for p in (PurePosixPath(folder), PureWindowsPath(folder)) if p.is_absolute()), None)
                if other is not None and not packs_to:
                    raise BackupError(f"campaign {cid} was kept in {folder}, which is a folder on another system; "
                                      "use --packs-to to say where campaigns go here")
                name = other.name if other is not None else None
            if not name:
                report.append(f"campaign {cid}: its folder {folder} isn't an absolute path, so it wasn't restored")
                continue
            if packs_to:
                target = (Path(packs_to) / name).resolve()
                if target in used:                                                  # review B3
                    target = (Path(packs_to) / f"{name}-{cid}").resolve()
            else:
                target = orig
            if is_inside(target, REPO_ROOT) or is_inside(target, data_dir) or is_inside(target, tmp):
                report.append(f"campaign {cid}: {target} isn't a place to restore to, so it wasn't")
                continue
            used.add(target)
            plan.append((cid, src, orig, target))
        moved = {cid: str(t) for cid, _, orig, t in plan if t != orig}
        if moved:                                    # point the staged database at the new folders first (B4)
            con = sqlite3.connect(stage / "dmsuite.db")
            try:
                con.executemany("update campaign set folder = ? where id = ?", [(f, i) for i, f in moved.items()])
                con.commit()
            finally:
                con.close()

        # the write phase: everything here is undone if any step fails (review B4)
        undo: list = []
        stage_lock, note = _lock(lock_path(stage / "dmsuite.db"))
        old_lock = None
        try:
            if note:
                report.append(note)
            if data_dir.exists() or osdep.WINDOWS:       # there the lock is beside the folder, so it always holds
                old_lock, _ = _lock(lock_path(data_dir / "dmsuite.db"))       # held to the end (review B7)
            if data_dir.exists():
                if any(p.name != lock_path(data_dir / "dmsuite.db").name for p in data_dir.iterdir()):
                    if not force:
                        raise BackupError(f"{data_dir} is not empty; use --force to move it aside first")
                    aside = data_dir.with_name(f"{data_dir.name}.before-restore-{time.strftime('%Y%m%d-%H%M%S')}")
                    data_dir.rename(aside)
                    undo.append(lambda a=aside: a.rename(data_dir))
                    report.append(f"moved the old data folder to {aside}")
                else:
                    shutil.rmtree(data_dir)
            for cid, src, orig, target in plan:
                if target.exists():
                    if not force:
                        report.append(f"campaign {cid}: {target} exists and was left as it was")
                        continue
                    aside = target.with_name(f"{target.name}.before-restore-{time.strftime('%Y%m%d-%H%M%S')}")
                    target.rename(aside)
                    undo.append(lambda a=aside, t=target: a.rename(t))
                    report.append(f"campaign {cid}: moved the old folder to {aside}")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(target))
                undo.append(lambda t=target: shutil.rmtree(t, ignore_errors=True))
                report.append(f"campaign {cid}: restored {target}")
            if packs_dir.exists():
                shutil.rmtree(packs_dir)
            stage.rename(data_dir)
            report.append(f"restored the database and images into {data_dir}")
        except BaseException as e:
            for step in reversed(undo):
                try:
                    step()
                except OSError:
                    report.append("couldn't undo a step; check the folders named above")
            if isinstance(e, BackupError):
                raise
            if isinstance(e, OSError):
                raise BackupError(f"the restore failed and was undone: {e}") from None
            raise
        finally:
            stage_lock.close()
            if old_lock is not None:
                old_lock.close()
    return report
