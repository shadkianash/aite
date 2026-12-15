"""Coordinator routing and consolidation."""

from __future__ import annotations

from backend.agents.base_agent import SpecialistResult
from backend.agents.supervisor import Supervisor, SupervisorRequest
from backend.core.clients.ollama import OllamaClient
from tests.support import StubSpecialist, make_report


def _supervisor(make_settings, fake_ollama, specialist: StubSpecialist | None = None):
    settings = make_settings()
    client = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
    result = specialist or StubSpecialist(
        SpecialistResult(
            status="completed",
            report=make_report(
                evidence=[{"message": "el agente no reporta", "file": "agent.log", "line": 3}],
                additional_information_needed=[],
            ),
            model="llama3.1:8b",
            latency_ms=1.0,
        )
    )
    supervisor = Supervisor(settings=settings, llm=client, specialists={"cortex_xdr": result})
    return supervisor, client


async def test_routes_cortex_query_to_specialist(make_settings, fake_ollama):
    supervisor, client = _supervisor(make_settings, fake_ollama)
    try:
        outcome = await supervisor.handle(
            SupervisorRequest(query="Cortex XDR: el agente no reporta desde ayer")
        )
    finally:
        await client.close()

    assert outcome.status == "completed"
    assert outcome.technology == "cortex_xdr"
    assert outcome.specialist == "cortex_xdr"
    assert outcome.report is not None
    assert outcome.classification_source == "rules"
    assert fake_ollama.chat_requests == []


async def test_unimplemented_product_is_unsupported(make_settings, fake_ollama):
    supervisor, client = _supervisor(make_settings, fake_ollama)
    try:
        outcome = await supervisor.handle(
            SupervisorRequest(query="FortiGate no deja pasar el tráfico")
        )
    finally:
        await client.close()

    assert outcome.status == "unsupported"
    assert outcome.technology == "fortinet_fortigate"
    assert outcome.specialist is None
    assert "no hay un especialista implementado" in outcome.message


async def test_unknown_technology_is_reported_clearly(make_settings, fake_ollama):
    fake_ollama.queue_chat('{"technology": "unknown"}')
    supervisor, client = _supervisor(make_settings, fake_ollama)
    try:
        outcome = await supervisor.handle(
            SupervisorRequest(query="La consola de seguridad no funciona")
        )
    finally:
        await client.close()

    assert outcome.status == "unsupported"
    assert outcome.technology is None
    assert "No pude identificar la tecnología" in outcome.message


async def test_llm_fallback_used_when_rules_do_not_match(make_settings, fake_ollama):
    fake_ollama.queue_chat('{"technology": "cortex_xdr"}')
    supervisor, client = _supervisor(make_settings, fake_ollama)
    try:
        outcome = await supervisor.handle(
            SupervisorRequest(query="La consola de protección de endpoints no lista equipos")
        )
    finally:
        await client.close()

    assert outcome.technology == "cortex_xdr"
    assert outcome.classification_source == "llm"
    assert outcome.status == "completed"
    assert len(fake_ollama.chat_requests) == 1


async def test_missing_evidence_with_requests_is_insufficient_information(
    make_settings, fake_ollama
):
    specialist = StubSpecialist(
        SpecialistResult(
            status="completed",
            report=make_report(evidence=[], additional_information_needed=["Logs del agente"]),
            model="llama3.1:8b",
            latency_ms=1.0,
        )
    )
    supervisor, client = _supervisor(make_settings, fake_ollama, specialist)
    try:
        outcome = await supervisor.handle(SupervisorRequest(query="Cortex XDR no reporta"))
    finally:
        await client.close()

    assert outcome.status == "insufficient_information"


async def test_specialist_failure_is_generic(make_settings, fake_ollama):
    specialist = StubSpecialist(
        SpecialistResult(
            status="failed",
            report=None,
            model="llama3.1:8b",
            latency_ms=1.0,
            error="internal stack trace with secrets",
        )
    )
    supervisor, client = _supervisor(make_settings, fake_ollama, specialist)
    try:
        outcome = await supervisor.handle(SupervisorRequest(query="Cortex XDR no reporta"))
    finally:
        await client.close()

    assert outcome.status == "failed"
    assert outcome.report is None
    assert "no pudo generar un diagnóstico válido" in outcome.message
    assert "stack trace" not in outcome.message


async def test_multiple_technologies_produce_a_warning(make_settings, fake_ollama):
    supervisor, client = _supervisor(make_settings, fake_ollama)
    try:
        outcome = await supervisor.handle(
            SupervisorRequest(query="Cortex XDR y Fortinet no se comunican")
        )
    finally:
        await client.close()

    assert outcome.technology == "cortex_xdr"
    assert any("varias tecnologías" in warning for warning in outcome.warnings)


class _WindowsStub(StubSpecialist):
    key = "windows"
    label = "Stub Windows"
    vendor = "Microsoft"
    product = "Windows"
    aliases = ("windows",)


async def test_auto_strategy_consolidates_multiple_implemented_specialists(
    make_settings, fake_ollama
):
    cortex = StubSpecialist(
        SpecialistResult(
            status="completed",
            report=make_report(
                evidence=[{"message": "cortex event", "file": "cortex.log", "line": 1}],
                additional_information_needed=[],
            ),
            model="llama3.1:8b",
            latency_ms=1.0,
        )
    )
    windows = _WindowsStub(
        SpecialistResult(
            status="completed",
            report=make_report(
                summary="Windows service stopped",
                evidence=[{"message": "service event", "file": "system.evtx", "line": 2}],
                additional_information_needed=[],
            ),
            model="llama3.1:8b",
            latency_ms=1.0,
        )
    )
    settings = make_settings()
    client = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
    supervisor = Supervisor(
        settings=settings,
        llm=client,
        specialists={"cortex_xdr": cortex, "windows": windows},
    )
    try:
        outcome = await supervisor.handle(
            SupervisorRequest(query="Cortex XDR y Windows: el agente no reporta")
        )
    finally:
        await client.close()

    assert outcome.status == "completed"
    assert outcome.specialist == "orchestrator"
    assert outcome.specialists == ("cortex_xdr", "windows")
    assert len(outcome.report["evidence"]) == 2
    assert "Stub Cortex XDR" in outcome.report["summary"]
    assert "Stub Windows" in outcome.report["summary"]


async def test_single_strategy_keeps_the_primary_specialist(make_settings, fake_ollama):
    cortex = StubSpecialist(
        SpecialistResult(
            status="completed",
            report=make_report(evidence=[{"message": "cortex", "file": "cortex.log", "line": 1}]),
            model="llama3.1:8b",
            latency_ms=1.0,
        )
    )
    windows = _WindowsStub(
        SpecialistResult(
            status="completed",
            report=make_report(evidence=[{"message": "windows", "file": "system.evtx", "line": 2}]),
            model="llama3.1:8b",
            latency_ms=1.0,
        )
    )
    settings = make_settings()
    client = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
    supervisor = Supervisor(
        settings=settings,
        llm=client,
        specialists={"cortex_xdr": cortex, "windows": windows},
    )
    try:
        outcome = await supervisor.handle(
            SupervisorRequest(
                query="Cortex XDR y Windows: el agente no reporta",
                strategy="single",
            )
        )
    finally:
        await client.close()

    assert outcome.specialist == "cortex_xdr"
    assert outcome.specialists == ("cortex_xdr",)
