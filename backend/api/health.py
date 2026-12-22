"""Health and readiness endpoints."""

from __future__ import annotations

import time
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request, Response, status

from backend.config import Settings
from backend.core.health import ComponentStatus, HealthService
from backend.schemas.health import HealthResponse, LivenessResponse

router = APIRouter(tags=["health"])


def get_health_service(request: Request) -> HealthService:
    return request.app.state.health_service


def _settings(request: Request) -> Settings:
    return request.app.state.settings


@router.get(
    "/health/live",
    response_model=LivenessResponse,
    summary="Liveness probe",
    description="Returns 200 while the process is running, without checking dependencies.",
)
async def liveness(request: Request) -> LivenessResponse:
    settings = _settings(request)
    return LivenessResponse(service=settings.app_name, version=settings.app_version)


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": HealthResponse,
            "description": "A critical dependency is unavailable",
        }
    },
    summary="Readiness probe",
    description=(
        "Checks PostgreSQL, Qdrant and the selected LLM provider concurrently. "
        "Returns 200 when every critical dependency is available (the LLM may "
        "report 'degraded') and 503 "
        "when a critical dependency is down."
    ),
)
async def readiness(
    request: Request,
    response: Response,
    service: HealthService = Depends(get_health_service),
) -> HealthResponse:
    report = await service.check()
    if report.status is ComponentStatus.UNAVAILABLE:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    settings = _settings(request)
    return HealthResponse.from_report(
        report,
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        uptime_seconds=round(time.monotonic() - request.app.state.started_at, 3),
        checked_at=datetime.now(UTC),
    )
