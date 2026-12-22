"""Configuration service: validation, persistence and runtime application."""

from __future__ import annotations

from typing import Any

import pytest

from backend.core.settings_registry import SettingValidationError
from backend.core.settings_service import (
    InMemorySettingsStore,
    SettingsService,
    SettingsStoreError,
)


def _service(make_settings, initial: dict[str, Any] | None = None):
    settings = make_settings()
    store = InMemorySettingsStore(initial)
    return settings, store, SettingsService(settings, store)


def _items(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["key"]: item for group in snapshot["groups"] for item in group["items"]}


def test_snapshot_lists_every_setting_and_hides_secrets(make_settings):
    settings, _, service = _service(make_settings)
    snapshot = service.snapshot()

    assert [group["id"] for group in snapshot["groups"]] == [
        "application",
        "api",
        "database",
        "qdrant",
        "llm",
        "ollama",
        "openrouter",
        "agent",
        "tools",
        "openwebui",
        "storage",
        "uploads",
        "health",
    ]
    items = _items(snapshot)
    assert items["ollama_chat_model"]["value"] == settings.ollama_chat_model
    assert items["postgres_password"]["secret"] is True
    assert items["postgres_password"]["value"] is None
    assert items["postgres_password"]["configured"] is True
    assert items["qdrant_api_key"]["configured"] is False
    assert items["postgres_host"]["editable"] is False
    assert items["ollama_temperature"]["editable"] is True
    assert items["ollama_base_url"]["editable"] is True
    assert items["ollama_base_url"]["restart_required"] is True
    assert items["llm_provider"]["value"] == "ollama"
    assert items["llm_provider"]["choices"] == ["ollama", "openrouter"]
    assert items["openrouter_api_key"]["secret"] is True
    assert items["openrouter_api_key"]["value"] is None
    assert items["qdrant_url"]["editable"] is True
    assert items["qdrant_prefer_grpc"]["restart_required"] is True


def test_source_reports_env_override_and_default(make_settings, monkeypatch):
    settings, _, service = _service(make_settings, {"ollama_temperature": 0.5})
    monkeypatch.setenv("OLLAMA_NUM_CTX", "4096")
    service._overrides["ollama_temperature"] = 0.5  # noqa: SLF001 - snapshot input
    setattr(settings, "ollama_temperature", 0.5)

    items = _items(service.snapshot())

    assert items["ollama_temperature"]["source"] == "override"
    assert items["ollama_num_ctx"]["source"] == "env"
    assert items["agent_max_history_turns"]["source"] == "default"


async def test_update_applies_runtime_values_and_persists(make_settings):
    settings, store, service = _service(make_settings)

    result = await service.update({"ollama_temperature": 0.4, "agent_max_history_turns": 3})

    assert result["applied"] == ["agent_max_history_turns", "ollama_temperature"]
    assert result["requires_restart"] == []
    assert settings.ollama_temperature == 0.4
    assert settings.agent_max_history_turns == 3
    assert await store.load() == {"ollama_temperature": 0.4, "agent_max_history_turns": 3}
    items = _items(result["snapshot"])
    assert items["ollama_temperature"]["source"] == "override"
    assert items["ollama_temperature"]["value"] == 0.4


async def test_editable_secret_is_stored_but_never_serialized(make_settings):
    settings, store, service = _service(make_settings)

    result = await service.update({"openwebui_admin_api_key": "admin-secret"})

    assert result["applied"] == ["openwebui_admin_api_key"]
    assert settings.openwebui_admin_api_key.get_secret_value() == "admin-secret"
    item = _items(result["snapshot"])["openwebui_admin_api_key"]
    assert item["secret"] is True
    assert item["value"] is None
    assert item["configured"] is True
    assert (await store.load())["openwebui_admin_api_key"] == "admin-secret"


async def test_restart_required_values_are_persisted_but_not_applied(make_settings):
    settings, store, service = _service(make_settings)

    result = await service.update({"ollama_timeout_seconds": 30})

    assert result["requires_restart"] == ["ollama_timeout_seconds"]
    assert result["applied"] == []
    assert settings.ollama_timeout_seconds == 60.0
    assert await store.load() == {"ollama_timeout_seconds": 30.0}
    assert _items(result["snapshot"])["ollama_timeout_seconds"]["source"] == "override"


