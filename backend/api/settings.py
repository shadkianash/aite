"""Configuration endpoint backing the console settings view."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status

from backend.core.settings_registry import REGISTRY, SettingValidationError
from backend.core.settings_service import SettingsService, SettingsStoreError
from backend.schemas.settings import SettingsSnapshot, SettingsUpdate, SettingsUpdateResult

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
