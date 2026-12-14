"""Deterministic analysis payload assembly."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from backend.analysis.event_extractor import EventView
from backend.analysis.service import assemble_payload

BASE = datetime(2024, 5, 1, 10, 0, tzinfo=UTC)


def incident(**overrides):
    data = {"id": uuid.uuid4(), "title": "Cortex XDR agent disconnected", "status": "open"}
    data.update(overrides)
    return SimpleNamespace(**data)


def file_row(**overrides):
    data = {
        "original_filename": "agent.log",
        "detected_format": "log",
        "encoding": "utf-8",
        "technology": "cortex_xdr",
        "event_count": 2,
        "status": "parsed",
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def event(**overrides):
    data = {
        "id": uuid.uuid4(),
        "file_id": uuid.uuid4(),
        "source_name": "agent.log",
        "line_number": 1,
        "timestamp": BASE,
        "original_timestamp": None,
        "timestamp_ambiguous": False,
        "component": "agent",
        "severity": "info",
        "severity_raw": None,
        "message": "started",
        "event_id": None,
        "technology": "cortex_xdr",
        "format": "log",
    }
    data.update(overrides)
    return EventView(**data)


def test_payload_without_events_is_partial_and_explicit():
    payload = assemble_payload(
        incident=incident(),
        client_name="Cliente A",
        files=[],
        events=[],
        severity_counts={},
    )
    assert payload["status"] == "partial"
    assert "No hay eventos normalizados" in " ".join(payload["not_available"])
    assert "No se ejecutó el diagnóstico del especialista" in " ".join(payload["not_available"])
    assert payload["diagnosis"]["hypotheses"] == []


def test_payload_contains_evidence_and_facts():
    events = [
        event(line_number=1, severity="info", message="started"),
        event(
            line_number=2,
            severity="error",
            message="Agent disconnected",
            timestamp=BASE + timedelta(seconds=5),
        ),
    ]
    payload = assemble_payload(
        incident=incident(),
        client_name="Cliente A",
        files=[file_row()],
        events=events,
        severity_counts={"info": 1, "error": 1},
    )
    assert payload["status"] == "completed"
    assert payload["summary"]["events"] == 2
    assert payload["summary"]["time_range"]["start"] == BASE.isoformat()
    assert payload["evidence"][0]["message"] == "Agent disconnected"
    assert payload["evidence"][0]["line"] == 2
    assert any("Distribución por severidad" in fact for fact in payload["facts"])


def test_payload_includes_agent_hypotheses_and_validation():
    report = {
        "hypotheses": [
            {
                "statement": "Pérdida de conectividad",
                "probability": "media",
                "reasoning": "Errores contiguos",
                "validation": "Verificar conectividad del endpoint",
            }
        ]
    }
    payload = assemble_payload(
        incident=incident(),
        client_name="Cliente A",
        files=[file_row()],
        events=[event(severity="error")],
        severity_counts={"error": 1},
        agent_report=report,
        agent_message="Hipótesis preliminar",
    )
    assert payload["diagnosis"]["hypotheses"][0]["statement"] == "Pérdida de conectividad"
    assert payload["diagnosis"]["validation_steps"] == ["Verificar conectividad del endpoint"]
    assert "No se ejecutó el diagnóstico del especialista" not in " ".join(payload["not_available"])


def test_payload_lists_shared_identifiers():
    events = [
        event(source_name="a.log", event_id="EV-1"),
        event(source_name="b.log", event_id="EV-1"),
    ]
    payload = assemble_payload(
        incident=incident(),
        client_name="Cliente A",
        files=[file_row()],
        events=events,
        severity_counts={"info": 2},
    )
    assert payload["shared_identifiers"] == {"EV-1": ["a.log", "b.log"]}
    assert any("EV-1" in fact for fact in payload["facts"])