async def test_connection_settings_require_restart(make_settings):
    settings, store, service = _service(make_settings)

    result = await service.update({"ollama_base_url": "http://host.docker.internal:11434"})

    assert result["requires_restart"] == ["ollama_base_url"]
    assert result["applied"] == []
    assert settings.ollama_base_url == "http://10.106.4.200:11434"
    assert await store.load() == {"ollama_base_url": "http://host.docker.internal:11434"}


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"does_not_exist": 1}, "desconocidas"),
        ({"postgres_host": "elsewhere"}, "no editables"),
        ({"ollama_temperature": 3.0}, "máximo"),
        ({"agent_max_query_chars": 10}, "mínimo"),
        ({"agent_max_query_chars": 1.5}, "entero"),
        ({"agent_max_query_chars": float("inf")}, "número"),
        ({"agent_llm_classification_fallback": "sí"}, "true o false"),
        ({"ollama_chat_model": 5}, "texto"),
        ({"ollama_chat_model": "   "}, "vacío"),
        ({"openwebui_admin_api_key": "  "}, "vacío"),
        ({"log_level": "TRACE"}, "permitidos"),
    ],
)
async def test_update_rejects_invalid_input(make_settings, values, message):
    _, store, service = _service(make_settings)

    with pytest.raises(SettingValidationError, match=message):
        await service.update(values)

    assert await store.load() == {}


async def test_reset_restores_default_and_clears_override(make_settings):
    settings, store, service = _service(make_settings)
    await service.update({"ollama_temperature": 0.9})

    result = await service.reset(["ollama_temperature"])

    assert result["snapshot"]["overrides"] == []
    assert settings.ollama_temperature == 0.1
    assert await store.load() == {}


async def test_reset_rejects_readonly_and_unknown_keys(make_settings):
    _, _, service = _service(make_settings)

    with pytest.raises(SettingValidationError, match="no editables"):
        await service.reset(["postgres_host"])
    with pytest.raises(SettingValidationError, match="desconocidas"):
        await service.reset(["nope"])


async def test_load_overrides_applies_only_editable_known_keys(make_settings):
    settings = make_settings()
    store = InMemorySettingsStore(
        {
            "ollama_chat_model": "qwen2.5:7b",
            "postgres_host": "attacker",
            "not_a_setting": 1,
            "agent_max_query_chars": 12000,
        }
    )

    applied = await SettingsService(settings, store).load_overrides()

    assert applied == ["agent_max_query_chars", "ollama_chat_model"]
    assert settings.ollama_chat_model == "qwen2.5:7b"
    assert settings.agent_max_query_chars == 12000
    assert settings.postgres_host == "localhost"


async def test_load_overrides_ignores_invalid_stored_values(make_settings):
    settings = make_settings()
    store = InMemorySettingsStore({"ollama_temperature": 9.5})

    applied = await SettingsService(settings, store).load_overrides()

    assert applied == []
    assert settings.ollama_temperature == 0.1


async def test_load_overrides_survives_store_failure(make_settings):
    class BrokenStore:
        async def load(self) -> dict[str, Any]:
            raise SettingsStoreError("down")

        async def upsert(self, values: dict[str, Any]) -> None: ...

        async def delete(self, keys) -> None: ...

    applied = await SettingsService(make_settings(), BrokenStore()).load_overrides()

    assert applied == []


async def test_llm_provider_and_openrouter_settings_apply_without_restart(make_settings):
    settings, store, service = _service(make_settings)

    result = await service.update(
        {
            "llm_provider": "openrouter",
            "openrouter_base_url": "https://openrouter.ai/api/v1",
            "openrouter_api_key": "sk-or-test",
            "openrouter_model": "openai/gpt-4o-mini",
        }
    )

    assert result["requires_restart"] == []
    assert result["applied"] == [
        "llm_provider",
        "openrouter_api_key",
        "openrouter_base_url",
        "openrouter_model",
    ]
    assert settings.llm_provider == "openrouter"
    assert settings.llm_model == "openai/gpt-4o-mini"
    assert settings.openrouter_api_key.get_secret_value() == "sk-or-test"
    assert (await store.load())["openrouter_api_key"] == "sk-or-test"
    item = _items(result["snapshot"])["openrouter_api_key"]
    assert item["secret"] is True
    assert item["value"] is None
    assert item["configured"] is True
