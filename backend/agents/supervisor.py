"""Coordinator agent.

Explicit state machine: classify -> route -> specialist | unsupported -> consolidate.
The supervisor never lets specialists talk to each other and never lets the model
choose the next node: edges are deterministic.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from backend.agents.base_agent import BaseSpecialist, SpecialistRequest
from backend.agents.technology import Technology, TechnologyDetector, classify_technology_with_llm
from backend.config import Settings
from backend.core.clients.ollama import OllamaClient

logger = logging.getLogger(__name__)

SupervisorStatus = Literal["completed", "insufficient_information", "unsupported", "failed"]


@dataclass(frozen=True)
class SupervisorRequest:
    query: str
    incident_id: str | None = None
    client_id: str | None = None
    attachments: tuple[str, ...] = ()
    history: tuple[dict[str, str], ...] = ()
    context: str = ""
    mode: Literal["diagnose", "chat"] = "diagnose"
    technology_hint: str | None = None
    strategy: Literal["auto", "single", "swarm"] = "auto"


@dataclass(frozen=True)
class SupervisorOutcome:
    status: SupervisorStatus
    technology: str | None
    technology_label: str | None
    specialist: str | None
    message: str
    report: dict[str, Any] | None
    warnings: tuple[str, ...]
    model: str
    latency_ms: float
    classification_source: str
    specialists: tuple[str, ...] = ()


class SupervisorState(TypedDict, total=False):
    query: str
    incident_id: str | None
    client_id: str | None
    attachments: list[str]
    history: list[dict[str, str]]
    context: str
    mode: Literal["diagnose", "chat"]
    technology_hint: str | None
    strategy: Literal["auto", "single", "swarm"]
    candidates: list[str]
    technology: str | None
    technology_label: str | None
    classification_source: str
    specialist: str | None
    specialists: list[str]
    status: SupervisorStatus
    message: str
    report: dict[str, Any] | None
    warnings: list[str]
    model: str


class Supervisor:
    def __init__(
        self,
        *,
        settings: Settings,
        llm: OllamaClient,
        specialists: dict[str, BaseSpecialist],
    ) -> None:
        self._settings = settings
        self._llm = llm
        self._specialists = dict(specialists)
        self._detector = TechnologyDetector(self._custom_technologies())
        self._graph = self._build_graph()

    def _custom_technologies(self) -> tuple[Technology, ...]:
        return tuple(
            Technology(
                key=specialist.key,
                label=specialist.label,
                vendor=specialist.vendor,
                product=specialist.product,
                aliases=specialist.aliases,
            )
            for specialist in self._specialists.values()
            if specialist.aliases
        )

    @property
    def supported_technologies(self) -> list[str]:
        return [specialist.label for specialist in self._specialists.values()]

    def _build_graph(self):
        graph = StateGraph(SupervisorState)
        graph.add_node("classify", self._classify)
        graph.add_node("run_specialist", self._run_specialist)
        graph.add_node("run_swarm", self._run_swarm)
        graph.add_node("run_specialist_chat", self._run_specialist_chat)
        graph.add_node("unsupported", self._unsupported)
        graph.add_node("consolidate", self._consolidate)

        graph.add_edge(START, "classify")
        graph.add_conditional_edges(
            "classify",
            self._route,
            {
                "specialist": "run_specialist",
                "swarm": "run_swarm",
                "chat": "run_specialist_chat",
                "unsupported": "unsupported",
            },
        )
        graph.add_edge("run_specialist", "consolidate")
        graph.add_edge("run_swarm", "consolidate")
        graph.add_edge("run_specialist_chat", "consolidate")
        graph.add_edge("unsupported", "consolidate")
        graph.add_edge("consolidate", END)
        return graph.compile()

    async def handle(self, request: SupervisorRequest) -> SupervisorOutcome:
        started = time.perf_counter()
        logger.debug(
            "Agent supervisor request",
            extra={
                "event": "agent_supervisor_request",
                "query": request.query,
                "incident_id": request.incident_id,
                "client_id": request.client_id,
                "attachments": list(request.attachments),
                "mode": request.mode,
                "strategy": request.strategy,
                "technology_hint": request.technology_hint,
                "history_turns": len(request.history),
                "context_chars": len(request.context),
            },
        )
        initial: SupervisorState = {
            "query": request.query,
            "incident_id": request.incident_id,
            "client_id": request.client_id,
            "attachments": list(request.attachments),
            "history": [dict(turn) for turn in request.history],
            "context": request.context,
            "mode": request.mode,
            "technology_hint": request.technology_hint,
            "strategy": request.strategy,
            "candidates": [],
            "model": self._settings.ollama_chat_model,
            "warnings": [],
        }
        final: SupervisorState = await self._graph.ainvoke(initial)
        outcome = SupervisorOutcome(
            status=final.get("status") or "failed",
            technology=final.get("technology"),
            technology_label=final.get("technology_label"),
            specialist=final.get("specialist"),
            message=final.get("message") or "",
            report=final.get("report"),
            warnings=tuple(final.get("warnings") or ()),
            model=final.get("model") or self._settings.ollama_chat_model,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            classification_source=final.get("classification_source") or "none",
            specialists=tuple(final.get("specialists") or ()),
        )
        logger.debug(
            "Agent supervisor outcome",
            extra={
                "event": "agent_supervisor_outcome",
                "status": outcome.status,
                "technology": outcome.technology,
                "technology_label": outcome.technology_label,
                "specialist": outcome.specialist,
                "specialists": list(outcome.specialists),
                "classification_source": outcome.classification_source,
                "warnings": list(outcome.warnings),
                "model": outcome.model,
                "latency_ms": outcome.latency_ms,
            },
        )
        return outcome

    async def _classify(self, state: SupervisorState) -> SupervisorState:
        warnings = list(state.get("warnings") or [])
        hint = state.get("technology_hint")
        if hint and hint in self._specialists:
            specialist = self._specialists[hint]
            return {
                "technology": hint,
                "technology_label": specialist.label,
                "candidates": [hint],
                "classification_source": "incident",
                "warnings": warnings,
            }

        detection = self._detector.detect(state["query"])

        if detection.technology is None and self._settings.agent_llm_classification_fallback:
            detection = await classify_technology_with_llm(
                self._llm,
                query=state["query"],
                model=self._settings.ollama_chat_model,
            )

        implemented = [
            candidate.key
            for candidate in detection.candidates
            if candidate.key in self._specialists
        ]
        selected = detection.technology
        if selected is not None and selected.key not in self._specialists:
            selected = next(
                (
                    candidate
                    for candidate in detection.candidates
                    if candidate.key in self._specialists
                ),
                selected,
            )

        if selected is None:
            return {
                "technology": None,
                "technology_label": None,
                "candidates": [],
                "classification_source": detection.source,
                "warnings": warnings,
            }

        if len(implemented) > 1:
            labels = ", ".join(self._specialists[key].label for key in implemented)
            warnings.append(
                "La consulta involucra varios especialistas implementados "
                f"({labels}); el orquestador consolidará sus resultados."
            )
        elif len(detection.candidates) > 1:
            others = ", ".join(
                candidate.label
                for candidate in detection.candidates
                if candidate.key != selected.key
            )
            warnings.append(
                "La consulta menciona varias tecnologías; se priorizó "
                f"{selected.label} por sobre {others}."
            )

        result = {
            "technology": selected.key,
            "technology_label": selected.label,
            "candidates": implemented,
            "classification_source": detection.source,
            "warnings": warnings,
        }
        logger.debug(
            "Agent technology classified",
            extra={
                "event": "agent_technology_classified",
                "technology": selected.key,
                "technology_label": selected.label,
                "candidates": implemented,
                "classification_source": detection.source,
            },
        )
        return result

    def _route(
        self, state: SupervisorState
    ) -> Literal["specialist", "swarm", "chat", "unsupported"]:
        technology = state.get("technology")
        if not technology or technology not in self._specialists:
            return "unsupported"
        if state.get("mode") == "chat":
            return "chat"
        strategy = state.get("strategy") or "auto"
        candidates = state.get("candidates") or []
        if strategy == "swarm" or (strategy == "auto" and len(candidates) > 1):
            route = "swarm"
        else:
            route = "specialist"
        logger.debug(
            "Agent route selected",
            extra={
                "event": "agent_route_selected",
                "technology": technology,
                "mode": state.get("mode"),
                "strategy": strategy,
                "candidates": candidates,
                "route": route,
            },
        )
        return route

    async def _run_specialist(self, state: SupervisorState) -> SupervisorState:
        technology = state.get("technology")
        specialist = self._specialists.get(technology or "")
        if specialist is None:  # defensive: routing already guarantees this
            return await self._unsupported(state)

        logger.debug(
            "Agent specialist started",
            extra={
                "event": "agent_specialist_started",
                "specialist": specialist.key,
                "mode": "diagnose",
            },
        )
        result = await specialist.run(
            SpecialistRequest(
                query=state["query"],
                incident_id=state.get("incident_id"),
                client_id=state.get("client_id"),
                attachments=tuple(state.get("attachments") or ()),
                history=tuple(state.get("history") or ()),
                context=state.get("context") or "",
            )
        )
        warnings = list(state.get("warnings") or [])
        warnings.extend(result.warnings)

        if result.status == "failed" or result.report is None:
            logger.warning(
                "Specialist failed",
                extra={"specialist": specialist.key, "error": result.error},
            )
            return {
                "status": "failed",
                "specialist": specialist.key,
                "report": None,
                "message": (
                    "El especialista no pudo generar un diagnóstico válido. "
                    "Revisá el estado de Ollama y reintentá."
                ),
                "warnings": warnings,
                "model": result.model,
            }

        return {
            "status": "completed",
            "specialist": specialist.key,
            "specialists": [specialist.key],
            "report": result.report.model_dump(mode="json"),
            "message": result.report.summary,
            "warnings": warnings,
            "model": result.model,
        }

    async def _run_swarm(self, state: SupervisorState) -> SupervisorState:
        keys = list(state.get("candidates") or [])
        if not keys:
            return await self._unsupported(state)

        logger.debug(
            "Agent swarm started",
            extra={"event": "agent_swarm_started", "specialists": keys},
        )
        request = SpecialistRequest(
            query=state["query"],
            incident_id=state.get("incident_id"),
            client_id=state.get("client_id"),
            attachments=tuple(state.get("attachments") or ()),
            history=tuple(state.get("history") or ()),
            context=state.get("context") or "",
        )

        async def run_one(key: str):
            specialist = self._specialists[key]
            try:
                return key, await specialist.run(request)
            except Exception:  # noqa: BLE001 - one specialist must not abort the swarm
                logger.exception("Swarm specialist failed", extra={"specialist": key})
                return key, None

        outcomes = await asyncio.gather(*(run_one(key) for key in keys))
        reports: list[tuple[str, dict[str, Any]]] = []
        warnings = list(state.get("warnings") or [])
        completed: list[str] = []
        for key, result in outcomes:
            label = self._specialists[key].label
            if result is None or result.status == "failed" or result.report is None:
                warnings.append(f"{label} no pudo generar un diagnóstico válido.")
                continue
            completed.append(key)
            reports.append((label, result.report.model_dump(mode="json")))
            warnings.extend(result.warnings)

        if not reports:
            return {
                "status": "failed",
                "specialist": "orchestrator",
                "specialists": keys,
                "report": None,
                "message": (
                    "Ninguno de los especialistas del swarm pudo generar un diagnóstico "
                    "válido. Revisá el estado de Ollama y reintentá."
                ),
                "warnings": warnings,
                "model": self._settings.ollama_chat_model,
            }

        merged = self._merge_reports(reports)
        return {
            "status": "completed",
            "technology": "orchestrator",
            "technology_label": "Orquestador multiagente",
            "specialist": "orchestrator",
            "specialists": completed,
            "report": merged,
            "message": merged["summary"],
            "warnings": warnings,
            "model": self._settings.ollama_chat_model,
        }

    @staticmethod
    def _merge_reports(reports: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
        def unique(values: list[Any]) -> list[Any]:
            seen: set[str] = set()
            result: list[Any] = []
            for value in values:
                marker = repr(value)
                if marker not in seen:
                    seen.add(marker)
                    result.append(value)
            return result

        merged: dict[str, Any] = {
            "summary": "Consolidado por el orquestador: "
            + " | ".join(f"{label}: {report.get('summary', '')}" for label, report in reports),
            "environment": [],
            "evidence": [],
            "timeline": [],
            "technical_analysis": "\n\n".join(
                f"[{label}] {report.get('technical_analysis', '')}" for label, report in reports
            ),
            "hypotheses": [],
            "related_documentation": [],
            "validation_procedures": [],
            "next_steps": [],
            "additional_information_needed": [],
            "facts": [],
            "not_available": [],
        }
        for label, report in reports:
            for field in (
                "environment",
                "evidence",
                "timeline",
                "related_documentation",
                "validation_procedures",
                "next_steps",
                "additional_information_needed",
                "facts",
                "not_available",
            ):
                merged[field].extend(report.get(field) or [])
            for hypothesis in report.get("hypotheses") or []:
                item = dict(hypothesis)
                item["statement"] = f"[{label}] {item.get('statement', '')}"
                merged["hypotheses"].append(item)
        for field in (
            "environment",
            "evidence",
            "timeline",
            "related_documentation",
            "validation_procedures",
            "next_steps",
            "additional_information_needed",
            "facts",
            "not_available",
            "hypotheses",
        ):
            merged[field] = unique(merged[field])
        return merged

    async def _run_specialist_chat(self, state: SupervisorState) -> SupervisorState:
        technology = state.get("technology")
        specialist = self._specialists.get(technology or "")
        if specialist is None:  # defensive: routing already guarantees this
            return await self._unsupported(state)

        logger.debug(
            "Agent specialist chat started",
            extra={
                "event": "agent_specialist_chat_started",
                "specialist": specialist.key,
                "history_turns": len(state.get("history") or []),
                "context_chars": len(state.get("context") or ""),
            },
        )
        message = await specialist.chat(
            SpecialistRequest(
                query=state["query"],
                incident_id=state.get("incident_id"),
                client_id=state.get("client_id"),
                attachments=tuple(state.get("attachments") or ()),
                history=tuple(state.get("history") or ()),
                context=state.get("context") or "",
            )
        )
        return {
            "status": "completed",
            "specialist": specialist.key,
            "specialists": [specialist.key],
            "report": None,
            "message": message.strip(),
            "warnings": list(state.get("warnings") or []),
            "model": self._settings.ollama_chat_model,
        }

    async def _unsupported(self, state: SupervisorState) -> SupervisorState:
        label = state.get("technology_label")
        supported = ", ".join(self.supported_technologies) or "ninguno"
        if label:
            message = (
                f"Detecté {label}, pero todavía no hay un especialista implementado para "
                f"ese producto. Especialistas disponibles: {supported}."
            )
        else:
            message = (
                "No pude identificar la tecnología de la consulta. Indicá el producto y la "
                f"versión. Especialistas disponibles: {supported}."
            )
        return {
            "status": "unsupported",
            "specialist": None,
            "report": None,
            "message": message,
            "warnings": list(state.get("warnings") or []),
        }

    async def _consolidate(self, state: SupervisorState) -> SupervisorState:
        status = state.get("status") or "failed"
        report = state.get("report")

        if status == "completed" and report is not None:
            evidence = report.get("evidence") or []
            needed = report.get("additional_information_needed") or []
            if not evidence and needed:
                status = "insufficient_information"

        return {"status": status}
