"""Agent wizard and runtime routing against PostgreSQL."""

from __future__ import annotations

import asyncio
import json
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.core.db import Database
from backend.main import create_app
from tests.support import make_report

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL must be set"),
]


def _cleanup(key: str) -> None:
    async def run() -> None:
        database = Database(TEST_DATABASE_URL)
        try:
            async with database.session() as session:
                await session.execute(
                    text("DELETE FROM custom_agents WHERE key = :key"), {"key": key}
                )
                await session.commit()
        finally:
            await database.close()

    asyncio.run(run())


def test_create_list_route_and_delete_configurable_agent(make_settings, fake_ollama):
    key = f"custom_{uuid.uuid4().hex[:8]}"
    settings = make_settings(
        database_url=TEST_DATABASE_URL,
        qdrant_url="http://127.0.0.1:9",
        ollama_base_url=fake_ollama.base_url,
    )
    app = create_app(settings)
    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/v1/agents",
                json={
                    "key": key,
                    "label": "Trellix Endpoint Security",
                    "vendor": "Trellix",
                    "product": "Endpoint Security",
                    "aliases": ["trellix", "mcafee epo"],
                    "tools": ["get_incident_context", "search_documentation"],
                },
            )
            assert created.status_code == 201, created.text
            assert created.json()["key"] == key
            assert created.json()["tools"] == [
                "get_incident_context",
                "search_documentation",
            ]

            tools = client.get("/api/v1/agents/tools")
            assert tools.status_code == 200
            assert {item["name"] for item in tools.json()["items"]} == {
                "get_incident_context",
                "search_documentation",
                "search_web",
            }

            listing = client.get("/api/v1/agents")
            assert listing.status_code == 200
            keys = {item["key"] for item in listing.json()["items"]}
            assert {"cortex_xdr", "windows", "linux", "cybersecurity", "orchestrator"} <= keys
            assert key in keys

            report = make_report(
                evidence=[{"message": "Trellix service stopped", "file": "trellix.log", "line": 4}],
                additional_information_needed=[],
            )
            fake_ollama.queue_chat(json.dumps(report.model_dump(mode="json")))
            query = client.post(
                "/api/v1/agent/query",
                json={"query": "Trellix: el servicio de endpoint no inicia"},
            )
            assert query.status_code == 200, query.text
            assert query.json()["specialist"] == key
            assert query.json()["technology"] == key

            deleted = client.delete(f"/api/v1/agents/{key}")
            assert deleted.status_code == 204
            keys_after = {item["key"] for item in client.get("/api/v1/agents").json()["items"]}
            assert key not in keys_after
    finally:
        _cleanup(key)
