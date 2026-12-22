"""HTTP contract of POST /api/v1/agent/query."""

from __future__ import annotations

import json
from urllib.parse import urlparse

from fastapi.testclient import TestClient

from backend.main import create_app
from tests.support import make_report


def _completed_report() -> str:
    report = make_report(
        evidence=[{"message": "Agent disconnected", "file": "agent.log", "line": 12}],
        additional_information_needed=[],
    )
    return json.dumps(report.model_dump(mode="json"))


def test_query_returns_structured_diagnostic(make_settings, fake_ollama):
    fake_ollama.queue_chat(_completed_report())
    settings = make_settings(ollama_base_url=fake_ollama.base_url)

    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/v1/agent/query",
            json={"query": "Cortex XDR: Agent disconnected desde las 10:00"},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "completed"
    assert payload["technology"] == "cortex_xdr"
    assert payload["specialist"] == "cortex_xdr"
    assert payload["report"]["summary"]
    assert len(payload["report"]["evidence"]) == 1
    assert payload["meta"]["classification_source"] == "rules"
    assert len(payload["conversation_id"]) == 32


def test_query_preserves_client_conversation_id(make_settings, fake_ollama):
    fake_ollama.queue_chat(_completed_report())
    settings = make_settings(ollama_base_url=fake_ollama.base_url)

    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/v1/agent/query",
            json={
                "query": "Cortex XDR: Agent disconnected",
                "conversation_id": "conv-123",
            },
        )

    assert response.status_code == 200
    assert response.json()["conversation_id"] == "conv-123"


def test_unsupported_technology_is_a_valid_response(make_settings, fake_ollama):
    settings = make_settings(ollama_base_url=fake_ollama.base_url)

    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/v1/agent/query", json={"query": "FortiGate no deja pasar tráfico"}
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "unsupported"
    assert payload["technology"] == "fortinet_fortigate"
    assert payload["report"] is None


def test_llm_unavailable_returns_503(make_settings):
    settings = make_settings(
        ollama_base_url="http://127.0.0.1:1",
        ollama_timeout_seconds=1,
    )

    with TestClient(create_app(settings)) as client:
        response = client.post("/api/v1/agent/query", json={"query": "Cortex XDR no reporta"})

    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail["message"] == "El servicio de LLM no está disponible."
    assert detail["error_type"] == "llm_unavailable"
    transaction = detail["transactions"][0]
    assert transaction["module"] == "ollama"
    assert transaction["operation"] == "chat"
    assert transaction["destination_host"] == "127.0.0.1"
    assert transaction["destination_port"] == 1
    assert transaction["destination_ips"] == ["127.0.0.1"]
    assert "ConnectError" in transaction["error"]


def test_empty_llm_message_returns_transaction_details(make_settings, fake_ollama):
    fake_ollama.queue_chat("")
    settings = make_settings(ollama_base_url=fake_ollama.base_url)

    with TestClient(create_app(settings)) as client:
        response = client.post("/api/v1/agent/query", json={"query": "Cortex XDR no reporta"})

    assert response.status_code == 502
    detail = response.json()["detail"]
    assert detail["message"] == "El servicio de LLM devolvió una respuesta inválida."
    assert detail["error_type"] == "llm_response_invalid"
    transaction = detail["transactions"][0]
    assert transaction["module"] == "ollama"
    assert transaction["operation"] == "chat"
    assert transaction["destination_host"] == "127.0.0.1"
    assert transaction["destination_port"] == urlparse(fake_ollama.base_url).port
    assert transaction["destination_ips"] == ["127.0.0.1"]
    assert transaction["status_code"] == 200
    assert '"content": ""' in transaction["response_body"]


def test_invalid_model_output_fails_without_leaking_details(make_settings, fake_ollama):
    fake_ollama.queue_chat("no es json")
    fake_ollama.queue_chat("tampoco es json")
    settings = make_settings(ollama_base_url=fake_ollama.base_url)

    with TestClient(create_app(settings)) as client:
        response = client.post("/api/v1/agent/query", json={"query": "Cortex XDR no reporta"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "failed"
    assert payload["report"] is None
    assert "JSONDecodeError" not in response.text


def test_short_query_is_rejected(make_settings, fake_ollama):
    settings = make_settings(ollama_base_url=fake_ollama.base_url)

    with TestClient(create_app(settings)) as client:
        response = client.post("/api/v1/agent/query", json={"query": "ab"})

    assert response.status_code == 422


def test_invalid_conversation_id_is_rejected(make_settings, fake_ollama):
    settings = make_settings(ollama_base_url=fake_ollama.base_url)

    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/v1/agent/query",
            json={"query": "Cortex XDR no reporta", "conversation_id": "con espacios"},
        )

    assert response.status_code == 422


def test_openapi_documents_agent_endpoint(make_settings, fake_ollama):
    settings = make_settings(ollama_base_url=fake_ollama.base_url)

    with TestClient(create_app(settings)) as client:
        schema = client.get("/openapi.json").json()

    assert "/api/v1/agent/query" in schema["paths"]
    assert "503" in schema["paths"]["/api/v1/agent/query"]["post"]["responses"]


def test_query_uses_openrouter_provider(make_settings, fake_openrouter):
    fake_openrouter.queue_chat(_completed_report())
    settings = make_settings(
        llm_provider="openrouter",
        openrouter_base_url=fake_openrouter.base_url,
        openrouter_api_key="test-key",
        openrouter_model="openai/gpt-4o-mini",
    )

    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/v1/agent/query",
            json={"query": "Cortex XDR: Agent disconnected desde las 10:00"},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "completed"
    assert payload["meta"]["model"] == "openai/gpt-4o-mini"
    assert fake_openrouter.chat_requests[0]["model"] == "openai/gpt-4o-mini"
    assert fake_openrouter.authorization_headers[0] == "Bearer test-key"


def test_missing_openrouter_configuration_returns_503(make_settings):
    settings = make_settings(
        llm_provider="openrouter",
        openrouter_base_url="https://openrouter.ai/api/v1",
        openrouter_model="openai/gpt-4o-mini",
    )

    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/v1/agent/query",
            json={"query": "Cortex XDR no reporta"},
        )

    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail["error_type"] == "llm_configuration"
    assert "API key" in detail["message"]
