# Technical Support AI Agent

Plataforma local de asistencia técnica basada en IA para equipos de soporte de
soluciones de ciberseguridad. El primer especialista será **Palo Alto Networks
Cortex XDR**; la arquitectura queda preparada para incorporar otros productos.

> **Estado: Fase 6 completada y ampliada con orquestador multiagente, herramientas
> controladas y configuración de Open WebUI desde la consola.**
> Fases 1-6: scaffolding, agente coordinador LangGraph, especialista Cortex XDR,
> ingesta multiarchivo/ZIP, análisis y correlación, RAG, informes descargables,
> consola web, chat persistente por incidente, especialistas incluidos para
> Windows, Linux y seguridad informática, orquestador que consolida varios
> especialistas, búsqueda documental/web controlada y adaptador OpenAI-compatible
> para Open WebUI. La validación con muestras reales de Cortex XDR sigue pendiente
> de que el equipo de soporte las provea (ver [Roadmap](#roadmap)).

---

## 1. Arquitectura

```
   Open WebUI  ----------------------+
   (interfaz inicial)                |
        |                            | REST
        | chat / embeddings          v
        v                  +---------------------------+
   +------------------+    |  Backend FastAPI (REST)   |
   | Ollama/OpenRouter| <- |  /health, /api/v1/...     |
   | (externos)       |    +------------+--------------+
   | chat + embeddings|                 |
   +------------------+                 |
              +-------------------------+-------------------------+
              |                         |                         |
        +-----v------+          +-------v-------+         +-------v------+
        | PostgreSQL |          |    Qdrant     |         |   storage    |
        | (incidentes|          | (colecciones  |         | (uploads,    |
        |  y eventos)|          |  documentales)|         |  informes)   |
        +------------+          +---------------+         +--------------+
```

Flujo de ingesta y análisis (fases 3-6):

```
POST /incidents/{id}/upload
        |
   [validación]  extensión, tamaño, encoding, ZIP (traversal, bombas, symlinks)
        |
   [detección]   formato + tecnología (marcadores explícitos)
        |
   [parser]      LOG/TXT/CSV/JSON/JSONL/XML; ZIP por miembro
        |
   [normalización] severidad, timestamp (nunca inventado), componente, event_id
        |
   PostgreSQL: incident_events (mensaje original intacto)
        |
POST /incidents/{id}/analyze
        |
   [extracción] -> [timeline] -> [correlación] -> [RAG] -> [especialista opcional]
        |
   incident_analyses (snapshot JSON)  ->  GET /report (Markdown)
```

Flujo del agente de diagnóstico:

```
POST /api/v1/agent/query
        |
   [classify]            reglas por alias + fallback LLM (solo si no hay match)
        |
   ¿especialista registrado? --no--> [unsupported] --> respuesta explicativa
        | si
   [route]               single | swarm (varios especialistas aplicables)
        |
   [run_specialist]      prepare -> generate -> validate -> repair (1 intento)
        |  o
   [run_swarm]           ejecuta especialistas en paralelo y consolida evidencias,
                         cronología, hipótesis y documentación sin mezclar causas
        |
   [consolidate]         estado final: completed | insufficient_information
        |
   respuesta JSON con informe de 10 secciones
```

Flujo de chat por incidente:

```
POST /api/v1/incidents/{id}/chat
        |
   [contexto determinista]  resumen de TODOS los eventos + análisis previo
        |                    (la transcripción se acota por AGENT_MAX_CONTEXT_CHARS
        |                     y se informa cuántos eventos quedaron fuera)
   [supervisor]             ruteo por la tecnología detectada en los archivos
        |
   [especialista.chat]      respuesta conversacional con las mismas reglas de evidencia
        |
   incident_chat_messages   historial persistente en PostgreSQL
```

Decisiones relevantes:

- **Ruteo determinista**: el modelo no elige el siguiente nodo ni las
  herramientas. Las aristas del grafo y las herramientas las define el código.
- **Sin comunicación libre entre agentes**: el especialista devuelve un informe
  estructurado y el supervisor lo consolida; no hay chat entre agentes.
- **Antialucinación**: se descarta toda evidencia cuyo mensaje no aparezca en la
  consulta o el contexto, y toda referencia documental si no hay documentación
  indexada (fase 5).
- **PostgreSQL** es la fuente de verdad de incidentes, archivos, eventos
  normalizados y snapshots de análisis. Los logs **no** se indexan
  indiscriminadamente en Qdrant.
- **Qdrant** almacena únicamente fragmentos documentales aprobados, con
  metadatos y colecciones separadas por tipo de conocimiento.
- **Ollama** es un servicio externo al stack; **Open WebUI** sí se incluye.
  El backend usa Ollama por defecto para chat y embeddings, y apunta a
  `OLLAMA_BASE_URL` (`http://10.106.4.200:11434` por defecto).
- **OpenRouter** es un proveedor de chat opcional, configurable en caliente desde
  **Configuración**. Se activa con `LLM_PROVIDER=openrouter`; la API key, la URL
  y el modelo se configuran desde la consola o por variables de entorno.
  Ollama sigue siendo necesario para los embeddings del RAG.
- Open WebUI puede conectarse al backend por el adaptador
  `/v1/chat/completions` (API compatible con OpenAI). La lógica del agente vive
  solo en el backend y el proveedor LLM se resuelve allí.
- El backend es independiente de Open WebUI; la consola propia y Open WebUI
  consumen la misma API REST.

## 2. Estructura del repositorio

```
.
├── docker-compose.yml          # backend + PostgreSQL + Qdrant + Open WebUI (Ollama externo)
├── Dockerfile                  # imagen del backend (usuario no root)
├── docker/entrypoint.sh        # migraciones + uvicorn
├── alembic.ini                 # configuración de migraciones
├── .env.example                # plantilla de configuración
├── requirements.txt            # dependencias de ejecución (pinneadas)
├── requirements-dev.txt        # dependencias de desarrollo y test
├── .github/workflows/ci.yml    # lint, migraciones, pytest y tests JS
├── pyproject.toml              # configuración de pytest y ruff
├── frontend/                   # consola web (estática, sin build)
│   ├── index.html              # shell de la SPA
│   ├── styles.css              # sistema visual (tema oscuro tipo dossier)
│   ├── app.js                  # vistas, fetch, historial local
│   └── lib/format.mjs          # helpers puros (Markdown, errores, formato)
├── backend/
│   ├── main.py                 # factory de la app FastAPI y lifespan
│   ├── config.py               # Settings (pydantic-settings)
│   ├── api/
│   │   ├── health.py           # GET /health, GET /health/live
│   │   ├── agent.py            # POST /api/v1/agent/query
│   │   ├── agents.py           # catálogo, alta y edición de especialistas
│   │   ├── agent_knowledge.py  # documentación RAG por agente
│   │   ├── system.py           # estado y reinicio de componentes
│   │   ├── chat.py             # chat persistente por incidente
│   │   ├── openai.py           # /v1/chat/completions para Open WebUI
│   │   ├── incidents.py        # CRUD de incidentes, análisis y eventos
│   │   ├── uploads.py          # POST /incidents/{id}/upload
│   │   ├── reports.py          # GET /incidents/{id}/report
│   │   └── settings.py         # configuración en caliente
│   ├── core/
│   │   ├── db.py               # engine y sesiones async de PostgreSQL
│   │   ├── health.py           # probes y agregación de estado
│   │   ├── logging.py          # logging estructurado con request id
│   │   ├── middleware.py       # correlación de requests y access log
│   │   ├── openwebui.py        # conexión OpenAI-compatible con Open WebUI
│   │   ├── restart.py          # reinicio del backend y de servicios Docker
│   │   └── clients/
│   │       ├── qdrant.py       # wrapper async de Qdrant
│   │       ├── llm.py          # contrato común de chat y modelos
│   │       ├── ollama.py       # cliente async de Ollama
│   │       ├── openrouter.py   # cliente async de OpenRouter
│   │       └── provider.py     # router Ollama/OpenRouter en caliente
│   ├── models/                 # SQLAlchemy: clientes, incidentes, archivos, eventos, chat, agentes
│   ├── schemas/                # modelos Pydantic (API, ingesta, informe)
│   ├── migrations/             # Alembic (revisiones 0001-0008)
│   ├── agents/
│   │   ├── configurable.py     # especialista dirigido por perfil del wizard
│   │   ├── supervisor.py       # coordinador LangGraph y consolidación de swarm
│   │   ├── base_agent.py       # grafo base del especialista (prepare/generate/validate/repair)
│   │   ├── technology.py       # catálogo y detección de tecnología
│   │   ├── skills.py           # herramientas: contexto, documentación, web y fabricantes
│   │   ├── vendor_search.py    # URLs de fabricante con login y protección SSRF
│   │   ├── tooling.py          # contrato de herramientas y registro
│   │   ├── validation.py       # filtros deterministas de evidencia y documentación
│   │   ├── registry.py         # especialistas disponibles
│   │   └── specialists/
│   │       ├── profiles.py     # perfiles incluidos Windows, Linux y ciberseguridad
│   │       └── cortex_xdr/
│   │           ├── agent.py    # especialista Cortex XDR
│   │           ├── prompts.py  # reglas del especialista
│   │           └── tools.py    # contexto de incidente (PostgreSQL)
│   ├── parsers/                # detección, parsers y normalización
│   │   ├── detector.py         # formato, encoding y tecnología
│   │   ├── generic.py          # parser de líneas configurable
│   │   ├── structured.py       # JSON, JSONL, CSV y XML
│   │   ├── service.py          # orquestación y topes de eventos
│   │   └── cortex_xdr/         # detector, parser y normalizador del especialista
│   ├── analysis/               # eventos, correlación, timeline y análisis
│   ├── knowledge/              # embeddings, ingesta y retrieval RAG
│   └── reports/                # generación de informes Markdown
├── knowledge-base/
│   ├── README.md               # formato de metadatos y flujo de aprobación
│   └── cortex_xdr/
│       ├── official/           # documentación oficial del fabricante
│       ├── internal/           # procedimientos internos
│       ├── resolved_cases/     # casos resueltos (requieren validación humana)
│       └── technical_reference/
├── storage/                    # uploads, procesados, informes y documentos de agentes
└── tests/                      # pytest: unitarios e integración
```

Las capas están implementadas: agentes (fase 2), ingesta y parsers (fase 3),
análisis y correlación (fase 4), RAG (fase 5) e informes (fase 6). El
especialista Cortex XDR usa un parser genérico configurable hasta contar con
muestras reales; no se asume ningún formato propietario.

## 3. Requisitos

- Docker Engine 24+ y Docker Compose v2.20+.
- Un servidor Ollama accesible en `OLLAMA_BASE_URL`
  (`http://10.106.4.200:11434` por defecto) con el modelo de embeddings
  `nomic-embed-text` y, si se usa Ollama para chat, `gpt-oss:120b-cloud`.
- Para chat con OpenRouter, una API key válida y un modelo disponible. Ollama
  sigue siendo necesario para embeddings.
- ~8 GB de disco para imágenes y volúmenes. El consumo de RAM/GPU de los modelos
  depende del servidor Ollama, no de este compose.
- Salida a Internet en el primer arranque para descargar las imágenes Docker.
  Para un despliegue offline, precargá las imágenes y los modelos en el servidor
  Ollama antes de levantar el stack.

No se requiere Python, PostgreSQL ni Qdrant en el host: corren en contenedores.
Ollama debe existir como servicio externo.

## 4. Puesta en marcha con Docker

No hace falta crear `.env`: todos los valores tienen un default en
`docker-compose.yml`.

```bash
docker compose up -d --build
```

Servicios:

| Servicio | Función | URL host |
|---|---|---|
| `postgres` | base relacional | `localhost:5432` |
| `qdrant` | base vectorial | `localhost:6333` |
| Ollama | servicio **externo**, no lo levanta este compose | `http://10.106.4.200:11434` |
| `backend` | API + consola | <http://localhost:8000> |
| `open-webui` | interfaz inicial | <http://localhost:3000> |

Tamaños de descarga (comprimidos, aproximados):

| Imagen | Tamaño | Nota |
|---|---|---|
| `open-webui:slim` | ~222 MB | default; sin modelos de embeddings incluidos, usa Ollama |
| `open-webui:main` | ~1.5 GB | alternativa completa; se puede fijar con `OPENWEBUI_IMAGE` |
| `postgres:16-alpine` | ~119 MB | base relacional |
| `qdrant/qdrant:v1.12.4` | ~78 MB | base vectorial |
| `backend` | ~93 MB | build local: Python 3.13 slim + dependencias |

Verificación:

```bash
docker compose ps                      # backend/postgres/qdrant/open-webui healthy
curl -s localhost:8000/health | jq     # estado agregado (incluye Ollama externo)
curl -s localhost:8000/health/live     # liveness
```

Consola web: <http://localhost:8000/ui/> (redirige desde `/`).

El stack no descarga modelos: usa el Ollama externo configurado en
`OLLAMA_BASE_URL` (`http://10.106.4.200:11434` por defecto). Ese servidor debe
tener disponibles `gpt-oss:120b-cloud` y `nomic-embed-text`. Si faltan, se
descargan en el host de Ollama, no en este compose:

```bash
ollama pull gpt-oss:120b-cloud
ollama pull nomic-embed-text
```

En entornos sin salida a Internet, precargá las imágenes Docker
(`docker save` / `docker load`) y los modelos en el servidor de Ollama antes de
levantar el stack.

Documentación interactiva de la API:

- Swagger UI: <http://localhost:8000/docs>
- OpenAPI JSON: <http://localhost:8000/openapi.json>

El entrypoint ejecuta `alembic upgrade head` antes de arrancar uvicorn y
reintenta hasta `MIGRATION_MAX_ATTEMPTS` veces (por defecto 15). Se puede
desactivar con `RUN_MIGRATIONS=false`.

### Primer flujo en la consola

La consola propia (`/ui`) es independiente de Open WebUI y cubre el flujo completo:

1. **Incidentes** → crear un incidente con cliente y título.
2. Seleccionar el incidente y **subir uno o varios archivos** (LOG, TXT, CSV,
   JSON, JSONL, XML o **ZIP**) con el selector “Elegir archivos”.
3. **Analizar incidente**. El análisis determinista corre siempre; la casilla
   “Ejecutar especialista (LLM)” agrega el diagnóstico del proveedor configurado.
4. Revisar resumen, hechos, evidencias, cronología, correlaciones, documentación
   e hipótesis; descargar el informe Markdown con **Descargar informe**.
5. Hacer clic en cualquier evidencia, evento de la cronología o correlación para
   abrir el archivo original en un modal, saltar a la línea citada y verla
   resaltada. Funciona también con miembros de ZIP.
6. Usar **Chat con el especialista** para seguir preguntando sobre el incidente.
   El agente recibe un resumen calculado sobre todos los eventos, el análisis
   previo y el historial persistente.
7. En **Agentes**, crear un especialista o editar uno existente (incluidos los
   perfiles integrados). Cada agente tiene prompt, aliases, herramientas,
   búsqueda en sitios de fabricante con login opcional, selector CSS de
   resultados y su propia documentación RAG. Los cambios se guardan como datos y
   el supervisor se recarga en caliente;
   no se ejecuta código generado.
8. En la sección **Knowledge base** de cada agente, subir PDF, Markdown, texto,
   HTML, JSON, CSV o XML. Los documentos aprobados se indexan en la colección
   correspondiente con filtro `agent_key`; los borradores quedan pendientes de
   aprobación humana.

**Configuración** permite editar en caliente el proveedor LLM (`ollama` u
`openrouter`), los modelos, la temperatura, el contexto, los límites del agente
y de carga. La URL, la API key y el modelo de OpenRouter se aplican en la
próxima consulta sin reiniciar. URL de Ollama, URL/timeout de Qdrant y
preferencia gRPC también son editables, pero indican “requiere reinicio”. Al
guardar, la consola abre un modal para reiniciar el backend desde la plataforma.
El backend se reinicia solo; para reiniciar PostgreSQL, Qdrant, Ollama u Open
WebUI hace falta el override opcional con socket Docker:

```bash
# DOCKER_GID debe coincidir con el grupo dueño del socket:
#   stat -c '%g' /var/run/docker.sock
DOCKER_GID=$(stat -c '%g' /var/run/docker.sock) \
  docker compose -f docker-compose.yml -f docker-compose.restart.yml up -d
```

Los parámetros que no son editables (puertos, imágenes, credenciales, storage)
se cambian en `.env` y se aplican al recrear el stack. La consola no tiene
autenticación: usala solo en una red interna.

### Volúmenes

| Volumen | Contenido | Notas |
|---|---|---|
| `postgres_data` | base de datos | persistente |
| `qdrant_data` | colecciones vectoriales | persistente |
| `backend_storage` | uploads, procesados, informes | volumen nombrado: los bind mounts fallan si el UID del contenedor no es dueño del directorio |
| `openwebui_data` | datos de Open WebUI | chat, configuración y caché local |
| `./knowledge-base` | documentación curada | montado **read-only**: el servicio no puede modificar su propia base de conocimiento |

Para copiar un informe generado fuera del contenedor:

```bash
docker compose cp backend:/app/storage/reports/<archivo> ./
```

## 5. Ejecución local (sin Docker)

Requiere Python 3.13 y PostgreSQL/Qdrant/Ollama accesibles.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env
# Ajustar en .env: POSTGRES_HOST=localhost, QDRANT_URL=http://localhost:6333,
# OLLAMA_BASE_URL=http://10.106.4.200:11434, STORAGE_ROOT=./storage,
# KNOWLEDGE_BASE_ROOT=./knowledge-base
.venv/bin/alembic upgrade head
.venv/bin/uvicorn backend.main:app --reload
```

## 6. Configuración

Toda la configuración se toma de variables de entorno. `docker-compose.yml`
declara **todas** las variables con sus valores por defecto, y `.env.example`
las replica comentadas; `.env` es opcional y solo sirve para sobreescribir. Ver
`.env.example` para la lista completa y comentada. Variables principales:

| Variable | Default | Descripción |
|---|---|---|
| `ENVIRONMENT` | `development` | `development`, `staging`, `production` |
| `LOG_LEVEL` / `LOG_FORMAT` | `INFO` / `json` | logging estructurado (`json` o `console`) |
| `DEBUG_LOG_PAYLOAD_MAX_CHARS` | `50000` | máximo de payload en trazas DEBUG; `0` no trunca |
| `API_HOST` / `API_PORT` | `0.0.0.0` / `8000` | bind interno de uvicorn; `API_PORT` también es el puerto host del backend |
| `API_ROOT_PATH` | vacío | prefijo cuando se publica detrás de un proxy |
| `API_DOCS_ENABLED` | `true` | expone `/docs` y `/openapi.json` |
| `API_CORS_ORIGINS` | vacío | lista separada por comas |
| `SERVE_UI` | `true` | publica la consola estática en `/ui` |
| `SETTINGS_OVERRIDES_ENABLED` | `true` | aplica al arrancar los overrides guardados en PostgreSQL |
| `DATABASE_URL` | — | si está definida, tiene prioridad sobre `POSTGRES_*` |
| `POSTGRES_*` | `postgres:5432/technical_support` | conexión a PostgreSQL dentro del stack |
| `POSTGRES_PASSWORD` | `tsa_local_dev_password` | default local; cambiar en `.env` |
| `QDRANT_URL` | `http://qdrant:6333` | endpoint de Qdrant dentro del stack |
| `QDRANT_API_KEY` | vacío | opcional |
| `LLM_PROVIDER` | `ollama` | proveedor de chat: `ollama` u `openrouter` |
| `OLLAMA_BASE_URL` | `http://10.106.4.200:11434` | Ollama externo; editable en la consola (requiere reinicio) |
| `OLLAMA_CHAT_MODEL` | `gpt-oss:120b-cloud` | modelo de chat cuando `LLM_PROVIDER=ollama` |
| `OLLAMA_EMBEDDING_MODEL` | `nomic-embed-text` | modelo de embeddings del RAG (siempre Ollama) |
| `OLLAMA_TEMPERATURE` | `0.1` | temperatura de generación (Ollama y OpenRouter) |
| `OLLAMA_NUM_CTX` | `8192` | ventana de contexto enviada a Ollama; OpenRouter la ignora |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | endpoint compatible con OpenAI |
| `OPENROUTER_API_KEY` | vacío | API key de OpenRouter; nunca se serializa |
| `OPENROUTER_MODEL` | vacío | modelo de OpenRouter, por ejemplo `openai/gpt-4o-mini` |
| `OPENROUTER_TIMEOUT_SECONDS` | `120` | timeout de las llamadas a OpenRouter |
| `AGENT_LLM_CLASSIFICATION_FALLBACK` | `true` | usar el LLM si las reglas no identifican la tecnología |
| `AGENT_MAX_QUERY_CHARS` | `8000` | longitud máxima de consulta |
| `AGENT_MAX_CONTEXT_CHARS` | `12000` | recorte del contexto enviado al modelo |
| `AGENT_MAX_HISTORY_TURNS` | `10` | turnos de historial aceptados |
| `OPENAI_COMPAT_API_KEY` | vacío | Bearer opcional para el adaptador `/v1/*` |
| `WEB_SEARCH_ENABLED` | `false` | habilita la herramienta de búsqueda web |
| `WEB_SEARCH_URL` | vacío | endpoint SearXNG (`.../search`) |
| `WEB_SEARCH_API_KEY` | vacío | API key opcional del buscador |
| `WEB_SEARCH_TIMEOUT_SECONDS` | `10` | timeout por consulta web |
| `WEB_SEARCH_MAX_RESULTS` | `5` | resultados máximos por consulta |
| `VENDOR_SEARCH_ALLOW_PRIVATE` | `false` | permite URLs privadas en la búsqueda por agente (solo redes controladas) |
| `VENDOR_SEARCH_TIMEOUT_SECONDS` | `15` | timeout por URL de fabricante |
| `VENDOR_SEARCH_MAX_BYTES` | `2000000` | bytes máximos descargados por URL |
| `RESTART_ENABLED` | `true` | habilita el reinicio desde la consola |
| `DOCKER_SOCKET_PATH` | `/var/run/docker.sock` | socket para reiniciar dependencias |
| `DOCKER_COMPOSE_PROJECT` | `technical-support-agent` | proyecto Compose cuyos contenedores se reinician |
| `OPENWEBUI_ENABLED` | `true` | habilita la integración con Open WebUI |
| `OPENWEBUI_BASE_URL` | `http://open-webui:8080` | URL interna para sincronizar la conexión |
| `OPENWEBUI_PUBLIC_URL` | `http://localhost:3000` | URL que abre el analista |
| `OPENWEBUI_OPENAI_BASE_URL` | `http://backend:8000/v1` | endpoint que consume Open WebUI |
| `OPENWEBUI_MODEL` | `auto` | modelo visible; `auto` usa el modelo del proveedor activo |
| `OPENWEBUI_ADMIN_API_KEY` | vacío | API key de administrador para aplicar la conexión |
| `OPENWEBUI_TIMEOUT_SECONDS` | `10` | timeout de sincronización |
| `STORAGE_ROOT` | `/app/storage` en Docker | raíz de archivos |
| `KNOWLEDGE_BASE_ROOT` | `/app/knowledge-base` en Docker | raíz documental |
| `UPLOAD_MAX_FILE_SIZE_MB` | `50` | límite por archivo (fase 3) |
| `UPLOAD_MAX_FILES_PER_REQUEST` | `10` | límite de archivos por request (fase 3) |
| `UPLOAD_MAX_TOTAL_SIZE_MB` | `200` | límite total por request (fase 3) |
| `ARCHIVE_MAX_UNCOMPRESSED_SIZE_MB` | `500` | protección ZIP bomb (fase 3) |
| `ARCHIVE_MAX_COMPRESSION_RATIO` | `100` | protección ZIP bomb (fase 3) |
| `HEALTH_CHECK_TIMEOUT_SECONDS` | `3` | timeout por probe |
| `API_PORT` | `8000` | puerto host del backend |
| `OPENWEBUI_PORT` | `3000` | puerto host de Open WebUI |
| `OPENWEBUI_IMAGE` | `ghcr.io/open-webui/open-webui:slim` | interfaz inicial (~222 MB); `:main` pesa ~1.5 GB |
| `WEBUI_AUTH` | `false` | autenticación de Open WebUI; solo red interna |
| `WEBUI_SECRET_KEY` | valor local | cambiar en `.env` |

`POSTGRES_PASSWORD` es obligatorio si no se define `DATABASE_URL`; el compose
incluye un default local para que `docker compose up` funcione sin `.env`. No se
incluyen credenciales reales en el repositorio: `.env` está en `.gitignore` y
los defaults deben cambiarse antes de exponer el stack.

### Configuración en caliente

La vista **Configuración** de la consola (`GET /api/v1/settings`) lista todos los
parámetros agrupados por componente, con su origen (`env`, `default` u
`override`), si admiten cambio en caliente y si requieren reinicio. Los valores
editables se guardan en la tabla `app_settings` (PostgreSQL) y se aplican:

- **En caliente**: proveedor LLM, modelos, temperatura, ventana de contexto,
  URL/API key/modelo de OpenRouter, límites del agente y límites de carga.
- **Al reiniciar**: `OLLAMA_BASE_URL`, `OLLAMA_TIMEOUT_SECONDS`, `QDRANT_URL`,
  `QDRANT_TIMEOUT_SECONDS`, `QDRANT_PREFER_GRPC`, `LOG_LEVEL`, `LOG_FORMAT` y
  `HEALTH_CHECK_TIMEOUT_SECONDS`. El valor queda persistido y el backend lo toma
  en el próximo arranque.

Los secretos (`POSTGRES_PASSWORD`, `DATABASE_URL`, `QDRANT_API_KEY`,
`OPENROUTER_API_KEY`, `OPENAI_COMPAT_API_KEY`, `WEB_SEARCH_API_KEY`,
`OPENWEBUI_ADMIN_API_KEY`) nunca se devuelven: la API solo informa
`configured: true/false`.

La fila **Ollama** incluye **Probar conexión**: consulta `/api/tags` contra la URL
escrita en el formulario (sin guardarla) y, si responde, muestra un selector con
los modelos disponibles. Elegir un modelo actualiza `OLLAMA_CHAT_MODEL`; hay que
pulsar **Guardar cambios** para persistirlo.

La fila **OpenRouter** tiene el mismo flujo: prueba `/models` con la URL, la API
key escrita y el modelo seleccionado, sin persistirlos. El selector actualiza
`OPENROUTER_MODEL`. Para activar OpenRouter, guardá `LLM_PROVIDER=openrouter`,
la API key y el modelo; el cambio se aplica en la próxima consulta.

### Trazas HTTP en DEBUG

Con `LOG_LEVEL=DEBUG` el backend registra cada petición entrante con IP de
cliente, método, ruta, query, headers redactados, body y estado; y cada petición
saliente con host, puerto, IP(s) resueltas, payload y respuesta. Cubre Ollama,
Qdrant por REST, Open WebUI y SearXNG, además del flujo de clasificación y ruteo
de agentes.

```bash
LOG_LEVEL=DEBUG
DEBUG_LOG_PAYLOAD_MAX_CHARS=50000  # 0 desactiva el truncado de texto
```

Los secretos (`Authorization`, cookies, API keys, passwords y tokens) se
redactan antes de serializar. Los cuerpos multipart/binarios se resumen por
tamaño. La búsqueda en sitios de fabricante registra estado y cabeceras, pero no
copia el cuerpo de la respuesta para no saltarse el límite de bytes. Las trazas
DEBUG pueden contener logs y prompts confidenciales: usarlas
solo en entornos controlados y con retención acotada.

Los errores de interacción con agentes o LLM devuelven un `detail` estructurado.
La consola muestra el módulo, la operación, el método y la URL, el host y puerto,
las IP(s) resueltas, el estado HTTP y un extracto redactado de la respuesta. Si
falla la búsqueda en un sitio de fabricante, la misma respuesta incluye esa
transacción. El extracto está acotado a 4000 caracteres.

La explicación completa de flujos, casos de uso e interacciones está en
[`docs/FLUJOS_Y_ARQUITECTURA.md`](docs/FLUJOS_Y_ARQUITECTURA.md).

## 7. API

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/health` | readiness: PostgreSQL, Qdrant y proveedor LLM activo |
| GET | `/health/live` | liveness: solo proceso vivo |
| POST | `/api/v1/agent/query` | coordinador: clasifica y devuelve un diagnóstico estructurado |
| POST | `/api/v1/incidents` | crea un incidente asociado a un cliente |
| GET | `/api/v1/incidents` | lista incidentes (filtros por cliente y estado) |
| GET | `/api/v1/incidents/{id}` | detalle con archivos y contadores |
| POST | `/api/v1/incidents/{id}/upload` | carga múltiple y normaliza eventos |
| GET | `/api/v1/incidents/{id}/events` | eventos normalizados (filtro por severidad) |
| POST | `/api/v1/incidents/{id}/analyze` | análisis determinista + RAG + especialista opcional |
| GET | `/api/v1/incidents/{id}/analysis` | último snapshot de análisis |
| GET | `/api/v1/incidents/{id}/report` | informe Markdown descargable |
| GET | `/api/v1/incidents/{id}/chat` | historial de chat persistente |
| POST | `/api/v1/incidents/{id}/chat` | consulta al especialista con contexto de todos los logs |
| DELETE | `/api/v1/incidents/{id}/chat` | borra el historial de chat |
| GET | `/api/v1/incidents/{id}/files/{file_id}/content` | ventana del archivo original alrededor de una línea |
| GET | `/api/v1/agents` | catálogo de especialistas incluidos, configurados y overrides |
| GET | `/api/v1/agents/tools` | herramientas disponibles y su estado de configuración |
| POST | `/api/v1/agents` | crea un especialista configurable con herramientas |
| PATCH | `/api/v1/agents/{key}` | edita un especialista o un perfil integrado |
| DELETE | `/api/v1/agents/{key}` | elimina un especialista o restablece un perfil integrado |
| GET | `/api/v1/agents/{key}/knowledge` | documentación RAG cargada para el agente |
| POST | `/api/v1/agents/{key}/knowledge` | sube e indexa documentación del agente |
| POST | `/api/v1/agents/{key}/knowledge/{id}/approve` | aprueba e indexa un borrador |
| DELETE | `/api/v1/agents/{key}/knowledge/{id}` | elimina documento y vectores |
| GET | `/api/v1/system/components` | componentes reiniciables y disponibilidad de Docker |
| POST | `/api/v1/system/restart` | reinicia backend o servicios del stack con confirmación |
| GET | `/api/v1/integrations/openwebui` | configuración efectiva para Open WebUI |
| POST | `/api/v1/integrations/openwebui/apply` | aplica la conexión OpenAI-compatible en Open WebUI |
| GET | `/v1/models` | modelos disponibles para Open WebUI |
| POST | `/v1/chat/completions` | adaptador OpenAI-compatible para Open WebUI |
| GET | `/api/v1/settings` | configuración efectiva agrupada (secretos enmascarados) |
| PATCH | `/api/v1/settings` | valida y persiste overrides; informa qué requiere reinicio |
| POST | `/api/v1/settings/ollama/test` | prueba la URL de Ollama y lista sus modelos |
| POST | `/api/v1/settings/openrouter/test` | prueba OpenRouter, valida API key y lista modelos |
| DELETE | `/api/v1/settings/{key}` | elimina el override y vuelve al entorno/default |
| GET | `/docs` | Swagger UI |
| GET | `/openapi.json` | especificación OpenAPI |

Todos los endpoints están documentados en Swagger UI (`/docs`). Los errores de
validación devuelven 413/415/422 con un mensaje explícito y sin detalles internos.

### Consola web

`GET /ui/` sirve una SPA estática incluida en la imagen (sin build ni CDN):

| Vista | Función |
|---|---|
| Consulta | envía la consulta al coordinador y renderiza el informe en 10 secciones |
| Incidentes | crea expedientes, sube múltiples logs o ZIP, analiza y descarga el informe |
| Historial | últimas 25 consultas en `localStorage`; se pueden reabrir, borrar o vaciar |
| Sistema | health agregado, tarjetas por componente, versión, entorno y límites |
| Configuración | parámetros por componente, edición en caliente o con reinicio, selección Ollama/OpenRouter, prueba de conexión y selección de modelo, reset, estado de PostgreSQL/Qdrant/LLM y sincronización de Open WebUI |
| Agentes | catálogo editable, alta y edición de perfiles, búsqueda en sitios de fabricante con login y selector, knowledge base por agente y reinicio de perfiles integrados |

Detalles funcionales:

- Separación visual de hechos, hipótesis (con probabilidad) e información
  faltante; la evidencia se muestra como `archivo:línea` con el mensaje original.
- Pestaña JSON con el payload completo; descarga del informe en Markdown o JSON
  generada en el navegador.
- Estados de error explícitos (503 sin proveedor LLM, 502 respuesta inválida,
  422 de validación) y botón de reintento; la consulta se puede cancelar.
- El historial vive solo en el navegador: no hay almacenamiento del lado del
  servidor ni envío a terceros.
- La vista Configuración muestra las dependencias (PostgreSQL, Qdrant y el
  proveedor LLM activo) con su estado de health y los parámetros de cada
  componente; guarda solo los campos modificados y avisa si alguno requiere
  reinicio.
- La tarjeta **Open WebUI** toma URL, endpoint OpenAI-compatible y modelo de la
  configuración del backend y permite aplicarlos con un botón. No duplica
  prompts ni herramientas en la interfaz.
- El **chat del caso** aparece después del análisis y conserva el especialista
  (o el conjunto consolidado) que analizó el incidente. Incluye un botón directo
  desde el panel de análisis y persiste el historial en PostgreSQL.
- El editor de agentes permite elegir herramientas. La búsqueda documental usa
  las colecciones aprobadas; la búsqueda web solo se habilita si
  `WEB_SEARCH_ENABLED=true` y `WEB_SEARCH_URL` apunta a un SearXNG.
- La búsqueda en sitios de fabricante usa una lista de URLs por agente, admite
  HTTP Basic o login por formulario, selector CSS opcional para acotar el
  contenido y bloquea redes privadas salvo que el administrador active
  `VENDOR_SEARCH_ALLOW_PRIVATE`. Las credenciales nunca se devuelven al
  navegador; solo se informa si están configuradas.
- La documentación cargada por agente se separa por tipo (`official`,
  `internal`, `technical_reference`) y se indexa con `agent_key`, `document_id`,
  versión y estado de aprobación. Un incidente nunca pasa automáticamente al
  knowledge base permanente.
- **Sin autenticación**: pensada para una red interna de confianza. El backend
  sigue siendo independiente de la interfaz y expone la misma API REST.

### Agente coordinador

```bash
curl -s -X POST localhost:8000/api/v1/agent/query \
  -H 'Content-Type: application/json' \
  -d '{"query": "Cortex XDR: el agente muestra Agent disconnected desde las 10:00"}' | jq
```

Respuesta (resumida):

```json
{
  "conversation_id": "7f3c1d9a0b6e4a0d8c2f5b1e9a4d3c77",
  "status": "completed",
  "technology": "cortex_xdr",
  "technology_label": "Palo Alto Networks Cortex XDR",
  "specialist": "cortex_xdr",
  "specialists": ["cortex_xdr"],
  "message": "El agente Cortex XDR no reporta al servidor.",
  "report": {
    "summary": "El agente Cortex XDR no reporta al servidor.",
    "evidence": [{"message": "Agent disconnected", "file": "agent.log", "line": 12}],
    "hypotheses": [{"statement": "...", "probability": "media", "reasoning": "...", "validation": "..."}],
    "facts": [],
    "not_available": ["Versión del agente"]
  },
  "warnings": [],
  "meta": {"model": "gpt-oss:120b-cloud", "latency_ms": 4210.5, "classification_source": "rules"}
}
```

Estados posibles:

| Estado | Significado |
|---|---|
| `completed` | informe válido con evidencia suficiente |
| `insufficient_information` | informe válido pero sin evidencia y con datos faltantes explícitos |
| `unsupported` | producto detectado sin especialista, o tecnología no identificada |
| `failed` | el modelo no produjo JSON válido tras el reintento de reparación |

Errores de infraestructura: **503** si el proveedor LLM no responde o le falta
configuración, **502** si responde con un error HTTP. Los detalles internos
quedan solo en el log.

Con `"strategy": "auto"` (default), si la consulta menciona varios productos con
especialista implementado, el coordinador ejecuta un swarm controlado y devuelve
`specialist: "orchestrator"` con `specialists` y un informe consolidado. Con
`"strategy": "single"` fuerza el especialista primario; `"swarm"` fuerza la
ejecución múltiple. Los especialistas no se comunican entre sí: el orquestador
solo consolida sus salidas.

El informe siempre separa hechos, hipótesis e información no disponible. El
especialista no ejecuta acciones ni propone remediaciones automáticas.

### Ingesta, análisis e informes

```bash
BASE=http://localhost:8000

# 1. Crear incidente (aislado por cliente)
IID=$(curl -sS -X POST $BASE/api/v1/incidents \
  -H 'Content-Type: application/json' \
  -d '{"client_name":"cliente-a","title":"Cortex XDR: agente desconectado"}' \
  | python -c 'import json,sys; print(json.load(sys.stdin)["id"])')

# 2. Cargar uno o varios archivos (LOG/TXT/CSV/JSON/JSONL/XML/ZIP)
curl -sS -X POST $BASE/api/v1/incidents/$IID/upload \
  -F "files=@tests/fixtures/cortex_xdr_synthetic.log;type=text/plain"

# 3. Analizar (determinista; include_agent=true requiere proveedor LLM)
curl -sS -X POST $BASE/api/v1/incidents/$IID/analyze \
  -H 'Content-Type: application/json' \
  -d '{"include_agent": false, "version": "1.0"}'

# 4. Descargar el informe
curl -sS $BASE/api/v1/incidents/$IID/report -o informe.md
```

El análisis siempre ejecuta extracción, cronología y correlación. La búsqueda
documental y el especialista son opcionales: si el proveedor LLM o Qdrant no
están disponibles, el análisis se completa igual y lo informa en `warnings` y
`not_available`.

Indexación documental (solo documentos `approved`):

```bash
docker compose exec backend python -m backend.knowledge.ingestion --dry-run
docker compose exec backend python -m backend.knowledge.ingestion
```

Ver `knowledge-base/README.md` para el formato de metadatos.

### Open WebUI

El backend expone un adaptador OpenAI-compatible sin duplicar prompts ni
herramientas. La consola muestra la configuración efectiva en **Configuración >
Conexión con Open WebUI** y puede aplicarla por la API de administración de Open
WebUI. Los valores salen de `OPENWEBUI_*` y se editan desde la consola; si Open
WebUI tiene autenticación, cargá una API key de administrador en el campo
`OPENWEBUI_ADMIN_API_KEY` (se guarda en PostgreSQL y nunca se devuelve).
`docker-compose.yml` también preconfigura
`OPENAI_API_BASE_URL=http://backend:8000/v1` y espera a que el backend esté
saludable. Si tu versión ignora esa variable, la tarjeta permite sincronizarla o
agregarla manualmente:

- **Base URL**: `http://backend:8000/v1` si Open WebUI corre en el mismo
  `docker-compose`; `http://localhost:8000/v1` desde el host.
- **API key**: cualquier valor si `OPENAI_COMPAT_API_KEY` está vacío; si se
  configura, usá exactamente ese valor como Bearer token.
- **Modelo**: el valor de `OLLAMA_CHAT_MODEL` (por ejemplo `gpt-oss:120b-cloud`).

El adaptador acepta `stream: true` y devuelve SSE, pero la generación del agente
es completa antes de emitir los fragmentos. Para el chat con logs de un
incidente usá la consola propia, que adjunta el contexto del incidente.

### Validación con muestras reales de Cortex XDR

El parser de Cortex XDR sigue siendo el genérico configurable porque el
repositorio no incluye muestras reales. Para validar un lote saneado:

```bash
.venv/bin/python -m backend.parsers.inspect /ruta/a/muestras/
```

El comando informa formato, encoding, tecnología, cantidad de eventos,
severidades y una muestra de eventos por archivo. No inventa formatos ni
identificadores: si una muestra real requiere un parser específico, se agrega
con fixtures y pruebas a partir de esa muestra.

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

- HTTP **200** si todos los componentes críticos están `ok` (aunque el proveedor
  LLM esté caído: el estado global es `degraded`). El componente se llama
  `ollama` u `openrouter` según `LLM_PROVIDER`.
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

Revisión `0002`: `app_settings` guarda los overrides de configuración (una fila
por clave, valor JSON, `updated_at`). Sin filas, todo se resuelve por entorno y
defaults.

Revisión `0003`:

- `incident_events`: eventos normalizados con archivo de origen, línea,
  timestamp original y normalizado, componente, severidad, mensaje original y
  `event_id`. Índices por incidente+timestamp y incidente+severidad.
- `incident_analyses`: snapshots JSON del análisis.
- `incident_files`: metadatos de procesamiento (formato, encoding, tecnología,
  cantidad de eventos, estado y error).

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
| Cliente OpenRouter, autenticación y router de proveedor | 8 |
| Detección de tecnología (reglas, límites de palabra, fallback LLM) | 8 |
| Validación anti-alucinación (evidencia, documentación, hechos) | 4 |
| Especialista Cortex XDR (esquema, reparación, evidencia, prompt) | 8 |
| Supervisor (ruteo, no soportado, consolidación, fallas) | 7 |
| Contrato HTTP de `/api/v1/agent/query` | 8 |
| Configuración en caliente (registro, validación, overrides, API, prueba de Ollama) | 30 |
| Detección de formato, parsers y normalización | 17 |
| Seguridad de carga (nombres, tamaños, ZIP bomb, traversal, symlinks) | 14 |
| Correlación, timeline e inconsistencias | 9 |
| Ensamblado del análisis determinista | 4 |
| Ingesta documental (chunking, metadatos, aprobación) | 6 |
| Informes (10 secciones, hechos vs hipótesis) | 4 |
| Consola web (CSP, traversal, IDs, `SERVE_UI`) | 8 |
| Chat de incidente, contexto completo, adaptador OpenAI y wizard | 8 |
| Búsqueda en sitios de fabricante (login, selector, límites, SSRF) | 6 |
| Documentación RAG por agente (extracción, chunks, payloads, borrado) | 5 |
| Reinicio de componentes sin socket Docker | 3 |
| Validación de perfiles y overrides de agentes | 3 |
| Integración: PostgreSQL, Qdrant, overrides, incidentes, chat, ZIP y agentes | 14 |
| Docker Compose: servicios, defaults y cobertura de variables | 7 |

Resultado de la última ejecución: **230 pruebas Python aprobadas + 9 de
JavaScript**; las 14 pruebas de integración se omiten cuando no hay PostgreSQL
ni Qdrant disponibles.

La consola tiene pruebas propias: se sirve con cabeceras CSP, se bloquea el path
traversal, se puede deshabilitar con `SERVE_UI=false` y un test verifica que cada
`id` usado por `app.js` exista en el HTML (evita que el cableado se desincronice).

```bash
# Helpers del frontend (Node 20+, sin dependencias)
node --test tests/js/format.test.mjs
```

Los servidores Ollama y OpenRouter de las pruebas son HTTP locales reales con
respuestas guionadas: ejercitan los clientes, el parseo del esquema, la
reparación, la autenticación y los códigos de error sin depender de un modelo.

Criterio: que el LLM genere una respuesta coherente no valida un diagnóstico.
Las pruebas verifican contratos, estados y evidencias, no texto generado.

## 10. Seguridad

Implementado:

- Contenedor sin privilegios (UID 1000, `no-new-privileges`), sin montajes de
  escritura sobre la base de conocimiento.
- Secretos de infraestructura solo por variables de entorno; `.env` fuera de
  git. Las credenciales de sitios de fabricante se guardan write-only en
  PostgreSQL y nunca se devuelven por la API.
- Validación estricta de configuración al arrancar (falla rápido).
- Logging estructurado con `X-Request-ID` saneado (evita inyección de líneas).
- Errores 500 genéricos: no se exponen trazas ni detalles internos al cliente.
- Límites de subida por archivo, por request y por archivo descomprimido.
- Validación de archivos: extensión allow-list (LOG, TXT, CSV, JSON, JSONL, XML,
  ZIP), nombre saneado, streaming con corte al exceder el límite y borrado del
  archivo parcial.
- Protección ZIP: rechazo de rutas absolutas o con `..`, enlaces simbólicos,
  entradas cifradas, ZIP anidados, duplicados, entradas vacías y bombas por
  ratio o tamaño descomprimido.
- Logs tratados como datos: el parser nunca interpreta instrucciones del
  contenido, conserva el mensaje original y no inventa identificadores.
- Redacción de secretos en trazas DEBUG: headers, cookies, tokens, API keys y
  campos `password` se reemplazan por `<redacted>` antes de serializar.
- Credenciales de sitios de fabricante write-only: la API devuelve solo
  `search_password_configured`; los logs de login redactan el formulario.
- Búsqueda de fabricantes con allow-list por agente y bloqueo SSRF de loopback,
  redes privadas, link-local, multicast y metadata cloud por defecto.
- Documentación por agente validada por extensión y tamaño, almacenada fuera de
  `knowledge-base` y aprobada antes de indexarse cuando se marca como borrador.
- Consultas tratadas como datos: el prompt del especialista ordena ignorar
  instrucciones embebidas en la consulta o en los logs (fase 2).
- Evidencia no verificable descartada antes de responder; referencias
  documentales descartadas si no hay documentación indexada (fase 2).
- El especialista valida que el incidente pertenezca al cliente indicado; no se
  revela la existencia de incidentes de otros clientes (fase 2).
- Sin herramientas de ejecución: el modelo no puede correr comandos ni tocar
  sistemas productivos.
- La consola se sirve con CSP estricta (`default-src 'self'`), sin scripts ni
  estilos inline, `X-Frame-Options: DENY` y `nosniff`. Todo el contenido del
  informe se inserta con `textContent`, nunca como HTML.
- Open WebUI arranca sin autenticación y con embeddings locales (Ollama); no
  descarga modelos de Hugging Face ni consulta servicios externos.
- El socket Docker solo se monta con `docker-compose.restart.yml`; el backend
  corre sin privilegios y no puede reiniciar servicios sin ese override.

Advertencia de despliegue:

- `docker compose up` usa credenciales por defecto (`POSTGRES_PASSWORD`,
  `WEBUI_SECRET_KEY`) para que el stack levante sin configuración. Cambialas en
  `.env` antes de exponer el stack fuera de una red interna.
- Los puertos se publican en `0.0.0.0`. Restringí el firewall o cambiá los
  mapeos si el host no es de confianza.
- Montar el socket Docker otorga al backend capacidad efectiva de reiniciar
  contenedores del host; usalo solo en hosts confiables y con `DOCKER_GID`
  acotado al grupo del socket.

Pendiente (requisitos del proyecto):

- Control de acceso y autenticación de la consola (hoy es solo red interna).
- Retención configurable y borrado programado de archivos/documentos.
- Endurecimiento del pipeline documental (antivirus, firma de documentos).
- Cifrado en reposo de credenciales de fabricantes (hoy write-only y protegidas
  por el acceso a PostgreSQL/volumen).
- Sin acciones de remediación automáticas ni ejecución de comandos.

## 11. Troubleshooting

| Síntoma | Causa probable / solución |
|---|---|
| `/health` con `ollama: unavailable` | El Ollama externo no responde. Verificá `OLLAMA_BASE_URL`, que el host sea alcanzable desde el contenedor y que el modelo de embeddings `nomic-embed-text` exista. Si usás chat Ollama, verificá también `gpt-oss:120b-cloud`. |
| `/health` con `openrouter: unavailable` | OpenRouter no responde o falta configuración. Verificá `LLM_PROVIDER=openrouter`, `OPENROUTER_API_KEY`, `OPENROUTER_BASE_URL` y que el modelo exista. |
| `database migrations failed` | PostgreSQL no está listo o la contraseña no coincide con el volumen existente. Revisar `docker compose logs postgres`. Si cambiaste `POSTGRES_PASSWORD` sobre un volumen ya inicializado, usá la contraseña original o recreá el volumen. |
| El backend no arranca y el log muestra `POSTGRES_PASSWORD` | `POSTGRES_PASSWORD` quedó vacío. Sin `.env`, el compose usa `tsa_local_dev_password`; si definís la variable, no la dejes en blanco. |
| Puerto ocupado | Cambiar `API_PORT`, `OPENWEBUI_PORT`, `POSTGRES_PORT`, `QDRANT_HTTP_PORT` o `QDRANT_GRPC_PORT`. |
| Open WebUI no responde en `:3000` | El primer arranque tarda 1-2 minutos. Ver `docker compose ps open-webui` y `docker compose logs open-webui`. |
| `/health` responde 503 | PostgreSQL o Qdrant caídos; el detalle indica el componente y el error. |

## 12. Roadmap

| Fase | Alcance |
|---|---|
| 1 ✅ | Scaffolding, configuración, Docker, health check, migraciones, tests |
| 2 ✅ | LangGraph: supervisor, especialista Cortex XDR, prompts, herramienta de incidente, endpoint `/api/v1/agent/query` y consola web |
| 3 ✅ | Ingesta: upload múltiple, detección de formato, parsers, normalización, seguridad de archivos |
| 4 ✅ | Análisis: extracción de eventos, correlación, timeline, inconsistencias, evidencias |
| 5 ✅ | RAG: ingesta documental con aprobación humana, embeddings, 4 colecciones, retrieval filtrado |
| 6 ✅ | Diagnóstico integrado, informes, chat por incidente, navegación a la línea del log, wizard de agentes y adaptador OpenAI-compatible para Open WebUI |
| 7 ✅ | Orquestador multiagente, especialistas Windows/Linux/ciberseguridad, herramientas de documentación y búsqueda web, y sincronización de Open WebUI desde la consola |
| 8 ⏳ | Validación con muestras reales de Cortex XDR; endurecimiento pendiente: detección/redacción de secretos, retención, control de acceso y autenticación |

Cada fase se cierra con pruebas ejecutadas, documentación actualizada y
autorización explícita antes de cambios arquitectónicos mayores.
