"""Deterministic technology detection and the LLM fallback."""

from __future__ import annotations

from backend.agents.technology import TechnologyDetector, classify_technology_with_llm
from backend.core.clients.ollama import OllamaClient


def test_detects_cortex_xdr_aliases():
    detector = TechnologyDetector()
    for text in (
        "El agente Cortex XDR no reporta",
        "cortex-xdr consola caída",
        "El XDR agent muestra error",
        "Tengo un problema con Traps en el endpoint",
    ):
        result = detector.detect(text)
        assert result.technology is not None, text
        assert result.technology.key == "cortex_xdr", text
        assert result.source == "rules"


def test_detects_other_products_without_specialist():
    detector = TechnologyDetector()

    assert detector.detect("FortiGate bloquea tráfico").technology.key == "fortinet_fortigate"
    assert detector.detect("F5 BIG-IP no balancea").technology.key == "f5_bigip"
    assert detector.detect("Check Point rechaza la política").technology.key == "checkpoint"
    assert detector.detect("NetWitness no ingiere logs").technology.key == "rsa_netwitness"


def test_returns_none_when_no_alias_matches():
    result = TechnologyDetector().detect("El equipo no funciona desde ayer")

    assert result.technology is None
    assert result.source == "none"


def test_word_boundaries_avoid_false_positives():
    detector = TechnologyDetector()

    assert detector.detect("El servidor nf5 respondió").technology is None
    assert detector.detect("Se cayó el F5 principal").technology.key == "f5_bigip"


def test_multiple_technologies_are_reported_as_candidates():
    result = TechnologyDetector().detect("Cortex XDR y Fortinet no se comunican")

    assert result.technology.key == "cortex_xdr"
    assert {candidate.key for candidate in result.candidates} == {
        "cortex_xdr",
        "fortinet_fortigate",
    }


async def test_llm_fallback_classifies_unknown_wording(fake_ollama):
    fake_ollama.queue_chat('{"technology": "cortex_xdr"}')
    client = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
    try:
        result = await classify_technology_with_llm(
            client,
            query="La consola de endpoint protection no muestra equipos",
            model="llama3.1:8b",
        )
    finally:
        await client.close()

    assert result.technology is not None and result.technology.key == "cortex_xdr"
    assert result.source == "llm"
    assert fake_ollama.chat_requests[0]["format"]["required"] == ["technology"]


async def test_llm_fallback_returns_unknown_on_invalid_json(fake_ollama):
    fake_ollama.queue_chat("no soy json")
    client = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
    try:
        result = await classify_technology_with_llm(
            client, query="consulta rara", model="llama3.1:8b"
        )
    finally:
        await client.close()

    assert result.technology is None


async def test_llm_fallback_degrades_when_ollama_fails(fake_ollama):
    fake_ollama.queue_chat("", status=500)
    client = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
    try:
        result = await classify_technology_with_llm(
            client, query="consulta rara", model="llama3.1:8b"
        )
    finally:
        await client.close()

    assert result.technology is None
