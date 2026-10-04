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
`backend/`. Installation needs no auth configuration. Frontend development,
type generation and builds require the three settings in the
[frontend session guide](docs/testing/frontend-auth.md). Backend
startup requires the four public auth settings below, but does not fetch keys
until an authenticated request needs them.

## Start locally

For a step-by-step login-to-ledger demo, follow the
[local demo guide](docs/deployment/local-demo.md). It includes a dedicated
loopback-only PostgreSQL container, private configuration, migrations, startup,
restart/shutdown and troubleshooting. No application-container or XPS deployment
is implied.

In separate terminals, from the repository root:

```sh
# Export the real project's public settings before starting the backend.
export AUTH_PROVIDER=supabase
export AUTH_ISSUER=https://YOUR_PROJECT.supabase.co/auth/v1
export AUTH_AUDIENCE=authenticated
export AUTH_JWKS_URL=https://YOUR_PROJECT.supabase.co/auth/v1/.well-known/jwks.json
# Also export DATABASE_URL (postgresql+psycopg) and your chosen IANA zone:
export DEFAULT_LEDGER_TIMEZONE=America/Chicago
# Apply migrations with DATABASE_URL configured before authenticated use:
uv run --frozen --package personal-expense-intelligence-backend alembic -c backend/alembic.ini upgrade head
make dev-backend
```

```sh
# Put the project's browser-safe URL/publishable key and fixed backend origin in
# frontend/.env.local (see the frontend session guide), then:
make dev-frontend
```

Open <http://127.0.0.1:3000>. Check API liveness:

```sh
curl --fail http://127.0.0.1:8000/health/live
# {"status":"ok"}
```

Host startup reads exported environment variables, not `.env` automatically.
Both development servers bind to loopback. Stop each with Ctrl-C. Liveness only
confirms the API process responds; dependency readiness comes with infrastructure.

To test the frontend production build locally:

```sh
make build
pnpm --filter frontend start
```

PEI-015 adds existing-account sign-in at `/login` and an account/ledger-summary
shell at `/`. Browser API requests use same-origin `/api/v1` forwarding and
explicit Bearer, never cookie authority. See the [frontend session
guide](docs/testing/frontend-auth.md) for configuration, storage/logout limits,
nonce CSP, safe browser testing and current-session API usage.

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
require a system libpq build. PyJWT with cryptography and httpx are runtime
dependencies. pytest, Ruff, and mypy are pinned in the
backend development dependency group. `uv.lock` records transitive versions
and artifact hashes; `--frozen` installs that resolution without changing it.

Auth tests use locally signed synthetic RSA/EC JWTs, mocked JWKS HTTP responses,
controlled clocks and real verification. They need no live Supabase project,
credentials, network, database or Redis. CI boot uses a synthetic `.invalid`
issuer for network-independent liveness; it cannot authenticate real users and
does not disable verification. `GET /api/v1/me` uses that verifier and provisions
local state atomically; liveness remains public and connection-free.

The default suite includes SQLite migration smoke tests and skips PostgreSQL
integration tests unless `PEI_TEST_DATABASE_URL` is exported. For authoritative
schema verification, point it at an empty disposable local PostgreSQL database
named `pei_*_test` and rerun `make check-backend`. The fixture refuses suspicious
targets or populated schemas and applies/downgrades the complete migration chain. Never
point it at a database containing data to retain.

### `/me` provisioning (PEI-012)

Startup requires `DATABASE_URL` using `postgresql+psycopg` and an explicit valid
`DEFAULT_LEDGER_TIMEZONE`; no zone is inferred or substituted. Database credentials
are secrets. The engine connects lazily, so liveness is not database readiness.
New ledgers use the database USD default. Existing zone/currency values remain.

The authenticated `GET /api/v1/me` returns only local user ID/profile metadata and
membership-scoped ledger ID/name/role/currency/timezone, with `Cache-Control:
no-store`. Initial access atomically creates user, Personal ledger, owner membership
and 21 default categories; repeat calls preserve IDs. Client IDs and profile roles
are ignored. Existing membership prevents a new Personal ledger in V1; shared or
ambiguous owned workspaces needing seed repair return 409, without guessed repair.

Authentication errors retain their 400/401/503 contract. Provisioning state conflict
is 409, recognized database availability failure is 503 with `Retry-After: 1`, and
unexpected defects are 500. Retry may resolve an unknown COMMIT outcome; no
compensating deletion occurs. Diagnostics contain fixed outcomes, not identity,
tokens, parameters or credentials, and are not durable audit events (ADR 0002).
SQLAlchemy pool and driver connection waits are 5s; local lock/statement limits
are 5s/10s. These are individual bounds, not a total request deadline.

Pinned runtime `tzdata==2026.4` supplies rules when platform IANA files are absent.
Verify the installed backend (and later container images) without platform paths:

```sh
PYTHONTZPATH="" uv run --frozen --package personal-expense-intelligence-backend pytest backend/tests/test_provisioning_settings.py -v
```

PostgreSQL 17 migration/service/concurrency tests are required acceptance evidence.
SQLite is only the portable model/migration smoke path. Default CI has no live
provider or database dependency and does not substitute for PostgreSQL acceptance.
Use a fresh empty test database for each run; even an owned Alembic version table
left after downgrade makes a reused database nonempty and is refused.

