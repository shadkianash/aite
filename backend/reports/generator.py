"""Markdown report generation from a stored analysis payload."""

from __future__ import annotations

from typing import Any


def _location(event: dict[str, Any]) -> str:
    timestamp = event.get("timestamp") or event.get("original_timestamp") or "sin timestamp"
    return f"{event.get('source')}:{event.get('line')} ({timestamp})"


def _severity_tag(event: dict[str, Any]) -> str:
    return str(event.get("severity") or "unknown").upper()


def _evidence_line(event: dict[str, Any]) -> str:
    return f"- `{_location(event)}` [{_severity_tag(event)}] {event.get('message')}"


def _section(title: str, lines: list[str]) -> list[str]:
    return [f"## {title}", "", *lines, ""]


def render_markdown(payload: dict[str, Any]) -> str:
    """Render the 10-section technical report; never adds unverified content."""
    incident = payload.get("incident", {})
    summary = payload.get("summary", {})
    environment = payload.get("environment", {})
    diagnosis = payload.get("diagnosis", {})

    lines: list[str] = [
        f"# Informe técnico: {incident.get('title', 'Incidente')}",
        "",
        f"- Incidente: `{incident.get('id')}`",
        f"- Cliente: {incident.get('client')}",
        f"- Generado: {payload.get('generated_at')}",
        f"- Estado del análisis: {payload.get('status')}",
        "",
        "> Hechos comprobados, hipótesis e información no disponible se distinguen "
        "explícitamente. Las hipótesis no son causas confirmadas.",
        "",
    ]

    time_range = summary.get("time_range", {})
    lines += _section(
        "1. Resumen del problema",
        [
            f"- Archivos procesados: {summary.get('files', 0)}",
            f"- Eventos normalizados: {summary.get('events', 0)}",
            f"- Rango temporal: {time_range.get('start') or 'no disponible'} → "
            f"{time_range.get('end') or 'no disponible'}",
            f"- Timestamps ambiguos: {summary.get('ambiguous_timestamps', 0)}",
            "- Tecnologías detectadas: "
            f"{', '.join(summary.get('technologies') or []) or 'no disponible'}",
            "",
            "**Hechos comprobados**",
            "",
            *[f"- {fact}" for fact in payload.get("facts", [])],
        ],
    )

    files = environment.get("files") or []
    lines += _section(
        "2. Información del entorno",
        [
            f"- Formatos: {', '.join(environment.get('formats') or []) or 'no disponible'}",
            f"- Codificaciones: {', '.join(environment.get('encodings') or []) or 'no disponible'}",
            "",
            "| Archivo | Formato | Codificación | Tecnología | Eventos | Estado |",
            "|---|---|---|---|---|---|",
            *[
                f"| {file.get('name')} | {file.get('format')} | {file.get('encoding')} | "
                f"{file.get('technology')} | {file.get('events')} | {file.get('status')} |"
                for file in files
            ],
        ],
    )

    evidence = payload.get("evidence") or []
    lines += _section(
        "3. Evidencias encontradas",
        [_evidence_line(event) for event in evidence] or ["- Sin evidencias de error."],
    )

    timeline = payload.get("timeline") or []
    timeline_lines = [
        f"- {event.get('timestamp') or 'sin timestamp'} — `{event.get('source')}:"
        f"{event.get('line')}` [{_severity_tag(event)}] {event.get('message')}"
        for event in timeline
    ]
    if payload.get("timeline_truncated"):
        timeline_lines.append("- Cronología truncada a 500 eventos.")
    lines += _section("4. Cronología de eventos", timeline_lines or ["- Sin eventos."])

    correlations = payload.get("correlations") or []
    analysis_lines = [
        f"- **{group.get('kind')}**: {group.get('reason')} "
        f"({len(group.get('events') or [])} evento(s))"
        for group in correlations
    ]
    inconsistencies = payload.get("inconsistencies") or []
    analysis_lines += [
        f"- Inconsistencia `{issue.get('kind')}` en {issue.get('source')}: {issue.get('detail')}"
        for issue in inconsistencies
    ]
    lines += _section(
        "5. Análisis técnico",
        analysis_lines
        or ["- Sin correlaciones ni inconsistencias detectadas con las reglas actuales."],
    )

    hypotheses = diagnosis.get("hypotheses") or []
    hypothesis_lines = [
        f"- **{hypothesis.get('probability', 'no indicada')}** — "
        f"{hypothesis.get('statement', '')}  \n"
        f"  Razonamiento: {hypothesis.get('reasoning', 'no disponible')}"
        for hypothesis in hypotheses
    ]
    lines += _section(
        "6. Hipótesis ordenadas por probabilidad",
        hypothesis_lines or ["- No hay hipótesis generadas. Esto no confirma una causa."],
    )

    documentation = payload.get("documentation") or []
    document_lines = [
        f"- [{document.get('collection')}] "
        f"{document.get('metadata', {}).get('source', 'fuente no indicada')} "
        f"(score {document.get('score')}): {document.get('text')[:400]}"
        for document in documentation
    ]
    lines += _section(
        "7. Documentación relacionada",
        document_lines or ["- No se recuperó documentación aprobada."],
    )

    validation = diagnosis.get("validation_steps") or []
    lines += _section(
        "8. Procedimientos de validación",
        [f"- {step}" for step in validation]
        or ["- No hay procedimientos de validación generados."],
    )

    lines += _section(
        "9. Próximos pasos",
        [f"- {step}" for step in payload.get("next_steps", [])],
    )

    not_available = payload.get("not_available") or []
    warnings = payload.get("warnings") or []
    lines += _section(
        "10. Información adicional necesaria",
        [f"- {item}" for item in not_available]
        + ([f"- Advertencia: {warning}" for warning in warnings] if warnings else [])
        or ["- No se identificó información faltante."],
    )
    return "\n".join(lines).rstrip() + "\n"
