# PEI-090 — Production Compose design

Scope: private XPS containers, deployment instructions, and GET /healthz only.
Reuse the backend package for API, RQ worker and one-shot Alembic runner.
Build frozen Python 3.12 dependencies in a separate stage; run as UID 1000.
Build Next standalone with the two public auth build arguments; run as UID 1000.
Next's existing rewrite needs the fixed internal backend origin at build time;
the production proxy routes /api/* directly, preserving the complete path.
Keep authentication, financial rules, storage authorization and nonce CSP intact.

Only Caddy publishes HTTP, default 127.0.0.1:8080; Tailscale Serve supplies HTTPS.
An operator may bind the proxy to the XPS Tailscale IP instead of loopback.
Separate an internal data network from the app/proxy network with outbound access
for hosted auth and model providers. The frontend cannot reach the data network.
Persist PostgreSQL, Redis AOF, MinIO and Caddy data in project-scoped volumes.
Use unless-stopped for daemons. One-shot migrate/minio-init require restart: no
so completion gates work; this is the necessary exception to “everywhere.”
Gate API/worker on healthy dependencies and successful migration/bucket init.
Keep the existing worker CPU/memory/PID and read-only filesystem protections.

Reuse the pinned source-built MinIO/mc image; ADR-0001's development-only scope
requires a separate production decision, recorded in the PEI-090 runtime ADR.
Bucket initialization is idempotent and removes anonymous policy, never objects.
Credentials are runtime environment only; host .env.prod is ignored, mode 600.
Build contexts exclude secrets, orchestration history, receipts and dependencies.

/healthz checks authenticated DB connection and Redis PING with async clients,
under one three-second deadline, returning only ok/unavailable with no-store.
/health/live remains dependency-free; no auth, model or storage call is added
to healthz. The broader /health/ready contract remains future work (ADR).

Upgrade: approved pull, build, stop app writers, rerun one-shots, start, verify.
No migration is added. Back up before future schema changes; never remove volumes.
Rollback uses previous images only with an unchanged, compatible schema revision;
otherwise use a separately tested recovery procedure, never auto-downgrade.
Validate backend lint/types/full suite on the assigned DB, frontend lint/types,
and Compose configuration using synthetic values. Supervisor builds/boots and
checks private exposure, nonce CSP, authentication, persistence and restart.
