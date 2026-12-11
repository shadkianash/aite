"""End-to-end checks against a running PostgreSQL and Qdrant.

Enable with:
    TEST_DATABASE_URL=postgresql+psycopg://tsa:...@localhost:5432/technical_support \
    TEST_QDRANT_URL=http://localhost:6333 \
    pytest -m integration
"""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from backend.core.clients.ollama import OllamaClient
from backend.core.clients.qdrant import QdrantVectorStore
from backend.core.db import Database
from backend.core.health import build_health_service
from backend.main import create_app

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
TEST_QDRANT_URL = os.environ.get("TEST_QDRANT_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (TEST_DATABASE_URL and TEST_QDRANT_URL),
        reason="TEST_DATABASE_URL and TEST_QDRANT_URL must be set",
    ),
]


async def test_postgres_ping_returns_server_version():
    database = Database(TEST_DATABASE_URL)
    try:
        version = await database.ping()
    finally:
        await database.close()

    assert "PostgreSQL" in version


async def test_qdrant_lists_collections():
    store = QdrantVectorStore(TEST_QDRANT_URL)
    try:
        collections = await store.list_collections()
    finally:
        await store.close()

    assert isinstance(collections, list)


async def test_health_report_with_real_dependencies(make_settings, fake_ollama):
    settings = make_settings(database_url=TEST_DATABASE_URL, qdrant_url=TEST_QDRANT_URL)
    database = Database(TEST_DATABASE_URL)
    qdrant = QdrantVectorStore(TEST_QDRANT_URL)
    ollama = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
    try:
        report = await build_health_service(
            settings, database=database, qdrant=qdrant, ollama=ollama
        ).check()
    finally:
        await ollama.close()
        await qdrant.close()
        await database.close()

    statuses = {component.name: component.status.value for component in report.components}
    assert statuses == {"postgres": "ok", "qdrant": "ok", "ollama": "ok"}
    assert report.status.value == "ok"


def test_application_readiness_with_real_dependencies(make_settings, fake_ollama):
    settings = make_settings(
        database_url=TEST_DATABASE_URL,
        qdrant_url=TEST_QDRANT_URL,
        ollama_base_url=fake_ollama.base_url,
    )
    with TestClient(create_app(settings)) as client:
        response = client.get("/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert {c["name"] for c in payload["components"]} == {"postgres", "qdrant", "ollama"}
