"""Chronological ordering and timestamp consistency checks."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from backend.analysis.event_extractor import EventView


@dataclass(frozen=True, slots=True)
class TimelineEntry:
    timestamp: datetime | None
    file_id: uuid.UUID
    source_name: str
    line_number: int
    severity: str
    component: str | None
    event_id: str | None
    message: str
    timestamp_ambiguous: bool


def build_timeline(events: list[EventView]) -> list[TimelineEntry]:
    """Sort events chronologically; undated events go last, never dropped."""
    ordered = sorted(
        events,
        key=lambda event: (
            event.timestamp is None,
            event.timestamp or datetime.min.replace(tzinfo=UTC),
            event.source_name,
            event.line_number,
        ),
    )
    return [
        TimelineEntry(
            timestamp=event.timestamp,
            file_id=event.file_id,
            source_name=event.source_name,
            line_number=event.line_number,
            severity=event.severity,
            component=event.component,
            event_id=event.event_id,
            message=event.message,
            timestamp_ambiguous=event.timestamp_ambiguous,
        )
        for event in ordered
    ]


def timestamp_inconsistencies(
    events: list[EventView], *, now: datetime | None = None
) -> list[dict[str, str]]:
    """Detect ordering and timezone issues; never infer causality."""
    issues: list[dict[str, str]] = []
    current = now or datetime.now(UTC)

    ambiguous_sources = sorted({event.source_name for event in events if event.timestamp_ambiguous})
    for source in ambiguous_sources:
        issues.append(
            {
                "kind": "ambiguous_timestamp",
                "source": source,
                "detail": (
                    "El archivo contiene timestamps sin zona horaria o con orden "
                    "día/mes ambiguo; se asumió UTC."
                ),
            }
        )

    undated = sorted({event.source_name for event in events if event.timestamp is None})
    for source in undated:
        issues.append(
            {
                "kind": "missing_timestamp",
                "source": source,
                "detail": "Hay eventos sin timestamp reconocible.",
            }
        )

    by_source: dict[str, list[EventView]] = {}
    for event in events:
        by_source.setdefault(event.source_name, []).append(event)
    for source, source_events in by_source.items():
        previous: datetime | None = None
        for event in sorted(source_events, key=lambda item: item.line_number):
            if event.timestamp is None:
                continue
            if previous is not None and event.timestamp < previous - timedelta(seconds=1):
                issues.append(
                    {
                        "kind": "out_of_order",
                        "source": source,
                        "detail": (
                            "Los timestamps retroceden respecto del orden de línea; "
                            "puede haber relojes desincronizados o líneas mezcladas."
                        ),
                    }
                )
                break
            previous = event.timestamp

    future_limit = current + timedelta(days=1)
    for event in events:
        if event.timestamp and event.timestamp > future_limit:
            issues.append(
                {
                    "kind": "future_timestamp",
                    "source": event.source_name,
                    "detail": (
                        "Timestamp posterior a la fecha actual: " f"{event.timestamp.isoformat()}."
                    ),
                }
            )
            break
    return issues
