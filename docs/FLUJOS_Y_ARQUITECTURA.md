# Flujos, casos de uso e interacciones

Documento de referencia de **Technical Support AI Agent**. Explica cómo se
comunican las piezas del sistema, qué ocurre en cada operación y qué límites de
seguridad se aplican. Está pensado para desarrollo, soporte y operación local.

---

## 1. Alcance

La plataforma asiste a un equipo de soporte de ciberseguridad:

- Recibe incidentes y uno o más archivos de logs.
- Detecta formato, codificación y tecnología.
- Normaliza eventos conservando el mensaje original.
- Correlaciona eventos y construye una cronología.
- Recupera documentación aprobada mediante RAG.
- Ejecuta un especialista (Cortex XDR en esta etapa) con reglas de evidencia.
- Permite conversar con el especialista sobre un incidente.
- Genera informes técnicos descargables.
- Expone un adaptador OpenAI-compatible para Open WebUI.

Todo el procesamiento es local. Ollama, Qdrant, PostgreSQL y Open WebUI se
ejecutan en infraestructura controlada por el equipo. El chat puede usar Ollama
o OpenRouter; OpenRouter es un proveedor externo opcional y Ollama sigue siendo
obligatorio para los embeddings del RAG.

---

## 2. Vista de componentes

```mermaid
flowchart LR
    U[Analista] --> UI[Consola web /ui]
    U --> OWUI[Open WebUI]
    UI -->|REST| API[Backend FastAPI]
    OWUI -->|OpenAI-compatible /v1| API
    API -->|SQL| PG[(PostgreSQL)]
    API -->|HTTP REST| QD[(Qdrant)]
    API -->|HTTP /api/chat, /api/embed| OL[Ollama]
    API -->|HTTP /chat/completions opcional| OR[OpenRouter]
    API -->|HTTP admin| OWUI
    API -->|opcional| WEB[SearXNG]
    API --> FS[(storage/)]
    API --> KB[(knowledge-base/)]
```

| Componente | Responsabilidad | Estado |
|---|---|---|
| Consola web (`frontend/`) | Incidentes, carga, análisis, chat, configuración, salud | Incluida |
| Backend FastAPI (`backend/`) | API REST, orquestación, parsing, RAG, informes | Incluido |
| PostgreSQL | Incidentes, archivos, eventos, análisis, chat, overrides | Incluido |
| Qdrant | Fragmentos documentales aprobados y búsqueda vectorial | Incluido |
| Ollama | LLM de chat por defecto y modelo de embeddings | Externo |
| OpenRouter | LLM de chat alternativo compatible con OpenAI | Externo opcional |
| Open WebUI | Interfaz alternativa basada en el adaptador OpenAI | Incluido o externo |
| SearXNG | Búsqueda web opcional y controlada | Opcional |
| `storage/` | Archivos originales, procesados e informes | Volumen local |
| `knowledge-base/` | Documentos y sidecars de metadatos | Volumen local |

### Principios de diseño

1. **Ruteo determinista.** El LLM no decide qué especialista se ejecuta ni qué
   herramienta se usa; las aristas del grafo y las herramientas están en código.
2. **Sin comunicación libre entre agentes.** El supervisor invoca especialistas
   y consolida resultados. Los especialistas no se hablan entre sí.
3. **Evidencia primero.** Toda evidencia debe poder rastrearse a archivo y línea.
   Una hipótesis nunca se presenta como causa confirmada.
4. **PostgreSQL es la fuente de verdad** para incidentes y eventos. Los logs no
   se indexan masivamente en Qdrant.
5. **Qdrant solo contiene conocimiento aprobado.** Los incidentes no pasan a la
   base permanente sin validación humana.
6. **El backend es independiente de la interfaz.** La consola propia y Open
   WebUI consumen la misma API.

---

## 3. Arranque y ciclo de vida

```mermaid
sequenceDiagram
    participant C as docker compose
    participant B as Backend
    participant P as PostgreSQL
    participant Q as Qdrant
    participant O as Ollama
    participant W as Open WebUI

    C->>P: inicia PostgreSQL
    C->>Q: inicia Qdrant
    C->>O: inicia Ollama
    C->>B: inicia backend (espera health)
    B->>P: conecta y ejecuta migraciones
    B->>Q: crea cliente HTTP
    B->>O: crea cliente HTTP
    B->>B: carga overrides de configuración
    B->>B: construye especialistas y supervisor LangGraph
    C->>W: inicia Open WebUI
    W->>B: /v1/models y /v1/chat/completions
```

