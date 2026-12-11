"""Shared fixtures. Required environment variables are set before app import."""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

os.environ.setdefault("POSTGRES_PASSWORD", "test-password")
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("LOG_LEVEL", "WARNING")

from backend.config import Settings  # noqa: E402

ENV_KEYS = (
    "APP_NAME",
    "ENVIRONMENT",
    "LOG_LEVEL",
    "LOG_FORMAT",
    "API_HOST",
    "API_PORT",
    "API_ROOT_PATH",
    "API_DOCS_ENABLED",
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
        return Settings(_env_file=None, **overrides)  # type: ignore[arg-type]

    return _factory


@pytest.fixture
def fake_ollama() -> str:
    """A real local HTTP server that mimics the Ollama /api/tags endpoint."""
    models = ["llama3.1:8b", "nomic-embed-text"]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path != "/api/tags":
                self.send_error(404)
                return
            body = json.dumps({"models": [{"name": name, "size": 42} for name in models]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
