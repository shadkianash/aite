"""Contracts for the agent catalog, editor and search configuration."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

from backend.agents.skills import DEFAULT_TOOL_NAMES, TOOL_NAMES, normalize_tool_names

KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,39}$")
SearchAuthType = Literal["none", "basic", "form"]
MAX_SEARCH_URLS = 20


def _validate_search_url(value: str) -> str:
    url = value.strip()
    if len(url) > 500:
        raise ValueError("Cada URL puede tener hasta 500 caracteres.")
    try:
        parsed = urlsplit(url)
        parsed.port
    except ValueError as exc:
        raise ValueError(f"URL inválida: {url}") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Cada URL debe usar http:// o https:// e incluir un host.")
    if parsed.username or parsed.password:
        raise ValueError("Las URLs no pueden incluir credenciales embebidas.")
    if parsed.fragment:
        raise ValueError("Las URLs no pueden incluir fragmentos.")
    return url


class AgentSearchInput(BaseModel):
    search_urls: list[str] = Field(
        default_factory=list,
        max_length=MAX_SEARCH_URLS,
        description="URLs específicas del fabricante. Pueden incluir {query}.",
    )
    search_auth_type: SearchAuthType = "none"
    search_login_url: str | None = Field(default=None, max_length=500)
    search_username: str | None = Field(default=None, max_length=255)
    search_password: str | None = Field(
        default=None,
        max_length=500,
        description="Contraseña de login; nunca se devuelve en las respuestas.",
    )
    search_username_field: str = Field(default="username", min_length=1, max_length=100)
    search_password_field: str = Field(default="password", min_length=1, max_length=100)
    search_query_param: str = Field(default="q", min_length=1, max_length=100)
    search_result_selector: str = Field(default="", max_length=300)
    clear_search_password: bool = False

    @field_validator("search_urls")
    @classmethod
    def _validate_urls(cls, values: list[str]) -> list[str]:
        cleaned = [_validate_search_url(value) for value in values if value.strip()]
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("Las URLs de búsqueda no pueden repetirse.")
        return cleaned

    @field_validator("search_login_url")
    @classmethod
    def _validate_login_url(cls, value: str | None) -> str | None:
        return _validate_search_url(value) if value and value.strip() else None

    @field_validator("search_username", "search_password")
    @classmethod
    def _strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("search_result_selector")
    @classmethod
    def _strip_selector(cls, value: str) -> str:
        return value.strip()

    @field_validator("search_username_field", "search_password_field", "search_query_param")
    @classmethod
    def _strip_field_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("El nombre del campo no puede estar vacío.")
        return stripped


class AgentProfileCreate(AgentSearchInput):
    key: str = Field(
        min_length=3,
        max_length=40,
        pattern=KEY_PATTERN.pattern,
        description="Clave técnica única, minúsculas, números y guion bajo",
    )
    label: str = Field(min_length=3, max_length=160)
    vendor: str = Field(min_length=2, max_length=120)
    product: str = Field(min_length=2, max_length=120)
    aliases: list[str] = Field(min_length=1, max_length=20)
    system_prompt: str | None = Field(
        default=None,
        max_length=8000,
        description="Instrucciones propias del especialista; se le agregan las reglas comunes",
    )
    tools: list[str] = Field(
        default_factory=lambda: list(DEFAULT_TOOL_NAMES),
        min_length=1,
        max_length=len(TOOL_NAMES),
        description="Herramientas habilitadas para este especialista",
    )
    enabled: bool = True

    @field_validator("key")
    @classmethod
    def _normalize_key(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("label", "vendor", "product")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("El campo no puede estar vacío.")
        return stripped

    @field_validator("aliases")
    @classmethod
    def _normalize_aliases(cls, values: list[str]) -> list[str]:
        seen: set[str] = set()
        aliases: list[str] = []
        for value in values:
            alias = " ".join(value.strip().lower().split())
            if not alias:
                continue
            if len(alias) > 60:
                raise ValueError("Cada alias puede tener hasta 60 caracteres.")
            if alias not in seen:
                seen.add(alias)
                aliases.append(alias)
        if not aliases:
            raise ValueError("Indicá al menos un alias.")
        return aliases

    @field_validator("tools")
    @classmethod
    def _validate_tools(cls, values: list[str]) -> list[str]:
        normalized = normalize_tool_names(values)
        if not normalized:
            raise ValueError("Seleccioná al menos una herramienta conocida.")
        if len(normalized) != len(values):
            raise ValueError("Hay herramientas desconocidas o repetidas.")
        return list(normalized)


class AgentProfileUpdate(AgentSearchInput):
    label: str | None = Field(default=None, min_length=3, max_length=160)
    vendor: str | None = Field(default=None, min_length=2, max_length=120)
    product: str | None = Field(default=None, min_length=2, max_length=120)
    aliases: list[str] | None = Field(default=None, min_length=1, max_length=20)
    system_prompt: str | None = Field(default=None, max_length=8000)
    tools: list[str] | None = Field(default=None, min_length=1, max_length=len(TOOL_NAMES))
    enabled: bool | None = None

    @field_validator("label", "vendor", "product")
    @classmethod
    def _strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("El campo no puede estar vacío.")
        return stripped

    @field_validator("aliases")
    @classmethod
    def _normalize_aliases(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        seen: set[str] = set()
        aliases: list[str] = []
        for value in values:
            alias = " ".join(value.strip().lower().split())
            if not alias:
                continue
            if len(alias) > 60:
                raise ValueError("Cada alias puede tener hasta 60 caracteres.")
            if alias not in seen:
                seen.add(alias)
                aliases.append(alias)
        if not aliases:
            raise ValueError("Indicá al menos un alias.")
        return aliases

    @field_validator("tools")
    @classmethod
    def _validate_tools(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        normalized = normalize_tool_names(values)
        if not normalized:
            raise ValueError("Seleccioná al menos una herramienta conocida.")
        if len(normalized) != len(values):
            raise ValueError("Hay herramientas desconocidas o repetidas.")
        return list(normalized)


class AgentProfileRead(BaseModel):
    id: uuid.UUID | None = None
    key: str
    label: str
    vendor: str
    product: str
    aliases: list[str]
    tools: list[str] = Field(default_factory=list)
    role: Literal["specialist", "orchestrator"] = "specialist"
    enabled: bool = True
    builtin: bool = False
    editable: bool = True
    overridden: bool = False
    system_prompt: str = ""
    search_urls: list[str] = Field(default_factory=list)
    search_auth_type: SearchAuthType = "none"
    search_login_url: str | None = None
    search_username: str | None = None
    search_username_field: str = "username"
    search_password_field: str = "password"
    search_query_param: str = "q"
    search_password_configured: bool = False
    search_result_selector: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AgentList(BaseModel):
    items: list[AgentProfileRead]


class ToolCatalogItem(BaseModel):
    name: str
    label: str
    description: str
    configured: bool = True
    requires_configuration: bool = False


class ToolCatalog(BaseModel):
    items: list[ToolCatalogItem]
