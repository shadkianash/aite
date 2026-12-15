"""Normalized events, file processing metadata and analysis snapshots.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "incident_files", sa.Column("detected_format", sa.String(length=20), nullable=True)
    )
    op.add_column("incident_files", sa.Column("encoding", sa.String(length=20), nullable=True))
    op.add_column("incident_files", sa.Column("technology", sa.String(length=40), nullable=True))
    op.add_column(
        "incident_files",
        sa.Column("event_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "incident_files",
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'stored'"), nullable=False
        ),
    )
    op.add_column("incident_files", sa.Column("error", sa.Text(), nullable=True))
    op.add_column(
        "incident_files", sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True)
    )

    op.create_table(
        "incident_events",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("source_name", sa.String(length=300), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("original_timestamp", sa.Text(), nullable=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "timestamp_ambiguous",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("component", sa.String(length=120), nullable=True),
        sa.Column(
            "severity", sa.String(length=20), server_default=sa.text("'unknown'"), nullable=False
        ),
        sa.Column("severity_raw", sa.String(length=40), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("event_id", sa.String(length=120), nullable=True),
        sa.Column(
            "technology", sa.String(length=40), server_default=sa.text("'generic'"), nullable=False
        ),
        sa.Column("format", sa.String(length=20), server_default=sa.text("'log'"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["file_id"],
            ["incident_files.id"],
            name=op.f("fk_incident_events_file_id_incident_files"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["incident_id"],
            ["incidents.id"],
            name=op.f("fk_incident_events_incident_id_incidents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_incident_events")),
    )
    op.create_index(
        op.f("ix_incident_events_file_id"), "incident_events", ["file_id"], unique=False
    )
    op.create_index(
        "ix_incident_events_incident_id_timestamp",
        "incident_events",
        ["incident_id", "timestamp"],
        unique=False,
    )
    op.create_index(
        "ix_incident_events_incident_id_severity",
        "incident_events",
        ["incident_id", "severity"],
        unique=False,
    )

    op.create_table(
        "incident_analyses",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["incident_id"],
            ["incidents.id"],
            name=op.f("fk_incident_analyses_incident_id_incidents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_incident_analyses")),
    )
    op.create_index(
        op.f("ix_incident_analyses_incident_id"),
        "incident_analyses",
        ["incident_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_incident_analyses_incident_id"), table_name="incident_analyses")
    op.drop_table("incident_analyses")
    op.drop_index("ix_incident_events_incident_id_severity", table_name="incident_events")
    op.drop_index("ix_incident_events_incident_id_timestamp", table_name="incident_events")
    op.drop_index(op.f("ix_incident_events_file_id"), table_name="incident_events")
    op.drop_table("incident_events")
    op.drop_column("incident_files", "processed_at")
    op.drop_column("incident_files", "error")
    op.drop_column("incident_files", "status")
    op.drop_column("incident_files", "event_count")
    op.drop_column("incident_files", "technology")
    op.drop_column("incident_files", "encoding")
    op.drop_column("incident_files", "detected_format")
