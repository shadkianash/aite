"""Build the verified context used by the incident chat.

The chat receives a deterministic digest of every normalized event. Statistics
and file summaries always cover the complete incident; the event transcript is
bounded by ``AGENT_MAX_CONTEXT_CHARS`` and says explicitly when it was cut.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.event import IncidentAnalysis, IncidentEvent
from backend.models.incident import Incident, IncidentFile

MAX_EVENT_MESSAGE_CHARS = 600


@dataclass(frozen=True, slots=True)
class IncidentChatContext:
    text: str
    events_total: int
    events_included: int
    files_total: int
    truncated: bool


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value else "sin timestamp"


def _event_line(event: IncidentEvent) -> str:
    message = " ".join(event.message.splitlines())[:MAX_EVENT_MESSAGE_CHARS]
    if len(event.message) > MAX_EVENT_MESSAGE_CHARS:
        message += " …"
    details = [
        f"[{event.source_name}:{event.line_number}]",
        _iso(event.timestamp),
        str(event.severity or "unknown"),
        str(event.component or "sin componente"),
    ]
    if event.event_id:
        details.append(f"event_id={event.event_id}")
    return " | ".join([*details, message])


def _select_events(events: list[IncidentEvent], budget: int) -> tuple[list[str], bool, int]:
    lines = [_event_line(event) for event in events]
    if sum(len(line) + 1 for line in lines) <= budget:
        return lines, False, len(lines)

    selected: list[str] = []
    selected_indexes: set[int] = set()
    used = 0
    for index, event in enumerate(events):
        if event.severity not in {"error", "critical", "warning"}:
            continue
        line = lines[index]
        if used + len(line) + 1 > budget:
            break
        selected.append(line)
        selected_indexes.add(index)
        used += len(line) + 1
    for index, line in enumerate(lines):
        if index in selected_indexes:
            continue
        if used + len(line) + 1 > budget:
            break
        selected.append(line)
        selected_indexes.add(index)
        used += len(line) + 1
    ordered = [lines[index] for index in sorted(selected_indexes)]
    return ordered, True, len(ordered)


async def build_chat_context(
    session: AsyncSession,
    *,
    incident: Incident,
    client_name: str,
    max_chars: int,
) -> IncidentChatContext:
    files = list(
        (
            await session.scalars(
                select(IncidentFile)
                .where(IncidentFile.incident_id == incident.id)
                .order_by(IncidentFile.created_at)
            )
        ).all()
    )
    events = list(
        (
            await session.scalars(
                select(IncidentEvent)
                .where(IncidentEvent.incident_id == incident.id)
                .order_by(
                    IncidentEvent.timestamp.asc().nulls_last(),
                    IncidentEvent.source_name,
                    IncidentEvent.line_number,
                )
            )
        ).all()
    )
    snapshot = await session.scalar(
        select(IncidentAnalysis)
        .where(IncidentAnalysis.incident_id == incident.id)
        .order_by(IncidentAnalysis.created_at.desc())
        .limit(1)
    )

    severity = Counter(event.severity for event in events)
    components = Counter(event.component for event in events if event.component)
    technologies = sorted({event.technology for event in events})
    formats = sorted({event.format for event in events})
    identifiers = sorted({event.event_id for event in events if event.event_id})
    timestamps = [event.timestamp for event in events if event.timestamp]
    start = min(timestamps) if timestamps else None
    end = max(timestamps) if timestamps else None

    header = [
        "INCIDENTE",
        f"- id: {incident.id}",
        f"- título: {incident.title}",
        f"- cliente: {client_name}",
        f"- estado: {incident.status}",
        "",
        "RESUMEN GLOBAL (calculado sobre todos los eventos)",
        f"- archivos: {len(files)}",
        f"- eventos normalizados: {len(events)}",
        f"- rango temporal: {_iso(start)} → {_iso(end)}",
        f"- tecnologías: {', '.join(technologies) or 'no disponible'}",
        f"- formatos: {', '.join(formats) or 'no disponible'}",
        "- severidades: "
        + (", ".join(f"{name}={count}" for name, count in sorted(severity.items())) or "ninguna"),
        "- componentes: "
        + (", ".join(f"{name}={count}" for name, count in components.most_common(20)) or "ninguno"),
        f"- identificadores de evento: {', '.join(identifiers[:50]) or 'ninguno'}",
        "",
        "ARCHIVOS",
    ]
    if files:
        header.extend(
            f"- {item.original_filename} | formato={item.detected_format or '?'} | "
            f"encoding={item.encoding or '?'} | tecnología={item.technology or '?'} | "
            f"eventos={item.event_count} | estado={item.status}"
            for item in files
        )
    else:
        header.append("- Sin archivos cargados.")

    if snapshot is not None and isinstance(snapshot.payload, dict):
        payload: dict[str, Any] = snapshot.payload
        facts = payload.get("facts") or []
        diagnosis = payload.get("diagnosis") or {}
        hypotheses = diagnosis.get("hypotheses") or []
        header.extend(["", "ANÁLISIS PREVIO (hechos e hipótesis, no causas confirmadas)"])
        header.extend(f"- hecho: {item}" for item in facts[:20])
        header.extend(
            f"- hipótesis ({item.get('probability', '?')}): {item.get('statement', '')}"
            for item in hypotheses[:10]
            if isinstance(item, dict)
        )
        if not facts and not hypotheses:
            header.append("- El análisis previo no contiene hechos ni hipótesis.")

    header.extend(["", "EVENTOS (transcripción acotada por presupuesto)"])
    prefix = "\n".join(header) + "\n"
    remaining = max(max_chars - len(prefix), 1000)
    selected, truncated, included = _select_events(events, remaining)
    if not events:
        selected = ["- No hay eventos normalizados."]
    if truncated:
        selected.append(
            f"- Contexto truncado: se muestran {included} de {len(events)} eventos. "
            "El resumen global sí incluye todos."
        )

    text = prefix + "\n".join(selected)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n... (contexto truncado)"
        truncated = True
    return IncidentChatContext(
        text=text,
        events_total=len(events),
        events_included=included,
        files_total=len(files),
        truncated=truncated,
    )
