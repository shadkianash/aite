"""Contracts for per-agent knowledge uploads."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

DocType = Literal["official", "internal", "technical_reference"]
ApprovalStatus = Literal["approved", "draft"]


class AgentKnowledgeDocumentRead(BaseModel):
    id: uuid.UUID
    agent_key: str
    filename: str
    doc_type: DocType
    collection: str
    version: str | None = None
    category: str
    source: str
    approval_status: ApprovalStatus
    status: str
    chunk_count: int
    size_bytes: int
    error: str | None = None
    created_at: datetime
    updated_at: datetime


class AgentKnowledgeList(BaseModel):
    items: list[AgentKnowledgeDocumentRead] = Field(default_factory=list)
