"""Catalog of configurable settings exposed by the configuration API.

Each definition declares where the value comes from, whether it can be changed
at runtime and how it must be validated. Secrets are never returned.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import SecretStr
from pydantic_core import PydanticUndefined

from backend.config import Settings

SettingKind = Literal["string", "int", "float", "bool", "path", "secret"]

GROUPS: tuple[tuple[str, str, str], ...] = (
    ("application", "Aplicación", "Identidad del servicio, entorno y logging."),
    ("api", "API", "Servidor HTTP, documentación y CORS."),
    ("database", "PostgreSQL", "Conexión y pool de la base relacional."),
    ("qdrant", "Qdrant", "Base vectorial para el sistema RAG."),
    ("llm", "Proveedor LLM", "Selección del proveedor de chat del coordinador y especialistas."),
    ("ollama", "Ollama", "Servicio externo de modelos de lenguaje y embeddings."),
    ("openrouter", "OpenRouter", "API compatible con OpenAI para modelos remotos."),
    ("agent", "Agente", "Límites del coordinador y del especialista."),
    ("tools", "Herramientas de agentes", "Búsqueda documental y búsqueda web controlada."),
    ("openwebui", "Open WebUI", "Conexión del adaptador OpenAI-compatible y sincronización."),
    ("storage", "Almacenamiento", "Rutas de archivos y base de conocimiento."),
    ("uploads", "Carga de archivos", "Límites de ingesta y protección contra archivos maliciosos."),
    ("health", "Health checks", "Sondeo de dependencias."),
)


class SettingValidationError(ValueError):
    """The submitted value is not valid for its definition."""


@dataclass(frozen=True)
class SettingDefinition:
    key: str
    env: str
    group: str
    label: str
    kind: SettingKind
    description: str
    editable: bool = False
    restart_required: bool = False
    secret: bool = False
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] | None = None

    @property
    def hides_value(self) -> bool:
        """Secrets are never serialized, whatever their declared kind."""
        return self.secret or self.kind == "secret"


DEFINITIONS: tuple[SettingDefinition, ...] = (
    SettingDefinition(
        "app_name",
        "APP_NAME",
        "application",
        "Nombre del servicio",
        "string",
        "Título que aparece en la documentación OpenAPI.",
    ),
    SettingDefinition(
        "app_version",
        "APP_VERSION",
        "application",
        "Versión",
        "string",
        "Versión informada por la API.",
    ),
    SettingDefinition(
        "environment",
        "ENVIRONMENT",
        "application",
        "Entorno",
        "string",
        "development, staging o production.",
        choices=("development", "staging", "production"),
    ),
    SettingDefinition(
        "log_level",
        "LOG_LEVEL",
        "application",
        "Nivel de log",
        "string",
        "Verbosity de los logs. Requiere reiniciar el backend.",
        editable=True,
        restart_required=True,
        choices=("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"),
    ),
    SettingDefinition(
        "log_format",
        "LOG_FORMAT",
        "application",
        "Formato de log",
        "string",
        "json para producción, console para lectura humana. Requiere reinicio.",
        editable=True,
        restart_required=True,
        choices=("json", "console"),
    ),
    SettingDefinition(
        "debug_log_payload_max_chars",
        "DEBUG_LOG_PAYLOAD_MAX_CHARS",
        "application",
        "Máximo de payload en DEBUG",
        "int",
        "Caracteres de request/response en trazas DEBUG; 0 no trunca. Requiere reinicio.",
        editable=True,
        restart_required=True,
        minimum=0,
    ),
    SettingDefinition(
        "settings_overrides_enabled",
        "SETTINGS_OVERRIDES_ENABLED",
        "application",
        "Cargar overrides al iniciar",
        "bool",
        "Si está activo, los valores guardados en PostgreSQL se aplican al arrancar.",
    ),
    SettingDefinition(
        "restart_enabled",
        "RESTART_ENABLED",
        "application",
        "Reinicio desde la plataforma",
        "bool",
        "Permite reiniciar el backend y, si hay acceso al socket Docker, otros servicios.",
        editable=True,
    ),
    SettingDefinition(
        "docker_socket_path",
        "DOCKER_SOCKET_PATH",
        "application",
        "Socket Docker",
        "string",
        "Socket local para reiniciar contenedores del stack. Vacío desactiva Docker.",
        editable=True,
        restart_required=True,
    ),
    SettingDefinition(
        "docker_compose_project",
        "DOCKER_COMPOSE_PROJECT",
        "application",
        "Proyecto Compose",
        "string",
        "Nombre del proyecto Compose usado para localizar los servicios.",
        editable=True,
        restart_required=True,
    ),
    SettingDefinition(
        "api_host", "API_HOST", "api", "Host", "string", "Interfaz de escucha del servidor."
    ),
    SettingDefinition(
        "api_port",
        "API_PORT",
        "api",
        "Puerto",
        "int",
        "Puerto HTTP del backend.",
        minimum=1,
        maximum=65535,
    ),
    SettingDefinition(
        "api_root_path",
        "API_ROOT_PATH",
        "api",
        "Root path",
        "string",
        "Prefijo cuando la API se publica detrás de un proxy.",
    ),
    SettingDefinition(
        "api_docs_enabled",
        "API_DOCS_ENABLED",
        "api",
        "Swagger habilitado",
        "bool",
        "Publica /docs, /redoc y /openapi.json.",
    ),
    SettingDefinition(
        "serve_ui", "SERVE_UI", "api", "Consola web", "bool", "Publica la consola estática en /ui."
    ),
    SettingDefinition(
        "api_cors_origins",
        "API_CORS_ORIGINS",
        "api",
        "Orígenes CORS",
        "string",
        "Lista separada por comas; vacío desactiva CORS.",
    ),
    SettingDefinition(
        "database_url",
        "DATABASE_URL",
        "database",
        "URL completa",
        "secret",
        "Si está definida, reemplaza a los parámetros POSTGRES_*.",
    ),
    SettingDefinition(
        "postgres_host", "POSTGRES_HOST", "database", "Host", "string", "Servidor PostgreSQL."
    ),
    SettingDefinition(
        "postgres_port",
        "POSTGRES_PORT",
        "database",
        "Puerto",
        "int",
        "Puerto de PostgreSQL.",
        minimum=1,
        maximum=65535,
    ),
    SettingDefinition(
        "postgres_user",
        "POSTGRES_USER",
        "database",
        "Usuario",
        "string",
        "Usuario de la aplicación.",
    ),
    SettingDefinition(
        "postgres_password",
        "POSTGRES_PASSWORD",
        "database",
        "Contraseña",
        "secret",
        "Nunca se devuelve; solo se informa si está definida.",
    ),
    SettingDefinition(
        "postgres_db", "POSTGRES_DB", "database", "Base de datos", "string", "Nombre de la base."
    ),
    SettingDefinition(
        "postgres_pool_size",
        "POSTGRES_POOL_SIZE",
        "database",
        "Tamaño del pool",
        "int",
        "Conexiones simultáneas por proceso.",
        minimum=1,
        maximum=50,
    ),
    SettingDefinition(
        "postgres_pool_timeout_seconds",
        "POSTGRES_POOL_TIMEOUT_SECONDS",
        "database",
        "Timeout del pool (s)",
        "float",
        "Espera máxima por una conexión libre.",
        minimum=1,
        maximum=300,
    ),
    SettingDefinition(
        "postgres_echo",
        "POSTGRES_ECHO",
        "database",
        "Echo SQL",
        "bool",
        "Registra cada sentencia SQL. Solo para depuración.",
    ),
    SettingDefinition(
        "qdrant_url",
        "QDRANT_URL",
        "qdrant",
        "URL",
        "string",
        "Endpoint HTTP de Qdrant. Se aplica al reiniciar el backend.",
        editable=True,
        restart_required=True,
    ),
    SettingDefinition(
        "qdrant_api_key",
        "QDRANT_API_KEY",
        "qdrant",
        "API key",
        "secret",
        "Nunca se devuelve; solo se informa si está definida.",
    ),
    SettingDefinition(
        "qdrant_timeout_seconds",
        "QDRANT_TIMEOUT_SECONDS",
        "qdrant",
        "Timeout (s)",
        "float",
        "Timeout de las llamadas a Qdrant. Se aplica al reiniciar el backend.",
        minimum=1,
        maximum=300,
        editable=True,
        restart_required=True,
    ),
    SettingDefinition(
        "qdrant_prefer_grpc",
        "QDRANT_PREFER_GRPC",
        "qdrant",
        "Preferir gRPC",
        "bool",
        "Usa gRPC en lugar de HTTP cuando está disponible. Se aplica al reiniciar el backend.",
        editable=True,
        restart_required=True,
    ),
    SettingDefinition(
        "llm_provider",
        "LLM_PROVIDER",
        "llm",
        "Proveedor",
        "string",
        "ollama usa el servicio externo configurado; openrouter usa su API compatible "
        "con OpenAI. Se aplica en la próxima consulta.",
        editable=True,
        choices=("ollama", "openrouter"),
    ),
    SettingDefinition(
        "ollama_base_url",
        "OLLAMA_BASE_URL",
        "ollama",
        "URL",
        "string",
        "Endpoint del servicio Ollama externo. " "Se aplica al reiniciar el backend.",
        editable=True,
        restart_required=True,
    ),
    SettingDefinition(
        "ollama_chat_model",
        "OLLAMA_CHAT_MODEL",
        "ollama",
        "Modelo de chat",
        "string",
        "Modelo usado por el coordinador y el especialista. Se aplica en la próxima consulta.",
        editable=True,
    ),
    SettingDefinition(
        "ollama_embedding_model",
        "OLLAMA_EMBEDDING_MODEL",
        "ollama",
        "Modelo de embeddings",
        "string",
        "Modelo para el RAG (fase 5). Se aplica en la próxima indexación.",
        editable=True,
    ),
    SettingDefinition(
        "ollama_timeout_seconds",
        "OLLAMA_TIMEOUT_SECONDS",
        "ollama",
        "Timeout (s)",
        "float",
        "Timeout de las llamadas a Ollama. Requiere reinicio.",
        editable=True,
        restart_required=True,
        minimum=1,
        maximum=900,
    ),
    SettingDefinition(
        "ollama_temperature",
        "OLLAMA_TEMPERATURE",
        "ollama",
        "Temperatura",
        "float",
        "Creatividad del modelo. Se usa con Ollama y OpenRouter. Baja para diagnóstico.",
        editable=True,
        minimum=0.0,
        maximum=2.0,
    ),
    SettingDefinition(
        "ollama_num_ctx",
        "OLLAMA_NUM_CTX",
        "ollama",
        "Ventana de contexto",
        "int",
        "Tokens de contexto solicitados a Ollama. OpenRouter ignora este valor.",
        editable=True,
        minimum=512,
        maximum=131072,
    ),
    SettingDefinition(
        "openrouter_base_url",
        "OPENROUTER_BASE_URL",
        "openrouter",
        "URL de la API",
        "string",
        "Endpoint compatible con OpenAI. Por defecto https://openrouter.ai/api/v1.",
        editable=True,
    ),
    SettingDefinition(
        "openrouter_api_key",
        "OPENROUTER_API_KEY",
        "openrouter",
        "API key",
        "secret",
        "Clave de OpenRouter. Nunca se devuelve; solo se informa si está definida.",
        editable=True,
    ),
    SettingDefinition(
        "openrouter_model",
        "OPENROUTER_MODEL",
        "openrouter",
        "Modelo",
        "string",
        "Identificador del modelo de OpenRouter, por ejemplo openai/gpt-4o-mini.",
        editable=True,
    ),
    SettingDefinition(
        "openrouter_timeout_seconds",
        "OPENROUTER_TIMEOUT_SECONDS",
        "openrouter",
        "Timeout (s)",
        "float",
        "Timeout de las llamadas a OpenRouter.",
        editable=True,
        minimum=1,
        maximum=900,
    ),
    SettingDefinition(
        "agent_llm_classification_fallback",
        "AGENT_LLM_CLASSIFICATION_FALLBACK",
        "agent",
        "Clasificación por LLM",
        "bool",
        "Permite que el modelo identifique la tecnología cuando las reglas no alcanzan.",
        editable=True,
    ),
    SettingDefinition(
        "agent_max_query_chars",
        "AGENT_MAX_QUERY_CHARS",
        "agent",
        "Máximo de la consulta",
        "int",
        "Caracteres aceptados en una consulta.",
        editable=True,
        minimum=100,
        maximum=200000,
    ),
    SettingDefinition(
        "agent_max_context_chars",
        "AGENT_MAX_CONTEXT_CHARS",
        "agent",
        "Máximo de contexto",
        "int",
        "Contexto de incidente incluido en el prompt.",
        editable=True,
        minimum=1000,
        maximum=500000,
    ),
    SettingDefinition(
        "agent_max_history_turns",
        "AGENT_MAX_HISTORY_TURNS",
        "agent",
        "Turnos de historial",
        "int",
        "Turnos previos enviados al modelo.",
        editable=True,
        minimum=0,
        maximum=50,
    ),
    SettingDefinition(
        "web_search_enabled",
        "WEB_SEARCH_ENABLED",
        "tools",
        "Búsqueda web",
        "bool",
        "Permite que los especialistas consulten el endpoint SearXNG configurado.",
        editable=True,
    ),
    SettingDefinition(
        "web_search_url",
        "WEB_SEARCH_URL",
        "tools",
        "Endpoint SearXNG",
        "string",
        "URL base o /search de SearXNG. Vacío deja la herramienta sin configurar.",
        editable=True,
        restart_required=True,
    ),
    SettingDefinition(
        "web_search_api_key",
        "WEB_SEARCH_API_KEY",
        "tools",
        "API key de búsqueda",
        "secret",
        "Opcional; nunca se devuelve.",
        editable=True,
    ),
    SettingDefinition(
        "web_search_timeout_seconds",
        "WEB_SEARCH_TIMEOUT_SECONDS",
        "tools",
        "Timeout de búsqueda (s)",
        "float",
        "Tiempo máximo por consulta web.",
        editable=True,
        minimum=1,
        maximum=120,
    ),
    SettingDefinition(
        "web_search_max_results",
        "WEB_SEARCH_MAX_RESULTS",
        "tools",
        "Resultados web",
        "int",
        "Cantidad máxima de resultados por consulta.",
        editable=True,
        minimum=1,
        maximum=20,
    ),
    SettingDefinition(
        "vendor_search_allow_private",
        "VENDOR_SEARCH_ALLOW_PRIVATE",
        "tools",
        "Permitir URLs privadas",
        "bool",
        "Habilita sitios internos para la búsqueda por agente. "
        "Riesgo de SSRF: usar solo en redes confiables.",
        editable=True,
    ),
    SettingDefinition(
        "vendor_search_timeout_seconds",
        "VENDOR_SEARCH_TIMEOUT_SECONDS",
        "tools",
        "Timeout de sitios (s)",
        "float",
        "Tiempo máximo por URL de fabricante.",
        editable=True,
        minimum=1,
        maximum=120,
    ),
    SettingDefinition(
        "vendor_search_max_bytes",
        "VENDOR_SEARCH_MAX_BYTES",
        "tools",
        "Máximo por página",
        "int",
        "Bytes máximos descargados de cada sitio.",
        editable=True,
        minimum=10000,
        maximum=20000000,
    ),
    SettingDefinition(
        "openwebui_enabled",
        "OPENWEBUI_ENABLED",
        "openwebui",
        "Integración habilitada",
        "bool",
        "Expone la configuración para Open WebUI y permite sincronizarla.",
        editable=True,
    ),
    SettingDefinition(
        "openwebui_base_url",
        "OPENWEBUI_BASE_URL",
        "openwebui",
        "URL interna",
        "string",
        "URL que usa el backend para hablar con Open WebUI dentro de Docker.",
        editable=True,
        restart_required=True,
    ),
    SettingDefinition(
        "openwebui_public_url",
        "OPENWEBUI_PUBLIC_URL",
        "openwebui",
        "URL pública",
        "string",
        "URL que abre el analista en el navegador.",
        editable=True,
        restart_required=True,
    ),
    SettingDefinition(
        "openwebui_openai_base_url",
        "OPENWEBUI_OPENAI_BASE_URL",
        "openwebui",
        "Base OpenAI-compatible",
        "string",
        "Endpoint que Open WebUI debe consumir; por defecto el adaptador del backend.",
        editable=True,
        restart_required=True,
    ),
    SettingDefinition(
        "openwebui_model",
        "OPENWEBUI_MODEL",
        "openwebui",
        "Modelo visible",
        "string",
        "Modelo por defecto en Open WebUI; auto usa el modelo del proveedor activo.",
        editable=True,
    ),
    SettingDefinition(
        "openai_compat_api_key",
        "OPENAI_COMPAT_API_KEY",
        "openwebui",
        "API key del adaptador",
        "secret",
        "Bearer opcional para /v1/*; Open WebUI debe usar el mismo valor.",
        editable=True,
    ),
    SettingDefinition(
        "openwebui_admin_api_key",
        "OPENWEBUI_ADMIN_API_KEY",
        "openwebui",
        "API key de administración",
        "secret",
        "Permite aplicar la conexión por API. Nunca se devuelve.",
        editable=True,
    ),
    SettingDefinition(
        "openwebui_timeout_seconds",
        "OPENWEBUI_TIMEOUT_SECONDS",
        "openwebui",
        "Timeout (s)",
        "float",
        "Timeout de las llamadas de sincronización.",
        editable=True,
        minimum=1,
        maximum=120,
    ),
    SettingDefinition(
        "storage_root",
        "STORAGE_ROOT",
        "storage",
        "Ruta de almacenamiento",
        "path",
        "Cargas, procesados e informes.",
    ),
    SettingDefinition(
        "knowledge_base_root",
        "KNOWLEDGE_BASE_ROOT",
        "storage",
        "Base de conocimiento",
        "path",
        "Documentos oficiales, internos y casos resueltos.",
    ),
    SettingDefinition(
        "upload_max_file_size_mb",
        "UPLOAD_MAX_FILE_SIZE_MB",
        "uploads",
        "Tamaño máximo por archivo (MB)",
        "int",
        "Límite individual de carga.",
        editable=True,
        minimum=1,
        maximum=10240,
    ),
    SettingDefinition(
        "upload_max_files_per_request",
        "UPLOAD_MAX_FILES_PER_REQUEST",
        "uploads",
        "Archivos por request",
        "int",
        "Cantidad máxima en una carga múltiple.",
        editable=True,
        minimum=1,
        maximum=200,
    ),
    SettingDefinition(
        "upload_max_total_size_mb",
        "UPLOAD_MAX_TOTAL_SIZE_MB",
        "uploads",
        "Tamaño total por request (MB)",
        "int",
        "Suma máxima de todos los archivos.",
        editable=True,
        minimum=1,
        maximum=51200,
    ),
    SettingDefinition(
        "archive_max_uncompressed_size_mb",
        "ARCHIVE_MAX_UNCOMPRESSED_SIZE_MB",
        "uploads",
        "Máximo descomprimido (MB)",
        "int",
        "Protección contra ZIP bombs.",
        editable=True,
        minimum=1,
        maximum=102400,
    ),
    SettingDefinition(
        "archive_max_compression_ratio",
        "ARCHIVE_MAX_COMPRESSION_RATIO",
        "uploads",
        "Ratio de compresión máximo",
        "int",
        "Relación descomprimido/comprimido aceptada.",
        editable=True,
        minimum=1,
        maximum=10000,
    ),
    SettingDefinition(
        "health_check_timeout_seconds",
        "HEALTH_CHECK_TIMEOUT_SECONDS",
        "health",
        "Timeout de sondeo (s)",
        "float",
        "Tiempo máximo por dependencia. Requiere reinicio.",
        editable=True,
        restart_required=True,
        minimum=0.5,
        maximum=60,
    ),
)

REGISTRY: dict[str, SettingDefinition] = {definition.key: definition for definition in DEFINITIONS}


def coerce_value(definition: SettingDefinition, raw: Any) -> Any:
    """Validate and normalize a submitted value."""
    if definition.kind == "secret":
        if not isinstance(raw, str) or not raw.strip():
            raise SettingValidationError(f"{definition.label}: no puede quedar vacío.")
        return SecretStr(raw.strip())
    if definition.kind == "bool":
        if not isinstance(raw, bool):
            raise SettingValidationError(f"{definition.label}: se esperaba true o false.")
        return raw
    if definition.kind in {"int", "float"}:
        if isinstance(raw, bool):
            raise SettingValidationError(f"{definition.label}: se esperaba un número.")
        try:
            number = int(raw) if definition.kind == "int" else float(raw)
        except (TypeError, ValueError, OverflowError) as exc:
            raise SettingValidationError(f"{definition.label}: se esperaba un número.") from exc
        if definition.kind == "int" and isinstance(raw, float) and not raw.is_integer():
            raise SettingValidationError(f"{definition.label}: se esperaba un entero.")
        if definition.minimum is not None and number < definition.minimum:
            raise SettingValidationError(f"{definition.label}: mínimo {definition.minimum}.")
        if definition.maximum is not None and number > definition.maximum:
            raise SettingValidationError(f"{definition.label}: máximo {definition.maximum}.")
        return number
    if definition.kind == "path":
        if not isinstance(raw, str) or not raw.strip():
            raise SettingValidationError(f"{definition.label}: ruta vacía.")
        return Path(raw.strip()).expanduser()
    if not isinstance(raw, str):
        raise SettingValidationError(f"{definition.label}: se esperaba texto.")
    value = raw.strip()
    if not value:
        raise SettingValidationError(f"{definition.label}: no puede quedar vacío.")
    if definition.choices and value not in definition.choices:
        raise SettingValidationError(
            f"{definition.label}: valores permitidos {', '.join(definition.choices)}."
        )
    return value


def default_value(definition: SettingDefinition) -> Any:
    default = Settings.model_fields[definition.key].default
    return None if default is PydanticUndefined else default


def json_value(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    return value


def build_snapshot(settings: Settings, overrides: dict[str, Any]) -> dict[str, Any]:
    groups: list[dict[str, Any]] = []
    for group_id, label, description in GROUPS:
        items = [
            _item(settings, definition, overrides)
            for definition in DEFINITIONS
            if definition.group == group_id
        ]
        groups.append({"id": group_id, "label": label, "description": description, "items": items})
    return {
        "groups": groups,
        "overrides": sorted(overrides),
        "app_version": settings.app_version,
        "environment": settings.environment,
    }


def _item(
    settings: Settings, definition: SettingDefinition, overrides: dict[str, Any]
) -> dict[str, Any]:
    current = getattr(settings, definition.key)
    if definition.key in overrides:
        source = "override"
    elif os.environ.get(definition.env) is not None:
        source = "env"
    else:
        source = "default"
    return {
        "key": definition.key,
        "env": definition.env,
        "group": definition.group,
        "label": definition.label,
        "description": definition.description,
        "kind": definition.kind,
        "value": None if definition.hides_value else json_value(current),
        "default": None if definition.hides_value else json_value(default_value(definition)),
        "source": source,
        "editable": definition.editable,
        "restart_required": definition.restart_required,
        "secret": definition.hides_value,
        "configured": current is not None,
        "minimum": definition.minimum,
        "maximum": definition.maximum,
        "choices": list(definition.choices) if definition.choices else None,
    }
