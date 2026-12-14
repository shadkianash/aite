"""Technology registry: detection order and per-technology parser specs."""

from __future__ import annotations

from dataclasses import dataclass

from backend.parsers import generic
from backend.parsers.cortex_xdr import detector as cortex_detector
from backend.parsers.cortex_xdr import normalizer as cortex_normalizer
from backend.parsers.cortex_xdr import parser as cortex_parser
from backend.parsers.types import ParsedEvent

GENERIC = "generic"


@dataclass(frozen=True, slots=True)
class TechnologySpec:
    key: str
    label: str
    patterns: generic.LinePatterns

    def parse_lines(self, text: str, *, source_name: str) -> tuple[list[ParsedEvent], int]:
        events, skipped = generic.parse_text(
            text,
            source_name=source_name,
            technology=self.key,
            format="log",
            patterns=self.patterns,
        )
        if self.key == cortex_detector.TECHNOLOGY:
            return [cortex_normalizer.normalize_event(event) for event in events], skipped
        return events, skipped


SPECS: dict[str, TechnologySpec] = {
    cortex_detector.TECHNOLOGY: TechnologySpec(
        key=cortex_detector.TECHNOLOGY,
        label=cortex_detector.LABEL,
        patterns=cortex_parser.PATTERNS,
    ),
    GENERIC: TechnologySpec(key=GENERIC, label="Genérico", patterns=generic.LinePatterns()),
}


def labels() -> dict[str, str]:
    return {key: spec.label for key, spec in SPECS.items()}


def detect_technology(text: str, filename: str = "", hint: str | None = None) -> str:
    """Resolve the technology from an explicit hint or product markers."""
    if hint and hint in SPECS:
        return hint
    if cortex_detector.detect(text, filename):
        return cortex_detector.TECHNOLOGY
    return GENERIC


def get_spec(technology: str) -> TechnologySpec:
    return SPECS.get(technology, SPECS[GENERIC])
