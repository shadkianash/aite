"""Controlled specialist tools and their configuration surface."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from backend.agents.skills import (
    DEFAULT_TOOL_NAMES,
    DOCUMENTATION_SEARCH,
    VENDOR_SEARCH,
    WEB_SEARCH,
    DocumentationSearchTool,
    WebSearchTool,
    build_tool_registry,
    normalize_tool_names,
)
from backend.knowledge.retrieval import RetrievedChunk


class _SearchHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if not self.path.startswith("/search?"):
            self.send_response(404)
            self.end_headers()
            return
        body = json.dumps(
            {
                "results": [
                    {
                        "title": "Cortex XDR agent troubleshooting",
                        "url": "https://docs.example.test/cortex",
                        "content": "Revisar conectividad del agente.",
                    },
                    {"title": "sin url", "url": "javascript:alert(1)", "content": "descartar"},
                ]
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        return


class _StubRetriever:
    async def search(
        self, query: str, *, technology: str, version: str | None = None, limit: int = 5
    ):
        return [
            RetrievedChunk(
                collection="cortex_official_docs",
                score=0.91,
                text="Documentación oficial de prueba",
                metadata={"source": "doc.pdf", "version": "8.5", "doc_type": "official"},
            )
        ]


def test_normalize_tool_names_keeps_known_tools_in_order():
    assert normalize_tool_names([WEB_SEARCH, "unknown", DOCUMENTATION_SEARCH, WEB_SEARCH]) == (
        WEB_SEARCH,
        DOCUMENTATION_SEARCH,
    )


async def test_documentation_tool_returns_approved_chunks():
    tool = DocumentationSearchTool(_StubRetriever())
    result = await tool.run(query="agente sin conexión", technology="cortex_xdr")

    assert result["available"] is True
    assert result["results"][0]["collection"] == "cortex_official_docs"
    assert result["results"][0]["source"] == "doc.pdf"


def test_web_search_tool_uses_configured_endpoint(make_settings):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _SearchHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        settings = make_settings(
            web_search_enabled=True,
            web_search_url=f"http://{host}:{port}",
        )
        result = asyncio.run(WebSearchTool(settings).run(query="Cortex XDR"))
    finally:
        server.shutdown()
        server.server_close()

    assert result["enabled"] is True
    assert len(result["results"]) == 1
    assert result["results"][0]["url"] == "https://docs.example.test/cortex"


def test_registry_contains_selected_tools(make_settings):
    from backend.core.db import Database

    database = Database("postgresql+psycopg://tsa:test@127.0.0.1:1/test")
    try:
        registry = build_tool_registry(
            [*DEFAULT_TOOL_NAMES, WEB_SEARCH, VENDOR_SEARCH],
            database=database,
            retriever=None,
            settings=make_settings(),
        )
        assert set(registry.names()) == {*DEFAULT_TOOL_NAMES, WEB_SEARCH, VENDOR_SEARCH}
    finally:
        asyncio.run(database.close())
