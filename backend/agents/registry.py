"""Specialist registry.

Adding a product means implementing a ``BaseSpecialist`` or creating a
config-driven profile from the agent wizard; the supervisor routes by
technology key and does not need to change.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from backend.agents.base_agent import BaseSpecialist
from backend.agents.configurable import ConfigurableSpecialist, CustomAgentProfile
from backend.agents.specialists.cortex_xdr.agent import CortexXDRSpecialist
from backend.config import Settings
from backend.core.clients.ollama import OllamaClient
from backend.core.db import Database
from backend.models.agent import CustomAgent

logger = logging.getLogger(__name__)


async def _custom_profiles(database: Database) -> list[CustomAgentProfile]:
    try:
        async with database.session() as session:
            rows = (
                await session.scalars(
                    select(CustomAgent)
                    .where(CustomAgent.enabled.is_(True))
                    .order_by(CustomAgent.created_at)
                )
            ).all()
    except (SQLAlchemyError, OSError):
        logger.warning("Custom agent profiles could not be loaded", exc_info=True)
        return []
    return [
        CustomAgentProfile(
            key=row.key,
            label=row.label,
            vendor=row.vendor,
            product=row.product,
            aliases=tuple(row.aliases_list()),
            system_prompt=row.system_prompt,
        )
        for row in rows
    ]


async def build_specialists(
    *,
    settings: Settings,
    llm: OllamaClient,
    database: Database,
) -> dict[str, BaseSpecialist]:
    specialists: list[BaseSpecialist] = [
        CortexXDRSpecialist(llm=llm, settings=settings, database=database),
    ]
    for profile in await _custom_profiles(database):
        specialists.append(
            ConfigurableSpecialist(
                profile=profile,
                llm=llm,
                settings=settings,
                database=database,
            )
        )
    return {specialist.key: specialist for specialist in specialists}
