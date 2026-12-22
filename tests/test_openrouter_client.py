"""OpenRouter client against a real local HTTP server."""

from __future__ import annotations

import pytest

from backend.core.clients.llm import (
    ChatMessage,
    LLMConfigurationError,
    LLMResponseError,
    LLMUnavailableError,
)
from backend.core.clients.openrouter import OpenRouterClient


async def test_list_models_uses_bearer_and_parses_catalog(fake_openrouter):
    client = OpenRouterClient(fake_openrouter.base_url, "test-key", timeout_seconds=2)
    try:
        models = await client.list_models()
    finally:
        await client.close()

    assert [model.name for model in models] == [
        "openai/gpt-4o-mini",
        "anthropic/claude-3.5-sonnet",
    ]
    assert all(model.context_length == 128000 for model in models)
    assert fake_openrouter.authorization_headers == ["Bearer test-key"]


async def test_chat_sends_model_messages_and_json_schema(fake_openrouter):
    fake_openrouter.queue_chat('{"summary": "ok"}')
    client = OpenRouterClient(fake_openrouter.base_url, "test-key", timeout_seconds=2)
    try:
        content = await client.chat(
            [
                ChatMessage(role="system", content="Respondé en JSON."),
                ChatMessage(role="user", content="Diagnóstico"),
            ],
            model="openai/gpt-4o-mini",
            temperature=0.2,
            response_schema={
                "type": "object",
                "properties": {"summary": {"type": "string"}},
                "required": ["summary"],
            },
        )
    finally:
        await client.close()

    assert content == '{"summary": "ok"}'
    request = fake_openrouter.chat_requests[0]
    assert request["model"] == "openai/gpt-4o-mini"
    assert request["temperature"] == 0.2
    assert request["stream"] is False
    assert request["response_format"] == {"type": "json_object"}
    assert "JSON Schema" in request["messages"][0]["content"]
    assert request["messages"][1] == {"role": "user", "content": "Diagnóstico"}


async def test_chat_reports_provider_http_error_with_transaction(fake_openrouter):
    fake_openrouter.queue_chat("", status=429)
    client = OpenRouterClient(fake_openrouter.base_url, "test-key", timeout_seconds=2)
    try:
        with pytest.raises(LLMResponseError) as error:
            await client.chat(
                [ChatMessage(role="user", content="hola")],
                model="openai/gpt-4o-mini",
            )
    finally:
        await client.close()

    assert "HTTP 429" in str(error.value)
    assert error.value.transaction is not None
    assert error.value.transaction["module"] == "openrouter"


async def test_unreachable_provider_raises_unavailable():
    client = OpenRouterClient("http://127.0.0.1:1/api/v1", "test-key", timeout_seconds=0.5)
    try:
        with pytest.raises(LLMUnavailableError):
            await client.list_models()
    finally:
        await client.close()


def test_client_requires_api_key():
    with pytest.raises(LLMConfigurationError):
        OpenRouterClient("https://openrouter.ai/api/v1", "  ")
