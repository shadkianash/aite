"""Schemas for the configuration API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

SettingKind = Literal["string", "int", "float", "bool", "path", "secret"]
SettingSource = Literal["override", "env", "default"]


class SettingItem(BaseModel):
    key: str
    env: str
    group: str
    label: str
    description: str = ""
    kind: SettingKind
    value: Any = None
    default: Any = None
    source: SettingSource
    editable: bool
    restart_required: bool
    secret: bool
    configured: bool
    minimum: float | None = None
    maximum: float | None = None
    choices: list[str] | None = None


class SettingGroup(BaseModel):
    id: str
    label: str
    description: str = ""
    items: list[SettingItem]


class SettingsSnapshot(BaseModel):
    groups: list[SettingGroup]
    overrides: list[str]
    app_version: str
    environment: str


class SettingsUpdate(BaseModel):
    values: dict[str, Any] = Field(min_length=1, description="Pares clave/valor a guardar")


class SettingsUpdateResult(BaseModel):
    applied: list[str]
    requires_restart: list[str]
    snapshot: SettingsSnapshot


class OllamaConnectionTestRequest(BaseModel):
    base_url: str | None = Field(
        default=None,
        max_length=2048,
        description="URL a probar. Si se omite, se usa la configuración efectiva.",
    )


class OllamaModelInfo(BaseModel):
    name: str
    size_bytes: int | None = None
    modified_at: str | None = None


class OllamaConnectionTestResult(BaseModel):
    ok: bool
    base_url: str
    latency_ms: float
    models: list[OllamaModelInfo] = Field(default_factory=list)
    detail: str


class LLMModelInfo(BaseModel):
    name: str
    context_length: int | None = None
    modified_at: str | None = None


class OpenRouterConnectionTestRequest(BaseModel):
    base_url: str | None = Field(default=None, max_length=2048)
    api_key: str | None = Field(default=None, max_length=4096)
    model: str | None = Field(default=None, max_length=300)


class OpenRouterConnectionTestResult(BaseModel):
    ok: bool
    provider: Literal["openrouter"] = "openrouter"
    base_url: str
    latency_ms: float
    models: list[LLMModelInfo] = Field(default_factory=list)
    detail: str
    model: str | None = None
    model_available: bool | None = None
    transaction: dict[str, Any] | None = None