En `backend/main.py`:

1. Se construye `Settings` desde entorno/`.env`.
2. Se configura logging estructurado (`LOG_LEVEL`, `LOG_FORMAT`).
3. Se registran middlewares: request id, trazas HTTP DEBUG y cabeceras de
   seguridad.
4. En el `lifespan` se conectan PostgreSQL, Qdrant, Ollama y el router LLM
   (`LLMRouter`), que resuelve Ollama u OpenRouter según `LLM_PROVIDER`.
5. Se cargan overrides guardados en PostgreSQL si
   `SETTINGS_OVERRIDES_ENABLED=true`.
6. Se crean `KnowledgeRetriever`, especialistas y `Supervisor`.
7. Al apagar se cierran clientes HTTP y la base de datos.

---

## 4. Flujos principales

### 4.1 Health check

**Endpoint:** `GET /health`

```mermaid
sequenceDiagram
    participant UI as Consola
    participant API as Backend
    participant P as PostgreSQL
    participant Q as Qdrant
    participant L as Proveedor LLM

    UI->>API: GET /health
    par En paralelo
        API->>P: ping()
        API->>Q: get_collections()
        API->>L: list_models()
    end
    API-->>UI: estado agregado + latencias
```

- PostgreSQL y Qdrant son críticos.
- El proveedor LLM activo (Ollama u OpenRouter) es no crítico: si falla, el
  estado global queda `degraded`, no `unavailable`.
- Los probes tienen timeout configurable (`HEALTH_CHECK_TIMEOUT_SECONDS`).

### 4.2 Crear un incidente

**Endpoint:** `POST /api/v1/incidents`

```mermaid
sequenceDiagram
    participant UI as Consola
    participant API as Backend
    participant P as PostgreSQL

    UI->>API: POST {client_name, title}
    API->>P: buscar/crear cliente
    API->>P: crear incidente
    API-->>UI: incidente con id UUID
```

- El cliente se crea si no existe.
- El incidente nace con estado inicial y sin archivos.
- `GET /api/v1/incidents` permite filtrar por cliente y estado, con paginación.

### 4.3 Cargar logs

**Endpoint:** `POST /api/v1/incidents/{incident_id}/upload`

Acepta múltiples archivos y ZIP. Flujo:

```mermaid
flowchart TD
    A[Upload multipart] --> B[Validar cantidad y nombres]
    B --> C[Guardar archivo temporal con límite de tamaño]
    C --> D[Calcular SHA-256]
    D --> E[Detectar encoding]
    E --> F[Detectar formato]
    F --> G{¿ZIP?}
    G -->|Sí| H[Inspeccionar miembros: traversal, bombas, symlinks]
    H --> I[Parsear cada miembro]
    G -->|No| J[Parsear archivo]
    I --> K[Normalizar eventos]
    J --> K
    K --> L[Insertar eventos en PostgreSQL]
    L --> M[Actualizar metadatos del archivo]
```

Controles aplicados:

- Extensión permitida y nombre saneado.
- Límite por archivo, por request y total.
- Detección de ZIP bomb por tamaño descomprimido y ratio de compresión.
- Protección contra path traversal y symlinks en ZIP.
- Detección de codificación antes de decodificar.
- Límite de eventos por archivo (`MAX_EVENTS_PER_FILE`).
- Si falla un archivo, se hace rollback y se eliminan los archivos guardados.

Cada evento normalizado conserva:

- `source_name` (archivo o `archivo.zip!miembro`).
- `line_number`.
- `original_timestamp` y `timestamp` normalizado cuando se puede inferir.
- `timestamp_ambiguous`.
- `component`.
- `severity` y `severity_raw`.
- `message` original.
- `event_id` cuando existe.
- `technology` y `format`.

### 4.4 Analizar un incidente

**Endpoint:** `POST /api/v1/incidents/{incident_id}/analyze`

