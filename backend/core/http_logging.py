"""Debug tracing for inbound and outbound HTTP traffic.

The helpers in this module are intentionally independent from the agents: any
HTTP client can attach the event hooks, and the ASGI middleware can wrap the
FastAPI application. Logging is only emitted when ``backend.http`` is enabled
for ``DEBUG``; secrets and credentials are redacted before serialization.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import socket
import time
from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import parse_qsl

import httpx

logger = logging.getLogger("backend.http")

_REDACTED = "<redacted>"
_SENSITIVE_KEYS = {
    "authorization",
    "proxy_authorization",
    "cookie",
    "set_cookie",
    "api_key",
    "api_keys",
    "apikey",
    "x_api_key",
    "password",
    "passwd",
    "secret",
    "client_secret",
    "private_key",
    "token",
    "access_token",
    "refresh_token",
}
_BINARY_CONTENT_TYPES = (
    "multipart/form-data",
    "application/octet-stream",
    "application/zip",
    "application/pdf",
)
_SECRET_PATTERN = re.compile(
    r"(?i)\b(authorization|api[_-]?key|token|password|passwd|secret)\b"
    r"(\s*[:=]\s*)(?!Bearer\b|<redacted>)([^\s,;\"']+)"
)
_BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")


def _normalize_key(key: str) -> str:
    return key.strip().lower().replace("-", "_")


def is_sensitive_key(key: str) -> bool:
    normalized = _normalize_key(key)
    return normalized in _SENSITIVE_KEYS or normalized.endswith(
        ("_api_key", "_api_keys", "_password", "_secret", "_token")
    )


def redact_text(value: str) -> str:
    """Mask credentials embedded in otherwise free-form log text."""
    value = _BEARER_PATTERN.sub("Bearer <redacted>", value)
    return _SECRET_PATTERN.sub(
        lambda match: f"{match.group(1)}: <redacted>",
        value,
    )


def redact_value(value: Any, *, key: str | None = None) -> Any:
    """Recursively replace credentials while preserving the payload shape."""
    if key is not None and is_sensitive_key(key):
        return _REDACTED
    if isinstance(value, Mapping):
        return {
            str(item_key): redact_value(item_value, key=str(item_key))
            for item_key, item_value in value.items()
        }
    if isinstance(value, list | tuple):
        return [redact_value(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def redact_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {
        str(name): _REDACTED if is_sensitive_key(str(name)) else str(value)
        for name, value in headers.items()
    }


def format_query(query: str | bytes | None) -> dict[str, str]:
    if not query:
        return {}
    raw = query.decode("utf-8", errors="replace") if isinstance(query, bytes) else query
    return {
        name: _REDACTED if is_sensitive_key(name) else value
        for name, value in parse_qsl(raw, keep_blank_values=True)
    }


def _truncate(text: str, max_chars: int) -> tuple[str, bool]:
    if max_chars <= 0 or len(text) <= max_chars:
        return text, False
    return (
        f"{text[:max_chars]}… <truncated {len(text) - max_chars} chars>",
        True,
    )


def format_body(
    body: bytes | None,
    content_type: str | None,
    *,
    max_chars: int,
) -> tuple[str | None, bool]:
    """Serialize a request/response body for DEBUG logs.

    JSON is parsed and redacted; binary or multipart bodies are represented only
    by their size. Text is truncated when ``max_chars`` is positive.
    """
    if not body:
        return None, False
    normalized_type = (content_type or "").lower()
    if any(item in normalized_type for item in _BINARY_CONTENT_TYPES):
        return f"<binary payload: {len(body)} bytes>", False

    text = body.decode("utf-8", errors="replace")
    try:
        parsed = json.loads(text)
    except ValueError:
        return _truncate(redact_text(text), max_chars)
    serialized = json.dumps(redact_value(parsed), ensure_ascii=False, default=str)
    return _truncate(serialized, max_chars)


def format_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return redact_headers(headers)


async def resolve_destination_ips(host: str | None, port: int | None) -> list[str]:
    """Resolve a hostname to the IPs used for the outgoing connection."""
    if not host:
        return []
    try:
        infos = await asyncio.to_thread(
            socket.getaddrinfo,
            host,
            port,
            type=socket.SOCK_STREAM,
        )
    except OSError:
        return []
    return sorted({str(info[4][0]) for info in infos})


def _payload_for_request(request: httpx.Request, max_chars: int) -> tuple[str | None, bool]:
    content = request.content
    return format_body(
        content,
        request.headers.get("content-type"),
        max_chars=max_chars,
    )


def build_http_event_hooks(
    component: str,
    *,
    max_payload_chars: int,
    capture_response_body: bool = True,
) -> dict[str, list[Any]]:
    """Return httpx event hooks that trace requests and responses at DEBUG.

    ``capture_response_body=False`` is for streaming clients: reading the full
    body in the hook would bypass the caller's size limit.
    """

    async def on_request(request: httpx.Request) -> None:
        if not logger.isEnabledFor(logging.DEBUG):
            return
        started = time.perf_counter()
        try:
            destination_ips = await resolve_destination_ips(
                request.url.host,
                request.url.port or (443 if request.url.scheme == "https" else 80),
            )
            request.extensions["tsa_debug_started"] = started
            request.extensions["tsa_debug_destination_ips"] = destination_ips
            payload, truncated = _payload_for_request(request, max_payload_chars)
            logger.debug(
                "Outbound HTTP request",
                extra={
                    "event": "outbound_http_request",
                    "component": component,
                    "method": request.method,
                    "url": str(request.url),
                    "destination_host": request.url.host,
                    "destination_port": request.url.port,
                    "destination_ip": destination_ips[0] if destination_ips else None,
                    "destination_ips": destination_ips,
                    "query": format_query(request.url.query),
                    "headers": format_headers(request.headers),
                    "payload": payload,
                    "payload_truncated": truncated,
                },
            )
        except Exception:  # noqa: BLE001 - tracing must never break a request
            logger.debug("Outbound HTTP request tracing failed", exc_info=True)

    async def on_response(response: httpx.Response) -> None:
        if not logger.isEnabledFor(logging.DEBUG):
            return
        try:
            if capture_response_body:
                body = await response.aread()
                payload, truncated = format_body(
                    body,
                    response.headers.get("content-type"),
                    max_chars=max_payload_chars,
                )
            else:
                payload, truncated = "<streaming response; payload not captured>", False
            request = response.request
            started = request.extensions.get("tsa_debug_started")
            duration_ms = (
                round((time.perf_counter() - started) * 1000, 2)
                if isinstance(started, int | float)
                else None
            )
            logger.debug(
                "Outbound HTTP response",
                extra={
                    "event": "outbound_http_response",
                    "component": component,
                    "method": request.method,
                    "url": str(request.url),
                    "destination_ip": (
                        request.extensions.get("tsa_debug_destination_ips") or [None]
                    )[0],
                    "destination_ips": request.extensions.get("tsa_debug_destination_ips") or [],
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                    "headers": format_headers(response.headers),
                    "payload": payload,
                    "payload_truncated": truncated,
                },
            )
        except Exception:  # noqa: BLE001 - tracing must never break a response
            logger.debug("Outbound HTTP response tracing failed", exc_info=True)

    return {"request": [on_request], "response": [on_response]}


def parse_header_pairs(header_pairs: Iterable[tuple[bytes, bytes]]) -> dict[str, str]:
    return {name.decode("latin-1").lower(): value.decode("latin-1") for name, value in header_pairs}
