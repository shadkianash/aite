"""Runtime LLM provider router.

Agents receive one stable client while the active provider can change from the
settings API. The router reuses the shared Ollama client for the default
provider and creates/rotates an OpenRouter client when its connection settings
change.
"""

from __future__ import annotations

import asyncio
from typing import Any

from backend.config import Settings
from backend.core.clients.llm import (
    ChatMessage,
    LLMClient,
    LLMConfigurationError,
    LLMModel,
)
from backend.core.clients.ollama import OllamaClient
from backend.core.clients.openrouter import OpenRouterClient


class LLMRouter:
    def __init__(
        self,
        settings: Settings,
        ollama: OllamaClient,
        *,
        max_payload_chars: int = 50000,
    ) -> None:
        self._settings = settings
        self._ollama = ollama
        self._max_payload_chars = max_payload_chars
        self._openrouter: OpenRouterClient | None = None
        self._openrouter_signature: tuple[str, str, float] | None = None
        self._lock = asyncio.Lock()

    def _openrouter_config(self) -> tuple[str, str, float]:
        key = (
            self._settings.openrouter_api_key.get_secret_value()
            if self._settings.openrouter_api_key
            else ""
        )
        return (
            self._settings.openrouter_base_url,
            key,
            self._settings.openrouter_timeout_seconds,
        )

    async def _client(self) -> LLMClient:
        if self._settings.llm_provider == "ollama":
            return self._ollama
        if self._settings.llm_provider != "openrouter":
            raise LLMConfigurationError(
                f"Proveedor LLM desconocido: {self._settings.llm_provider}."
            )

        signature = self._openrouter_config()
        if self._openrouter is not None and signature == self._openrouter_signature:
            return self._openrouter

        async with self._lock:
            signature = self._openrouter_config()
            if self._openrouter is not None and signature == self._openrouter_signature:
                return self._openrouter
            base_url, api_key, timeout_seconds = signature
            if not api_key:
                raise LLMConfigurationError(
                    "OpenRouter requiere una API key. Configurá OPENROUTER_API_KEY."
                )
            if self._openrouter is not None:
                await self._openrouter.close()
            self._openrouter = OpenRouterClient(
                base_url,
                api_key,
                timeout_seconds=timeout_seconds,
                max_payload_chars=self._max_payload_chars,
                app_name=self._settings.app_name,
            )
            self._openrouter_signature = signature
            return self._openrouter

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.1,
        num_ctx: int | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> str:
        client = await self._client()
        return await client.chat(
            messages,
            model=model,
            temperature=temperature,
            num_ctx=num_ctx,
            response_schema=response_schema,
        )

    async def list_models(self) -> list[LLMModel]:
        return await (await self._client()).list_models()

    async def close(self) -> None:
        if self._openrouter is not None:
            await self._openrouter.close()
            self._openrouter = None
            self._openrouter_signature = None
