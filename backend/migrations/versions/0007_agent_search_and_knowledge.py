"""Per-agent search configuration and uploaded RAG documents.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "custom_agents",
        sa.Column("search_urls", sa.JSON(), server_default=sa.text("'[]'::json"), nullable=False),
    )
    op.add_column(
        "custom_agents",
        sa.Column(
            "search_auth_type",
            sa.String(length=20),
            server_default=sa.text("'none'"),
            nullable=False,
        ),
    )
    op.add_column(
        "custom_agents",
        sa.Column("search_login_url", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "custom_agents",
        sa.Column("search_username", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "custom_agents",
        sa.Column("search_password", sa.Text(), nullable=True),
    )
    op.add_column(
        "custom_agents",
        sa.Column(
            "search_username_field",
            sa.String(length=100),
            server_default=sa.text("'username'"),
            nullable=False,
        ),
    )
    op.add_column(
        "custom_agents",
        sa.Column(
            "search_password_field",
            sa.String(length=100),
            server_default=sa.text("'password'"),
            nullable=False,
        ),
    )
    op.add_column(
        "custom_agents",
        sa.Column(
            "search_query_param",
            sa.String(length=100),
            server_default=sa.text("'q'"),
            nullable=False,
        ),
    )
    op.add_column(
        "custom_agents",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )

    op.create_table(
        "agent_knowledge_documents",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("agent_key", sa.String(length=40), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("stored_path", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("content_type", sa.String(length=120), nullable=True),
        sa.Column("doc_type", sa.String(length=30), nullable=False),
        sa.Column("collection", sa.String(length=80), nullable=False),
        sa.Column("version", sa.String(length=80), nullable=True),
        sa.Column("category", sa.String(length=120), nullable=False),
        sa.Column("source", sa.String(length=500), nullable=False),
        sa.Column("approval_status", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("chunk_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_knowledge_documents")),
    )
    op.create_index(
        "ix_agent_knowledge_documents_agent_created",
        "agent_knowledge_documents",
        ["agent_key", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_agent_knowledge_documents_agent_created",
        table_name="agent_knowledge_documents",
    )
    op.drop_table("agent_knowledge_documents")
    op.drop_column("custom_agents", "updated_at")
    op.drop_column("custom_agents", "search_query_param")
    op.drop_column("custom_agents", "search_password_field")
    op.drop_column("custom_agents", "search_username_field")
    op.drop_column("custom_agents", "search_password")
    op.drop_column("custom_agents", "search_username")
    op.drop_column("custom_agents", "search_login_url")
    op.drop_column("custom_agents", "search_auth_type")
    op.drop_column("custom_agents", "search_urls")
