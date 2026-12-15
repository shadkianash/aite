"""Load normalized events for analysis."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.event import IncidentEvent


@dataclass(frozen=True, slots=True)
class EventView:
    id: uuid.UUID
    file_id: uuid.UUID
    source_name: str
    line_number: int
    timestamp: datetime | None
    original_timestamp: str | None
    timestamp_ambiguous: bool
    component: str | None
    severity: str
    severity_raw: str | None
    message: str
    event_id: str | None
    technology: str
    format: str


def to_view(event: IncidentEvent) -> EventView:
    return EventView(
        id=event.id,
        file_id=event.file_id,
        source_name=event.source_name,
        line_number=event.line_number,
        timestamp=event.timestamp,
        original_timestamp=event.original_timestamp,
        timestamp_ambiguous=event.timestamp_ambiguous,
        component=event.component,
        severity=event.severity,
        severity_raw=event.severity_raw,
        message=event.message,
        event_id=event.event_id,
        technology=event.technology,
        format=event.format,
    )


async def load_events(
    session: AsyncSession,
    incident_id: uuid.UUID,
    *,
    limit: int | None = None,
) -> list[EventView]:
    """Return events ordered by timestamp, then source and line."""
    stmt = (
        select(IncidentEvent)
        .where(IncidentEvent.incident_id == incident_id)
        .order_by(
            IncidentEvent.timestamp.asc().nulls_last(),
            IncidentEvent.source_name.asc(),
            IncidentEvent.line_number.asc(),
        )
    )
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = (await session.scalars(stmt)).all()
    return [to_view(row) for row in rows]


async def severity_counts(session: AsyncSession, incident_id: uuid.UUID) -> dict[str, int]:
    stmt = (
        select(IncidentEvent.severity, func.count())
        .where(IncidentEvent.incident_id == incident_id)
        .group_by(IncidentEvent.severity)
    )
    rows = (await session.execute(stmt)).all()
    return {severity: count for severity, count in rows}


def select_errors(events: list[EventView], *, limit: int = 50) -> list[EventView]:
    """Pick the most relevant error events, newest first, without inventing data."""
    interesting = {"critical", "error"}
    selected = [event for event in events if event.severity in interesting]
    if len(selected) < limit:
        selected.extend(
            event for event in events if event.severity == "warning" and event not in selected
        )
    return selected[-limit:] if len(selected) > limit else selected
