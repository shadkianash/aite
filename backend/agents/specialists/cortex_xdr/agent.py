"""Cortex XDR specialist."""

from __future__ import annotations

import json
from typing import Any

from backend.agents.base_agent import BaseSpecialist, SpecialistRequest
from backend.agents.specialists.cortex_xdr.prompts import SYSTEM_PROMPT, build_messages
from backend.agents.specialists.cortex_xdr.tools import IncidentContextTool
from backend.agents.tooling import ToolRegistry
from backend.agents.validation import sanitize_report
from backend.config import Settings
from backend.core.clients.ollama import ChatMessage, OllamaClient
from backend.core.db import Database
from backend.schemas.diagnostic import DiagnosticReport


class CortexXDRSpecialist(BaseSpecialist):
    key = "cortex_xdr"
    label = "Palo Alto Networks Cortex XDR"

    def __init__(
        self,
        *,
        llm: OllamaClient,
        settings: Settings,
        database: Database,
        tools: ToolRegistry | None = None,
    ) -> None:
        super().__init__(
            llm=llm,
            settings=settings,
            tools=tools or ToolRegistry([IncidentContextTool(database)]),
        )

    @property
    def system_prompt(self) -> str:
        return SYSTEM_PROMPT

    def build_messages(
        self, request: SpecialistRequest, context: dict[str, Any]
    ) -> list[ChatMessage]:
        return build_messages(
            request,
            context,
            max_context_chars=self._settings.agent_max_context_chars,
        )

    def postprocess(
        self,
        report: DiagnosticReport,
        *,
        request: SpecialistRequest,
        context: dict[str, Any],
    ) -> tuple[DiagnosticReport, list[str]]:
        corpus = request.query + "\n" + json.dumps(context, ensure_ascii=False, default=str)
        return sanitize_report(
            report,
            evidence_corpus=corpus,
            documentation_available=bool(context.get("documentation", {}).get("results")),
        )
