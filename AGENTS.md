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
  Secrets are never serialized; only `configured` is exposed.
- Phases 3-6 (parsers, analysis, RAG, reports) are not implemented. Package
  directories exist but contain only docstrings. Do not add fake functionality
  there.
- First specialist is Palo Alto Networks Cortex XDR. Never invent log formats,
  event IDs or vendor documentation.

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -m "not integration"     # 100 tests, no services
TEST_DATABASE_URL=... TEST_QDRANT_URL=... .venv/bin/python -m pytest -m integration
.venv/bin/ruff check backend tests && .venv/bin/ruff format --check backend tests
node --check frontend/app.js && node --check frontend/lib/format.mjs
node --test tests/js/format.test.mjs                 # 8 frontend helper tests
docker compose up -d --build                        # needs .env (cp .env.example .env)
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
- Ollama and Open WebUI are external services; never add them to compose.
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
- The `bundled-ai` Compose profile is opt-in and off by default; the standard
  deployment still expects an external Ollama on `host.docker.internal`.
