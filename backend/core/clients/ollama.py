"""Async client for an externally managed Ollama instance.

Ollama is not part of this Docker Compose stack: its address is configured
through ``OLLAMA_BASE_URL``. The client covers model discovery, chat completion
and structured JSON output (``format`` with a JSON schema, Ollama >= 0.5).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import httpx


class OllamaError(RuntimeError):
    """Base error for Ollama interactions."""


class OllamaUnavailableError(OllamaError):
    """Ollama could not be reached (connection, DNS or timeout)."""


class OllamaResponseError(OllamaError):
    """Ollama answered with an HTTP error or an unusable payload."""


@dataclass(frozen=True)
class OllamaModel:
    name: str
    size_bytes: int | None = None
    modified_at: str | None = None


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant"]
    content: str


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

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.1,
        num_ctx: int | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> str:
        """Run a non-streaming chat completion and return the message content."""
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
            "options": {"temperature": temperature},
        }
        if num_ctx is not None:
            payload["options"]["num_ctx"] = num_ctx
        if response_schema is not None:
            payload["format"] = response_schema

        try:
            response = await self._client.post("/api/chat", json=payload)
        except httpx.HTTPError as exc:
            raise OllamaUnavailableError(f"Ollama request failed ({type(exc).__name__})") from exc

        if response.status_code >= 400:
            raise OllamaResponseError(f"Ollama returned HTTP {response.status_code}")

        try:
            data = response.json()
        except ValueError as exc:
            raise OllamaResponseError("Ollama returned a non-JSON response") from exc

        content = (data.get("message") or {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise OllamaResponseError("Ollama returned an empty message")
        return content

    async def close(self) -> None:
        await self._client.aclose()
