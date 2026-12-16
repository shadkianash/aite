"""DEBUG HTTP tracing: destinations, client IPs, payloads and redaction."""

from __future__ import annotations

import logging

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.core.http_logging import build_http_event_hooks, format_body, format_query
from backend.core.middleware import RequestContextMiddleware, RequestDebugLoggingMiddleware


def _record(caplog: pytest.LogCaptureFixture, message: str) -> logging.LogRecord:
    matches = [record for record in caplog.records if record.message == message]
    assert matches, f"missing log record: {message}"
    return matches[-1]


def test_format_body_redacts_nested_secrets() -> None:
    payload, truncated = format_body(
        b'{"password":"p","nested":{"api_key":"k"},"query":"hola"}',
        "application/json",
        max_chars=1000,
    )

    assert truncated is False
    assert payload is not None
    assert "hola" in payload
    assert '"password": "<redacted>"' in payload
    assert '"api_key": "<redacted>"' in payload


def test_format_body_truncates_and_summarizes_binary() -> None:
    payload, truncated = format_body(b"x" * 50, "text/plain", max_chars=10)
    assert truncated is True
    assert payload is not None
    assert "truncated 40 chars" in payload

    binary, binary_truncated = format_body(b"\x00" * 10, "application/octet-stream", max_chars=1)
    assert binary_truncated is False
    assert binary == "<binary payload: 10 bytes>"


def test_format_body_redacts_credentials_embedded_in_text() -> None:
    payload, _ = format_body(
        b"Authorization: Bearer abc.def-123\npassword=hunter2",
        "text/plain",
        max_chars=1000,
    )

    assert payload is not None
    assert "Bearer <redacted>" in payload
    assert "password: <redacted>" in payload
    assert "hunter2" not in payload
    assert "abc.def-123" not in payload


def test_format_body_redacts_api_key_lists() -> None:
    payload, _ = format_body(
        b'{"openai": {"api_keys": ["sk-secret"]}}',
        "application/json",
        max_chars=1000,
    )

    assert payload is not None
    assert "sk-secret" not in payload
    assert "<redacted>" in payload


def test_format_query_redacts_sensitive_keys() -> None:
    assert format_query("q=hola&token=secret&api_key=key") == {
        "q": "hola",
        "token": "<redacted>",
        "api_key": "<redacted>",
    }


async def test_outbound_hooks_log_destination_payload_and_response(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="backend.http")

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer header-secret"
        return httpx.Response(
            200,
            json={"message": {"content": "respuesta"}, "api_key": "response-secret"},
        )

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        event_hooks=build_http_event_hooks("ollama", max_payload_chars=10000),
    )
    try:
        response = await client.post(
            "http://127.0.0.1:11434/api/chat?token=query-secret",
            json={
                "model": "test",
                "messages": [{"role": "user", "content": "hola"}],
                "api_key": "request-secret",
            },
            headers={
                "Authorization": "Bearer header-secret",
                "X-API-Key": "header-key",
            },
        )
    finally:
        await client.aclose()

    assert response.status_code == 200
    request_log = _record(caplog, "Outbound HTTP request")
    assert request_log.component == "ollama"
    assert request_log.destination_ips == ["127.0.0.1"]
    assert request_log.destination_port == 11434
    assert request_log.query["token"] == "<redacted>"
    assert request_log.headers["authorization"] == "<redacted>"
    assert request_log.headers["x-api-key"] == "<redacted>"
    assert "hola" in request_log.payload
    assert "request-secret" not in request_log.payload
    assert "header-secret" not in str(request_log.headers)

    response_log = _record(caplog, "Outbound HTTP response")
    assert response_log.component == "ollama"
    assert response_log.status_code == 200
    assert response_log.destination_ips == ["127.0.0.1"]
    assert "respuesta" in response_log.payload
    assert "response-secret" not in response_log.payload


def test_inbound_middleware_logs_client_ip_and_redacted_body(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="backend.http")
    app = FastAPI()

    @app.post("/echo")
    async def echo(request: Request) -> dict[str, str]:
        return {"received": (await request.body()).decode()}

    app.add_middleware(RequestDebugLoggingMiddleware, max_payload_chars=1000)
    app.add_middleware(RequestContextMiddleware)

    with TestClient(app) as client:
        response = client.post(
            "/echo?token=query-secret",
            json={"password": "body-secret", "query": "hola"},
            headers={
                "Authorization": "Bearer header-secret",
                "X-Forwarded-For": "203.0.113.9",
            },
        )

    assert response.status_code == 200
    assert "hola" in response.json()["received"]
    request_log = _record(caplog, "Inbound HTTP request")
    assert request_log.method == "POST"
    assert request_log.path == "/echo"
    assert request_log.request_id != "-"
    assert request_log.client_ip
    assert request_log.forwarded_for == "203.0.113.9"
    assert request_log.query["token"] == "<redacted>"
    assert request_log.headers["authorization"] == "<redacted>"
    assert "hola" in request_log.payload
    assert "body-secret" not in request_log.payload
    assert "query-secret" not in str(request_log.query)
    assert request_log.status_code == 200
    assert request_log.error is None