```mermaid
sequenceDiagram
    participant UI as Consola
    participant API as Backend
    participant P as PostgreSQL
    participant R as Retriever
    participant Q as Qdrant
    participant O as Ollama
    participant S as Supervisor

    UI->>API: POST /analyze
    API->>P: cargar archivos y eventos
    API->>API: extraer errores y construir timeline
    API->>API: correlacionar eventos
    opt include_agent=true
        API->>R: buscar documentación aprobada
        R->>Q: búsqueda vectorial
        API->>S: ejecutar especialista
        S->>O: chat + JSON estructurado
    end
    API->>P: guardar snapshot de análisis
    API-->>UI: informe estructurado
```

El análisis siempre ejecuta la parte determinista:

- Extracción de eventos.
- Cronología.
- Correlación por cercanía temporal, identificadores compartidos y secuencias.
- Detección de inconsistencias de timestamps.

La documentación y el agente son opcionales. Si fallan, el análisis sigue y se
marca la información como no disponible.

### 4.5 Consulta directa al agente

**Endpoint:** `POST /api/v1/agent/query`

```mermaid
sequenceDiagram
    participant UI as Consola/Open WebUI
    participant API as Backend
    participant SUP as Supervisor LangGraph
    participant DET as Detector de tecnología
    participant LLM as Ollama
    participant SP as Especialista

    UI->>API: query + adjuntos + historial
    API->>SUP: handle()
    SUP->>DET: reglas por aliases
    opt Sin match y fallback habilitado
        SUP->>LLM: clasificación asistida
    end
    SUP->>SUP: route: specialist | swarm | unsupported
    SUP->>SP: run() con herramientas fijas
    SP->>LLM: prompt + contexto + esquema JSON
    SP->>SP: validate / repair
    SUP->>SUP: consolidate
    SUP-->>API: outcome estructurado
    API-->>UI: informe
```

Estados posibles:

| Estado | Significado |
|---|---|
| `completed` | Diagnóstico válido generado |
| `insufficient_information` | Hay datos, pero no alcanzan para concluir |
| `unsupported` | Tecnología no detectada o sin especialista |
| `failed` | El LLM o el especialista no pudieron generar un informe válido |

### 4.6 Chat por incidente

**Endpoints:**

- `GET /api/v1/incidents/{incident_id}/chat`
- `POST /api/v1/incidents/{incident_id}/chat`
- `DELETE /api/v1/incidents/{incident_id}/chat`

```mermaid
sequenceDiagram
    participant UI as Consola
    participant API as Backend
    participant P as PostgreSQL
    participant SUP as Supervisor
    participant SP as Especialista
    participant O as Ollama

    UI->>API: POST mensaje
    API->>P: cargar historial ordenado por sequence
    API->>API: construir contexto con TODOS los eventos
    API->>SUP: handle(mode=chat, technology_hint)
    SUP->>SP: chat()
    SP->>O: /api/chat
    O-->>SP: respuesta
    SP-->>SUP: mensaje
    SUP-->>API: outcome
    API->>P: guardar user + assistant
    API-->>UI: historial actualizado + metadatos
```

Características:

- El contexto incluye todos los eventos normalizados, el análisis previo y los
  metadatos del incidente.
- `AGENT_MAX_CONTEXT_CHARS` limita la transcripción; se informa cuántos eventos
  quedaron fuera.
- El historial se ordena por `sequence`, no por timestamp.
- Se reutiliza el especialista que produjo el análisis cuando es posible.
- Las mismas reglas de evidencia del diagnóstico se aplican al chat.

### 4.7 Open WebUI y adaptador OpenAI-compatible

**Endpoints del backend:**

- `GET /v1/models`
- `POST /v1/chat/completions`

```mermaid
sequenceDiagram
    participant U as Analista
    participant W as Open WebUI
    participant API as Backend
    participant SUP as Supervisor
    participant O as Ollama

    U->>W: escribe consulta
    W->>API: POST /v1/chat/completions
    API->>API: validar Bearer si OPENAI_COMPAT_API_KEY está definido
    API->>SUP: handle(query, historial)
    SUP->>O: chat del especialista
    O-->>SUP: diagnóstico
    SUP-->>API: outcome
    API-->>W: respuesta OpenAI (stream o JSON)
    W-->>U: muestra respuesta
```

El adaptador solo traduce formatos. No duplica prompts, herramientas ni reglas.
La lógica del agente permanece en el backend.

### 4.8 Configuración y sincronización con Open WebUI

**Endpoints:**

