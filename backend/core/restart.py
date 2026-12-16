"""Restart the backend and, when available, Docker Compose services.

The backend can always restart itself: the container's ``restart`` policy brings
it back. Restarting dependencies requires access to the Docker socket; the
platform reports a clear error instead of pretending the operation succeeded.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from backend.config import Settings

logger = logging.getLogger(__name__)

BACKEND = "backend"
DOCKER_SERVICES = {
    "postgres": "postgres",
    "qdrant": "qdrant",
    "ollama": "ollama",
    "open-webui": "open-webui",
}
COMPONENTS = (BACKEND, *DOCKER_SERVICES)


@dataclass(frozen=True, slots=True)
class RestartResult:
    scheduled: list[str] = field(default_factory=list)
    restarted: list[str] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)


class RestartService:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def docker_available(self) -> bool:
        path = self._settings.docker_socket_path.strip()
        if not path or not Path(path).exists():
            return False
        try:
            async with self._docker_client() as client:
                response = await client.get("/_ping")
                return response.status_code == 200
        except (httpx.HTTPError, OSError):
            return False

    def _docker_client(self) -> httpx.AsyncClient:
        transport = httpx.AsyncHTTPTransport(uds=self._settings.docker_socket_path)
        return httpx.AsyncClient(
            transport=transport,
            base_url="http://docker",
            timeout=10.0,
        )

    async def _find_container(self, client: httpx.AsyncClient, service: str) -> str | None:
        response = await client.get("/containers/json", params={"all": "1"})
        response.raise_for_status()
        containers = response.json()
        if not isinstance(containers, list):
            return None
        for container in containers:
            labels = container.get("Labels") or {}
            if labels.get("com.docker.compose.service") != service:
                continue
            project = labels.get("com.docker.compose.project")
            if project and project != self._settings.docker_compose_project:
                continue
            container_id = container.get("Id")
            if isinstance(container_id, str) and container_id:
                return container_id
        return None

    async def _restart_docker_service(self, client: httpx.AsyncClient, service: str) -> None:
        container_id = await self._find_container(client, service)
        if container_id is None:
            raise RuntimeError(f"No se encontró el contenedor del servicio {service}.")
        response = await client.post(f"/containers/{container_id}/restart", params={"t": "10"})
        response.raise_for_status()

    async def restart(self, components: list[str]) -> RestartResult:
        requested = list(dict.fromkeys(components))
        unknown = [component for component in requested if component not in COMPONENTS]
        if unknown:
            raise ValueError(f"Componentes desconocidos: {', '.join(unknown)}.")
        result = RestartResult()
        docker_components = [item for item in requested if item in DOCKER_SERVICES]
        if docker_components:
            if not await self.docker_available():
                for component in docker_components:
                    result.errors[component] = (
                        "Socket Docker no disponible o sin permisos. "
                        "Reiniciá el contenedor desde el host."
                    )
            else:
                async with self._docker_client() as client:
                    for component in docker_components:
                        try:
                            await self._restart_docker_service(client, DOCKER_SERVICES[component])
                            result.restarted.append(component)
                        except (httpx.HTTPError, RuntimeError, OSError) as exc:
                            logger.warning(
                                "Docker service restart failed",
                                extra={"component": component, "error": str(exc)[:200]},
                            )
                            result.errors[component] = str(exc)[:300]
        if BACKEND in requested:
            loop = asyncio.get_running_loop()
            loop.call_later(1.0, _terminate_backend)
            result.scheduled.append(BACKEND)
            logger.info("Backend restart scheduled")
        return result


def _terminate_backend() -> None:
    logger.info("Restarting backend process")
    os.kill(os.getpid(), signal.SIGTERM)
