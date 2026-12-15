"""Add the tool list to configurable specialist profiles.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "custom_agents",
        sa.Column(
            "tools",
            sa.JSON(),
            server_default=sa.text('\'["get_incident_context", "search_documentation"]\'::json'),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("custom_agents", "tools")
