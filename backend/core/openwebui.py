"""Push the backend's OpenAI-compatible connection into Open WebUI.

Open WebUI stores connections as configuration keys. The sync endpoint uses its
admin API; when authentication is disabled it also works without a key.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from backend.config import Settings
from backend.core.http_logging import build_http_event_hooks

logger = logging.getLogger(__name__)


def build_openwebui_config(settings: Settings) -> dict[str, Any]:
    api_key = (
        settings.openai_compat_api_key.get_secret_value()
        if settings.openai_compat_api_key
        else "local"
    )
    return {
        "openai.enable": True,
        "openai.api_keys": [api_key],
        "openai.api_base_urls": [settings.openwebui_openai_base_url],
        "openai.api_configs": {"0": {"enable": True}},
        "ui.default_models": [settings.openwebui_effective_model],
    }


async def apply_openwebui_config(settings: Settings) -> tuple[bool, str]:
    if not settings.openwebui_enabled:
        return False, "La integración con Open WebUI está deshabilitada."
    url = f"{settings.openwebui_base_url.rstrip('/')}/api/v1/configs/import"
    headers = {"Content-Type": "application/json"}
    if settings.openwebui_admin_api_key:
        headers["Authorization"] = f"Bearer {settings.openwebui_admin_api_key.get_secret_value()}"
    try:
        async with httpx.AsyncClient(
            timeout=settings.openwebui_timeout_seconds,
            event_hooks=build_http_event_hooks(
                "openwebui",
                max_payload_chars=settings.debug_log_payload_max_chars,
            ),
        ) as client:
            response = await client.post(
                url,
                json={"config": build_openwebui_config(settings)},
                headers=headers,
            )
    except httpx.HTTPError as exc:
        logger.warning("Open WebUI sync failed", extra={"error": str(exc)})
        return False, "No se pudo conectar con Open WebUI. Verificá OPENWEBUI_BASE_URL."

    if response.status_code in {401, 403}:
        return (
            False,
            "Open WebUI rechazó la operación. Configurá OPENWEBUI_ADMIN_API_KEY con una "
            "clave de administrador.",
        )
    if response.status_code >= 400:
        logger.warning(
            "Open WebUI sync rejected",
            extra={"status_code": response.status_code, "body": response.text[:500]},
        )
        return False, f"Open WebUI respondió HTTP {response.status_code}."

    logger.info("Open WebUI connection synchronized")
    return True, "Conexión aplicada en Open WebUI."
