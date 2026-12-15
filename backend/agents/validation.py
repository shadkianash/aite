"""Deterministic checks that keep the model from presenting invented data."""

from __future__ import annotations

from backend.schemas.diagnostic import DiagnosticReport, EvidenceItem

_MIN_PROBE_CHARS = 12


def _normalize(text: str) -> str:
    return " ".join(text.split()).lower()


def _evidence_supported(item: EvidenceItem, corpus: str) -> bool:
    needle = _normalize(item.message)
    if not needle:
        return False
    if needle in corpus:
        return True
    probe = needle[: _MIN_PROBE_CHARS * 5]
    return len(probe) >= _MIN_PROBE_CHARS and probe in corpus


def sanitize_report(
    report: DiagnosticReport,
    *,
    evidence_corpus: str,
    documentation_available: bool,
) -> tuple[DiagnosticReport, list[str]]:
    """Drop evidence and documentation the model cannot ground in its inputs."""
    warnings: list[str] = []
    corpus = _normalize(evidence_corpus)

    kept_evidence: list[EvidenceItem] = []
    for item in report.evidence:
        if _evidence_supported(item, corpus):
            kept_evidence.append(item)
        else:
            warnings.append(
                "Se descartó evidencia no verificable: " f"'{_normalize(item.message)[:80]}'"
            )

    kept_docs = report.related_documentation
    if kept_docs and not documentation_available:
        warnings.append(
            "Se descartaron referencias documentales: no hay documentación indexada disponible."
        )
        kept_docs = []

    if report.facts and not kept_evidence and not report.environment:
        warnings.append(
            "El informe declara hechos sin evidencia asociada; revisarlos antes de usarlos."
        )

    sanitized = report.model_copy(
        update={"evidence": kept_evidence, "related_documentation": kept_docs}
    )
    return sanitized, warnings
