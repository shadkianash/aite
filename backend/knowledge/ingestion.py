"""Document ingestion into Qdrant.

Only documents with a metadata sidecar and ``approval_status == "approved"``
are indexed. Resolved cases follow the same rule: an incident never becomes
permanent knowledge without human validation.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from qdrant_client import models

from backend.config import get_settings
from backend.core.clients.ollama import OllamaClient
from backend.core.clients.qdrant import QdrantVectorStore
from backend.knowledge.embeddings import OllamaEmbedder
from backend.knowledge.retrieval import (
    INTERNAL,
    OFFICIAL,
    RESOLVED_CASES,
    TECHNICAL_REFERENCE,
)

logger = logging.getLogger(__name__)

FOLDER_COLLECTIONS = {
    "official": OFFICIAL,
    "internal": INTERNAL,
    "resolved_cases": RESOLVED_CASES,
    "technical_reference": TECHNICAL_REFERENCE,
}
SUPPORTED_SUFFIXES = {".md", ".txt"}
REQUIRED_METADATA = (
    "manufacturer",
    "product",
    "category",
    "doc_type",
    "source",
    "updated_at",
    "approval_status",
)
_NAMESPACE = uuid.UUID("6f1b3c1e-8f0a-4b7e-9c4a-2b1d5e6f7a8b")


@dataclass
class IngestionReport:
    documents: int = 0
    chunks: int = 0
    skipped: list[dict[str, str]] = field(default_factory=list)
    collections: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "documents": self.documents,
            "chunks": self.chunks,
            "skipped": self.skipped,
            "collections": self.collections,
        }


def chunk_text(text: str, *, max_chars: int = 1200, overlap: int = 150) -> list[str]:
    """Pack paragraphs into chunks, splitting long ones with a small overlap."""
    if max_chars < 200 or overlap < 0 or overlap >= max_chars:
        raise ValueError("Invalid chunk configuration")
    paragraphs = [paragraph.strip() for paragraph in text.split("\n\n") if paragraph.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        while len(paragraph) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(paragraph[:max_chars])
            paragraph = paragraph[max_chars - overlap :]
        candidate = f"{current}\n\n{paragraph}".strip() if current else paragraph
        if len(candidate) <= max_chars:
            current = candidate
        else:
            chunks.append(current)
            current = paragraph
    if current:
        chunks.append(current)
    return chunks


def load_metadata(document: Path) -> dict[str, str]:
    sidecar = document.with_suffix(document.suffix + ".meta.json")
    if not sidecar.is_file():
        raise ValueError("Falta el sidecar .meta.json")
    try:
        metadata = json.loads(sidecar.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError("El sidecar no es JSON válido") from exc
    if not isinstance(metadata, dict):
        raise ValueError("El sidecar debe ser un objeto JSON")
    missing = [key for key in REQUIRED_METADATA if not metadata.get(key)]
    if missing:
        raise ValueError(f"Metadatos incompletos: {', '.join(missing)}")
    approval = str(metadata["approval_status"])
    if approval not in {"approved", "draft"}:
        raise ValueError("approval_status debe ser 'approved' o 'draft'")
    try:
        date.fromisoformat(str(metadata["updated_at"]))
    except ValueError as exc:
        raise ValueError("updated_at debe ser una fecha ISO (YYYY-MM-DD)") from exc
    return {key: str(value) for key, value in metadata.items()}


class KnowledgeIngestor:
    def __init__(
        self,
        store: QdrantVectorStore,
        embedder: OllamaEmbedder,
        root: Path,
        *,
        max_chars: int = 1200,
        overlap: int = 150,
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._root = root
        self._max_chars = max_chars
        self._overlap = overlap

    async def ingest(self, *, dry_run: bool = False) -> IngestionReport:
        report = IngestionReport()
        for folder, collection in FOLDER_COLLECTIONS.items():
            directory = self._root / folder
            if not directory.is_dir():
                continue
            for document in sorted(directory.rglob("*")):
                if not document.is_file() or document.suffix.lower() not in SUPPORTED_SUFFIXES:
                    continue
                await self._ingest_document(document, collection, report, dry_run=dry_run)
        return report

    async def _ingest_document(
        self,
        document: Path,
        collection: str,
        report: IngestionReport,
        *,
        dry_run: bool,
    ) -> None:
        relative = str(document.relative_to(self._root))
        try:
            metadata = load_metadata(document)
        except ValueError as exc:
            report.skipped.append({"document": relative, "reason": str(exc)})
            return
        if metadata["approval_status"] != "approved":
            report.skipped.append(
                {"document": relative, "reason": "approval_status distinto de approved"}
            )
            return

        text = document.read_text(encoding="utf-8", errors="replace")
        chunks = chunk_text(text, max_chars=self._max_chars, overlap=self._overlap)
        if not chunks:
            report.skipped.append({"document": relative, "reason": "documento vacío"})
            return
        report.documents += 1
        report.chunks += len(chunks)
        report.collections[collection] = report.collections.get(collection, 0) + len(chunks)
        if dry_run:
            return

        vectors = await self._embedder.embed(chunks)
        dimensions = len(vectors[0])
        await self._ensure_collection(collection, dimensions)
        await self._delete_source(collection, metadata["source"])

        points = []
        for index, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
            payload = {
                **metadata,
                "collection": collection,
                "document": relative,
                "chunk_index": index,
                "text": chunk,
            }
            point_id = uuid.uuid5(_NAMESPACE, f"{collection}:{metadata['source']}:{index}")
            points.append(models.PointStruct(id=str(point_id), vector=vector, payload=payload))
        await self._store.client.upsert(collection_name=collection, points=points, wait=True)

    async def _ensure_collection(self, collection: str, dimensions: int) -> None:
        exists = await self._store.client.collection_exists(collection)
        if not exists:
            await self._store.client.create_collection(
                collection_name=collection,
                vectors_config=models.VectorParams(
                    size=dimensions, distance=models.Distance.COSINE
                ),
            )
        for field_name in ("product", "version", "approval_status", "source"):
            try:
                await self._store.client.create_payload_index(
                    collection_name=collection,
                    field_name=field_name,
                    field_schema=models.PayloadSchemaType.KEYWORD,
                )
            except Exception:  # noqa: BLE001 - index may already exist
                logger.debug("Payload index already present", extra={"field": field_name})

    async def _delete_source(self, collection: str, source: str) -> None:
        await self._store.client.delete(
            collection_name=collection,
            points_selector=models.Filter(
                must=[models.FieldCondition(key="source", match=models.MatchValue(value=source))]
            ),
            wait=True,
        )


async def _run(path: Path, *, dry_run: bool) -> None:
    settings = get_settings()
    ollama = OllamaClient(
        settings.ollama_base_url,
        timeout_seconds=settings.ollama_timeout_seconds,
        max_payload_chars=settings.debug_log_payload_max_chars,
    )
    store = QdrantVectorStore(
        settings.qdrant_url,
        api_key=settings.qdrant_api_key.get_secret_value() if settings.qdrant_api_key else None,
        timeout_seconds=settings.qdrant_timeout_seconds,
        prefer_grpc=settings.qdrant_prefer_grpc,
        max_payload_chars=settings.debug_log_payload_max_chars,
    )
    try:
        ingestor = KnowledgeIngestor(
            store, OllamaEmbedder(ollama, settings.ollama_embedding_model), path
        )
        report = await ingestor.ingest(dry_run=dry_run)
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    finally:
        await ollama.close()
        await store.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Index approved documents into Qdrant")
    parser.add_argument("--path", type=Path, default=Path("knowledge-base/cortex_xdr"))
    parser.add_argument("--dry-run", action="store_true")
    arguments = parser.parse_args()
    asyncio.run(_run(arguments.path, dry_run=arguments.dry_run))


if __name__ == "__main__":
    main()
