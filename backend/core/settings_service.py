"""Persistence and runtime application of configuration overrides."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Sequence
from typing import Any, Protocol

from pydantic import SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError

from backend.config import Settings
from backend.core.db import Database
from backend.core.settings_registry import (
    REGISTRY,
    SettingDefinition,
    SettingValidationError,
    build_snapshot,
    coerce_value,
    default_value,
)
from backend.models.app_setting import AppSetting

logger = logging.getLogger(__name__)


class SettingsStoreError(RuntimeError):
    """The overrides store could not be reached."""


class SettingsStore(Protocol):
    """Minimal persistence contract, so tests can avoid PostgreSQL."""

    async def load(self) -> dict[str, Any]: ...

    async def upsert(self, values: dict[str, Any]) -> None: ...

    async def delete(self, keys: Sequence[str]) -> None: ...


class InMemorySettingsStore:
    """Volatile store used by tests."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        self._values: dict[str, Any] = dict(initial or {})

    async def load(self) -> dict[str, Any]:
        return dict(self._values)

    async def upsert(self, values: dict[str, Any]) -> None:
        self._values.update(values)

    async def delete(self, keys: Sequence[str]) -> None:
        for key in keys:
            self._values.pop(key, None)


class DatabaseSettingsStore:
    """PostgreSQL-backed store: one row per overridden key."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def load(self) -> dict[str, Any]:
        try:
            async with self._database.session() as session:
                rows = (await session.scalars(select(AppSetting))).all()
        except SQLAlchemyError as exc:
            raise SettingsStoreError("No se pudo leer la configuración guardada.") from exc
        return {row.key: row.value for row in rows}

    async def upsert(self, values: dict[str, Any]) -> None:
        try:
            async with self._database.session() as session:
                for key, value in values.items():
                    statement = (
                        pg_insert(AppSetting)
                        .values(key=key, value=value)
                        .on_conflict_do_update(
                            index_elements=[AppSetting.key],
                            set_={"value": value, "updated_at": func.now()},
                        )
                    )
                    await session.execute(statement)
                await session.commit()
        except SQLAlchemyError as exc:
            raise SettingsStoreError("No se pudo guardar la configuración.") from exc

    async def delete(self, keys: Sequence[str]) -> None:
        try:
            async with self._database.session() as session:
                await session.execute(delete(AppSetting).where(AppSetting.key.in_(keys)))
                await session.commit()
        except SQLAlchemyError as exc:
            raise SettingsStoreError("No se pudo restablecer la configuración.") from exc


class SettingsService:
    """Validates, persists and applies configuration changes.

    Values flagged ``restart_required`` are persisted but only applied on the
    next startup, so a running process never mixes old and new timeouts.
    """

    def __init__(self, settings: Settings, store: SettingsStore) -> None:
        self._settings = settings
        self._store = store
        self._overrides: dict[str, Any] = {}

    @property
    def overrides(self) -> dict[str, Any]:
        return dict(self._overrides)

    async def load_overrides(self, *, timeout_seconds: float = 5.0) -> list[str]:
        """Apply stored overrides at startup. Never blocks application startup."""
        try:
            stored = await asyncio.wait_for(self._store.load(), timeout=timeout_seconds)
        except (SettingsStoreError, TimeoutError) as exc:
            logger.warning("No se cargaron overrides de configuración: %s", exc)
            return []

        applied: list[str] = []
        for key, raw in stored.items():
            definition = REGISTRY.get(key)
            if definition is None or not definition.editable:
                logger.warning("Override ignorado (clave desconocida o no editable): %s", key)
                continue
            try:
                value = coerce_value(definition, raw)
            except SettingValidationError as exc:
                logger.warning("Override inválido para %s: %s", key, exc)
                continue
            setattr(self._settings, key, value)
            self._overrides[key] = value
            applied.append(key)
        if applied:
            logger.info("Overrides de configuración aplicados", extra={"keys": applied})
        return sorted(applied)

    def snapshot(self) -> dict[str, Any]:
        return build_snapshot(self._settings, self._overrides)

    async def update(self, values: dict[str, Any]) -> dict[str, Any]:
        if not values:
            raise SettingValidationError("No se recibieron valores.")
        unknown = sorted(key for key in values if key not in REGISTRY)
        if unknown:
            raise SettingValidationError(f"Claves desconocidas: {', '.join(unknown)}.")
        readonly = sorted(key for key in values if not REGISTRY[key].editable)
        if readonly:
            raise SettingValidationError(
                f"Claves no editables en caliente: {', '.join(readonly)}. "
                "Cambiarlas requiere editar el entorno y reiniciar."
            )
        coerced = {key: coerce_value(REGISTRY[key], raw) for key, raw in values.items()}
        persisted = {
            key: value.get_secret_value() if isinstance(value, SecretStr) else value
            for key, value in coerced.items()
        }

        await self._store.upsert(persisted)

        applied: list[str] = []
        requires_restart: list[str] = []
        for key, value in coerced.items():
            self._overrides[key] = value
            if REGISTRY[key].restart_required:
                requires_restart.append(key)
            else:
                setattr(self._settings, key, value)
                applied.append(key)
        logger.info(
            "Configuración actualizada",
            extra={"keys": sorted(coerced), "requires_restart": sorted(requires_restart)},
        )
        return {
            "applied": sorted(applied),
            "requires_restart": sorted(requires_restart),
            "snapshot": self.snapshot(),
        }

    async def reset(self, keys: Sequence[str]) -> dict[str, Any]:
        if not keys:
            raise SettingValidationError("No se indicaron claves.")
        unknown = sorted(key for key in keys if key not in REGISTRY)
        if unknown:
            raise SettingValidationError(f"Claves desconocidas: {', '.join(unknown)}.")
        readonly = sorted(key for key in keys if not REGISTRY[key].editable)
        if readonly:
            raise SettingValidationError(f"Claves no editables en caliente: {', '.join(readonly)}.")

        await self._store.delete(keys)

        restored: list[str] = []
        for key in keys:
            definition = REGISTRY[key]
            self._overrides.pop(key, None)
            if not definition.restart_required:
                setattr(self._settings, key, self._fallback_value(definition))
            restored.append(key)
        logger.info("Configuración restablecida", extra={"keys": sorted(restored)})
        return {"applied": sorted(restored), "requires_restart": [], "snapshot": self.snapshot()}

    def _fallback_value(self, definition: SettingDefinition) -> Any:
        raw = os.environ.get(definition.env)
        if raw is not None:
            try:
                return coerce_value(definition, raw)
            except SettingValidationError:
                logger.warning(
                    "Valor de entorno inválido para %s; se usa el default.", definition.key
                )
        return default_value(definition)
