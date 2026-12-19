"""How migrations touch a live database (review G1 of 6.7).

On SQLite, Alembic changes a column's type, or drops a column, by rebuilding the table: it copies the rows into
a new table, drops the old one and renames the new one. With foreign keys on, that DROP TABLE runs the
ON DELETE action of every table pointing at it, so rebuilding `scene` deleted every token and explored area and
cleared the table's current scene. SQLite's own procedure for this is to turn foreign keys off for the
migration, which only works outside a transaction, and to run `PRAGMA foreign_key_check` before committing.

So migrations get their own engine: foreign keys off on every connection, and a real BEGIN IMMEDIATE (the
sqlite3 module's default would start the transaction only at the first INSERT, leaving DDL outside it), so a
failed check rolls the whole upgrade back, schema and version included.
"""
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Connection, Engine


def engine_for(url: str) -> Engine:
    engine = create_engine(url)

    @event.listens_for(engine, "connect")
    def _connect(dbapi_conn, _):
        dbapi_conn.isolation_level = None                     # we say BEGIN ourselves
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=OFF")
        cur.execute("PRAGMA busy_timeout=5000")
        if cur.execute("PRAGMA foreign_keys").fetchone()[0] != 0:
            raise RuntimeError("couldn't turn foreign keys off for the migration")
        cur.close()

    @event.listens_for(engine, "begin")
    def _begin(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


def check(conn: Connection) -> None:
    broken = conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    if broken:
        tables = sorted({row[0] for row in broken})
        raise RuntimeError(f"the migration would leave {len(broken)} broken foreign key reference(s) in "
                           f"{', '.join(tables)}; nothing was changed")


def after_migrations(conn: Connection) -> None:
    """Runs inside the migration's transaction, before it commits."""
    check(conn)
