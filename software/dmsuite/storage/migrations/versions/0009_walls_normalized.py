"""store scene walls parsed (Phase 3, T3.17): a scene imported from a .dd2vtt kept the file's own wall
lists, and every read parsed them again; now they're stored as segments, with the same rev

Revision ID: 0009
Revises: 0008
"""
import json

from alembic import op
import sqlalchemy as sa


revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade():
    from dmsuite.table.walls import normalize
    bind = op.get_bind()
    for sid, walls in bind.execute(sa.text("SELECT id, walls FROM scene")).fetchall():
        raw = json.loads(walls) if isinstance(walls, str) else walls
        if isinstance(raw, dict) and "segments" in raw and "rev" in raw:
            continue
        bind.execute(sa.text("UPDATE scene SET walls = :w WHERE id = :id"),
                     {"w": json.dumps(normalize(raw)), "id": sid})


def downgrade():
    pass            # parsed walls read fine on the old code too
