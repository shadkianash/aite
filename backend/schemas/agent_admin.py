"""Contracts for the agent wizard."""

from __future__ import annotations

import re
import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,39}$")


class AgentProfileCreate(BaseModel):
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


class AgentProfileRead(BaseModel):
    id: uuid.UUID | None = None
    key: str
    label: str
    vendor: str
    product: str
    aliases: list[str]
    enabled: bool = True
    builtin: bool = False
    created_at: datetime | None = None


class AgentList(BaseModel):
    items: list[AgentProfileRead]
