"""Async Qdrant access layer."""

from __future__ import annotations

from qdrant_client import AsyncQdrantClient

from backend.core.http_logging import build_http_event_hooks


class QdrantVectorStore:
    """Thin wrapper around the async Qdrant client.

    Collections and ingestion belong to the RAG phase; this wrapper provides
    connectivity so the API and health checks do not depend on the RAG layer.
    """

    def __init__(
        self,
        url: str,
        *,
        api_key: str | None = None,
        timeout_seconds: float = 10.0,
        prefer_grpc: bool = False,
        max_payload_chars: int = 50000,
    ) -> None:
        self.url = url
        self._client = AsyncQdrantClient(
            url=url,
            api_key=api_key,
            timeout=max(1, int(round(timeout_seconds))),
            prefer_grpc=prefer_grpc,
            event_hooks=build_http_event_hooks("qdrant", max_payload_chars=max_payload_chars),
        )

    @property
    def client(self) -> AsyncQdrantClient:
        return self._client

    async def list_collections(self) -> list[str]:
        response = await self._client.get_collections()
        return [collection.name for collection in response.collections]

    async def close(self) -> None:
        await self._client.close()
