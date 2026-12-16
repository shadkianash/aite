"""Specialist registry.

Adding a product means implementing a ``BaseSpecialist`` or creating a
config-driven profile from the agent wizard; the supervisor routes by
technology key and does not need to change.

Rows in ``custom_agents`` are also used as overrides for built-in agents. That
keeps the static catalog as a fallback while allowing every built-in profile to
be edited from the UI without code changes.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from backend.agents.base_agent import BaseSpecialist
from backend.agents.catalog import CORTEX_KEY, ORCHESTRATOR_KEY
from backend.agents.configurable import ConfigurableSpecialist, CustomAgentProfile
from backend.agents.skills import DEFAULT_TOOL_NAMES, build_tool_registry, normalize_tool_names
from backend.agents.specialists.cortex_xdr.agent import CortexXDRSpecialist
from backend.agents.specialists.cortex_xdr.prompts import SYSTEM_PROMPT as CORTEX_SYSTEM_PROMPT
from backend.agents.specialists.profiles import BUILTIN_PROFILES, CORTEX_TOOLS
from backend.config import Settings
from backend.core.clients.ollama import OllamaClient
from backend.core.db import Database
from backend.knowledge.retrieval import KnowledgeRetriever
from backend.models.agent import CustomAgent

logger = logging.getLogger(__name__)


def profile_from_row(row: CustomAgent) -> CustomAgentProfile:
    return CustomAgentProfile(
        key=row.key,
        label=row.label,
        vendor=row.vendor,
        product=row.product,
        aliases=tuple(row.aliases_list()),
        system_prompt=row.system_prompt,
        tools=tuple(row.tools_list()) or DEFAULT_TOOL_NAMES,
        search_urls=tuple(row.search_urls_list()),
        search_auth_type=row.search_auth_type,
        search_login_url=row.search_login_url,
        search_username=row.search_username,
        search_password=row.search_password,
        search_username_field=row.search_username_field,
        search_password_field=row.search_password_field,
        search_query_param=row.search_query_param,
        search_result_selector=row.search_result_selector,
        enabled=row.enabled,
    )


def builtin_profile(
    *,
    key: str,
    label: str,
    vendor: str,
    product: str,
    aliases: tuple[str, ...],
    system_prompt: str,
    tools: tuple[str, ...],
) -> CustomAgentProfile:
    return CustomAgentProfile(
        key=key,
        label=label,
        vendor=vendor,
        product=product,
        aliases=aliases,
        system_prompt=system_prompt,
        tools=tools,
    )


async def _profile_rows(database: Database) -> dict[str, CustomAgentProfile]:
    try:
        async with database.session() as session:
            rows = (
                await session.scalars(select(CustomAgent).order_by(CustomAgent.created_at))
            ).all()
    except (SQLAlchemyError, OSError):
        logger.warning("Agent profiles could not be loaded", exc_info=True)
        return {}
    return {row.key: profile_from_row(row) for row in rows}


def _cortex_profile(override: CustomAgentProfile | None) -> CustomAgentProfile:
    if override is not None:
        return override
    return builtin_profile(
        key=CORTEX_KEY,
        label="Palo Alto Networks Cortex XDR",
        vendor="Palo Alto Networks",
        product="Cortex XDR",
        aliases=(
            "cortex xdr",
            "cortexxdr",
            "xdr agent",
            "cortex",
            "palo alto xdr",
            "panw xdr",
            "traps",
        ),
        system_prompt=CORTEX_SYSTEM_PROMPT,
        tools=CORTEX_TOOLS,
    )


async def build_specialists(
    *,
    settings: Settings,
    llm: OllamaClient,
    database: Database,
    retriever: KnowledgeRetriever | None = None,
) -> dict[str, BaseSpecialist]:
    rows = await _profile_rows(database)

    def tools_for(profile: CustomAgentProfile):
        names = normalize_tool_names(profile.tools) or DEFAULT_TOOL_NAMES
        return build_tool_registry(
            names,
            database=database,
            retriever=retriever,
            settings=settings,
            search_config=profile.search_config,
        )

    specialists: list[BaseSpecialist] = []

    cortex = _cortex_profile(rows.get(CORTEX_KEY))
    if cortex.enabled:
        specialists.append(
            CortexXDRSpecialist(
                llm=llm,
                settings=settings,
                database=database,
                tools=tools_for(cortex),
                profile=cortex,
            )
        )

    for builtin in BUILTIN_PROFILES:
        profile = rows.get(builtin.key) or builtin_profile(
            key=builtin.key,
            label=builtin.label,
            vendor=builtin.vendor,
            product=builtin.product,
            aliases=builtin.aliases,
            system_prompt=builtin.system_prompt,
            tools=builtin.tools,
        )
        if not profile.enabled:
            continue
        specialists.append(
            ConfigurableSpecialist(
                profile=profile,
                llm=llm,
                settings=settings,
                database=database,
                tools=tools_for(profile),
            )
        )

    for key, profile in rows.items():
        if key in {CORTEX_KEY, ORCHESTRATOR_KEY, *(item.key for item in BUILTIN_PROFILES)}:
            continue
        if not profile.enabled:
            continue
        specialists.append(
            ConfigurableSpecialist(
                profile=profile,
                llm=llm,
                settings=settings,
                database=database,
                tools=tools_for(profile),
            )
        )
    return {specialist.key: specialist for specialist in specialists}
