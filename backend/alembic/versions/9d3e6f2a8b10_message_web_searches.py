"""message web search traces

Revision ID: 9d3e6f2a8b10
Revises: c2e8a5f4d910
Create Date: 2026-12-16 22:40:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "9d3e6f2a8b10"
down_revision: str | None = "c2e8a5f4d910"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("messages", schema=None) as batch_op:
        batch_op.add_column(sa.Column("web_searches_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("messages", schema=None) as batch_op:
        batch_op.drop_column("web_searches_json")
