"""Response models for the health endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from backend.core.health import ComponentStatus, HealthReport


class ComponentHealthResponse(BaseModel):
    name: str
    status: ComponentStatus
    critical: bool
    latency_ms: float = Field(description="Probe latency in milliseconds")
    detail: str | None = None


class HealthResponse(BaseModel):
    status: ComponentStatus = Field(description="Overall readiness of the service")
    service: str
    version: str
    environment: str
    uptime_seconds: float
    checked_at: datetime
    components: list[ComponentHealthResponse]

    @classmethod
    def from_report(
        cls,
        report: HealthReport,
        *,
        service: str,
        version: str,
        environment: str,
        uptime_seconds: float,
        checked_at: datetime,
    ) -> HealthResponse:
        return cls(
            status=report.status,
            service=service,
            version=version,
            environment=environment,
            uptime_seconds=uptime_seconds,
            checked_at=checked_at,
            components=[
                ComponentHealthResponse(
                    name=component.name,
                    status=component.status,
                    critical=component.critical,
                    latency_ms=component.latency_ms,
                    detail=component.detail,
                )
                for component in report.components
            ],
        )


class LivenessResponse(BaseModel):
    status: Literal["alive"] = "alive"
    service: str
    version: str