### Ledger authorization (PEI-013)

Product handlers must declare a minimum role explicitly; `_get_ledger_access`
is an internal resolver, not the public authorization API:

```python
access: Annotated[LedgerAccess, Depends(require_ledger_role("editor"))]
```

The frozen context contains only local `user_id`, `ledger_id`, and stored role.
The role order is viewer < editor < owner. The dependency verifies the token,
then resolves the exact subject's local membership in a fresh read-only
PostgreSQL transaction. It never provisions users, refreshes profiles or seeds
categories; an unprovisioned identity must explicitly call `/api/v1/me` first.
Context is returned only after successful transaction completion and Session
closure. Multiple role dependencies share one resolution within a request,
never across requests or app instances.
Direct core callers must supply an inactive, clean Session; an existing
transaction on a bound Connection is also rejected without touching caller work.

Later services must require this context, check their own minimum role with
`require_minimum_role`, reject a mismatched ledger ID, and constrain every
tenant-owned query/write to `access.ledger_id`. Client user IDs, role hints and
ledger IDs are never permission sources. A saved context is not ongoing
authority for background work; such work must reauthorize at its own boundary.

Committed membership removal or downgrade applies on the next authorization
query without a new token or cache expiry. It does not retroactively cancel a
request already authorized under its statement snapshot. Transaction limits
are READ COMMITTED / READ ONLY / UTC, 5s lock and 10s statement timeout; these
settings end with the transaction and do not prevent later `/me` writes.

Authentication keeps its existing 400/401/503 contract. Malformed ledger UUIDs,
missing ledgers, unrelated users and unprovisioned identities share 404
`not_found`; an existing member with insufficient role receives 403
`insufficient_ledger_role`. Recognized database availability errors return 503
`authorization_unavailable` with `Retry-After: 1`; unexpected defects return 500
`internal_error`. Dependency errors have empty details and `Cache-Control:
no-store`. Authorization errors have no Bearer challenge. Private diagnostics
emit at WARNING under normal server logging and contain only fixed event/outcome,
generated request ID and duration, not context,
tokens, URLs or exception contents; they are not durable audit events
([ADR 0003](docs/adr/0003-pei-013-authorization-diagnostics.md)).

PEI-013 introduces no product endpoint; role probes exist only in tests.
PostgreSQL acceptance evidence is in [pei-013.md](docs/validation/pei-013.md).

### Authentication settings and operations

The four required variables above are public configuration, not secrets. No
Supabase service-role key, JWT signing secret, private key or client secret is
needed. Use an ES256 or RS256 signing key; HS256 is intentionally unsupported.
Issuer and JWKS must be exact HTTPS URLs with JWKS at the issuer's
`/.well-known/jwks.json` path. This deployment trusts one immutable issuer and
audience; changing issuer against an existing database requires explicit identity
migration review, not just editing an environment variable.

Optional defaults (omit optional variables to use defaults; blank is invalid):

| Variable | Default | Allowed |
|---|---|---|
| `AUTH_ALLOWED_ALGORITHMS` | `ES256,RS256` | Nonempty comma-separated subset |
| `AUTH_CLOCK_SKEW_SECONDS` | `30` | 0–60 |
| `AUTH_JWKS_TTL_SECONDS` | `300` | 30–600 |
| `AUTH_JWKS_REFRESH_COOLDOWN_SECONDS` | `30` | 5–60; no greater than TTL |
| `AUTH_JWKS_CONNECT_TIMEOUT_SECONDS` | `2` | Positive; no greater than total timeout |
| `AUTH_JWKS_TIMEOUT_SECONDS` | `5` | Positive; at most 10 |

JWKS refresh is single-flight per process, not fleet-wide. Failed refreshes,
including zero eligible keys, return 503 when verification needs unavailable
keys. Existing fresh keys remain usable only until their original expiry; no
stale-key fallback. A waiter's timeout does not cancel the refresh: Retry-After
is 1 second without a completed-attempt cooldown, otherwise the remaining
cooldown. Malformed bearer requests return 400, invalid credentials 401, provider
failures 503 and unexpected defects 500; request cancellation propagates.

Publish standby keys before rotation and allow Supabase's upstream cache plus
the local TTL/cooldown to propagate. Clearing a worker cache cannot clear the
upstream cache. Local JWT verification does not guarantee immediate logout,
session revocation or account-disable detection. During a trust incident, stop
protected traffic if necessary; never enable a verification bypass.

Never enable HTTP wire logging, log tokens/headers/claims, or capture request
locals in error-reporting tools. Diagnostics use fixed event codes and generated
request IDs, not subject/email/kid values. Unsanitized Uvicorn access logs are
suppressed at startup because they can expose query credentials. Configure any
external proxy/access logger to omit credentials and query strings too. See the
[approved design](docs/superpowers/specs/2026-09-28-pei-011-external-jwt-verifier-design.md).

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
are never overwritten; infrastructure-only startup needs the infrastructure
credentials, not the AUTH_* settings listed in `.env.example`.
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
