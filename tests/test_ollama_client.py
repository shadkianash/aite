"""Ollama connectivity against a real local HTTP server."""

from __future__ import annotations

import httpx
import pytest

from backend.core.clients.ollama import OllamaClient
from backend.core.health import ComponentStatus, HealthService, OllamaProbe


async def test_list_models_parses_tags_response(fake_ollama):
    client = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
    try:
        models = await client.list_models()
    finally:
        await client.close()

    assert [m.name for m in models] == ["gpt-oss:120b-cloud", "nomic-embed-text"]
    assert models[0].size_bytes == 42


async def test_unreachable_ollama_raises_connection_error():
    client = OllamaClient("http://127.0.0.1:9", timeout_seconds=0.5)
    try:
        with pytest.raises(httpx.ConnectError):
            await client.list_models()
    finally:
        await client.close()


async def test_probe_reports_ok_when_models_are_present(fake_ollama):
    client = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
    try:
        result = await OllamaProbe(
            client, required_models=("gpt-oss:120b-cloud", "nomic-embed-text")
        ).check()
    finally:
        await client.close()

    assert result.status is ComponentStatus.OK
    assert result.detail is not None and "2 model(s)" in result.detail


async def test_probe_degrades_when_configured_model_is_missing(fake_ollama):
    client = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
    try:
        result = await OllamaProbe(client, required_models=("mistral:7b",)).check()
    finally:
        await client.close()

    assert result.status is ComponentStatus.DEGRADED
    assert result.detail is not None and "mistral:7b" in result.detail


async def test_health_service_with_real_ollama_client(fake_ollama):
    client = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
    try:
        report = await HealthService(
            [OllamaProbe(client, required_models=("gpt-oss:120b-cloud",))], timeout_seconds=2
        ).check()
    finally:
        await client.close()

    assert report.status is ComponentStatus.OK
