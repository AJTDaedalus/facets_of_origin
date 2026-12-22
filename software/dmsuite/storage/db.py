"""SQLite access: WAL mode, foreign keys, Alembic migrations, and one serialised writer (DESIGN D-S2).

Reads open their own short sessions and can run alongside a write (WAL). Every write goes through
`Database.write`, which runs it on a single worker thread, so read-modify-write sequences from
concurrent WebSocket handlers can't interleave.
"""
import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, TypeVar

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from dmsuite import osdep
from dmsuite.osdep import lock_path  # noqa: F401  (backup and tests take it from here)

T = TypeVar("T")
log = logging.getLogger(__name__)
MIGRATIONS = Path(__file__).resolve().parent / "migrations"


WRITER = "dmsuite-writer"          # the one writer thread's name prefix


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)       # private by default (review B16)
        # each open Database holds a shared lock on this file; `restore` (T5.7) needs it exclusive
        self._lock = open(lock_path(self.path), "a+", encoding="utf-8", newline="\n")
        try:
            osdep.lock(self._lock)
        except BlockingIOError:
            self._lock.close()
            raise RuntimeError(f"a restore is running on {self.path.parent}") from None
        except OSError as e:           # a filesystem without locks (review B7): run without the guard
            log.warning("no lock on %s (%s), so a restore can't tell that this server is running", self.path, e)
        self.engine = create_engine(f"sqlite:///{self.path}", connect_args={"check_same_thread": False})

        @event.listens_for(self.engine, "connect")
        def _pragmas(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()

        self._factory = sessionmaker(self.engine, expire_on_commit=False)
        self._writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix=WRITER)

    def migrate(self, target: str = "head") -> None:
        from alembic import command
        from alembic.config import Config
        cfg = Config()
        cfg.set_main_option("script_location", str(MIGRATIONS))
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{self.path}")
        if target == "head":
            self._backup_before_upgrade(cfg)
        command.upgrade(cfg, target)

    def _backup_before_upgrade(self, cfg) -> None:
        """Before an existing database is upgraded, copy it beside itself as `<name>.before-<head>`, readable
        by the owner only (it holds password hashes). A new database, or one already at head, is left alone."""
        import os
        import sqlite3
        from alembic.migration import MigrationContext
        from alembic.script import ScriptDirectory
        with self.engine.connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
        head = ScriptDirectory.from_config(cfg).get_current_head()
        if current is None or current == head:
            return
        out = Path(f"{self.path}.before-{head}")
        os.close(os.open(out, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600))
        os.chmod(out, 0o600)
        src, dst = sqlite3.connect(self.path), sqlite3.connect(out)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()

    @contextmanager
    def session(self):
        with self._factory() as s:
            yield s

    def _run_write(self, fn: Callable[[Session], T]) -> T:
        with self._factory() as s:
            try:
                result = fn(s)
                s.commit()
                return result
            except BaseException:
                s.rollback()
                raise

    async def write(self, fn: Callable[[Session], T]) -> T:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._writer, self._run_write, fn)

    def write_sync(self, fn: Callable[[Session], T]) -> T:
        """For synchronous route handlers: still queued on the one writer thread."""
        return self._writer.submit(self._run_write, fn).result()

    @staticmethod
    def in_writer() -> bool:
        """Whether this code runs inside a write (on the writer thread), where `write_sync` would wait on itself."""
        import threading
        return threading.current_thread().name.startswith(WRITER)

    def close(self) -> None:
        self._writer.shutdown(wait=True)
        self.engine.dispose()
        if not self._lock.closed:
            self._lock.close()
