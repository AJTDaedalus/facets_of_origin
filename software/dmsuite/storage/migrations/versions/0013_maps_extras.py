"""maps and table extras (Phase 6, T6.38, T6.40, T6.42): a scene's grid offset, fractional grid and grid
toggle; one-time password reset links, stored as hashes; codex reveals for one player

Revision ID: 0013
Revises: 0012
"""
from alembic import op
import sqlalchemy as sa


revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade():
    # Changing `grid` to a float rebuilds `scene` on SQLite. That is safe only because env.py runs every
    # migration with foreign keys off and checks them before committing (review G1); with them on, dropping
    # the old table deleted every token and explored area and cleared the table's current scene.
    with op.batch_alter_table('scene') as b:
        b.alter_column('grid', existing_type=sa.Integer(), type_=sa.Float(), existing_nullable=False)
        b.add_column(sa.Column('offset_x', sa.Float(), nullable=False, server_default='0'))
        b.add_column(sa.Column('offset_y', sa.Float(), nullable=False, server_default='0'))
        b.add_column(sa.Column('show_grid', sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_table('password_reset',
                    sa.Column('id', sa.Integer(), nullable=False),
                    sa.Column('token_hash', sa.String(length=64), nullable=False),
                    sa.Column('user_id', sa.Integer(), nullable=False),
                    sa.Column('campaign_id', sa.Integer(), nullable=False),
                    sa.Column('created_by', sa.Integer(), nullable=True),
                    sa.Column('created', sa.DateTime(), nullable=False),
                    sa.Column('expires', sa.DateTime(), nullable=False),
                    sa.Column('used', sa.DateTime(), nullable=True),
                    sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
                    sa.ForeignKeyConstraint(['campaign_id'], ['campaign.id'], ondelete='CASCADE'),
                    sa.ForeignKeyConstraint(['created_by'], ['user.id'], ondelete='SET NULL'),
                    sa.PrimaryKeyConstraint('id'),
                    sa.UniqueConstraint('token_hash'))
    op.create_table('player_reveal',
                    sa.Column('id', sa.Integer(), nullable=False),
                    sa.Column('campaign_id', sa.Integer(), nullable=False),
                    sa.Column('user_id', sa.Integer(), nullable=False),
                    sa.Column('path', sa.String(length=300), nullable=False),
                    sa.Column('secret', sa.String(length=60), nullable=False, server_default=''),
                    sa.Column('by', sa.Integer(), nullable=True),
                    sa.Column('ts', sa.DateTime(), nullable=False),
                    sa.ForeignKeyConstraint(['campaign_id'], ['campaign.id'], ondelete='CASCADE'),
                    sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
                    sa.ForeignKeyConstraint(['by'], ['user.id'], ondelete='SET NULL'),
                    sa.PrimaryKeyConstraint('id'),
                    sa.UniqueConstraint('campaign_id', 'user_id', 'path', 'secret'))


def downgrade():
    op.drop_table('player_reveal')
    op.drop_table('password_reset')
    with op.batch_alter_table('scene') as b:
        b.drop_column('show_grid')
        b.drop_column('offset_y')
        b.drop_column('offset_x')
        b.alter_column('grid', existing_type=sa.Float(), type_=sa.Integer(), existing_nullable=False)
