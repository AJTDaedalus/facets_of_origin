"""T0.2: SQLite with migrations, WAL mode, and one serialised writer."""
import asyncio

import sqlalchemy as sa

from dmsuite.storage.db import Database
from dmsuite.storage.models import Base


def test_upgrade_head_builds_every_table(tmp_path):
    db = Database(tmp_path / "x.db")
    db.migrate()
    names = set(sa.inspect(db.engine).get_table_names())
    assert set(Base.metadata.tables) <= names and "alembic_version" in names


def test_migrations_match_models(tmp_path):
    """The latest migration and the models agree: autogenerate finds nothing to add."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    db = Database(tmp_path / "x.db")
    db.migrate()
    with db.engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_wal_mode_and_foreign_keys(tmp_path):
    db = Database(tmp_path / "x.db")
    db.migrate()
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA journal_mode").scalar().lower() == "wal"
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1


def test_migrate_twice_is_harmless(tmp_path):
    db = Database(tmp_path / "x.db")
    db.migrate()
    db.migrate()


async def test_writes_are_serialised(tmp_path):
    """Many concurrent read-modify-write increments through the writer lose none."""
    db = Database(tmp_path / "x.db")
    db.migrate()
    from dmsuite.storage.models import KeyValue

    def init(s):
        s.add(KeyValue(key="n", value="0"))
    await db.write(init)

    def bump(s):
        kv = s.get(KeyValue, "n")
        kv.value = str(int(kv.value) + 1)

    await asyncio.gather(*[db.write(bump) for _ in range(300)])
    with db.session() as s:
        assert s.get(KeyValue, "n").value == "300"
    db.close()


async def test_a_failed_write_rolls_back_and_raises(tmp_path):
    import pytest
    db = Database(tmp_path / "x.db")
    db.migrate()
    from dmsuite.storage.models import KeyValue

    def bad(s):
        s.add(KeyValue(key="a", value="1"))
        raise RuntimeError("boom")
    with pytest.raises(RuntimeError):
        await db.write(bad)
    with db.session() as s:
        assert s.get(KeyValue, "a") is None
    db.close()
