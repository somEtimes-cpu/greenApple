# Local demo after PEI-015

Run the application on your Mac to try **sign in → Personal ledger → sign out**.
This is the authenticated foundation, not a complete expense tracker: transaction
entry, history, reports, receipt uploads and AI processing are not available yet.

The demo runs PostgreSQL in Docker, FastAPI on port 8000 and a production Next.js
build on port 3000. All three bind to loopback. Supabase supplies authentication
only; application users, ledgers and memberships live in your local PostgreSQL.
Internet access to Supabase is still required.

This is not an XPS/public deployment or an offline-authentication mode. Do not
disable verification or add a fake-login bypass. See [DEPLOYMENT.md](../../DEPLOYMENT.md)
for the production/private-host requirements.

## 1. Prerequisites

- Docker Desktop installed and running.
- Node **25.9.0**, pnpm **12.6.0**, Python **3.12.12** and uv **0.12.19**.
  These are the repository pins, not instructions to upgrade to arbitrary latest
  versions. uv can download the pinned Python interpreter during installation.
- A nonproduction Supabase project and a confirmed, non-anonymous email/password
  account in that project. The application has no signup, invitation callback or
  password-reset UI; complete account setup separately before this walkthrough.
- Available local ports **3000**, **8000** and **5433**.

Use fresh terminals and run all shell commands from the repository root. These
commands work with the Mac's default zsh. Do not reuse a shell with exported
synthetic test settings: exported values can override Next's local env file.

Install the frozen dependencies:

```sh
pnpm install --frozen-lockfile
uv sync --frozen --all-packages --group dev
```

## 2. Check your Supabase project

