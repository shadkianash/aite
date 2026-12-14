"""Timeline, correlation and inconsistency tests over synthetic events."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from backend.analysis.correlation import correlate, shared_identifiers, time_range
from backend.analysis.event_extractor import EventView
from backend.analysis.timeline import build_timeline, timestamp_inconsistencies

BASE = datetime(2024, 5, 1, 10, 0, tzinfo=UTC)
_UNSET = object()


def event(
    *,
    source: str = "a.log",
    line: int = 1,
    seconds: int = 0,
    severity: str = "info",
    component: str | None = None,
    event_id: str | None = None,
    message: str = "event",
    timestamp: datetime | None | object = _UNSET,
    ambiguous: bool = False,
) -> EventView:
    return EventView(
        id=uuid.uuid4(),
        file_id=uuid.uuid4(),
        source_name=source,
        line_number=line,
        timestamp=(BASE + timedelta(seconds=seconds) if timestamp is _UNSET else timestamp),
        original_timestamp=None,
        timestamp_ambiguous=ambiguous,
        component=component,
        severity=severity,
        severity_raw=None,
        message=message,
        event_id=event_id,
        technology="cortex_xdr",
        format="log",
    )


def test_shared_event_id_groups_across_files():
    groups = correlate(
        [
            event(source="a.log", event_id="EV-9"),
            event(source="b.log", event_id="EV-9", seconds=5),
        ]
    )
    assert any(group.kind == "shared_event_id" for group in groups)
    assert shared_identifiers(
        [
            event(source="a.log", event_id="EV-9"),
            event(source="b.log", event_id="EV-9"),
        ]
    ) == {"EV-9": ["a.log", "b.log"]}


def test_same_id_in_one_file_is_not_correlated():
    groups = correlate(
        [
            event(source="a.log", line=1, event_id="EV-1"),
            event(source="a.log", line=2, event_id="EV-1"),
        ]
    )
    assert groups == []


def test_same_component_within_window_across_files():
    groups = correlate(
        [
            event(source="a.log", component="agent", seconds=0),
            event(source="b.log", component="agent", seconds=30),
        ]
    )
    assert any(group.kind == "same_component_window" for group in groups)


def test_component_outside_window_is_not_grouped():
    groups = correlate(
        [
            event(source="a.log", component="agent", seconds=0),
            event(source="b.log", component="agent", seconds=600),
        ],
        window_seconds=120,
    )
    assert groups == []


def test_error_sequence_detection():
    groups = correlate(
        [
            event(source="a.log", seconds=0, severity="error"),
            event(source="a.log", seconds=10, severity="critical"),
            event(source="a.log", seconds=20, severity="warning"),
        ]
    )
    assert any(group.kind == "error_sequence" for group in groups)


def test_correlation_does_not_claim_causality():
    groups = correlate(
        [
            event(source="a.log", component="agent", seconds=0, severity="error"),
            event(source="b.log", component="agent", seconds=5, severity="error"),
        ]
    )
    assert groups
    assert all("caus" not in group.reason.lower() for group in groups)


def test_timeline_orders_and_keeps_undated_events():
    timeline = build_timeline(
        [
            event(source="a.log", line=1, seconds=10),
            event(source="b.log", line=2, timestamp=None),
            event(source="c.log", line=3, seconds=0),
        ]
    )
    assert [entry.source_name for entry in timeline] == ["c.log", "a.log", "b.log"]


def test_timestamp_inconsistencies():
    events = [
        event(source="a.log", line=1, seconds=10, ambiguous=True),
        event(source="a.log", line=2, seconds=0),
        event(source="b.log", line=1, timestamp=None),
        event(source="c.log", line=1, timestamp=datetime(2999, 1, 1, tzinfo=UTC)),
    ]
    kinds = {issue["kind"] for issue in timestamp_inconsistencies(events)}
    assert {"ambiguous_timestamp", "out_of_order", "missing_timestamp", "future_timestamp"} <= kinds


def test_time_range_ignores_undated_events():
    start, end = time_range([event(seconds=5), event(timestamp=None), event(seconds=1)])
    assert start == BASE + timedelta(seconds=1)
    assert end == BASE + timedelta(seconds=5)