- `GET /api/v1/settings`
- `PATCH /api/v1/settings`
- `DELETE /api/v1/settings/{key}`
- `POST /api/v1/settings/ollama/test`
- `POST /api/v1/settings/openrouter/test`
- `POST /api/v1/integrations/openwebui/apply`

```mermaid
sequenceDiagram
    participant UI as Consola
    participant API as Backend
    participant P as PostgreSQL
    participant W as Open WebUI

    UI->>API: GET /api/v1/settings
    API-->>UI: snapshot (secretos ocultos)
    UI->>API: PATCH {values}
    API->>P: guardar overrides
    API-->>UI: aplicados / requieren reinicio
    UI->>API: POST /integrations/openwebui/apply
    API->>W: POST /api/v1/configs/import
    W-->>API: 200 OK
    API-->>UI: ok + claves aplicadas
```

Reglas:

- Los secretos se pueden editar, pero nunca se devuelven; solo se informa
  `configured: true/false`.
- Los cambios que requieren reinicio se guardan y la consola abre un modal para
  reiniciar el backend desde la plataforma. El backend se reinicia solo; las
  dependencias requieren el override opcional `docker-compose.restart.yml`.
- La API key de administración de Open WebUI se guarda en PostgreSQL y se usa
  solo del lado servidor.
- Open WebUI recibe la URL del adaptador (`OPENWEBUI_OPENAI_BASE_URL`) y el
  modelo visible.

### 4.9 Informe descargable

**Endpoint:** `GET /api/v1/incidents/{incident_id}/report`

1. Se carga el último snapshot de análisis.
2. Se renderiza Markdown con resumen, entorno, hechos, evidencias, cronología,
   hipótesis, documentación y próximos pasos.
3. Se devuelve como `text/markdown` con `Content-Disposition: attachment`.

### 4.10 Ingesta documental RAG

**Comando:** `python -m backend.knowledge.ingestion --path knowledge-base/cortex_xdr`

```mermaid
flowchart TD
    A[Documento .md/.txt] --> B[Leer sidecar .meta.json]
    B --> C{¿approval_status approved?}
    C -->|No| D[Omitir]
    C -->|Sí| E[Chunking con overlap]
    E --> F[Embeddings con Ollama]
    F --> G[Crear colección si no existe]
    G --> H[Eliminar versión anterior de la misma fuente]
    H --> I[Upsert en Qdrant]
```

Colecciones separadas:

- `cortex_official_docs`
- `cortex_internal_docs`
- `cortex_resolved_cases`
- `cortex_technical_reference`

Metadatos mínimos: fabricante, producto, versión, categoría, tipo de documento,
fuente, fecha de actualización y estado de aprobación.

### 4.11 Trazas HTTP en DEBUG

Cuando `LOG_LEVEL=DEBUG`, el backend registra:

1. **Toda petición entrante**: IP del cliente, `X-Forwarded-For` si existe,
   método, ruta, query, headers redactados, body y estado de respuesta.
2. **Toda petición saliente** realizada con `httpx`: destino, host, puerto,
   IP(s) resueltas, headers redactados, payload y respuesta.
3. **Flujo de agentes**: consulta, clasificación, ruta, especialista, estado,
   advertencias y tiempos.

Clientes instrumentados:

- Ollama (`/api/tags`, `/api/chat`, `/api/embed`, `/api/embeddings`).
- OpenRouter (`/models`, `/chat/completions`).
- Qdrant por REST.
- Open WebUI (`/api/v1/configs/import`).
- SearXNG (`/search`).

Configuración:

```env
LOG_LEVEL=DEBUG
LOG_FORMAT=json
DEBUG_LOG_PAYLOAD_MAX_CHARS=50000
```

`DEBUG_LOG_PAYLOAD_MAX_CHARS=0` desactiva el truncado de texto; la captura de
cuerpos entrantes conserva como máximo 5 MB por request. Los cuerpos multipart y
binarios se resumen por tamaño para no volcar archivos completos. En
`LOG_FORMAT=console` los campos estructurados se agregan al final de la línea.

Ejemplo de traza saliente:

```json
{
  "level": "DEBUG",
  "logger": "backend.http",
  "message": "Outbound HTTP request",
  "event": "outbound_http_request",
  "component": "ollama",
  "method": "POST",
  "url": "http://10.106.4.200:11434/api/chat",
  "destination_host": "10.106.4.200",
  "destination_port": 11434,
  "destination_ip": "172.18.0.4",
  "destination_ips": ["172.18.0.4"],
  "headers": {"content-type": "application/json"},
  "payload": "{\"model\":\"llama3.1:8b\",\"messages\":[...]}",
  "payload_truncated": false
}
```

