"""day_rituals: the day started and closed, and what had to happen in it

Revision ID: 0028
Revises: 0027
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0028'
down_revision = '0027'
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade() -> None:
    op.create_table(
        'day_rituals',
        sa.Column('id', sa.String(36), primary_key=True), sa.Column('user_id', sa.String(36), nullable=False), sa.Column('day', sa.String(10), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True)), sa.Column('closed_at', sa.DateTime(timezone=True)),
        sa.Column('must_do', JSON, nullable=False, server_default='[]'), sa.Column('summary', JSON, nullable=False, server_default='{}'),
        sa.UniqueConstraint('user_id', 'day', name='uq_day_rituals_day'),
    )


def downgrade() -> None:
    op.drop_table('day_rituals')
