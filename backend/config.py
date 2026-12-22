"""Typed application configuration sourced from environment variables.

Every address, port, model and limit is configurable through environment
variables or a local ``.env`` file. See ``.env.example`` for the full list.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    """Application settings.

    Environment variable names are the upper-case field names (e.g.
    ``POSTGRES_HOST``, ``QDRANT_URL``). ``DATABASE_URL``, when present, takes
    precedence over the discrete ``POSTGRES_*`` values.
    """

    model_config = SettingsConfigDict(
        env_file=DEFAULT_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Technical Support AI Agent"
    app_version: str = "0.1.0"
    environment: Literal["development", "staging", "production"] = "development"
    log_level: LogLevel = "INFO"
    log_format: Literal["json", "console"] = "json"
    # Maximum characters of request/response payload written by DEBUG tracing.
    # Zero disables text truncation; binary and multipart bodies are summarized.
    debug_log_payload_max_chars: int = Field(default=50000, ge=0)

    api_host: str = "0.0.0.0"
    api_port: int = Field(default=8000, ge=1, le=65535)
    api_root_path: str = ""
    api_docs_enabled: bool = True
    serve_ui: bool = True
    # Apply overrides stored in PostgreSQL at startup (configuration API).
    settings_overrides_enabled: bool = True
    api_cors_origins: str = ""

    database_url: str | None = None
    postgres_host: str = "localhost"
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_user: str = "tsa"
    postgres_password: SecretStr | None = None
    postgres_db: str = "technical_support"
    postgres_pool_size: int = Field(default=5, ge=1, le=50)
    postgres_pool_timeout_seconds: float = Field(default=30.0, gt=0)
    postgres_echo: bool = False

    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: SecretStr | None = None
    qdrant_timeout_seconds: float = Field(default=10.0, gt=0)
    qdrant_prefer_grpc: bool = False

    llm_provider: Literal["ollama", "openrouter"] = "ollama"
    ollama_base_url: str = "http://10.106.4.200:11434"
    ollama_chat_model: str = "gpt-oss:120b-cloud"
    ollama_embedding_model: str = "nomic-embed-text"
    ollama_timeout_seconds: float = Field(default=60.0, gt=0)
    ollama_temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    ollama_num_ctx: int = Field(default=8192, ge=512)
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_api_key: SecretStr | None = None
    openrouter_model: str = ""
    openrouter_timeout_seconds: float = Field(default=120.0, gt=0, le=900)

    # --- Agent layer ---
    agent_llm_classification_fallback: bool = True
    agent_max_query_chars: int = Field(default=8000, ge=100)
    agent_max_context_chars: int = Field(default=12000, ge=1000)
    agent_max_history_turns: int = Field(default=10, ge=0, le=50)
    openai_compat_api_key: SecretStr | None = None

    # --- Specialist tools ---
    web_search_enabled: bool = False
    web_search_url: str = ""
    web_search_api_key: SecretStr | None = None
    web_search_timeout_seconds: float = Field(default=10.0, gt=0, le=120)
    web_search_max_results: int = Field(default=5, ge=1, le=20)

    # --- Per-agent vendor site search ---
    vendor_search_allow_private: bool = False
    vendor_search_timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    vendor_search_max_bytes: int = Field(default=2_000_000, ge=10_000, le=20_000_000)

    # --- Platform restart ---
    restart_enabled: bool = True
    docker_socket_path: str = "/var/run/docker.sock"
    docker_compose_project: str = "technical-support-agent"

    # --- Open WebUI integration ---
    openwebui_enabled: bool = True
    openwebui_base_url: str = "http://open-webui:8080"
    openwebui_public_url: str = "http://localhost:3000"
    openwebui_openai_base_url: str = "http://backend:8000/v1"
    openwebui_model: str = "auto"
    openwebui_admin_api_key: SecretStr | None = None
    openwebui_timeout_seconds: float = Field(default=10.0, gt=0, le=120)

    storage_root: Path = PROJECT_ROOT / "storage"
    knowledge_base_root: Path = PROJECT_ROOT / "knowledge-base"

    upload_max_file_size_mb: int = Field(default=50, ge=1)
    upload_max_files_per_request: int = Field(default=10, ge=1)
    upload_max_total_size_mb: int = Field(default=200, ge=1)
    archive_max_uncompressed_size_mb: int = Field(default=500, ge=1)
    archive_max_compression_ratio: int = Field(default=100, ge=1)

    health_check_timeout_seconds: float = Field(default=3.0, gt=0, le=60)

    @field_validator(
        "qdrant_url",
        "ollama_base_url",
        "openrouter_base_url",
        "web_search_url",
        "openwebui_base_url",
        "openwebui_public_url",
        "openwebui_openai_base_url",
    )
    @classmethod
    def _strip_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @field_validator(
        "openrouter_base_url",
        "web_search_url",
        "openwebui_base_url",
        "openwebui_public_url",
        "openwebui_openai_base_url",
    )
    @classmethod
    def _validate_http_url(cls, value: str) -> str:
        if not value:
            return value
        from urllib.parse import urlsplit

        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("La URL debe usar http o https y tener host.")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("La URL no puede incluir credenciales, query string ni fragmento.")
        return value

    @field_validator(
        "qdrant_api_key",
        "openrouter_api_key",
        "openai_compat_api_key",
        "web_search_api_key",
        "openwebui_admin_api_key",
        mode="before",
    )
    @classmethod
    def _empty_api_key_is_none(cls, value: str | None) -> str | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("api_root_path")
    @classmethod
    def _normalize_root_path(cls, value: str) -> str:
        value = value.strip()
        if not value or value == "/":
            return ""
        return "/" + value.strip("/")

    @field_validator("database_url")
    @classmethod
    def _validate_database_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not value.startswith("postgresql"):
            raise ValueError("DATABASE_URL must be a PostgreSQL URL")
        return value

    @model_validator(mode="after")
    def _require_database_credentials(self) -> Settings:
        if self.database_url:
            return self
        password = self.postgres_password.get_secret_value() if self.postgres_password else ""
        if not password:
            raise ValueError("Either DATABASE_URL or POSTGRES_PASSWORD must be set")
        return self

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.api_cors_origins.split(",") if origin.strip()]

    @property
    def sqlalchemy_database_url(self) -> str:
        """SQLAlchemy DSN, with the password safely URL-encoded."""
        if self.database_url:
            return self.database_url
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value() if self.postgres_password else "",
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        ).render_as_string(hide_password=False)

    @property
    def llm_model(self) -> str:
        if self.llm_provider == "openrouter":
            return self.openrouter_model.strip()
        return self.ollama_chat_model

    @property
    def llm_temperature(self) -> float:
        return self.ollama_temperature

    @property
    def llm_num_ctx(self) -> int:
        return self.ollama_num_ctx

    @property
    def openwebui_effective_model(self) -> str:
        if self.openwebui_model.strip().lower() in {"", "auto"}:
            return self.llm_model
        return self.openwebui_model.strip()

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
