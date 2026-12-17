"""templates and saves (Phase 3, T3.12-T3.13): area templates on a scene, group saves on the table

Revision ID: 0007
Revises: 0006
"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('scene') as b:
        b.add_column(sa.Column('templates', sa.JSON(), nullable=False, server_default='[]'))
    with op.batch_alter_table('table_state') as b:
        b.add_column(sa.Column('saves', sa.JSON(), nullable=False, server_default='[]'))


def downgrade():
    with op.batch_alter_table('table_state') as b:
        b.drop_column('saves')
    with op.batch_alter_table('scene') as b:
        b.drop_column('templates')
