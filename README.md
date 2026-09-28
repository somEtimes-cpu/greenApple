# Personal Expense Intelligence

A receipt-first personal financial record application. The foundation contains a minimal
Next.js App Router frontend, a FastAPI liveness endpoint, and pinned backend tooling.

Read [CODEX_START_HERE.md](CODEX_START_HERE.md) before implementation. Product,
security, engineering, deployment, and ticket decisions remain in the linked
specifications. ADR guidance is preserved in [docs/adr](docs/adr/README.md).

## Toolchains and frozen installation

Use Node **25.9.0** (`.node-version`), pnpm **12.6.0** (`packageManager`),
Python **3.12.12** (`.python-version`), and uv **0.12.19** (`required-version`).
Vitest 4.1.11, Vite 7.3.6, and jsdom 27.4.0 retain support for this Node pin.
pnpm enforces engine compatibility and saves exact direct dependency versions.
Install these tool versions before running the commands below. uv can download
the pinned Python interpreter when it is unavailable locally.

From the repository root:

```sh
pnpm install --frozen-lockfile
uv sync --frozen --all-packages --group dev
```

Commit both `pnpm-lock.yaml` and `uv.lock` when intentionally updating dependencies.
The root Python project is a uv workspace; the installable API package lives in
`backend/`. No environment variables or infrastructure services are needed for
these two app skeletons.

## Start locally

In separate terminals, from the repository root:

```sh
make dev-backend
```

```sh
make dev-frontend
```

Open <http://127.0.0.1:3000>. Check API liveness:

```sh
curl --fail http://127.0.0.1:8000/health/live
# {"status":"ok"}
```

Both development servers bind to loopback. Stop each with Ctrl-C. Liveness only
confirms the API process responds; dependency readiness comes with infrastructure.

To test the frontend production build locally:

```sh
make build
pnpm --filter frontend start
```

## Validation

```sh
make lint
make typecheck
make test
make build
```

For backend-only validation (including formatting, strict typing, and tests):

```sh
uv lock --check
uv sync --frozen --all-packages --group dev
make check-backend
```

Individual targets are `make lint-backend`, `make typecheck-backend`, and
`make test-backend`. The backend directly pins Pydantic v2, SQLAlchemy 2,
Alembic, and psycopg 3 with its binary extra, so local installation does not
require a system libpq build. pytest/httpx, Ruff, and mypy are pinned in the
backend development dependency group. `uv.lock` records transitive versions
and artifact hashes; `--frozen` installs that resolution without changing it.

Backend tests call the ASGI app through HTTP and load the PostgreSQL driver and
Alembic dialect without connecting to a database. No credentials, database,
private fixtures, or paid API calls are required. Database schema, Alembic
migration environment, and domain migrations begin with their later tickets.

Frontend checks and browser smoke tests:

```sh
pnpm install --frozen-lockfile
pnpm --filter frontend exec playwright install chromium
make check-frontend
make test-e2e
```

On Linux CI, install browser system dependencies with
`pnpm --filter frontend exec playwright install --with-deps chromium`.
`make check-frontend` runs ESLint, strict TypeScript, Vitest, and a production
build. `make test` includes frontend unit tests as well as backend tests.
`make test-e2e` builds first, then Playwright starts and stops its own production
server on `127.0.0.1:3103`; that port must be free. Desktop Chrome and Pixel 7
Chromium projects check the static shell, responsive Tailwind output, overflow,
and browser exceptions. These are viewport smoke tests, not physical-device QA.
No backend, credentials, private fixtures, or paid AI calls are needed.

Use `pnpm --filter frontend test:watch` for interactive unit testing. Vitest only
collects `tests/unit/`; Playwright only collects `tests/e2e/`. Browser reports and
failure traces are generated in ignored `frontend/playwright-report/` and
`frontend/test-results/`. Tailwind uses its PostCSS integration in the app layout.
The homepage remains a static foundation placeholder, not a completed product flow.

## Layout and scope

- `frontend/`: Next.js, React, strict TypeScript, Tailwind, ESLint, Vitest, Playwright.
- `backend/`: FastAPI package, backend dependency smoke tests, lint/type/test tooling.
- `worker/`: reserved for the worker that will reuse the backend package.
- `evals/`: synthetic/public fixtures only; no paid AI calls in normal tests.
- `docs/adr/`: architecture decision records and preserved template.

## Local infrastructure (PEI-004)

Prerequisites: Docker Engine and Compose (validated CLI versions: Engine 29.8.0,
Compose 5.5.1), Python 3.12+. From the repository root:

```sh
make infra-up
```

This creates a mode-600 ignored `.env` with random local credentials if absent,
then builds MinIO from pinned upstream source and waits for PostgreSQL, Redis
and MinIO health checks. The first build requires Internet access and may take
several minutes; subsequent starts reuse Docker build cache. Existing `.env` files
are never overwritten; supply all names listed in `.env.example` if using one.
Do not print rendered Compose configuration into logs: it contains credentials.

MinIO is restricted to isolated local development with synthetic data. Its
community upstream is no longer maintained; this source build does not restore
security maintenance. XPS production or real financial evidence requires a
separate reviewed storage/security decision. Exact server/client commits,
builder/runtime digests and provenance are recorded in
[ADR 0001](docs/adr/0001-minio-distribution-proposal.md).

Docker Desktop installations without the CLI plugin on PATH can use:

```sh
make infra-up COMPOSE=/Applications/Docker.app/Contents/Resources/cli-plugins/docker-compose
```

Services communicate on the internal `infrastructure` Docker network. No host
ports are published. Internal endpoints are `postgres:5432`, `redis:6379`,
`minio:9000` (S3), and `minio:9001` (console). PostgreSQL database/user are
`expense_app`. Host application skeletons still need no infrastructure; use
`docker compose exec` for local service diagnostics. No evidence bucket or
application integration is created in this ticket. Buckets must stay private.

`make infra-down` removes containers/network while preserving all named data
volumes. `make infra-up` reuses them. Do not use `down --volumes` on development
data you want to retain. Changing `.env` does not rotate existing PostgreSQL
volume credentials.

`make infra-check` creates a unique disposable Compose project with random
credentials and synthetic probes. It checks health, effective port bindings,
internal networking, anonymous object rejection and data survival across restart
and container recreation, then deletes only that test project's volumes.
Application package lockfiles and
frozen install commands above remain unchanged. Deployment and application
containerization remain outside this ticket.

## GitHub CI (PEI-005)

`.github/workflows/ci.yml` runs on pushes, pull requests, and manual dispatch.
Separate Ubuntu 24.04 jobs perform frozen installs from fresh checkouts, using
immutable Action commits and the toolchain versions above. Backend checks include
Ruff lint/format, mypy, pytest, lockfile consistency, and a real process startup
with an HTTP `/health/live` check. Frontend checks include ESLint, TypeScript,
Vitest, the production build, and Playwright desktop/mobile Chromium smoke tests
against a server started and stopped by Playwright.

Reproduce with the frozen installation commands above, `make check-backend`,
`make check-frontend`, and `pnpm --filter frontend test:e2e` after installing
Chromium. The existing local startup commands exercise the same app entry points.
CI has read-only repository permissions and does not persist checkout credentials.
It needs no application secrets, private fixtures, infrastructure services or AI
API calls. It does not deploy. Job timeouts and per-ref cancellation bound runs.
A successful hosted run for the delivered commit is required before PEI-005 review;
its exact commit and run link are recorded in the task handoff.
