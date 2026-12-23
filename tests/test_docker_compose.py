"""Guards for the self-contained Docker Compose deployment."""

from __future__ import annotations

import re
from pathlib import Path

from backend.config import Settings

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "docker-compose.yml"
ENV_EXAMPLE = ROOT / ".env.example"

SERVICES = ("postgres", "qdrant", "backend", "open-webui")


def _compose() -> str:
    return COMPOSE.read_text(encoding="utf-8")


def _env_example_keys() -> set[str]:
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", text, re.MULTILINE))


def test_env_example_has_no_duplicate_keys() -> None:
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    keys = re.findall(r"^([A-Z][A-Z0-9_]*)=", text, re.MULTILINE)
    duplicates = sorted({key for key in keys if keys.count(key) > 1})
    assert not duplicates, f"claves duplicadas: {duplicates}"


def test_compose_declares_every_service() -> None:
    text = _compose()
    for service in SERVICES:
        assert re.search(rf"^  {service}:$", text, re.MULTILINE), service


def test_compose_has_no_required_interpolation() -> None:
    assert ":?" not in _compose()


def test_env_example_covers_compose_interpolation() -> None:
    referenced = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", _compose()))
    missing = referenced - _env_example_keys()
    assert not missing, f"variables ausentes en .env.example: {sorted(missing)}"


def test_compose_backend_environment_covers_settings() -> None:
    block = _compose().split("x-backend-environment:", 1)[1].split("\nservices:", 1)[0]
    declared = set(re.findall(r"^\s{2}([A-Z][A-Z0-9_]*):", block, re.MULTILINE))
    missing = {name.upper() for name in Settings.model_fields} - declared
    assert not missing, f"settings sin default en compose: {sorted(missing)}"


def test_compose_uses_external_ollama_and_bundled_data_services() -> None:
    text = _compose()
    assert 'OLLAMA_BASE_URL: "${OLLAMA_BASE_URL:-http://10.106.4.200:11434}"' in text
    assert 'OLLAMA_CHAT_MODEL: "${OLLAMA_CHAT_MODEL:-gpt-oss:120b-cloud}"' in text
    assert 'QDRANT_URL: "${QDRANT_URL:-http://qdrant:6333}"' in text
    assert 'POSTGRES_HOST: "postgres"' in text


def test_compose_does_not_bundle_ollama_services() -> None:
    text = _compose()
    assert not re.search(r"^  ollama:$", text, re.MULTILINE)
    assert not re.search(r"^  ollama-models:$", text, re.MULTILINE)
    assert "ollama_models:" not in text


def test_open_webui_defaults_to_slim_image():
    compose = Path(__file__).resolve().parents[1] / "docker-compose.yml"
    text = compose.read_text(encoding="utf-8")

    assert "open-webui/open-webui:slim" in text
