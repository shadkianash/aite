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
    assert len(payload["groups"]) == 9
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
