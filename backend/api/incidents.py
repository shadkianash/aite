"""Incident lifecycle endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.analysis.service import AnalysisOptions, build_analysis
from backend.core.db import get_session
from backend.models.client import Client
from backend.models.event import IncidentAnalysis, IncidentEvent
from backend.models.incident import Incident
from backend.schemas.incident import (
    AnalysisSnapshot,
    AnalyzeRequest,
    IncidentCreate,
    IncidentDetail,
    IncidentFileRead,
    IncidentList,
    IncidentRead,
)

router = APIRouter(prefix="/api/v1/incidents", tags=["incidents"])


def _read(incident: Incident, client_name: str) -> IncidentRead:
    return IncidentRead(
        id=incident.id,
        client_name=client_name,
        title=incident.title,
        status=incident.status,
        created_at=incident.created_at,
        updated_at=incident.updated_at,
        files_count=len(incident.files),
        events_count=sum(file.event_count for file in incident.files),
    )


async def _load(session: AsyncSession, incident_id: uuid.UUID) -> tuple[Incident, str]:
    row = (
        await session.execute(
            select(Incident, Client.name)
            .join(Client, Client.id == Incident.client_id)
            .where(Incident.id == incident_id)
            .options(selectinload(Incident.files))
        )
    ).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Incidente no encontrado."
        )
    return row[0], row[1]


@router.post(
    "",
    response_model=IncidentDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Crear incidente",
)
async def create_incident(
    payload: IncidentCreate, session: AsyncSession = Depends(get_session)
) -> IncidentDetail:
    client = await session.scalar(select(Client).where(Client.name == payload.client_name))
    if client is None:
        client = Client(name=payload.client_name)
        session.add(client)
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()
            client = await session.scalar(select(Client).where(Client.name == payload.client_name))
            if client is None:
                raise
    incident = Incident(client_id=client.id, title=payload.title)
    session.add(incident)
    await session.commit()
    incident, client_name = await _load(session, incident.id)
    return IncidentDetail(**_read(incident, client_name).model_dump(), files=[])


@router.get("", response_model=IncidentList, summary="Listar incidentes")
async def list_incidents(
    client_name: str | None = Query(default=None, max_length=200),
    incident_status: str | None = Query(default=None, alias="status", max_length=20),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> IncidentList:
    stmt = (
        select(Incident, Client.name)
        .join(Client, Client.id == Incident.client_id)
        .options(selectinload(Incident.files))
        .order_by(Incident.created_at.desc())
    )
    count_stmt = select(func.count()).select_from(Incident)
    if client_name:
        stmt = stmt.where(Client.name == client_name)
        count_stmt = count_stmt.join(Client, Client.id == Incident.client_id).where(
            Client.name == client_name
        )
    if incident_status:
        stmt = stmt.where(Incident.status == incident_status)
        count_stmt = count_stmt.where(Incident.status == incident_status)
    rows = (await session.execute(stmt.limit(limit).offset(offset))).all()
    total = await session.scalar(count_stmt)
    return IncidentList(
        items=[_read(incident, name) for incident, name in rows],
        total=int(total or 0),
    )


@router.get("/{incident_id}", response_model=IncidentDetail, summary="Obtener incidente")
async def get_incident(
    incident_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> IncidentDetail:
    incident, client_name = await _load(session, incident_id)
    return IncidentDetail(
        **_read(incident, client_name).model_dump(),
        files=[IncidentFileRead.model_validate(file) for file in incident.files],
    )


@router.post(
    "/{incident_id}/analyze",
    summary="Analizar incidente",
    description=(
        "Ejecuta extracción de eventos, cronología y correlación. Opcionalmente "
        "consulta documentación y ejecuta el especialista Cortex XDR."
    ),
)
async def analyze_incident(
    incident_id: uuid.UUID,
    payload: AnalyzeRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    incident, client_name = await _load(session, incident_id)
    outcome = await build_analysis(
        session,
        incident=incident,
        client_name=client_name,
        retriever=request.app.state.retriever,
        supervisor=request.app.state.supervisor,
        options=AnalysisOptions(include_agent=payload.include_agent, version=payload.version),
    )
    await session.commit()
    return outcome.payload


@router.get(
    "/{incident_id}/analysis",
    response_model=AnalysisSnapshot,
    summary="Último análisis del incidente",
)
async def get_analysis(
    incident_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> AnalysisSnapshot:
    incident, _ = await _load(session, incident_id)
    snapshot = await session.scalar(
        select(IncidentAnalysis)
        .where(IncidentAnalysis.incident_id == incident.id)
        .order_by(IncidentAnalysis.created_at.desc())
        .limit(1)
    )
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="El incidente no tiene análisis."
        )
    return AnalysisSnapshot(
        id=snapshot.id,
        incident_id=snapshot.incident_id,
        created_at=snapshot.created_at,
        payload=snapshot.payload,
    )


@router.get(
    "/{incident_id}/events",
    summary="Eventos normalizados",
    description="Devuelve eventos del incidente con filtros opcionales.",
)
async def list_events(
    incident_id: uuid.UUID,
    severity: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=200, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> dict:
    incident, _ = await _load(session, incident_id)
    stmt = (
        select(IncidentEvent)
        .where(IncidentEvent.incident_id == incident.id)
        .order_by(IncidentEvent.timestamp.asc().nulls_last(), IncidentEvent.line_number)
    )
    if severity:
        stmt = stmt.where(IncidentEvent.severity == severity)
    rows = (await session.scalars(stmt.limit(limit).offset(offset))).all()
    return {
        "items": [
            {
                "id": str(row.id),
                "source": row.source_name,
                "line": row.line_number,
                "timestamp": row.timestamp.isoformat() if row.timestamp else None,
                "original_timestamp": row.original_timestamp,
                "timestamp_ambiguous": row.timestamp_ambiguous,
                "component": row.component,
                "severity": row.severity,
                "severity_raw": row.severity_raw,
                "message": row.message,
                "event_id": row.event_id,
                "technology": row.technology,
                "format": row.format,
            }
            for row in rows
        ],
        "limit": limit,
        "offset": offset,
    }
