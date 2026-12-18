"""scene playlists (Phase 5, T5.5): each scene's list of audio tracks

Revision ID: 0011
Revises: 0010
"""
from alembic import op
import sqlalchemy as sa


revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('scene') as b:
        b.add_column(sa.Column('playlist', sa.JSON(), nullable=False, server_default='[]'))


def downgrade():
    with op.batch_alter_table('scene') as b:
        b.drop_column('playlist')
