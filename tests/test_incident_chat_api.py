"""Persistent incident chat and original-file navigation against PostgreSQL."""

from __future__ import annotations

import asyncio
import io
import json
import os
import uuid
import zipfile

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

SYNTHETIC_LOG = """2024-05-01T10:00:00Z INFO component=agent Cortex XDR agent started
2024-05-01T10:00:05Z ERROR component=agent Cortex XDR agent disconnected event_id=EV-1
2024-05-01T10:00:06Z WARNING component=upload Cortex XDR upload queue delayed
"""


def _cleanup(incident_id: str, client_name: str) -> None:
    async def run() -> None:
        database = Database(TEST_DATABASE_URL)
        try:
            async with database.session() as session:
                for table in (
                    "incident_chat_messages",
                    "incident_analyses",
                    "incident_events",
                    "incident_files",
                ):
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


def _settings(make_settings, tmp_path, fake_ollama):
    return make_settings(
        database_url=TEST_DATABASE_URL,
        qdrant_url="http://127.0.0.1:9",
        storage_root=tmp_path,
        ollama_base_url=fake_ollama.base_url,
    )


def test_chat_receives_all_events_and_file_content_highlights_line(
    make_settings, tmp_path, fake_ollama
):
    client_name = f"cliente-{uuid.uuid4()}"
    app = create_app(_settings(make_settings, tmp_path, fake_ollama))
    incident_id = None
    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/v1/incidents",
                json={"client_name": client_name, "title": "Cortex XDR disconnected"},
            )
            incident_id = created.json()["id"]
            upload = client.post(
                f"/api/v1/incidents/{incident_id}/upload",
                files=[("files", ("agent.log", SYNTHETIC_LOG.encode(), "text/plain"))],
            )
            assert upload.status_code == 201, upload.text

            analyzed = client.post(
                f"/api/v1/incidents/{incident_id}/analyze", json={"include_agent": False}
            )
            assert analyzed.status_code == 200, analyzed.text
            evidence = analyzed.json()["evidence"][0]
            assert evidence["file_id"]

            fake_ollama.queue_chat("El agente se desconectó; revisá el evento EV-1.")
            chat = client.post(
                f"/api/v1/incidents/{incident_id}/chat",
                json={"message": "¿Qué pasó con el agente?"},
            )
            assert chat.status_code == 200, chat.text
            payload = chat.json()
            assert payload["meta"]["events_total"] == 3
            assert payload["meta"]["events_included"] == 3
            assert payload["meta"]["context_truncated"] is False
            assert len(payload["messages"]) == 2
            assert [item["role"] for item in payload["messages"]] == ["user", "assistant"]
            prompt = fake_ollama.chat_requests[-1]["messages"][-1]["content"]
            assert "RESUMEN GLOBAL" in prompt
            assert "agent.log:2" in prompt
            assert "agent.log:3" in prompt
            assert "upload queue delayed" in prompt

            history = client.get(f"/api/v1/incidents/{incident_id}/chat")
            assert history.status_code == 200
            assert [item["role"] for item in history.json()["items"]] == ["user", "assistant"]

            content = client.get(
                f"/api/v1/incidents/{incident_id}/files/{evidence['file_id']}/content",
                params={"source": evidence["source"], "line": evidence["line"], "radius": 10},
            )
            assert content.status_code == 200, content.text
            lines = content.json()["lines"]
            highlighted = [item for item in lines if item["highlighted"]]
            assert len(highlighted) == 1
            assert "disconnected" in highlighted[0]["text"]
            assert highlighted[0]["number"] == 2

            bad_source = client.get(
                f"/api/v1/incidents/{incident_id}/files/{evidence['file_id']}/content",
                params={"source": "otro.log", "line": 1},
            )
            assert bad_source.status_code == 404

            cleared = client.delete(f"/api/v1/incidents/{incident_id}/chat")
            assert cleared.status_code == 204
            assert client.get(f"/api/v1/incidents/{incident_id}/chat").json()["items"] == []
    finally:
        if incident_id:
            _cleanup(incident_id, client_name)


def test_zip_member_content_is_read_safely(make_settings, tmp_path, fake_ollama):
    client_name = f"cliente-{uuid.uuid4()}"
    app = create_app(_settings(make_settings, tmp_path, fake_ollama))
    incident_id = None
    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/v1/incidents",
                json={"client_name": client_name, "title": "Cortex XDR ZIP"},
            )
            incident_id = created.json()["id"]
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as archive:
                archive.writestr("inner/agent.log", SYNTHETIC_LOG)
            upload = client.post(
                f"/api/v1/incidents/{incident_id}/upload",
                files=[("files", ("bundle.zip", buffer.getvalue(), "application/zip"))],
            )
            assert upload.status_code == 201, upload.text

            analyzed = client.post(
                f"/api/v1/incidents/{incident_id}/analyze", json={"include_agent": False}
            )
            evidence = analyzed.json()["evidence"][0]
            assert evidence["source"] == "bundle.zip!inner/agent.log"
            content = client.get(
                f"/api/v1/incidents/{incident_id}/files/{evidence['file_id']}/content",
                params={"source": evidence["source"], "line": evidence["line"], "radius": 10},
            )
            assert content.status_code == 200, content.text
            highlighted = [item for item in content.json()["lines"] if item["highlighted"]]
            assert len(highlighted) == 1
            assert "disconnected" in highlighted[0]["text"]
    finally:
        if incident_id:
            _cleanup(incident_id, client_name)


def test_chat_reuses_the_specialist_that_produced_the_analysis(
    make_settings, tmp_path, fake_ollama
):
    client_name = f"cliente-{uuid.uuid4()}"
    app = create_app(_settings(make_settings, tmp_path, fake_ollama))
    incident_id = None
    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/v1/incidents",
                json={"client_name": client_name, "title": "Cortex XDR specialist chat"},
            )
            incident_id = created.json()["id"]
            upload = client.post(
                f"/api/v1/incidents/{incident_id}/upload",
                files=[("files", ("agent.log", SYNTHETIC_LOG.encode(), "text/plain"))],
            )
            assert upload.status_code == 201, upload.text

            report = make_report(
                evidence=[
                    {
                        "message": "Cortex XDR agent disconnected",
                        "file": "agent.log",
                        "line": 2,
                    }
                ],
                additional_information_needed=[],
            )
            fake_ollama.queue_chat(json.dumps(report.model_dump(mode="json")))
            analyzed = client.post(
                f"/api/v1/incidents/{incident_id}/analyze", json={"include_agent": True}
            )
            assert analyzed.status_code == 200, analyzed.text
            assert analyzed.json()["diagnosis"]["specialist"] == "cortex_xdr"

            fake_ollama.queue_chat("La evidencia está en agent.log:2.")
            chat = client.post(
                f"/api/v1/incidents/{incident_id}/chat",
                json={"message": "¿Qué pasó?"},
            )
            assert chat.status_code == 200, chat.text
            assert chat.json()["meta"]["specialist"] == "cortex_xdr"
    finally:
        if incident_id:
            _cleanup(incident_id, client_name)