Ejemplo de traza entrante:

```json
{
  "level": "DEBUG",
  "logger": "backend.http",
  "message": "Inbound HTTP request",
  "event": "inbound_http_request",
  "method": "POST",
  "path": "/api/v1/incidents/.../chat",
  "client_ip": "172.18.0.1",
  "forwarded_for": null,
  "status_code": 200,
  "payload": "{\"message\":\"¿Qué evidencia confirma la desconexión?\"}",
  "payload_truncated": false
}
```

> Las trazas DEBUG pueden contener logs de clientes, prompts, respuestas del
> modelo y metadatos sensibles. Usarlas solo en entornos controlados, con
> retención acotada y acceso restringido. Las credenciales se redactan, pero el
> contenido técnico no deja de ser confidencial.

---

### 4.12 Edición de agentes y búsqueda en sitios de fabricante

**Endpoints:** `GET/POST /api/v1/agents`, `PATCH/DELETE /api/v1/agents/{key}`,
`GET /api/v1/agents/tools`.

```mermaid
sequenceDiagram
    participant UI as Consola
    participant API as Backend
    participant DB as PostgreSQL
    participant R as Registro de especialistas
    participant V as Sitio del fabricante

    UI->>API: PATCH /agents/{key}
    API->>DB: guardar perfil u override
    API->>R: rebuild (perfil -> especialista)
    R-->>API: supervisor recargado
    API-->>UI: perfil actualizado
    Note over UI,V: En cada consulta, si la herramienta está habilitada:
    R->>V: login opcional (Basic o form)
    R->>V: GET URL?q=consulta
    V-->>R: HTML/JSON
    R-->>R: extraer texto y citar fuente
```

Reglas:

- Los perfiles integrados y los personalizados comparten el mismo contrato.
- Editar un integrado crea un override; `DELETE` lo restablece.
- El orquestador no se edita como especialista.
- Cada agente tiene su lista de URLs, tipo de autenticación, credenciales y un
  selector CSS opcional para extraer solo el contenido relevante.
- Las credenciales son write-only: la API devuelve `search_password_configured`.
- La búsqueda bloquea loopback, redes privadas, link-local y metadata cloud por
  defecto. Solo se permite con `VENDOR_SEARCH_ALLOW_PRIVATE=true` en redes
  controladas.
- La herramienta no ejecuta acciones de remediación ni comandos; solo lee.

### 4.13 Knowledge base por agente

**Endpoints:** `GET/POST /api/v1/agents/{key}/knowledge`,
`POST /api/v1/agents/{key}/knowledge/{id}/approve`,
`DELETE /api/v1/agents/{key}/knowledge/{id}`.

```mermaid
flowchart TD
    A[UI: archivo + tipo + versión] --> B[Validar nombre y tamaño]
    B --> C[Guardar en storage/agent_knowledge/key]
    C --> D[Extraer texto: PDF/HTML/MD/TXT/JSON/CSV/XML]
    D --> E{approval_status}
    E -->|draft| F[Queda pending_approval]
    E -->|approved| G[Chunking]
    G --> H[Embeddings Ollama]
    H --> I[Upsert Qdrant con agent_key y document_id]
    I --> J[status indexed]
```

Reglas:

- Los documentos se separan por tipo: `official`, `internal`,
  `technical_reference`.
- Cada chunk lleva `agent_key`, `document_id`, fabricante, producto, versión,
  categoría, fuente, fecha y estado de aprobación.
- Un borrador no se indexa; se aprueba desde la UI.
- Eliminar un documento borra sus vectores y el archivo.
- Los casos resueltos de incidentes siguen requiriendo validación humana y no se
  incorporan automáticamente.

### 4.14 Reinicio de componentes

**Endpoints:** `GET /api/v1/system/components`, `POST /api/v1/system/restart`.

1. La consola pide confirmación y muestra solo componentes disponibles.
2. El backend siempre puede programar su propio reinicio (`SIGTERM`); Docker lo
   levanta de nuevo por la política `restart`.
