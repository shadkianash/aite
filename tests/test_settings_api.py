"""HTTP contract of the configuration API."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.core.settings_service import InMemorySettingsStore, SettingsService
from backend.main import create_app


def _app_with_store(make_settings):
    settings = make_settings()
    app = create_app(settings)
    return app, SettingsService(settings, InMemorySettingsStore())


def test_get_settings_returns_groups_without_secrets(make_settings):
    app, service = _app_with_store(make_settings)
    with TestClient(app) as client:
        app.state.settings_service = service
        response = client.get("/api/v1/settings")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload["groups"]) == 13
    assert payload["overrides"] == []
    items = {item["key"]: item for group in payload["groups"] for item in group["items"]}
    assert items["postgres_password"]["secret"] is True
    assert items["postgres_password"]["value"] is None
    assert "test-password" not in response.text
    assert items["ollama_chat_model"]["editable"] is True


def test_patch_updates_value_and_returns_snapshot(make_settings):
    app, service = _app_with_store(make_settings)
    with TestClient(app) as client:
        app.state.settings_service = service
        response = client.patch("/api/v1/settings", json={"values": {"ollama_temperature": 0.3}})

    assert response.status_code == 200
    payload = response.json()
    assert payload["applied"] == ["ollama_temperature"]
    items = {
        item["key"]: item for group in payload["snapshot"]["groups"] for item in group["items"]
    }
    assert items["ollama_temperature"]["value"] == 0.3
    assert items["ollama_temperature"]["source"] == "override"


def test_patch_rejects_unknown_and_readonly_keys(make_settings):
    app, service = _app_with_store(make_settings)
    with TestClient(app) as client:
        app.state.settings_service = service
        unknown = client.patch("/api/v1/settings", json={"values": {"nope": 1}})
        readonly = client.patch("/api/v1/settings", json={"values": {"postgres_host": "elsewhere"}})

    assert unknown.status_code == 400
    assert "desconocidas" in unknown.json()["detail"]
    assert readonly.status_code == 400
    assert "no editables" in readonly.json()["detail"]


def test_patch_validates_ranges(make_settings):
    app, service = _app_with_store(make_settings)
    with TestClient(app) as client:
        app.state.settings_service = service
        response = client.patch("/api/v1/settings", json={"values": {"ollama_num_ctx": 10}})

    assert response.status_code == 400
    assert "mínimo" in response.json()["detail"]


def test_patch_requires_values(make_settings):
    app, service = _app_with_store(make_settings)
    with TestClient(app) as client:
        app.state.settings_service = service
        response = client.patch("/api/v1/settings", json={"values": {}})

    assert response.status_code == 422


def test_delete_resets_override_and_unknown_key_returns_404(make_settings):
    app, service = _app_with_store(make_settings)
    with TestClient(app) as client:
        app.state.settings_service = service
        client.patch("/api/v1/settings", json={"values": {"agent_max_history_turns": 4}})
        reset = client.delete("/api/v1/settings/agent_max_history_turns")
        missing = client.delete("/api/v1/settings/not_a_key")

    assert reset.status_code == 200
    assert reset.json()["snapshot"]["overrides"] == []
    assert missing.status_code == 404


def test_ollama_connection_returns_available_models(make_settings, fake_ollama):
    app, _ = _app_with_store(make_settings)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/settings/ollama/test", json={"base_url": fake_ollama.base_url}
        )
        settings = client.get("/api/v1/settings").json()

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["base_url"] == fake_ollama.base_url
    assert [model["name"] for model in payload["models"]] == [
        "gpt-oss:120b-cloud",
        "nomic-embed-text",
    ]
    assert payload["models"][0]["size_bytes"] == 42
    assert payload["latency_ms"] >= 0
    assert settings["overrides"] == []


def test_ollama_connection_uses_configured_url_when_body_is_empty(make_settings, fake_ollama):
    app, _ = _app_with_store(lambda: make_settings(ollama_base_url=fake_ollama.base_url))
    with TestClient(app) as client:
        response = client.post("/api/v1/settings/ollama/test")

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert len(response.json()["models"]) == 2


def test_ollama_connection_reports_unreachable_host(make_settings):
    app, _ = _app_with_store(make_settings)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/settings/ollama/test", json={"base_url": "http://127.0.0.1:1"}
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is False
    assert payload["models"] == []
    assert "No se pudo conectar" in payload["detail"]


def test_ollama_connection_rejects_invalid_urls(make_settings):
    app, _ = _app_with_store(make_settings)
    with TestClient(app) as client:
        ftp = client.post(
            "/api/v1/settings/ollama/test", json={"base_url": "ftp://localhost:11434"}
        )
        credentials = client.post(
            "/api/v1/settings/ollama/test",
            json={"base_url": "http://user:secret@localhost:11434"},
        )
        query = client.post(
            "/api/v1/settings/ollama/test",
            json={"base_url": "http://localhost:11434?x=1"},
        )
        empty = client.post("/api/v1/settings/ollama/test", json={"base_url": ""})
        malformed = client.post("/api/v1/settings/ollama/test", json={"base_url": "http://[::1"})

    assert ftp.status_code == 422
    assert credentials.status_code == 422
    assert query.status_code == 422
    assert empty.status_code == 422
    assert malformed.status_code == 422
    assert "credenciales" in credentials.json()["detail"]


def test_openrouter_connection_lists_models_and_checks_selected_model(
    make_settings, fake_openrouter
):
    app, _ = _app_with_store(
        lambda: make_settings(
            openrouter_base_url=fake_openrouter.base_url,
            openrouter_api_key="test-key",
            openrouter_model="openai/gpt-4o-mini",
        )
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/settings/openrouter/test",
            json={"model": "openai/gpt-4o-mini"},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["model_available"] is True
    assert [model["name"] for model in payload["models"]] == [
        "anthropic/claude-3.5-sonnet",
        "openai/gpt-4o-mini",
    ]
    assert fake_openrouter.authorization_headers == ["Bearer test-key"]


def test_openrouter_connection_accepts_typed_key_without_persisting_it(
    make_settings, fake_openrouter
):
    app, _ = _app_with_store(lambda: make_settings())
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/settings/openrouter/test",
            json={
                "base_url": fake_openrouter.base_url,
                "api_key": "test-key",
                "model": "openai/gpt-4o-mini",
            },
        )
        settings = client.get("/api/v1/settings").json()

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert settings["overrides"] == []


def test_openrouter_connection_requires_key(make_settings):
    app, _ = _app_with_store(make_settings)
    with TestClient(app) as client:
        response = client.post("/api/v1/settings/openrouter/test")

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is False
    assert "API key" in payload["detail"]


def test_openrouter_connection_rejects_invalid_url(make_settings):
    app, _ = _app_with_store(make_settings)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/settings/openrouter/test",
            json={"base_url": "ftp://example.com"},
        )

    assert response.status_code == 422
