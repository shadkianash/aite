"""Technology catalog and deterministic detection.

Only Cortex XDR has an implemented specialist. The remaining products are
recognized so the supervisor can answer clearly instead of guessing, and so new
specialists can be registered without touching the routing logic.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Literal

from backend.core.clients.ollama import ChatMessage, OllamaClient, OllamaError


@dataclass(frozen=True)
class Technology:
    key: str
    label: str
    vendor: str
    product: str
    aliases: tuple[str, ...]


TECHNOLOGIES: tuple[Technology, ...] = (
    Technology(
        key="cortex_xdr",
        label="Palo Alto Networks Cortex XDR",
        vendor="Palo Alto Networks",
        product="Cortex XDR",
        aliases=(
            "cortex xdr",
            "cortexxdr",
            "xdr agent",
            "cortex",
            "palo alto xdr",
            "panw xdr",
            "traps",
        ),
    ),
    Technology(
        key="trellix_edr",
        label="Trellix Endpoint Security",
        vendor="Trellix",
        product="Endpoint Security",
        aliases=("trellix", "mcafee epo", "mcafee ens"),
    ),
    Technology(
        key="rsa_netwitness",
        label="RSA NetWitness Platform",
        vendor="RSA",
        product="NetWitness",
        aliases=("netwitness", "rsa netwitness"),
    ),
    Technology(
        key="fortinet_fortigate",
        label="Fortinet FortiGate",
        vendor="Fortinet",
        product="FortiGate",
        aliases=("fortigate", "fortinet", "fortios"),
    ),
    Technology(
        key="imperva",
        label="Imperva SecureSphere",
        vendor="Imperva",
        product="SecureSphere",
        aliases=("imperva", "securesphere"),
    ),
    Technology(
        key="f5_bigip",
        label="F5 BIG-IP",
        vendor="F5",
        product="BIG-IP",
        aliases=("big ip", "bigip", "f5"),
    ),
    Technology(
        key="skyhigh",
        label="Skyhigh Security SSE",
        vendor="Skyhigh Security",
        product="SSE",
        aliases=("skyhigh",),
    ),
    Technology(
        key="checkpoint",
        label="Check Point Quantum",
        vendor="Check Point",
        product="Quantum",
        aliases=("check point", "checkpoint", "gaia"),
    ),
)

TECHNOLOGY_BY_KEY = {technology.key: technology for technology in TECHNOLOGIES}

DetectionSource = Literal["rules", "llm", "none"]


@dataclass(frozen=True)
class DetectionResult:
    technology: Technology | None
    matched_aliases: tuple[str, ...] = ()
    candidates: tuple[Technology, ...] = ()
    source: DetectionSource = "none"


def _normalize(text: str) -> str:
    lowered = text.lower()
    for separator in ("_", "-", "/", "\t", "\n", "\r"):
        lowered = lowered.replace(separator, " ")
    return re.sub(r"\s+", " ", lowered).strip()


def _alias_pattern(alias: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![a-z0-9]){re.escape(_normalize(alias))}(?![a-z0-9])")


class TechnologyDetector:
    """Rule-based detector; deterministic and independent from the LLM."""

    def __init__(self, extra_technologies: tuple[Technology, ...] = ()) -> None:
        by_key = {technology.key: technology for technology in TECHNOLOGIES}
        for technology in extra_technologies:
            by_key[technology.key] = technology
        self._technologies = tuple(by_key.values())
        self._alias_patterns = {
            alias: _alias_pattern(alias)
            for technology in self._technologies
            for alias in technology.aliases
        }

    def detect(self, text: str) -> DetectionResult:
        normalized = _normalize(text)
        if not normalized:
            return DetectionResult(technology=None)

        scored: list[tuple[Technology, tuple[str, ...], int]] = []
        for technology in self._technologies:
            matched = tuple(
                alias
                for alias in technology.aliases
                if self._alias_patterns[alias].search(normalized)
            )
            if matched:
                scored.append((technology, matched, max(len(alias) for alias in matched)))

        if not scored:
            return DetectionResult(technology=None)

        scored.sort(key=lambda item: item[2], reverse=True)
        best_technology, best_matches, _ = scored[0]
        return DetectionResult(
            technology=best_technology,
            matched_aliases=best_matches,
            candidates=tuple(item[0] for item in scored),
            source="rules",
        )


_CLASSIFICATION_SCHEMA = {
    "type": "object",
    "properties": {
        "technology": {
            "type": "string",
            "enum": [technology.key for technology in TECHNOLOGIES] + ["unknown"],
        }
    },
    "required": ["technology"],
}

_CLASSIFICATION_SYSTEM_PROMPT = (
    "Clasificás consultas de soporte técnico por producto de ciberseguridad. "
    "Respondés únicamente con JSON válido. Si el producto no está en la lista, "
    'usá "unknown". No expliques nada.'
)


async def classify_technology_with_llm(
    llm: OllamaClient,
    *,
    query: str,
    model: str,
) -> DetectionResult:
    """LLM fallback for queries that the rules cannot classify.

    Any failure degrades to an unclassified result; classification must never
    take down the request.
    """
    catalog = "\n".join(f"- {t.key}: {t.label}" for t in TECHNOLOGIES)
    messages = [
        ChatMessage(role="system", content=_CLASSIFICATION_SYSTEM_PROMPT),
        ChatMessage(
            role="user",
            content=f"Tecnologías conocidas:\n{catalog}\n\nConsulta:\n{query[:4000]}",
        ),
    ]
    try:
        raw = await llm.chat(
            messages,
            model=model,
            temperature=0.0,
            response_schema=_CLASSIFICATION_SCHEMA,
        )
    except OllamaError:
        return DetectionResult(technology=None)

    try:
        payload = json.loads(raw)
    except ValueError:
        return DetectionResult(technology=None)

    key = payload.get("technology") if isinstance(payload, dict) else None
    technology = TECHNOLOGY_BY_KEY.get(key) if isinstance(key, str) else None
    if technology is None:
        return DetectionResult(technology=None)
    return DetectionResult(technology=technology, source="llm")
