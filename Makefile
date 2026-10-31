.PHONY: install lint lint-backend typecheck typecheck-backend test test-backend check-backend build dev-frontend dev-backend check-frontend test-e2e

install:
	pnpm install --frozen-lockfile
	uv sync --frozen --all-packages --group dev

lint: lint-backend
	pnpm --filter frontend lint

lint-backend:
	uv run --frozen --package personal-expense-intelligence-backend ruff check backend
	uv run --frozen --package personal-expense-intelligence-backend ruff format --check backend

typecheck: typecheck-backend
	pnpm --filter frontend typecheck

typecheck-backend:
	uv run --frozen --package personal-expense-intelligence-backend mypy --config-file backend/pyproject.toml backend/app backend/tests

test: test-backend
	pnpm --filter frontend test

test-backend:
	uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests

check-backend: lint-backend typecheck-backend test-backend

build:
	pnpm --filter frontend build

dev-frontend:
	pnpm --filter frontend dev

dev-backend:
	uv run --frozen --package personal-expense-intelligence-backend uvicorn app.main:app --host 127.0.0.1 --port 8000

check-frontend:
	pnpm --filter frontend format:check
	pnpm --filter frontend lint
	pnpm --filter frontend typecheck
	pnpm --filter frontend test
	pnpm --filter frontend build

# Build first so browser tests always exercise the current production output.
test-e2e: build
	pnpm --filter frontend test:e2e

# Override COMPOSE with the Docker Desktop plugin path if it is not on PATH.
COMPOSE ?= docker compose
.PHONY: infra-up infra-down infra-check
infra-up:
	python3 scripts/init-infra-env.py
	$(COMPOSE) up --build -d --wait --wait-timeout 120

infra-down:
	$(COMPOSE) down

infra-check:
	COMPOSE='$(COMPOSE)' python3 scripts/check-infra.py

.PHONY: dev-worker
dev-worker:
	uv run --frozen --package personal-expense-intelligence-backend python -m app.jobs.worker

PROD_COMPOSE = $(COMPOSE) -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod
.PHONY: prod-build prod-up prod-down prod-logs prod-ps
prod-build:
	$(PROD_COMPOSE) build

# Stop writers before migrations; rerun completed jobs even for config-only releases.
prod-up:
	$(PROD_COMPOSE) stop reverse_proxy frontend backend worker
	$(PROD_COMPOSE) rm -f migrate minio-init
	$(PROD_COMPOSE) up -d --wait --wait-timeout 180

prod-down:
	$(PROD_COMPOSE) down

prod-logs:
	$(PROD_COMPOSE) logs --tail 100 -f

prod-ps:
	$(PROD_COMPOSE) ps -a
