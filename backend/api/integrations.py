"""Integration endpoints used by the console configuration view."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request, status

from backend.core.openwebui import apply_openwebui_config
from backend.schemas.integration import OpenWebUIApplyResult, OpenWebUIConfigRead

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/integrations", tags=["integrations"])


def _config(request: Request) -> OpenWebUIConfigRead:
    settings = request.app.state.settings
    return OpenWebUIConfigRead(
        enabled=settings.openwebui_enabled,
        base_url=settings.openwebui_base_url,
        public_url=settings.openwebui_public_url,
        openai_base_url=settings.openwebui_openai_base_url,
        model=settings.openwebui_effective_model,
        api_key_configured=settings.openai_compat_api_key is not None,
        admin_api_key_configured=settings.openwebui_admin_api_key is not None,
    )


@router.get(
    "/openwebui",
    response_model=OpenWebUIConfigRead,
    summary="Configuración efectiva de Open WebUI",
)
async def read_openwebui_config(request: Request) -> OpenWebUIConfigRead:
    return _config(request)


@router.post(
    "/openwebui/apply",
    response_model=OpenWebUIApplyResult,
    summary="Aplicar la conexión OpenAI-compatible en Open WebUI",
    description=(
        "Envía la URL base, la API key y el modelo configurados en el backend al "
        "administrador de Open WebUI. No devuelve secretos."
    ),
)
async def apply_openwebui(request: Request) -> OpenWebUIApplyResult:
    ok, detail = await apply_openwebui_config(request.app.state.settings)
    if not ok:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=detail)
    return OpenWebUIApplyResult(
        ok=True,
        detail=detail,
        applied_keys=[
            "openai.enable",
            "openai.api_base_urls",
            "openai.api_keys",
            "openai.api_configs",
            "ui.default_models",
        ],
    )