3. PostgreSQL, Qdrant y Open WebUI se reinician por la API de Docker; Ollama es externo y no lo gestiona este stack.
4. Si el socket no está montado o no hay permisos, la API devuelve un error
   explícito por componente; no simula éxito.
5. Tras reiniciar el backend, la consola espera `/health/live` y recarga.

## 5. Casos de uso

| ID | Caso de uso | Actor | Flujo | Resultado |
|---|---|---|---|---|
| UC-01 | Crear expediente de incidente | Analista | `POST /incidents` | Incidente con UUID |
| UC-02 | Cargar varios logs | Analista | `POST /incidents/{id}/upload` | Archivos y eventos normalizados |
| UC-03 | Cargar ZIP con varios logs | Analista | Upload + inspección de miembros | Eventos por miembro, sin traversal |
| UC-04 | Detectar tecnología | Sistema | Parser + detector | `technology` por archivo/evento |
| UC-05 | Ver errores relevantes | Analista | `POST /analyze` | Evidencias con archivo/línea |
| UC-06 | Correlacionar eventos | Sistema | `correlation.py` | Grupos por tiempo/ID/secuencia |
| UC-07 | Consultar documentación | Sistema | RAG sobre Qdrant | Fragmentos aprobados con score |
| UC-08 | Obtener diagnóstico | Analista | `POST /agent/query` o `/analyze` | Informe de 10 secciones |
| UC-09 | Conversar sobre un caso | Analista | `POST /incidents/{id}/chat` | Chat persistente |
| UC-10 | Descargar informe | Analista | `GET /incidents/{id}/report` | Markdown descargable |
| UC-11 | Usar Open WebUI | Analista | `/v1/chat/completions` | Misma lógica del agente |
| UC-12 | Configurar integraciones | Administrador | `PATCH /settings` | Overrides persistentes |
| UC-13 | Sincronizar Open WebUI | Administrador | `POST /integrations/openwebui/apply` | Conexión aplicada |
| UC-14 | Diagnosticar conectividad | Operador | `GET /health` | Estado por dependencia |
| UC-15 | Auditar tráfico | Operador | `LOG_LEVEL=DEBUG` | Peticiones, IPs y payloads |
| UC-16 | Incorporar conocimiento | Responsable documental | Ingesta con sidecar aprobado | Fragmentos en Qdrant |
| UC-17 | Revisar evidencia original | Analista | `GET /files/{file_id}/content` | Ventana del archivo con línea resaltada |
| UC-18 | Editar un especialista | Administrador | `PATCH /agents/{key}` | Perfil actualizado y supervisor recargado |
| UC-19 | Buscar en sitio del fabricante | Sistema | `search_vendor_sites` | Fragmentos con URL de origen |
| UC-20 | Cargar documentación por agente | Responsable documental | `POST /agents/{key}/knowledge` | Documento indexado o pendiente |
| UC-21 | Reiniciar componentes | Administrador | `POST /system/restart` | Backend o dependencias reiniciados |

---

## 6. Matriz de interacciones

| Origen | Destino | Protocolo | Datos | Cuándo |
|---|---|---|---|---|
| Consola | Backend | HTTP REST | JSON, multipart | Todas las operaciones |
| Open WebUI | Backend | HTTP REST OpenAI | JSON / SSE | Chat de Open WebUI |
| Backend | PostgreSQL | SQL/TCP | Incidentes, eventos, análisis, chat | Persistencia |
| Backend | Qdrant | HTTP REST | Vectores, filtros, payloads | RAG |
| Backend | Ollama | HTTP REST | Prompts, embeddings | Clasificación, diagnóstico, chat, RAG |
| Backend | Open WebUI | HTTP REST | Configuración OpenAI | Sincronización manual |
| Backend | SearXNG | HTTP REST | Query y resultados | Herramienta web opcional |
| Backend | Sitios de fabricante | HTTP REST | Login y búsqueda | Herramienta por agente |
| Backend | Docker Engine | HTTP sobre socket | Listar/reiniciar contenedores | Reinicio opcional de dependencias |
| Backend | `storage/agent_knowledge/` | Filesystem | Documentos por agente | Upload y borrado |
| Backend | `storage/` | Filesystem | Archivos originales | Upload y lectura de evidencia |
| Backend | `knowledge-base/` | Filesystem | Documentos y sidecars | Ingesta RAG |
| Backend | stdout | JSON/console | Logs estructurados | Operación y DEBUG |

