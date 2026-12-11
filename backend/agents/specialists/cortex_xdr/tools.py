"""Tools available to the Cortex XDR specialist.

Only tools backed by real data are registered. Log search, correlation and RAG
retrieval are added in later phases, when those data layers exist.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select

from backend.core.db import Database
from backend.models.incident import Incident, IncidentFile


class IncidentContextTool:
    name = "get_incident_context"
    description = (
        "Devuelve los metadatos del incidente y de sus archivos cargados "
        "(nombre, tamaño, hash y tipo). No devuelve el contenido de los logs."
    )

    def __init__(self, database: Database) -> None:
        self._database = database

    async def run(self, *, incident_id: str, client_id: str | None = None) -> dict[str, Any]:
        try:
            incident_uuid = uuid.UUID(incident_id)
        except ValueError:
            return {"found": False, "reason": "invalid_incident_id"}

        async with self._database.session() as session:
            incident = await session.get(Incident, incident_uuid)
            if incident is None:
                return {"found": False, "reason": "not_found"}
            if client_id is not None and str(incident.client_id) != str(client_id):
                # Same answer as a missing incident: never leak other tenants' data.
                return {"found": False, "reason": "not_found"}

            result = await session.execute(
                select(IncidentFile)
                .where(IncidentFile.incident_id == incident.id)
                .order_by(IncidentFile.created_at)
            )
            files = [
                {
                    "filename": item.original_filename,
                    "size_bytes": item.size_bytes,
                    "sha256_prefix": item.sha256[:12],
                    "content_type": item.content_type,
                    "uploaded_at": item.created_at.isoformat(),
                }
                for item in result.scalars()
            ]

        return {
            "found": True,
            "incident": {
                "id": str(incident.id),
                "title": incident.title,
                "status": incident.status,
                "created_at": incident.created_at.isoformat(),
            },
            "files": files,
        }
