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

`docker-compose.yml` remains a **non-runnable infrastructure skeleton** until
PEI-004 supplies and verifies the services and container setup. Its host bindings
are loopback-only and credentials must be supplied locally. Do not use it as a
deployment manifest. `.env.example` contains names only, never secret values.
Authentication, financial resources, evidence processing, AI, and deployment are
outside this ticket. Follow `IMPLEMENTATION_PLAN.md` sequentially after review.
