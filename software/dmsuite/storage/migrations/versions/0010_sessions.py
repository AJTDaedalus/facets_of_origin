"""sessions (Phase 4, T4.1): a game_session table, and each event's session number

Revision ID: 0010
Revises: 0009
"""
from alembic import op
import sqlalchemy as sa


revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'game_session',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('campaign_id', sa.Integer(), sa.ForeignKey('campaign.id', ondelete='CASCADE'), nullable=False),
        sa.Column('number', sa.Integer(), nullable=False),
        sa.Column('title', sa.String(120), nullable=False),
        sa.Column('status', sa.String(10), nullable=False),
        sa.Column('started', sa.DateTime(), nullable=True),
        sa.Column('ended', sa.DateTime(), nullable=True),
        sa.Column('plan', sa.String(300), nullable=True),
        sa.Column('date_start', sa.String(20), nullable=True),
        sa.Column('date_end', sa.String(20), nullable=True),
        sa.UniqueConstraint('campaign_id', 'number'),
    )
    op.create_index('one_running_session', 'game_session', ['campaign_id'], unique=True,
                    sqlite_where=sa.text("status = 'running'"))
    with op.batch_alter_table('event') as b:
        b.add_column(sa.Column('session', sa.Integer(), nullable=True))


def downgrade():
    with op.batch_alter_table('event') as b:
        b.drop_column('session')
    op.drop_index('one_running_session', 'game_session')
    op.drop_table('game_session')
