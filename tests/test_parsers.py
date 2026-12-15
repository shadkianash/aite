"""Format detection, parsing and normalization tests with synthetic logs."""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from backend.parsers import detector, registry, structured
from backend.parsers.cortex_xdr import detector as cortex_detector
from backend.parsers.normalizer import normalize_severity, parse_timestamp
from backend.parsers.service import parse_bytes

SYNTHETIC_LOG = """2024-05-01T10:00:00Z INFO component=agent Cortex XDR agent started
2024-05-01T10:00:05Z ERROR component=agent Cortex XDR agent disconnected event_id=EV-1
2024-05-01T10:00:06Z WARNING component=upload Upload queue delayed
"""


def test_detect_encoding_handles_bom_and_utf8():
    assert detector.detect_encoding(b"texto") == "utf-8"
    assert detector.detect_encoding("texto".encode("utf-8-sig")) == "utf-8-sig"
    assert detector.detect_encoding("ñ".encode("cp1252")) in {"cp1252", "latin-1"}


def test_detect_format_recognizes_structures():
    assert detector.detect_format("a.log", SYNTHETIC_LOG.encode()) == "log"
    assert detector.detect_format("a.json", b'{"a": 1}') == "json"
    assert detector.detect_format("a.jsonl", b'{"a": 1}\n{"a": 2}\n') == "jsonl"
    assert detector.detect_format("a.csv", b"time,msg\n1,hello\n2,bye\n") == "csv"
    assert detector.detect_format("a.xml", b"<root><event/></root>") == "xml"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("inner.log", SYNTHETIC_LOG)
    assert detector.detect_format("a.zip", buffer.getvalue()) == "zip"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("ERROR", "error"), ("warn", "warning"), ("FATAL", "critical"), ("trace", "debug")],
)
def test_severity_normalization(raw, expected):
    severity, original = normalize_severity(raw)
    assert severity == expected
    assert original == raw


def test_severity_unknown_is_not_invented():
    assert normalize_severity("nivel-7")[0] == "unknown"
    assert normalize_severity(None) == ("unknown", None)


def test_timestamp_parsing():
    aware, ambiguous = parse_timestamp("2024-05-01T10:00:00Z")
    assert aware is not None and aware.tzinfo is not None
    assert ambiguous is False

    naive, ambiguous = parse_timestamp("2024-05-01 10:00:00")
    assert naive is not None
    assert ambiguous is True

    numeric, ambiguous = parse_timestamp("01/02/2024 03:04:05")
    assert numeric is not None
    assert ambiguous is True

    assert parse_timestamp("ayer") == (None, False)


def test_line_parser_keeps_original_message_and_line_numbers():
    result = parse_bytes(SYNTHETIC_LOG.encode(), "agent.log")
    assert result.detection.technology == "cortex_xdr"
    assert result.detection.format == "log"
    assert len(result.events) == 3
    first, second, _ = result.events
    assert first.line_number == 1
    assert first.message.startswith("2024-05-01T10:00:00Z INFO")
    assert first.severity == "info"
    assert first.component == "agent"
    assert second.line_number == 2
    assert second.severity == "error"
    assert second.event_id == "EV-1"


def test_event_ids_are_not_invented():
    result = parse_bytes(b"2024-05-01T10:00:00Z ERROR algo fallo", "plain.log")
    assert result.events[0].event_id is None
    assert result.events[0].component is None


def test_technology_detection_requires_explicit_marker():
    assert cortex_detector.detect("Cortex XDR agent disconnected") is True
    assert cortex_detector.detect("generic agent disconnected") is False
    assert registry.detect_technology("generic text") == "generic"
    assert registry.detect_technology("x", hint="cortex_xdr") == "cortex_xdr"


def test_json_array_line_numbers_and_fields():
    document = [
        {"timestamp": "2024-05-01T10:00:00Z", "level": "error", "message": "a"},
        {"timestamp": "2024-05-01T10:00:01Z", "level": "info", "message": "b"},
    ]
    text = json.dumps(document, indent=2)
    result = parse_bytes(text.encode(), "events.json")
    assert result.detection.format == "json"
    assert len(result.events) == 2
    assert result.events[0].line_number == 2
    assert result.events[1].line_number == 7
    assert result.events[0].severity == "error"
    assert json.loads(result.events[0].message)["message"] == "a"


def test_jsonl_and_csv_line_numbers():
    jsonl = (
        b'{"timestamp":"2024-05-01T10:00:00Z","severity":"warn","message":"a"}\n'
        b'\n{"message":"b"}\n'
    )
    result = parse_bytes(jsonl, "events.jsonl")
    assert [event.line_number for event in result.events] == [1, 3]
    assert result.skipped_lines == 1

    csv_text = b"timestamp,severity,message\n2024-05-01T10:00:00Z,error,boom\n"
    result = parse_bytes(csv_text, "events.csv")
    assert result.events[0].line_number == 2
    assert result.events[0].severity == "error"


def test_xml_parsing_uses_line_numbers_and_rejects_dtd():
    xml_text = """<events>
  <event timestamp="2024-05-01T10:00:00Z" severity="error">boom</event>
</events>
"""
    result = parse_bytes(xml_text.encode(), "events.xml")
    assert result.detection.format == "xml"
    assert result.events[0].line_number == 2
    assert result.events[0].severity == "error"

    with pytest.raises(ValueError):
        structured.parse_xml(
            '<!DOCTYPE x [<!ENTITY y "z">]><x/>', source_name="x.xml", technology="generic"
        )


def test_invalid_json_falls_back_to_line_parser():
    result = parse_bytes(b"{not valid json\n", "broken.json")
    assert result.detection.format == "log"
    assert result.events[0].message == "{not valid json"


def test_zip_members_are_parsed_with_source_names():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("one.log", "2024-05-01T10:00:00Z ERROR Cortex XDR agent down\n")
        archive.writestr("two.txt", "2024-05-01T10:00:01Z INFO Cortex XDR recovered\n")
    result = parse_bytes(buffer.getvalue(), "bundle.zip")
    assert result.detection.format == "zip"
    assert {event.source_name for event in result.events} == {
        "bundle.zip!one.log",
        "bundle.zip!two.txt",
    }


def test_event_cap_truncates_without_losing_track():
    lines = "\n".join(f"2024-05-01T10:00:00Z INFO line {index}" for index in range(10))
    result = parse_bytes(lines.encode(), "many.log", max_events=4)
    assert len(result.events) == 4
    assert result.truncated is True
    assert result.skipped_lines == 6
