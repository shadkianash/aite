"""Minimal async client for an externally managed Ollama instance.

Ollama is not part of this Docker Compose stack: its address is configured
through ``OLLAMA_BASE_URL``. This module only covers connectivity and model
discovery; generation calls are added with the agent layer.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class OllamaModel:
    name: str
    size_bytes: int | None = None
    modified_at: str | None = None


class OllamaClient:
    def __init__(self, base_url: str, *, timeout_seconds: float = 60.0) -> None:
        self.base_url = base_url
        self._client = httpx.AsyncClient(base_url=base_url, timeout=timeout_seconds)

    async def list_models(self) -> list[OllamaModel]:
        response = await self._client.get("/api/tags")
        response.raise_for_status()
        payload = response.json()

        models: list[OllamaModel] = []
        for item in payload.get("models", []):
            name = item.get("name") or item.get("model")
            if not name:
                continue
            models.append(
                OllamaModel(
                    name=name,
                    size_bytes=item.get("size"),
                    modified_at=item.get("modified_at"),
                )
            )
        return models

    async def close(self) -> None:
        await self._client.aclose()
