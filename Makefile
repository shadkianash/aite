.DEFAULT_GOAL := help

.PHONY: help up down logs ps test test-integration lint fmt migrate revision

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "%-18s %s\n", $$1, $$2}'

up: ## Build and start the stack
	docker compose up -d --build

down: ## Stop the stack
	docker compose down

logs: ## Follow backend logs
	docker compose logs -f backend

ps: ## Show service status
	docker compose ps

test: ## Run unit tests (no external services required)
	.venv/bin/python -m pytest -m "not integration"

test-integration: ## Run integration tests (needs TEST_DATABASE_URL and TEST_QDRANT_URL)
	.venv/bin/python -m pytest -m integration

lint: ## Lint with ruff
	.venv/bin/ruff check backend tests

fmt: ## Format with ruff
	.venv/bin/ruff format backend tests

migrate: ## Apply pending migrations in the running container
	docker compose exec backend alembic upgrade head

revision: ## Create a migration: make revision m="message"
	docker compose exec backend alembic revision --autogenerate -m "$(m)"
