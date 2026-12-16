"""Agent catalog, editor and per-agent search configuration endpoints.

Profiles are data, not code: editing one rebuilds the supervisor with a
config-driven specialist and never executes user-provided code.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.agents.catalog import BUILTIN_KEYS, CORTEX_KEY, ORCHESTRATOR_KEY
from backend.agents.configurable import DEFAULT_SYSTEM_PROMPT
from backend.agents.registry import build_specialists
from backend.agents.skills import TOOL_DEFINITIONS, WEB_SEARCH
from backend.agents.specialists.cortex_xdr.prompts import SYSTEM_PROMPT as CORTEX_PROMPT
from backend.agents.specialists.profiles import BUILTIN_PROFILE_BY_KEY, CORTEX_TOOLS
from backend.agents.supervisor import Supervisor
from backend.agents.technology import TECHNOLOGY_BY_KEY
from backend.core.db import get_session
from backend.models.agent import CustomAgent
from backend.schemas.agent_admin import (
    AgentList,
    AgentProfileCreate,
    AgentProfileRead,
    AgentProfileUpdate,
    ToolCatalog,
    ToolCatalogItem,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/agents", tags=["agents"])


def _base_profile(key: str) -> AgentProfileRead | None:
    if key == CORTEX_KEY:
        technology = TECHNOLOGY_BY_KEY[CORTEX_KEY]
        return AgentProfileRead(
            key=technology.key,
            label=technology.label,
            vendor=technology.vendor,
            product=technology.product,
            aliases=list(technology.aliases),
            tools=list(CORTEX_TOOLS),
            system_prompt=CORTEX_PROMPT,
            builtin=True,
        )
    profile = BUILTIN_PROFILE_BY_KEY.get(key)
    if profile is None:
        return None
    return AgentProfileRead(
        key=profile.key,
        label=profile.label,
        vendor=profile.vendor,
        product=profile.product,
        aliases=list(profile.aliases),
        tools=list(profile.tools),
        system_prompt=profile.system_prompt,
        builtin=True,
    )


def _builtin_profiles(overrides: dict[str, CustomAgent]) -> list[AgentProfileRead]:
    items = [
        AgentProfileRead(
            key=ORCHESTRATOR_KEY,
            label="Orquestador multiagente",
            vendor="Technical Support AI",
            product="Swarm",
            aliases=["orquestador", "swarm", "multiagente", "varios especialistas"],
            tools=["swarm"],
            role="orchestrator",
            builtin=True,
            editable=False,
        )
    ]
    for key in (CORTEX_KEY, *BUILTIN_PROFILE_BY_KEY):
        base = _base_profile(key)
        if base is None:
            continue
        row = overrides.get(key)
        items.append(_merge_override(base, row) if row else base)
    return items


def _merge_override(base: AgentProfileRead, row: CustomAgent) -> AgentProfileRead:
    return base.model_copy(
        update={
            "id": row.id,
            "label": row.label,
            "vendor": row.vendor,
            "product": row.product,
            "aliases": row.aliases_list(),
            "tools": row.tools_list(),
            "system_prompt": row.system_prompt,
            "enabled": row.enabled,
            "overridden": True,
            "search_urls": row.search_urls_list(),
            "search_auth_type": row.search_auth_type,
            "search_login_url": row.search_login_url,
            "search_username": row.search_username,
            "search_username_field": row.search_username_field,
            "search_password_field": row.search_password_field,
            "search_query_param": row.search_query_param,
            "search_result_selector": row.search_result_selector,
            "search_password_configured": bool(row.search_password),
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }
    )


def _custom_read(row: CustomAgent) -> AgentProfileRead:
    return AgentProfileRead(
        id=row.id,
        key=row.key,
        label=row.label,
        vendor=row.vendor,
        product=row.product,
        aliases=row.aliases_list(),
        tools=row.tools_list(),
        enabled=row.enabled,
        builtin=False,
        system_prompt=row.system_prompt,
        search_urls=row.search_urls_list(),
        search_auth_type=row.search_auth_type,
        search_login_url=row.search_login_url,
        search_username=row.search_username,
        search_username_field=row.search_username_field,
        search_password_field=row.search_password_field,
        search_query_param=row.search_query_param,
        search_result_selector=row.search_result_selector,
        search_password_configured=bool(row.search_password),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def _rebuild_runtime(request: Request) -> None:
    specialists = await build_specialists(
        settings=request.app.state.settings,
        llm=request.app.state.ollama,
        database=request.app.state.database,
        retriever=request.app.state.retriever,
    )
    request.app.state.specialists = specialists
    request.app.state.supervisor = Supervisor(
        settings=request.app.state.settings,
        llm=request.app.state.ollama,
        specialists=specialists,
    )


def _new_builtin_row(key: str, payload: AgentProfileCreate | None = None) -> CustomAgent:
    base = _base_profile(key)
    if base is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agente no encontrado.")
    return CustomAgent(
        key=key,
        label=payload.label if payload else base.label,
        vendor=payload.vendor if payload else base.vendor,
        product=payload.product if payload else base.product,
        aliases=payload.aliases if payload else base.aliases,
        system_prompt=(payload.system_prompt if payload else None)
        or base.system_prompt
        or DEFAULT_SYSTEM_PROMPT.format(vendor=base.vendor, product=base.product),
        tools=payload.tools if payload else base.tools,
        search_urls=payload.search_urls if payload else [],
        search_auth_type=payload.search_auth_type if payload else "none",
        search_login_url=payload.search_login_url if payload else None,
        search_username=payload.search_username if payload else None,
        search_password=payload.search_password if payload else None,
        search_username_field=payload.search_username_field if payload else "username",
        search_password_field=payload.search_password_field if payload else "password",
        search_query_param=payload.search_query_param if payload else "q",
        search_result_selector=payload.search_result_selector if payload else "",
        enabled=payload.enabled if payload else True,
    )


def _apply_update(row: CustomAgent, payload: AgentProfileUpdate, *, key: str) -> None:
    data = payload.model_dump(exclude_unset=True)
    for field in ("label", "vendor", "product"):
        if data.get(field) is not None:
            setattr(row, field, data[field])
    if data.get("aliases") is not None:
        row.aliases = data["aliases"]
    if data.get("tools") is not None:
        row.tools = data["tools"]
    if data.get("enabled") is not None:
        row.enabled = data["enabled"]
    if "system_prompt" in data:
        base = _base_profile(key) if key in BUILTIN_KEYS else None
        prompt = (data.get("system_prompt") or "").strip()
        row.system_prompt = (
            prompt
            or (base.system_prompt if base else "")
            or DEFAULT_SYSTEM_PROMPT.format(vendor=row.vendor, product=row.product)
        )
    if "search_urls" in data:
        row.search_urls = data["search_urls"]
    if data.get("search_auth_type") is not None:
        row.search_auth_type = data["search_auth_type"]
    if "search_login_url" in data:
        row.search_login_url = data["search_login_url"]
    if "search_username" in data:
        row.search_username = data["search_username"]
    if data.get("clear_search_password"):
        row.search_password = None
    elif "search_password" in data and data["search_password"] is not None:
        row.search_password = data["search_password"]
    for field in (
        "search_username_field",
        "search_password_field",
        "search_query_param",
        "search_result_selector",
    ):
        if data.get(field) is not None:
            setattr(row, field, data[field])


@router.get(
    "/tools",
    response_model=ToolCatalog,
    summary="Listar herramientas disponibles para los agentes",
)
async def list_tools(request: Request) -> ToolCatalog:
    settings = request.app.state.settings
    web_ready = settings.web_search_enabled and bool(settings.web_search_url)
    return ToolCatalog(
        items=[
            ToolCatalogItem(
                name=tool.name,
                label=tool.label,
                description=tool.description,
                configured=web_ready if tool.name == WEB_SEARCH else True,
                requires_configuration=tool.requires_configuration,
            )
            for tool in TOOL_DEFINITIONS
        ]
    )


@router.get("", response_model=AgentList, summary="Listar agentes especialistas")
async def list_agents(
    session: AsyncSession = Depends(get_session),
) -> AgentList:
    rows = (await session.scalars(select(CustomAgent).order_by(CustomAgent.created_at))).all()
    overrides = {row.key: row for row in rows if row.key in BUILTIN_KEYS}
    custom = [row for row in rows if row.key not in BUILTIN_KEYS]
    return AgentList(items=[*_builtin_profiles(overrides), *[_custom_read(row) for row in custom]])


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
    if payload.key in BUILTIN_KEYS:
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
        tools=payload.tools,
        search_urls=payload.search_urls,
        search_auth_type=payload.search_auth_type,
        search_login_url=payload.search_login_url,
        search_username=payload.search_username,
        search_password=payload.search_password,
        search_username_field=payload.search_username_field,
        search_password_field=payload.search_password_field,
        search_query_param=payload.search_query_param,
        search_result_selector=payload.search_result_selector,
        enabled=payload.enabled,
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


@router.patch(
    "/{key}",
    response_model=AgentProfileRead,
    summary="Editar un agente existente",
    description=(
        "Edita agentes personalizados y también perfiles integrados. Los cambios se "
        "persisten como override y el supervisor se recarga en caliente."
    ),
)
async def update_agent(
    key: str,
    payload: AgentProfileUpdate,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> AgentProfileRead:
    if key == ORCHESTRATOR_KEY:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El orquestador no se edita como especialista.",
        )
    row = await session.scalar(select(CustomAgent).where(CustomAgent.key == key))
    builtin = key in BUILTIN_KEYS
    if row is None and not builtin:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agente configurado no encontrado.",
        )
    if row is None:
        row = _new_builtin_row(key)
        session.add(row)
    _apply_update(row, payload, key=key)
    await session.commit()
    await session.refresh(row)
    try:
        await _rebuild_runtime(request)
    except Exception:  # noqa: BLE001 - the profile is persisted; startup will retry
        logger.exception("Agent runtime could not be rebuilt after updating a profile")
    return _merge_override(_base_profile(key), row) if builtin else _custom_read(row)


@router.delete(
    "/{key}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Eliminar un agente o restablecer un perfil integrado",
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
