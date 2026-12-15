"""Document retrieval over Qdrant with metadata filters."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from qdrant_client import models

from backend.core.clients.qdrant import QdrantVectorStore
from backend.knowledge.embeddings import OllamaEmbedder

logger = logging.getLogger(__name__)

OFFICIAL = "cortex_official_docs"
INTERNAL = "cortex_internal_docs"
RESOLVED_CASES = "cortex_resolved_cases"
TECHNICAL_REFERENCE = "cortex_technical_reference"

COLLECTIONS = (OFFICIAL, INTERNAL, RESOLVED_CASES, TECHNICAL_REFERENCE)
DEFAULT_COLLECTIONS = (OFFICIAL, INTERNAL, TECHNICAL_REFERENCE)


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    collection: str
    score: float
    text: str
    metadata: dict[str, Any]


class KnowledgeRetriever:
    def __init__(
        self,
        store: QdrantVectorStore,
        embedder: OllamaEmbedder,
        *,
        score_threshold: float = 0.3,
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._score_threshold = score_threshold

    async def search(
        self,
        query: str,
        *,
        technology: str = "cortex_xdr",
        version: str | None = None,
        collections: tuple[str, ...] = DEFAULT_COLLECTIONS,
        limit: int = 5,
    ) -> list[RetrievedChunk]:
        """Search approved documents; infrastructure failures return no results."""
        if not query.strip():
            return []
        available: list[str] = []
        for collection in collections:
            try:
                if await self._store.client.collection_exists(collection):
                    available.append(collection)
            except Exception as exc:  # noqa: BLE001 - retrieval is best effort
                logger.warning(
                    "Knowledge collection check failed",
                    extra={"collection": collection, "error": str(exc)},
                )
        if not available:
            return []
        vector = await self._embedder.embed_one(query)
        conditions = [
            models.FieldCondition(key="product", match=models.MatchValue(value=technology)),
            models.FieldCondition(key="approval_status", match=models.MatchValue(value="approved")),
        ]
        if version:
            conditions.append(
                models.FieldCondition(key="version", match=models.MatchValue(value=version))
            )
        query_filter = models.Filter(must=conditions)

        results: list[RetrievedChunk] = []
        for collection in available:
            try:
                response = await self._store.client.query_points(
                    collection_name=collection,
                    query=vector,
                    query_filter=query_filter,
                    limit=limit,
                    score_threshold=self._score_threshold,
                    with_payload=True,
                )
            except Exception as exc:  # noqa: BLE001 - retrieval must not break analysis
                logger.warning(
                    "Knowledge search failed", extra={"collection": collection, "error": str(exc)}
                )
                continue
            for point in response.points:
                payload = point.payload or {}
                text = payload.get("text")
                if not isinstance(text, str):
                    continue
                results.append(
                    RetrievedChunk(
                        collection=collection,
                        score=float(point.score),
                        text=text,
                        metadata={
                            key: value
                            for key, value in payload.items()
                            if key not in {"text", "embedding"}
                        },
                    )
                )
        results.sort(key=lambda chunk: chunk.score, reverse=True)
        return results[:limit]
