"""Agent knowledge extraction and Qdrant payload construction."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime

import pytest
from qdrant_client import models

from backend.core.files import FileValidationError
from backend.knowledge.agent_docs import AgentKnowledgeService
from backend.knowledge.documents import (
    DocumentExtractionError,
    extract_text,
    validate_document_name,
)
from backend.models.agent import AgentKnowledgeDocument


def test_extract_text_from_html_removes_scripts_and_tags():
    text = extract_text(
        "doc.html",
        b"<html><script>alert(1)</script><h1>Guia</h1><p>Reiniciar servicio</p></html>",
    )
    assert "Guia" in text
    assert "Reiniciar servicio" in text
    assert "alert" not in text


def test_extract_text_rejects_empty_documents():
    with pytest.raises(DocumentExtractionError):
        extract_text("empty.txt", b"   \x00  ")


def test_document_name_rejects_unknown_extensions():
    with pytest.raises(FileValidationError):
        validate_document_name("payload.exe")
    assert validate_document_name("guide.PDF") == "guide.PDF"


class _FakeClient:
    def __init__(self) -> None:
        self.collections: set[str] = set()
        self.upserted: list[dict] = []
        self.deleted: list[dict] = []

    async def collection_exists(self, name: str) -> bool:
        return name in self.collections

    async def create_collection(self, *, collection_name: str, vectors_config: object) -> None:
        self.collections.add(collection_name)

    async def create_payload_index(self, **kwargs: object) -> None:
        return None

    async def delete(self, **kwargs: object) -> None:
        self.deleted.append(kwargs)

    async def upsert(self, **kwargs: object) -> None:
        self.upserted.append(kwargs)


class _FakeStore:
    def __init__(self) -> None:
        self.client = _FakeClient()


class _FakeEmbedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.1, 0.2, 0.3] for _ in texts]


def _document() -> AgentKnowledgeDocument:
    now = datetime.now(UTC)
    return AgentKnowledgeDocument(
        id=uuid.uuid4(),
        agent_key="cortex_xdr",
        filename="guide.md",
        stored_path="/tmp/guide.md",
        size_bytes=10,
        sha256="a" * 64,
        content_type="text/markdown",
        doc_type="official",
        collection="cortex_official_docs",
        version="8.5",
        category="troubleshooting",
        source="guide.md",
        approval_status="approved",
        status="indexing",
        chunk_count=0,
        created_at=now,
        updated_at=now,
    )


def test_agent_knowledge_service_indexes_agent_metadata():
    store = _FakeStore()
    service = AgentKnowledgeService(store, _FakeEmbedder())
    document = _document()

    chunks = asyncio.run(
        service.index(document, text="Paso uno.\n\nPaso dos.", manufacturer="Palo Alto Networks")
    )

    assert chunks == 1
    assert store.client.collections == {"cortex_official_docs"}
    payload = store.client.upserted[0]["points"][0].payload
    assert payload["agent_key"] == "cortex_xdr"
    assert payload["product"] == "cortex_xdr"
    assert payload["manufacturer"] == "Palo Alto Networks"
    assert payload["document_id"] == str(document.id)
    assert payload["approval_status"] == "approved"
    assert payload["version"] == "8.5"


def test_agent_knowledge_service_deletes_by_document_id():
    store = _FakeStore()
    store.client.collections.add("cortex_official_docs")
    service = AgentKnowledgeService(store, _FakeEmbedder())
    document = _document()

    asyncio.run(service.delete(document))

    selector = store.client.deleted[0]["points_selector"]
    assert isinstance(selector, models.Filter)
    assert selector.must[0].key == "document_id"
    assert selector.must[0].match.value == str(document.id)
