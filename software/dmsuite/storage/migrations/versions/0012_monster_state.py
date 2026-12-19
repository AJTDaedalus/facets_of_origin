"""monster state (Phase 6, T6.28): a monster token's spent recharge actions, uses and legendary actions

Revision ID: 0012
Revises: 0011
"""
from alembic import op
import sqlalchemy as sa


revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('token') as b:
        b.add_column(sa.Column('monster_state', sa.JSON(), nullable=False, server_default='{}'))


def downgrade():
    with op.batch_alter_table('token') as b:
        b.drop_column('monster_state')
