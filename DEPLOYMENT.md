# DEPLOYMENT.md

# Deployment & Operations Specification

The application should support two deployment modes without codebase redesign:

1. private personal production on the spare Dell XPS;
2. later public/cloud production.

---

# 1. Development environment

Primary development machine: Mac.

Use Docker Compose for infrastructure and optionally application containers.

Recommended local services:

```text
frontend
backend
worker
postgres
redis
minio
```

Development may run frontend/backend directly on the host for faster hot reload while PostgreSQL/Redis/MinIO remain in Docker. The canonical CI and deployment behavior must remain container-compatible.

Package managers:
- `pnpm` frontend
- `uv` backend

---

# 2. Docker service model

```text
                    ┌────────────┐
                    │  frontend  │
                    └─────┬──────┘
                          │
                    ┌─────▼──────┐
                    │  backend   │
                    └─┬───────┬──┘
                      │       │
             ┌────────▼─┐   ┌─▼──────────┐
             │ postgres │   │ object store│
             └──────────┘   └─────────────┘
                      │
                  ┌───▼───┐
                  │ redis │
                  └───┬───┘
                      │
                  ┌───▼───┐
                  │ worker│
                  └───────┘
```

Frontend should not access PostgreSQL/MinIO directly.

---

# 3. Initial Dell XPS production

## 3.1 Host OS

Recommended:
- Ubuntu Server LTS
- full-disk encryption if operationally practical
- automatic security updates
- non-root administrative user
- SSH keys, no password SSH
- host firewall enabled

## 3.2 Network

Initial access model:
- install Tailscale on XPS;
- install Tailscale on phone/Mac;
- do not configure router port forwarding;
- expose web application only to tailnet/private interfaces.

The app still requires application authentication.

Do not expose:
- PostgreSQL
- Redis
- MinIO admin console
- Docker socket

to untrusted networks.

## 3.3 Reverse proxy

Use one reverse-proxy boundary in front of frontend/API.

Acceptable initial options:
- Caddy;
- Tailscale Serve in front of application;
- equivalent simple reverse proxy.

Prefer a single origin for frontend and `/api` to simplify cookies/CORS.

Example:

```text
https://expense.<private-hostname>/
https://expense.<private-hostname>/api/v1/...
```

## 3.4 DNS/TLS

Private XPS:
- use Tailscale naming/HTTPS or private DNS;
- avoid self-signed certificates that produce browser warnings.

Public deployment:
- real domain;
- automated TLS certificate renewal.

---

# 4. XPS Docker Compose layout

Production compose should contain:

```text
frontend
backend
worker
postgres
redis
minio
reverse_proxy
```

Volumes:
```text
postgres_data
minio_data
```

Set restart policy:
```text
unless-stopped
```

Add health checks for:
- backend,
- PostgreSQL,
- Redis,
- MinIO.

Do not use container-local filesystem as the only persistent storage.

---

# 5. XPS backup plan

The XPS must not be the only copy of the data.

Back up:

## PostgreSQL
- consistent dump (`pg_dump` custom format) or tested physical backup strategy.

## Evidence
- S3/MinIO object data.

## Configuration
- non-secret deployment manifests;
- secret references/restore notes, but do not copy plaintext secrets into Git.

Recommended tool:
- `restic` or equivalent encrypted backup tool.

Suggested destination:
- external USB drive plus an encrypted offsite S3/B2-compatible bucket, or
- at minimum one encrypted offsite target.

Suggested retention:
```text
7 daily
4 weekly
6 monthly
```

Run a restore drill periodically.

---

# 6. XPS monitoring

Personal deployment minimum:
- Docker/container health;
- disk usage;
- PostgreSQL backup success;
- worker queue failures;
- object-storage capacity;
- available RAM;
- application errors.

Optional:
- Uptime Kuma for private monitoring;
- lightweight log rotation;
- email/push alert for backup failure.

Avoid a large observability stack for V1.

PEI-104 uses the existing backend image for a private five-minute `monitor`
service. See [monitoring operations](docs/operations/monitoring.md) for thresholds,
ntfy-compatible alerts, silence controls and known sampling limits. Use
`make monitor-status`, `make monitor-test-alert` and `make prod-ps`.

