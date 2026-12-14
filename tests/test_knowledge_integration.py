"""Document ingestion and retrieval against real Qdrant and a local HTTP stub."""

from __future__ import annotations

import json
import os

import pytest

from backend.core.clients.ollama import OllamaClient
from backend.core.clients.qdrant import QdrantVectorStore
from backend.knowledge.embeddings import OllamaEmbedder
from backend.knowledge.ingestion import KnowledgeIngestor
from backend.knowledge.retrieval import COLLECTIONS, KnowledgeRetriever
from tests.support import FakeOllamaServer

TEST_QDRANT_URL = os.environ.get("TEST_QDRANT_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_QDRANT_URL, reason="TEST_QDRANT_URL must be set"),
]

METADATA = {
    "manufacturer": "Palo Alto Networks",
    "product": "cortex_xdr",
    "version": "1.0",
    "category": "agent",
    "doc_type": "official",
    "source": "vendor-doc-1",
    "updated_at": "2024-05-01",
    "approval_status": "approved",
}


def _write_document(root, folder: str, name: str, body: str, **metadata) -> None:
    directory = root / folder
    directory.mkdir(parents=True, exist_ok=True)
    document = directory / name
    document.write_text(body, encoding="utf-8")
    document.with_suffix(f"{document.suffix}.meta.json").write_text(
        json.dumps({**METADATA, **metadata}), encoding="utf-8"
    )


async def test_ingest_approved_documents_and_retrieve(tmp_path):
    server = FakeOllamaServer()
    ollama = OllamaClient(server.base_url)
    store = QdrantVectorStore(TEST_QDRANT_URL)
    embedder = OllamaEmbedder(ollama, "nomic-embed-text")
    try:
        for collection in COLLECTIONS:
            if await store.client.collection_exists(collection):
                await store.client.delete_collection(collection)

        _write_document(
            tmp_path,
            "official",
            "agent-connectivity.md",
            "El agente Cortex XDR reporta agent disconnected cuando pierde "
            "conectividad con el servidor. Verificar el estado del agente.",
        )
        _write_document(
            tmp_path,
            "internal",
            "runbook.md",
            "Procedimiento interno: revisar conectividad del endpoint y el estado del servicio.",
            source="internal-runbook",
            doc_type="internal",
        )
        _write_document(
            tmp_path,
            "resolved_cases",
            "case-1.md",
            "Caso resuelto: agente desconectado por reinicio del servidor.",
            source="case-1",
            doc_type="resolved_case",
            approval_status="draft",
        )

        ingestor = KnowledgeIngestor(store, embedder, tmp_path)
        report = await ingestor.ingest()
        assert report.documents == 2
        assert report.chunks >= 2
        assert any(skipped["document"] == "resolved_cases/case-1.md" for skipped in report.skipped)

        retriever = KnowledgeRetriever(store, embedder)
        results = await retriever.search(
            "agent disconnected conectividad servidor", technology="cortex_xdr", limit=5
        )
        assert results
        sources = {chunk.metadata["source"] for chunk in results}
        assert "vendor-doc-1" in sources
        assert "case-1" not in sources

        filtered = await retriever.search(
            "agent disconnected", technology="cortex_xdr", version="9.9"
        )
        assert filtered == []
    finally:
        for collection in COLLECTIONS:
            try:
                if await store.client.collection_exists(collection):
                    await store.client.delete_collection(collection)
            except Exception:  # noqa: BLE001 - cleanup must not mask failures
                pass
        await ollama.close()
        await store.close()
        server.close()
