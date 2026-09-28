.PHONY: install lint typecheck test build dev-frontend dev-backend

install:
	pnpm install --frozen-lockfile
	uv sync --frozen --all-packages --group dev

lint:
	pnpm --filter frontend lint
	uv run --frozen --package personal-expense-intelligence-backend ruff check backend
	uv run --frozen --package personal-expense-intelligence-backend ruff format --check backend

typecheck:
	pnpm --filter frontend typecheck
	uv run --frozen --package personal-expense-intelligence-backend mypy --config-file backend/pyproject.toml backend/app backend/tests

test:
	uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests

build:
	pnpm --filter frontend build

dev-frontend:
	pnpm --filter frontend dev

dev-backend:
	uv run --frozen --package personal-expense-intelligence-backend uvicorn app.main:app --host 127.0.0.1 --port 8000
