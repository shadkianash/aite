"""Base specialist: a controlled LangGraph flow with explicit state.

Flow: prepare (deterministic tool calls) -> generate -> validate
      -> (repair -> validate) at most once -> end.

The model never decides which tool to call and never talks to another agent.
"""

from __future__ import annotations

import json
import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, ClassVar, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from backend.agents.tooling import ToolExecutionError, ToolRegistry
from backend.config import Settings
from backend.core.clients.ollama import ChatMessage, OllamaClient
from backend.schemas.diagnostic import DiagnosticReport

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SpecialistRequest:
    query: str
    incident_id: str | None = None
    client_id: str | None = None
    attachments: tuple[str, ...] = ()
    history: tuple[dict[str, str], ...] = ()


@dataclass(frozen=True)
class SpecialistResult:
    status: Literal["completed", "failed"]
    report: DiagnosticReport | None
    model: str
    latency_ms: float
    warnings: tuple[str, ...] = ()
    error: str | None = None


class SpecialistState(TypedDict, total=False):
    request: SpecialistRequest
    context: dict[str, Any]
    messages: list[ChatMessage]
    raw: str | None
    report: dict[str, Any] | None
    warnings: list[str]
    error: str | None
    attempts: int


class BaseSpecialist(ABC):
    key: ClassVar[str]
    label: ClassVar[str]

    max_attempts: ClassVar[int] = 2

    def __init__(
        self,
        *,
        llm: OllamaClient,
        settings: Settings,
        tools: ToolRegistry | None = None,
    ) -> None:
        self._llm = llm
        self._settings = settings
        self._tools = tools or ToolRegistry()
        self._graph = self._build_graph()

    @property
    @abstractmethod
    def system_prompt(self) -> str: ...

    @abstractmethod
    def build_messages(
        self, request: SpecialistRequest, context: dict[str, Any]
    ) -> list[ChatMessage]: ...

    @property
    def report_model(self) -> type[DiagnosticReport]:
        return DiagnosticReport

    def postprocess(
        self,
        report: DiagnosticReport,
        *,
        request: SpecialistRequest,
        context: dict[str, Any],
    ) -> tuple[DiagnosticReport, list[str]]:
        return report, []

    async def collect_context(self, request: SpecialistRequest) -> dict[str, Any]:
        context: dict[str, Any] = {"attachments": list(request.attachments)}
        if not request.incident_id:
            return context

        if "get_incident_context" not in self._tools:
            context["incident"] = {"found": False, "reason": "tool_not_available"}
            return context

        try:
            context["incident"] = await self._tools.run(
                "get_incident_context",
                incident_id=request.incident_id,
                client_id=request.client_id,
            )
        except ToolExecutionError as exc:
            logger.warning(
                "Incident context tool failed",
                extra={"specialist": self.key, "error": str(exc)},
            )
            context["incident"] = {"found": False, "reason": "tool_error"}
        return context

    async def run(self, request: SpecialistRequest) -> SpecialistResult:
        started = time.perf_counter()
        initial: SpecialistState = {
            "request": request,
            "attempts": 0,
            "warnings": [],
        }
        final: SpecialistState = await self._graph.ainvoke(initial)
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        warnings = tuple(final.get("warnings") or [])

        if final.get("report"):
            return SpecialistResult(
                status="completed",
                report=self.report_model.model_validate(final["report"]),
                model=self._settings.ollama_chat_model,
                latency_ms=elapsed_ms,
                warnings=warnings,
            )
        return SpecialistResult(
            status="failed",
            report=None,
            model=self._settings.ollama_chat_model,
            latency_ms=elapsed_ms,
            warnings=warnings,
            error=final.get("error") or "unknown_error",
        )

    def _build_graph(self):
        graph = StateGraph(SpecialistState)
        graph.add_node("prepare", self._prepare)
        graph.add_node("generate", self._generate)
        graph.add_node("validate", self._validate)
        graph.add_node("repair", self._repair)

        graph.add_edge(START, "prepare")
        graph.add_edge("prepare", "generate")
        graph.add_edge("generate", "validate")
        graph.add_conditional_edges(
            "validate",
            self._next_after_validate,
            {"done": END, "repair": "repair"},
        )
        graph.add_edge("repair", "validate")
        return graph.compile()

    async def _prepare(self, state: SpecialistState) -> SpecialistState:
        request = state["request"]
        context = await self.collect_context(request)
        return {"context": context, "messages": self.build_messages(request, context)}

    async def _generate(self, state: SpecialistState) -> SpecialistState:
        raw = await self._call_model(state["messages"])
        return {"raw": raw, "attempts": (state.get("attempts") or 0) + 1}

    async def _repair(self, state: SpecialistState) -> SpecialistState:
        previous = (state.get("raw") or "")[:4000]
        error = state.get("error") or "invalid_json"
        messages = [
            *state["messages"],
            ChatMessage(role="assistant", content=previous),
            ChatMessage(
                role="user",
                content=(
                    "Tu respuesta anterior no cumplió el esquema JSON requerido "
                    f"({error}). Respondé de nuevo únicamente con JSON válido, sin texto "
                    "adicional y sin inventar datos."
                ),
            ),
        ]
        raw = await self._call_model(messages)
        return {"raw": raw, "attempts": (state.get("attempts") or 0) + 1}

    async def _validate(self, state: SpecialistState) -> SpecialistState:
        warnings = list(state.get("warnings") or [])
        try:
            payload = json.loads(state.get("raw") or "")
            report = self.report_model.model_validate(payload)
        except (ValueError, ValidationError) as exc:
            return {
                "report": None,
                "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                "warnings": warnings,
            }

        report, postprocess_warnings = self.postprocess(
            report, request=state["request"], context=state.get("context") or {}
        )
        warnings.extend(postprocess_warnings)
        return {
            "report": report.model_dump(mode="json"),
            "error": None,
            "warnings": warnings,
        }

    def _next_after_validate(self, state: SpecialistState) -> Literal["done", "repair"]:
        if state.get("report") is not None:
            return "done"
        if (state.get("attempts") or 0) < self.max_attempts:
            return "repair"
        return "done"

    async def _call_model(self, messages: list[ChatMessage]) -> str:
        return await self._llm.chat(
            messages,
            model=self._settings.ollama_chat_model,
            temperature=self._settings.ollama_temperature,
            num_ctx=self._settings.ollama_num_ctx,
            response_schema=self.report_model.model_json_schema(),
        )
