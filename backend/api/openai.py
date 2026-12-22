"""Minimal OpenAI-compatible adapter for Open WebUI.

The adapter only translates requests and responses. Classification, routing,
specialists and guardrails stay in the existing supervisor.
"""

from __future__ import annotations

import json
import logging
import secrets
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.agents.supervisor import SupervisorRequest
from backend.core.clients.llm import LLMConfigurationError, LLMResponseError, LLMUnavailableError
from backend.core.diagnostics import current_transactions, error_detail, transaction_scope

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["openai-compatible"])


class OpenAIMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str | list[dict[str, Any]] | None = None


class ChatCompletionRequest(BaseModel):
    model: str | None = None
    messages: list[OpenAIMessage] = Field(min_length=1, max_length=100)
    stream: bool = False
    temperature: float | None = None


def _message_text(message: OpenAIMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    if isinstance(message.content, list):
        return "\n".join(
            str(item.get("text", ""))
            for item in message.content
            if isinstance(item, dict) and item.get("text")
        )
    return ""


def _authorize(request: Request) -> None:
    configured = request.app.state.settings.openai_compat_api_key
    if configured is None:
        return
    header = request.headers.get("authorization", "")
    expected = f"Bearer {configured.get_secret_value()}"
    if not secrets.compare_digest(header, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key inválida.",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _report_markdown(report: dict[str, Any]) -> str:
    lines = [f"## {report.get('summary', 'Diagnóstico')}", ""]
    sections = (
        ("Entorno", report.get("environment") or []),
        ("Hechos comprobados", report.get("facts") or []),
        (
            "Evidencias",
            [
                f"`{item.get('file') or '?'}:{item.get('line') or '?'}` {item.get('message', '')}"
                for item in report.get("evidence") or []
                if isinstance(item, dict)
            ],
        ),
        (
            "Hipótesis",
            [
                f"**{item.get('probability', '?')}** — {item.get('statement', '')}\n"
                f"  Validación: {item.get('validation', '')}"
                for item in report.get("hypotheses") or []
                if isinstance(item, dict)
            ],
        ),
        ("Próximos pasos", report.get("next_steps") or []),
        ("Información faltante", report.get("additional_information_needed") or []),
    )
    for title, items in sections:
        if items:
            lines.extend([f"### {title}", *[f"- {item}" for item in items], ""])
    return "\n".join(lines).strip()


def _completion_payload(
    *, completion_id: str, created: int, model: str, content: str
) -> dict[str, Any]:
    return {
        "id": completion_id,
        "object": "chat.completion",
        "created": created,
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


def _chunk(completion_id: str, created: int, model: str, delta: dict[str, Any], finish=None):
    return {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }


async def _stream(
    content: str, *, completion_id: str, created: int, model: str
) -> AsyncIterator[str]:
    yield f"data: {json.dumps(_chunk(completion_id, created, model, {'role': 'assistant'}))}\n\n"
    for start in range(0, len(content), 240):
        chunk = _chunk(completion_id, created, model, {"content": content[start : start + 240]})
        yield "data: " + json.dumps(chunk) + "\n\n"
    yield f"data: {json.dumps(_chunk(completion_id, created, model, {}, 'stop'))}\n\n"
    yield "data: [DONE]\n\n"


@router.get("/models", summary="Modelos disponibles para Open WebUI")
async def list_models(request: Request) -> dict[str, Any]:
    _authorize(request)
    model = request.app.state.settings.llm_model
    return {
        "object": "list",
        "data": [{"id": model, "object": "model", "created": 0, "owned_by": "local"}],
    }


@router.post(
    "/chat/completions",
    summary="Chat compatible con OpenAI",
    description=(
        "Traduce el chat de Open WebUI al agente coordinador. No duplica prompts, "
        "herramientas ni reglas del backend."
    ),
)
async def chat_completions(request: Request, payload: ChatCompletionRequest):
    _authorize(request)
    settings = request.app.state.settings
    user_messages = [message for message in payload.messages if message.role == "user"]
    if not user_messages:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Se requiere al menos un mensaje de usuario.",
        )
    query = _message_text(user_messages[-1]).strip()
    if not query:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="El último mensaje de usuario está vacío.",
        )
    if len(query) > settings.agent_max_query_chars:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"La consulta supera el máximo de {settings.agent_max_query_chars} caracteres.",
        )

    history = tuple(
        {"role": message.role, "content": _message_text(message)[:4000]}
        for message in payload.messages[:-1]
        if message.role in ("user", "assistant") and _message_text(message)
    )[-settings.agent_max_history_turns :]

    with transaction_scope():
        try:
            outcome = await request.app.state.supervisor.handle(
                SupervisorRequest(query=query, history=history)
            )
        except (LLMConfigurationError, LLMUnavailableError) as exc:
            transactions = current_transactions() or [exc.transaction]
            logger.warning(
                "OpenAI-compatible request failed: LLM unavailable",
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
                "OpenAI-compatible request failed: invalid LLM response",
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

    content = _report_markdown(outcome.report) if outcome.report else outcome.message
    if outcome.warnings:
        content += "\n\n### Avisos\n" + "\n".join(f"- {item}" for item in outcome.warnings)
    completion_id = f"chatcmpl-{uuid.uuid4().hex}"
    created = int(time.time())
    model = outcome.model
    if payload.stream:
        return StreamingResponse(
            _stream(content, completion_id=completion_id, created=created, model=model),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    return _completion_payload(
        completion_id=completion_id, created=created, model=model, content=content
    )
