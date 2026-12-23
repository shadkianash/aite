"""Structured outbound transaction details for API error responses.

The frontend needs enough context to explain a failed agent or LLM call without
reading container logs. Transactions include the module, operation, destination
host/port, resolved IPs, HTTP status and a bounded, redacted response body.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

import httpx

from backend.core.http_logging import (
    format_body,
    redact_text,
    resolve_destination_ips,
)

_ERROR_BODY_MAX_CHARS = 4000
_transactions: ContextVar[list[dict[str, Any]] | None] = ContextVar(
    "outbound_transactions", default=None
)


def _record(transaction: dict[str, Any]) -> None:
    current = _transactions.get()
    if current is not None:
        current.append(transaction)


@contextmanager
def transaction_scope() -> Iterator[None]:
    """Collect outbound transactions for the current request."""
    token = _transactions.set([])
    try:
        yield
    finally:
        _transactions.reset(token)


def current_transactions() -> list[dict[str, Any]]:
    return list(_transactions.get() or [])


async def build_transaction(
    module: str,
    request: httpx.Request,
    *,
    operation: str | None = None,
    response: httpx.Response | None = None,
    body: bytes | None = None,
    error: str | None = None,
    started: float | None = None,
) -> dict[str, Any]:
    """Build and record a redacted description of one outbound request."""
    url = request.url
    port = url.port or (443 if url.scheme == "https" else 80)
    destination_ips = await resolve_destination_ips(url.host, port)
    transaction: dict[str, Any] = {
        "module": module,
        "operation": operation,
        "method": request.method,
        "url": str(url),
        "destination_host": url.host,
        "destination_port": port,
        "destination_ips": destination_ips,
    }
    if response is not None:
        transaction["status_code"] = response.status_code
        transaction["content_type"] = response.headers.get("content-type")
    if body:
        payload, truncated = format_body(
            body,
            response.headers.get("content-type") if response is not None else None,
            max_chars=_ERROR_BODY_MAX_CHARS,
        )
        transaction["response_body"] = payload
        transaction["response_body_truncated"] = truncated
    if error:
        transaction["error"] = redact_text(error)[:_ERROR_BODY_MAX_CHARS]
    if started is not None:
        transaction["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 2)
    _record(transaction)
    return transaction


def error_detail(
    message: str,
    *,
    error_type: str,
    transactions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return the ``detail`` object consumed by the console error renderer."""
    detail: dict[str, Any] = {"message": message, "error_type": error_type}
    clean = [item for item in transactions or [] if item]
    if clean:
        detail["transactions"] = clean
    return detail
