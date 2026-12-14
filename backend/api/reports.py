"""Report download endpoint."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.db import get_session
from backend.models.event import IncidentAnalysis
from backend.models.incident import Incident
from backend.reports.generator import render_markdown

router = APIRouter(prefix="/api/v1/incidents", tags=["reports"])


@router.get(
    "/{incident_id}/report",
    summary="Descargar informe técnico",
    response_class=Response,
    responses={200: {"content": {"text/markdown": {}}}},
)
async def download_report(
    incident_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> Response:
    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Incidente no encontrado."
        )
    snapshot = await session.scalar(
        select(IncidentAnalysis)
        .where(IncidentAnalysis.incident_id == incident.id)
        .order_by(IncidentAnalysis.created_at.desc())
        .limit(1)
    )
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="El incidente no tiene análisis; ejecutá /analyze primero.",
        )
    markdown = render_markdown(snapshot.payload)
    return Response(
        content=markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="informe-{incident.id}.md"'},
    )
