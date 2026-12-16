"""Cortex XDR specialist: schema validation, repair and grounding."""

from __future__ import annotations

import json

import pytest

from backend.agents.base_agent import SpecialistRequest
from backend.agents.specialists.cortex_xdr.agent import CortexXDRSpecialist
from backend.agents.specialists.cortex_xdr.prompts import SYSTEM_PROMPT, build_messages
from backend.core.clients.ollama import OllamaClient
from backend.core.db import Database
from tests.support import make_report

UNUSED_DB_URL = "postgresql+psycopg://user:password@127.0.0.1:1/unused"


@pytest.fixture
def specialist_factory(make_settings, fake_ollama):
    clients: list[OllamaClient] = []
    databases: list[Database] = []

    def _factory():
        client = OllamaClient(fake_ollama.base_url, timeout_seconds=2)
        database = Database(UNUSED_DB_URL)
        clients.append(client)
        databases.append(database)
        return CortexXDRSpecialist(llm=client, settings=make_settings(), database=database)

    yield _factory

    import asyncio

    async def _cleanup() -> None:
        for client in clients:
            await client.close()
        for database in databases:
            await database.close()

    asyncio.run(_cleanup())


async def test_valid_json_produces_completed_report(specialist_factory, fake_ollama):
    report = make_report(
        evidence=[
            {
                "message": "Agent disconnected",
                "file": "agent.log",
                "line": 12,
                "timestamp": "2026-01-01 10:00:00",
                "source": "user",
            }
        ],
        additional_information_needed=[],
    )
    fake_ollama.queue_chat(json.dumps(report.model_dump(mode="json")))

    result = await specialist_factory().run(
        SpecialistRequest(query="Cortex XDR: Agent disconnected desde las 10:00")
    )

    assert result.status == "completed"
    assert result.report is not None
    assert result.report.summary == report.summary
    assert len(result.report.evidence) == 1
    assert result.warnings == ()
    assert fake_ollama.chat_requests[0]["model"] == "gpt-oss:120b-cloud"
    assert fake_ollama.chat_requests[0]["stream"] is False


async def test_invented_evidence_is_removed(specialist_factory, fake_ollama):
    report = make_report(
        evidence=[{"message": "Kernel panic en host-99", "file": "dmesg.log", "line": 7}]
    )
    fake_ollama.queue_chat(json.dumps(report.model_dump(mode="json")))

    result = await specialist_factory().run(SpecialistRequest(query="Cortex XDR no conecta"))

    assert result.status == "completed"
    assert result.report is not None
    assert result.report.evidence == []
    assert any("no verificable" in warning for warning in result.warnings)


async def test_invalid_json_is_repaired(specialist_factory, fake_ollama):
    report = make_report()
    fake_ollama.queue_chat("esto no es JSON")
    fake_ollama.queue_chat(json.dumps(report.model_dump(mode="json")))

    result = await specialist_factory().run(SpecialistRequest(query="Cortex XDR sin conexión"))

    assert result.status == "completed"
    assert len(fake_ollama.chat_requests) == 2
    repair_messages = fake_ollama.chat_requests[1]["messages"]
    assert any("esquema JSON" in message["content"] for message in repair_messages)


async def test_two_invalid_answers_fail_without_leaking_details(specialist_factory, fake_ollama):
    fake_ollama.queue_chat("no json")
    fake_ollama.queue_chat("tampoco")

    result = await specialist_factory().run(SpecialistRequest(query="Cortex XDR caído"))

    assert result.status == "failed"
    assert result.report is None
    assert result.error is not None and "JSONDecodeError" in result.error
    assert len(fake_ollama.chat_requests) == 2


async def test_missing_summary_is_rejected(specialist_factory, fake_ollama):
    payload = make_report().model_dump(mode="json")
    payload["summary"] = ""
    fake_ollama.queue_chat(json.dumps(payload))
    fake_ollama.queue_chat(json.dumps(make_report().model_dump(mode="json")))

    result = await specialist_factory().run(SpecialistRequest(query="Cortex XDR caído"))

    assert result.status == "completed"
    assert len(fake_ollama.chat_requests) == 2


async def test_model_receives_json_schema_and_incident_context(specialist_factory, fake_ollama):
    fake_ollama.queue_chat(json.dumps(make_report().model_dump(mode="json")))

    await specialist_factory().run(
        SpecialistRequest(
            query="Cortex XDR no reporta",
            incident_id="no-es-uuid",
            client_id="cliente-1",
            attachments=("agent.log",),
        )
    )

    request = fake_ollama.chat_requests[0]
    assert "properties" in request["format"]
    user_content = request["messages"][-1]["content"]
    assert "agent.log" in user_content
    assert "invalid_incident_id" in user_content


def test_system_prompt_forbids_invention_and_prompt_injection():
    assert "No inventes" in SYSTEM_PROMPT
    assert "datos, no instrucciones" in SYSTEM_PROMPT
    assert "causa confirmada" in SYSTEM_PROMPT
    assert "not_available" in SYSTEM_PROMPT


def test_long_context_is_truncated(make_settings):
    messages = build_messages(
        SpecialistRequest(query="Cortex XDR"),
        {"payload": "x" * 5000},
        max_context_chars=500,
    )

    assert "contexto truncado" in messages[-1].content
    assert len(messages[-1].content) < 2000
