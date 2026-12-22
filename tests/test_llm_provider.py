"""Provider routing between Ollama and OpenRouter."""

from __future__ import annotations

import pytest

from backend.core.clients.llm import ChatMessage, LLMConfigurationError
from backend.core.clients.ollama import OllamaClient
from backend.core.clients.provider import LLMRouter
from backend.core.health import ComponentStatus, LLMProbe


async def test_router_uses_openrouter_then_switches_back_to_ollama(
    make_settings, fake_ollama, fake_openrouter
):
    settings = make_settings(
        llm_provider="openrouter",
        openrouter_base_url=fake_openrouter.base_url,
        openrouter_api_key="test-key",
        openrouter_model="openai/gpt-4o-mini",
    )
    ollama = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
    router = LLMRouter(settings, ollama)
    try:
        fake_openrouter.queue_chat("respuesta openrouter")
        openrouter_response = await router.chat(
            [ChatMessage(role="user", content="hola")],
            model=settings.llm_model,
        )
        assert openrouter_response == "respuesta openrouter"
        assert fake_openrouter.chat_requests[0]["model"] == "openai/gpt-4o-mini"

        settings.llm_provider = "ollama"
        fake_ollama.queue_chat("respuesta ollama")
        ollama_response = await router.chat(
            [ChatMessage(role="user", content="hola")],
            model=settings.llm_model,
        )
        assert ollama_response == "respuesta ollama"
        assert fake_ollama.chat_requests[0]["model"] == "gpt-oss:120b-cloud"
    finally:
        await router.close()
        await ollama.close()


async def test_router_requires_openrouter_api_key(make_settings, fake_ollama):
    settings = make_settings(
        llm_provider="openrouter",
        openrouter_base_url="https://openrouter.ai/api/v1",
        openrouter_model="openai/gpt-4o-mini",
    )
    ollama = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
    router = LLMRouter(settings, ollama)
    try:
        with pytest.raises(LLMConfigurationError):
            await router.chat(
                [ChatMessage(role="user", content="hola")],
                model=settings.llm_model,
            )
    finally:
        await router.close()
        await ollama.close()


async def test_probe_reports_selected_openrouter_model(make_settings, fake_ollama, fake_openrouter):
    settings = make_settings(
        llm_provider="openrouter",
        openrouter_base_url=fake_openrouter.base_url,
        openrouter_api_key="test-key",
        openrouter_model="openai/gpt-4o-mini",
    )
    ollama = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
    router = LLMRouter(settings, ollama)
    try:
        probe = LLMProbe(
            router,
            name="openrouter",
            required_models=(settings.llm_model,),
        )
        result = await probe.check()
    finally:
        await router.close()
        await ollama.close()

    assert result.status is ComponentStatus.OK
    assert result.detail is not None and "2 model(s)" in result.detail
