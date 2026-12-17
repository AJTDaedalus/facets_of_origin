"""concentration (Phase 3, T3.16): what a non-PC token concentrates on (a PC's is on its sheet)

Revision ID: 0008
Revises: 0007
"""
from alembic import op
import sqlalchemy as sa


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('token') as b:
        b.add_column(sa.Column('concentration', sa.String(80), nullable=True))


def downgrade():
    with op.batch_alter_table('token') as b:
        b.drop_column('concentration')
