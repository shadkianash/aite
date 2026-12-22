"""FastAPI application factory and ASGI entrypoint."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from backend.agents.registry import build_specialists
from backend.agents.supervisor import Supervisor
from backend.api.agent import router as agent_router
from backend.api.agent_knowledge import router as agent_knowledge_router
from backend.api.agents import router as agents_router
from backend.api.chat import router as chat_router
from backend.api.health import router as health_router
from backend.api.incidents import router as incidents_router
from backend.api.integrations import router as integrations_router
from backend.api.openai import router as openai_router
from backend.api.reports import router as reports_router
from backend.api.settings import router as settings_router
from backend.api.system import router as system_router
from backend.api.uploads import router as uploads_router
from backend.config import Settings, get_settings
from backend.core.clients.ollama import OllamaClient
from backend.core.clients.provider import LLMRouter
from backend.core.clients.qdrant import QdrantVectorStore
from backend.core.db import Database
from backend.core.health import build_health_service
from backend.core.logging import configure_logging
from backend.core.middleware import (
    RequestContextMiddleware,
    RequestDebugLoggingMiddleware,
    SecurityHeadersMiddleware,
)
from backend.core.settings_service import DatabaseSettingsStore, SettingsService
from backend.knowledge.agent_docs import AgentKnowledgeService
from backend.knowledge.embeddings import OllamaEmbedder
from backend.knowledge.retrieval import KnowledgeRetriever

logger = logging.getLogger(__name__)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

DESCRIPTION = """
Local, modular AI platform that assists a technical support team working on
cybersecurity products. It ingests log files, normalizes events, correlates
them, retrieves approved documentation and produces structured diagnostics and
downloadable reports. Everything runs on local infrastructure.
"""


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings

    database = Database(
        settings.sqlalchemy_database_url,
        echo=settings.postgres_echo,
        pool_size=settings.postgres_pool_size,
        pool_timeout=settings.postgres_pool_timeout_seconds,
    )
    app.state.database = database
    settings_service = SettingsService(settings, DatabaseSettingsStore(database))
    if settings.settings_overrides_enabled:
        await settings_service.load_overrides()
    app.state.settings_service = settings_service

    qdrant = QdrantVectorStore(
        settings.qdrant_url,
        api_key=settings.qdrant_api_key.get_secret_value() if settings.qdrant_api_key else None,
        timeout_seconds=settings.qdrant_timeout_seconds,
        prefer_grpc=settings.qdrant_prefer_grpc,
        max_payload_chars=settings.debug_log_payload_max_chars,
    )
    ollama = OllamaClient(
        settings.ollama_base_url,
        timeout_seconds=settings.ollama_timeout_seconds,
        max_payload_chars=settings.debug_log_payload_max_chars,
    )
    llm = LLMRouter(
        settings,
        ollama,
        max_payload_chars=settings.debug_log_payload_max_chars,
    )

    app.state.qdrant = qdrant
    app.state.ollama = ollama
    app.state.llm = llm
    embedder = OllamaEmbedder(ollama, settings.ollama_embedding_model)
    app.state.embedder = embedder
    app.state.retriever = KnowledgeRetriever(qdrant, embedder)
    app.state.knowledge_service = AgentKnowledgeService(qdrant, embedder)
    app.state.health_service = build_health_service(
        settings, database=database, qdrant=qdrant, llm=llm
    )
    specialists = await build_specialists(
        settings=settings,
        llm=llm,
        database=database,
        retriever=app.state.retriever,
    )
    app.state.specialists = specialists
    app.state.supervisor = Supervisor(settings=settings, llm=llm, specialists=specialists)
    app.state.started_at = time.monotonic()

    logger.info(
        "Application started",
        extra={
            "environment": settings.environment,
            "qdrant_url": settings.qdrant_url,
            "llm_provider": settings.llm_provider,
            "llm_model": settings.llm_model,
            "ollama_base_url": settings.ollama_base_url,
        },
    )
    try:
        yield
    finally:
        await llm.close()
        await ollama.close()
        await qdrant.close()
        await database.close()
        logger.info("Application stopped")


async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception(
        "Unhandled error",
        extra={"method": request.method, "path": request.url.path},
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_format)

    docs_enabled = settings.api_docs_enabled
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=DESCRIPTION,
        root_path=settings.api_root_path,
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    app.state.settings = settings

    app.add_middleware(
        RequestDebugLoggingMiddleware,
        max_payload_chars=settings.debug_log_payload_max_chars,
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    app.include_router(health_router)
    app.include_router(openai_router)
    app.include_router(agent_router)
    app.include_router(agents_router)
    app.include_router(agent_knowledge_router)
    app.include_router(chat_router)
    app.include_router(incidents_router)
    app.include_router(uploads_router)
    app.include_router(reports_router)
    app.include_router(settings_router)
    app.include_router(system_router)
    app.include_router(integrations_router)

    if settings.serve_ui:
        if not FRONTEND_DIR.is_dir():
            raise RuntimeError(f"Frontend directory not found: {FRONTEND_DIR}")
        app.mount("/ui", StaticFiles(directory=FRONTEND_DIR, html=True), name="ui")

        @app.get("/", include_in_schema=False)
        async def ui_root() -> RedirectResponse:
            return RedirectResponse(url="ui/", status_code=307)

    app.add_exception_handler(Exception, _unhandled_exception_handler)
    return app


app = create_app()
