# Personal Expense Intelligence

A private, receipt-first record of personal income and spending. Photograph or
upload evidence (receipts, screenshots, PDFs, notes), let models extract and
interpret it, confirm the proposal, and keep the evidence attached to the record.

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — product rules, domain model, code layout
- [docs/OPERATIONS.md](docs/OPERATIONS.md) — production deploy, backup/restore, monitoring
- [AGENTS.md](AGENTS.md) — rules for coding agents and contributors

## Stack

Next.js (App Router, strict TS, Tailwind) · FastAPI + Pydantic v2 + SQLAlchemy 2 +
Alembic · PostgreSQL 17 · Redis/RQ worker · S3-compatible storage (MinIO) ·
Supabase Auth (JWT verified server-side) · Gemini for extraction/interpretation.

Pinned toolchain: Node 26.13.1, pnpm 12.6.0, Python 3.12, uv 0.12.19.

## Develop

```sh
make install          # pnpm + uv frozen installs
make infra-up         # PostgreSQL, Redis, MinIO in Docker (creates a local .env)
```

Backend: export `DATABASE_URL` (`postgresql+psycopg://…`), `DEFAULT_LEDGER_TIMEZONE`,
the `AUTH_*` settings and `S3_*`/`REDIS_URL` (names in `.env.example`; host runs do
not load `.env` automatically), then:

```sh
uv run --frozen --package personal-expense-intelligence-backend \
  alembic -c backend/alembic.ini upgrade head
make dev-backend      # http://127.0.0.1:8000  (GET /health/live)
make dev-worker       # evidence processing queue
```

Frontend: put `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` and
`PEI_BACKEND_ORIGIN` in `frontend/.env.local`, then `make dev-frontend`
(http://127.0.0.1:3000).

Set `OCR_PROVIDER=mock` / `SEMANTIC_PROVIDER=mock` to run without model calls.

## Check

```sh
make check-backend    # ruff, mypy, pytest
make check-frontend   # prettier, eslint, tsc, vitest, build
make test-e2e         # Playwright, desktop + mobile Chromium
```

PostgreSQL integration tests run only when `PEI_TEST_DATABASE_URL` points at an
empty disposable database named `pei_*_test`; otherwise SQLite smoke tests run.
CI runs on pull requests, only for the parts they touch, with no secrets:
`backend.yml` runs `check-backend` with the PostgreSQL suite, `frontend.yml` runs
`check-frontend`, `ios.yml` runs the iOS checks and `ci.yml` runs the dependency
audit when a lockfile or manifest changes. Merges to `main` don't rerun them; the
weekly scheduled run covers everything, including the image scan. Run
`make test-e2e` locally before merging frontend changes.

## Layout

```
backend/app/       FastAPI app, domain services, worker jobs, monitoring
backend/alembic/   migrations (every schema change needs one)
frontend/app/      routes;  frontend/features/  feature modules;  components/ui/
deploy/            production Compose, Caddy, env template
scripts/           backup/restore, exposure check, dependency audit, ops scripts
```
