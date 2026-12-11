"""HTTP contract of the health endpoints."""

from __future__ import annotations

from tests.support import StubProbe, app_client


def _probes(*, ollama_failing: bool = False, postgres_failing: bool = False):
    return [
        StubProbe("postgres", error=ConnectionError("db down") if postgres_failing else None),
        StubProbe("qdrant"),
        StubProbe(
            "ollama",
            critical=False,
            error=ConnectionError("ollama down") if ollama_failing else None,
        ),
    ]


def test_readiness_reports_ok(make_settings):
    with app_client(make_settings(), _probes()) as client:
        response = client.get("/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "Technical Support AI Agent"
    assert payload["version"] == "0.1.0"
    assert payload["environment"] == "development"
    assert payload["uptime_seconds"] >= 0
    assert [c["name"] for c in payload["components"]] == ["postgres", "qdrant", "ollama"]
    assert all(c["status"] == "ok" for c in payload["components"])
    assert payload["checked_at"]


def test_readiness_returns_503_when_critical_dependency_fails(make_settings):
    with app_client(make_settings(), _probes(postgres_failing=True)) as client:
        response = client.get("/health")

    assert response.status_code == 503
    payload = response.json()
    assert payload["status"] == "unavailable"
    postgres = next(c for c in payload["components"] if c["name"] == "postgres")
    assert postgres["critical"] is True
    assert postgres["status"] == "unavailable"
    assert "db down" in postgres["detail"]


def test_readiness_stays_200_and_degrades_when_ollama_fails(make_settings):
    with app_client(make_settings(), _probes(ollama_failing=True)) as client:
        response = client.get("/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "degraded"
    ollama = next(c for c in payload["components"] if c["name"] == "ollama")
    assert ollama["critical"] is False
    assert ollama["status"] == "unavailable"


def test_liveness_does_not_depend_on_components(make_settings):
    failing = [
        StubProbe("postgres", error=RuntimeError("down")),
        StubProbe("qdrant", error=RuntimeError("down")),
    ]
    with app_client(make_settings(), failing) as client:
        response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json()["status"] == "alive"


def test_request_id_is_generated_and_returned(make_settings):
    with app_client(make_settings(), _probes()) as client:
        response = client.get("/health")

    request_id = response.headers.get("X-Request-ID")
    assert request_id
    assert len(request_id) == 32


def test_client_request_id_is_propagated_and_sanitized(make_settings):
    with app_client(make_settings(), _probes()) as client:
        response = client.get("/health", headers={"X-Request-ID": "abc123\ninjected value"})

    assert response.headers["X-Request-ID"] == "abc123injectedvalue"


def test_openapi_documents_health_endpoints(make_settings):
    with app_client(make_settings(), _probes()) as client:
        schema = client.get("/openapi.json").json()

    assert "/health" in schema["paths"]
    assert "/health/live" in schema["paths"]
    assert "503" in schema["paths"]["/health"]["get"]["responses"]


def test_real_clients_report_unavailable_when_services_are_down(make_settings):
    """Exercises the real probe stack: every connection is refused on port 1."""
    from fastapi.testclient import TestClient

    from backend.main import create_app

    settings = make_settings(
        database_url="postgresql+psycopg://tsa:secret@127.0.0.1:1/technical_support",
        qdrant_url="http://127.0.0.1:1",
        ollama_base_url="http://127.0.0.1:1",
        health_check_timeout_seconds=2,
    )
    with TestClient(create_app(settings)) as client:
        response = client.get("/health")

    assert response.status_code == 503
    payload = response.json()
    assert payload["status"] == "unavailable"
    assert {c["name"] for c in payload["components"]} == {"postgres", "qdrant", "ollama"}
    assert all(c["status"] == "unavailable" for c in payload["components"])
