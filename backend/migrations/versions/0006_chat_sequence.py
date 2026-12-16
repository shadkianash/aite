"""Add a monotonic sequence to chat messages.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "incident_chat_messages",
        sa.Column("sequence", sa.BigInteger(), sa.Identity(), nullable=False),
    )
    op.create_index(
        "ix_incident_chat_messages_incident_sequence",
        "incident_chat_messages",
        ["incident_id", "sequence"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_incident_chat_messages_incident_sequence",
        table_name="incident_chat_messages",
    )
    op.drop_column("incident_chat_messages", "sequence")
