"""Request and response models for the coordinator endpoint."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from backend.schemas.diagnostic import DiagnosticReport

AgentStatus = Literal["completed", "insufficient_information", "unsupported", "failed"]


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class AgentQueryRequest(BaseModel):
    query: str = Field(
        min_length=3,
        max_length=8000,
        description="Consulta del analista en lenguaje natural",
    )
    conversation_id: str | None = Field(
        default=None,
        max_length=64,
        pattern=r"^[A-Za-z0-9._-]+$",
        description="Identificador de conversación provisto por el cliente",
    )
    incident_id: uuid.UUID | None = Field(
        default=None, description="Incidente cuyos metadatos puede consultar el especialista"
    )
    client_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="Cliente propietario del incidente (se valida contra el incidente)",
    )
    attachments: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Nombres de archivos ya cargados en el incidente",
    )
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)
    strategy: Literal["auto", "single", "swarm"] = Field(
        default="auto",
        description="auto usa el orquestador cuando hay varios especialistas aplicables",
    )


class AgentMeta(BaseModel):
    model: str
    latency_ms: float
    classification_source: str


class AgentQueryResponse(BaseModel):
    conversation_id: str
    status: AgentStatus
    technology: str | None
    technology_label: str | None
    specialist: str | None
    specialists: list[str] = Field(default_factory=list)
    message: str
    report: DiagnosticReport | None
    warnings: list[str]
    meta: AgentMeta
