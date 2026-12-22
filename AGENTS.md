# AGENTS.md

Repository memory for the Technical Support AI Agent (local, offline-first
cybersecurity support platform).

## Status

- Phase 1 (scaffolding) is complete: FastAPI app, settings, PostgreSQL +
  Alembic, Qdrant/Ollama clients, health endpoints, Docker stack, tests.
- Phase 2 (agents) is complete: LangGraph supervisor, Cortex XDR specialist,
  structured diagnostics, `POST /api/v1/agent/query`, anti-hallucination filters.
- The web console is complete: static SPA at `/ui` (`frontend/`), no build step,
  no CDN, no authentication (internal network only). Views: Consulta, Historial,
  Sistema and Configuración.
- Runtime configuration is complete: `backend/core/settings_registry.py` is the
  catalog, overrides persist in PostgreSQL (`app_settings`, migration `0002`) and
  are served by `GET/PATCH /api/v1/settings` + `DELETE /api/v1/settings/{key}`.
  `POST /api/v1/settings/ollama/test` probes `/api/tags` without persisting; the
  settings UI uses it to offer a model picker that writes `OLLAMA_CHAT_MODEL`.
  `POST /api/v1/settings/openrouter/test` probes `/models` with a typed or stored
  API key and checks the selected model. Secrets are never serialized; only
  `configured` is exposed.
- Chat provider is selectable at runtime: `LLM_PROVIDER=ollama` (default) or
  `openrouter`. `backend/core/clients/provider.py::LLMRouter` gives agents one
  stable client and rotates the OpenRouter client when its URL/key/timeout
  changes. `settings.llm_model` resolves the active model; Ollama remains the
  embeddings provider for RAG.
- Phase 3 (ingestion) is complete: `backend/parsers/` detects format/encoding/
  technology, parses LOG/TXT/CSV/JSON/JSONL/XML/ZIP, normalizes severity and
  timestamps, and stores `incident_events` (migration `0003`).
- Phase 4 (analysis) is complete: `backend/analysis/` extracts events, builds
  the timeline, correlates by shared `event_id`, component+window and error
  sequences, and flags timestamp inconsistencies. Correlation never claims
  causality.
- Phase 5 (RAG) is complete: `backend/knowledge/` embeds with Ollama, indexes
  approved documents into four Qdrant collections and retrieves with
  product/version/approval filters. Ingestion is CLI-only and requires a
  `.meta.json` sidecar.
- Phase 6 is complete: `POST /incidents/{id}/analyze`, Markdown reports, a
  bundled Open WebUI service, an OpenAI-compatible adapter, persistent incident
  chat, clickable evidence with a source-line modal and an agent editor.
- Multi-agent extension: `backend/agents/supervisor.py` routes `auto` queries to
  a swarm when several implemented specialists match, runs them concurrently and
  consolidates reports. `strategy` accepts `auto`, `single` or `swarm`.
- Built-in specialists live in `backend/agents/specialists/profiles.py`:
  Cortex XDR plus Windows, Linux and vendor-neutral cybersecurity.
- `backend/agents/skills.py` is the controlled tool catalog:
  `get_incident_context`, `search_documentation` (approved RAG collections),
  optional `search_web` (SearXNG) and `search_vendor_sites` (per-agent URLs with
  optional HTTP Basic/form login). Tools are declared per profile and run by
  `collect_context`; the model never selects tools.
- Agent profiles are editable data, including built-in profiles. `PATCH
  /api/v1/agents/{key}` creates an override row in `custom_agents`; `DELETE`
  removes a custom agent or resets a built-in one. `backend/agents/registry.py`
  merges overrides and rebuilds the supervisor at runtime.
- Per-agent RAG documents live in `agent_knowledge_documents` (migration `0007`)
  and `storage/agent_knowledge/{agent_key}/`. The vendor-search CSS selector is
  added by migration `0008`. Approved uploads are chunked,
  embedded and upserted into `cortex_official_docs` / `cortex_internal_docs` /
  `cortex_technical_reference` with `agent_key` and `document_id` payload
  filters. Drafts require explicit approval.
- `custom_agents.tools` persists the selected tools (migration `0005`); chat
  messages use a monotonic `sequence` (migration `0006`) so turns stay ordered
  even when two inserts share the same timestamp.
- Open WebUI settings are editable in the console (`tools` and `openwebui`
  groups). `GET /api/v1/integrations/openwebui` exposes the effective config and
  `POST .../apply` pushes the OpenAI-compatible connection through Open WebUI's
  admin API. URLs, model, adapter key and admin key are editable from the
  settings UI; secrets are write-only and never serialized.
  Hardening (secret redaction, retention, access control/authentication) remains
  phase 8.
