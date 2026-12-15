"""Deterministic incident context selection for chat."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from backend.analysis.chat_context import _event_line, _select_events
from backend.models.event import IncidentEvent


def make_event(*, line: int, severity: str, message: str) -> IncidentEvent:
    return IncidentEvent(
        id=uuid.uuid4(),
        incident_id=uuid.uuid4(),
        file_id=uuid.uuid4(),
        source_name="agent.log",
        line_number=line,
        original_timestamp="2024-05-01T10:00:00Z",
        timestamp=datetime(2024, 5, 1, 10, 0, tzinfo=UTC),
        timestamp_ambiguous=False,
        component="agent",
        severity=severity,
        severity_raw=severity,
        message=message,
        event_id=None,
        technology="cortex_xdr",
        format="log",
    )


def test_event_line_keeps_source_line_and_original_message():
    line = _event_line(make_event(line=7, severity="error", message="Agent disconnected"))
    assert "[agent.log:7]" in line
    assert "error" in line
    assert "Agent disconnected" in line


def test_event_selection_includes_every_event_when_budget_allows():
    events = [
        make_event(line=1, severity="info", message="started"),
        make_event(line=2, severity="error", message="disconnected"),
    ]
    selected, truncated, included = _select_events(events, 10_000)
    assert truncated is False
    assert included == 2
    assert len(selected) == 2


def test_event_selection_prioritizes_errors_when_budget_is_small():
    events = [
        make_event(line=1, severity="info", message="i" * 100),
        make_event(line=2, severity="error", message="e" * 100),
        make_event(line=3, severity="info", message="j" * 100),
    ]
    selected, truncated, included = _select_events(events, 170)
    assert truncated is True
    assert included == 1
    assert "error" in selected[0]
    assert "Agent" not in selected[0]
