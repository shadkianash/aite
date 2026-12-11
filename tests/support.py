"""Helpers shared by the test suite."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.core.health import ComponentStatus, HealthProbe, HealthService, ProbeResult
from backend.main import create_app


class StubProbe:
    """Configurable probe used to exercise health aggregation and the HTTP layer."""

    def __init__(
        self,
        name: str,
        *,
        critical: bool = True,
        status: ComponentStatus = ComponentStatus.OK,
        detail: str | None = None,
        delay: float = 0.0,
        error: Exception | None = None,
    ) -> None:
        self.name = name
        self.critical = critical
        self._status = status
        self._detail = detail
        self._delay = delay
        self._error = error

    async def check(self) -> ProbeResult:
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._error is not None:
            raise self._error
        return ProbeResult(status=self._status, detail=self._detail)


@contextmanager
def app_client(
    settings: Settings,
    probes: Sequence[HealthProbe],
    *,
    timeout_seconds: float = 1.0,
) -> Iterator[TestClient]:
    """Start the real application and replace only the probe set."""
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.health_service = HealthService(probes, timeout_seconds=timeout_seconds)
        yield client
