"""Incident, upload and analysis contracts."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class IncidentCreate(BaseModel):
    client_name: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=3, max_length=300)


class IncidentFileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    original_filename: str
    size_bytes: int
    sha256: str
    content_type: str | None = None
    detected_format: str | None = None
    encoding: str | None = None
    technology: str | None = None
    event_count: int = 0
    status: str = "stored"
    error: str | None = None
    processed_at: datetime | None = None
    created_at: datetime


class IncidentRead(BaseModel):
    id: uuid.UUID
    client_name: str
    title: str
    status: str
    created_at: datetime
    updated_at: datetime
    files_count: int = 0
    events_count: int = 0


class IncidentDetail(IncidentRead):
    files: list[IncidentFileRead] = Field(default_factory=list)


class IncidentList(BaseModel):
    items: list[IncidentRead]
    total: int


class UploadedFile(BaseModel):
    file: IncidentFileRead
    skipped_lines: int = 0
    truncated: bool = False


class UploadResponse(BaseModel):
    incident_id: uuid.UUID
    files: list[UploadedFile]
    total_events: int


class AnalyzeRequest(BaseModel):
    include_agent: bool = Field(
        default=False,
        description="Ejecutar además el especialista Cortex XDR (requiere el proveedor LLM)",
    )
    version: str | None = Field(
        default=None, max_length=60, description="Versión del producto para filtrar documentación"
    )


class AnalysisSnapshot(BaseModel):
    id: uuid.UUID
    incident_id: uuid.UUID
    created_at: datetime
    payload: dict[str, Any]


class IncidentChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class IncidentChatMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: str
    content: str
    created_at: datetime


class IncidentChatHistory(BaseModel):
    items: list[IncidentChatMessageRead]


class IncidentChatMeta(BaseModel):
    model: str
    latency_ms: float
    specialist: str | None = None
    classification_source: str
    events_total: int
    events_included: int
    context_truncated: bool


class IncidentChatResponse(BaseModel):
    reply: str
    messages: list[IncidentChatMessageRead]
    meta: IncidentChatMeta


class LogLine(BaseModel):
    number: int
    text: str
    highlighted: bool = False


class LogFileContent(BaseModel):
    file_id: uuid.UUID
    source: str
    line: int
    total_lines: int
    lines: list[LogLine]
    truncated_before: bool = False
    truncated_after: bool = False
