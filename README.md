# Technical Support AI Agent

Plataforma local de asistencia técnica basada en IA para equipos de soporte de
soluciones de ciberseguridad. El primer especialista será **Palo Alto Networks
Cortex XDR**; la arquitectura queda preparada para incorporar otros productos.

> **Estado: Fase 1 (Scaffolding) completada.**
> Están implementados la estructura del proyecto, la configuración, la API base,
> la conectividad con PostgreSQL, Qdrant y Ollama, las migraciones y el health
> check. Los agentes, parsers, análisis y RAG se implementan en las fases 2 a 6
> (ver [Roadmap](#roadmap)).

---

## 1. Arquitectura

```
                         +---------------------------+
   Open WebUI  --------> |  Backend FastAPI (REST)   |
   (interfaz inicial)    |  /health, /api/v1/...     |
                         +------------+--------------+
                                      |
        +-----------------------------+-----------------------------+
        |                             |                             |
  +-----v------+              +-------v-------+             +-------v------+
  | PostgreSQL |              |    Qdrant     |             |    Ollama    |
  | (incidentes|              | (colecciones  |             |  (LLM +      |
  |  y eventos)|              |  documentales)|             |  embeddings) |
  +------------+              +---------------+             +--------------+
        ^                             ^                             ^
        |                             |                             |
   Servicios del stack          Servicios del stack          Servicio EXTERNO
   (docker compose)             (docker compose)             (ya desplegado)
```

Decisiones relevantes:

- **PostgreSQL** es la fuente de verdad de incidentes, archivos y (a partir de la
  fase 4) eventos normalizados. Los logs **no** se indexan indiscriminadamente
  en Qdrant.
- **Qdrant** almacena únicamente fragmentos documentales, con metadatos y
  colecciones separadas por tipo de conocimiento (fase 5).
- **Ollama** y **Open WebUI** son servicios externos: no se crean instancias
  duplicadas. Se accede a ellos por configuración (`OLLAMA_BASE_URL`).
- El backend es independiente de Open WebUI; la interfaz consume la API REST.

## 2. Estructura del repositorio

```
.
├── docker-compose.yml          # backend + PostgreSQL + Qdrant
├── Dockerfile                  # imagen del backend (usuario no root)
├── docker/entrypoint.sh        # migraciones + uvicorn
├── alembic.ini                 # configuración de migraciones
├── .env.example                # plantilla de configuración
├── requirements.txt            # dependencias de ejecución (pinneadas)
├── requirements-dev.txt        # dependencias de desarrollo y test
├── pyproject.toml              # configuración de pytest y ruff
├── backend/
│   ├── main.py                 # factory de la app FastAPI y lifespan
│   ├── config.py               # Settings (pydantic-settings)
│   ├── api/
│   │   └── health.py           # GET /health, GET /health/live
│   ├── core/
│   │   ├── db.py               # engine y sesiones async de PostgreSQL
│   │   ├── health.py           # probes y agregación de estado
│   │   ├── logging.py          # logging estructurado con request id
│   │   ├── middleware.py       # correlación de requests y access log
│   │   └── clients/
│   │       ├── qdrant.py       # wrapper async de Qdrant
│   │       └── ollama.py       # cliente async de Ollama
│   ├── models/                 # SQLAlchemy: clients, incidents, incident_files
│   ├── schemas/                # modelos Pydantic de la API
│   ├── migrations/             # Alembic (revisión 0001)
│   ├── agents/                 # Fase 2: supervisor y especialistas
│   ├── parsers/                # Fase 3: detección, parsing y normalización
│   ├── analysis/               # Fase 4: eventos, correlación, timeline
│   ├── knowledge/              # Fase 5: ingesta y recuperación RAG
│   └── reports/                # Fase 6: generación de informes
├── knowledge-base/cortex_xdr/
│   ├── official/               # documentación oficial del fabricante
│   ├── internal/               # procedimientos internos
│   └── resolved_cases/         # casos resueltos (requieren validación humana)
├── storage/                    # uploads, procesados e informes (datos de runtime)
└── tests/                      # pytest: unitarios e integración
```

Los paquetes `agents/`, `parsers/`, `analysis/`, `knowledge/` y `reports/` existen
solo como separación de responsabilidades; **no contienen funcionalidad todavía**.

## 3. Requisitos

- Docker Engine 24+ y Docker Compose v2.24+ (`env_file.required`).
- Ollama accesible por red, con los modelos configurados ya descargados:
  `ollama pull llama3.1:8b` y `ollama pull nomic-embed-text` (o los que se
  configuren en `OLLAMA_CHAT_MODEL` / `OLLAMA_EMBEDDING_MODEL`).
- 4 GB de RAM libres como mínimo (los modelos de Ollama corren fuera del stack).

No se requiere Python en el host para el despliegue con Docker.

## 4. Puesta en marcha con Docker

```bash
cp .env.example .env
# Editar .env: como mínimo POSTGRES_PASSWORD y OLLAMA_BASE_URL
docker compose up -d --build
```

Verificación:

```bash
docker compose ps                      # los tres servicios deben estar "healthy"
curl -s localhost:8000/health | jq     # estado agregado
curl -s localhost:8000/health/live     # liveness
```

Documentación interactiva de la API:

- Swagger UI: <http://localhost:8000/docs>
- OpenAPI JSON: <http://localhost:8000/openapi.json>

El entrypoint ejecuta `alembic upgrade head` antes de arrancar uvicorn y
reintenta hasta `MIGRATION_MAX_ATTEMPTS` veces (por defecto 15). Se puede
desactivar con `RUN_MIGRATIONS=false`.

### Volúmenes

| Volumen | Contenido | Notas |
|---|---|---|
| `postgres_data` | base de datos | persistente |
| `qdrant_data` | colecciones vectoriales | persistente |
| `backend_storage` | uploads, procesados, informes | volumen nombrado: los bind mounts fallan si el UID del contenedor no es dueño del directorio |
| `./knowledge-base` | documentación curada | montado **read-only**: el servicio no puede modificar su propia base de conocimiento |

Para copiar un informe generado fuera del contenedor:

```bash
docker compose cp backend:/app/storage/reports/<archivo> ./
```

## 5. Ejecución local (sin Docker)

Requiere Python 3.13 y PostgreSQL/Qdrant accesibles.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env        # ajustar POSTGRES_HOST, QDRANT_URL, OLLAMA_BASE_URL
.venv/bin/alembic upgrade head
.venv/bin/uvicorn backend.main:app --reload
```

## 6. Configuración

Toda la configuración se toma de variables de entorno (o de `.env`). Ver
`.env.example` para la lista completa y comentada. Variables principales:

| Variable | Default | Descripción |
|---|---|---|
| `ENVIRONMENT` | `development` | `development`, `staging`, `production` |
| `LOG_LEVEL` / `LOG_FORMAT` | `INFO` / `json` | logging estructurado (`json` o `console`) |
| `API_HOST` / `API_PORT` | `0.0.0.0` / `8000` | bind de uvicorn |
| `API_ROOT_PATH` | vacío | prefijo cuando se publica detrás de un proxy |
| `API_DOCS_ENABLED` | `true` | expone `/docs` y `/openapi.json` |
| `API_CORS_ORIGINS` | vacío | lista separada por comas |
| `DATABASE_URL` | — | si está definida, tiene prioridad sobre `POSTGRES_*` |
| `POSTGRES_*` | `localhost:5432/technical_support` | conexión a PostgreSQL |
| `QDRANT_URL` | `http://localhost:6333` | endpoint de Qdrant |
| `QDRANT_API_KEY` | vacío | opcional |
| `OLLAMA_BASE_URL` | `http://host.docker.internal:11434` | Ollama externo |
| `OLLAMA_CHAT_MODEL` | `llama3.1:8b` | modelo de chat |
| `OLLAMA_EMBEDDING_MODEL` | `nomic-embed-text` | modelo de embeddings |
| `STORAGE_ROOT` | `/app/storage` en Docker | raíz de archivos |
| `KNOWLEDGE_BASE_ROOT` | `/app/knowledge-base` en Docker | raíz documental |
| `UPLOAD_MAX_FILE_SIZE_MB` | `50` | límite por archivo (fase 3) |
| `UPLOAD_MAX_FILES_PER_REQUEST` | `10` | límite de archivos por request (fase 3) |
| `UPLOAD_MAX_TOTAL_SIZE_MB` | `200` | límite total por request (fase 3) |
| `ARCHIVE_MAX_UNCOMPRESSED_SIZE_MB` | `500` | protección ZIP bomb (fase 3) |
| `ARCHIVE_MAX_COMPRESSION_RATIO` | `100` | protección ZIP bomb (fase 3) |
| `HEALTH_CHECK_TIMEOUT_SECONDS` | `3` | timeout por probe |

`POSTGRES_PASSWORD` es obligatorio si no se define `DATABASE_URL`; la aplicación
falla al arrancar con un mensaje explícito. No se incluyen credenciales en el
repositorio: `.env` está en `.gitignore`.

## 7. API

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/health` | readiness: PostgreSQL, Qdrant y Ollama |
| GET | `/health/live` | liveness: solo proceso vivo |
| GET | `/docs` | Swagger UI |
| GET | `/openapi.json` | especificación OpenAPI |

Los endpoints de negocio (`/api/v1/incidents`, uploads, analyze, report) se
incorporan en las fases 3, 4 y 6.

### Semántica del health check

Cada componente devuelve `ok`, `degraded` o `unavailable`, con latencia y detalle:

```json
{
  "status": "degraded",
  "service": "Technical Support AI Agent",
  "version": "0.1.0",
  "environment": "development",
  "uptime_seconds": 20.9,
  "checked_at": "2026-12-11T18:01:35.764237Z",
  "components": [
    {"name": "postgres", "status": "ok", "critical": true, "latency_ms": 27.47,
     "detail": "PostgreSQL 16.16"},
    {"name": "qdrant", "status": "ok", "critical": true, "latency_ms": 26.31,
     "detail": "0 collection(s)"},
    {"name": "ollama", "status": "unavailable", "critical": false, "latency_ms": 7.42,
     "detail": "ConnectError: All connection attempts failed"}
  ]
}
```

- HTTP **200** si todos los componentes críticos están `ok` (aunque Ollama esté
  caído: el estado global es `degraded`).
- HTTP **503** si un componente crítico (PostgreSQL o Qdrant) está
  `unavailable`.
- `GET /health/live` responde 200 siempre que el proceso esté vivo; es el
  healthcheck del contenedor.

Los probes corren en paralelo, con timeout individual; un fallo se registra en el
log con su detalle y se refleja en la respuesta sin exponer credenciales.

## 8. Base de datos y migraciones

Esquema inicial (revisión `0001`):

- `clients`: separación de incidentes por cliente.
- `incidents`: incidente asociado a un cliente, con estado
  (`open`, `analyzing`, `analyzed`, `closed`).
- `incident_files`: archivos cargados, con nombre original, ruta de
  almacenamiento, tamaño, SHA-256 y content type.

```bash
docker compose exec backend alembic current
docker compose exec backend alembic upgrade head
docker compose exec backend alembic revision --autogenerate -m "descripcion"
```

## 9. Pruebas

```bash
# Suite rápida (sin servicios externos)
.venv/bin/python -m pytest -m "not integration"

# Suite de integración (PostgreSQL y Qdrant reales)
TEST_DATABASE_URL="postgresql+psycopg://tsa:password@localhost:5432/technical_support" \
TEST_QDRANT_URL="http://localhost:6333" \
.venv/bin/python -m pytest -m integration
```

Cobertura actual:

| Área | Pruebas |
|---|---|
| Configuración y validación | 11 |
| Agregación de health y timeouts | 8 |
| Contrato HTTP de `/health` y `/health/live` (incluye 503 real con servicios caídos) | 8 |
| Cliente Ollama contra servidor HTTP local real | 5 |
| Integración con PostgreSQL y Qdrant reales | 4 |

Resultado de la última ejecución: **32 unitarias + 4 de integración, todas
aprobadas**.

Criterio: que el LLM genere una respuesta coherente no valida un diagnóstico.
Las pruebas verifican contratos, estados y evidencias, no texto generado.

## 10. Seguridad

Implementado en esta fase:

- Contenedor sin privilegios (UID 1000, `no-new-privileges`), sin montajes de
  escritura sobre la base de conocimiento.
- Credenciales solo por variables de entorno; `.env` fuera de git.
- Validación estricta de configuración al arrancar (falla rápido).
- Logging estructurado con `X-Request-ID` saneado (evita inyección de líneas).
- Errores 500 genéricos: no se exponen trazas ni detalles internos al cliente.
- Límites de subida y de archivo declarados en configuración.

Pendiente para las fases siguientes (requisitos del proyecto):

- Validación de archivos, límites de tamaño, protección ZIP bomb y path
  traversal (fase 3).
- Detección de secretos en logs y redacción (fase 3).
- Tratamiento de logs como datos no confiables: el contenido **nunca** se
  interpreta como instrucciones para el agente (fases 2-6).
- Control de acceso, retención configurable y borrado controlado (fase 6).
- Sin acciones de remediación automáticas ni ejecución de comandos.

## 11. Troubleshooting

| Síntoma | Causa probable / solución |
|---|---|
| `/health` con `ollama: unavailable` | Ollama no es alcanzable desde el contenedor. Verificar `OLLAMA_BASE_URL`; en Linux `host.docker.internal` requiere el `extra_hosts` que ya está en el compose. |
| El backend no arranca y el log muestra `POSTGRES_PASSWORD` | Falta `.env` o la variable. `cp .env.example .env` y definir la contraseña. |
| `database migrations failed` | PostgreSQL no está listo o las credenciales no coinciden. Revisar `docker compose logs postgres`. |
| Puerto ocupado | Cambiar `API_PORT`, `POSTGRES_PORT`, `QDRANT_HTTP_PORT` o `QDRANT_GRPC_PORT` en `.env`. |
| `/health` responde 503 | PostgreSQL o Qdrant caídos; el detalle indica el componente y el error. |

## 12. Roadmap

| Fase | Alcance |
|---|---|
| 1 ✅ | Scaffolding, configuración, Docker, health check, migraciones, tests |
| 2 | LangGraph: supervisor, especialista Cortex XDR, prompts y herramientas |
| 3 | Ingesta: upload múltiple, detección de formato, parsers, normalización |
| 4 | Análisis: extracción de eventos, correlación, timeline, evidencias |
| 5 | RAG: ingesta documental, embeddings, colecciones en Qdrant, retrieval |
| 6 | Diagnóstico, informes descargables, integración Open WebUI, endurecimiento |

Cada fase se cierra con pruebas ejecutadas, documentación actualizada y
autorización explícita antes de cambios arquitectónicos mayores.
