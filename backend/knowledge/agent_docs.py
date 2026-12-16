"""Index and remove per-agent documents in Qdrant."""

from __future__ import annotations

import logging
import uuid

from qdrant_client import models

from backend.core.clients.qdrant import QdrantVectorStore
from backend.knowledge.embeddings import OllamaEmbedder
from backend.knowledge.ingestion import chunk_text
from backend.knowledge.retrieval import INTERNAL, OFFICIAL, TECHNICAL_REFERENCE
from backend.models.agent import AgentKnowledgeDocument

logger = logging.getLogger(__name__)

COLLECTION_BY_DOC_TYPE = {
    "official": OFFICIAL,
    "internal": INTERNAL,
    "technical_reference": TECHNICAL_REFERENCE,
}
_NAMESPACE = uuid.UUID("8f3b7a52-0d4a-4f7c-9d2b-6a1e5c8f3b90")


class AgentKnowledgeService:
    def __init__(self, store: QdrantVectorStore, embedder: OllamaEmbedder) -> None:
        self._store = store
        self._embedder = embedder

    async def index(
        self,
        document: AgentKnowledgeDocument,
        *,
        text: str,
        manufacturer: str,
    ) -> int:
        chunks = chunk_text(text)
        if not chunks:
            raise ValueError("El documento no contiene texto indexable.")
        vectors = await self._embedder.embed(chunks)
        await self._ensure_collection(document.collection, len(vectors[0]))
        await self.delete(document)
        points = []
        for index, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
            payload = {
                "manufacturer": manufacturer,
                "product": document.agent_key,
                "agent_key": document.agent_key,
                "version": document.version or "",
                "category": document.category,
                "doc_type": document.doc_type,
                "source": document.source,
                "updated_at": (document.updated_at or document.created_at).date().isoformat(),
                "approval_status": document.approval_status,
                "document_id": str(document.id),
                "document": document.filename,
                "collection": document.collection,
                "chunk_index": index,
                "text": chunk,
            }
            point_id = uuid.uuid5(_NAMESPACE, f"{document.id}:{index}")
            points.append(models.PointStruct(id=str(point_id), vector=vector, payload=payload))
        await self._store.client.upsert(
            collection_name=document.collection, points=points, wait=True
        )
        logger.info(
            "Agent knowledge indexed",
            extra={
                "agent_key": document.agent_key,
                "document_id": str(document.id),
                "collection": document.collection,
                "chunks": len(chunks),
            },
        )
        return len(chunks)

    async def delete(self, document: AgentKnowledgeDocument) -> None:
        exists = await self._store.client.collection_exists(document.collection)
        if not exists:
            return
        await self._store.client.delete(
            collection_name=document.collection,
            points_selector=models.Filter(
                must=[
                    models.FieldCondition(
                        key="document_id", match=models.MatchValue(value=str(document.id))
                    )
                ]
            ),
            wait=True,
        )

    async def _ensure_collection(self, collection: str, dimensions: int) -> None:
        if not await self._store.client.collection_exists(collection):
            await self._store.client.create_collection(
                collection_name=collection,
                vectors_config=models.VectorParams(
                    size=dimensions, distance=models.Distance.COSINE
                ),
            )
        for field_name in (
            "product",
            "agent_key",
            "version",
            "approval_status",
            "source",
            "document_id",
            "doc_type",
            "category",
        ):
            try:
                await self._store.client.create_payload_index(
                    collection_name=collection,
                    field_name=field_name,
                    field_schema=models.PayloadSchemaType.KEYWORD,
                )
            except Exception:  # noqa: BLE001 - index may already exist
                logger.debug("Payload index already present", extra={"field": field_name})
