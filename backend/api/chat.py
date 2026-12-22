"""Persistent chat with the specialist that analyzed an incident."""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.agents.supervisor import SupervisorRequest
from backend.analysis.chat_context import build_chat_context
from backend.core.clients.llm import LLMConfigurationError, LLMResponseError, LLMUnavailableError
from backend.core.db import get_session
from backend.core.diagnostics import current_transactions, error_detail, transaction_scope
from backend.models.chat import IncidentChatMessage
from backend.models.client import Client
from backend.models.event import IncidentAnalysis, IncidentEvent
from backend.models.incident import Incident
from backend.schemas.incident import (
    IncidentChatHistory,
    IncidentChatMessageRead,
    IncidentChatMeta,
    IncidentChatRequest,
    IncidentChatResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/incidents", tags=["incident-chat"])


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


async def _analysis_specialist(
    session: AsyncSession, incident_id: uuid.UUID, available: set[str]
) -> str | None:
    snapshot = await session.scalar(
        select(IncidentAnalysis)
        .where(IncidentAnalysis.incident_id == incident_id)
        .order_by(IncidentAnalysis.created_at.desc())
        .limit(1)
    )
    if snapshot is None or not isinstance(snapshot.payload, dict):
        return None
    diagnosis = snapshot.payload.get("diagnosis")
    if not isinstance(diagnosis, dict):
        return None
    specialist = diagnosis.get("specialist")
    if isinstance(specialist, str) and specialist in available:
        return specialist
    specialists = diagnosis.get("specialists")
    if isinstance(specialists, list):
        for candidate in specialists:
            if isinstance(candidate, str) and candidate in available:
                return candidate
    return None


async def _messages(
    session: AsyncSession, incident_id: uuid.UUID, *, limit: int = 200
) -> list[IncidentChatMessage]:
    rows = (
        await session.scalars(
            select(IncidentChatMessage)
            .where(IncidentChatMessage.incident_id == incident_id)
            .order_by(IncidentChatMessage.sequence)
            .limit(limit)
        )
    ).all()
    return list(rows)


@router.get(
    "/{incident_id}/chat",
    response_model=IncidentChatHistory,
    summary="Historial de chat del incidente",
)
async def get_chat(
    incident_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> IncidentChatHistory:
    incident, _ = await _load(session, incident_id)
    return IncidentChatHistory(
        items=[
            IncidentChatMessageRead.model_validate(message)
            for message in await _messages(session, incident.id)
        ]
    )


@router.post(
    "/{incident_id}/chat",
    response_model=IncidentChatResponse,
    summary="Conversar con el especialista sobre todos los logs",
    description=(
        "Construye un contexto determinista con todos los eventos normalizados, "
        "el análisis previo y el historial, y consulta al especialista sin generar "
        "un diagnóstico JSON completo en cada turno."
    ),
)
async def post_chat(
    incident_id: uuid.UUID,
    payload: IncidentChatRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> IncidentChatResponse:
    incident, client_name = await _load(session, incident_id)
    settings = request.app.state.settings
    message = payload.message.strip()
    if not message:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="El mensaje no puede estar vacío.",
        )

    history_rows = (
        await session.scalars(
            select(IncidentChatMessage)
            .where(IncidentChatMessage.incident_id == incident.id)
            .order_by(IncidentChatMessage.sequence.desc())
            .limit(settings.agent_max_history_turns)
        )
    ).all()
    history = tuple({"role": row.role, "content": row.content} for row in reversed(history_rows))

    context = await build_chat_context(
        session,
        incident=incident,
        client_name=client_name,
        max_chars=settings.agent_max_context_chars,
    )
    technologies = {
        value
        for value in (
            await session.scalars(
                select(IncidentEvent.technology)
                .where(IncidentEvent.incident_id == incident.id)
                .distinct()
            )
        ).all()
        if value and value != "generic"
    }
    technology_hint = await _analysis_specialist(
        session, incident.id, set(request.app.state.specialists)
    )
    if technology_hint is None and len(technologies) == 1:
        technology_hint = technologies.pop()

    with transaction_scope():
        try:
            outcome = await request.app.state.supervisor.handle(
                SupervisorRequest(
                    query=message,
                    incident_id=str(incident.id),
                    client_id=str(incident.client_id),
                    attachments=tuple(file.original_filename for file in incident.files),
                    history=history,
                    context=context.text,
                    mode="chat",
                    technology_hint=technology_hint,
                )
            )
        except (LLMConfigurationError, LLMUnavailableError) as exc:
            transactions = current_transactions() or [exc.transaction]
            logger.warning(
                "Incident chat failed: LLM unavailable",
                extra={"transactions": transactions},
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=error_detail(
                    (
                        str(exc)
                        if isinstance(exc, LLMConfigurationError)
                        else "El servicio de LLM no está disponible."
                    ),
                    error_type=(
                        "llm_configuration"
                        if isinstance(exc, LLMConfigurationError)
                        else "llm_unavailable"
                    ),
                    transactions=transactions,
                ),
            ) from None
        except LLMResponseError as exc:
            transactions = current_transactions() or [exc.transaction]
            logger.warning(
                "Incident chat failed: invalid LLM response",
                extra={"transactions": transactions},
            )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=error_detail(
                    "El servicio de LLM devolvió una respuesta inválida.",
                    error_type="llm_response_invalid",
                    transactions=transactions,
                ),
            ) from None

    user_message = IncidentChatMessage(incident_id=incident.id, role="user", content=message)
    assistant_message = IncidentChatMessage(
        incident_id=incident.id,
        role="assistant",
        content=outcome.message.strip() or "El especialista no devolvió una respuesta.",
    )
    session.add_all([user_message, assistant_message])
    await session.commit()
    await session.refresh(user_message)
    await session.refresh(assistant_message)

    all_messages = await _messages(session, incident.id)
    return IncidentChatResponse(
        reply=assistant_message.content,
        messages=[IncidentChatMessageRead.model_validate(item) for item in all_messages],
        meta=IncidentChatMeta(
            model=outcome.model,
            latency_ms=outcome.latency_ms,
            specialist=outcome.specialist,
            classification_source=outcome.classification_source,
            events_total=context.events_total,
            events_included=context.events_included,
            context_truncated=context.truncated,
        ),
    )


@router.delete(
    "/{incident_id}/chat",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Borrar el historial de chat del incidente",
)
async def clear_chat(
    incident_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> Response:
    incident, _ = await _load(session, incident_id)
    await session.execute(
        delete(IncidentChatMessage).where(IncidentChatMessage.incident_id == incident.id)
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