Get the project URL and **publishable** key (`sb_publishable_…`) from the project's
Connect dialog or Settings → API Keys. Do not use a secret/service-role key or a
legacy JWT-shaped anon key in the browser. See [Supabase API keys](https://supabase.com/docs/guides/getting-started/api-keys).

The active JWT signing key must use **ES256 or RS256**. A standby asymmetric key
alone is insufficient if new sessions are still signed with HS256. This backend
intentionally does not support HS256. Check [Supabase signing keys](https://supabase.com/docs/guides/auth/signing-keys)
in your demo project; do not change a production project's trust settings for
this walkthrough.

The account must already have a password and a confirmed email where confirmation
is required. Anonymous users are rejected. See [Supabase users](https://supabase.com/docs/guides/auth/users).
Synthetic provider URLs/keys from the automated tests cannot authenticate an
interactive browser outside those tests.

## 3. Create private local configuration

Prepare the files before entering credentials:

```sh
umask 077
touch .env.demo frontend/.env.local
chmod 600 .env.demo frontend/.env.local
```

If either file already exists, review it in your editor and preserve unrelated
settings; do not replace it blindly. Both paths are Git-ignored. Never commit or
share their contents, passwords or browser tokens.

Generate a database password with `openssl rand -hex 24`. Put the result in
`.env.demo`; do not copy it into chat, issues or screenshots. Using hex avoids
database-URL escaping problems. Replace both `YOUR_PROJECT` occurrences below
with your demo project's reference.

**Repository-root `.env.demo`:**

```sh
POSTGRES_PASSWORD=REPLACE_WITH_GENERATED_HEX_PASSWORD
DATABASE_URL="postgresql+psycopg://expense_app:${POSTGRES_PASSWORD}@127.0.0.1:5433/expense_demo"
DEFAULT_LEDGER_TIMEZONE=America/Chicago

AUTH_PROVIDER=supabase
AUTH_ISSUER=https://YOUR_PROJECT.supabase.co/auth/v1
AUTH_AUDIENCE=authenticated
AUTH_JWKS_URL=https://YOUR_PROJECT.supabase.co/auth/v1/.well-known/jwks.json
```

Choose a valid IANA timezone if yours differs. The backend does not infer it;
new ledgers use that timezone and the database's USD default. Existing ledgers
are not changed by editing this setting.

The quoted `DATABASE_URL` expands the password when you source this trusted,
locally authored shell file below. The backend does not automatically load it.
Only source a file you have reviewed. Omit optional `AUTH_*` settings to use their
defaults; copying blank optional values from `.env.example` makes startup fail.

**`frontend/.env.local`:**

```dotenv
NEXT_PUBLIC_SUPABASE_URL=https://YOUR_PROJECT.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_REPLACE_WITH_PROJECT_KEY
PEI_BACKEND_ORIGIN=http://127.0.0.1:8000
```

Use the same project in both files. Next reads this frontend file automatically;
the repository-root `.env` is not its configuration file. Public auth values are
embedded at build time, so rebuild after changing them. Do not put database
credentials or signing secrets in any `NEXT_PUBLIC_*` variable.

## 4. Start a fresh demo database — terminal A

Load your private backend configuration:

```sh
set -a
source .env.demo
set +a
```

The first-start command below uses a dedicated container and named volume. Before
running it, check whether either name is already in use:

```sh
docker ps -a --filter 'name=^/pei-demo-postgres$' --format '{{.Names}} {{.Status}}'
docker volume ls --filter 'name=^pei_demo_postgres_data$' --format '{{.Name}}'
```

For a first run, neither command should list a matching resource. If one exists,
stop and determine who owns it and what data it contains. For your own previously
created demo, use the restart instructions below. Never delete or reuse an
unknown volume to make this walkthrough succeed.

Start PostgreSQL using the repository's pinned image:

```sh
docker run -d --name pei-demo-postgres \
  -e POSTGRES_USER=expense_app \
  -e POSTGRES_DB=expense_demo \
  -e POSTGRES_PASSWORD \
  -p 127.0.0.1:5433:5432 \
  -v pei_demo_postgres_data:/var/lib/postgresql/data \
  postgres:17.6-bookworm@sha256:f3bd19c606e442c3d7bdfa8002e03fe260a1023351e0ea4598032022b68dd6e3
```

`-e POSTGRES_PASSWORD` passes the exported value without putting its contents in
the command text. Keep Docker access trusted; environment values are not a
secret vault.

Check readiness; if PostgreSQL is still starting, wait briefly and repeat:

```sh
docker exec pei-demo-postgres pg_isready -U expense_app -d expense_demo
```

Proceed only after it reports **accepting connections**. The mapping is
`127.0.0.1:5433` on the Mac to `5432` in the container, not a LAN/public listener.
Redis and MinIO are not needed for the PEI-015 demo. The existing Compose stack
does not publish a PostgreSQL host port, so `make infra-up` alone does not connect
a host-run backend to this address. No Compose modification is required here.

## 5. Apply migrations and start FastAPI — terminal A

Keep the configuration exported from the previous step. Apply migrations only
to this known demo database, never a production or unrelated database:

```sh
uv run --frozen --package personal-expense-intelligence-backend \
  alembic -c backend/alembic.ini upgrade head

make dev-backend
```

Leave this terminal running. Backend startup does not fetch JWKS or establish a
database connection until needed; successful process startup alone does not
prove either dependency is ready.

## 6. Build and start Next.js — terminal B

In a fresh terminal at the repository root:

```sh
make build
pnpm --filter frontend start
```

Leave this terminal running. This uses the production build, including the
production nonce CSP. For later hot-reload development, stop it and use
`make dev-frontend` instead; do not run both on port 3000.

Always rebuild for your actual local settings after the real-backend browser
acceptance tests: those tests build Next for their temporary upstream address.

## 7. Try the demo

Open **http://127.0.0.1:3000/login** on this Mac and sign in with the Supabase
demo account. First successful access provisions the local user, Personal ledger,
owner membership and default categories. You should see:

- Your account's display name or email.
- **Personal**, role **owner**, currency **USD**, and your configured timezone.
- A **Sign out** button.

Reload and check that the ledger remains the same. Open another tab at the same
origin, then sign out: private content should disappear. A subsequent explicit
successful sign-in can reopen the app. There is no transaction-entry screen yet.

Check API liveness from another terminal:

```sh
curl --fail http://127.0.0.1:8000/health/live
```

Expected body: `{"status":"ok"}`. This proves the API process responds, not
database/JWKS readiness; successful authenticated ledger bootstrap exercises
those dependencies. The browser calls same-origin `/api/v1` through Next, so no
CORS workaround or client database access is needed.

## 8. Stop and restart without deleting data

Press Ctrl-C in terminals A and B, then stop the database:

```sh
docker stop pei-demo-postgres
```

The container, named volume and local configuration remain. No data is deleted.
Keep the original database password: changing `POSTGRES_PASSWORD` in the env
file does not change the password in an already initialized database volume.

For the next demo, in terminal A at the repository root:

```sh
set -a
source .env.demo
set +a
docker start pei-demo-postgres
docker exec pei-demo-postgres pg_isready -U expense_app -d expense_demo
```

After readiness succeeds, repeat steps 5 and 6. Reapplying `upgrade head` is
safe for this owned database; it is not a database reset. Do not run acceptance
tests with this database as `PEI_TEST_DATABASE_URL`: those tests own disposable
schemas and their teardown is not suitable for retained demo data.

Do not change the Supabase issuer/project while reusing this volume. The database
stores external subjects under one immutable trust tuple; an issuer change is
an explicit identity migration, not an env-file-only change. Use a separately
named fresh demo database/container/volume for a different project.

## Troubleshooting

| Symptom | Check |
|---|---|
| Docker unavailable | Start Docker Desktop and confirm `docker info` succeeds. |
| Container name, volume or port already used | Inspect ownership; use restart for your own demo. Do not remove unrelated resources. |
| Backend will not start | Source `.env.demo`; verify required auth/database/timezone values. Leave optional auth values unset, not blank. |
| Next reports invalid/missing configuration | Check `frontend/.env.local`, replace placeholders, remove stale exported test settings and rebuild. |
| Sign-in rejects credentials | Use the correct project's confirmed email/password account; anonymous users and invitation/reset callbacks are unsupported here. |
| Session cannot be verified / HTTP 401 | Check issuer, audience and active ES256/RS256 signing key; sign in anew after key changes. Do not enable an HS256 fallback. |
| Verification temporarily unavailable / HTTP 503 | Check Internet/provider/JWKS availability and eligible asymmetric public keys; use the bounded Retry action. |
| Account setup temporarily unavailable | Check database readiness, port/password, and completed migrations. A healthy liveness endpoint is insufficient. |
| Account setup needs attention / HTTP 409 | Do not manually delete user/ledger rows; investigate the known provisioning conflict with sanitized diagnostics. |
| Browser storage/synchronization error | Use a normal supported browser profile with localStorage and BroadcastChannel available; do not bypass the logout safeguard. |

Do not share raw headers, tokens, response bodies, private env files, browser
storage dumps or unsanitized screenshots when asking for help. Share only the
fixed error category and the step that failed. Do not enable HTTP wire logging.

## Scope and validation limits

This documentation changes no application code or Compose service definitions.
It describes a loopback-only demo of the delivered PEI-015
boundary. It does not establish production readiness, hosted-provider acceptance
or phone access; XPS/Tailscale/HTTPS deployment remains separate work.

Repository tests use synthetic provider HTTP and real local PostgreSQL. Live
Supabase validation requires your configured project/account and is not claimed
by those tests. See the [session author guide](../testing/frontend-auth.md),
[sanitized validation evidence](../validation/pei-015.md), and
[security requirements](../../SECURITY.md).
