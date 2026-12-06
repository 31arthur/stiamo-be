"""bot_feedback and bot_rules: why lines were taken off a bot's desk, and what the owner taught the bot

Revision ID: 0029
Revises: 0028
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0029'
down_revision = '0028'
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade() -> None:
    op.create_table(
        'bot_feedback',
        sa.Column('id', sa.String(36), primary_key=True), sa.Column('user_id', sa.String(36), nullable=False), sa.Column('channel_id', sa.String(36), nullable=False),
        sa.Column('entry_kind', sa.String(12), nullable=False), sa.Column('title', sa.String(200), nullable=False, server_default=''), sa.Column('source', sa.String(200), nullable=False, server_default=''),
        sa.Column('workspace', sa.String(16), nullable=False, server_default=''), sa.Column('reason', sa.String(12), nullable=False), sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_bot_feedback_bot', 'bot_feedback', ['user_id', 'channel_id', 'at'])
    op.create_table(
        'bot_rules',
        sa.Column('id', sa.String(36), primary_key=True), sa.Column('user_id', sa.String(36), nullable=False), sa.Column('channel_id', sa.String(36), nullable=False),
        sa.Column('text', sa.String(300), nullable=False), sa.Column('kind', sa.String(12), nullable=False, server_default='note'), sa.Column('params', JSON, nullable=False, server_default='{}'),
        sa.Column('status', sa.String(10), nullable=False, server_default='proposed'), sa.Column('evidence', sa.Integer, nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('decided_at', sa.DateTime(timezone=True)),
    )
    op.create_index('ix_bot_rules_bot', 'bot_rules', ['user_id', 'channel_id', 'status'])


def downgrade() -> None:
    op.drop_table('bot_rules')
    op.drop_table('bot_feedback')
