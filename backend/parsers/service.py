"""Parsing service: detection, decoding, dispatch and event caps."""

from __future__ import annotations

import xml.sax
from dataclasses import replace

from backend.core.files import inspect_archive
from backend.parsers import detector, registry, structured
from backend.parsers.types import FileDetection, ParsedEvent, ParseResult

MAX_EVENTS_PER_FILE = 200_000


def _parse_text(
    text: str,
    *,
    filename: str,
    technology_hint: str | None,
    format: str,
) -> tuple[list[ParsedEvent], int, str, str]:
    technology = registry.detect_technology(text, filename, technology_hint)
    spec = registry.get_spec(technology)
    if format in {"json", "jsonl", "csv", "xml"}:
        parser = {
            "json": structured.parse_json,
            "jsonl": structured.parse_jsonl,
            "csv": structured.parse_csv,
            "xml": structured.parse_xml,
        }[format]
        try:
            events, skipped = parser(text, source_name=filename, technology=technology)
        except (ValueError, xml.sax.SAXException):
            events, skipped = spec.parse_lines(text, source_name=filename)
            return events, skipped, technology, "log"
        return events, skipped, technology, format
    events, skipped = spec.parse_lines(text, source_name=filename)
    return events, skipped, technology, "log"


def parse_bytes(
    data: bytes,
    filename: str,
    *,
    technology_hint: str | None = None,
    max_uncompressed_bytes: int = 500 * 1024 * 1024,
    max_compression_ratio: int = 100,
    max_events: int = MAX_EVENTS_PER_FILE,
) -> ParseResult:
    """Parse one uploaded file (or ZIP) into normalized events."""
    encoding = detector.detect_encoding(data[:65536])
    format = detector.detect_format(filename, data[:65536])

    if format == "zip":
        members = inspect_archive(
            data,
            max_uncompressed_bytes=max_uncompressed_bytes,
            max_compression_ratio=max_compression_ratio,
        )
        events: list[ParsedEvent] = []
        skipped = 0
        technology = technology_hint or registry.GENERIC
        for member in members:
            member_encoding = detector.detect_encoding(member.data[:65536])
            member_format = detector.detect_format(member.name, member.data[:65536])
            text = detector.decode_bytes(member.data, member_encoding)
            source_name = f"{filename}!{member.name}"
            member_events, member_skipped, member_technology, _ = _parse_text(
                text,
                filename=source_name,
                technology_hint=technology_hint,
                format=member_format,
            )
            if member_technology != registry.GENERIC:
                technology = member_technology
            events.extend(member_events)
            skipped += member_skipped
        truncated = len(events) > max_events
        if truncated:
            skipped += len(events) - max_events
            events = events[:max_events]
        return ParseResult(
            detection=FileDetection(format="zip", encoding=encoding, technology=technology),
            events=tuple(events),
            skipped_lines=skipped,
            truncated=truncated,
        )

    text = detector.decode_bytes(data, encoding)
    events, skipped, technology, effective_format = _parse_text(
        text,
        filename=filename,
        technology_hint=technology_hint,
        format=format,
    )
    truncated = len(events) > max_events
    if truncated:
        skipped += len(events) - max_events
        events = events[:max_events]
    detection = FileDetection(
        format=format if effective_format != "log" else "log",
        encoding=encoding,
        technology=technology,
    )
    if effective_format == "log" and format != "log":
        detection = replace(detection, format="log")
    return ParseResult(
        detection=detection,
        events=tuple(events),
        skipped_lines=skipped,
        truncated=truncated,
    )
