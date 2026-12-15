"""Cortex XDR normalization helpers.

The mapping is intentionally generic (syslog-style severity tokens). No
vendor-specific severity numbers are invented: unknown values stay unknown.
"""

from __future__ import annotations

from dataclasses import replace

from backend.parsers.normalizer import normalize_severity, parse_timestamp
from backend.parsers.types import ParsedEvent

TECHNOLOGY = "cortex_xdr"


def normalize_event(event: ParsedEvent) -> ParsedEvent:
    """Force the technology label and re-run the shared normalization."""
    severity, severity_raw = normalize_severity(event.severity_raw or event.severity)
    return replace(
        event,
        technology=TECHNOLOGY,
        severity=severity,
        severity_raw=severity_raw,
    )


__all__ = ["normalize_event", "normalize_severity", "parse_timestamp", "TECHNOLOGY"]
