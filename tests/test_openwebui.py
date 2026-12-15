"""Open WebUI connection configuration and sync."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from backend.core.openwebui import apply_openwebui_config, build_openwebui_config


class _OpenWebUIHandler(BaseHTTPRequestHandler):
    status = 200
    requests: list[dict[str, object]] = []

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        self.__class__.requests.append(
            {
                "path": self.path,
                "auth": self.headers.get("Authorization"),
                "body": json.loads(self.rfile.read(length) or b"{}"),
            }
        )
        body = b"{}"
        self.send_response(self.__class__.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        return


def _server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _OpenWebUIHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    return server, f"http://{host}:{port}"


def test_build_config_uses_backend_settings(make_settings):
    settings = make_settings(
        openai_compat_api_key="adapter-key",
        openwebui_openai_base_url="http://backend:8000/v1",
        openwebui_model="auto",
        ollama_chat_model="llama3.1:8b",
    )
    config = build_openwebui_config(settings)

    assert config["openai.api_base_urls"] == ["http://backend:8000/v1"]
    assert config["openai.api_keys"] == ["adapter-key"]
    assert config["ui.default_models"] == ["llama3.1:8b"]


def test_apply_sends_admin_key_and_connection(make_settings):
    _OpenWebUIHandler.status = 200
    _OpenWebUIHandler.requests = []
    server, url = _server()
    try:
        settings = make_settings(
            openwebui_base_url=url,
            openwebui_admin_api_key="admin-key",
            openai_compat_api_key="adapter-key",
        )
        ok, detail = asyncio.run(apply_openwebui_config(settings))
    finally:
        server.shutdown()
        server.server_close()

    assert ok is True
    assert "aplicada" in detail
    request = _OpenWebUIHandler.requests[0]
    assert request["path"] == "/api/v1/configs/import"
    assert request["auth"] == "Bearer admin-key"
    assert request["body"]["config"]["openai.enable"] is True


def test_apply_reports_authentication_failure(make_settings):
    _OpenWebUIHandler.status = 403
    _OpenWebUIHandler.requests = []
    server, url = _server()
    try:
        settings = make_settings(openwebui_base_url=url)
        ok, detail = asyncio.run(apply_openwebui_config(settings))
    finally:
        server.shutdown()
        server.server_close()

    assert ok is False
    assert "OPENWEBUI_ADMIN_API_KEY" in detail
