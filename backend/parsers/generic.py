"""Configurable line-oriented parser.

The parser extracts what it can prove: a timestamp-shaped substring, a
severity token, and optional key/value fields. It never invents event codes
and always keeps the original line as the message.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from backend.parsers.normalizer import (
    find_severity,
    find_timestamp,
    normalize_severity,
    parse_timestamp,
)
from backend.parsers.types import ParsedEvent

DEFAULT_COMPONENT = re.compile(
    r"(?:component|module|logger|service)[=:]\s*\"?([A-Za-z0-9_.\-/]{1,80})",
    re.IGNORECASE,
)
DEFAULT_EVENT_ID = re.compile(
    r"(?:event[_-]?id|eventid|event[_-]?code)[=:]\s*\"?([A-Za-z0-9_.\-]{1,80})",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class LinePatterns:
    component: re.Pattern[str] | None = DEFAULT_COMPONENT
    event_id: re.Pattern[str] | None = DEFAULT_EVENT_ID


def _first_group(pattern: re.Pattern[str] | None, text: str) -> str | None:
    if pattern is None:
        return None
    match = pattern.search(text)
    return match.group(1) if match else None


def parse_line(
    line: str,
    *,
    line_number: int,
    source_name: str,
    technology: str,
    format: str,
    patterns: LinePatterns,
) -> ParsedEvent:
    original = line.rstrip("\r\n")
    raw_timestamp = find_timestamp(original)
    timestamp, ambiguous = parse_timestamp(raw_timestamp)
    severity, severity_raw = normalize_severity(find_severity(original))
    return ParsedEvent(
        source_name=source_name,
        line_number=line_number,
        message=original,
        technology=technology,
        format=format,
        severity=severity,
        severity_raw=severity_raw,
        timestamp=timestamp,
        original_timestamp=raw_timestamp,
        timestamp_ambiguous=ambiguous,
        component=_first_group(patterns.component, original),
        event_id=_first_group(patterns.event_id, original),
    )


def parse_text(
    text: str,
    *,
    source_name: str,
    technology: str,
    format: str,
    patterns: LinePatterns,
) -> tuple[list[ParsedEvent], int]:
    events: list[ParsedEvent] = []
    skipped = 0
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            skipped += 1
            continue
        events.append(
            parse_line(
                line,
                line_number=number,
                source_name=source_name,
                technology=technology,
                format=format,
                patterns=patterns,
            )
        )
    return events, skipped
