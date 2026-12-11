# AGENTS.md

Repository memory for the Technical Support AI Agent (local, offline-first
cybersecurity support platform).

## Status

- Phase 1 (scaffolding) is complete: FastAPI app, settings, PostgreSQL +
  Alembic, Qdrant/Ollama clients, health endpoints, Docker stack, tests.
- Phases 2-6 (agents, parsers, analysis, RAG, reports) are not implemented.
  Package directories exist but contain only docstrings. Do not add fake
  functionality there.
- First specialist will be Palo Alto Networks Cortex XDR. Never invent log
  formats, event IDs or vendor documentation.

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -m "not integration"     # 32 tests, no services
TEST_DATABASE_URL=... TEST_QDRANT_URL=... .venv/bin/python -m pytest -m integration
.venv/bin/ruff check backend tests && .venv/bin/ruff format --check backend tests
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
  with a local `http.server` fixture, not mocks of our own modules.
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
