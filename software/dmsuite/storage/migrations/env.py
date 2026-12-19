from alembic import context

from dmsuite.storage import migrate_guard
from dmsuite.storage.models import Base

config = context.config
# Migrations always use their own engine with foreign keys off (see migrate_guard): a table rebuild under
# foreign keys would run the ON DELETE actions of every table that points at the rebuilt one.
engine = migrate_guard.engine_for(config.get_main_option("sqlalchemy.url"))
try:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True,
                          transactional_ddl=True)
        with context.begin_transaction():
            context.run_migrations()
            migrate_guard.after_migrations(connection)
        if connection.in_transaction():
            connection.commit()
finally:
    engine.dispose()
