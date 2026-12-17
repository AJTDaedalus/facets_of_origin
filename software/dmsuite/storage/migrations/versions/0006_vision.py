"""vision (Phase 3): scene light and vision mode, token vision settings, explored areas

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('scene') as b:
        b.add_column(sa.Column('light', sa.String(length=8), nullable=False, server_default='bright'))
        b.add_column(sa.Column('vision', sa.String(length=8), nullable=False, server_default='manual'))
    with op.batch_alter_table('token') as b:
        b.add_column(sa.Column('vision', sa.JSON(), nullable=False, server_default='{}'))
    op.create_table('explored',
    sa.Column('scene_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('area', sa.JSON(), nullable=True),
    sa.ForeignKeyConstraint(['scene_id'], ['scene.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('scene_id', 'user_id')
    )


def downgrade():
    op.drop_table('explored')
    with op.batch_alter_table('token') as b:
        b.drop_column('vision')
    with op.batch_alter_table('scene') as b:
        b.drop_column('vision')
        b.drop_column('light')
