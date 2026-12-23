"""Vendor site search: URL allowlist, login and SSRF guardrails."""

from __future__ import annotations

import asyncio
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from backend.agents.vendor_search import AgentSearchConfig, VendorSiteSearchTool, _with_query


class _VendorHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode()
        if self.path != "/login" or "user=demo" not in body or "pass=secret" not in body:
            self.send_response(401)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Set-Cookie", "session=ok; Path=/")
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<html>ok</html>")

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/big"):
            body = b"x" * 20000
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if not self.path.startswith("/docs?"):
            self.send_response(404)
            self.end_headers()
            return
        if "session=ok" not in (self.headers.get("Cookie") or ""):
            self.send_response(401)
            self.end_headers()
            return
        body = (
            b"<html><head><title>Cortex XDR docs</title></head>"
            b"<body><script>ignore()</script>"
            b"<div class='docs'><p>Agent disconnected troubleshooting</p></div>"
            b"<footer>navigation only</footer></body></html>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        return


def _server() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _VendorHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    return server, f"http://{host}:{port}"


def test_with_query_uses_placeholder_or_query_parameter():
    assert _with_query("https://docs.test/search?q={query}", "agent down", "q").endswith(
        "q=agent+down"
    )
    assert "?q=agent+down" in _with_query("https://docs.test/search", "agent down", "q")


def test_vendor_search_form_login_and_content_extraction(make_settings):
    server, base_url = _server()
    try:
        settings = make_settings(vendor_search_allow_private=True)
        tool = VendorSiteSearchTool(
            settings,
            AgentSearchConfig(
                urls=(f"{base_url}/docs?q={{query}}",),
                auth_type="form",
                login_url=f"{base_url}/login",
                username="demo",
                password="secret",
                username_field="user",
                password_field="pass",
            ),
        )
        result = asyncio.run(tool.run(query="agent disconnected"))
    finally:
        server.shutdown()
        server.server_close()

    assert result["enabled"] is True
    assert result["reason"] is None
    assert result["results"][0]["title"] == "Cortex XDR docs"
    assert "Agent disconnected troubleshooting" in result["results"][0]["snippet"]
    assert "ignore()" not in result["results"][0]["snippet"]


def test_vendor_search_extracts_only_configured_selector(make_settings):
    server, base_url = _server()
    try:
        settings = make_settings(vendor_search_allow_private=True)
        tool = VendorSiteSearchTool(
            settings,
            AgentSearchConfig(
                urls=(f"{base_url}/docs?q={{query}}",),
                auth_type="form",
                login_url=f"{base_url}/login",
                username="demo",
                password="secret",
                username_field="user",
                password_field="pass",
                result_selector="div.docs",
            ),
        )
        result = asyncio.run(tool.run(query="agent disconnected"))
    finally:
        server.shutdown()
        server.server_close()

    assert result["results"][0]["snippet"] == "Agent disconnected troubleshooting"


def test_vendor_search_caps_response_bytes(make_settings):
    server, base_url = _server()
    try:
        settings = make_settings(
            vendor_search_allow_private=True,
            vendor_search_max_bytes=10000,
        )
        tool = VendorSiteSearchTool(
            settings,
            AgentSearchConfig(urls=(f"{base_url}/big?q={{query}}",)),
        )
        result = asyncio.run(tool.run(query="agent"))
    finally:
        server.shutdown()
        server.server_close()

    snippet = result["results"][0]["snippet"]
    assert len(snippet) == 1600
    assert set(snippet) == {"x"}


def test_vendor_search_blocks_private_addresses_by_default(make_settings):
    server, base_url = _server()
    try:
        settings = make_settings(vendor_search_allow_private=False)
        tool = VendorSiteSearchTool(
            settings,
            AgentSearchConfig(urls=(f"{base_url}/docs?q={{query}}",)),
        )
        result = asyncio.run(tool.run(query="agent"))
    finally:
        server.shutdown()
        server.server_close()

    assert result["enabled"] is True
    assert result["results"] == []
    assert result["errors"][0]["reason"] == "request_failed"
    transaction = result["errors"][0]["transaction"]
    assert transaction["module"] == "vendor_search"
    assert transaction["operation"] == "search"
    assert transaction["destination_host"] == "127.0.0.1"
    assert transaction["destination_port"] == server.server_address[1]
    assert transaction["destination_ips"] == ["127.0.0.1"]
    assert transaction["error"]


def test_vendor_search_reports_missing_configuration(make_settings):
    result = asyncio.run(VendorSiteSearchTool(make_settings()).run(query="x"))
    assert result == {"enabled": False, "reason": "not_configured", "results": []}
