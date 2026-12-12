.PHONY: install temporal worker api gateway frontend test lint fmt check docker-up docker-down docker-logs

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

# --env-file feeds compose's own interpolation, which is where the VITE_ build args come from. It
# is on every target, not just the build: the two args are declared required, so any compose
# command that parses this file without it aborts. The backend services read backend/.env at
# runtime, which is a separate mechanism.
docker-up:
	docker compose --env-file frontend/.env up -d --build

docker-down:
	docker compose --env-file frontend/.env down

docker-logs:
	docker compose --env-file frontend/.env logs -f
