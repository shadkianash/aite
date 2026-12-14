"""Static console served by the backend."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import create_app


def test_ui_index_is_served_with_security_headers(make_settings):
    with TestClient(create_app(make_settings())) as client:
        response = client.get("/ui/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Consola de soporte" in response.text
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"


def test_root_redirects_to_ui(make_settings):
    with TestClient(create_app(make_settings())) as client:
        response = client.get("/", follow_redirects=False)
        followed = client.get("/")

    assert response.status_code == 307
    assert response.headers["location"] == "ui/"
    assert followed.status_code == 200
    assert "Consola de soporte" in followed.text


def test_ui_assets_are_served(make_settings):
    with TestClient(create_app(make_settings())) as client:
        css = client.get("/ui/styles.css")
        app_js = client.get("/ui/app.js")
        helper = client.get("/ui/lib/format.mjs")
        incidents = client.get("/ui/incidents.mjs")

    assert css.status_code == 200 and "text/css" in css.headers["content-type"]
    assert app_js.status_code == 200 and "javascript" in app_js.headers["content-type"]
    assert helper.status_code == 200 and "javascript" in helper.headers["content-type"]
    assert incidents.status_code == 200 and "javascript" in incidents.headers["content-type"]
    assert "createIncidentsController" in incidents.text


def test_missing_asset_returns_404(make_settings):
    with TestClient(create_app(make_settings())) as client:
        response = client.get("/ui/no-existe.js")

    assert response.status_code == 404


def test_path_traversal_is_blocked(make_settings):
    with TestClient(create_app(make_settings())) as client:
        encoded = client.get("/ui/%2e%2e/backend/main.py")
        plain = client.get("/ui/../backend/main.py")

    assert encoded.status_code == 404
    assert plain.status_code == 404


def test_ui_can_be_disabled(make_settings):
    with TestClient(create_app(make_settings(serve_ui=False))) as client:
        index = client.get("/ui/")
        root = client.get("/")

    assert index.status_code == 404
    assert root.status_code == 404


def test_api_docs_are_not_affected_by_csp(make_settings):
    with TestClient(create_app(make_settings())) as client:
        schema = client.get("/openapi.json")

    assert schema.status_code == 200
    assert "content-security-policy" not in schema.headers
    assert "/api/v1/agent/query" in schema.json()["paths"]


def test_element_ids_referenced_by_app_exist_in_markup():
    """Guard against JS wiring drifting from the HTML shell."""
    root = Path(__file__).resolve().parents[1]
    app_js = (root / "frontend" / "app.js").read_text(encoding="utf-8")
    html = (root / "frontend" / "index.html").read_text(encoding="utf-8")

    ids = set(re.findall(r'\$\("([a-z0-9-]+)"\)', app_js))
    assert ids
    missing = sorted(element_id for element_id in ids if f'id="{element_id}"' not in html)
    assert not missing, f"app.js references missing element ids: {missing}"
