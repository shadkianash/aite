"""Request correlation and access logging middleware."""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from backend.core.http_logging import format_body, format_headers, format_query, parse_header_pairs
from backend.core.logging import request_id_ctx

logger = logging.getLogger("backend.access")
http_logger = logging.getLogger("backend.http")

ASGIApp = Callable[
    [
        dict[str, Any],
        Callable[[], Awaitable[dict[str, Any]]],
        Callable[[dict[str, Any]], Awaitable[None]],
    ],
    Awaitable[None],
]

REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_REQUEST_ID = re.compile(r"[^A-Za-z0-9._-]")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assigns a request id to every request and logs its outcome."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = self._request_id(request)
        token = request_id_ctx.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "Request failed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": _elapsed_ms(started),
                },
            )
            raise
        else:
            logger.info(
                "Request completed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "client_ip": request.client.host if request.client else None,
                    "status_code": response.status_code,
                    "duration_ms": _elapsed_ms(started),
                },
            )
            response.headers[REQUEST_ID_HEADER] = request_id
            return response
        finally:
            request_id_ctx.reset(token)

    @staticmethod
    def _request_id(request: Request) -> str:
        raw = request.headers.get(REQUEST_ID_HEADER, "")
        sanitized = _SAFE_REQUEST_ID.sub("", raw)[:64]
        return sanitized or uuid.uuid4().hex


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)


class RequestDebugLoggingMiddleware:
    """Log inbound requests, client IPs and payloads when DEBUG is enabled.

    The body is captured while it is being read by the application, so the
    endpoint receives the original stream. Multipart and binary bodies are not
    captured; only their size is reported.
    """

    def __init__(self, app: ASGIApp, *, max_payload_chars: int = 50000) -> None:
        self.app = app
        self.max_payload_chars = max_payload_chars

    async def __call__(self, scope: dict[str, Any], receive, send) -> None:
        if scope.get("type") != "http" or not http_logger.isEnabledFor(logging.DEBUG):
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        headers = parse_header_pairs(scope.get("headers", []))
        content_type = headers.get("content-type", "")
        capture_body = not any(
            item in content_type.lower()
            for item in ("multipart/form-data", "application/octet-stream")
        )
        max_bytes = self.max_payload_chars * 4 if self.max_payload_chars > 0 else 5_000_000
        captured = bytearray()
        body_bytes = 0
        body_truncated = False
        response_status: int | None = None

        async def receive_wrapper():
            nonlocal body_bytes, body_truncated
            message = await receive()
            if message.get("type") == "http.request" and capture_body:
                chunk = message.get("body", b"")
                body_bytes += len(chunk)
                remaining = max_bytes - len(captured)
                if remaining > 0:
                    captured.extend(chunk[:remaining])
                if len(chunk) > max(remaining, 0):
                    body_truncated = True
            return message

        async def send_wrapper(message):
            nonlocal response_status
            if message.get("type") == "http.response.start":
                response_status = message.get("status")
            await send(message)

        error: str | None = None
        try:
            await self.app(scope, receive_wrapper, send_wrapper)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:300]
            raise
        finally:
            payload, payload_truncated = format_body(
                bytes(captured),
                content_type,
                max_chars=self.max_payload_chars,
            )
            client = scope.get("client")
            client_ip = client[0] if client else None
            forwarded_for = headers.get("x-forwarded-for")
            try:
                http_logger.debug(
                    "Inbound HTTP request",
                    extra={
                        "event": "inbound_http_request",
                        "method": scope.get("method"),
                        "path": scope.get("path"),
                        "query": format_query(scope.get("query_string")),
                        "client_ip": client_ip,
                        "forwarded_for": forwarded_for,
                        "headers": format_headers(headers),
                        "content_type": content_type or None,
                        "body_bytes": body_bytes,
                        "payload": payload,
                        "payload_truncated": payload_truncated or body_truncated,
                        "status_code": response_status,
                        "duration_ms": _elapsed_ms(started),
                        "error": error,
                    },
                )
            except Exception:  # noqa: BLE001 - tracing must never break a request
                http_logger.debug("Inbound HTTP request tracing failed", exc_info=True)


CSP_POLICY = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Adds baseline security headers; CSP only for the static UI.

    The Swagger UI at /docs loads assets from a CDN, so the strict policy is
    scoped to /ui and does not affect it.
    """

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/ui"):
            response.headers.setdefault("Content-Security-Policy", CSP_POLICY)
            response.headers.setdefault("X-Frame-Options", "DENY")
        return response
