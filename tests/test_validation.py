"""Anti-hallucination checks applied to specialist reports."""

from __future__ import annotations

from backend.agents.validation import sanitize_report
from backend.schemas.diagnostic import DocumentationReference, EvidenceItem
from tests.support import make_report


def test_evidence_present_in_input_is_kept():
    report = make_report(
        evidence=[EvidenceItem(message="Agent disconnected", file="agent.log", line=12)]
    )

    sanitized, warnings = sanitize_report(
        report,
        evidence_corpus="Cortex XDR: Agent disconnected desde las 10:00",
        documentation_available=False,
    )

    assert len(sanitized.evidence) == 1
    assert sanitized.evidence[0].file == "agent.log"
    assert warnings == []


def test_invented_evidence_is_dropped():
    report = make_report(
        evidence=[EvidenceItem(message="Disk quota exceeded at 03:00", file="system.log", line=99)]
    )

    sanitized, warnings = sanitize_report(
        report, evidence_corpus="El agente no reporta", documentation_available=False
    )

    assert sanitized.evidence == []
    assert any("no verificable" in warning for warning in warnings)


def test_documentation_is_dropped_when_no_corpus_is_available():
    report = make_report(
        related_documentation=[
            DocumentationReference(
                title="Cortex XDR Admin Guide", source="docs.paloaltonetworks.com"
            )
        ]
    )

    sanitized, warnings = sanitize_report(
        report, evidence_corpus="consulta", documentation_available=False
    )

    assert sanitized.related_documentation == []
    assert any("documentales" in warning for warning in warnings)


def test_facts_without_evidence_are_flagged():
    report = make_report(facts=["El agente está desinstalado"], environment=[])

    _, warnings = sanitize_report(report, evidence_corpus="consulta", documentation_available=False)

    assert any("hechos sin evidencia" in warning for warning in warnings)