---

# 7. XPS hardware/model usage

Do not assume the spare XPS has a suitable GPU.

The deployment must work with:
- CPU-only document preprocessing;
- external semantic model API;
- either local lightweight OCR or API OCR.

If the XPS has a supported NVIDIA GPU, a local OCR/VLM provider may later use it, but GPU support is an optional provider implementation, not an architectural dependency.

---

# 8. Authentication on private XPS

Even behind Tailscale:
- require application login;
- verify JWT on backend;
- scope access by ledger.

Supabase Auth (or another hosted OIDC provider) can be used with an XPS-hosted application.

Configure authorized redirect URLs for the private application hostname.

If the identity provider is unavailable, manual app entry may also be unavailable; do not bypass auth as a fallback.

PEI-103 defaults to `SIGNUP_POLICY=invite_only` with an empty `SIGNUP_ALLOWLIST`
(deny all). Configure operator-managed subject or verified-email invitations and
disable public signup in the provider dashboard before inviting users. Replace
all API processes after additions/removals; removal blocks existing users without
deleting data. See [authentication operations](docs/operations/auth.md) for claim
requirements, secret-managed configuration, rollout and rollback to public mode.

---

# 9. CI/CD for XPS

Initial simple workflow:

```text
Mac/Codex
  ↓
GitHub
  ↓
GitHub Actions test/build
  ↓
manual or controlled deploy to XPS
```

Do not expose the Docker daemon over TCP.

Safe deployment options:
- SSH over Tailscale and run a deploy script;
- self-hosted GitHub runner only if isolated and understood.

Prefer explicit deployment over automatic production deploys during early development.

Deploy script should:
1. fetch tagged/approved commit;
2. build/pull images;
3. run migrations;
4. restart services;
5. verify health;
6. leave rollback instructions.

---

# 10. Database migrations in deployment

Before app startup with a schema-changing release:
- back up database;
- run Alembic migration once;
- start new app version.

Do not let every backend replica race to run migrations.

For XPS, a deploy script can run:
```text
backend migration command
docker compose up -d
```

---

# 11. Cloud migration trigger

Move public production to cloud when one or more is true:

- users outside trusted household/friends depend on it;
- uptime matters;
- home Internet/power becomes a problem;
- offsite access should not depend on the XPS;
- public signup is enabled;
- storage/backups grow beyond comfortable home administration;
- security/monitoring burden exceeds hobby-hosting tolerance.

The XPS can remain staging/eval infrastructure.

---

# 12. First public cloud architecture

Keep it simple:

```text
Domain/TLS
    ↓
Frontend + API containers
    ↓
Worker
    ↓
Managed PostgreSQL
    ↓
S3-compatible object storage
    ↓
Managed/hosted Auth
```

Redis may be managed or colocated depending on provider.

Avoid Kubernetes initially.

---

# 13. Public cloud choices

Keep application provider-neutral.

Reasonable deployment categories:

### Single VM + managed data
- one Linux VM for frontend/backend/worker/Redis;
- managed PostgreSQL;
- managed object storage;
- hosted auth.

This is the preferred first public architecture.

### Platform services
Frontend/backend/worker on a PaaS is acceptable if:
- background worker is supported;
- private network/database access is available;
- persistent object storage is external;
- deployments/migrations are controllable.

Do not fragment across many vendors without a clear operational benefit.

---

# 14. Public reverse proxy

Recommended:
- Caddy, Traefik, or platform-managed proxy.

Requirements:
- HTTPS only;
- HTTP→HTTPS redirect;
- security headers;
- body size configured for uploads;
- API timeouts suitable for uploads but not long model processing;
- no direct public PostgreSQL/Redis access.

Receipt processing is asynchronous, so proxy timeouts should not need to accommodate model execution.

