"""Controlled tools available to specialists.

The model never chooses tools: each specialist profile declares a fixed list and
the deterministic prepare step runs them. Documentation search is backed by the
approved RAG collections; web search is optional and requires an explicitly
configured SearXNG-compatible endpoint.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx

from backend.agents.specialists.cortex_xdr.tools import IncidentContextTool
from backend.agents.tooling import ToolRegistry
from backend.agents.vendor_search import AgentSearchConfig, VendorSiteSearchTool
from backend.config import Settings
from backend.core.db import Database
from backend.core.http_logging import build_http_event_hooks
from backend.knowledge.retrieval import KnowledgeRetriever

logger = logging.getLogger(__name__)

INCIDENT_CONTEXT = "get_incident_context"
DOCUMENTATION_SEARCH = "search_documentation"
WEB_SEARCH = "search_web"
VENDOR_SEARCH = "search_vendor_sites"

DEFAULT_TOOL_NAMES: tuple[str, ...] = (INCIDENT_CONTEXT, DOCUMENTATION_SEARCH)


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    name: str
    label: str
    description: str
    requires_configuration: bool = False


TOOL_DEFINITIONS: tuple[ToolDefinition, ...] = (
    ToolDefinition(
        INCIDENT_CONTEXT,
        "Contexto del incidente",
        "Lee metadatos y archivos del incidente. No devuelve el contenido completo de los logs.",
    ),
    ToolDefinition(
        DOCUMENTATION_SEARCH,
        "Repositorio documental",
        "Busca en las colecciones RAG aprobadas, filtrando por producto y versión.",
    ),
    ToolDefinition(
        WEB_SEARCH,
        "Búsqueda web",
        "Consulta un SearXNG configurado. Está deshabilitada hasta definir WEB_SEARCH_URL.",
        requires_configuration=True,
    ),
    ToolDefinition(
        VENDOR_SEARCH,
        "Sitios de fabricantes",
        "Consulta URLs específicas configuradas por agente, con login opcional.",
        requires_configuration=True,
    ),
)

TOOL_NAMES = tuple(item.name for item in TOOL_DEFINITIONS)
TOOL_BY_NAME = {item.name: item for item in TOOL_DEFINITIONS}


def normalize_tool_names(names: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """Keep known tool names once, preserving the submitted order."""
    seen: set[str] = set()
    result: list[str] = []
    for name in names:
        if name in TOOL_BY_NAME and name not in seen:
            seen.add(name)
            result.append(name)
    return tuple(result)


class DocumentationSearchTool:
    name = DOCUMENTATION_SEARCH
    description = "Busca documentación aprobada en Qdrant por producto y versión."

    def __init__(self, retriever: KnowledgeRetriever | None) -> None:
        self._retriever = retriever

    async def run(
        self, *, query: str, technology: str, version: str | None = None
    ) -> dict[str, Any]:
        if self._retriever is None:
            return {"available": False, "reason": "retriever_not_configured", "results": []}
        try:
            chunks = await self._retriever.search(
                query, technology=technology, version=version, limit=5
            )
        except Exception as exc:  # noqa: BLE001 - retrieval is best effort
            logger.warning(
                "Documentation tool failed",
                extra={"technology": technology, "error": str(exc)},
            )
            return {"available": False, "reason": "retrieval_error", "results": []}
        results = [
            {
                "text": chunk.text[:1600],
                "source": chunk.metadata.get("source"),
                "collection": chunk.collection,
                "score": round(chunk.score, 4),
                "version": chunk.metadata.get("version"),
                "doc_type": chunk.metadata.get("doc_type"),
            }
            for chunk in chunks
        ]
        return {
            "available": bool(results),
            "reason": None if results else "no_approved_documents",
            "results": results,
        }


class WebSearchTool:
    name = WEB_SEARCH
    description = "Busca en un SearXNG configurado y devuelve resultados acotados."

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def run(self, *, query: str) -> dict[str, Any]:
        if not self._settings.web_search_enabled:
            return {"enabled": False, "reason": "disabled", "results": []}
        url = self._settings.web_search_url.strip()
        if not url:
            return {"enabled": False, "reason": "not_configured", "results": []}
        endpoint = url if url.endswith("/search") else f"{url.rstrip('/')}/search"
        headers = {"Accept": "application/json", "User-Agent": "technical-support-agent/0.1"}
        if self._settings.web_search_api_key:
            headers["X-API-Key"] = self._settings.web_search_api_key.get_secret_value()
        try:
            timeout = self._settings.web_search_timeout_seconds
            async with httpx.AsyncClient(
                timeout=timeout,
                event_hooks=build_http_event_hooks(
                    "web_search",
                    max_payload_chars=self._settings.debug_log_payload_max_chars,
                ),
            ) as client:
                response = await client.get(
                    endpoint,
                    params={
                        "q": query[:500],
                        "format": "json",
                        "language": "es",
                        "safesearch": "1",
                    },
                    headers=headers,
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Web search tool failed", extra={"error": str(exc)})
            return {"enabled": True, "reason": "request_failed", "results": []}

        raw_results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(raw_results, list):
            return {"enabled": True, "reason": "invalid_response", "results": []}
        results = []
        for item in raw_results[: self._settings.web_search_max_results]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            link = str(item.get("url") or "").strip()
            content = str(item.get("content") or "").strip()
            if not title or not link.startswith(("http://", "https://")):
                continue
            results.append(
                {
                    "title": title[:200],
                    "url": link[:500],
                    "snippet": content[:800],
                }
            )
        return {
            "enabled": True,
            "reason": None if results else "no_results",
            "results": results,
        }


def build_tool_registry(
    names: tuple[str, ...] | list[str],
    *,
    database: Database,
    retriever: KnowledgeRetriever | None,
    settings: Settings,
    search_config: AgentSearchConfig | None = None,
) -> ToolRegistry:
    tools: list[Any] = []
    for name in normalize_tool_names(names):
        if name == INCIDENT_CONTEXT:
            tools.append(IncidentContextTool(database))
        elif name == DOCUMENTATION_SEARCH:
            tools.append(DocumentationSearchTool(retriever))
        elif name == WEB_SEARCH:
            tools.append(WebSearchTool(settings))
        elif name == VENDOR_SEARCH:
            tools.append(VendorSiteSearchTool(settings, search_config))
    return ToolRegistry(tools)
