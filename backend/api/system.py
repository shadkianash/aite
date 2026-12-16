"""Component restart endpoints backing the UI confirmation modal."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from backend.core.restart import COMPONENTS, RestartService
from backend.schemas.system import (
    RestartComponentInfo,
    RestartOptions,
    RestartRequest,
    RestartResult,
)

router = APIRouter(prefix="/api/v1/system", tags=["system"])

_LABELS = {
    "backend": "Backend (API y agentes)",
    "postgres": "PostgreSQL",
    "qdrant": "Qdrant",
    "ollama": "Ollama",
    "open-webui": "Open WebUI",
}


@router.get(
    "/components",
    response_model=RestartOptions,
    summary="Componentes reiniciables y disponibilidad",
)
async def restart_options(request: Request) -> RestartOptions:
    settings = request.app.state.settings
    service = RestartService(settings)
    docker_available = await service.docker_available() if settings.restart_enabled else False
    return RestartOptions(
        enabled=settings.restart_enabled,
        docker_available=docker_available,
        items=[
            RestartComponentInfo(
                name=component,  # type: ignore[arg-type]
                label=_LABELS[component],
                available=settings.restart_enabled and (component == "backend" or docker_available),
                requires_docker=component != "backend",
            )
            for component in COMPONENTS
        ],
    )


@router.post(
    "/restart",
    response_model=RestartResult,
    summary="Reiniciar componentes del stack",
    description=(
        "El backend se reinicia solo (Docker lo vuelve a levantar por su restart policy). "
        "Los demás servicios requieren acceso al socket Docker."
    ),
    responses={
        status.HTTP_400_BAD_REQUEST: {"description": "Confirmación o componente inválido"},
        status.HTTP_403_FORBIDDEN: {"description": "Reinicio deshabilitado"},
    },
)
async def restart_components(payload: RestartRequest, request: Request) -> RestartResult:
    settings = request.app.state.settings
    if not settings.restart_enabled:
        raise HTTPException(
            status_code=403, detail="El reinicio desde la plataforma está deshabilitado."
        )
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Confirmá explícitamente el reinicio.")
    try:
        outcome = await RestartService(settings).restart(payload.components)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    detail = "Reinicio programado." if outcome.scheduled else "Operación procesada."
    if outcome.errors:
        detail = "Algunos componentes no se pudieron reiniciar."
    return RestartResult(
        scheduled=outcome.scheduled,
        restarted=outcome.restarted,
        errors=outcome.errors,
        detail=detail,
    )
