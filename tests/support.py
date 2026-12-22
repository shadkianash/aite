"""Helpers shared by the test suite."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from fastapi.testclient import TestClient

from backend.agents.base_agent import BaseSpecialist, SpecialistRequest, SpecialistResult
from backend.config import Settings
from backend.core.health import ComponentStatus, HealthProbe, HealthService, ProbeResult
from backend.main import create_app
from backend.schemas.diagnostic import DiagnosticReport


class StubProbe:
    """Configurable probe used to exercise health aggregation and the HTTP layer."""

    def __init__(
        self,
        name: str,
        *,
        critical: bool = True,
        status: ComponentStatus = ComponentStatus.OK,
        detail: str | None = None,
        delay: float = 0.0,
        error: Exception | None = None,
    ) -> None:
        self.name = name
        self.critical = critical
        self._status = status
        self._detail = detail
        self._delay = delay
        self._error = error

    async def check(self) -> ProbeResult:
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._error is not None:
            raise self._error
        return ProbeResult(status=self._status, detail=self._detail)


class _FakeOllamaHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], models: Sequence[str]) -> None:
        super().__init__(address, _FakeOllamaHandler)
        self.models = list(models)
        self.chat_responses: list[tuple[int, str]] = []
        self.chat_requests: list[dict[str, Any]] = []


def _embedding(text: str) -> list[float]:
    """Deterministic bag-of-words vector so retrieval tests are meaningful."""
    vector = [0.0] * 16
    for word in re.findall(r"\w+", text.lower()):
        vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % 16] += 1.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


class _FakeOllamaHandler(BaseHTTPRequestHandler):
    server: _FakeOllamaHTTPServer

    def do_GET(self) -> None:  # noqa: N802
        if self.path != "/api/tags":
            self._json(404, {"error": "not found"})
            return
        self._json(200, {"models": [{"name": name, "size": 42} for name in self.server.models]})

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            payload = {}
        if self.path == "/api/embed":
            texts = payload.get("input") or []
            if not isinstance(texts, list):
                texts = [str(texts)]
            self._json(200, {"embeddings": [_embedding(text) for text in texts]})
            return
        if self.path != "/api/chat":
            self._json(404, {"error": "not found"})
            return
        self.server.chat_requests.append(payload)

        if not self.server.chat_responses:
            self._json(500, {"error": "no scripted response"})
            return

        status, content = self.server.chat_responses.pop(0)
        if status >= 400:
            self._json(status, {"error": "scripted error"})
            return
        self._json(200, {"message": {"role": "assistant", "content": content}, "done": True})

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        return


class FakeOllamaServer:
    """Real local HTTP server that mimics Ollama's tags and chat endpoints."""

    def __init__(self, models: Sequence[str] = ("gpt-oss:120b-cloud", "nomic-embed-text")) -> None:
        self._server = _FakeOllamaHTTPServer(("127.0.0.1", 0), models)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def chat_requests(self) -> list[dict[str, Any]]:
        return self._server.chat_requests

    def queue_chat(self, content: str, *, status: int = 200) -> None:
        self._server.chat_responses.append((status, content))

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


class _FakeOpenRouterHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        *,
        api_key: str,
        models: Sequence[str],
    ) -> None:
        super().__init__(address, _FakeOpenRouterHandler)
        self.api_key = api_key
        self.models = list(models)
        self.chat_responses: list[tuple[int, str]] = []
        self.chat_requests: list[dict[str, Any]] = []
        self.authorization_headers: list[str | None] = []


class _FakeOpenRouterHandler(BaseHTTPRequestHandler):
    server: _FakeOpenRouterHTTPServer

    def _authorized(self) -> bool:
        header = self.headers.get("Authorization")
        self.server.authorization_headers.append(header)
        if header != f"Bearer {self.server.api_key}":
            self._json(401, {"error": {"message": "invalid api key"}})
            return False
        return True

    def do_GET(self) -> None:  # noqa: N802
        if self.path != "/api/v1/models":
            self._json(404, {"error": {"message": "not found"}})
            return
        if not self._authorized():
            return
        self._json(
            200,
            {
                "data": [
                    {"id": name, "context_length": 128000, "created": 1700000000}
                    for name in self.server.models
                ]
            },
        )

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/api/v1/chat/completions":
            self._json(404, {"error": {"message": "not found"}})
            return
        if not self._authorized():
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            payload = {}
        self.server.chat_requests.append(payload)
        if not self.server.chat_responses:
            self._json(500, {"error": {"message": "no scripted response"}})
            return
        status, content = self.server.chat_responses.pop(0)
        if status >= 400:
            self._json(status, {"error": {"message": "scripted error"}})
            return
        self._json(
            200,
            {
                "id": "chatcmpl-test",
                "choices": [{"message": {"role": "assistant", "content": content}}],
            },
        )

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        return


class FakeOpenRouterServer:
    """Real local HTTP server that mimics OpenRouter's models and chat endpoints."""

    def __init__(
        self,
        *,
        api_key: str = "test-key",
        models: Sequence[str] = ("openai/gpt-4o-mini", "anthropic/claude-3.5-sonnet"),
    ) -> None:
        self._server = _FakeOpenRouterHTTPServer(("127.0.0.1", 0), api_key=api_key, models=models)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/api/v1"

    @property
    def chat_requests(self) -> list[dict[str, Any]]:
        return self._server.chat_requests

    @property
    def authorization_headers(self) -> list[str | None]:
        return self._server.authorization_headers

    def queue_chat(self, content: str, *, status: int = 200) -> None:
        self._server.chat_responses.append((status, content))

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


class StubSpecialist(BaseSpecialist):
    """Specialist double that returns a scripted result without calling a model."""

    key = "cortex_xdr"
    label = "Stub Cortex XDR"

    def __init__(self, result: SpecialistResult) -> None:
        self._result = result
        super().__init__(llm=None, settings=None)  # type: ignore[arg-type]

    @property
    def system_prompt(self) -> str:
        return "stub"

    def build_messages(self, request: SpecialistRequest, context: dict[str, Any]) -> list[Any]:
        return []

    async def run(self, request: SpecialistRequest) -> SpecialistResult:
        return self._result


def make_report(**overrides: Any) -> DiagnosticReport:
    data: dict[str, Any] = {
        "summary": "El agente Cortex XDR no reporta al servidor.",
        "environment": ["Cortex XDR"],
        "evidence": [],
        "timeline": [],
        "technical_analysis": "Sin evidencia suficiente para confirmar una causa.",
        "hypotheses": [],
        "related_documentation": [],
        "validation_procedures": ["Verificar conectividad del agente con el servidor"],
        "next_steps": ["Solicitar logs del agente"],
        "additional_information_needed": ["Logs del agente"],
        "facts": [],
        "not_available": ["Versión del agente"],
    }
    data.update(overrides)
    return DiagnosticReport.model_validate(data)


@contextmanager
def app_client(
    settings: Settings,
    probes: Sequence[HealthProbe],
    *,
    timeout_seconds: float = 1.0,
) -> Iterator[TestClient]:
    """Start the real application and replace only the probe set."""
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.health_service = HealthService(probes, timeout_seconds=timeout_seconds)
        yield client
