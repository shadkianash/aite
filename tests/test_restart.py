"""Restart service: safe behavior without Docker access."""

from __future__ import annotations

import asyncio

import pytest

from backend.core.restart import RestartService


def test_docker_is_unavailable_without_socket(make_settings):
    service = RestartService(make_settings(docker_socket_path="/does/not/exist.sock"))

    assert asyncio.run(service.docker_available()) is False


def test_dependency_restart_reports_clear_error_without_socket(make_settings):
    service = RestartService(make_settings(docker_socket_path="/does/not/exist.sock"))

    result = asyncio.run(service.restart(["qdrant"]))

    assert result.restarted == []
    assert "qdrant" in result.errors
    assert "Socket Docker" in result.errors["qdrant"]


def test_unknown_component_is_rejected(make_settings):
    service = RestartService(make_settings())

    with pytest.raises(ValueError, match="desconocidos"):
        asyncio.run(service.restart(["database"]))
