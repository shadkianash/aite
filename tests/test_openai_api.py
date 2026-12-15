"""OpenAI-compatible adapter used by Open WebUI."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from backend.main import create_app
from tests.support import make_report


def _report_json() -> str:
    report = make_report(
        evidence=[{"message": "Agent disconnected", "file": "agent.log", "line": 12}],
        additional_information_needed=[],
    )
    return json.dumps(report.model_dump(mode="json"))


def _request() -> dict:
    return {
        "model": "llama3.1:8b",
        "messages": [{"role": "user", "content": "Cortex XDR: Agent disconnected"}],
    }


def test_chat_completions_returns_markdown(make_settings, fake_ollama):
    fake_ollama.queue_chat(_report_json())
    settings = make_settings(ollama_base_url=fake_ollama.base_url)

    with TestClient(create_app(settings)) as client:
        response = client.post("/v1/chat/completions", json=_request())

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["object"] == "chat.completion"
    assert payload["choices"][0]["message"]["role"] == "assistant"
    assert "Agent disconnected" in payload["choices"][0]["message"]["content"]
    assert payload["choices"][0]["finish_reason"] == "stop"


def test_streaming_returns_sse_chunks(make_settings, fake_ollama):
    fake_ollama.queue_chat(_report_json())
    settings = make_settings(ollama_base_url=fake_ollama.base_url)

    with TestClient(create_app(settings)) as client:
        with client.stream(
            "POST", "/v1/chat/completions", json={**_request(), "stream": True}
        ) as response:
            body = "".join(response.iter_text())

    assert response.status_code == 200
    assert "chat.completion.chunk" in body
    assert "data: [DONE]" in body


def test_optional_api_key_is_enforced(make_settings, fake_ollama):
    fake_ollama.queue_chat(_report_json())
    settings = make_settings(
        ollama_base_url=fake_ollama.base_url,
        openai_compat_api_key="secret-key",
    )

    with TestClient(create_app(settings)) as client:
        missing = client.post("/v1/chat/completions", json=_request())
        allowed = client.post(
            "/v1/chat/completions",
            json=_request(),
            headers={"Authorization": "Bearer secret-key"},
        )

    assert missing.status_code == 401
    assert allowed.status_code == 200


def test_models_endpoint(make_settings, fake_ollama):
    settings = make_settings(ollama_base_url=fake_ollama.base_url)
    with TestClient(create_app(settings)) as client:
        response = client.get("/v1/models")

    assert response.status_code == 200
    assert response.json()["data"][0]["id"] == settings.ollama_chat_model


def test_rejects_requests_without_user_messages(make_settings, fake_ollama):
    settings = make_settings(ollama_base_url=fake_ollama.base_url)
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "system", "content": "reglas"}]},
        )
    assert response.status_code == 422
