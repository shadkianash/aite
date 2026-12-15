"""Specialist registry.

Adding a product means implementing a BaseSpecialist and registering it here;
the supervisor routes by technology key and does not need to change.
"""

from __future__ import annotations

from backend.agents.base_agent import BaseSpecialist
from backend.agents.specialists.cortex_xdr.agent import CortexXDRSpecialist
from backend.config import Settings
from backend.core.clients.ollama import OllamaClient
from backend.core.db import Database


def build_specialists(
    *,
    settings: Settings,
    llm: OllamaClient,
    database: Database,
) -> dict[str, BaseSpecialist]:
    specialists: list[BaseSpecialist] = [
        CortexXDRSpecialist(llm=llm, settings=settings, database=database),
    ]
    return {specialist.key: specialist for specialist in specialists}
