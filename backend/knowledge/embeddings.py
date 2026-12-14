"""Embedding generation through Ollama."""

from __future__ import annotations

from backend.core.clients.ollama import OllamaClient

DEFAULT_BATCH_SIZE = 32


class OllamaEmbedder:
    """Batch embeddings with a fixed model and dimension check."""

    def __init__(
        self, client: OllamaClient, model: str, *, batch_size: int = DEFAULT_BATCH_SIZE
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        self._client = client
        self._model = model
        self._batch_size = batch_size
        self._dimensions: int | None = None

    @property
    def model(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int | None:
        return self._dimensions

    async def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = texts[start : start + self._batch_size]
            vectors.extend(await self._client.embed(batch, model=self._model))
        if vectors:
            dimensions = len(vectors[0])
            if self._dimensions is None:
                self._dimensions = dimensions
            elif self._dimensions != dimensions:
                raise ValueError("Embedding dimensions changed between batches")
        return vectors

    async def embed_one(self, text: str) -> list[float]:
        return (await self.embed([text]))[0]
