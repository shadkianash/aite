"""Incident analysis orchestration.

Deterministic steps (extraction, timeline, correlation) always run. Document
retrieval and the LLM specialist are optional and their failures never break
the analysis; they are reported as unavailable information.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.agents.supervisor import Supervisor, SupervisorRequest
from backend.analysis.correlation import correlate, shared_identifiers, time_range
from backend.analysis.event_extractor import EventView, load_events, select_errors
from backend.analysis.timeline import build_timeline, timestamp_inconsistencies
from backend.core.clients.llm import LLMConfigurationError, LLMResponseError, LLMUnavailableError
from backend.knowledge.retrieval import KnowledgeRetriever
from backend.models.event import IncidentAnalysis
from backend.models.incident import Incident, IncidentFile

logger = logging.getLogger(__name__)

MAX_TIMELINE_ENTRIES = 500


@dataclass(frozen=True, slots=True)
class AnalysisOptions:
    include_agent: bool = False
    version: str | None = None
    retrieval_limit: int = 5


@dataclass
class AnalysisOutcome:
    payload: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def event_ref(event: EventView) -> dict[str, Any]:
    return {
        "file_id": str(event.file_id),
        "source": event.source_name,
        "line": event.line_number,
        "timestamp": _iso(event.timestamp),
        "original_timestamp": event.original_timestamp,
        "timestamp_ambiguous": event.timestamp_ambiguous,
        "severity": event.severity,
        "severity_raw": event.severity_raw,
        "component": event.component,
        "event_id": event.event_id,
        "message": event.message,
    }


def build_query(incident: Incident, events: list[EventView]) -> str:
    parts = [incident.title]
    seen: set[str] = set()
    for event in select_errors(events, limit=5):
        if event.message not in seen:
            seen.add(event.message)
            parts.append(event.message)
    return "\n".join(parts)[:4000]


def assemble_payload(
    *,
    incident: Incident,
    client_name: str,
    files: list[IncidentFile],
    events: list[EventView],
    severity_counts: dict[str, int],
    documentation: list[dict[str, Any]] | None = None,
    agent_report: dict[str, Any] | None = None,
    agent_message: str | None = None,
    agent_specialist: str | None = None,
    agent_specialists: tuple[str, ...] = (),
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    start, end = time_range(events)
    timeline = build_timeline(events)
    correlations = correlate(events)
    inconsistencies = timestamp_inconsistencies(events)
    evidence = select_errors(events, limit=25)
    identifiers = shared_identifiers(events)

    facts: list[str] = [
        f"Se procesaron {len(files)} archivo(s) y {len(events)} evento(s) normalizado(s).",
    ]
    if severity_counts:
        counts = ", ".join(
            f"{severity}: {count}" for severity, count in sorted(severity_counts.items())
        )
        facts.append(f"Distribución por severidad: {counts}.")
    if start and end:
        facts.append(f"Rango temporal observado: {start.isoformat()} a {end.isoformat()}.")
    if identifiers:
        facts.append(
            "Identificadores de evento presentes en más de un archivo: "
            + ", ".join(sorted(identifiers))
            + "."
        )
    if inconsistencies:
        facts.append(f"Se detectaron {len(inconsistencies)} inconsistencia(s) temporal(es).")

    not_available: list[str] = []
    if not events:
        not_available.append("No hay eventos normalizados para analizar.")
    if not any(event.timestamp for event in events):
        not_available.append("Ningún evento tiene timestamp reconocible.")
    if not documentation:
        not_available.append("No se recuperó documentación aprobada para este incidente.")
    if agent_report is None:
        not_available.append("No se ejecutó el diagnóstico del especialista.")

    hypotheses = list((agent_report or {}).get("hypotheses") or [])
    validation_steps = [
        hypothesis.get("validation")
        for hypothesis in hypotheses
        if isinstance(hypothesis, dict) and hypothesis.get("validation")
    ]
    next_steps = [
        "Revisar las evidencias listadas y confirmar que corresponden al incidente.",
    ]
    if documentation:
        next_steps.append("Contrastar las hipótesis con la documentación recuperada.")
    if not_available:
        next_steps.append("Adjuntar la información faltante cuando esté disponible.")
    next_steps.append("Validar el diagnóstico antes de aplicar cambios en producción.")

    technologies = sorted({event.technology for event in events})
    formats = sorted({event.format for event in events})
    encodings = sorted({file.encoding for file in files if file.encoding})
    sources = sorted({event.source_name for event in events})

    return {
        "incident": {
            "id": str(incident.id),
            "title": incident.title,
            "client": client_name,
            "status": incident.status,
        },
        "generated_at": datetime.now(UTC).isoformat(),
        "status": "completed" if events else "partial",
        "summary": {
            "files": len(files),
            "events": len(events),
            "by_severity": severity_counts,
            "technologies": technologies,
            "formats": formats,
            "sources": sources,
            "time_range": {"start": _iso(start), "end": _iso(end)},
            "ambiguous_timestamps": sum(1 for event in events if event.timestamp_ambiguous),
        },
        "environment": {
            "technologies": technologies,
            "formats": formats,
            "encodings": encodings,
            "files": [
                {
                    "name": file.original_filename,
                    "format": file.detected_format,
                    "encoding": file.encoding,
                    "technology": file.technology,
                    "events": file.event_count,
                    "status": file.status,
                }
                for file in files
            ],
        },
        "facts": facts,
        "evidence": [event_ref(event) for event in evidence],
        "timeline": [
            {
                "timestamp": _iso(entry.timestamp),
                "file_id": str(entry.file_id),
                "source": entry.source_name,
                "line": entry.line_number,
                "severity": entry.severity,
                "component": entry.component,
                "event_id": entry.event_id,
                "message": entry.message,
                "timestamp_ambiguous": entry.timestamp_ambiguous,
            }
            for entry in timeline[:MAX_TIMELINE_ENTRIES]
        ],
        "timeline_truncated": len(timeline) > MAX_TIMELINE_ENTRIES,
        "correlations": [
            {
                "kind": group.kind,
                "reason": group.reason,
                "events": [event_ref(event) for event in group.events],
            }
            for group in correlations
        ],
        "shared_identifiers": identifiers,
        "inconsistencies": inconsistencies,
        "documentation": documentation or [],
        "diagnosis": {
            "message": agent_message,
            "specialist": agent_specialist,
            "specialists": list(agent_specialists),
            "hypotheses": hypotheses,
            "validation_steps": validation_steps,
        },
        "next_steps": next_steps,
        "not_available": not_available,
        "warnings": warnings or [],
    }


async def build_analysis(
    session: AsyncSession,
    *,
    incident: Incident,
    client_name: str,
    retriever: KnowledgeRetriever | None = None,
    supervisor: Supervisor | None = None,
    options: AnalysisOptions | None = None,
) -> AnalysisOutcome:
    options = options or AnalysisOptions()
    warnings: list[str] = []

    files = list(
        (
            await session.scalars(
                select(IncidentFile)
                .where(IncidentFile.incident_id == incident.id)
                .order_by(IncidentFile.created_at)
            )
        ).all()
    )
    events = await load_events(session, incident.id)
    counts: dict[str, int] = {}
    for event in events:
        counts[event.severity] = counts.get(event.severity, 0) + 1

    documentation: list[dict[str, Any]] = []
    if retriever is not None and (incident.title or events):
        try:
            chunks = await retriever.search(
                build_query(incident, events),
                technology=_technology(events),
                version=options.version,
                limit=options.retrieval_limit,
            )
            documentation = [
                {
                    "collection": chunk.collection,
                    "score": round(chunk.score, 4),
                    "text": chunk.text,
                    "metadata": chunk.metadata,
                }
                for chunk in chunks
            ]
        except (LLMConfigurationError, LLMUnavailableError, LLMResponseError) as exc:
            warnings.append(f"Búsqueda documental no disponible: {type(exc).__name__}.")
        except Exception as exc:  # noqa: BLE001 - analysis must not fail on retrieval
            logger.warning("Retrieval failed", extra={"error": str(exc)})
            warnings.append("Búsqueda documental no disponible.")

    agent_report: dict[str, Any] | None = None
    agent_message: str | None = None
    agent_specialist: str | None = None
    agent_specialists: tuple[str, ...] = ()
    if options.include_agent and supervisor is not None:
        try:
            outcome = await supervisor.handle(
                SupervisorRequest(
                    query=build_query(incident, events),
                    incident_id=str(incident.id),
                    client_id=str(incident.client_id),
                    attachments=tuple(file.original_filename for file in files),
                )
            )
            agent_report = outcome.report
            agent_message = outcome.message
            agent_specialist = outcome.specialist
            agent_specialists = outcome.specialists
            warnings.extend(outcome.warnings)
        except (LLMConfigurationError, LLMUnavailableError, LLMResponseError) as exc:
            warnings.append(f"El especialista no pudo ejecutarse: {type(exc).__name__}.")

    payload = assemble_payload(
        incident=incident,
        client_name=client_name,
        files=files,
        events=events,
        severity_counts=counts,
        documentation=documentation,
        agent_report=agent_report,
        agent_message=agent_message,
        agent_specialist=agent_specialist,
        agent_specialists=agent_specialists,
        warnings=warnings,
    )

    snapshot = IncidentAnalysis(incident_id=incident.id, payload=payload)
    session.add(snapshot)
    incident.status = "analyzed"
    return AnalysisOutcome(payload=payload, warnings=warnings)


def _technology(events: list[EventView]) -> str:
    technologies = {event.technology for event in events if event.technology != "generic"}
    return sorted(technologies)[0] if technologies else "cortex_xdr"