- The console can restart the backend from a confirmation modal. The backend
  always restarts itself; restarting PostgreSQL/Qdrant/Open WebUI needs the
  optional `docker-compose.restart.yml` override with the Docker socket. Ollama
  is external and is not restarted by this stack.
- `docker compose up -d --build` starts the stack with no `.env`: PostgreSQL,
  Qdrant, the backend and Open WebUI. Ollama is an external service configured
  through `OLLAMA_BASE_URL`. Every setting has a default in `docker-compose.yml`
  and is mirrored in `.env.example`.
- The console has an **Incidentes** view: create incident, multi-file/ZIP
  upload, deterministic analysis, optional Cortex XDR specialist, Markdown
  report download, persistent chat and clickable evidence that opens the
  original file at the cited line. Its controller lives in
  `frontend/incidents.mjs`; `app.js` injects the shared helpers and `els` map.
- The console has an **Agentes** view (`frontend/agents.mjs`): a 3-step create
  wizard for config-driven specialist profiles and an inline editor for existing
  ones, including built-ins. It never executes generated code; the backend
  persists `custom_agents` and rebuilds the supervisor in place. The editor also
  manages vendor-site URLs/login/selector and uploads per-agent RAG
  documentation.
- Incident chat uses `backend/analysis/chat_context.py` to summarize all
  normalized events deterministically and include a bounded transcript. The
  transcript limit is explicit in the response metadata; the summary always
  covers the whole incident.
- `POST /v1/chat/completions` is a thin OpenAI-compatible adapter for Open
  WebUI. Agent logic stays in the supervisor/specialists. Compose points Open
  WebUI at `http://backend:8000/v1`; the backend healthcheck gates its start.
