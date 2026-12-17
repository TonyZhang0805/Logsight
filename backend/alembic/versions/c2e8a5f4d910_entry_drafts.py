"""entry drafts

Revision ID: c2e8a5f4d910
Revises: b7e4c2a91d30
Create Date: 2026-12-15 01:30:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'c2e8a5f4d910'
down_revision: str | None = 'b7e4c2a91d30'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'entry_drafts',
        sa.Column('entry_id', sa.String(length=36), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['entry_id'], ['entries.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('entry_id'),
    )


def downgrade() -> None:
    op.drop_table('entry_drafts')
