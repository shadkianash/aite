"""Shared fixtures. Required environment variables are set before app import."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("POSTGRES_PASSWORD", "test-password")
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("LOG_LEVEL", "WARNING")

from backend.config import Settings  # noqa: E402
from tests.support import FakeOllamaServer, FakeOpenRouterServer  # noqa: E402

ENV_KEYS = (
    "APP_NAME",
    "ENVIRONMENT",
    "LOG_LEVEL",
    "LOG_FORMAT",
    "DEBUG_LOG_PAYLOAD_MAX_CHARS",
    "API_HOST",
    "API_PORT",
    "API_ROOT_PATH",
    "API_DOCS_ENABLED",
    "SERVE_UI",
    "SETTINGS_OVERRIDES_ENABLED",
    "API_CORS_ORIGINS",
    "DATABASE_URL",
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_DB",
    "POSTGRES_POOL_SIZE",
    "POSTGRES_POOL_TIMEOUT_SECONDS",
    "POSTGRES_ECHO",
    "QDRANT_URL",
    "QDRANT_API_KEY",
    "QDRANT_TIMEOUT_SECONDS",
    "QDRANT_PREFER_GRPC",
    "OLLAMA_BASE_URL",
    "OLLAMA_CHAT_MODEL",
    "OLLAMA_EMBEDDING_MODEL",
    "OLLAMA_TIMEOUT_SECONDS",
    "OLLAMA_TEMPERATURE",
    "OLLAMA_NUM_CTX",
    "AGENT_LLM_CLASSIFICATION_FALLBACK",
    "AGENT_MAX_QUERY_CHARS",
    "AGENT_MAX_CONTEXT_CHARS",
    "AGENT_MAX_HISTORY_TURNS",
    "OPENAI_COMPAT_API_KEY",
    "WEB_SEARCH_ENABLED",
    "WEB_SEARCH_URL",
    "WEB_SEARCH_API_KEY",
    "WEB_SEARCH_TIMEOUT_SECONDS",
    "WEB_SEARCH_MAX_RESULTS",
    "VENDOR_SEARCH_ALLOW_PRIVATE",
    "VENDOR_SEARCH_TIMEOUT_SECONDS",
    "VENDOR_SEARCH_MAX_BYTES",
    "RESTART_ENABLED",
    "DOCKER_SOCKET_PATH",
    "DOCKER_COMPOSE_PROJECT",
    "OPENWEBUI_ENABLED",
    "OPENWEBUI_BASE_URL",
    "OPENWEBUI_PUBLIC_URL",
    "OPENWEBUI_OPENAI_BASE_URL",
    "OPENWEBUI_MODEL",
    "OPENWEBUI_ADMIN_API_KEY",
    "OPENWEBUI_TIMEOUT_SECONDS",
    "STORAGE_ROOT",
    "KNOWLEDGE_BASE_ROOT",
    "UPLOAD_MAX_FILE_SIZE_MB",
    "UPLOAD_MAX_FILES_PER_REQUEST",
    "UPLOAD_MAX_TOTAL_SIZE_MB",
    "ARCHIVE_MAX_UNCOMPRESSED_SIZE_MB",
    "ARCHIVE_MAX_COMPRESSION_RATIO",
    "HEALTH_CHECK_TIMEOUT_SECONDS",
)


@pytest.fixture
def make_settings(monkeypatch: pytest.MonkeyPatch):
    """Build Settings without interference from the ambient environment or .env."""
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)

    def _factory(**overrides: object) -> Settings:
        overrides.setdefault("postgres_password", "test-password")
        overrides.setdefault("log_level", "WARNING")
        overrides.setdefault("settings_overrides_enabled", False)
        return Settings(_env_file=None, **overrides)  # type: ignore[arg-type]

    return _factory


@pytest.fixture
def fake_ollama() -> FakeOllamaServer:
    """A real local HTTP server that mimics Ollama's /api/tags and /api/chat."""
    server = FakeOllamaServer()
    try:
        yield server
    finally:
        server.close()


@pytest.fixture
def fake_openrouter() -> FakeOpenRouterServer:
    """A real local HTTP server that mimics OpenRouter's models and chat endpoints."""
    server = FakeOpenRouterServer()
    try:
        yield server
    finally:
        server.close()
