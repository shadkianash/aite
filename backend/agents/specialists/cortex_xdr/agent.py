"""Cortex XDR specialist."""

from __future__ import annotations

import json
from typing import Any

from backend.agents.base_agent import CHAT_SYSTEM_PROMPT, BaseSpecialist, SpecialistRequest
from backend.agents.configurable import COMMON_RULES, CustomAgentProfile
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
        profile: CustomAgentProfile | None = None,
    ) -> None:
        self._profile = profile
        if profile is not None:
            self.label = profile.label
            self.vendor = profile.vendor
            self.product = profile.product
            self.aliases = profile.aliases
        super().__init__(
            llm=llm,
            settings=settings,
            tools=tools or ToolRegistry([IncidentContextTool(database)]),
        )

    @property
    def system_prompt(self) -> str:
        if self._profile is None:
            return SYSTEM_PROMPT
        return f"{self._profile.system_prompt.strip()}\n\n{COMMON_RULES}"

    @property
    def chat_system_prompt(self) -> str:
        if self._profile is None:
            return super().chat_system_prompt
        specialist_rules = CHAT_SYSTEM_PROMPT.format(specialist=self.label)
        return f"{self._profile.system_prompt.strip()}\n\n{specialist_rules}"

    def build_messages(
        self, request: SpecialistRequest, context: dict[str, Any]
    ) -> list[ChatMessage]:
        return build_messages(
            request,
            context,
            max_context_chars=self._settings.agent_max_context_chars,
            system_prompt=self.system_prompt,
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
