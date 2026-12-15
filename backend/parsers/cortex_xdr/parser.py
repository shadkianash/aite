"""Cortex XDR line parser.

Until real Cortex XDR samples are provided this parser is the configurable
generic parser plus explicit technology labeling. It does not assume any
proprietary layout, event code or timestamp format.
"""

from __future__ import annotations

from backend.parsers.generic import LinePatterns, parse_text
from backend.parsers.types import ParsedEvent

from .detector import TECHNOLOGY
from .normalizer import normalize_event

PATTERNS = LinePatterns()


def parse(text: str, *, source_name: str) -> tuple[list[ParsedEvent], int]:
    events, skipped = parse_text(
        text,
        source_name=source_name,
        technology=TECHNOLOGY,
        format="log",
        patterns=PATTERNS,
    )
    return [normalize_event(event) for event in events], skipped
