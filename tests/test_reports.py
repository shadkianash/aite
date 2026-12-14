"""Report rendering keeps the 10 required sections and separates facts."""

from __future__ import annotations

from backend.reports.generator import render_markdown


def payload(**overrides):
    data = {
        "incident": {"id": "abc", "title": "Agente desconectado", "client": "Cliente A"},
        "generated_at": "2024-05-01T10:00:00+00:00",
        "status": "completed",
        "summary": {
            "files": 1,
            "events": 3,
            "by_severity": {"error": 1, "info": 2},
            "technologies": ["cortex_xdr"],
            "time_range": {
                "start": "2024-05-01T10:00:00+00:00",
                "end": "2024-05-01T10:00:05+00:00",
            },
            "ambiguous_timestamps": 0,
        },
        "environment": {
            "formats": ["log"],
            "encodings": ["utf-8"],
            "files": [
                {
                    "name": "agent.log",
                    "format": "log",
                    "encoding": "utf-8",
                    "technology": "cortex_xdr",
                    "events": 3,
                    "status": "parsed",
                }
            ],
        },
        "facts": ["Se procesaron 1 archivo(s) y 3 evento(s) normalizado(s)."],
        "evidence": [
            {
                "source": "agent.log",
                "line": 2,
                "timestamp": "2024-05-01T10:00:05+00:00",
                "severity": "error",
                "message": "Agent disconnected",
            }
        ],
        "timeline": [
            {
                "source": "agent.log",
                "line": 2,
                "timestamp": "2024-05-01T10:00:05+00:00",
                "severity": "error",
                "message": "Agent disconnected",
            }
        ],
        "correlations": [
            {"kind": "same_component_window", "reason": "Eventos próximos", "events": [{}, {}]}
        ],
        "inconsistencies": [],
        "documentation": [
            {
                "collection": "cortex_official_docs",
                "score": 0.8,
                "text": "Documento oficial",
                "metadata": {"source": "vendor-doc-1"},
            }
        ],
        "diagnosis": {
            "message": "Revisar conectividad",
            "hypotheses": [
                {
                    "statement": "El agente perdió conectividad",
                    "probability": "media",
                    "reasoning": "Evidencia temporal",
                    "validation": "Verificar conectividad del endpoint",
                }
            ],
            "validation_steps": ["Verificar conectividad del endpoint"],
        },
        "next_steps": ["Validar el diagnóstico antes de aplicar cambios en producción."],
        "not_available": ["Versión del agente"],
        "warnings": [],
    }
    data.update(overrides)
    return data


def test_report_has_all_ten_sections():
    markdown = render_markdown(payload())
    for index in range(1, 11):
        assert f"## {index}." in markdown
    assert "Hechos comprobados" in markdown
    assert "Las hipótesis no son causas confirmadas" in markdown


def test_report_includes_evidence_location_and_original_message():
    markdown = render_markdown(payload())
    assert "agent.log:2" in markdown
    assert "Agent disconnected" in markdown


def test_report_without_hypotheses_says_so():
    markdown = render_markdown(payload(diagnosis={}))
    assert "No hay hipótesis generadas" in markdown
    assert "No confirma una causa" in markdown or "no confirma" in markdown.lower()


def test_report_lists_missing_information():
    markdown = render_markdown(payload())
    assert "Versión del agente" in markdown
