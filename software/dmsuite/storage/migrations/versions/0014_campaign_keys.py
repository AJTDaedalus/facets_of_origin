"""orphaned campaign key-value rows (Phase 6, T6.64): delete KeyValue rows kept for a campaign that no longer
exists

Before 6.10 nothing deleted a campaign's KeyValue rows (review H13 of 6.8), so a campaign row removed by hand
left its timers, clock, undo history and the rest behind. SQLite reuses the highest free id, so a campaign
registered later could have picked them up. Only rows under a campaign prefix whose campaign id has no row in
`campaign` are deleted; server-wide rows and every live campaign's rows are left alone. Nothing could read the
deleted rows, so the downgrade has nothing to put back.

Revision ID: 0014
Revises: 0013
"""
from alembic import op
import sqlalchemy as sa


revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None

# the campaign prefixes as of this migration (storage.models.CAMPAIGN_KEYS may grow later)
PREFIXES = ("audio", "calendar", "clock-minutes", "hp-undo", "journal", "macros", "plan-ticks",
            "recap-published", "rest", "timer-apps", "timers", "weather")


def upgrade():
    conn = op.get_bind()
    live = {r[0] for r in conn.execute(sa.text("SELECT id FROM campaign"))}
    gone = []
    for (key,) in conn.execute(sa.text("SELECT key FROM kv")):
        prefix, _, rest = key.partition(":")
        n = rest.split(":", 1)[0]
        if prefix in PREFIXES and n.isdecimal() and int(n) not in live:
            gone.append(key)
    for key in gone:
        conn.execute(sa.text("DELETE FROM kv WHERE key = :k"), {"k": key})


def downgrade():
    pass
