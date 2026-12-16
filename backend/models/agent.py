"""Configurable specialist profiles and their uploaded knowledge."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.models.base import Base


class CustomAgent(Base):
    __tablename__ = "custom_agents"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=text("gen_random_uuid()")
    )
    key: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    label: Mapped[str] = mapped_column(String(160), nullable=False)
    vendor: Mapped[str] = mapped_column(String(120), nullable=False)
    product: Mapped[str] = mapped_column(String(120), nullable=False)
    aliases: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    tools: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        server_default=text('\'["get_incident_context", "search_documentation"]\'::json'),
    )
    search_urls: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, server_default=text("'[]'::json")
    )
    search_auth_type: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'none'")
    )
    search_login_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    search_username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    search_password: Mapped[str | None] = mapped_column(Text, nullable=True)
    search_username_field: Mapped[str] = mapped_column(
        String(100), nullable=False, server_default=text("'username'")
    )
    search_password_field: Mapped[str] = mapped_column(
        String(100), nullable=False, server_default=text("'password'")
    )
    search_query_param: Mapped[str] = mapped_column(
        String(100), nullable=False, server_default=text("'q'")
    )
    search_result_selector: Mapped[str] = mapped_column(
        String(300), nullable=False, default="", server_default=text("''")
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    def aliases_list(self) -> list[str]:
        value: Any = self.aliases
        return [str(item) for item in value] if isinstance(value, list) else []

    def tools_list(self) -> list[str]:
        value: Any = self.tools
        return [str(item) for item in value] if isinstance(value, list) else []

    def search_urls_list(self) -> list[str]:
        value: Any = self.search_urls
        return [str(item) for item in value] if isinstance(value, list) else []


class AgentKnowledgeDocument(Base):
    """An uploaded document that feeds one agent's RAG collections."""

    __tablename__ = "agent_knowledge_documents"
    __table_args__ = (
        Index("ix_agent_knowledge_documents_agent_created", "agent_key", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=text("gen_random_uuid()")
    )
    agent_key: Mapped[str] = mapped_column(String(40), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_path: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    doc_type: Mapped[str] = mapped_column(String(30), nullable=False)
    collection: Mapped[str] = mapped_column(String(80), nullable=False)
    version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    category: Mapped[str] = mapped_column(String(120), nullable=False)
    source: Mapped[str] = mapped_column(String(500), nullable=False)
    approval_status: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
