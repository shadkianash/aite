"""Agent profile validation and built-in override merging."""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from backend.api.agents import _base_profile, _merge_override
from backend.models.agent import CustomAgent
from backend.schemas.agent_admin import AgentProfileUpdate


def test_update_accepts_search_urls_and_rejects_invalid_scheme():
    payload = AgentProfileUpdate(
        search_urls=["https://docs.vendor.test/search?q={query}"],
        search_auth_type="form",
        search_login_url="https://docs.vendor.test/login",
    )
    assert payload.search_urls == ["https://docs.vendor.test/search?q={query}"]

    with pytest.raises(ValidationError):
        AgentProfileUpdate(search_urls=["javascript:alert(1)"])


def test_update_rejects_embedded_credentials():
    with pytest.raises(ValidationError, match="credenciales"):
        AgentProfileUpdate(search_urls=["https://user:pass@docs.vendor.test/"])


def test_builtin_override_never_exposes_password():
    base = _base_profile("windows")
    assert base is not None
    row = CustomAgent(
        id=uuid.uuid4(),
        key="windows",
        label="Windows editado",
        vendor="Microsoft",
        product="Windows",
        aliases=["windows"],
        system_prompt="prompt editado",
        tools=["get_incident_context", "search_documentation"],
        search_urls=["https://docs.microsoft.com/"],
        search_auth_type="basic",
        search_username="analista",
        search_password="super-secret",
        search_username_field="username",
        search_password_field="password",
        search_query_param="q",
        enabled=True,
    )

    merged = _merge_override(base, row)

    assert merged.overridden is True
    assert merged.label == "Windows editado"
    assert merged.search_password_configured is True
    assert "super-secret" not in merged.model_dump_json()
