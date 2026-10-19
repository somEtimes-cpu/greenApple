# RQ worker (PEI-040)

Reuses `backend/app`, its frozen uv environment, and `backend/Dockerfile`.
- Host: `make dev-worker` with `DATABASE_URL`, `DEFAULT_LEDGER_TIMEZONE`,
  `REDIS_URL`, `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`,
  `S3_SECRET_ACCESS_KEY` (optional `S3_REGION`, `S3_DOWNLOAD_TTL_SECONDS`).
- Compose: apply migrations, set DATABASE_URL to the Compose PostgreSQL hostname
  `postgres` (URL-escape credentials), then
  `docker compose --profile worker up --build -d worker`.
  Redis/MinIO use their private service hostnames; no ports are published.
  The profile keeps infrastructure-only checks and host development unchanged.
- RQ includes its delayed retry scheduler: three attempts, 10s/30s delays.
  SIGTERM/SIGINT gracefully stop the worker; Compose restarts it after crashes.
- Queue `evidence` uses JSON and UUID-only arguments. Redis must stay private:
  queue write access is a trusted code-execution boundary even with JSON.
- Re-enqueue seam: `app.jobs.queue.enqueue_preprocess_evidence(ledger_id=...,
  bundle_id=...)`. PEI-041 owns the authorized recovery endpoint; none added here.
- Unit/integration commands and environment: `docs/validation/pei-040.md`.
