"""Agent catalog and wizard endpoints.

Profiles are data, not code: creating one rebuilds the supervisor with a
config-driven specialist and never executes user-provided code.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.agents.configurable import DEFAULT_SYSTEM_PROMPT
from backend.agents.registry import build_specialists
from backend.agents.supervisor import Supervisor
from backend.agents.technology import TECHNOLOGY_BY_KEY
from backend.core.db import get_session
from backend.models.agent import CustomAgent
from backend.schemas.agent_admin import AgentList, AgentProfileCreate, AgentProfileRead

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/agents", tags=["agents"])

RESERVED_KEYS = {"generic", "cortex_xdr"}


def _builtin_profiles() -> list[AgentProfileRead]:
    return [
        AgentProfileRead(
            key="cortex_xdr",
            label="Palo Alto Networks Cortex XDR",
            vendor="Palo Alto Networks",
            product="Cortex XDR",
            aliases=list(TECHNOLOGY_BY_KEY["cortex_xdr"].aliases),
            builtin=True,
        )
    ]


def _custom_read(row: CustomAgent) -> AgentProfileRead:
    return AgentProfileRead(
        id=row.id,
        key=row.key,
        label=row.label,
        vendor=row.vendor,
        product=row.product,
        aliases=row.aliases_list(),
        enabled=row.enabled,
        builtin=False,
        created_at=row.created_at,
    )


async def _rebuild_runtime(request: Request) -> None:
    specialists = await build_specialists(
        settings=request.app.state.settings,
        llm=request.app.state.ollama,
        database=request.app.state.database,
    )
    request.app.state.specialists = specialists
    request.app.state.supervisor = Supervisor(
        settings=request.app.state.settings,
        llm=request.app.state.ollama,
        specialists=specialists,
    )


@router.get("", response_model=AgentList, summary="Listar agentes especialistas")
async def list_agents(
    session: AsyncSession = Depends(get_session),
) -> AgentList:
    rows = (await session.scalars(select(CustomAgent).order_by(CustomAgent.created_at))).all()
    return AgentList(items=[*_builtin_profiles(), *[_custom_read(row) for row in rows]])


@router.post(
    "",
    response_model=AgentProfileRead,
    status_code=status.HTTP_201_CREATED,
    summary="Crear un agente especialista configurado",
)
async def create_agent(
    payload: AgentProfileCreate,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> AgentProfileRead:
    if payload.key in RESERVED_KEYS:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Esa clave ya está reservada por un especialista existente.",
        )
    existing = await session.scalar(select(CustomAgent).where(CustomAgent.key == payload.key))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe un agente con esa clave.",
        )

    prompt = (payload.system_prompt or "").strip() or DEFAULT_SYSTEM_PROMPT.format(
        vendor=payload.vendor, product=payload.product
    )
    row = CustomAgent(
        key=payload.key,
        label=payload.label,
        vendor=payload.vendor,
        product=payload.product,
        aliases=payload.aliases,
        system_prompt=prompt,
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe un agente con esa clave.",
        ) from None
    await session.refresh(row)
    try:
        await _rebuild_runtime(request)
    except Exception:  # noqa: BLE001 - the profile is persisted; startup will retry
        logger.exception("Agent runtime could not be rebuilt after creating a profile")
    return _custom_read(row)


@router.delete(
    "/{key}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Eliminar un agente configurado",
)
async def delete_agent(
    key: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> Response:
    row = await session.scalar(select(CustomAgent).where(CustomAgent.key == key))
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agente configurado no encontrado.",
        )
    await session.delete(row)
    await session.commit()
    try:
        await _rebuild_runtime(request)
    except Exception:  # noqa: BLE001 - the profile is gone; startup will retry
        logger.exception("Agent runtime could not be rebuilt after deleting a profile")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
