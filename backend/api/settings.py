"""Configuration endpoint backing the console settings view."""

from __future__ import annotations

import logging
import time
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status

from backend.core.clients.ollama import OllamaClient, OllamaError
from backend.core.settings_registry import REGISTRY, SettingValidationError
from backend.core.settings_service import SettingsService, SettingsStoreError
from backend.schemas.settings import (
    OllamaConnectionTestRequest,
    OllamaConnectionTestResult,
    OllamaModelInfo,
    SettingsSnapshot,
    SettingsUpdate,
    SettingsUpdateResult,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


def get_settings_service(request: Request) -> SettingsService:
    return request.app.state.settings_service


@router.get(
    "",
    response_model=SettingsSnapshot,
    summary="Configuración efectiva",
    description=(
        "Devuelve todos los parámetros agrupados, con su origen (entorno, default u "
        "override guardado) y si se pueden cambiar en caliente. Los secretos nunca "
        "se incluyen: solo se informa si están definidos."
    ),
)
async def read_settings(
    service: SettingsService = Depends(get_settings_service),
) -> SettingsSnapshot:
    return SettingsSnapshot.model_validate(service.snapshot())


@router.patch(
    "",
    response_model=SettingsUpdateResult,
    summary="Actualizar configuración",
    description=(
        "Valida y persiste los valores en PostgreSQL. Los parámetros que requieren "
        "reinicio quedan guardados y se aplican al reiniciar el backend."
    ),
    responses={
        status.HTTP_400_BAD_REQUEST: {"description": "Clave o valor inválido"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "No se pudo persistir"},
    },
)
async def update_settings(
    payload: SettingsUpdate,
    service: SettingsService = Depends(get_settings_service),
) -> SettingsUpdateResult:
    try:
        result = await service.update(payload.values)
    except SettingValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except SettingsStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    return SettingsUpdateResult.model_validate(result)


def _validate_ollama_url(raw: str) -> str:
    value = raw.strip().rstrip("/")
    try:
        parsed = urlparse(value)
        hostname = parsed.hostname
        parsed.port
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="La URL de Ollama no es válida.",
        ) from exc
    if parsed.scheme not in {"http", "https"} or not hostname:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="La URL de Ollama debe usar http:// o https:// e incluir un host.",
        )
    if parsed.username or parsed.password:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="La URL de Ollama no puede incluir credenciales.",
        )
    if parsed.query or parsed.fragment:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="La URL de Ollama no puede incluir query string ni fragmento.",
        )
    return value


@router.post(
    "/ollama/test",
    response_model=OllamaConnectionTestResult,
    summary="Probar conexión con Ollama",
    description=(
        "Consulta /api/tags en la URL indicada y devuelve los modelos disponibles. "
        "No guarda configuración: el valor probado puede ser distinto del persistido."
    ),
    responses={status.HTTP_422_UNPROCESSABLE_ENTITY: {"description": "URL inválida"}},
)
async def test_ollama_connection(
    request: Request,
    payload: OllamaConnectionTestRequest | None = None,
) -> OllamaConnectionTestResult:
    configured = request.app.state.settings.ollama_base_url
    raw_url = payload.base_url if payload and payload.base_url is not None else configured
    base_url = _validate_ollama_url(raw_url)

    timeout = min(float(request.app.state.settings.ollama_timeout_seconds), 10.0)
    client = OllamaClient(
        base_url,
        timeout_seconds=timeout,
        max_payload_chars=request.app.state.settings.debug_log_payload_max_chars,
    )
    started = time.perf_counter()

    def result(
        ok: bool, detail: str, models: list[OllamaModelInfo] | None = None
    ) -> OllamaConnectionTestResult:
        return OllamaConnectionTestResult(
            ok=ok,
            base_url=base_url,
            latency_ms=round((time.perf_counter() - started) * 1000, 1),
            models=models or [],
            detail=detail,
        )

    try:
        models = await client.list_models()
    except httpx.HTTPStatusError as exc:
        detail = f"Ollama respondió HTTP {exc.response.status_code}."
        logger.info("Ollama test failed", extra={"base_url": base_url, "detail": detail})
        return result(False, detail)
    except (httpx.HTTPError, OllamaError):
        detail = "No se pudo conectar con Ollama. Verificá la URL y que el servicio esté activo."
        logger.info("Ollama test failed", extra={"base_url": base_url, "detail": detail})
        return result(False, detail)
    except ValueError:
        detail = "Ollama devolvió una respuesta que no se pudo interpretar."
        logger.info("Ollama test failed", extra={"base_url": base_url, "detail": detail})
        return result(False, detail)
    finally:
        await client.close()

    ordered = sorted(models, key=lambda model: model.name)
    detail = (
        f"Conexión exitosa: {len(ordered)} modelo(s) disponible(s)."
        if ordered
        else "Conexión exitosa, pero Ollama no tiene modelos descargados."
    )
    logger.info(
        "Ollama test succeeded",
        extra={"base_url": base_url, "models": len(ordered)},
    )
    return result(
        True,
        detail,
        [
            OllamaModelInfo(
                name=model.name,
                size_bytes=model.size_bytes,
                modified_at=model.modified_at,
            )
            for model in ordered
        ],
    )


@router.delete(
    "/{key}",
    response_model=SettingsUpdateResult,
    summary="Restablecer un parámetro",
    description="Elimina el override guardado y vuelve al valor del entorno o al default.",
    responses={
        status.HTTP_404_NOT_FOUND: {"description": "Clave desconocida"},
        status.HTTP_400_BAD_REQUEST: {"description": "Clave no editable"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "No se pudo persistir"},
    },
)
async def reset_setting(
    key: str,
    service: SettingsService = Depends(get_settings_service),
) -> SettingsUpdateResult:
    if key not in REGISTRY:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clave desconocida.")
    try:
        result = await service.reset([key])
    except SettingValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except SettingsStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    return SettingsUpdateResult.model_validate(result)
