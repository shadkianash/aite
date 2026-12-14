"""Event correlation.

Correlation only states observed relationships (shared identifiers, shared
components, temporal proximity). It never claims that one event caused another.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from backend.analysis.event_extractor import EventView

ERROR_SEVERITIES = {"critical", "error"}


@dataclass(frozen=True, slots=True)
class CorrelationGroup:
    kind: str
    reason: str
    events: tuple[EventView, ...]


def correlate(events: list[EventView], *, window_seconds: int = 120) -> list[CorrelationGroup]:
    """Group related events without asserting causality."""
    groups: list[CorrelationGroup] = []
    paired: set[frozenset[int]] = set()

    by_event_id: dict[str, list[int]] = {}
    for index, event in enumerate(events):
        if event.event_id:
            by_event_id.setdefault(event.event_id, []).append(index)
    for event_id, indices in by_event_id.items():
        if len(indices) < 2:
            continue
        involved = [events[index] for index in indices]
        if len({event.source_name for event in involved}) < 2:
            continue
        groups.append(
            CorrelationGroup(
                kind="shared_event_id",
                reason=f"Identificador de evento compartido: {event_id}.",
                events=tuple(involved),
            )
        )
        for left in indices:
            for right in indices:
                if left < right:
                    paired.add(frozenset({left, right}))

    by_component: dict[str, list[int]] = {}
    for index, event in enumerate(events):
        if event.component:
            by_component.setdefault(event.component.lower(), []).append(index)
    for component, indices in by_component.items():
        timed = [index for index in indices if events[index].timestamp is not None]
        timed.sort(key=lambda index: events[index].timestamp)  # type: ignore[arg-type,return-value]
        for position, left_index in enumerate(timed):
            left = events[left_index]
            related = [left_index]
            for right_index in timed[position + 1 :]:
                right = events[right_index]
                if right.timestamp - left.timestamp > timedelta(seconds=window_seconds):  # type: ignore[operator]
                    break
                if frozenset({left_index, right_index}) in paired:
                    continue
                related.append(right_index)
            if len(related) < 2 or len({events[index].source_name for index in related}) < 2:
                continue
            groups.append(
                CorrelationGroup(
                    kind="same_component_window",
                    reason=(
                        f"Eventos del componente '{component}' separados por menos de "
                        f"{window_seconds} s entre archivos distintos."
                    ),
                    events=tuple(events[index] for index in related),
                )
            )
            for left in related:
                for right in related:
                    if left < right:
                        paired.add(frozenset({left, right}))

    sequence: list[EventView] = []
    for event in sorted(
        (event for event in events if event.timestamp is not None),
        key=lambda event: event.timestamp,  # type: ignore[arg-type,return-value]
    ):
        if event.severity in ERROR_SEVERITIES:
            gap = (
                event.timestamp - sequence[-1].timestamp  # type: ignore[operator]
                if sequence
                else timedelta(0)
            )
            if sequence and gap > timedelta(seconds=window_seconds):
                if len(sequence) >= 2:
                    groups.append(_sequence_group(sequence, window_seconds))
                sequence = []
            sequence.append(event)
        elif sequence:
            if len(sequence) >= 2:
                groups.append(_sequence_group(sequence, window_seconds))
            sequence = []
    if len(sequence) >= 2:
        groups.append(_sequence_group(sequence, window_seconds))

    return groups


def _sequence_group(sequence: list[EventView], window_seconds: int) -> CorrelationGroup:
    return CorrelationGroup(
        kind="error_sequence",
        reason=(
            f"Secuencia de {len(sequence)} errores separados por menos de " f"{window_seconds} s."
        ),
        events=tuple(sequence),
    )


def shared_identifiers(events: list[EventView]) -> dict[str, list[str]]:
    """Map event identifiers to the files where they appear."""
    result: dict[str, set[str]] = {}
    for event in events:
        if event.event_id:
            result.setdefault(event.event_id, set()).add(event.source_name)
    return {event_id: sorted(sources) for event_id, sources in result.items() if len(sources) > 1}


def time_range(events: list[EventView]) -> tuple[datetime | None, datetime | None]:
    timestamps = [event.timestamp for event in events if event.timestamp is not None]
    if not timestamps:
        return None, None
    return min(timestamps), max(timestamps)