PEI-040 ([ADR-0015](docs/adr/0015-pei-040-rq-worker.md)) queues preprocessing
on the existing private Redis after upload commit. Start `docker compose --profile
worker up --build -d worker` after applying migrations; it shares the backend
image with a different command. Host runs use `make dev-worker` with DATABASE_URL,
DEFAULT_LEDGER_TIMEZONE, REDIS_URL and the existing S3_* configuration. Host URLs
must point to privately reachable infrastructure (no public port requirement).
The worker includes RQ's delayed-retry scheduler; no separate service/cron.
Next and the browser allow 8 minutes for the default 100 MiB + 64 KiB upload:
2 Mbit/s transfer (~420s) plus 60s bounded validation/storage margin. JSON/images
retain 20s deadlines. Outer proxies must allow that upload size/window. Next's
rewrite can buffer ~100 MiB per concurrent upload; budget Node memory accordingly.
Enqueue failure preserves pending files; PEI-041 owns recovery/re-enqueue UI.

PEI-100 rate limits use the same private `REDIS_URL`; no additional service or
schema migration. Limits are constants in `backend/app/http/rate_limits.py`:
upload, process/reprocess and text proposals each allow 60/hour and 300/day per
verified JWT user, plus a shared 600/minute ceiling on tenant writes. `/api/v1/me`
allows 60/minute per IP before JWT verification. Health and ordinary reads are
excluded. Counters expire from first admission; 429 returns `rate_limited` and
`Retry-After`. Redis failure blocks model-cost routes with 503, while manual
writes and provisioning remain available with a payload-free warning log.

The production Compose backend sets `TRUSTED_PROXY=true` only because it has no
published port and Caddy owns external API ingress. Caddy overwrites
`X-Forwarded-For` with its immediate peer; the app accepts only one valid IP.
Default `TRUSTED_PROXY=false` ignores forwarded headers. All API launch commands
must retain `--no-proxy-headers`, so Uvicorn cannot bypass that application setting.
Do not enable trust for an API directly reachable by untrusted clients. An outer
proxy (including Tailscale Serve) or NAT shares its peer IP budget; this setup does
not trust forwarded chains. Stock Caddy has no native per-IP rate-limit directive;
application limits are authoritative and the existing upload-size cap remains.
Deploy Caddy, API and frontend together, replacing all old API instances before
claiming enforcement. Roll back their configuration/code together; expiring Redis
keys need no destructive cleanup. Redis loss/restart without persisted counters
resets budgets; these admission limits are not an exact provider billing cap.

---

# 15. Object storage migration

Storage abstraction must make this transition possible:

```text
MinIO on XPS
    ↓
S3 / Cloudflare R2 / Backblaze B2 / equivalent
```

Database stores logical object keys, not provider-specific public URLs.

Migration process:
1. copy private objects;
2. verify object counts/hashes;
3. switch storage provider configuration;
4. keep old store read-only until verified;
5. decommission after backup.

---

# 16. PostgreSQL migration

Use standard PostgreSQL features so migration to managed Postgres is straightforward.

Avoid provider-specific extensions unless ADR-approved.

`pgvector` may be added later if semantic search is implemented.

---

# 17. Environment separation

At minimum:
- development
- production

Later:
- staging

Never use production financial data as ordinary development fixtures.

The XPS may eventually become staging after cloud production launches.

---

# 18. Release versioning

Use Git tags/releases once deployed.

Every production release should record:
- app commit;
- migration revision;
- frontend image tag;
- backend/worker image tag.

This simplifies rollback/debugging.

---

# 19. Disaster recovery

Document and test:
1. provision clean host;
2. install Docker/Tailscale/proxy;
3. restore PostgreSQL;
4. restore object storage;
5. restore environment secrets;
6. run migrations if necessary;
7. start services;
8. verify authenticated access and evidence download.

Target for personal V1 is recoverability, not formal enterprise RTO/RPO.

---

# 20. Deployment acceptance criteria

Private XPS deployment is considered complete when:
- phone can access app through private network;
- public Internet cannot directly reach DB/Redis/object admin ports;
- app login is required;
- evidence upload/view works from phone;
- worker survives restart;
- services restart after host reboot;
- daily backup runs;
- at least one restore test succeeds;
- application health can be checked;
- no production secret exists in Git.
