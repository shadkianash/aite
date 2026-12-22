"""OpenRouter client using its OpenAI-compatible chat completions API.

OpenRouter is optional: the application keeps Ollama as the default provider and
only uses this client when ``LLM_PROVIDER=openrouter``. The API key is sent only
in the Authorization header and is redacted by the HTTP tracing hooks.
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from backend.core.clients.llm import (
    ChatMessage,
    LLMConfigurationError,
    LLMModel,
    LLMResponseError,
    LLMUnavailableError,
)
from backend.core.diagnostics import build_transaction
from backend.core.http_logging import build_http_event_hooks

PROVIDER = "openrouter"


class OpenRouterClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout_seconds: float = 120.0,
        max_payload_chars: int = 50000,
        app_name: str = "Technical Support AI Agent",
    ) -> None:
        if not api_key.strip():
            raise LLMConfigurationError(
                "OpenRouter requiere una API key. Configurá OPENROUTER_API_KEY."
            )
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=f"{self.base_url}/",
            timeout=timeout_seconds,
            headers={
                "Authorization": f"Bearer {api_key.strip()}",
                "X-Title": app_name,
            },
            event_hooks=build_http_event_hooks(PROVIDER, max_payload_chars=max_payload_chars),
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        operation: str,
        payload: dict[str, Any] | None = None,
    ) -> tuple[httpx.Request, httpx.Response, float]:
        request = self._client.build_request(method, path, json=payload)
        started = time.perf_counter()
        try:
            response = await self._client.send(request)
        except httpx.HTTPError as exc:
            transaction = await build_transaction(
                PROVIDER,
                request,
                operation=operation,
                error=f"{type(exc).__name__}: {exc}",
                started=started,
            )
            raise LLMUnavailableError(
                f"OpenRouter request failed ({type(exc).__name__})",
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
    ) -> LLMResponseError:
        transaction = await build_transaction(
            PROVIDER,
            request,
            operation=operation,
            response=response,
            body=response.content,
            started=started,
        )
        return LLMResponseError(message, transaction=transaction)

    @staticmethod
    def _provider_error(response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return ""
        error = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(error, dict):
            message = error.get("message")
            return str(message).strip()[:300] if message else ""
        if isinstance(error, str):
            return error.strip()[:300]
        return ""

    async def list_models(self) -> list[LLMModel]:
        request, response, started = await self._request("GET", "models", operation="list_models")
        if response.status_code >= 400:
            detail = self._provider_error(response)
            suffix = f": {detail}" if detail else ""
            raise await self._response_error(
                request,
                response,
                started,
                operation="list_models",
                message=f"OpenRouter returned HTTP {response.status_code}{suffix}",
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise await self._response_error(
                request,
                response,
                started,
                operation="list_models",
                message="OpenRouter returned a non-JSON response",
            ) from exc

        items = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise await self._response_error(
                request,
                response,
                started,
                operation="list_models",
                message="OpenRouter returned an unexpected models payload",
            )

        models: list[LLMModel] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("id")
            if not isinstance(name, str) or not name.strip():
                continue
            created = item.get("created")
            context_length = item.get("context_length")
            models.append(
                LLMModel(
                    name=name,
                    modified_at=str(created) if created is not None else None,
                    context_length=context_length if isinstance(context_length, int) else None,
                )
            )
        return models

    @staticmethod
    def _with_schema(
        messages: list[ChatMessage], response_schema: dict[str, Any] | None
    ) -> list[ChatMessage]:
        if response_schema is None:
            return list(messages)
        schema = json.dumps(response_schema, ensure_ascii=False)
        instruction = (
            "Respondé únicamente con JSON válido que cumpla exactamente este JSON Schema:\n"
            f"{schema}"
        )
        if messages and messages[0].role == "system":
            return [
                ChatMessage(role="system", content=f"{messages[0].content}\n\n{instruction}"),
                *messages[1:],
            ]
        return [ChatMessage(role="system", content=instruction), *messages]

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.1,
        num_ctx: int | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> str:
        if not model.strip():
            raise LLMConfigurationError(
                "OpenRouter requiere un modelo. Configurá OPENROUTER_MODEL."
            )
        payload: dict[str, Any] = {
            "model": model.strip(),
            "messages": [
                {"role": message.role, "content": message.content}
                for message in self._with_schema(messages, response_schema)
            ],
            "temperature": temperature,
            "stream": False,
        }
        if response_schema is not None:
            payload["response_format"] = {"type": "json_object"}

        request, response, started = await self._request(
            "POST", "chat/completions", operation="chat", payload=payload
        )
        if response.status_code >= 400:
            detail = self._provider_error(response)
            suffix = f": {detail}" if detail else ""
            raise await self._response_error(
                request,
                response,
                started,
                operation="chat",
                message=f"OpenRouter returned HTTP {response.status_code}{suffix}",
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise await self._response_error(
                request,
                response,
                started,
                operation="chat",
                message="OpenRouter returned a non-JSON response",
            ) from exc

        choices = data.get("choices") if isinstance(data, dict) else None
        choice = choices[0] if isinstance(choices, list) and choices else None
        message = choice.get("message") if isinstance(choice, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            content = "\n".join(
                str(part.get("text", ""))
                for part in content
                if isinstance(part, dict) and part.get("text")
            )
        if not isinstance(content, str) or not content.strip():
            raise await self._response_error(
                request,
                response,
                started,
                operation="chat",
                message="OpenRouter returned an empty message",
            )
        return content

    async def close(self) -> None:
        await self._client.aclose()
