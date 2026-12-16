"""Per-agent vendor site search with optional HTTP login.

The model never chooses a URL: the agent profile stores an explicit list of
vendor URLs and this tool only fetches those destinations. URLs are validated
against SSRF (private/loopback addresses are blocked by default) and redirects
are re-validated before being followed.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import quote_plus, urljoin, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup

from backend.config import Settings
from backend.core.diagnostics import build_transaction
from backend.core.http_logging import build_http_event_hooks
from backend.parsers import detector

logger = logging.getLogger(__name__)

VENDOR_SEARCH = "search_vendor_sites"
_MAX_REDIRECTS = 3
_HTML_TEXT = re.compile(r"(?is)<(script|style|noscript)\b.*?</\1>")
_HTML_TAGS = re.compile(r"(?s)<[^>]+>")
_TITLE = re.compile(r"(?is)<title[^>]*>(.*?)</title>")
_SPACES = re.compile(r"\s+")


class VendorSearchError(ValueError):
    """A configuration or destination validation error."""


@dataclass(frozen=True, slots=True)
class AgentSearchConfig:
    urls: tuple[str, ...] = ()
    auth_type: Literal["none", "basic", "form"] = "none"
    login_url: str | None = None
    username: str | None = None
    password: str | None = None
    username_field: str = "username"
    password_field: str = "password"
    query_param: str = "q"
    result_selector: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.urls)


def _validate_url_syntax(raw: str) -> str:
    value = raw.strip()
    try:
        parsed = urlsplit(value)
        parsed.port
    except ValueError as exc:
        raise VendorSearchError("La URL no es válida.") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise VendorSearchError("La URL debe usar http:// o https:// e incluir un host.")
    if parsed.username or parsed.password:
        raise VendorSearchError("La URL no puede incluir credenciales.")
    if parsed.fragment:
        raise VendorSearchError("La URL no puede incluir un fragmento.")
    return value


async def _validate_destination(url: str, *, allow_private: bool) -> None:
    parsed = urlsplit(url)
    host = parsed.hostname
    if not host:
        raise VendorSearchError("La URL no tiene host.")
    try:
        infos = await asyncio.to_thread(
            socket.getaddrinfo,
            host,
            parsed.port or (443 if parsed.scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        )
    except OSError as exc:
        raise VendorSearchError(f"No se pudo resolver el host {host}.") from exc
    addresses = {str(info[4][0]) for info in infos}
    if not addresses:
        raise VendorSearchError(f"No se pudo resolver el host {host}.")
    if allow_private:
        return
    for address in addresses:
        try:
            ip = ipaddress.ip_address(address)
        except ValueError as exc:
            raise VendorSearchError("La URL resolvió a una dirección inválida.") from exc
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise VendorSearchError(
                "La URL apunta a una red privada o local. "
                "Habilitá VENDOR_SEARCH_ALLOW_PRIVATE solo en redes confiables."
            )


def _with_query(url: str, query: str, query_param: str) -> str:
    if "{query}" in url:
        return url.replace("{query}", quote_plus(query))
    parsed = urlsplit(url)
    separator = "&" if parsed.query else "?"
    return urlunsplit(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            f"{parsed.query}{separator}{query_param}={quote_plus(query)}",
            "",
        )
    )


def _html_to_text(raw: str, selector: str = "") -> tuple[str, str | None]:
    title_match = _TITLE.search(raw)
    title = (
        _SPACES.sub(" ", _HTML_TAGS.sub(" ", title_match.group(1))).strip() if title_match else None
    )
    text = ""
    if selector:
        try:
            nodes = BeautifulSoup(raw, "html.parser").select(selector)
            text = " ".join(node.get_text(" ", strip=True) for node in nodes)
        except Exception as exc:  # noqa: BLE001 - invalid selector falls back to full page
            logger.warning(
                "Vendor selector failed", extra={"selector": selector, "error": str(exc)[:200]}
            )
    if not text:
        text = _HTML_TEXT.sub(" ", raw)
        text = _HTML_TAGS.sub(" ", text)
    text = _SPACES.sub(" ", text).strip()
    return text, title or None


def _response_text(content: bytes, max_bytes: int) -> str:
    bounded = content[:max_bytes]
    encoding = detector.detect_encoding(bounded[:65536])
    return detector.decode_bytes(bounded, encoding)


class VendorSiteSearchTool:
    name = VENDOR_SEARCH
    description = "Consulta URLs de fabricantes configuradas, con login opcional."

    def __init__(self, settings: Settings, config: AgentSearchConfig | None = None) -> None:
        self._settings = settings
        self._config = config or AgentSearchConfig()

    async def _request(
        self,
        client: httpx.AsyncClient,
        url: str,
        *,
        method: str = "GET",
        data: dict[str, str] | None = None,
    ) -> tuple[httpx.Response, bytes]:
        current = _validate_url_syntax(url)
        limit = self._settings.vendor_search_max_bytes
        for _ in range(_MAX_REDIRECTS + 1):
            await _validate_destination(
                current, allow_private=self._settings.vendor_search_allow_private
            )
            request = client.build_request(method, current, data=data)
            response = await client.send(request, stream=True)
            try:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        return response, b""
                    current = urljoin(str(response.url), location)
                    if response.status_code in {301, 302, 303}:
                        method = "GET"
                        data = None
                    continue
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(content) >= limit:
                        break
                    content.extend(chunk[: limit - len(content)])
                return response, bytes(content)
            finally:
                await response.aclose()
        raise VendorSearchError("La URL supera el máximo de redirecciones.")

    async def _login(self, client: httpx.AsyncClient) -> str | None:
        config = self._config
        if config.auth_type == "none":
            return None
        if not config.login_url:
            return "login_url_not_configured"
        if config.auth_type == "basic":
            return None
        if not config.username or not config.password:
            return "login_credentials_not_configured"
        response, raw_bytes = await self._request(
            client,
            config.login_url,
            method="POST",
            data={
                config.username_field: config.username,
                config.password_field: config.password,
            },
        )
        if response.status_code >= 400:
            await build_transaction(
                "vendor_search",
                response.request,
                operation="login",
                response=response,
                body=raw_bytes,
            )
            return f"login_failed_http_{response.status_code}"
        return None

    async def run(self, *, query: str) -> dict[str, Any]:
        config = self._config
        if not config.configured:
            return {"enabled": False, "reason": "not_configured", "results": []}
        if config.auth_type == "basic" and (not config.username or not config.password):
            return {
                "enabled": False,
                "reason": "login_credentials_not_configured",
                "results": [],
            }

        auth = None
        if config.auth_type == "basic":
            auth = (config.username or "", config.password or "")
        results: list[dict[str, str]] = []
        errors: list[dict[str, Any]] = []
        try:
            async with httpx.AsyncClient(
                timeout=self._settings.vendor_search_timeout_seconds,
                follow_redirects=False,
                auth=auth,
                event_hooks=build_http_event_hooks(
                    "vendor_search",
                    max_payload_chars=self._settings.debug_log_payload_max_chars,
                    capture_response_body=False,
                ),
            ) as client:
                try:
                    login_error = await self._login(client)
                except (httpx.HTTPError, VendorSearchError, ValueError) as exc:
                    logger.warning("Vendor search login failed", extra={"error": str(exc)[:200]})
                    if config.login_url:
                        request = client.build_request("POST", config.login_url)
                        await build_transaction(
                            "vendor_search",
                            request,
                            operation="login",
                            error=f"{type(exc).__name__}: {exc}",
                        )
                    return {"enabled": True, "reason": "login_failed", "results": []}
                if login_error:
                    return {"enabled": True, "reason": login_error, "results": []}
                for configured_url in config.urls:
                    target = configured_url
                    try:
                        target = _with_query(configured_url, query, config.query_param)
                        response, raw_bytes = await self._request(client, target)
                        if response.status_code >= 400:
                            transaction = await build_transaction(
                                "vendor_search",
                                response.request,
                                operation="search",
                                response=response,
                                body=raw_bytes,
                            )
                            errors.append(
                                {
                                    "url": target,
                                    "reason": f"http_{response.status_code}",
                                    "transaction": transaction,
                                }
                            )
                            continue
                        raw = _response_text(raw_bytes, self._settings.vendor_search_max_bytes)
                        content_type = response.headers.get("content-type", "").lower()
                        if "html" in content_type or raw.lstrip().startswith("<"):
                            text, title = _html_to_text(raw, config.result_selector)
                        else:
                            text, title = _SPACES.sub(" ", raw).strip(), None
                        if not text:
                            transaction = await build_transaction(
                                "vendor_search",
                                response.request,
                                operation="search",
                                response=response,
                                body=raw_bytes,
                            )
                            errors.append(
                                {
                                    "url": target,
                                    "reason": "empty_content",
                                    "transaction": transaction,
                                }
                            )
                            continue
                        results.append(
                            {
                                "title": (title or target)[:200],
                                "url": str(response.url)[:500],
                                "snippet": text[:1600],
                            }
                        )
                    except (httpx.HTTPError, VendorSearchError, ValueError) as exc:
                        logger.warning(
                            "Vendor search URL failed",
                            extra={"agent_url": configured_url, "error": str(exc)[:200]},
                        )
                        try:
                            request = client.build_request("GET", target)
                        except (ValueError, httpx.InvalidURL):
                            request = client.build_request("GET", configured_url)
                        transaction = await build_transaction(
                            "vendor_search",
                            request,
                            operation="search",
                            error=f"{type(exc).__name__}: {exc}",
                        )
                        errors.append(
                            {
                                "url": configured_url,
                                "reason": "request_failed",
                                "transaction": transaction,
                            }
                        )
        except httpx.HTTPError as exc:
            logger.warning("Vendor search failed", extra={"error": str(exc)[:200]})
            return {"enabled": True, "reason": "request_failed", "results": []}
        return {
            "enabled": True,
            "reason": None if results else "no_results",
            "results": results,
            "errors": errors,
        }
