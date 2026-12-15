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
  Secrets are never serialized; only `configured` is exposed.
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
- Phase 6 is partially complete: `POST /incidents/{id}/analyze`, Markdown
  reports and a bundled Open WebUI service exist. Wiring Open WebUI to the agent
  API, secret redaction, retention and access control are still pending.
- `docker compose up -d --build` starts the complete stack with no `.env`:
  PostgreSQL, Qdrant, Ollama, the one-shot model puller, the backend and
  Open WebUI. Every setting has a default in `docker-compose.yml` and is
  mirrored in `.env.example`.
- The console has an **Incidentes** view: create incident, multi-file/ZIP
  upload, deterministic analysis, optional Cortex XDR specialist, and Markdown
  report download. Its controller lives in `frontend/incidents.mjs`; `app.js`
  injects the shared helpers and `els` map.
- First specialist is Palo Alto Networks Cortex XDR. Its parser is the
  configurable generic parser until real samples arrive. Never invent log
  formats, event IDs or vendor documentation.

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -m "not integration"     # 166 tests, no services
TEST_DATABASE_URL=... TEST_QDRANT_URL=... .venv/bin/python -m pytest -m integration
.venv/bin/ruff check backend tests && .venv/bin/ruff format --check backend tests
docker compose exec backend python -m backend.knowledge.ingestion --dry-run
node --check frontend/app.js && node --check frontend/incidents.mjs && node --check frontend/lib/format.mjs
node --test tests/js/format.test.mjs                 # 9 frontend helper tests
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
- Tests must exercise real code paths. External HTTP dependencies are simulated
  with a local `http.server` fixture (`FakeOllamaServer` in `tests/support.py`),
  not mocks of our own modules.
- Agent graphs use explicit TypedDict state and deterministic edges. The model
  never chooses nodes or tools; tools are called by `collect_context`.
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
- Spanish for user-facing docs (README, knowledge-base); English for code,
  docstrings and commits.

## Gotchas

- `Settings` requires `DATABASE_URL` or `POSTGRES_PASSWORD`; fail-fast by design.
- Compose mounts storage as the named volume `backend_storage` because the
  container runs as UID 1000 and host bind mounts break permissions.
  `./knowledge-base` is mounted read-only on purpose.
- Ollama and Open WebUI are part of the default stack. `OLLAMA_BASE_URL` still
  allows pointing the backend at an external Ollama; the bundled service keeps
  running unless stopped explicitly.
- The backend must not depend on `ollama-models`: model downloads take minutes
  and the API must be reachable meanwhile. Open WebUI also starts before the
  models finish; it retries through Ollama.
- `/health` returns 200 with `degraded` when only Ollama is down; 503 only when
  PostgreSQL or Qdrant is unavailable. `/health/live` never touches dependencies.
- Health probe errors are caught and sanitized on purpose: the endpoint must not
  fail and must not leak credentials.
- LangGraph is pinned to 1.3.2 (langchain-core 1.9.4). State keys must be listed
  in the TypedDict: LangGraph ignores undeclared channels.
- The Ollama `format` field receives the Pydantic JSON schema of
  `DiagnosticReport`. Requires Ollama >= 0.5 for structured outputs.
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
- The old `bundled-ai` profile is gone; Ollama is always part of the stack.
  Its host port defaults to `11435` to avoid clashing with a host Ollama on
  `11434`; inside the network it is always `http://ollama:11434`.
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
  engine: it downloads models from the Internet on first start.
- `OLLAMA_BASE_URL`, `QDRANT_URL`, `QDRANT_TIMEOUT_SECONDS` and
  `QDRANT_PREFER_GRPC` are editable in the console but require a backend
  restart; overrides are persisted in PostgreSQL and applied on startup.
  `POSTGRES_*`, ports and storage remain environment-only.
- `tests/test_docker_compose.py` enforces that compose lists every service,
  declares every `Settings` field, has no `${VAR:?}` required values and that
  `.env.example` documents every interpolated variable. Update both files
  together.
- The model puller retries `OLLAMA_PULL_RETRIES` times (default 3) and exits
  non-zero on failure without blocking the API. `docker compose run --rm
  ollama-models` re-runs it.
- Default chat model is `llama3.1:8b` (~4.7 GB). For a lighter first run,
  `OLLAMA_CHAT_MODEL=llama3.2:3b` (~2 GB) trades some diagnostic quality for
  download size.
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
