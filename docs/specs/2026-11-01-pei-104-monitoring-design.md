# PEI-104 production monitoring

- One `python -m app.monitoring run` check every 300 seconds in `monitor`.
- Reuse the pinned backend image: Python, boto3, Redis/RQ and httpx already exist.
- No published ports, Docker socket, new database tables, or observability stack.
- Join private service networks; webhook egress uses the existing app network.
- Read-only mounts expose backup status and the PostgreSQL/MinIO filesystems;
  use `statvfs` (df's available/total blocks), never read database/object files.
- Persist atomic, locked state in a small monitor volume; store no payloads/keys.
- Backup fails on failed/invalid status or success older than 26 hours.
- Disk warns below 20% free and fails below 10%; both thresholds configurable.
- Paginate S3 metadata, sum bytes/count, warn at 80% of either configured quota,
  fail at 100%; cap scan time/pages and fail explicitly on incomplete scans.
- Read the evidence queue's failed-registry count and worker heartbeat only.
  An increased count or no heartbeat within 600 seconds fails.
- Add an ASGI counter for returned 5xx and uncaught pre-response exceptions.
  Middleware serves `/internal/metrics/errors`; the public router/OpenAPI do not.
- Caddy explicitly rejects `/internal` paths; the backend has no published port.
- Cumulative count plus process ID makes monitor reads non-destructive; compare
  to persisted baseline, and use current count on process restart. Any delta fails.
- Poll backend `/healthz` (PostgreSQL/Redis), MinIO readiness via S3, frontend
  `/login` and Caddy `/login`; backup/worker checks cover remaining daemons.
- Checks return only OK/WARN/FAIL and fixed codes, never upstream diagnostics.
- Alert per check on state change, repeat unchanged non-OK state every six hours,
  and send resolved on recovery. Persist acknowledgement only after delivery.
- POST plain text with ntfy Title; no redirects, credentials/URLs in logs or bodies.
- No webhook: non-OK makes monitor unhealthy. Delivery failure, stale/missing
  state, or interrupted runs also make it unhealthy. Silencing retains health checks.
- `monitor-status` shows latest codes; `monitor-test-alert` sends fixed test text.
- Tests cover boundaries, IO failures, pagination, counter isolation, proxy denial,
  delivery/recovery, restart state and privacy; full backend suite uses assigned DB.
- Scope: monitor package, app middleware registration, Compose/Caddy/Make targets,
  names-only environment additions, tests and operations/validation documentation.
- Limits: single API process; restarts can lose unsampled errors; registry deltas
  miss failures offset by removals; same-host monitoring cannot alert on host loss.
- No ADR-worthy product change; no migration, financial query, or public API change.
