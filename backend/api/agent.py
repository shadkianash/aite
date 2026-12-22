"""Coordinator endpoint.

This is the backend entry point for the future UI and for an Open WebUI external
tool. It is not an OpenAI-compatible endpoint yet.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status

from backend.agents.supervisor import Supervisor, SupervisorRequest
from backend.core.clients.llm import LLMConfigurationError, LLMResponseError, LLMUnavailableError
from backend.core.diagnostics import current_transactions, error_detail, transaction_scope
from backend.schemas.agent import AgentMeta, AgentQueryRequest, AgentQueryResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/agent", tags=["agent"])


def get_supervisor(request: Request) -> Supervisor:
    return request.app.state.supervisor


@router.post(
    "/query",
    response_model=AgentQueryResponse,
    summary="Consultar al agente coordinador",
    description=(
        "Clasifica la consulta, selecciona el especialista, ejecuta el análisis y "
        "devuelve un diagnóstico estructurado con evidencias, hipótesis e información "
        "faltante."
    ),
    responses={
        status.HTTP_502_BAD_GATEWAY: {
            "description": "El proveedor LLM devolvió una respuesta inválida"
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "El proveedor LLM no está disponible"},
    },
)
async def query_agent(
    payload: AgentQueryRequest,
    request: Request,
    supervisor: Supervisor = Depends(get_supervisor),
) -> AgentQueryResponse:
    settings = request.app.state.settings
    if len(payload.query) > settings.agent_max_query_chars:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"La consulta supera el máximo de {settings.agent_max_query_chars} caracteres.",
        )

    history = tuple(
        {"role": turn.role, "content": turn.content}
        for turn in payload.history[-settings.agent_max_history_turns :]
    )

    with transaction_scope():
        try:
            outcome = await supervisor.handle(
                SupervisorRequest(
                    query=payload.query,
                    incident_id=str(payload.incident_id) if payload.incident_id else None,
                    client_id=payload.client_id,
                    attachments=tuple(payload.attachments),
                    history=history,
                    strategy=payload.strategy,
                )
            )
        except (LLMConfigurationError, LLMUnavailableError) as exc:
            transactions = current_transactions() or [exc.transaction]
            logger.warning(
                "Agent request failed: LLM unavailable",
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
                "Agent request failed: invalid LLM response",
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

    return AgentQueryResponse(
        conversation_id=payload.conversation_id or uuid.uuid4().hex,
        status=outcome.status,
        technology=outcome.technology,
        technology_label=outcome.technology_label,
        specialist=outcome.specialist,
        specialists=list(outcome.specialists),
        message=outcome.message,
        report=outcome.report,
        warnings=list(outcome.warnings),
        meta=AgentMeta(
            model=outcome.model,
            latency_ms=outcome.latency_ms,
            classification_source=outcome.classification_source,
        ),
    )
