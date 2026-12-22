"""Dependency health probes and aggregation for the readiness endpoint."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from backend.config import Settings
from backend.core.clients.llm import LLMClient
from backend.core.clients.qdrant import QdrantVectorStore
from backend.core.db import Database

logger = logging.getLogger(__name__)


class ComponentStatus(str, Enum):
    OK = "ok"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class ProbeResult:
    status: ComponentStatus = ComponentStatus.OK
    detail: str | None = None


@dataclass(frozen=True)
class ComponentHealth:
    name: str
    critical: bool
    status: ComponentStatus
    latency_ms: float
    detail: str | None = None


@dataclass(frozen=True)
class HealthReport:
    status: ComponentStatus
    components: Sequence[ComponentHealth]


class HealthProbe(Protocol):
    name: str
    critical: bool

    async def check(self) -> ProbeResult: ...


class PostgresProbe:
    name = "postgres"
    critical = True

    def __init__(self, database: Database) -> None:
        self._database = database

    async def check(self) -> ProbeResult:
        version = await self._database.ping()
        return ProbeResult(detail=version.split(" on ")[0][:120])


class QdrantProbe:
    name = "qdrant"
    critical = True

    def __init__(self, store: QdrantVectorStore) -> None:
        self._store = store

    async def check(self) -> ProbeResult:
        collections = await self._store.list_collections()
        return ProbeResult(detail=f"{len(collections)} collection(s)")


class LLMProbe:
    critical = False

    def __init__(
        self,
        client: LLMClient,
        *,
        name: str = "ollama",
        required_models: Sequence[str] = (),
    ) -> None:
        self.name = name
        self._client = client
        self._required_models = tuple(required_models)

    async def check(self) -> ProbeResult:
        available = {model.name for model in await self._client.list_models()}
        missing = [model for model in self._required_models if not _model_present(model, available)]
        if missing:
            return ProbeResult(
                status=ComponentStatus.DEGRADED,
                detail=f"reachable; configured model(s) not pulled: {', '.join(missing)}",
            )
        return ProbeResult(detail=f"reachable; {len(available)} model(s) available")


def _model_present(required: str, available: set[str]) -> bool:
    if required in available:
        return True
    return ":" not in required and f"{required}:latest" in available


class HealthService:
    """Runs probes concurrently and aggregates their results."""

    def __init__(self, probes: Sequence[HealthProbe], *, timeout_seconds: float = 3.0) -> None:
        self._probes = tuple(probes)
        self._timeout_seconds = timeout_seconds

    async def check(self) -> HealthReport:
        components = await asyncio.gather(*(self._run_probe(probe) for probe in self._probes))
        return HealthReport(status=_aggregate(components), components=components)

    async def _run_probe(self, probe: HealthProbe) -> ComponentHealth:
        started = time.perf_counter()
        try:
            result = await asyncio.wait_for(probe.check(), timeout=self._timeout_seconds)
        except TimeoutError:
            return ComponentHealth(
                name=probe.name,
                critical=probe.critical,
                status=ComponentStatus.UNAVAILABLE,
                latency_ms=_elapsed_ms(started),
                detail=f"timed out after {self._timeout_seconds:g}s",
            )
        except Exception as exc:
            logger.warning(
                "Health probe failed",
                extra={"component": probe.name, "error": repr(exc)},
            )
            return ComponentHealth(
                name=probe.name,
                critical=probe.critical,
                status=ComponentStatus.UNAVAILABLE,
                latency_ms=_elapsed_ms(started),
                detail=_describe_error(exc),
            )
        return ComponentHealth(
            name=probe.name,
            critical=probe.critical,
            status=result.status,
            latency_ms=_elapsed_ms(started),
            detail=result.detail,
        )


def _aggregate(components: Sequence[ComponentHealth]) -> ComponentStatus:
    if any(c.critical and c.status is ComponentStatus.UNAVAILABLE for c in components):
        return ComponentStatus.UNAVAILABLE
    if any(c.status is not ComponentStatus.OK for c in components):
        return ComponentStatus.DEGRADED
    return ComponentStatus.OK


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)


def _describe_error(exc: Exception) -> str:
    message = str(exc).strip()
    return f"{type(exc).__name__}: {message[:200]}" if message else type(exc).__name__


# Backwards-compatible name used by callers that only know Ollama.
OllamaProbe = LLMProbe


def build_health_service(
    settings: Settings,
    *,
    database: Database,
    qdrant: QdrantVectorStore,
    llm: LLMClient | None = None,
    ollama: LLMClient | None = None,
) -> HealthService:
    client = llm or ollama
    if client is None:
        raise ValueError("build_health_service requires llm or ollama")
    provider = settings.llm_provider
    if provider == "openrouter":
        required = (settings.llm_model,) if settings.llm_model else ()
    else:
        required = (settings.ollama_chat_model, settings.ollama_embedding_model)
    return HealthService(
        [
            PostgresProbe(database),
            QdrantProbe(qdrant),
            LLMProbe(client, name=provider, required_models=required),
        ],
        timeout_seconds=settings.health_check_timeout_seconds,
    )
