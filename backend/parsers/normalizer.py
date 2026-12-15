"""Severity and timestamp normalization.

Timestamps are never invented: when a value cannot be parsed it stays ``None``
and the original string is preserved. Naive timestamps are interpreted as UTC
and flagged as ambiguous so the UI can warn about timezone assumptions.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

SEVERITIES = ("critical", "error", "warning", "info", "debug", "unknown")

_SEVERITY_ALIASES = {
    "emerg": "critical",
    "emergency": "critical",
    "alert": "critical",
    "fatal": "critical",
    "crit": "critical",
    "critical": "critical",
    "err": "error",
    "error": "error",
    "warn": "warning",
    "warning": "warning",
    "notice": "info",
    "info": "info",
    "informational": "info",
    "information": "info",
    "debug": "debug",
    "trace": "debug",
}

_SEVERITY_TOKEN = re.compile(
    r"\b(emerg(?:ency)?|alert|fatal|crit(?:ical)?|err(?:or)?|warn(?:ing)?|notice|info(?:rmational)?|debug|trace)\b",
    re.IGNORECASE,
)

_EPOCH_SECONDS = re.compile(r"^\d{10}$")
_EPOCH_MILLIS = re.compile(r"^\d{13}$")

_NAIVE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d %H:%M:%S",
    "%d-%m-%Y %H:%M:%S",
    "%d/%m/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M:%S",
)

# Day/month-first formats are inherently ambiguous without documentation.
_AMBIGUOUS_FORMATS = {"%d-%m-%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%m/%d/%Y %H:%M:%S"}

_LINE_TIMESTAMP_PATTERNS = (
    re.compile(
        r"(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)"
    ),
    re.compile(r"(?P<ts>\d{4}/\d{2}/\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?)"),
    re.compile(r"(?P<ts>\d{2}[/-]\d{2}[/-]\d{4}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?)"),
)


def normalize_severity(raw: str | None) -> tuple[str, str | None]:
    """Return ``(canonical, original)``; unknown values stay ``unknown``."""
    if raw is None:
        return "unknown", None
    token = raw.strip()
    if not token:
        return "unknown", None
    canonical = _SEVERITY_ALIASES.get(token.lower())
    if canonical is None:
        match = _SEVERITY_TOKEN.search(token)
        canonical = _SEVERITY_ALIASES.get(match.group(0).lower()) if match else None
    return canonical or "unknown", token


def parse_timestamp(raw: str | None) -> tuple[datetime | None, bool]:
    """Parse a timestamp, returning ``(datetime, ambiguous)``.

    ``ambiguous`` is true for naive values (assumed UTC) and for numeric dates
    whose day/month order cannot be determined.
    """
    if raw is None:
        return None, False
    value = raw.strip()
    if not value:
        return None, False

    if _EPOCH_SECONDS.fullmatch(value):
        return datetime.fromtimestamp(int(value), tz=UTC), False
    if _EPOCH_MILLIS.fullmatch(value):
        return datetime.fromtimestamp(int(value) / 1000, tz=UTC), False

    candidate = value.replace("Z", "+00:00").replace(",", ".")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        parsed = None
    if parsed is not None:
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC), True
        return parsed.astimezone(UTC), False

    for fmt in _NAIVE_FORMATS:
        try:
            parsed = datetime.strptime(value, fmt)
        except ValueError:
            continue
        return parsed.replace(tzinfo=UTC), fmt in _AMBIGUOUS_FORMATS
    return None, False


def find_timestamp(text: str) -> str | None:
    """Extract the first timestamp-like substring, without guessing."""
    for pattern in _LINE_TIMESTAMP_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group("ts")
    return None


def find_severity(text: str) -> str | None:
    match = _SEVERITY_TOKEN.search(text)
    return match.group(0) if match else None
