"""Provider-neutral contracts shared by chat backends.

The application can use Ollama or an OpenAI-compatible provider such as
OpenRouter. Agents only depend on this small protocol, so routing, prompts and
guardrails stay independent from the transport.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol


class LLMError(RuntimeError):
    """Base error for LLM interactions."""

    def __init__(self, message: str, *, transaction: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.transaction = transaction


class LLMUnavailableError(LLMError):
    """The provider could not be reached (connection, DNS or timeout)."""


class LLMResponseError(LLMError):
    """The provider answered with an HTTP error or an unusable payload."""


class LLMConfigurationError(LLMError):
    """The selected provider is missing required configuration."""


@dataclass(frozen=True)
class LLMModel:
    name: str
    size_bytes: int | None = None
    modified_at: str | None = None
    context_length: int | None = None


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant"]
    content: str


class LLMClient(Protocol):
    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.1,
        num_ctx: int | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> str: ...

    async def list_models(self) -> list[LLMModel]: ...

    async def close(self) -> None: ...
