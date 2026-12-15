"""Data structures shared by detectors, parsers and the ingestion service."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True, slots=True)
class ParsedEvent:
    """A single normalized record.

    ``message`` always keeps the original text (or the serialized original
    object for structured formats). Nothing is discarded.
    """

    source_name: str
    line_number: int
    message: str
    technology: str
    format: str
    severity: str = "unknown"
    severity_raw: str | None = None
    timestamp: datetime | None = None
    original_timestamp: str | None = None
    timestamp_ambiguous: bool = False
    component: str | None = None
    event_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class FileDetection:
    format: str
    encoding: str
    technology: str


@dataclass(frozen=True, slots=True)
class ParseResult:
    detection: FileDetection
    events: tuple[ParsedEvent, ...]
    skipped_lines: int = 0
    truncated: bool = False
