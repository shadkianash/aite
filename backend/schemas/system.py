"""Contracts for platform component restarts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

RestartComponent = Literal["backend", "postgres", "qdrant", "ollama", "open-webui"]


class RestartRequest(BaseModel):
    components: list[RestartComponent] = Field(
        default_factory=lambda: ["backend"], min_length=1, max_length=5
    )
    confirm: bool = False
    reason: str | None = Field(default=None, max_length=300)


class RestartComponentInfo(BaseModel):
    name: RestartComponent
    label: str
    available: bool
    requires_docker: bool = False


class RestartOptions(BaseModel):
    enabled: bool
    docker_available: bool
    items: list[RestartComponentInfo]


class RestartResult(BaseModel):
    scheduled: list[str] = Field(default_factory=list)
    restarted: list[str] = Field(default_factory=list)
    errors: dict[str, str] = Field(default_factory=dict)
    detail: str = ""
