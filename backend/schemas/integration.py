"""Contracts for the Open WebUI integration."""

from __future__ import annotations

from pydantic import BaseModel


class OpenWebUIConfigRead(BaseModel):
    enabled: bool
    base_url: str
    public_url: str
    openai_base_url: str
    model: str
    api_key_configured: bool
    admin_api_key_configured: bool


class OpenWebUIApplyResult(BaseModel):
    ok: bool
    detail: str
    applied_keys: list[str] = []
