"""Incident ingestion, analysis and report against real PostgreSQL."""

from __future__ import annotations

import asyncio
import io
import os
import uuid
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.core.db import Database
from backend.main import create_app

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
TEST_QDRANT_URL = os.environ.get("TEST_QDRANT_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL must be set"),
]

SYNTHETIC_LOG = """2024-05-01T10:00:00Z INFO component=agent Cortex XDR agent started
2024-05-01T10:00:05Z ERROR component=agent Cortex XDR agent disconnected event_id=EV-1
2024-05-01T10:00:06Z WARNING component=upload Cortex XDR upload queue delayed
"""


def _cleanup(incident_id: str, client_name: str) -> None:
    async def run() -> None:
        database = Database(TEST_DATABASE_URL)
        try:
            async with database.session() as session:
                for table in ("incident_analyses", "incident_events", "incident_files"):
                    await session.execute(
                        text(f"DELETE FROM {table} WHERE incident_id = :id"),
                        {"id": incident_id},
                    )
                await session.execute(
                    text("DELETE FROM incidents WHERE id = :id"), {"id": incident_id}
                )
                await session.execute(
                    text("DELETE FROM clients WHERE name = :name"), {"name": client_name}
                )
                await session.commit()
        finally:
            await database.close()

    asyncio.run(run())


def test_incident_lifecycle(make_settings, tmp_path):
    settings = make_settings(
        database_url=TEST_DATABASE_URL,
        qdrant_url=TEST_QDRANT_URL or "http://127.0.0.1:9",
        storage_root=tmp_path,
    )
    client_name = f"cliente-{uuid.uuid4()}"
    app = create_app(settings)
    incident_id = None
    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/v1/incidents",
                json={"client_name": client_name, "title": "Cortex XDR agent disconnected"},
            )
            assert created.status_code == 201, created.text
            incident_id = created.json()["id"]

            upload = client.post(
                f"/api/v1/incidents/{incident_id}/upload",
                files=[("files", ("agent.log", SYNTHETIC_LOG.encode(), "text/plain"))],
            )
            assert upload.status_code == 201, upload.text
            payload = upload.json()
            assert payload["total_events"] == 3
            assert payload["files"][0]["file"]["detected_format"] == "log"
            assert payload["files"][0]["file"]["technology"] == "cortex_xdr"

            detail = client.get(f"/api/v1/incidents/{incident_id}").json()
            assert detail["files_count"] == 1
            assert detail["events_count"] == 3

            events = client.get(f"/api/v1/incidents/{incident_id}/events").json()
            assert len(events["items"]) == 3
            errors = client.get(
                f"/api/v1/incidents/{incident_id}/events", params={"severity": "error"}
            ).json()
            assert len(errors["items"]) == 1
            assert errors["items"][0]["event_id"] == "EV-1"

            analyzed = client.post(
                f"/api/v1/incidents/{incident_id}/analyze", json={"include_agent": False}
            )
            assert analyzed.status_code == 200, analyzed.text
            analysis = analyzed.json()
            assert analysis["summary"]["events"] == 3
            assert analysis["evidence"][0]["source"] == "agent.log"
            assert analysis["evidence"][0]["line"] == 2

            snapshot = client.get(f"/api/v1/incidents/{incident_id}/analysis")
            assert snapshot.status_code == 200
            assert snapshot.json()["payload"]["summary"]["events"] == 3

            report = client.get(f"/api/v1/incidents/{incident_id}/report")
            assert report.status_code == 200
            assert report.headers["content-type"].startswith("text/markdown")
            assert "## 10." in report.text
            assert "agent.log:2" in report.text

            rejected = client.post(
                f"/api/v1/incidents/{incident_id}/upload",
                files=[("files", ("payload.exe", b"MZ", "application/octet-stream"))],
            )
            assert rejected.status_code == 415

            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as archive:
                archive.writestr("../evil.log", "2024-05-01T10:00:00Z INFO x")
            malicious = client.post(
                f"/api/v1/incidents/{incident_id}/upload",
                files=[("files", ("bundle.zip", buffer.getvalue(), "application/zip"))],
            )
            assert malicious.status_code == 422
            assert not list((tmp_path / "uploads").rglob("evil.log"))

            missing = client.post(
                f"/api/v1/incidents/{uuid.uuid4()}/upload",
                files=[("files", ("agent.log", b"x", "text/plain"))],
            )
            assert missing.status_code == 404
    finally:
        if incident_id:
            _cleanup(incident_id, client_name)


def test_list_incidents_filters_by_client(make_settings, tmp_path):
    settings = make_settings(
        database_url=TEST_DATABASE_URL,
        qdrant_url=TEST_QDRANT_URL or "http://127.0.0.1:9",
        storage_root=tmp_path,
    )
    client_name = f"cliente-{uuid.uuid4()}"
    app = create_app(settings)
    incident_id = None
    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/v1/incidents",
                json={"client_name": client_name, "title": "Incidente de prueba"},
            )
            incident_id = created.json()["id"]
            listing = client.get("/api/v1/incidents", params={"client_name": client_name}).json()
            assert listing["total"] == 1
            assert listing["items"][0]["id"] == incident_id
    finally:
        if incident_id:
            _cleanup(incident_id, client_name)
