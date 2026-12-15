"""Incident context tool against a real PostgreSQL database."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import delete

from backend.agents.specialists.cortex_xdr.tools import IncidentContextTool
from backend.core.db import Database
from backend.models.client import Client
from backend.models.incident import Incident, IncidentFile

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL must be set"),
]


async def test_incident_context_returns_metadata_scoped_by_client():
    database = Database(TEST_DATABASE_URL)
    client_id = uuid.uuid4()
    incident_id = uuid.uuid4()
    file_id = uuid.uuid4()

    async with database.session() as session:
        session.add(Client(id=client_id, name=f"itest-{client_id.hex[:8]}"))
        session.add(
            Incident(
                id=incident_id,
                client_id=client_id,
                title="Cortex XDR agent disconnected",
            )
        )
        session.add(
            IncidentFile(
                id=file_id,
                incident_id=incident_id,
                original_filename="agent.log",
                stored_path="/app/storage/uploads/agent.log",
                size_bytes=1234,
                sha256="a" * 64,
                content_type="text/plain",
            )
        )
        await session.commit()

    tool = IncidentContextTool(database)
    try:
        found = await tool.run(incident_id=str(incident_id), client_id=str(client_id))
        assert found["found"] is True
        assert found["incident"]["title"] == "Cortex XDR agent disconnected"
        assert found["files"][0]["filename"] == "agent.log"
        assert "stored_path" not in found["files"][0]

        other_client = await tool.run(incident_id=str(incident_id), client_id=str(uuid.uuid4()))
        assert other_client == {"found": False, "reason": "not_found"}

        missing = await tool.run(incident_id=str(uuid.uuid4()))
        assert missing == {"found": False, "reason": "not_found"}

        invalid = await tool.run(incident_id="no-es-uuid")
        assert invalid == {"found": False, "reason": "invalid_incident_id"}
    finally:
        async with database.session() as session:
            await session.execute(delete(Incident).where(Incident.id == incident_id))
            await session.execute(delete(Client).where(Client.id == client_id))
            await session.commit()
        await database.close()
