"""Async client for an externally managed Ollama instance.

Ollama is not part of this Docker Compose stack: its address is configured
through ``OLLAMA_BASE_URL``. The client covers model discovery, chat completion
and structured JSON output (``format`` with a JSON schema, Ollama >= 0.5).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from backend.core.diagnostics import build_transaction
from backend.core.http_logging import build_http_event_hooks


class OllamaError(RuntimeError):
    """Base error for Ollama interactions."""

    def __init__(self, message: str, *, transaction: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.transaction = transaction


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
    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 60.0,
        max_payload_chars: int = 50000,
    ) -> None:
        self.base_url = base_url
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout_seconds,
            event_hooks=build_http_event_hooks("ollama", max_payload_chars=max_payload_chars),
        )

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

    async def _post(
        self,
        path: str,
        *,
        payload: dict[str, Any],
        operation: str,
    ) -> tuple[httpx.Request, httpx.Response, float]:
        request = self._client.build_request("POST", path, json=payload)
        started = time.perf_counter()
        try:
            response = await self._client.send(request)
        except httpx.HTTPError as exc:
            transaction = await build_transaction(
                "ollama",
                request,
                operation=operation,
                error=f"{type(exc).__name__}: {exc}",
                started=started,
            )
            raise OllamaUnavailableError(
                f"Ollama request failed ({type(exc).__name__})",
                transaction=transaction,
            ) from exc
        return request, response, started

    async def _response_error(
        self,
        request: httpx.Request,
        response: httpx.Response,
        started: float,
        *,
        operation: str,
        message: str,
    ) -> OllamaResponseError:
        transaction = await build_transaction(
            "ollama",
            request,
            operation=operation,
            response=response,
            body=response.content,
            started=started,
        )
        return OllamaResponseError(message, transaction=transaction)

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

        request, response, started = await self._post(
            "/api/chat", payload=payload, operation="chat"
        )
        if response.status_code >= 400:
            raise await self._response_error(
                request,
                response,
                started,
                operation="chat",
                message=f"Ollama returned HTTP {response.status_code}",
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise await self._response_error(
                request,
                response,
                started,
                operation="chat",
                message="Ollama returned a non-JSON response",
            ) from exc

        content = (data.get("message") or {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise await self._response_error(
                request,
                response,
                started,
                operation="chat",
                message="Ollama returned an empty message",
            )
        return content

    async def embed(self, texts: list[str], *, model: str) -> list[list[float]]:
        """Return one embedding per input text using Ollama's embed API."""
        if not texts:
            return []
        request, response, started = await self._post(
            "/api/embed",
            payload={"model": model, "input": texts},
            operation="embed",
        )

        if response.status_code == 404:
            return [await self._embed_single(text, model) for text in texts]
        if response.status_code >= 400:
            raise await self._response_error(
                request,
                response,
                started,
                operation="embed",
                message=f"Ollama returned HTTP {response.status_code}",
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise await self._response_error(
                request,
                response,
                started,
                operation="embed",
                message="Ollama returned a non-JSON response",
            ) from exc

        embeddings = data.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(texts):
            raise await self._response_error(
                request,
                response,
                started,
                operation="embed",
                message="Ollama returned an unexpected embeddings payload",
            )
        dimensions = len(embeddings[0]) if embeddings else 0
        if not dimensions or any(len(vector) != dimensions for vector in embeddings):
            raise await self._response_error(
                request,
                response,
                started,
                operation="embed",
                message="Ollama returned embeddings with inconsistent dimensions",
            )
        return embeddings

    async def _embed_single(self, text: str, model: str) -> list[float]:
        request, response, started = await self._post(
            "/api/embeddings",
            payload={"model": model, "prompt": text},
            operation="embed",
        )
        if response.status_code >= 400:
            raise await self._response_error(
                request,
                response,
                started,
                operation="embed",
                message=f"Ollama returned HTTP {response.status_code}",
            )
        try:
            embedding = response.json().get("embedding")
        except ValueError as exc:
            raise await self._response_error(
                request,
                response,
                started,
                operation="embed",
                message="Ollama returned a non-JSON response",
            ) from exc
        if not isinstance(embedding, list) or not embedding:
            raise await self._response_error(
                request,
                response,
                started,
                operation="embed",
                message="Ollama returned an empty embedding",
            )
        return embedding

    async def close(self) -> None:
        await self._client.aclose()
