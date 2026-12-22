"""Configuration is the single source of runtime parameters."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url


def test_defaults(make_settings):
    settings = make_settings()

    assert settings.app_name == "Technical Support AI Agent"
    assert settings.app_version == "0.1.0"
    assert settings.environment == "development"
    assert settings.qdrant_url == "http://localhost:6333"
    assert settings.ollama_base_url == "http://10.106.4.200:11434"
    assert settings.ollama_chat_model == "gpt-oss:120b-cloud"
    assert settings.ollama_embedding_model == "nomic-embed-text"
    assert settings.llm_provider == "ollama"
    assert settings.llm_model == "gpt-oss:120b-cloud"
    assert settings.openrouter_base_url == "https://openrouter.ai/api/v1"
    assert settings.openrouter_api_key is None
    assert settings.openrouter_model == ""
    assert settings.postgres_pool_size == 5
    assert settings.cors_origins == []
    assert settings.api_root_path == ""


def test_database_credentials_are_required(make_settings):
    with pytest.raises(ValidationError, match="DATABASE_URL or POSTGRES_PASSWORD"):
        make_settings(postgres_password=None)


def test_database_url_wins_and_password_is_not_required(make_settings):
    settings = make_settings(
        postgres_password=None,
        database_url="postgresql+psycopg://user:secret@db.example:6543/support",
    )

    assert (
        settings.sqlalchemy_database_url
        == "postgresql+psycopg://user:secret@db.example:6543/support"
    )


def test_non_postgres_database_url_is_rejected(make_settings):
    with pytest.raises(ValidationError, match="PostgreSQL"):
        make_settings(database_url="mysql://user:secret@db/support")


def test_password_with_special_characters_is_url_encoded(make_settings):
    settings = make_settings(postgres_password="p@ss:w/rd#1")

    url = make_url(settings.sqlalchemy_database_url)
    assert url.password == "p@ss:w/rd#1"
    assert url.host == "localhost"
    assert url.port == 5432
    assert url.database == "technical_support"
    assert "%40" in settings.sqlalchemy_database_url


def test_cors_origins_are_parsed_and_trimmed(make_settings):
    settings = make_settings(api_cors_origins=" http://a.local , ,http://b.local ")

    assert settings.cors_origins == ["http://a.local", "http://b.local"]


def test_invalid_port_is_rejected(make_settings):
    with pytest.raises(ValidationError):
        make_settings(api_port=70000)


def test_service_urls_lose_trailing_slashes(make_settings):
    settings = make_settings(
        qdrant_url="http://qdrant:6333/",
        ollama_base_url="http://10.106.4.200:11434/",
        openrouter_base_url="https://openrouter.ai/api/v1/",
    )

    assert settings.qdrant_url == "http://qdrant:6333"
    assert settings.ollama_base_url == "http://10.106.4.200:11434"
    assert settings.openrouter_base_url == "https://openrouter.ai/api/v1"


def test_root_path_is_normalized(make_settings):
    assert make_settings(api_root_path="/").api_root_path == ""
    assert make_settings(api_root_path="api/v1/").api_root_path == "/api/v1"


def test_invalid_log_level_is_rejected(make_settings):
    with pytest.raises(ValidationError):
        make_settings(log_level="VERBOSE")


def test_empty_qdrant_api_key_is_treated_as_unset(make_settings):
    assert make_settings(qdrant_api_key="").qdrant_api_key is None
    assert make_settings(qdrant_api_key="  ").qdrant_api_key is None


def test_empty_openrouter_api_key_is_treated_as_unset(make_settings):
    assert make_settings(openrouter_api_key="").openrouter_api_key is None
    assert make_settings(openrouter_api_key="  ").openrouter_api_key is None


def test_effective_model_follows_provider(make_settings):
    openrouter = make_settings(
        llm_provider="openrouter",
        openrouter_model="openai/gpt-4o-mini",
    )
    ollama = make_settings(llm_provider="ollama")

    assert openrouter.llm_model == "openai/gpt-4o-mini"
    assert ollama.llm_model == "gpt-oss:120b-cloud"