- First specialist is Palo Alto Networks Cortex XDR. Its parser is the
  configurable generic parser until real samples arrive. Never invent log
  formats, event IDs or vendor documentation.

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -m "not integration"     # unit tests, no services
.venv/bin/python -m pytest                         # all tests with services
TEST_DATABASE_URL=... TEST_QDRANT_URL=... .venv/bin/python -m pytest -m integration
.venv/bin/ruff check backend tests && .venv/bin/ruff format --check backend tests
docker compose exec backend python -m backend.knowledge.ingestion --dry-run
.venv/bin/python -m backend.parsers.inspect /ruta/muestras/
node --check frontend/app.js && node --check frontend/incidents.mjs && node --check frontend/agents.mjs && node --check frontend/lib/format.mjs
node --test tests/js/*.test.mjs                      # 9 frontend helper tests
docker compose up -d --build                        # no .env required
docker compose --env-file /dev/null config           # validate defaults without .env
docker compose exec backend alembic upgrade head
```

## Conventions

- Python 3.13, async SQLAlchemy 2.0 with psycopg 3, pydantic-settings v2.
- All configuration goes through `backend/config.py`; never hardcode hosts,
  ports, models or limits.
- API routes live in `backend/api/`; response models in `backend/schemas/`.
- Shared infrastructure (db, health, logging, clients) in `backend/core/`.
- `LOG_LEVEL=DEBUG` enables HTTP tracing through
  `backend/core/http_logging.py`: inbound requests (client IP/body) and outbound
  Ollama/OpenRouter/Qdrant/Open WebUI/SearXNG calls (destination IPs/body).
  Payloads are redacted and capped by `DEBUG_LOG_PAYLOAD_MAX_CHARS`. Full flows
  are documented in `docs/FLUJOS_Y_ARQUITECTURA.md`.
- Tests must exercise real code paths. External HTTP dependencies are simulated
  with local `http.server` fixtures (`FakeOllamaServer`, `FakeOpenRouterServer` in
  `tests/support.py`), not mocks of our own modules.
- Agent graphs use explicit TypedDict state and deterministic edges. The model
  never chooses nodes or tools; tools are called by `collect_context`.
- New tools must be registered in `TOOL_DEFINITIONS` and `build_tool_registry`;
  custom profiles validate names against that catalog. Documentation search must
  use approved RAG collections, never raw log lines.
- Specialist output is validated with Pydantic and then sanitized
  (`backend/agents/validation.py`): unverifiable evidence and documentation are
  dropped before responding.
- Never leak model/validation errors to clients: the API returns generic
  messages, details go to the log.
- Frontend is plain ES modules with no dependencies and no build step. Render
  data with `textContent` only; never build HTML from model or user input.
- The CSP is strict (`default-src 'self'`, no inline scripts/styles), so keep
  styles in `styles.css` and avoid inline `style=` attributes.
- `frontend/app.js` must only reference element ids that exist in `index.html`;
  `tests/test_ui.py` enforces it by parsing `$("...")` calls.
- Per-agent knowledge upload accepts `.md`, `.txt`, `.html`, `.htm`, `.json`,
  `.csv`, `.xml` and `.pdf`. PDF text extraction uses `pypdf`; scanned PDFs need
  external OCR. Uploads reuse `backend/core/files.py` validation and size limits.
- Vendor search must keep the SSRF guard (`VENDOR_SEARCH_ALLOW_PRIVATE=false` by
  default), cap response bytes and never log credentials. Login credentials are
  write-only; the API only returns `search_password_configured`. The optional
  `search_result_selector` is a CSS selector applied with BeautifulSoup; invalid
  selectors fall back to full-page text extraction.
- Agent editor changes are hot; only settings flagged `requires_restart` open the
  restart modal. Docker restarts report per-component errors instead of hiding
  missing socket permissions.
- Analysis evidence, timeline entries and correlation events expose `file_id`.
  Keep it: the UI uses it to open the exact uploaded file (including ZIP
  members) at the cited line.
- FastAPI 204 endpoints must declare `response_class=Response` and return
  `Response(status_code=204)`; otherwise FastAPI rejects the route at import.
- Spanish for user-facing docs (README, knowledge-base); English for code,
  docstrings and commits.

## Gotchas

- `Settings` requires `DATABASE_URL` or `POSTGRES_PASSWORD`; fail-fast by design.
- Compose mounts storage as the named volume `backend_storage` because the
  container runs as UID 1000 and host bind mounts break permissions.
  `./knowledge-base` is mounted read-only on purpose.
- Ollama is external; Open WebUI is part of the stack. The backend and Open
  WebUI use `OLLAMA_BASE_URL` (default `http://10.106.4.200:11434`). OpenRouter
  is an optional chat provider; it never replaces Ollama for embeddings.
- The stack never downloads models. The external Ollama must already expose
  `nomic-embed-text`; with `LLM_PROVIDER=ollama` it must also expose
  `gpt-oss:120b-cloud`.
- Agent/LLM 502/503 responses carry `detail.transactions` (module, operation,
  destination host/port/IPs, HTTP status and a redacted response excerpt).
  `backend/core/diagnostics.py` collects them per request; do not log raw
  credentials or full vendor bodies.
- `/health` returns 200 with `degraded` when only the selected LLM provider is
  down; 503 only when PostgreSQL or Qdrant is unavailable. The probe component is
  named `ollama` or `openrouter` according to `LLM_PROVIDER`. `/health/live` never
  touches dependencies.
- Health probe errors are caught and sanitized on purpose: the endpoint must not
  fail and must not leak credentials.
- LangGraph is pinned to 1.3.2 (langchain-core 1.9.4). State keys must be listed
  in the TypedDict: LangGraph ignores undeclared channels.
- The Ollama `format` field receives the Pydantic JSON schema of
  `DiagnosticReport`. Requires Ollama >= 0.5 for structured outputs. OpenRouter
  receives `response_format={"type":"json_object"}` and the schema appended to
  the system prompt; model support for JSON mode still varies.
- Agent tests assert on structure and grounding, never on prose quality.
- `.btn { display: inline-flex }` overrides the `hidden` attribute, so
  `[hidden] { display: none !important }` is declared in `styles.css`. Keep it.
- To exercise the console end to end without a real model, run a throwaway
  HTTP stub on host port 11434 implementing `GET /api/tags` and `POST /api/chat`
  (returns `message.content` with a JSON report). The container reaches it via
  `host.docker.internal`.
- `SERVE_UI=false` disables the console; `/` then returns 404.
- Configuration tests run with `SETTINGS_OVERRIDES_ENABLED=false` so no test
  touches PostgreSQL at startup. Use `InMemorySettingsStore` for service tests;
  `DatabaseSettingsStore` is covered by the integration suite.
- A new tunable must be declared in `Settings` *and* in `settings_registry.py`.
  The registry drives validation, env/default resolution and the config UI.
- Restart-only settings are persisted but not applied to the running process;
  `SettingsService.update` reports them in `requires_restart`.
- The old `bundled-ai` profile is gone. There is no bundled Ollama service or
  model puller; both were removed from `docker-compose.yml`.
- `POSTGRES_HOST`/`POSTGRES_PORT` are fixed to `postgres:5432` in compose;
  `.env` values for them only matter for local (non-Docker) runs. `API_PORT` in
  `.env` is the host port; the container always listens on 8000.
- Compose ships local defaults for `POSTGRES_PASSWORD` and `WEBUI_SECRET_KEY`.
  Changing the password over an existing `postgres_data` volume breaks auth;
  reuse the original value or recreate the volume.
- Open WebUI defaults to `ghcr.io/open-webui/open-webui:slim` (~222 MB
  compressed) instead of `:main` (~1.5 GB). The slim image has no bundled
  embedding models; keep `RAG_EMBEDDING_ENGINE=ollama`.
- Open WebUI runs with `WEBUI_AUTH=false`, Ollama embeddings and Hugging Face
  offline flags. Do not switch it back to the default sentence-transformers
  engine: it downloads models from the Internet on first start. Its OpenAI
  connection is preconfigured through `OPENAI_API_BASE_URL`; if the UI version
  ignores that variable, add the connection manually in Admin → Connections.
- `OLLAMA_BASE_URL`, `QDRANT_URL`, `QDRANT_TIMEOUT_SECONDS` and
  `QDRANT_PREFER_GRPC` are editable in the console but require a backend
  restart; overrides are persisted in PostgreSQL and applied on startup.
  `POSTGRES_*`, ports and storage remain environment-only.
- `pypdf` is pinned in `requirements.txt` for per-agent PDF knowledge uploads.
- Built-in agent overrides use the same `custom_agents` table. Do not add
  per-product columns for search/login: they are already generic fields. Keep
  the orchestrator non-editable.
- The Docker socket is mounted only by `docker-compose.restart.yml`; without it
  `/api/v1/system/restart` still restarts the backend but reports dependencies
  as unavailable.
- `tests/test_docker_compose.py` enforces that compose lists every service,
  declares every `Settings` field, has no `${VAR:?}` required values and that
  `.env.example` documents every interpolated variable. Update both files
  together.
- Default Ollama chat model is `gpt-oss:120b-cloud`; embeddings always use
  `nomic-embed-text`. Both must exist in the external Ollama instance. OpenRouter
  defaults are empty until configured.
- Uploads need `python-multipart` (pinned in `requirements.txt`); FastAPI raises
  at import time if it is missing.
- `backend/core/files.py` is the only place that validates names, sizes and
  archives. Keep the parser service free of filesystem writes so it stays
  testable with bytes.
- Parser contract: `ParsedEvent.message` always holds the original line/record.
  `event_id` and `component` stay `None` when not present; never synthesize them.
  Naive or day/month-ambiguous timestamps are stored as UTC with
  `timestamp_ambiguous=True`.
- Format detection is content-first; extension is only a hint for `.zip`.
  Invalid JSON/XML falls back to the line parser and reports format `log`.
- Event cap is 200k per file (`MAX_EVENTS_PER_FILE`); excess events are counted
  in `skipped_lines` and `truncated=True`.
- ZIP validation rejects absolute/`..` paths, symlinks, encrypted entries,
  nested ZIPs, duplicates, empty members, too many entries and ratio/size bombs.
  `archive_max_*` settings drive the limits.
- Retrieval checks that at least one collection exists before embedding; with no
  Ollama or no collections it returns `[]` and analysis records a warning.
  Analysis never fails because RAG or the specialist is unavailable.
- Qdrant collections are created by ingestion (vector size from the embedding
  model). Changing `OLLAMA_EMBEDDING_MODEL` requires reindexing; retrieval does
  not detect dimension changes.
- Integration tests need the published Postgres/Qdrant ports. Build the URL from
  the resolved settings and replace `localhost` with the reachable host IP;
  never echo the password.
- `tests/support.py::FakeOllamaServer` also serves `/api/embed` with a
  deterministic bag-of-words vector, which is what makes RAG integration tests
  meaningful without a real model.
- Report content is generated only from the stored analysis payload; do not add
  procedures or causes that are not in the evidence or the specialist report.
- Chat context is deterministic: stats and file summaries cover every event;
  only the transcript is bounded by `AGENT_MAX_CONTEXT_CHARS`. Never claim the
  LLM saw events that were truncated.
- The latest analysis stores `diagnosis.specialist`; incident chat reuses it
  when that specialist still exists, so the conversation stays with the agent
  that produced the diagnosis. Falls back to the detected log technology.
- Custom agent profiles are loaded at startup and rebuilt after create/delete.
  A DB failure during startup is tolerated (the API still starts); migrations
  must run before the feature is usable.
- When several technologies match, the supervisor prefers a candidate with an
  implemented specialist over a static but unimplemented one.
- `GET /incidents/{id}/files/{file_id}/content` reads a window around a line and
  supports ZIP members through `read_archive_member()`. It validates that the
  `source` belongs to the incident before reading.
- `OPENAI_COMPAT_API_KEY` is optional; when set, `/v1/*` requires a Bearer token.
  It is a `SecretStr` and must never be serialized.
- `python -m backend.parsers.inspect` is the only sanctioned way to inspect
  real samples; it reports what the parser found and does not invent vendor
  formats or event IDs.
