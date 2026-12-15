"""Parsers for JSON, JSONL, CSV and XML.

Structured records keep the full original object in ``message`` (serialized)
so no field is lost. Line numbers refer to the physical line where the record
starts; XML records use the SAX locator.
"""

from __future__ import annotations

import csv
import io
import json
import xml.sax
from typing import Any

from backend.parsers.normalizer import normalize_severity, parse_timestamp
from backend.parsers.types import ParsedEvent

_TIMESTAMP_KEYS = ("timestamp", "@timestamp", "time", "ts", "datetime", "date")
_SEVERITY_KEYS = ("severity", "level", "priority", "severity_text")
_COMPONENT_KEYS = ("component", "module", "logger", "service", "source")
_EVENT_ID_KEYS = ("event_id", "eventid", "event_code")
_RECORD_LIST_KEYS = ("events", "records", "logs", "data", "items")


def _lookup(record: dict[str, Any], keys: tuple[str, ...]) -> Any:
    lowered = {str(key).lower(): value for key, value in record.items()}
    for key in keys:
        if key in lowered and lowered[key] not in (None, ""):
            return lowered[key]
    return None


def _event_from_record(
    record: dict[str, Any],
    *,
    line_number: int,
    source_name: str,
    technology: str,
    format: str,
) -> ParsedEvent:
    raw_timestamp = _lookup(record, _TIMESTAMP_KEYS)
    timestamp, ambiguous = parse_timestamp(
        str(raw_timestamp) if raw_timestamp is not None else None
    )
    severity, severity_raw = normalize_severity(str(_lookup(record, _SEVERITY_KEYS) or "") or None)
    component = _lookup(record, _COMPONENT_KEYS)
    event_id = _lookup(record, _EVENT_ID_KEYS)
    return ParsedEvent(
        source_name=source_name,
        line_number=line_number,
        message=json.dumps(record, ensure_ascii=False, sort_keys=True, default=str),
        technology=technology,
        format=format,
        severity=severity,
        severity_raw=severity_raw,
        timestamp=timestamp,
        original_timestamp=str(raw_timestamp) if raw_timestamp is not None else None,
        timestamp_ambiguous=ambiguous,
        component=str(component) if component is not None else None,
        event_id=str(event_id) if event_id is not None else None,
        extra={"record": record},
    )


def _iter_array(text: str, start: int):
    decoder = json.JSONDecoder()
    index = start
    length = len(text)
    while index < length:
        while index < length and text[index] in " \t\r\n,":
            index += 1
        if index >= length or text[index] == "]":
            return
        value, end = decoder.raw_decode(text, index)
        yield text.count("\n", 0, index) + 1, value
        index = end


def _find_array_start(text: str, key: str) -> int | None:
    marker = f'"{key}"'
    key_index = text.find(marker)
    if key_index < 0:
        return None
    bracket = text.find("[", key_index + len(marker))
    return bracket + 1 if bracket >= 0 else None


def parse_json(text: str, *, source_name: str, technology: str) -> tuple[list[ParsedEvent], int]:
    stripped_start = len(text) - len(text.lstrip())
    document = json.loads(text)
    records: list[tuple[int, dict[str, Any]]] = []

    if isinstance(document, list):
        records = [
            (line, item)
            for line, item in _iter_array(text, stripped_start + 1)
            if isinstance(item, dict)
        ]
    elif isinstance(document, dict):
        for key in _RECORD_LIST_KEYS:
            value = document.get(key)
            if isinstance(value, list):
                start = _find_array_start(text, key)
                if start is not None:
                    records = [
                        (line, item)
                        for line, item in _iter_array(text, start)
                        if isinstance(item, dict)
                    ]
                break
        else:
            records = [(text.count("\n", 0, stripped_start) + 1, document)]
    else:
        raise ValueError("El documento JSON no contiene objetos")

    events = [
        _event_from_record(
            record,
            line_number=line,
            source_name=source_name,
            technology=technology,
            format="json",
        )
        for line, record in records
    ]
    return events, 0


def parse_jsonl(text: str, *, source_name: str, technology: str) -> tuple[list[ParsedEvent], int]:
    events: list[ParsedEvent] = []
    skipped = 0
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            skipped += 1
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSONL inválido en la línea {number}") from exc
        if not isinstance(record, dict):
            raise ValueError(f"JSONL inválido en la línea {number}: se esperaba un objeto")
        events.append(
            _event_from_record(
                record,
                line_number=number,
                source_name=source_name,
                technology=technology,
                format="jsonl",
            )
        )
    return events, skipped


def parse_csv(text: str, *, source_name: str, technology: str) -> tuple[list[ParsedEvent], int]:
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        return [], 0
    events: list[ParsedEvent] = []
    skipped = 0
    for row in reader:
        if not any(cell.strip() for cell in row):
            skipped += 1
            continue
        record = {
            header[index] if index < len(header) and header[index] else f"column_{index + 1}": value
            for index, value in enumerate(row)
        }
        events.append(
            _event_from_record(
                record,
                line_number=reader.line_num,
                source_name=source_name,
                technology=technology,
                format="csv",
            )
        )
    return events, skipped


class _XmlCollector(xml.sax.ContentHandler):
    def __init__(self) -> None:
        super().__init__()
        self._locator: xml.sax.xmlreader.Locator | None = None
        self._depth = 0
        self._current: dict[str, Any] | None = None
        self._text: list[str] = []
        self._line = 0
        self.records: list[tuple[int, dict[str, Any]]] = []

    def setDocumentLocator(self, locator) -> None:  # noqa: N802 - SAX API
        self._locator = locator

    def startElement(self, name, attrs) -> None:  # noqa: N802 - SAX API
        self._depth += 1
        if self._depth == 2:
            self._current = {"tag": name, "attributes": dict(attrs)}
            self._text = []
            self._line = self._locator.getLineNumber() if self._locator else 0

    def characters(self, content) -> None:
        if self._current is not None:
            self._text.append(content)

    def endElement(self, name) -> None:  # noqa: N802 - SAX API
        if self._depth == 2 and self._current is not None:
            self._current["text"] = "".join(self._text).strip()
            self.records.append((self._line, self._current))
            self._current = None
            self._text = []
        self._depth -= 1


def parse_xml(text: str, *, source_name: str, technology: str) -> tuple[list[ParsedEvent], int]:
    if "<!doctype" in text.lower() or "<!entity" in text.lower():
        raise ValueError("El XML contiene DTD o entidades, no permitido")
    collector = _XmlCollector()
    xml.sax.parseString(text, collector)
    events: list[ParsedEvent] = []
    for line, record in collector.records:
        attributes = record.get("attributes") or {}
        merged = {**attributes, "text": record.get("text", "")}
        event = _event_from_record(
            merged,
            line_number=line,
            source_name=source_name,
            technology=technology,
            format="xml",
        )
        events.append(
            ParsedEvent(
                source_name=event.source_name,
                line_number=event.line_number,
                message=f"<{record['tag']}> {event.message}",
                technology=event.technology,
                format=event.format,
                severity=event.severity,
                severity_raw=event.severity_raw,
                timestamp=event.timestamp,
                original_timestamp=event.original_timestamp,
                timestamp_ambiguous=event.timestamp_ambiguous,
                component=event.component,
                event_id=event.event_id,
                extra=event.extra,
            )
        )
    return events, 0