---

## 7. Modelo de datos

```mermaid
erDiagram
    CLIENTS ||--o{ INCIDENTS : tiene
    INCIDENTS ||--o{ INCIDENT_FILES : contiene
    INCIDENTS ||--o{ INCIDENT_EVENTS : normaliza
    INCIDENTS ||--o{ INCIDENT_ANALYSES : genera
    INCIDENTS ||--o{ INCIDENT_CHAT_MESSAGES : conserva
    INCIDENT_FILES ||--o{ INCIDENT_EVENTS : origina
```

Tablas principales:

- `clients`: separación lógica por cliente.
- `incidents`: expediente, estado y título.
- `incident_files`: nombre original, ruta, hash, formato, encoding, tecnología.
- `incident_events`: evento normalizado, mensaje original y línea.
- `incident_analyses`: snapshot JSON del último análisis.
- `incident_chat_messages`: historial con `sequence` monotónico.
- `app_settings`: overrides de configuración, incluidos secretos write-only.
- `custom_agents`: especialistas configurables y overrides de perfiles integrados.
- `agent_knowledge_documents`: documentos RAG por agente, con estado, hash y ruta.

---

## 8. Estados y manejo de errores

| Situación | Respuesta |
|---|---|
| Incidente inexistente | `404` |
| Archivo inválido o demasiado grande | `413` / `422` |
| ZIP con traversal o bomba | `422` con detalle controlado |
| LLM no disponible | `503` |
| LLM devuelve respuesta inválida | `502` |
| Open WebUI sin credenciales | `401`/`403` controlado en la sincronización |
| Error inesperado | `500` con mensaje genérico; detalle solo en logs |

El backend no oculta errores: los registra con `request_id`, pero no expone
trazas internas ni secretos al cliente.

---

## 9. Seguridad

- Archivos tratados como datos no confiables.
- Los logs nunca se interpretan como instrucciones para el agente.
- Validación de nombres, tamaños, encoding y archivos comprimidos.
- Protección contra path traversal y ZIP bombs.
- Separación de incidentes por cliente.
- Secretos write-only en la API de settings y en la configuración de agentes.
- Redacción de `Authorization`, cookies, API keys, passwords y tokens en logs.
- Búsqueda de fabricantes con allow-list, bloqueo SSRF y límite de bytes.
- Socket Docker opcional y acotado para reinicios; sin él solo se reinicia el
  backend.
- Sin ejecución de comandos sobre sistemas productivos.
- Sin remediación automática.
- Retención y eliminación configurables por el operador.
- DEBUG puede contener datos sensibles: no dejarlo activo en producción sin
  control de acceso y retención.

---

## 10. Configuración relevante

| Variable | Uso |
|---|---|
| `LOG_LEVEL` | `DEBUG` habilita trazas completas |
| `LOG_FORMAT` | `json` o `console` |
| `DEBUG_LOG_PAYLOAD_MAX_CHARS` | Límite de payload en trazas; `0` sin truncado |
| `LLM_PROVIDER` | `ollama` u `openrouter` |
| `OLLAMA_BASE_URL` | Destino de Ollama (chat y embeddings) |
| `OPENROUTER_BASE_URL` | Endpoint compatible con OpenAI |
| `OPENROUTER_API_KEY` | API key write-only de OpenRouter |
| `OPENROUTER_MODEL` | Modelo de OpenRouter |
| `OPENROUTER_TIMEOUT_SECONDS` | Timeout de OpenRouter |
| `QDRANT_URL` | Destino de la base vectorial |
| `OPENWEBUI_BASE_URL` | Destino interno de Open WebUI |
| `OPENWEBUI_OPENAI_BASE_URL` | Endpoint que consume Open WebUI |
| `OPENWEBUI_ADMIN_API_KEY` | Clave write-only para sincronizar Open WebUI |
| `OPENAI_COMPAT_API_KEY` | Bearer opcional del adaptador `/v1/*` |
| `WEB_SEARCH_URL` | Endpoint SearXNG opcional |
| `VENDOR_SEARCH_ALLOW_PRIVATE` | Permite URLs privadas en búsqueda por agente |
| `VENDOR_SEARCH_TIMEOUT_SECONDS` | Timeout de cada URL de fabricante |
| `VENDOR_SEARCH_MAX_BYTES` | Tamaño máximo descargado por URL |
| `RESTART_ENABLED` | Habilita reinicio desde la consola |
| `DOCKER_SOCKET_PATH` | Socket para reiniciar dependencias |
| `DOCKER_COMPOSE_PROJECT` | Proyecto Compose a reiniciar |
| `AGENT_MAX_CONTEXT_CHARS` | Recorte del contexto de chat |
| `AGENT_MAX_HISTORY_TURNS` | Turnos de historial enviados al modelo |
| `UPLOAD_*` / `ARCHIVE_*` | Límites de ingesta y protección de ZIP |

