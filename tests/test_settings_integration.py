"""Configuration overrides against a real PostgreSQL database."""

from __future__ import annotations

import os

import pytest

from backend.core.db import Database
from backend.core.settings_service import DatabaseSettingsStore, SettingsService

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL must be set"),
]


async def test_override_round_trip_and_startup_application(make_settings):
    database = Database(TEST_DATABASE_URL)
    store = DatabaseSettingsStore(database)
    try:
        await store.upsert({"ollama_temperature": 0.25})
        assert (await store.load())["ollama_temperature"] == 0.25

        fresh = make_settings()
        applied = await SettingsService(fresh, store).load_overrides()

        assert "ollama_temperature" in applied
        assert fresh.ollama_temperature == 0.25

        await store.delete(["ollama_temperature"])
        assert "ollama_temperature" not in await store.load()
    finally:
        await store.delete(["ollama_temperature"])
        await database.close()
