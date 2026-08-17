.PHONY: install temporal worker api gateway frontend test lint fmt check

install:
	cd backend && uv sync
	cd frontend && pnpm install
	cd mcp-servers && pnpm install

temporal:
	temporal server start-dev

worker:
	cd backend && uv run python -m app.temporal.worker

api:
	cd backend && uv run uvicorn app.main:app --reload --port 8000

gateway:
	cd backend && uv run uvicorn app.gateway.main:app --reload --port 8100

frontend:
	cd frontend && pnpm run dev

test:
	cd backend && uv run pytest

test-int:
	cd backend && uv run pytest -m integration

test-all:
	cd backend && uv run pytest -m ""

test-db:
	createdb -h localhost -U durable durable_agents_test 2>/dev/null || true

migrate:
	cd backend && uv run alembic upgrade head

revision:
	cd backend && uv run alembic revision --autogenerate -m "$(m)"

lint:
	cd backend && uv run ruff check . && uv run mypy app
	cd frontend && npx tsc --noEmit

fmt:
	cd backend && uv run ruff format . && uv run ruff check --fix .

check: lint test