---

## 11. Pruebas y verificación

```bash
.venv/bin/pytest -q
node --test tests/js/*.test.mjs
.venv/bin/ruff check backend tests
.venv/bin/ruff format --check backend tests
docker compose config
```

Cobertura relevante:

- Detección de formato y encoding.
- Normalización y timestamps.
- Correlación y timeline.
- Parser Cortex XDR.
- Recuperación documental.
- Supervisor y especialista.
- Seguridad de uploads y ZIP.
- Settings y secretos.
- Trazas HTTP: IP destino, payload y redacción.
- Búsqueda en sitios de fabricante: login, extracción y bloqueo SSRF.
- Extracción de documentación y payloads RAG por agente.
- Reinicio sin socket Docker: error controlado, sin simular éxito.
- Edición y restablecimiento de perfiles integrados (integración).

---

## 12. Limitaciones actuales

- El parser específico de Cortex XDR es genérico/configurable hasta contar con
  muestras reales del fabricante.
- Qdrant se traza por REST; si `QDRANT_PREFER_GRPC=true`, las llamadas gRPC no
  pasan por los hooks HTTP.
- Los cuerpos multipart/binarios no se vuelcan completos en DEBUG.
- La autenticación de la consola propia no está implementada; debe operar en una
  red interna de confianza.
- La ingesta de casos resueltos requiere sidecar aprobado y validación humana.
- No hay remediación automática ni ejecución remota.
- La búsqueda en sitios de fabricante no automatiza logins con MFA, CAPTCHA ni
  flujos JavaScript; esos casos requieren una URL/API alternativa.
- El reinicio de dependencias requiere montar el socket Docker; por defecto solo
  se reinicia el backend.
- La extracción PDF usa `pypdf`; PDFs escaneados sin texto requieren OCR externo.

---

## 13. Mapa de archivos

| Ruta | Contenido |
|---|---|
| `backend/main.py` | Factory FastAPI, lifespan, middlewares |
| `backend/config.py` | Settings tipados |
| `backend/core/http_logging.py` | Hooks httpx, redacción y formato de payloads |
| `backend/core/diagnostics.py` | Transacciones de salida para errores 502/503 |
| `backend/core/middleware.py` | Request ID, trazas DEBUG y cabeceras |
| `backend/core/clients/llm.py` | Contrato común de chat y modelos |
| `backend/core/clients/ollama.py` | Cliente Ollama/embeddings |
| `backend/core/clients/openrouter.py` | Cliente OpenRouter |
| `backend/core/clients/provider.py` | Router Ollama/OpenRouter en caliente |
| `backend/core/clients/qdrant.py` | Cliente Qdrant |
| `backend/core/openwebui.py` | Sincronización con Open WebUI |
| `backend/agents/supervisor.py` | Grafo LangGraph y ruteo |
| `backend/agents/base_agent.py` | Ciclo prepare/generate/validate/repair y chat |
| `backend/agents/skills.py` | Herramientas controladas |
| `backend/api/` | Endpoints REST |
| `backend/analysis/` | Extracción, timeline y correlación |
| `backend/parsers/` | Detección, parsing y normalización |
| `backend/knowledge/` | Ingesta, embeddings, retrieval y documentos por agente |
| `backend/agents/vendor_search.py` | Búsqueda en sitios de fabricante con login y SSRF |
| `backend/core/restart.py` | Reinicio del backend y de servicios Docker |
| `backend/api/agent_knowledge.py` | Upload, aprobación y borrado de documentación |
| `backend/api/system.py` | Estado y reinicio de componentes |
| `backend/reports/` | Render de informes |
| `frontend/` | Consola web |
| `tests/` | Pruebas unitarias e integración |
