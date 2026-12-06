"""agent_runs.parent_id: a run can be asked for by another (Chittu delegating to a sub-agent)

Revision ID: 0030
Revises: 0029
"""
from alembic import op
import sqlalchemy as sa

revision = '0030'
down_revision = '0029'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('agent_runs', sa.Column('parent_id', sa.String(36), nullable=True))
    op.create_index('ix_agent_runs_parent', 'agent_runs', ['parent_id'])


def downgrade() -> None:
    op.drop_index('ix_agent_runs_parent', table_name='agent_runs')
    op.drop_column('agent_runs', 'parent_id')
